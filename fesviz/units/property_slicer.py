"""The Property slicer — the Thresholds card as the shared slicer card on the
properties added to it (the PO's manager, 28/10: the same card as the
Geometry slicer; units/slicer_card does the gestures) — and the view's
threshold chain it is drawn as.

The card compiles into a sum of products (`engine/slicer_card.products`),
drawn as the view's threshold chain on the grid isolate: one branch per
product, its entries intersecting, the branches shown together
(`GridIsolate.replace_chain`, the filters rebuilt once). A live step (a
drag, the player) only moves the ranges of the entries on screen. A cut of
one value on a continuous property keeps a thin window around it (the
player's default width).

The chain lives on the view's GridIsolate (rep_data -> Threshold proxies,
threshold_chain reused verbatim); the composite swaps the grid block out
while it is active. A chain made elsewhere — a session read back, the
assistant, the `threshold_*` controllers — reaches the card as one box per
branch (`slicer_card.from_paths`).

A multi-realization property is ONE subject of the card, under its base
name; the array it reads is the realization the view shows (the Time &
Realizations card picks it, and the chain follows): the card offered
PORV_real_23 and PORV_real_24, two raw names for one property (the PO,
29/10 evening).

The vertical exaggeration of the 3D views is set here too (`set_zscale`,
`set_zscale_now`), with the active view's camera reset.

State: `ui_property_card__<vid>`, `ui_property_player__<vid>` (units/slicer_card,
units/slicer_player); `ui_thresholds__<vid>` (the chain) and
`ui_thresholds_note__<vid>`, read by the assistant and the benches;
`ui_scale_z__<vid>`."""
import time
from functools import partial

from paraview import simple as pvsimple

from fesviz.engine import slicer_card as sc
from fesviz.engine import value_sweep
from fesviz.engine import view_axes
from fesviz.engine.realization_dispatch import suffixed_array_name
from fesviz.engine.state_defaults import z_scale_of
from fesviz.engine.utils.naming import strip_realization_suffix
from fesviz.units.base import Unit


