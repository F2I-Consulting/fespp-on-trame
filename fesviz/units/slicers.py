"""The Slicers card of a 3D view: a grid cut in that view alone.

The grid is drawn there by a GridIsolate (engine/sources/grid_isolate): a
per-view IjkGrid (crops chained on the view's clone, leaf displays in THAT
view only) while the composite swaps the grid's block out (scene.isolated).
Mode 'full' gives the block back to the composite; the isolate keeps its
cuts for the next Slice on.

The same isolate carries the Thresholds card's chain and the mask of "Hide
NaN cells" (the Colormap card, engine/nan_mask): the rest of the application
builds and reads it through this unit (`ensure_isolate`, `settle_isolate`,
`slicer_grid`, `threshold_target`, `threshold_isolate`, `sync_isolate_colour`,
`codes_mask_sync`, `hide_nan_grids`, `hide_nan_set`, `push_slicer_state`);
the isolates are `ctx.grid_isolates`."""
import time

import numpy as np

from fesviz.engine.utils.naming import strip_realization_suffix
from fesviz.units.base import Unit

# the index axes of a grid, in order
AXES = ("i", "j", "k")


class Slicers(Unit):
    """The server side of the Slicers card of a 3D view — the slicing of
    its grid, `ui_slicers__<vid>` (the card's widget `fesviz_slicers`,
    mounted by app/views/tools_config, draws app/features/geometry_slicer's
    rows on the same isolate) — and of the grid isolates the Thresholds card
    and "Hide NaN cells" act on too.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the sources, the view resources, the
    render scheduler, the active nodes, the displays, the app's events and
    the multi-view. The rest is named:

    - `isolatable`: the representation kinds an isolate can host (engine/node_kinds.ISOLATABLE_KINDS, app/boot);
    - `globe_scene(view_id)`: the scene of a Globe view, None for any other view (app/features/globe);
    - `push_grid_targets(view_id)`: the grid-scoped cards told what they act on (app/features/node_helpers);
    - `slicer_armed`: {(view, grid)} whose card shows Volume mode with no isolate built yet (a set of app/boot);
    - `occupancy`: who draws a grid in a view, composite or isolate (app/scene/occupancy, app/features/session_rows).
    """

    # what the card, the session and the assistant call
    controllers = ("slicer_mode", "slicer_range", "slicer_positions", "slicer_visibility", "slicer_volumes",
                   "slicer_copy_from", "slicer_volumes_visible", "slicer_volume_visible", "slicer_edit")
    watches = (("ui_loaded_rep_paths", "_nan_forget_unloaded"),)
    events = (("view_closed", "_nan_defaults_closed"),)
    # per view, the slicing of its grid: the mode, the extent, the volumes,
    # the cuts and their eyes (what the assistant and the benches read)
    owned_keys = {"ui_slicers__": None}

    def __init__(self, core, *, isolatable, globe_scene, push_grid_targets, slicer_armed, occupancy):
        self.source_registry = core.source_registry
        self.active_data_source = core.active_data_source
        self.view_resources = core.view_resources
        self.scheduler = core.scheduler
        self.activation = core.activation
        self.displays = core.displays
        self.isolatable = isolatable
        self.globe_scene = globe_scene
        self.push_grid_targets = push_grid_targets
        # armed: opening the card is wanting to cut (the manager, 15/10), but the
        # isolate — the grid's cells copied out of the composite, seconds on a big
        # grid for a picture that does not change (the manager, 16/10) — waits
        # for a bound that moves, a cut or a slice mode (the per-view wiring
        # arms the card too)
        self.slicer_armed = slicer_armed
        self.occupancy = occupancy
        core.ctx.grid_isolates = {}  # (view_id, rep_path) -> GridIsolate
        # "Hide NaN cells" (Colormap card, engine/nan_mask.py):
        # (view_id, rep_path) -> {"on": True, "auto": bool}; absent = off.
        # "auto": the NaN opacity going to 0 checked it, so the opacity going back
        # above 0 unchecks it; a hand on the box clears it (a choice wins).
        core.ctx.grid_hide_nan = {}
        # A grid painted by a cell property holding NaN hides those cells by
        # default (`_hide_nan_defaults`); (view_id, rep_path) unticked by hand
        # afterwards keep them shown — saved with the session's grids
        core.ctx.grid_nan_shown = set()
        # (view_id, rep_path, array) the default was weighed for, once; and
        # (dataset, its mtime, array) -> whether the array holds a NaN
        self._nan_weighed, self._nan_held = set(), {}
        super().__init__(core)
        self.scheduler.add_flush_listener(self._hide_nan_defaults)

    # ---- what the card shows ---------------------------------------------------------

    def push_slicer_state(self, view_id, isolate=None):
        """The isolate's slicing — with none, the idle card over the grid's
        whole extent — as the view's `ui_slicers__<vid>`; then the cards'
        targets, the Geometry slicer's card and what follows the view's cuts
        are told."""
        rep_path = self.slicer_grid(view_id)[0]
        snapshot = isolate.snapshot() if isolate is not None else None
        extent = self._extent_of(rep_path, snapshot)
        armed = (view_id, rep_path) in self.slicer_armed
        slicing = {
            # no isolate = slicing OFF, unless the card was just opened
            # (`slicer_armed`): the panel's switch must read that
            "mode": (snapshot["mode"] if snapshot is not None
                     else ("range" if armed else "full")),
            "has_grid": bool(rep_path),
        }
        slicing.update({f"range_{axis}": _extent_on(extent, axis) for axis in AXES})
        slicing.update(_cuts_shown(snapshot, extent))
        self.state[f"ui_slicers__{view_id}"] = slicing
        self.push_grid_targets(view_id)
        # the Geometry slicer's card shows what the isolate draws
        # (app/features/geometry_slicer, 28/10)
        publish = getattr(self.ctx, "geometry_card_publish", None)
        if publish is not None:
            publish(view_id)
        self.lifecycle.emit("view_cuts", vid=view_id)

    def _extent_of(self, rep_path, snapshot):
        """The I, J, K extent of the grid: its isolate's (`snapshot`), else
        the shared grid's, else zeros."""
        if snapshot is not None and snapshot["extent"]:
            return list(snapshot["extent"])
        if rep_path:
            shared = self.source_registry.get_ijk_grid(rep_path)
            shared_extent = shared.snapshot()["extent"] if shared is not None else None
            if shared_extent:
                return list(shared_extent)
        return [0, 0, 0, 0, 0, 0]

    # ---- the grid acted on -------------------------------------------------------------

    def slicer_grid(self, view_id):
        """(rep_path, selector, scene) of the grid the slicers act on: the
        Reservoir tab's ACTIVE node, or — when a grid was merely checked and
        shown, never clicked — the first loaded one. Without the fallback the
        panel would sit empty on a perfectly sliceable grid, and the toolbar
        button (which keys on what is loaded) would promise something it
        could not do."""
        rep_path = self.activation.target_of(view_id, "slicers")
        return rep_path, rep_path, self._scene_of(view_id)

    def threshold_target(self, view_id):
        """(rep_path, selector, scene) the Thresholds card acts on.

        The SLICERS need an IJK grid and keep `slicer_grid`. A threshold
        does not, so this one takes the view's ACTIVE representation when it
        is isolatable, and otherwise falls back the same way `slicer_grid`
        does — to the first loaded one — so a card opened on a grid that
        was merely checked is not empty."""
        rep_path = self.activation.target_of(view_id, "thresholds")
        return rep_path, rep_path, self._scene_of(view_id)

    def threshold_isolate(self, view_id):
        """(isolate, selector, scene) the Thresholds card edits — looked up,
        never built: an edit sent for a grid that is no longer the target
        must not create an empty isolate on the new one (D15)."""
        rep_path, selector, scene = self.threshold_target(view_id)
        isolate = self.ctx.grid_isolates.get((view_id, rep_path)) if rep_path else None
        return isolate, selector, scene

    def _scene_of(self, view_id):
        """The composite scene of the view, or None."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    # ---- the isolate ---------------------------------------------------------------------

    def ensure_isolate(self, view_id, target=None):
        """(isolate, selector, scene) of the grid `target` — (rep_path,
        selector, scene), the slicers' grid when None — in the view, the
        isolate made when it has none yet; (None, None, None) when the grid
        cannot have one there."""
        if self.globe_scene(view_id) is not None:
            # an isolate is built from the local-CRS source: on the Earth
            # it would be drawn thousands of km off (D13)
            return None, None, None
        rep_path, selector, scene = (target if target is not None
                                     else self.slicer_grid(view_id))
        node_id = self.tree.find_node_id(rep_path) if rep_path else None
        if node_id is None or (self.tree.find_type(node_id) or "") not in self.isolatable:
            return None, None, None
        isolate = self.ctx.grid_isolates.get((view_id, rep_path))
        if isolate is None:
            isolate = self._new_isolate(view_id, rep_path, node_id, selector, scene)
            if isolate is None:
                return None, None, None
        # whether the composite gives the block up is the occupancy's to
        # decide, once the caller has changed what the isolate needs
        return isolate, selector, scene

    def _new_isolate(self, view_id, rep_path, node_id, selector, scene):
        """The isolate of the grid `rep_path` in the view, made, kept in
        `ctx.grid_isolates` and among the view's displays, painted as the
        composite paints the grid; None when it has no source."""
        from fesviz.engine.sources.grid_isolate import GridIsolate
        # the view's clone and colour tables (engine/view_resources)
        resources = self.view_resources.get(view_id)
        multi_view = self.multi_view()
        isolate = GridIsolate(
            self.active_data_source, self.tree, view_id=view_id,
            clone=resources.clone if resources is not None else None,
            pv_view=multi_view.get_pv_view(view_id) if multi_view is not None else None,
            lut_for=(resources.get_or_create_lut if resources is not None else None),
            shown_by=lambda _isolate: self.occupancy.settle(view_id, rep_path),
        )
        isolate.set_node_id(node_id)
        if isolate.source is None:
            return None
        # drawn as the view's Represent By, crops and threshold tips alike
        isolate.rep_style = getattr(self.state, f"ui_rep_style__{view_id}", None) or "Surface"
        self.ctx.grid_isolates[(view_id, rep_path)] = isolate
        # a scene already cut cuts the new isolate too
        # (app/features/geometry_slicer)
        hook = getattr(self.ctx, "scene_cut_for_isolate", None)
        if hook is not None:
            try:
                hook(view_id, isolate)
            except Exception as exc:
                print(f"[fespp] scene cut on a new isolate ({view_id}):", exc, flush=True)
        self.displays.add(view_id, f"isolate:{rep_path}", "isolate", None,
                          follows_style=True,
                          # Scale, threshold tips included — and only when
                          # the isolate draws (N8: Slice off, then Z)
                          zscale=lambda _z_scale: self.occupancy.settle(view_id, rep_path),
                          style=lambda style: self._restyle(isolate, view_id, rep_path, style),
                          close=lambda: self._drop_isolate(view_id, rep_path))
        if scene is not None:
            isolate.after_show = scene.resync_bars
        self.sync_isolate_colour(isolate, selector, scene)
        return isolate

    def _restyle(self, isolate, view_id, rep_path, style):
        """The isolate drawn as the view's Represent By `style`."""
        isolate.rep_style = style
        self.occupancy.settle(view_id, rep_path)

    def _drop_isolate(self, view_id, rep_path):
        """One isolate of a view forgotten, with its crops, its chain and its
        "Hide NaN cells" flag; the composite takes the block back."""
        key = (view_id, rep_path)
        self.displays.remove(view_id, f"isolate:{rep_path}")
        isolate = self.ctx.grid_isolates.pop(key, None)
        self.ctx.grid_hide_nan.pop(key, None)
        if isolate is None:
            return
        try:
            isolate.set_node_id(None)
        except Exception:
            pass

    def settle_isolate(self, view_id, rep_path, selector, _scene):
        """THE release rule: the grid stays isolated (drawn by its own
        displays) while its isolate needs it — a threshold chain, a slicer
        mode, the NaN mask — else the composite paints the block again. Its
        displays follow the grid's eye: closed, nothing of it is drawn."""
        if rep_path:
            self.occupancy.settle(view_id, rep_path, selector)

    def sync_isolate_colour(self, isolate, selector, scene):
        """The isolate paints what the composite paints: the array the eye
        colours the grid with, as the composite resolved it (sanitized VTK
        name, realization suffix), else the grid's solid colour. Returns
        whether the cell mask changed: the caller settles the grid then."""
        entry = (scene.block_state.get(selector)
                 if scene is not None and selector else None)
        if entry is not None and entry.color_array:
            isolate.set_color(entry.assoc or "CELLS", entry.color_array)
        else:
            isolate.clear_colors()
        # the cell mask follows the colour: it hides where THE ARRAY PAINTING
        # THE GRID is NaN ("Hide NaN cells") or holds a code its table puts
        # at opacity 0 (a node property cannot hide cells)
        flag = self.ctx.grid_hide_nan.get((getattr(isolate, "_view_id", None), isolate.rep_path)) or {}
        painting = (entry.color_array
                    if entry is not None and entry.color_array
                    and (entry.assoc or "CELLS") == "CELLS" else None)
        return isolate.set_cell_mask(painting, nan=bool(flag.get("on")),
                                     codes=_hidden_codes(scene, painting))

    def codes_mask_sync(self, view_id, array=None):
        """A code at opacity 0 takes its cells OUT of the grid, so their
        neighbours' faces show (engine/nan_mask), not a see-through hole:
        every visible grid of the view painted by a CELL array (`array`
        alone when given) whose table hides codes gets its isolate — the
        mask lives there — and a live isolate follows its table, released
        by `settle_isolate` when nothing else needs it."""
        scene = self._scene_of(view_id)
        if scene is None:
            return
        for rep_path, selector, entry in self.hide_nan_grids(view_id, array):
            isolate = self.ctx.grid_isolates.get((view_id, rep_path))
            if isolate is None:
                if not _hidden_codes(scene, entry.color_array):
                    continue
                isolate = self.ensure_isolate(view_id, (rep_path, selector, scene))[0]
                if isolate is None:
                    continue
                self.settle_isolate(view_id, rep_path, selector, scene)
            elif self.sync_isolate_colour(isolate, selector, scene):
                self.settle_isolate(view_id, rep_path, selector, scene)

    # ---- "Hide NaN cells" ------------------------------------------------------------

    def hide_nan_grids(self, view_id, array=None):
        """The grids of this view the NaN mask can act on — isolatable,
        visible, painted by a CELL array — as (rep_path, selector, entry);
        only those painted by `array` (realization suffix aside) when given."""
        scene = self._scene_of(view_id)
        if scene is None or type(scene).__name__ == "GlobeScene":
            # the Globe view hosts no isolate: the card greys the box
            # there, and the NaN opacity checks nothing
            return []
        wanted = strip_realization_suffix(array) if array else None
        shown = scene.shown_selectors()
        grids = []
        for rep_path in (self.state.ui_loaded_rep_paths or []):
            node_id = self.tree.find_node_id(rep_path)
            if node_id is None or (self.tree.find_type(node_id) or "") not in self.isolatable:
                continue
            selector = rep_path
            entry = scene.block_state.get(selector)
            if (selector not in shown or entry is None or not entry.color_array
                    or (entry.assoc or "CELLS") != "CELLS"):
                continue
            if wanted is not None and strip_realization_suffix(entry.color_array) != wanted:
                continue
            grids.append((rep_path, selector, entry))
        return grids

    def hide_nan_set(self, view_id, rep_path, on, auto=False):
        """Turn the NaN mask on/off for one grid of one view: the flag, the
        isolate (built when on, released by `settle_isolate` when nothing
        else needs it), the mask on the painting array. False when the grid
        cannot be isolated."""
        key = (view_id, rep_path)
        scene = self._scene_of(view_id)
        selector = rep_path
        if on:
            self.ctx.grid_hide_nan[key] = {"on": True, "auto": bool(auto)}
            isolate = self.ensure_isolate(view_id, (rep_path, selector, scene))[0]
            if isolate is None:
                self.ctx.grid_hide_nan.pop(key, None)
                print(f"[fespp] hide NaN cells: {rep_path[-40:]!r} cannot be isolated"
                      f" in {view_id} — cells left as they are", flush=True)
                return False
        else:
            self.ctx.grid_hide_nan.pop(key, None)
            isolate = self.ctx.grid_isolates.get(key)
        if isolate is not None:
            self.sync_isolate_colour(isolate, selector, scene)
            self.settle_isolate(view_id, rep_path, selector, scene)
        return True

    def _hide_nan_defaults(self, view_ids):
        """Before a render: a grid a view paints with a cell property holding
        NaN hides those cells (the Colormap card's "Hide NaN cells" ticked),
        once per view, grid and property — unticked by hand, they stay shown."""
        for view_id in view_ids:
            for rep_path, _selector, entry in self.hide_nan_grids(view_id):
                key = (view_id, rep_path, entry.color_array)
                if key in self._nan_weighed:
                    continue
                self._nan_weighed.add(key)
                if ((view_id, rep_path) in self.ctx.grid_nan_shown
                        or (self.ctx.grid_hide_nan.get((view_id, rep_path)) or {}).get("on")):
                    continue
                try:
                    if self._holds_nan(rep_path, entry.color_array):
                        self._hide_nan_now(view_id, rep_path, entry.color_array)
                except Exception as exc:
                    print(f"[fespp] hide NaN cells by default ({view_id}): {exc!r}", flush=True)

    def _hide_nan_now(self, view_id, rep_path, array):
        """The NaN cells of the grid `rep_path`, painted by `array`, hidden
        in the view by default, said in the session's journal."""
        started = time.monotonic()
        if not self.hide_nan_set(view_id, rep_path, True):
            return
        isolate = self.ctx.grid_isolates.get((view_id, rep_path))
        hidden = isolate.hide_nan_hidden if isolate is not None else None
        node_id = self.tree.find_node_id(rep_path)
        title = (self.tree.find_rep_title(node_id) if node_id is not None else "") or rep_path
        print(f"[fespp] journal hide NaN cells ({view_id}): {title} painted by"
              f" {array}, its NaN cells hidden by default"
              f" ({'?' if hidden is None else hidden} cell(s), {time.monotonic() - started:.2f} s)",
              flush=True)

    def _holds_nan(self, rep_path, array):
        """Whether the cell array `array` of the grid `rep_path` as read holds
        a NaN."""
        from vtkmodules.util.numpy_support import vtk_to_numpy
        index = getattr(self.ctx, "assembly_index", None)
        for dataset, _flat_index in (index.datasets(rep_path) if index is not None else ()):
            cell_array = dataset.GetCellData().GetArray(array) if dataset.GetCellData() is not None else None
            if cell_array is None:
                continue
            key = (dataset.GetAddressAsString("vtkDataObject"), dataset.GetMTime(), array)
            if key not in self._nan_held:
                values = vtk_to_numpy(cell_array)
                self._nan_held[key] = bool(values.dtype.kind == "f" and np.isnan(values).any())
            if self._nan_held[key]:
                return True
        return False

    def _nan_forget_unloaded(self, ui_loaded_rep_paths=None, **_changes):
        """A grid unloaded: read again, it hides its NaN cells by default again."""
        loaded = set(ui_loaded_rep_paths or ())
        _discard_where(self._nan_weighed, lambda key: key[1] not in loaded)
        _discard_where(self.ctx.grid_nan_shown, lambda key: key[1] not in loaded)
        if not loaded:
            self._nan_held.clear()

    def _nan_defaults_closed(self, vid):
        """A view closed: what its grids' NaN defaults remembered goes.
        (`vid`: the event's keyword, app/core/lifecycle.)"""
        _discard_where(self._nan_weighed, lambda key: key[0] == str(vid))
        _discard_where(self.ctx.grid_nan_shown, lambda key: key[0] == str(vid))

    # ---- what the card asks: the whole state ------------------------------------------

    def slicer_mode(self, mode, view_id):
        """Slicing on, in `mode` "range" (Volume) or "slice", or off ("full")."""
        try:
            if mode == "full":
                # Slice off keeps the isolate and its state (volumes, cuts,
                # eyes, thresholds) for the next Slice on; with no
                # threshold the composite paints the block again
                rep_path, selector, scene = self.slicer_grid(view_id)
                self.slicer_armed.discard((view_id, rep_path))
                isolate = self.ctx.grid_isolates.get((view_id, rep_path)) if rep_path else None
                if isolate is not None:
                    isolate.apply_mode("full")
                    # kept isolated while a threshold or the NaN mask needs it
                    self.settle_isolate(view_id, rep_path, selector, scene)
                self.push_slicer_state(view_id, isolate)
                self._draw(view_id)
                return
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            isolate.apply_mode("slice" if mode == "slice" else "range")
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_mode error ({view_id}):", exc, flush=True)

    def slicer_range(self, payload, view_id):
        """One axis of the single volume, `payload` [axis, [first, last]]:
        the volumes become that one box."""
        try:
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            axis, index_range = payload
            isolate.set_volume_range(axis, index_range)
            snapshot = isolate.snapshot()
            volumes = [[snapshot["range"][name] for name in AXES]]
            isolate.apply_mode("range")
            isolate.apply_volumes(volumes, snapshot["volumes_visible"] or [True])
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_range error ({view_id}):", exc, flush=True)

    def slicer_positions(self, payload, view_id):
        """The cuts of one axis, `payload` [axis, [index, ...]], in Slice mode."""
        try:
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            axis, positions = payload
            by_axis = isolate.snapshot()["positions"]
            by_axis[axis] = [int(position) for position in (positions or [])]
            isolate.apply_mode("slice")
            isolate.apply_slice_positions(by_axis["i"], by_axis["j"], by_axis["k"])
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_positions error ({view_id}):", exc, flush=True)

    def slicer_visibility(self, payload, view_id):
        """The eyes of one axis's cuts, `payload` [axis, [shown, ...]]."""
        try:
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            axis, shown = payload
            by_axis = isolate.snapshot()["visible"]
            by_axis[axis] = [bool(flag) for flag in (shown or [])]
            isolate.apply_slice_visibility(by_axis["i"], by_axis["j"], by_axis["k"])
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_visibility error ({view_id}):", exc, flush=True)

    def slicer_volumes(self, volumes, view_id):
        """The range-mode boxes, all of them: their UNION renders. Each is
        [[i0,i1],[j0,j1],[k0,k1]]."""
        try:
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            boxes = []
            for volume in volumes or []:
                try:
                    boxes.append(_box_of(volume))
                except (TypeError, ValueError, IndexError):
                    continue
            # an empty list is a state too: every volume deleted, nothing renders
            snapshot = isolate.snapshot()
            if snapshot["mode"] == "range" and boxes == snapshot["volumes"]:
                return
            eyes = _one_flag_each(snapshot["volumes_visible"], len(boxes))
            isolate.apply_mode("range")
            isolate.apply_volumes(boxes, eyes)
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_volumes error ({view_id}):", exc, flush=True)

    def slicer_copy_from(self, source_view, view_id):
        """Another view's slicer state (mode, volumes, cuts, eyes) onto this
        view's isolate of the same grid — the card's copy-from-view menu."""
        try:
            if not source_view or source_view == view_id:
                return
            rep_path = self.slicer_grid(view_id)[0]
            source = self.ctx.grid_isolates.get((source_view, rep_path)) if rep_path else None
            copied = source.snapshot() if source is not None else None
            if copied is None or copied["mode"] == "full":
                self.slicer_mode("full", view_id)
                return
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            isolate.apply_volumes(copied["volumes"], copied["volumes_visible"])
            isolate.apply_slice_positions(*(copied["positions"][axis] for axis in AXES))
            isolate.apply_slice_visibility(*(copied["visible"][axis] for axis in AXES))
            isolate.apply_mode(copied["mode"])
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_copy_from error ({view_id}):", exc, flush=True)

    def slicer_volumes_visible(self, flags, view_id):
        """The eye of each box, in order; a box with no flag is shown."""
        try:
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            volumes = isolate.snapshot()["volumes"]
            eyes = _one_flag_each([bool(flag) for flag in (flags or [])], len(volumes))
            isolate.apply_volumes(volumes, eyes)
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_volumes_visible error ({view_id}):", exc, flush=True)

    def slicer_volume_visible(self, visible, view_id):
        """The single volume's eye; with no box yet, the box of the ranges."""
        try:
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            snapshot = isolate.snapshot()
            volumes = snapshot["volumes"] or [[snapshot["range"][axis] or [0, 0] for axis in AXES]]
            isolate.apply_volumes(volumes, [bool(visible)])
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_volume error ({view_id}):", exc, flush=True)

    # ---- what the card asks: one gesture ------------------------------------------------

    def slicer_edit(self, edit, view_id):
        """One gesture of the card, applied to the isolate's CURRENT state.
        The card sends what the gesture means — add, remove, show / hide or
        move ONE cut or box ({op, axis?, idx?, value? | box?}) — never a
        whole list rebuilt from what it last received: of two quick clicks,
        the second would undo the first (the tree's rule for its eyes). The
        whole-state controllers above stay for the session and the
        assistant, which do hold the whole state."""
        try:
            edit = dict(edit or {})
            gesture = edit.get("op") or ""
            isolate = self.ensure_isolate(view_id)[0]
            if isolate is None:
                return
            if gesture.endswith("_cut"):
                changed = _edit_cuts(isolate, edit)
            elif gesture.endswith("_volume"):
                changed = _edit_volumes(isolate, edit)
            else:
                print(f"[fespp] slicer_edit ({view_id}): unknown gesture {gesture!r}", flush=True)
                return
            if not changed:
                return
            self._redraw(view_id, isolate)
        except Exception as exc:
            print(f"[fespp] slicer_edit error ({view_id}):", exc, flush=True)

    # ---- drawn ----------------------------------------------------------------------------

    def _redraw(self, view_id, isolate):
        """After a gesture on the isolate: who draws the grid decided again,
        the card's state published, one frame of the view."""
        self.occupancy.settle(view_id, isolate.rep_path)
        self.push_slicer_state(view_id, isolate)
        self._draw(view_id)

    def _draw(self, view_id):
        """One frame of the view, drawn now."""
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()


