"""The Geometry slicer — the Slicers card as the shared slicer card on the I,
J and K of the view's grid, on the I, J, X, Y and Z of a surface on a 2D
grid, or on the X, Y and Z of any other object (a surface, a polyline or
point set, an unstructured grid); the same card as the Property slicer
(units/slicer_card does the gestures).

The card compiles into boxes (`engine/slicer_card.boxes`): whole indices on
an I/J/K grid, drawn by the isolate's volume crops; the scene's coordinates
otherwise, drawn by its X/Y/Z crops (engine/sources/xyz_crop: the scene
cut's filters on the object, a cell kept when it meets the box — a cut at
one value keeps the cells the plane crosses). Their union shows. A
card keeping the whole object builds no isolate — it copies the object's
cells out of the composite, seconds on a big grid, for a picture that does
not change. A live step (a drag, the player) moves the crops on screen and
nothing else.

Z is the scene's, as the axes of the view say: the file's own value on an
elevation CRS, its opposite on a depth CRS ("Z increasing downward", made
negative by the plugin); a time on a time CRS. The axes are named as the
view's CRS names them, with its units (the manager, 29/10): "Easting (m)",
"Northing (m)", "Elevation (m)" or "Time (ms)".

A slicing made elsewhere — a session read back, the assistant, the copy
from another view — reaches the card through the isolate's snapshot: when
what the isolate draws is not what the card drew, the card is read back
from it (`slicer_card.from_boxes`).

State: `ui_geometry_card__<vid>`, `ui_geometry_player__<vid>` (units/slicer_card,
units/slicer_player)."""
from functools import partial

from fesviz.engine import crs_reference
from fesviz.engine import geo
from fesviz.engine import slicer_card as sc
from fesviz.engine.blockscope.scene_crop import SCENE
from fesviz.units.base import Unit

IJK = ("i", "j", "k")
XYZ = ("x", "y", "z")
IJXYZ = ("i", "j") + XYZ