class PropertySlicer(Unit):
    """The server side of the Property slicer card of a 3D view (the widget
    `fesviz_thresholds`, mounted by app/views/tools_config): its subjects and
    its drawing, asked by the shared slicer card; the view's threshold chain
    (what the session and the assistant edit); and the vertical
    exaggeration of the 3D views (the title bar's field, app/views/render_panel).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the selector, the render scheduler, the
    state batcher, the displays, the active nodes, the notifier, the app's
    events and the multi-view. The rest is named:

    - `card`: the shared slicer card, which hosts this card (units/slicer_card);
    - `axes_grid_scale(pv_view, view_id)`: the axes grid made to read true depths again (units/navigation);
    - `display_title(path, fallback)`: the name a node is shown by (app/features/node_helpers);
    - `ensure_isolate(view_id, target)`: (isolate, selector, scene) of `target`, made if none (units/slicers);
    - `nav_blocked(view_id)`: whether the view's camera is not this card's to move, a Globe's (units/navigation);
    - `occupancy`: who draws a grid in a view, composite or isolate (app/scene/occupancy, app/features/session_rows);
    - `push_grid_targets(view_id)`: the grid-scoped cards told what they act on (app/features/node_helpers);
    - `pv_view_of(view_id)`: the ParaView view of a view, or None (units/navigation);
    - `rep_card_arrays(rep_path)`: [{name, assoc, path}] of an object's ticked properties (app/features/node_helpers);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `settle_isolate(view_id, rep_path, selector, scene)`: who draws the grid, isolate or composite (units/slicers);
    - `threshold_isolate(view_id)`: (isolate, selector, scene) the chain is on, never made (units/slicers);
    - `threshold_target(view_id)`: (rep_path, selector, scene) the chain acts on (units/slicers).
    """

    # its card in a view's toolbar (units/slicer_card)
    tool = "thresholds"
    # what the card, the session, the assistant and the view's title bar call
    controllers = ("property_slicer", "threshold_add", "threshold_remove", "threshold_range", "threshold_visible",
                   "set_zscale_now", "set_zscale", "view_reset_camera")
    # per view: the vertical exaggeration
    owned_keys = {"ui_scale_z__": None}

    def __init__(self, core, *, card, axes_grid_scale, display_title, ensure_isolate, nav_blocked, occupancy,
                 push_grid_targets, pv_view_of, rep_card_arrays, rep_path_of, settle_isolate, threshold_isolate,
                 threshold_target):
        self.selector = core.selector
        self.scheduler = core.scheduler
        self.batcher = core.batcher
        self.displays = core.displays
        self.activation = core.activation
        self.notifier = core.notifier
        self.card = card
        self.axes_grid_scale = axes_grid_scale
        self.display_title = display_title
        self.ensure_isolate = ensure_isolate
        self.nav_blocked = nav_blocked
        self.occupancy = occupancy
        self.push_grid_targets = push_grid_targets
        self.pv_view_of = pv_view_of
        self.rep_card_arrays = rep_card_arrays
        self.rep_path_of = rep_path_of
        self.settle_isolate = settle_isolate
        self.threshold_isolate = threshold_isolate
        self.threshold_target = threshold_target
        # (view, object) -> (its card, the chain's entry names per branch,
        # the arrays per branch)
        self.held = {}
        # (view, object, base name) -> the multi-realization property's path
        self.realization_paths = {}
        super().__init__(core)
        card.host(self)
        publish = partial(card.publish, self.tool)
        # a property ticked or unticked, another object active or picked,
        # the chain changed elsewhere: the card reads them again
        # (app/features/node_helpers calls the listeners)
        self.ctx.slicer_listeners = list(getattr(self.ctx, "slicer_listeners", None) or []) + [publish]
        self.ctx.property_card_publish = publish
        # a realization picked in the Time & Realizations card (units/time_realization)
        self.ctx.property_card_redraw = self.redraw
        # the card opened (units/view_wiring.toggle_tool)
        self.ctx.property_card_open = self.opened

    # ---- the card ------------------------------------------------------------------------

    def property_slicer(self, edit, view_id):
        """One gesture of the Property slicer card (units/slicer_card)."""
        try:
            self.card.gesture(self.tool, edit, view_id)
        except Exception as exc:
            print(f"[fespp] property slicer error ({view_id}):", exc, flush=True)

    def context(self, view_id, extra=()):
        """(rep_path, infos, note, addable) of the card in the view: the
        object the chain acts on, the properties the card cuts on with their
        kind and values, read on the object's cells, and the ticked ones it
        could add (units/slicer_card)."""
        rep_path = self.threshold_target(view_id)[0] or ""
        if not rep_path:
            return "", {}, ("The Property slicer acts on a grid, a surface, a polyline or a point"
                            " set — none is loaded in this view."), []
        ticked = self._ticked_names(view_id, rep_path)
        held = self.held.get((view_id, rep_path))
        wanted = list(dict.fromkeys((held[0]["subjects"] if held else []) + [subject for subject in extra if subject]))
        infos = self._subject_infos(view_id, rep_path, wanted)
        note = "" if ticked or infos else ("Tick a property of this object in the tree: its values"
                                           " are what the card cuts.")
        addable = [{"value": name, "label": name} for name in ticked if name not in infos]
        return rep_path, infos, note, addable

    def _ticked_names(self, view_id, rep_path):
        """The subjects a card on `rep_path` can take: its ticked
        properties, a multi-realization property once, under its base name
        (its path kept for the realization the view shows)."""
        names = []
        for array in self.rep_card_arrays(rep_path):
            base = strip_realization_suffix(array["name"])
            if base in names:
                continue
            names.append(base)
            if base != array["name"]:
                self.realization_paths[(view_id, rep_path, base)] = array.get("path") or ""
        return names

    def _subject_infos(self, view_id, rep_path, wanted):
        """{subject: {label, kind, extent, values, labels}} of the subjects
        `wanted`, read on the object's cells: its isolate, built when a
        property is added."""
        isolate = self.ctx.grid_isolates.get((view_id, rep_path))
        if isolate is None and wanted:
            isolate = self.ensure_isolate(view_id, self.threshold_target(view_id))[0]
        infos = {}
        for subject in wanted:
            domain = isolate.array_domain(self._array_of(view_id, rep_path, subject)) if isolate is not None else None
            if domain is None:
                continue
            integer = domain["kind"] in ("Discrete", "Categorical")
            infos[subject] = {"label": subject, "kind": domain["kind"], "extent": list(domain["data_range"]),
                              "values": list(domain["unique_values"] or []) if integer else None,
                              "labels": dict(domain["labels"] or {})}
        return infos

    def _array_of(self, view_id, rep_path, subject):
        """The array the subject reads now: a multi-realization property's
        current realization, the property itself otherwise."""
        path = self.realization_paths.get((view_id, rep_path, subject))
        if not path:
            return subject
        realization = view_axes.real_for(self.state, self.tree, view_id, path)
        return suffixed_array_name(subject, realization) if realization is not None else subject

    def card_of(self, view_id, rep_path, infos):
        """The card of the object in the view: the one held while the chain
        is what it drew, else one box per branch of a chain made elsewhere,
        else empty; a property no longer ticked is no longer cut on
        (units/slicer_card)."""
        key = (view_id, rep_path)
        isolate = self.ctx.grid_isolates.get(key)
        chain = list(isolate.get_chain() or []) if isolate is not None else []
        held = self.held.get(key)
        if held is not None and (self.card.whole_shown(self.tool, view_id, rep_path)
                                 or sorted(name for branch in held[1] for name in branch)
                                 == sorted(entry["name"] for entry in chain)):
            card = held[0]
        elif chain:
            # a chain made elsewhere: one box per branch
            card = sc.from_paths(_branches_of(chain), [])
            self.held[key] = (card, [[entry["name"] for entry in chain]], None)
        else:
            card = sc.empty(())
            self.held[key] = (card, [], [])
        for subject in [subject for subject in card["subjects"] if subject not in infos]:
            sc.remove_subject(card, subject)
        return card

    def draw(self, view_id, rep_path, card, infos, live):
        """The card drawn as the view's chain; a live step only moves the
        ranges of the entries on screen (units/slicer_card)."""
        key = (view_id, rep_path)
        try:
            branches = (self._branches(view_id, rep_path, card, infos)
                        if sc.cutting(card) and not self.card.whole_shown(self.tool, view_id, rep_path) else [])
        except ValueError as exc:
            self.notifier.note(view_id, f"Property slicer: {exc}")
            return
        shape = [[array for array, _low, _high in branch] for branch in branches]
        isolate = self.ctx.grid_isolates.get(key)
        held = self.held.get(key)
        if live and isolate is not None and held is not None and held[2] == shape:
            # a step: the ranges of the entries on screen, nothing rebuilt
            for branch, names in zip(branches, held[1]):
                for (_array, low, high), name in zip(branch, names):
                    isolate.set_range(name, low, high, update=False)
            self._frame(view_id)
            return
        if isolate is None:
            if not branches:
                self.held[key] = (card, [], [])
                return
            isolate = self.ensure_isolate(view_id, self.threshold_target(view_id))[0]
            if isolate is None:
                return
        self.held[key] = (card, isolate.replace_chain(branches), shape)
        self.occupancy.settle(view_id, rep_path)
        self.push_threshold_state(view_id, isolate)
        self._frame(view_id)

    def _branches(self, view_id, rep_path, card, infos):
        """The chain branches of the card: one per product, a cut of one
        value only on a continuous property widened into its thin window; a
        card that cuts and keeps nothing gets a branch nothing passes. Each
        entry names the ARRAY its subject reads now."""
        branches = []
        products = sc.products(card, {subject: info["extent"] for subject, info in infos.items()})
        if any(not product for product in products):
            # a piece cut on nothing (its subjects constant, its ranges
            # whole) keeps everything: the object whole, no chain
            return []
        for product in products:
            branch = []
            for subject in card["subjects"]:
                if subject not in product:
                    continue
                low, high = product[subject]
                if low == high and infos[subject]["kind"] == "Continuous":
                    first, last = infos[subject]["extent"]
                    half = (float(last) - float(first)) * value_sweep.DEFAULT_WIDTH / 2.0
                    low, high = max(float(first), low - half), min(float(last), high + half)
                branch.append((self._array_of(view_id, rep_path, subject), low, high))
            if branch:
                branches.append(branch)
        if not branches and card["subjects"]:
            branches = [[(card["subjects"][0], 1.0, 0.0)]]
        return branches

    def redraw(self, view_id):
        """The card drawn again on what the view shows now — a realization
        picked in the Time & Realizations card: the chain reads the new
        array (units/time_realization calls it)."""
        rep_path, infos, _note, _addable = self.context(view_id, ())
        if not rep_path:
            return
        card = self.card_of(view_id, rep_path, infos)
        if card is not None and sc.cutting(card):
            self.draw(view_id, rep_path, card, infos, False)
        self.card.publish(self.tool, view_id)

    def opened(self, view_id):
        """The card opened (the PO, 30/10): with no box, and the view's
        active node a property of the card's object, a box with that
        property — the card starts on what the view is coloured by
        (units/view_wiring.toggle_tool calls it)."""
        rep_path, infos, _note, _addable = self.context(view_id, ())
        if not rep_path or (self.card_of(view_id, rep_path, infos) or {}).get("boxes"):
            return
        active = self.activation.path(view_id)
        if not active:
            return
        names = [strip_realization_suffix(array["name"]) for array in self.rep_card_arrays(rep_path)
                 if array.get("path") == active]
        if names:
            self.card.gesture(self.tool, {"op": "add_subject", "subject": names[0]}, view_id)

    # ---- the view's threshold chain --------------------------------------------------------

    def push_threshold_state(self, view_id, isolate):
        """The view's chain, `ui_thresholds__<vid>`; the card shows it, and
        what follows the view's cuts is told."""
        self.state[f"ui_thresholds__{view_id}"] = (
            list(isolate.get_chain() or []) if isolate is not None else [])
        self.card.publish(self.tool, view_id)
        self.lifecycle.emit("view_cuts", vid=view_id)

    def push_threshold_note(self, view_id, path=None, rep_path=None):
        """Why the Thresholds card of this view cannot add an entry right
        now, or "" when it can. The chain acts on the view's thresholdable
        representation (`threshold_target` — an IJK grid, an unstructured
        grid or a sub-representation), while the arrays the card lists are
        the ACTIVE node's: on another object they would name arrays that one
        does not have, and the add would do nothing."""
        if path is None:
            path = getattr(self.state, f"active_path__{view_id}", None) or ""
            rep_path = self.rep_path_of(path) if path else ""
        grid_path = self.threshold_target(view_id)[0]
        if not grid_path:
            note = ("Thresholds act on a grid, a surface, a polyline or a"
                    " point set — none is loaded in this view.")
        elif rep_path == grid_path:
            note = ""
        else:
            grid = self.display_title(grid_path, "the grid")
            if path:
                note = (f"Thresholds act on {grid} — "
                        f"{self.display_title(path, 'the active object')} is not"
                        " it. Click the grid, or one of its properties, in"
                        " the tree.")
            else:
                note = (f"Thresholds act on {grid}: click it, or one of its"
                        " properties, in the tree to list its arrays.")
        self.state[f"ui_thresholds_note__{view_id}"] = note
        self.push_grid_targets(view_id)

    def say_took(self, what, started, detail=""):
        """How long `what` took since `started` (time.perf_counter), with the
        VTK backend it ran on, in the session's log."""
        print(f"[fespp] {what}: {(time.perf_counter() - started) * 1000:.0f} ms"
              f"{' ' + detail if detail else ''} — VTK {_vtk_backend()}",
              flush=True)

    def threshold_add(self, payload, view_id):
        """`[array, parent]`: parent None = a new ROOT (its cells join the
        other roots', a union), an entry name = chained under it (its cells
        must also pass that one, an intersection). A bare array name chains
        under the last entry."""
        try:
            isolate, _selector, _scene = self.ensure_isolate(view_id, self.threshold_target(view_id))
            if isolate is None:
                return
            chain = isolate.get_chain() or []
            if isinstance(payload, (list, tuple)):
                array_name = payload[0] if payload else None
                parent = payload[1] if len(payload) > 1 else None
                if parent is not None and not any(entry.get("name") == parent for entry in chain):
                    parent = None
            else:
                array_name = payload
                parent = chain[-1]["name"] if chain else None
            if not array_name:
                return
            started = time.perf_counter()
            isolate.add_threshold(parent, array_name)
            self.occupancy.settle(view_id, isolate.rep_path)
            self.push_threshold_state(view_id, isolate)
            self._frame(view_id)
            # AFTER the flush, never before: VTK pipelines are lazy, so a
            # timer closed on `set_range` alone reads 0 ms and says the work
            # was free when it has simply not happened yet. What is timed
            # here is what the reader waits for — the filter AND the frame.
            self.say_took("threshold add", started, f"({array_name})")
        except Exception as exc:
            print(f"[fespp] threshold_add error ({view_id}):", exc, flush=True)

    def threshold_remove(self, name, view_id):
        """The chain's entry `name` taken out."""
        try:
            isolate, selector, scene = self.threshold_isolate(view_id)
            if isolate is None:
                return
            isolate.delete_threshold(name)
            self.occupancy.settle(view_id, isolate.rep_path)
            self.push_threshold_state(view_id, isolate)
            # nothing left for the isolate to show (no chain, full mode, no
            # NaN mask): the composite paints the block again; the slicer
            # state stays for a Slice on
            self.settle_isolate(view_id, isolate.rep_path, selector, scene)
            self._frame(view_id)
        except Exception as exc:
            print(f"[fespp] threshold_remove error ({view_id}):", exc, flush=True)

    def threshold_range(self, payload, view_id):
        """`[name, [low, high]]`: the range the entry `name` keeps."""
        try:
            isolate, _selector, _scene = self.threshold_isolate(view_id)
            if isolate is None:
                return
            name, bounds = payload
            # Not timed here: `set_range` only writes the property and
            # `scheduler.flush()` schedules a frame rather than drawing one,
            # so a timer around this would read 0 ms whatever the grid and
            # suggest the work is free. The cost of a range change lands in
            # the next frame, and that is where it would have to be measured.
            isolate.set_range(name, float(bounds[0]), float(bounds[1]))
            self.push_threshold_state(view_id, isolate)
            self._frame(view_id)
        except Exception as exc:
            print(f"[fespp] threshold_range error ({view_id}):", exc, flush=True)

    def threshold_visible(self, payload, view_id):
        """`[name, shown]`: the eye of the entry `name`."""
        try:
            isolate, _selector, _scene = self.threshold_isolate(view_id)
            if isolate is None:
                return
            name, shown = payload
            isolate.set_visible(name, bool(shown))
            self.occupancy.settle(view_id, isolate.rep_path)
            self.push_threshold_state(view_id, isolate)
            self._frame(view_id)
        except Exception as exc:
            print(f"[fespp] threshold_visible error ({view_id}):", exc, flush=True)

    # ---- the vertical exaggeration -----------------------------------------------------------

    def set_zscale_now(self, value, view_id=None):
        """The exaggeration applied NOW, not after the slider's debounce: a
        session restore needs it before a view draws anything again, or a
        reused view keeps the old one on its grid while the slider shows the
        new (04-verification D25). Rounded as the view's field shows it, no
        image between two views: linked, they share a camera."""
        try:
            z_scale = round(float(value), 2)
        except (TypeError, ValueError) as exc:
            print(f"[fespp] exaggeration refused: {value!r} ({exc})", flush=True)
            return
        if not 0.01 <= z_scale <= 100:
            print(f"[fespp] exaggeration refused: {z_scale} is not between 0.01 and 100", flush=True)
            return
        views = self._zscale_views(view_id)
        if not views:
            self.ctx.zscale_no_view = z_scale
            return
        for linked in views:
            self._apply_zscale(z_scale, linked)
        for linked in views:
            self._hook("time_depth_pins_refresh", None, linked)
        self.scheduler.flush()

    def set_zscale(self, value, view_id=None):
        """The view's slider: one commit per burst (debounced)."""
        self.batcher.schedule(f"zscale:{view_id or ''}", lambda: self.set_zscale_now(value, view_id))

    def _zscale_views(self, view_id):
        """The view named and those its camera is linked with (one camera,
        one exaggeration), or every 3D view (a document's session-wide value,
        a script)."""
        if not view_id:
            multi_view = self.multi_view()
            return [str(each) for each in (multi_view.view_ids() if multi_view is not None else [])]
        links = getattr(self.state, "view_links", None) or {}
        group, todo = [], [str(view_id)]
        while todo:
            linked = todo.pop()
            if linked not in group:
                group.append(linked)
                todo.extend(str(other) for other in links.get(linked) or ())
        return group

    def _apply_zscale(self, z_scale, view_id):
        """The vertical exaggeration of the 3D view, at once: its composite
        (main_rep.Scale), its wellheads, its camera and axes grid, and
        everything it draws outside the composite (app/scene/displays)."""
        before = z_scale_of(self.state, view_id)
        self.state[f"ui_scale_z__{view_id}"] = z_scale
        scene = (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)
        if scene is not None:
            try:
                scene.set_zscale(z_scale)
            except Exception as exc:
                print(f"[fespp] zscale error ({view_id}):", exc, flush=True)
        # Wellheads are Text reps with absolute anchors — they can't ride
        # the rep Scale, re-anchor them explicitly.
        self.selector.apply_z_scale(z_scale, view_id)
        from fesviz.app.views import camera
        # the camera and the pivot follow the data they were on, or the scene
        # slides out of the frame; a Globe view has its own (radial)
        # exaggeration and an Earth-centred camera
        if z_scale > 0 and not self.nav_blocked(view_id):
            try:
                camera.follow_z_scale(self.pv_view_of(view_id), z_scale / before)
            except Exception as exc:
                print(f"[fespp] zscale camera ({view_id}):", exc, flush=True)
        # the axes grid keeps reading true depths
        if getattr(self.state, f"ui_nav_axes_grid__{view_id}", False):
            pv_view = self.pv_view_of(view_id)
            if pv_view is not None:
                self.axes_grid_scale(pv_view, view_id)
        # everything drawn outside the composite: isolates (their threshold
        # tips included), extracts and their copies, formulas, overlays,
        # contact planes, wellheads (app/scene/displays)
        self.displays.set_zscale(z_scale, view_id)
        self.scheduler.mark_dirty(view_id)

    def view_reset_camera(self, *_args, **_kwargs):
        """The camera of the ACTIVE view reset (ptc.ResetCameraButtons: a
        view is made active by a click on it), a frame pushed to every view."""
        active_view = pvsimple.GetActiveView()
        if active_view is not None:
            try:
                from fesviz.app.views.camera import reset_camera_centered
                reset_camera_centered(active_view)
                pvsimple.Render(view=active_view)
            except Exception:
                pass
        self.controller.view_update_all()

    def _frame(self, view_id):
        """One frame of the view, drawn now."""
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()