# ---- the card's state ---------------------------------------------------------------------

def _extent_on(extent, axis):
    """[first, last] of `axis` in an I, J, K `extent`, a list of its own."""
    start = 2 * AXES.index(axis)
    return extent[start:start + 2]


def _cuts_shown(snapshot, extent):
    """The ranges, the cuts and the volumes the card shows: those of an
    isolate's `snapshot`, a range it has not set read as the grid's whole
    `extent`; with no isolate (None), one volume over the whole grid and
    no cut."""
    if snapshot is None:
        snapshot = {"range": {axis: [] for axis in AXES}, "positions": {axis: [] for axis in AXES},
                    "visible": {axis: [] for axis in AXES},
                    "volumes": [[_extent_on(extent, axis) for axis in AXES]], "volumes_visible": [True]}
    shown = {f"slice_range_{axis}": snapshot["range"][axis] or _extent_on(extent, axis) for axis in AXES}
    shown.update({f"positions_{axis}": snapshot["positions"][axis] for axis in AXES})
    shown.update({f"vis_{axis}": snapshot["visible"][axis] for axis in AXES})
    shown.update({
        "volume_visible": bool((snapshot["volumes_visible"] or [True])[0]),
        # [] = every volume deleted (nothing renders), not "idle"
        "volumes": snapshot["volumes"],
        "volumes_visible": snapshot["volumes_visible"],
    })
    return shown