class GeometrySlicer(Unit):
    """The server side of the Geometry slicer card of a 3D view (the widget
    `fesviz_slicers`, mounted by app/views/tools_config): what it cuts — the
    object picked in its list or the active node's, else the whole scene —,
    its subjects and its drawing, asked by the shared slicer card.

    `core` (app/core/context.Core) gives the shared services: the
    controller, `ctx`, the tree, the sources, the render scheduler, the
    active nodes, the notifier and the app's events. The rest is named:

    - `card`: the shared slicer card, which hosts this card (units/slicer_card);
    - `blocks_for_rep(rep_path)`: [(dataset, flat index)] an object is drawn from (app/features/node_helpers);
    - `ensure_isolate(view_id)`: (isolate, selector, scene) of the view's grid, made when it has none (units/slicers);
    - `push_slicer_state(view_id, isolate)`: the Slicers card's state published (units/slicers);
    - `rep_bounds(rep_path)`: an object's bounds before any isolate, or None (units/navigation);
    - `settle_isolate(view_id, rep_path, selector, scene)`: who draws the grid, isolate or composite (units/slicers).
    """

    # its card in a view's toolbar (units/slicer_card)
    tool = "slicers"
    # one gesture of the card
    controllers = ("geometry_slicer",)
    events = (("view_closed", "_forget_view"),)

    def __init__(self, core, *, card, blocks_for_rep, ensure_isolate, push_slicer_state, rep_bounds,
                 settle_isolate):
        self.source_registry = core.source_registry
        self.scheduler = core.scheduler
        self.activation = core.activation
        self.notifier = core.notifier
        self.card = card
        self.blocks_for_rep = blocks_for_rep
        self.ensure_isolate = ensure_isolate
        self.push_slicer_state = push_slicer_state
        self.rep_bounds = rep_bounds
        self.settle_isolate = settle_isolate
        # (view, object) -> (its card, the boxes it drew)
        self.held = {}
        # object -> a surface's I/J point extent
        self.ij_extents = {}
        # view -> (the objects it draws, their bounds)
        self.scene_extents = {}
        # (view, object) -> the extents its card was last read with
        self.card_extents = {}
        super().__init__(core)
        card.host(self)
        publish = partial(card.publish, self.tool)
        # a new isolate of a cut scene is cut as the scene is (units/slicers
        # calls it when it makes one)
        self.ctx.scene_cut_for_isolate = self.cut_new_isolate
        # what the isolate draws changed (a session, the assistant, a copy):
        # the card shows it (units/slicers.push_slicer_state calls this)
        self.ctx.geometry_card_publish = publish
        # the card's object, the whole scene included (node_helpers names it
        # in the card's title); an object ticked or unticked changes the
        # scene's extent: the card reads it again
        self.ctx.geometry_target = self.target
        self.ctx.slicer_listeners = list(getattr(self.ctx, "slicer_listeners", None) or []) + [publish]

    # ---- one gesture ---------------------------------------------------------------------

    def geometry_slicer(self, edit, view_id):
        """One gesture of the Geometry slicer card (units/slicer_card)."""
        try:
            view_id = str(view_id)
            if ((edit or {}).get("op") != "target" and self.target(view_id) == SCENE
                    and self.activation.pinned(view_id, self.tool) != SCENE):
                # the scene once cut stays the card's object: an active node
                # clicked afterwards would show its own card over a scene
                # still cut, the card no longer saying what the view shows
                self.activation.pin(view_id, self.tool, SCENE)
            self.card.gesture(self.tool, edit, view_id)
        except Exception as exc:
            print(f"[fespp] geometry slicer error ({view_id}):", exc, flush=True)

    def _forget_view(self, vid):
        """A closed view's cards and scene bounds go. (`vid`: the event's
        keyword, app/core/lifecycle.)"""
        self.scene_extents.pop(vid, None)
        self.ij_extents.clear()
        for key in [key for key in self.held if key[0] == vid]:
            self.held.pop(key, None)
            self.card_extents.pop(key, None)

    # ---- what the card cuts ------------------------------------------------------------

    def target(self, view_id):
        """What the card cuts in the view: the object picked in its list or
        the active node's, else the whole SCENE (the PO, 29/10: "by default,
        with no active node, the card is on the scene"; 23/11: an active node
        it cannot cut, a surface, is no reason to go back to a grid)."""
        scene = self._scene_of(view_id)
        if scene is None or not scene.shown_selectors():
            return ""       # nothing drawn: nothing to cut, whatever was picked
        if self.activation.pinned(view_id, self.tool) == SCENE:
            return SCENE
        return self.activation.target_of(view_id, self.tool, fallback=False, remembered=False) or SCENE

    def targets_of(self, view_id):
        """The entries of the card's list before the objects it can cut: the
        whole scene, when the view draws something."""
        scene = self._scene_of(view_id)
        if scene is None or not scene.shown_selectors():
            return []
        return [{"value": SCENE, "label": "Whole scene"}]

    def context(self, view_id, _extra=()):
        """(rep_path, infos, note, addable) of the card in the view: its
        object and the axes it cuts along (units/slicer_card)."""
        rep_path = self.target(view_id)
        if not rep_path:
            return "", {}, ("The Geometry slicer cuts what this view draws — nothing is"
                            " drawn in it yet."), []
        if rep_path == SCENE:
            bounds = self._scene_bounds(view_id)
            if not bounds:
                return rep_path, {}, "What this view draws is being read.", []
            return rep_path, self._xyz_infos(view_id, rep_path, bounds), "", []
        _isolate, snapshot = self._snapshot(view_id, rep_path)
        if self._axes(rep_path) == IJK:
            return self._ijk_context(rep_path, snapshot)
        bounds = (snapshot or {}).get("bounds") or self.rep_bounds(rep_path)
        if not bounds:
            return rep_path, {}, "This object has no point to cut yet: it is being read.", []
        infos = {}
        if self._axes(rep_path) == IJXYZ:
            ij_extent = (snapshot or {}).get("ij_extent") or self._ij_extent(rep_path)
            infos = {axis: _index_info(axis, ij_extent, number) for number, axis in enumerate(("i", "j"))}
        infos.update(self._xyz_infos(view_id, rep_path, bounds))
        return rep_path, infos, "", []

    def _ijk_context(self, rep_path, snapshot):
        """The context of the card on an I/J/K grid: its index extent, the
        isolate's or the shared grid's."""
        extent = (snapshot or {}).get("extent")
        if not extent:
            shared = self.source_registry.get_ijk_grid(rep_path)
            extent = shared.snapshot()["extent"] if shared is not None else None
        if not extent:
            # no card on an extent not known yet: its ranges would stay
            # at 0-0 once the grid is read
            return rep_path, {}, "This grid is being read.", []
        extent = list(extent)
        return rep_path, {axis: _index_info(axis, extent, number) for number, axis in enumerate(IJK)}, "", []

    def _xyz_infos(self, view_id, rep_path, bounds):
        """The X, Y and Z subjects over `bounds`, named as the view's CRS
        names its axes."""
        return {axis: {"label": label, "kind": "Continuous",
                       "extent": [float(bounds[2 * number]), float(bounds[2 * number + 1])]}
                for number, (axis, label) in enumerate(zip(XYZ, self._xyz_labels(view_id, rep_path)))}

    def _xyz_labels(self, view_id, rep_path):
        """The axes as the CRS names them, with its units (the manager,
        29/10): "Easting (m)", "Northing (m)" in the file's order, then
        "Elevation (m)" (the scene's Z) or "Time (ms)"; X, Y and Elevation
        or Time when no CRS names them (geo.axes_grid_titles)."""
        view_crs = getattr(self.ctx, "view_crs", None)
        try:
            labels = geo.axes_grid_titles(view_crs(view_id) if view_crs is not None else None)
        except Exception as exc:
            print(f"[fespp] geometry slicer: axis names ({view_id}):", exc, flush=True)
            node_id = self.tree.find_node_id(rep_path) if rep_path != SCENE else None
            in_time = node_id is not None and crs_reference.domain_of(self.tree, node_id) == "time"
            return ("X", "Y", "Time" if in_time else "Elevation")
        # RESQML writes its axis order in lower case ("easting northing")
        return tuple(title[:1].upper() + title[1:] for title in labels)

    def _axes(self, rep_path):
        """I, J, K on an I/J/K grid; I, J, X, Y, Z on a surface drawn on its
        2D grid; X, Y, Z on anything else."""
        node_id = self.tree.find_node_id(rep_path) if rep_path else None
        kind = (self.tree.find_type(node_id) or "") if node_id is not None else ""
        if kind == "IjkGrid":
            return IJK
        if kind == "Grid2d" and self._ij_extent(rep_path):
            return IJXYZ
        return XYZ

    def _ij_extent(self, rep_path):
        """The point extent of a surface on a 2D grid, None when it is not
        drawn as one (yet)."""
        held = self.ij_extents.get(rep_path)
        if held is not None:
            return held
        try:
            blocks = self.blocks_for_rep(rep_path) or ()
        except Exception as exc:
            print(f"[fespp] geometry slicer: the surface's grid not read ({rep_path}):", exc, flush=True)
            return None
        for dataset, _flat_index in blocks:
            if dataset is not None and dataset.IsA("vtkStructuredGrid") and dataset.GetNumberOfPoints():
                extent = [int(bound) for bound in dataset.GetExtent()]
                if extent[0] <= extent[1] and extent[2] <= extent[3]:
                    self.ij_extents[rep_path] = extent
                    return extent
        return None

    def _scene_bounds(self, view_id):
        """The bounds of everything the view draws (its domain's objects),
        or None."""
        scene = self._scene_of(view_id)
        if scene is None:
            return None
        shown = frozenset(scene.shown_selectors())
        held = self.scene_extents.get(view_id)
        if held is not None and held[0] == shown:
            return held[1]
        bounds, found = [float("inf"), float("-inf")] * 3, False
        for selector in shown:
            object_bounds = self.rep_bounds(selector)
            if not object_bounds:
                continue
            for number in range(3):
                bounds[2 * number] = min(bounds[2 * number], float(object_bounds[2 * number]))
                bounds[2 * number + 1] = max(bounds[2 * number + 1], float(object_bounds[2 * number + 1]))
            found = True
        self.scene_extents[view_id] = (shown, bounds if found else None)
        return bounds if found else None

    def _snapshot(self, view_id, rep_path):
        """(isolate, its snapshot) of the object in the view, (None, None)
        without one."""
        isolate = self.ctx.grid_isolates.get((view_id, rep_path))
        return isolate, (isolate.snapshot() if isolate is not None else None)

    def _scene_of(self, view_id):
        """The composite scene of the view, or None."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    # ---- the card --------------------------------------------------------------------------

    def card_of(self, view_id, rep_path, infos):
        """The card of the object in the view: the one held while it is what
        is drawn, else read back from what the isolate draws (a slicing made
        elsewhere), else the object whole (units/slicer_card)."""
        key = (view_id, rep_path)
        axes = self._axes(rep_path)
        if not infos:
            return sc.empty(axes)
        extents = {subject: info["extent"] for subject, info in infos.items()}
        held = self.held.get(key)
        if held is not None and self.card_extents.get(key) not in (None, extents):
            # the extent changed under the card (the scene's objects read or
            # put away, a grid read after its card): the ranges that held it
            # whole hold it still
            sc.follow_extents(held[0], self.card_extents[key], extents)
        self.card_extents[key] = {subject: list(extent) for subject, extent in extents.items()}
        if rep_path == SCENE:
            # the scene's cut is the card's own: nothing else draws one
            if held is None:
                card = sc.empty(axes)
                sc.defaults(card, extents)
                held = self.held[key] = (card, [])
            return held[0]
        _isolate, snapshot = self._snapshot(view_id, rep_path)
        if held is not None and (self.card.whole_shown(self.tool, view_id, rep_path)
                                 or _drawn(snapshot) == held[1]):
            return held[0]
        drawn = _drawn(snapshot)
        if drawn:
            card = sc.from_boxes(snapshot["volumes"], snapshot["volumes_visible"], extents, subjects=axes)
        elif drawn is None:
            # cuts made elsewhere (an I/J/K grid in slice mode): one Slice box
            card = sc.from_cuts(snapshot.get("positions"), snapshot.get("visible"), extents)
            drawn = sc.boxes(card, extents)
        else:
            card = sc.empty(axes)
            sc.defaults(card, extents)
        self.held[key] = (card, drawn)
        return card

    def draw(self, view_id, rep_path, card, infos, live):
        """The card drawn: the scene cut by planes, or the object's isolate
        cut by its boxes; a live step moves the crops on screen and nothing
        else (units/slicer_card)."""
        axes = self._axes(rep_path)
        extents = {subject: info["extent"] for subject, info in infos.items()}
        if not extents:
            return
        try:
            boxes = sc.boxes(card, extents, axes, whole=True if axes == IJK else ("i", "j"))
        except ValueError as exc:
            self.notifier.note(view_id, f"Geometry slicer: {exc}")
            return
        whole = [[extents[axis][0], extents[axis][1]] for axis in axes]
        cut = (sc.cutting(card) and not self.card.whole_shown(self.tool, view_id, rep_path)
               and boxes != [whole])
        # what the card keeps: its boxes ([] keeps nothing), None the object whole
        kept = boxes if cut else None
        if rep_path == SCENE:
            self._draw_scene(view_id, card, kept, [bound for axis in axes for bound in extents[axis]], live)
        else:
            self._draw_object(view_id, rep_path, card, kept, live)

    def _draw_scene(self, view_id, card, kept, bounds, live):
        """The whole scene of the view: its composite cut by planes
        (engine/blockscope/scene_crop), live steps moving the planes; the
        isolates of the view too — a grid a card isolated is drawn by its own
        displays, not by the composite (the PO, 29/10). `kept`: the boxes
        kept, None the scene whole."""
        scene = self._scene_of(view_id)
        if scene is None:
            return
        scene.set_crop(kept, bounds, live=live)
        for (isolate_view, _rep_path), isolate in list((getattr(self.ctx, "grid_isolates", None) or {}).items()):
            if isolate_view == view_id:
                try:
                    isolate.set_scene_cut(kept, bounds, live=live)
                except Exception as exc:
                    print(f"[fespp] scene cut on an isolate ({view_id}):", exc, flush=True)
        self.held[(view_id, SCENE)] = (card, kept if kept is not None else [])
        self._frame(view_id)

    def _draw_object(self, view_id, rep_path, card, kept, live):
        """The object's isolate cut by the boxes `kept` (None: the object
        whole), built when a card cuts; a live step moves the crops on
        screen only."""
        key = (view_id, rep_path)
        isolate, snapshot = self._snapshot(view_id, rep_path)
        if kept is not None and live and isolate is not None and (snapshot or {}).get("mode") == "range":
            # a step: the crops on screen move, nothing else
            isolate.apply_volumes(kept, [True] * len(kept))
            self.held[key] = (card, kept)
            self._frame(view_id)
            return
        if kept is not None:
            isolate, _selector, _scene = self.ensure_isolate(view_id)
            if isolate is None:
                return
            isolate.apply_mode("range")
            isolate.apply_volumes(kept, [True] * len(kept))
            self.held[key] = (card, kept)
        else:
            self.held[key] = (card, [])
            if isolate is None:
                return
            isolate.apply_mode("full")
        # isolated while it cuts, a threshold or the NaN mask needs it; else
        # the composite paints the object again
        self.settle_isolate(view_id, rep_path, rep_path, self._scene_of(view_id))
        self.push_slicer_state(view_id, isolate)
        self._frame(view_id)

    def cut_new_isolate(self, view_id, isolate):
        """A new isolate of a cut scene, cut as the scene is (units/slicers
        calls it when it makes one)."""
        held = self.held.get((view_id, SCENE))
        if not held or not held[1]:
            return
        bounds = self._scene_bounds(view_id)
        if bounds:
            isolate.set_scene_cut(held[1], bounds)

    def _frame(self, view_id):
        """One frame of the view, drawn now."""
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()


def _index_info(axis, extent, number):
    """The subject of an index axis (I, J or K) over its range in `extent`."""
    return {"label": axis.upper(), "kind": "Index", "extent": [int(extent[2 * number]), int(extent[2 * number + 1])]}


def _drawn(snapshot):
    """The boxes an isolate draws ([] when it draws the whole object, None
    when it draws cuts: another slicing than the card's)."""
    if snapshot is None or snapshot.get("mode") == "full":
        return []
    if snapshot.get("mode") == "range":
        return [box for box, shown in zip(snapshot.get("volumes") or [], snapshot.get("volumes_visible") or [])
                if shown]
    return None