def _branches_of(chain):
    """The visible root-to-tip branches of a chain: [(subject, low, high)]
    — a realization's array under its property's base name."""
    by_name = {entry["name"]: entry for entry in chain}
    visible = [entry for entry in chain if entry.get("visible", True)]
    parents = {entry.get("parent_name") for entry in visible}
    branches = []
    for tip in (entry for entry in visible if entry["name"] not in parents):
        path, current = [], tip
        while current is not None:
            path.append((strip_realization_suffix(current["array"]), current["low"], current["high"]))
            current = by_name.get(current.get("parent_name"))
        branches.append(list(reversed(path)))
    return branches


def _vtk_backend():
    """Which SMP backend the filters ran on, for the timing lines.

    A duration alone means nothing: the same threshold runs several times
    faster on twelve threads than on one. So every timing line carries
    the backend it was taken on, and two logs cannot be compared by
    mistake.

    Read every time, never cached: a scenario may flip the backend
    mid-run to time the same gesture both ways, and a cached tag would
    label the second timing with the first one's backend."""
    try:
        from vtkmodules.vtkCommonCore import vtkSMPTools
        return (f"{vtkSMPTools.GetBackend()}"
                f"/{vtkSMPTools.GetEstimatedNumberOfThreads()}")
    except Exception as exc:
        print("[fespp] VTK backend unreadable:", exc, flush=True)
        return "?"