def _hidden_codes(scene, array):
    """The codes `array`'s table puts at opacity 0 in this view (a
    property painted by code), () when none."""
    if scene is None or not array:
        return ()
    try:
        from fesviz.engine import categorical_palette
        return categorical_palette.hidden_codes(scene.scoped_lut(array))
    except Exception as exc:
        print(f"[fespp] codes at opacity 0 ({array!r}): {exc!r}", flush=True)
        return ()


def _discard_where(keys, gone):
    """The keys of the set `keys` for which `gone(key)` holds, taken out."""
    for key in [key for key in keys if gone(key)]:
        keys.discard(key)


# ---- one gesture of the card ------------------------------------------------------------

def _box_of(box):
    """`box` as [[i0, i1], [j0, j1], [k0, k1]] of integers; raises when it is not one."""
    return [[int(box[axis][0]), int(box[axis][1])] for axis in range(3)]


def _one_flag_each(flags, count):
    """One eye per item of `count`: the `flags` given, a missing one shown."""
    return (list(flags) + [True] * count)[:count]


def _locate(items, index, value):
    """The index the card named, or where `value` now sits when the list
    moved under the card (None when it is gone)."""
    if isinstance(index, int) and 0 <= index < len(items) and (value is None or items[index] == value):
        return index
    if value is not None and value in items:
        return items.index(value)
    return None


