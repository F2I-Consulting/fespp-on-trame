"""What a load sets off: the ticked paths (`fespp_data_selectors`) read
GLOBALLY and synced to every view's scene, the first frame of each view, the
cards and the Globe refreshed; the loaded arrays and reps followed by the
weights and the views where a rep is born visible."""
import asyncio
import sys
import time

from paraview import simple as pvsimple

from fesviz.app.views import per_view_state
from fesviz.app.views.camera import reset_camera_centered
from fesviz.engine import cell_weights
from fesviz.engine import data_load
from fesviz.engine import etp_debug
from fesviz.engine import extent
from fesviz.engine import memory
from fesviz.engine import view_routing
from fesviz.engine.vtk_log import capture_vtk_messages
from fesviz.units.base import Unit
from fesviz.units.stepped_read import veil_text


class LoadReactions(Unit):
    """The server side of what the views and their trees show once a load
    has run: the eyes born open in the 3D view in use (each view's tree,
    `visible_paths__<view>`), the wellheads, the scenes pruned and
    reconciled, each view framed once, and the findings of an empty
    geometry (the Health button of the top bar, fesviz/__main__).

    `core` (app/core/context.Core) gives the shared services: the server,
    the state, the controller, `ctx`, the tree, the multi-view, the reader
    and the sources, the selector, the render scheduler, the eyes, the
    selection of the 3D views and their colour tables. The rest is named:

    - `globe`: the Globe views: their scenes, marks and card, the data's CRS, a view framed first (units/globe);
    - `panel_reads`: the paths a panel's tree read, born with a closed eye in the 3D views (a set of app/boot);
    - `progressive`: the stepped read's state, whose `stepping` keeps the veil off (a dict of app/boot);
    - `push_slicer_state(view_id)`: the Geometry slicer card's state (units/slicers);
    - `push_threshold_state(view_id, isolate)`: the Property slicer card's chain (units/property_slicer);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `view`: the render view boot makes first, what a load draws in while no view is active (app/boot).
    """

    watches = (("fespp_data_selectors", "_on_selectors"),
               ("ui_loaded_array_paths", "_on_loaded_arrays"),
               ("ui_loaded_rep_paths", "_on_loaded_reps"))
    # path -> title: every point at one place (empty coordinates from the
    # store), or a trajectory read without a point
    owned_keys = {"ui_empty_geometry": {}}

    def __init__(self, core, *, globe, panel_reads, progressive, push_slicer_state, push_threshold_state,
                 rep_path_of, view):
        self.server = core.server
        self.collector = core.collector
        self.etp_connector = core.etp_connector
        self.active_data_source = core.active_data_source
        self.source_registry = core.source_registry
        self.view_resources = core.view_resources
        self.selector = core.selector
        self.scheduler = core.scheduler
        self.eyes = core.eyes
        self.selection = core.selection
        self.globe = globe
        self.panel_reads = panel_reads
        self.progressive = progressive
        self.push_slicer_state = push_slicer_state
        self.push_threshold_state = push_threshold_state
        self.rep_path_of = rep_path_of
        self.view = view
        # the reps the last load had: the delta is what is born visible
        self.prev_loaded = set()
        # the rows ticked at the last load: what is new opens its eye
        self.seen_ticked = set()
        # how many selectors the previous load had: the veil names the delta
        self.selector_count = 0
        # The ticked paths already said to have no extent (every point at one
        # place): the note names each object once.
        self.flat_said = set()
        # the ticked trajectories already said to have no point read
        self.pointless_said = set()
        super().__init__(core)

    # ---- a load ---------------------------------------------------------------------

    def _on_selectors(self, **_changes):
        """selected_paths (session-global) -> fespp_data_selectors -> load the
        reps GLOBALLY (data_load.run + scene_registry.sync builds one
        RepInScene per view), then ONE render + frame-push per view via the
        scheduler. First data frames each view's camera once
        (per_view_state.FRAMED — don't fight later toggles); the push avoids
        the remote "needs one click" quirk."""
        try:
            self._forget_stale()
            multi_view = self.multi_view()
            active = pvsimple.GetActiveView() or self.view
            # The active source may have flipped since the scenes were built
            # (ETP connect after panel creation): re-point their clones
            # first, or every per-view extractor pulls from the stale (empty)
            # source.
            self.view_resources.rebind_clone_inputs()
            print("[fespp] load: start", file=sys.stderr, flush=True)
            count, delta = self._veil()
            load_error_before = self.state.load_error
            load_messages = self._load(active, count, delta)
            self._say_unreadable(load_messages, load_error_before)
            self._say_flat(load_error_before)
            loaded = self.state.ui_loaded_rep_paths or []
            tracing = etp_debug.enabled()
            etp_debug.etp_debug(f"post-load: loaded={list(loaded)} views={multi_view.view_ids() if multi_view else []} "
                                f"FRAMED={sorted(per_view_state.FRAMED)}")
            self._born_open(multi_view, active, load_error_before)
            self._mark_views(multi_view, tracing)
            self._trace_boot_view()
            self.scheduler.flush()
        except Exception as exc:
            print("[fespp] data_load error:", exc, file=sys.stderr, flush=True)

    def _forget_stale(self):
        """What the load about to run makes stale: the debounced callbacks,
        the weights, the picks."""
        self.ctx.load_generation += 1  # invalidates stale debounces
        # the weights the statistics use are built from the porosity and
        # net-to-gross loaded at this moment: drop them, the loaded set is
        # about to change. The cell geometry underneath stays — a grid's
        # cells do not change when a property is ticked beside them, and
        # reading them takes seconds on a large grid.
        cell_weights.clear()
        # A pick is a set of (block, cell index) pairs into the PDC that is
        # about to be rebuilt: the same indices would then point at
        # DIFFERENT cells. Drop them rather than aim the camera at a ghost.
        # The gate is cleared for EVERY view, not just the ones in the last
        # pick, so the button can never outlive its target however the two
        # got out of step.
        self.selection.forget_picks()
        for view_id in self._view_ids():
            self.state[f"ui_nav_has_pick__{view_id}"] = False

    def _view_ids(self):
        """The ids of the views open (none before the multi-view is made)."""
        multi_view = self.multi_view()
        return list(multi_view.view_ids()) if multi_view is not None else []

    def _veil(self):
        """The loading veil, pushed to the client BEFORE the (synchronous)
        load so it actually shows while the server is busy: (selectors
        selected, their change since the previous load)."""
        count = len(self.state.fespp_data_selectors or [])
        delta = count - self.selector_count
        self.selector_count = count
        self.state.view_loading_message = veil_text(delta)
        # a step of a stepped read goes without the veil: the pill at the
        # bottom says how far the read is, and the view shows what arrives
        # (a veil on and off at every step would flicker)
        if not self.progressive["stepping"]:
            self.state.ui_loading = True
        self.state.flush()
        return count, delta

    def _load(self, active, count, delta):
        """The selection read (engine/data_load) into `active`, the veil down
        after it: what the reader said meanwhile. An unload gives back the
        memory it freed."""
        started = time.monotonic()
        try:
            with capture_vtk_messages(self.state) as load_messages:
                data_load.run(
                    self.state, self.controller, self.server, active,
                    self.tree, self.collector, self.etp_connector,
                    self.source_registry,
                    refresh_threshold_ui=lambda: None,
                    push_active_ijk_state=lambda: None,
                    frame=reset_camera_centered,
                )
        finally:
            self.state.ui_loading = False
            # the end of the load and its length: a selection that never
            # ends is told apart from one that ends slowly
            print(f"[fespp] load: {count} selected ({delta:+d}), "
                  f"{time.monotonic() - started:.1f} s (reader "
                  f"{data_load.LAST_READ_SECONDS:.1f} s)", file=sys.stderr, flush=True)
            if delta < 0:
                _give_memory_back()
        return load_messages

    # ---- what the load says ---------------------------------------------------------

    def _say_once(self, text, load_error_before):
        """`text` on the red snackbar, unless the load said something already."""
        if self.state.load_error == load_error_before:
            self.state.load_error = text
            self.state.dirty("load_error")   # the same text again re-opens

    def _title_of_uuid(self, uuid):
        """The tree's title of the object `uuid`, "" when it holds none."""
        try:
            node_id = self.tree._data_assembly.FindFirstNodeWithName("_" + uuid)
        except Exception:
            node_id = -1
        return (self.tree.find_title(node_id) or "") if node_id is not None and node_id >= 0 else ""

    def _say_unreadable(self, load_messages, load_error_before):
        """A property ticked without its .h5 (or whose dataset fesapi cannot
        open) LOGS its failure and stays ticked with an empty view: the
        reader's line names the uuid, the snackbar names the property, the
        missing file and the next step. An unreadable RENDER is reported by
        vtk_log._flag_invalid_nodes already (it wrote load_error inside the
        capture): not twice."""
        from fesviz.engine.io import read_report
        from fesviz.engine.io.temp_dir import temp_dir
        unreadable = read_report.property_note(
            read_report.unreadable_properties(load_messages, self._title_of_uuid, temp_dir))
        if unreadable:
            self._say_once(unreadable, load_error_before)

    def _collection(self):
        """The active source's collection, as the reader made it."""
        return self.active_data_source.get_source().GetClientSideObject().GetOutputDataObject(0)

    def _add_empty(self, found):
        """[(path, title)] of empty geometries: a data-health finding each,
        counted on the Health button."""
        empty = dict(getattr(self.state, "ui_empty_geometry", None) or {})
        empty.update({path: title for path, title in found})
        self.state.ui_empty_geometry = empty

    def _say_flat(self, load_error_before):
        """An object whose points all sit at one place (a store that served
        zero coordinates: Volve_SGrid from ADME, 13/10) loads and draws
        nothing: said once per object, with why the camera did not move
        (camera.py refuses to frame on no extent)."""
        try:
            flat = extent.no_extent_paths(self._collection(), list(self.state.fespp_data_selectors or []))
            # said once per SELECTION of the object: unticking it forgets it,
            # so ticking it again says it again (the health table,
            # cumulative, keeps one line per object)
            self.flat_said.intersection_update(set(self.state.fespp_data_selectors or []))
            fresh = [(path, title) for path, title in flat if path not in self.flat_said]
            if fresh:
                self.flat_said.update(path for path, _title in fresh)
                self._add_empty(fresh)
                print("[fespp] load: no extent:", ", ".join(title for _path, title in fresh),
                      file=sys.stderr, flush=True)
                self._say_once(extent.note([title for _path, title in fresh]), load_error_before)
        except Exception as exc:
            print("[fespp] load: extent check error:", exc, file=sys.stderr, flush=True)

    # ---- the eyes born open ---------------------------------------------------------

    def _born_open(self, multi_view, active, load_error_before):
        """The eyes born OPEN at a tick are server-authored: the widget never
        writes an eye at check time, because its full-list snapshot would
        race the born-visible append and clobber it (a late client write
        would wipe the geometry from the eye var). The server opens the eye
        of each NEWLY ticked row here, post load, then dispatches the eye
        reconcile directly — the ui_loaded_rep_paths watcher does NOT fire
        when a property loads onto an already-loaded rep, nor when a rep is
        ticked again under a container that kept it read (unchanged list)."""
        try:
            # Unchecked paths lose their eye (the widget writes no eye at
            # all — the server owns the set).
            selected = set(self.state.selected_paths or [])
            for view_id in self._view_ids():
                eye_key = f"visible_paths__{view_id}"
                current = list(getattr(self.state, eye_key, None) or [])
                kept = [path for path in current if path in selected]
                if len(kept) != len(current):
                    self.state[eye_key] = kept
            new_ticked = self._new_ticked()
            active_view = self._born_visible_view()
            self._sync_heads(multi_view, active, active_view, self._trajectory_heads(load_error_before))
            self._open_eyes(active_view, new_ticked)
            self._dispatch_eyes(self._view_ids())
            # a read changed the world under the eyes: the watcher's pass at
            # the end of this flush still runs (app/scene/eyes)
            self.eyes.invalidate()
        except Exception as exc:
            print("[fespp] born-open arrays error:", exc, flush=True)

    def _new_ticked(self):
        """The rows ticked since the last load: every ticked row of an
        object — a property, and its representation too. Never a row that
        only holds others (a wellbore, one of its folders): shown, it would
        draw everything under it, whatever the eyes of those rows say. Nor
        what a PANEL's tree asked to read: born hidden, its eye is the door
        (`panel_reads`)."""
        ticked = [path for path in (self.state.selected_paths or []) if self.rep_path_of(path)]
        new_ticked = [path for path in ticked if path not in self.seen_ticked and path not in self.panel_reads]
        self.seen_ticked = set(ticked)
        return new_ticked

    def _born_visible_view(self):
        """The 3D view a data-tree load is born visible in: the active
        panel when it is a 3D view, otherwise the 3D view the user last
        worked in, else the first one — never a panel of another kind
        (Statistics, the well-log), whose id names an eye set no 3D view
        reads: written there, a load would show nothing anywhere and its eye
        would stay closed under a note saying otherwise. Empty when no 3D
        view is open."""
        view_ids = self._view_ids()
        view_id = view_routing.resolve_active_render_panel(self.state)
        return view_id if view_id in view_ids else ""

    def _trajectory_heads(self, load_error_before):
        """The node ids of the ticked trajectories that get a wellhead: those
        read with points. A trajectory read without a point (its HDF5 file
        not found) has no head: alone, its pole of one centimetre is all the
        camera frames, a well where there is none. The load says why, once
        per tick, and Data health lists it."""
        trajectories = []
        for path in (self.state.selected_paths or []):
            node_id = self.tree.find_node_id(path)
            if node_id is not None and self.tree.find_type(node_id) == "Trajectory":
                trajectories.append(node_id)
        try:
            by_path = {self.tree.find_path(node_id): node_id for node_id in trajectories}
            pointless = extent.pointless_paths(self._collection(), list(by_path))
            self.pointless_said.intersection_update(by_path)
            fresh = [(path, title) for path, title in pointless if path not in self.pointless_said]
            self.pointless_said.update(path for path, _title in pointless)
            if fresh:
                self._add_empty(fresh)
                self._say_once(extent.pointless_note([title for _path, title in fresh]), load_error_before)
            gone = {path for path, _title in pointless}
            trajectories = [node_id for path, node_id in by_path.items() if path not in gone]
        except Exception as exc:
            print("[fespp] load: the trajectories' points not read:", exc, file=sys.stderr, flush=True)
        return trajectories

    def _sync_heads(self, multi_view, active, active_view, trajectories):
        """Wellhead companions (flagpole 'A' + billboard well name at the MD
        datum) for every checked trajectory drawn — this path never runs the
        per-tab selector, so nothing else adds the heads and labels.
        Incremental sync; their visibility follows the trajectory's eye in
        on_eye_changed."""
        # heads are Text reps at projected coordinates: never in a Globe view
        # (ECEF) — the first plain view instead. Only the heads: the load's
        # eyes are born in the view it was asked from, a Globe included
        # (04-verification D28)
        heads_view = active_view
        if multi_view is not None and multi_view.kind_of(heads_view) == "globe":
            heads_view = next((view_id for view_id in multi_view.view_ids()
                               if multi_view.kind_of(view_id) != "globe"), "")
        pv_view = multi_view.get_pv_view(heads_view) if (multi_view is not None and heads_view) else None
        self.selector.sync_wellheads(trajectories, view=pv_view or active, view_id=heads_view)

    def _open_eyes(self, view_id, paths):
        """The eyes of `paths` opened in the view `view_id`, after those
        open already."""
        if not view_id:
            return
        eye_key = f"visible_paths__{view_id}"
        current = list(getattr(self.state, eye_key, None) or [])
        fresh = [path for path in paths if path not in current]
        if fresh:
            self.state[eye_key] = current + fresh

    def _dispatch_eyes(self, view_ids):
        """The eye pass of each view run on its set now: the eye sets just
        changed SERVER-side, and the @state.change cascade back into
        on_eye_changed is not reliable mid-flush (a first load could leave
        the geometry hidden while its chip shows open). Idempotent if the
        cascade fires too."""
        for view_id in view_ids:
            try:
                self.controller.on_eye_changed(view_id, list(
                    getattr(self.state, f"visible_paths__{view_id}", None) or []))
            except Exception as exc:
                print(f"[fespp] eye dispatch error ({view_id}):", exc, flush=True)

    # ---- the views drawn again ------------------------------------------------------

    def _mark_views(self, multi_view, tracing):
        """Every view drawn again; with the ETP trace on, what each shows."""
        for view_id in (multi_view.view_ids() if multi_view is not None else []):
            pv_view = multi_view.get_pv_view(view_id)
            if pv_view is None:
                continue
            # the trace costs a GetDataInformation() per visible
            # representation (a round trip each, on the load path): built
            # only when the ETP trace is on, which is where it is read
            if tracing:
                self._trace_view(view_id, pv_view)
            self.scheduler.mark_dirty(view_id)

    def _trace_view(self, view_id, pv_view):
        """The ETP trace of what the view `view_id` shows after a load."""
        try:
            shown = [rep for rep in pv_view.Representations if getattr(rep, "Visibility", 0)]
            camera = [round(coordinate, 1) for coordinate in pv_view.CameraPosition]
            etp_debug.etp_debug(f"post-load: view {view_id} reps={len(pv_view.Representations)} "
                                f"visible={len(shown)} cam={camera}")
            for rep in shown:
                # scalar-bar widgets sit in the same list, without Input
                source = getattr(rep, "Input", None)
                if source is None:
                    continue
                try:
                    info = source.GetDataInformation()
                    etp_debug.etp_debug(f"    visible in {view_id}: input="
                                        f"{source.SMProxy.GetLogNameOrDefault()} "
                                        f"cells={info.GetNumberOfCells()} "
                                        f"bounds={[round(bound, 1) for bound in info.GetBounds()]}")
                except Exception as exc:
                    etp_debug.etp_debug(f"    visible in {view_id}: introspect failed {exc}")
        except Exception as exc:
            etp_debug.etp_debug(f"post-load: view {view_id} introspect failed {exc}")

    def _trace_boot_view(self):
        """The ETP trace of the render view boot made first."""
        try:
            shown = sum(1 for rep in self.view.Representations if getattr(rep, "Visibility", 0))
            etp_debug.etp_debug(f"post-load: BOOT view reps={len(self.view.Representations)} visible={shown}")
        except Exception:
            pass

    # ---- what was read --------------------------------------------------------------

    def _on_loaded_arrays(self, **_changes):
        """The pore-volume weight is built from a porosity and a net-to-gross
        PROPERTY, so an array arriving or leaving changes what a cell is
        worth. The selector watcher clears before the load runs, and a weight
        read in between would cache a grid as having no porosity for the
        rest of the session; this is the signal that says what is actually
        loaded."""
        cell_weights.clear()

    def _on_loaded_reps(self, ui_loaded_rep_paths=None, **_changes):
        """The reps read: the new ones born visible in the 3D view in use,
        every view's scene pruned to them and reconciled."""
        loaded = list(ui_loaded_rep_paths or [])
        # a rep loaded or unloaded changes which cells exist: the cached
        # weights of engine/cell_weights go with them
        cell_weights.clear()
        # BlockScope: a rep is a selector string — refresh the index once
        # per Selectors commit, prune each view's desired-state table to the
        # loaded set and re-project. The per-rep eager extraction
        # (scene_registry.sync_loaded_reps -> _eager_setup_rep_in_scene) is
        # skipped entirely on this path. data_load.run does run
        # source_registry.sync (one ExtractBlock per rep, O(N) at load),
        # because _on_col's colour path resolves through it.
        try:
            self.ctx.assembly_index.refresh()
        except Exception as exc:
            print("[fespp] assembly index refresh error:", exc, flush=True)
        selectors = set(loaded)
        # NEW reps only (the delta since the last load): what is born
        # visible below. No rule closes a grid's geometry eye when a
        # BlockedWellbore or a wellbore arrives with it: the view would hide
        # the grid while the tree shows its eye open, and the crosshair ray
        # would meet the wells' tubes and nothing else. A user who wants the
        # grid out of the way closes its eye.
        new_reps = [rep_path for rep_path in loaded if rep_path not in self.prev_loaded]
        self.prev_loaded = set(loaded)
        # Born visible in the active 3D view: the newly loaded reps join
        # that view's eye var — the tree widget AND the eye handler both read
        # it (single source of truth), so the eyes drive set_visible and the
        # chips can't diverge from the render. NEW reps only — appending the
        # full loaded list would re-open, on each later load, every eye the
        # user closed. And not a rep a PANEL's read pulled in: born hidden
        # (`panel_reads`).
        self._open_eyes(self._born_visible_view(), [rep_path for rep_path in new_reps
                                                    if rep_path not in self.panel_reads])
        self._dispatch_eyes(self._view_ids())
        # a read changed the world under the eyes: the watcher's pass at the
        # end of this flush still runs (app/scene/eyes)
        self.eyes.invalidate()
        for view_id, scene in (getattr(self.ctx, "blockscope_scenes", None) or {}).items():
            self._reconcile(view_id, scene, selectors)
        self.scheduler.flush()

    def _reconcile(self, view_id, scene, selectors):
        """The scene of `view_id` pruned to the loaded reps `selectors`, each
        in its family's solid colour, reconciled; framed on its first data."""
        try:
            scene.prune(selectors)
            self._drop_isolates(view_id, selectors)
            # Family solid colours (geometry + its BWs share one colour,
            # anchored on the geometry) — projected as BlockColors. data_load
            # assigns them into solid_color_by_rep (#RRGGBBAA hex).
            for rep_path in selectors:
                entry = scene.ensure_entry(rep_path)  # visible stays eye-driven
                rgb = solid_rgb((self.state.solid_color_by_rep or {}).get(rep_path) or "")
                if rgb is not None:
                    entry.solid_rgb = rgb
            if self.globe.scene_of(view_id) is not None and not scene.epsg:
                # a Globe opened before any data: read the CRS now
                crs = self.globe.detect_crs()
                if crs:
                    scene.set_epsg(crs["epsg"])
            scene.reconcile()
            self.globe.refresh_marks(view_id)
            self.globe.push_state(view_id)
            self.scheduler.mark_dirty(view_id)
            # First-load framing, AFTER the reconcile that actually makes
            # blocks visible (the _on_selectors loop is skipped under
            # blockscope for exactly this ordering reason).
            if scene.shown_selectors() and view_id not in per_view_state.FRAMED:
                try:
                    if self.globe.frame_first(view_id):
                        per_view_state.FRAMED.add(view_id)
                except Exception:
                    pass
        except Exception as exc:
            print(f"[fespp] blockscope reconcile error ({view_id}):", exc, flush=True)

    def _drop_isolates(self, view_id, selectors):
        """The view's isolates of a block no longer loaded go with it: crops
        kept alive against an absent block are what the composite would
        otherwise keep subtracting — and render."""
        gone = [key for key in list(getattr(self.ctx, "grid_isolates", {}) or {})
                if key[0] == view_id and key[1] not in selectors]
        for key in gone:
            isolate = self.ctx.grid_isolates.pop(key)
            self.ctx.grid_hide_nan.pop(key, None)
            try:
                isolate.set_node_id(None)
            except Exception:
                pass
        if gone:
            self.push_slicer_state(view_id)
            self.push_threshold_state(view_id, None)


def solid_rgb(color):
    """(r, g, b) in 0..1 of a "#RRGGBB[AA]" colour, None when it is not one."""
    color = color.lstrip("#")
    if len(color) >= 6:
        try:
            return tuple(int(color[start:start + 2], 16) / 255.0 for start in (0, 2, 4))
        except ValueError:
            return None
    return None


def _memory_back(when):
    """What the process gives back to the system now, said when it is worth it."""
    before, after = memory.give_back()
    if before is not None and after is not None and before - after >= 16:
        print(f"[fespp] memory: {before:.0f} -> {after:.0f} MiB given back {when}",
              file=sys.stderr, flush=True)


def _give_memory_back():
    """An unload ended: what it freed goes back to the system, now and once
    the views have let go of what they drew (engine/memory)."""
    _memory_back("after the unload")
    try:
        asyncio.get_event_loop().call_later(3.0, _memory_back, "once the views followed")
    except RuntimeError as exc:
        print(f"[fespp] memory: no second pass ({exc})", file=sys.stderr, flush=True)