def _edit_cuts(isolate, edit):
    """A cut added, removed, shown / hidden or moved on one axis of the
    CURRENT cuts; False when there is nothing to do."""
    axis = edit.get("axis")
    if axis not in AXES:
        return False
    snapshot = isolate.snapshot()
    positions = {name: [int(position) for position in snapshot["positions"][name]] for name in AXES}
    # one flag per cut, a missing one shown
    eyes = {name: _one_flag_each([bool(flag) for flag in snapshot["visible"][name]], len(positions[name]))
            for name in AXES}
    cuts, shown, gesture = positions[axis], eyes[axis], edit.get("op")
    if gesture == "add_cut":
        cuts.append(int(edit.get("at", 0)))
        shown.append(True)
    else:
        # a moved cut is named by its index alone: a drag sends its
        # position again and again, and the first send moves it
        value = None if gesture == "set_cut" or edit.get("value") is None else int(edit["value"])
        index = _locate(cuts, edit.get("idx"), value)
        if index is None:
            return False
        if gesture == "del_cut":
            del cuts[index]
            del shown[index]
        elif gesture == "toggle_cut":
            shown[index] = not shown[index]
        elif gesture == "set_cut":
            # clamped to the extent by the card, as the whole-list path
            moved_to = int(edit.get("value", cuts[index]))
            if moved_to == cuts[index]:
                return False
            cuts[index] = moved_to
        else:
            return False
    isolate.apply_mode("slice")
    isolate.apply_slice_positions(positions["i"], positions["j"], positions["k"])
    isolate.apply_slice_visibility(eyes["i"], eyes["j"], eyes["k"])
    return True


def _edit_volumes(isolate, edit):
    """A box added, removed, shown / hidden or reshaped among the CURRENT
    boxes; False when there is nothing to do."""
    snapshot = isolate.snapshot()
    volumes = [_box_of(box) for box in snapshot["volumes"]]
    shown = _one_flag_each([bool(flag) for flag in snapshot["volumes_visible"]], len(volumes))
    gesture = edit.get("op")
    try:
        box = _box_of(edit["box"]) if edit.get("box") is not None else None
    except (TypeError, ValueError, IndexError, KeyError) as exc:
        print(f"[fespp] slicer_edit: not a box {edit.get('box')!r} ({exc})", flush=True)
        return False
    if gesture == "add_volume":
        if box is None:
            return False
        volumes.append(box)
        shown.append(True)
    else:
        # a reshaped box is named by its index alone, as a moved cut
        index = _locate(volumes, edit.get("idx"), None if gesture == "set_volume" else box)
        if index is None:
            return False
        if gesture == "del_volume":
            del volumes[index]
            del shown[index]
        elif gesture == "toggle_volume":
            shown[index] = not shown[index]
        elif gesture == "set_volume":
            if box is None or (snapshot["mode"] == "range" and volumes[index] == box):
                return False
            volumes[index] = box
        else:
            return False
    isolate.apply_mode("range")
    isolate.apply_volumes(volumes, shown)
    return True
