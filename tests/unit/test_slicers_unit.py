"""The Slicers card's server side (units/slicers) over a fake session: what
the card, the session and the assistant call keep their names; slicing on
cuts the grid in its own view only, its block given up by the composite,
and Slice off gives it back keeping the cuts; the idle card reads the
grid's extent; a gesture acts on the cuts and the boxes as they are, the
boxes set whole get one eye each; a view copies another's slicing; the
Globe and what hosts no isolate get none; "Hide NaN cells" masks the
painting array, by default once per view, grid and property, and a code at
opacity 0 gets its grid an isolate; the Thresholds find their isolate
without making one; the view's style and its closing reach the isolate; a
controller that fails says so."""
import sys
import types
from types import SimpleNamespace

import numpy as np

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.scene.displays import Displays
from fesviz.app.scene.occupancy import Occupancy
from fesviz.engine import categorical_palette
from fesviz.engine.node_kinds import ISOLATABLE_KINDS
from fesviz.engine.tree import Tree
from fesviz.units.slicers import Slicers
from tests.unit.fake_assembly import FakeDataAssembly

# the extent of the IJK grid G: I 0-9, J 0-19, K 0-29
EXTENT = [0, 9, 0, 19, 0, 29]


class _Controller:
    """A trame controller as a unit uses it: `set(name)` binds a function,
    read back as an attribute."""

    def set(self, name):
        def bind(function):
            setattr(self, name, function)
            return function
        return bind


class _State(SimpleNamespace):
    """A trame state: names read and written at once, as attributes or as
    items; `change` keeps who watches which keys, in order."""

    def __setitem__(self, key, value):
        setattr(self, key, value)

    def __getitem__(self, key):
        return getattr(self, key, None)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function))
            return function
        return bind


class _Scheduler:
    """The render scheduler: the views marked, the frames drawn; its flush
    listeners run before each frame, as the real one's do."""

    def __init__(self):
        self.listeners, self.dirty, self.frames = [], set(), []

    def add_flush_listener(self, listener):
        self.listeners.append(listener)

    def mark_dirty(self, view_id):
        self.dirty.add(view_id)

    def flush(self):
        dirty, self.dirty = sorted(self.dirty), set()
        if not dirty:
            return
        for listener in self.listeners:
            listener(dirty)
        self.frames.append(dirty)


class _Scene:
    """A 3D view's composite: the array painting each block, the blocks
    shown, the blocks it gave up to an isolate."""

    def __init__(self, painted, shown):
        self.block_state = {selector: SimpleNamespace(color_array=array, assoc="CELLS")
                            for selector, array in painted.items()}
        self.shown = set(shown)
        self.isolated = set()

    def shown_selectors(self):
        return set(self.shown)

    def set_isolated(self, selector, isolated):
        (self.isolated.add if isolated else self.isolated.discard)(selector)

    def scoped_lut(self, array):
        return f"lut of {array}"

    def resync_bars(self):
        pass


class GlobeScene(_Scene):
    """The Globe view's scene (named as the real one: the NaN box reads it)."""


class _Isolate:
    """engine/sources/grid_isolate.GridIsolate as the slicers drive it: its
    slicing as plain data, its paint and its mask, shown or hidden by the
    occupancy alone. The reader gives the grid N no source."""

    def __init__(self, source, tree, *, view_id, clone, pv_view, lut_for, shown_by=None):
        self._view_id, self.tree, self.clone, self.pv_view = view_id, tree, clone, pv_view
        self.node_id, self.source, self.mode, self.shown = None, None, "full", None
        self.range = {axis: [] for axis in "ijk"}
        self.volumes, self.volumes_visible = [], []
        self.positions = {axis: [] for axis in "ijk"}
        self.visible = {axis: [] for axis in "ijk"}
        self.colour, self.mask = None, (None, False, ())

    @property
    def rep_path(self):
        return self.tree.find_path(self.node_id) or "" if self.node_id is not None else ""

    def _ijk(self):
        return self.node_id is not None and self.tree.find_type(self.node_id) == "IjkGrid"

    def set_node_id(self, node_id):
        self.node_id = node_id
        self.source = "crops" if node_id is not None and self.tree.find_title(node_id) != "N" else None
        if self._ijk():
            self.range = {"i": EXTENT[0:2], "j": EXTENT[2:4], "k": EXTENT[4:6]}

    def snapshot(self):
        return {"mode": self.mode, "extent": list(EXTENT) if self._ijk() else [],
                "range": {axis: list(bounds) for axis, bounds in self.range.items()},
                "volumes": [[list(bounds) for bounds in box] for box in self.volumes],
                "volumes_visible": list(self.volumes_visible),
                "positions": {axis: list(cuts) for axis, cuts in self.positions.items()},
                "visible": {axis: list(eyes) for axis, eyes in self.visible.items()}}

    def apply_mode(self, mode):
        self.mode = mode or self.mode

    def set_volume_range(self, axis, bounds):
        self.range[axis] = [int(bounds[0]), int(bounds[1])]

    def apply_volumes(self, volumes, visible):
        self.volumes = [list(map(list, box)) for box in volumes or []]
        self.volumes_visible = list(visible or [])

    def apply_slice_positions(self, cuts_i, cuts_j, cuts_k):
        self.positions = {"i": list(cuts_i), "j": list(cuts_j), "k": list(cuts_k)}

    def apply_slice_visibility(self, eyes_i, eyes_j, eyes_k):
        self.visible = {"i": list(eyes_i or []), "j": list(eyes_j or []), "k": list(eyes_k or [])}

    def set_color(self, assoc, array):
        self.colour = (assoc, array)

    def clear_colors(self):
        self.colour = None

    def set_cell_mask(self, array, nan=False, codes=()):
        mask = (array, bool(nan), tuple(codes))
        changed, self.mask = mask != self.mask, mask
        return changed

    @property
    def hide_nan_hidden(self):
        return 12 if self.mask[1] else 0

    def needs_isolation(self):
        return self.mode != "full" or self.mask[1] or bool(self.mask[2])

    def show(self):
        self.shown = True

    def hide_all(self):
        self.shown = False


class _Dataset:
    """A block of a grid as read: its cell arrays."""

    def __init__(self, **arrays):
        self.arrays = {name: np.asarray(values, dtype=float) for name, values in arrays.items()}

    def GetCellData(self):
        return SimpleNamespace(GetArray=self.arrays.get)

    def GetAddressAsString(self, _class_name):
        return hex(id(self))

    def GetMTime(self):
        return 1


def _tree():
    """An IJK grid G, an unstructured grid U, a wellbore W and an IJK grid N
    the reader gives no source: the tree and {name: path}."""
    assembly = FakeDataAssembly()
    paths = {}
    for name, kind in (("G", "IjkGrid"), ("U", "UnstructuredGrid"), ("W", "Wellbore"), ("N", "IjkGrid")):
        paths[name] = assembly.GetNodePath(assembly.add_node_with_attrs(f"_{name}", 0, title=name, type=kind))
    return Tree(assembly), paths


def _session(monkeypatch):
    """The slicers of the 3D views view_1 and view_2 and of the Globe view
    globe_1: view_1's composite paints G by PORO and U by FACIES (whose
    table hides the code 3), both shown; the Slicers of every view act on
    G, the Thresholds of view_1 on U; view_3 has no grid."""
    tree, paths = _tree()
    grid, ugrid = paths["G"], paths["U"]
    scenes = {"view_1": _Scene({grid: "PORO", ugrid: "FACIES"}, (grid, ugrid)),
              "view_2": _Scene({grid: "PORO"}, (grid,)), "globe_1": GlobeScene({grid: "PORO"}, (grid,))}
    targets = {(view_id, "slicers"): grid for view_id in scenes}
    targets[("view_1", "thresholds")] = ugrid
    hidden = {"lut of FACIES": (3.0,)}
    monkeypatch.setattr(categorical_palette, "hidden_codes", lambda lut: hidden.get(lut, ()))
    isolates = types.ModuleType("fesviz.engine.sources.grid_isolate")
    isolates.GridIsolate = _Isolate
    monkeypatch.setitem(sys.modules, isolates.__name__, isolates)
    numpy_support = types.ModuleType("vtkmodules.util.numpy_support")
    numpy_support.vtk_to_numpy = lambda array: array
    for name, module in (("vtkmodules", types.ModuleType("vtkmodules")),
                         ("vtkmodules.util", types.ModuleType("vtkmodules.util")),
                         ("vtkmodules.util.numpy_support", numpy_support)):
        monkeypatch.setitem(sys.modules, name, module)
    state = _State(watchers=[], ui_loaded_rep_paths=[grid, ugrid], ui_rep_style__view_1="Wireframe")
    told = SimpleNamespace(targets=[], published=[], cuts=[], scene_cuts=[])
    ctx = SimpleNamespace(blockscope_scenes=scenes, geometry_card_publish=told.published.append,
                          scene_cut_for_isolate=lambda view_id, isolate: told.scene_cuts.append((view_id, isolate)))
    lifecycle = Lifecycle()
    lifecycle.on("view_cuts", lambda vid: told.cuts.append(vid), name="probe")
    shared = {grid: SimpleNamespace(snapshot=lambda: {"extent": list(EXTENT)})}
    core = SimpleNamespace(
        state=state, controller=_Controller(), ctx=ctx, tree=tree, lifecycle=lifecycle,
        multi_view=lambda: SimpleNamespace(get_pv_view=lambda view_id: f"render view {view_id}"),
        source_registry=SimpleNamespace(get_ijk_grid=shared.get), active_data_source="the reader",
        view_resources=SimpleNamespace(get=lambda view_id: SimpleNamespace(
            clone=f"clone of {view_id}", get_or_create_lut=lambda name: f"lut of {name}")),
        scheduler=_Scheduler(), activation=SimpleNamespace(target_of=lambda view_id, tool: targets.get((view_id, tool), "")),
        displays=Displays())
    occupancy = Occupancy(scenes.get, lambda view_id, rep_path: ctx.grid_isolates.get((view_id, rep_path)),
                          lambda view_id, selector: False)
    armed = set()
    unit = Slicers(core, isolatable=ISOLATABLE_KINDS,
                   globe_scene=lambda view_id: scenes[view_id] if isinstance(scenes.get(view_id), GlobeScene) else None,
                   push_grid_targets=told.targets.append, slicer_armed=armed, occupancy=occupancy)

    def frame(view_id):
        core.scheduler.mark_dirty(view_id)
        core.scheduler.flush()

    def watcher(keys):
        return next(function for watched, function in state.watchers if watched == keys)

    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=state, ctx=ctx, scene=scenes["view_1"],
                           scenes=scenes, paths=paths, grid=grid, ugrid=ugrid, told=told, armed=armed, hidden=hidden,
                           frames=core.scheduler.frames, frame=frame, watcher=watcher)


# ---- the names -------------------------------------------------------------------------

def test_what_the_card_the_session_and_the_assistant_call_keep_their_names(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(vars(session.call)) == sorted([
        "slicer_mode", "slicer_range", "slicer_positions", "slicer_visibility", "slicer_volumes",
        "slicer_copy_from", "slicer_volumes_visible", "slicer_volume_visible", "slicer_edit"])
    assert [keys for keys, _watcher in session.state.watchers] == [("ui_loaded_rep_paths",)]
    assert {event: session.core.lifecycle.subscribers(event) for event in EVENTS
            if session.core.lifecycle.subscribers(event)} == {"view_closed": ["_nan_defaults_closed"],
                                                              "view_cuts": ["probe"]}
    # its key is per view: nothing is written as it is made
    assert sorted(vars(session.state)) == ["ui_loaded_rep_paths", "ui_rep_style__view_1", "watchers"]
    assert (session.ctx.grid_isolates, session.ctx.grid_hide_nan, session.ctx.grid_nan_shown) == ({}, {}, set())
    assert len(session.core.scheduler.listeners) == 1


# ---- slicing on, slicing off ----------------------------------------------------------------

def test_slicing_on_cuts_the_grid_in_its_own_view_only(monkeypatch):
    session = _session(monkeypatch)
    grid = session.grid
    session.call.slicer_mode("range", "view_1")
    isolate = session.ctx.grid_isolates[("view_1", grid)]
    # built on the view's clone, painted and drawn as the composite draws the grid
    assert (isolate.clone, isolate.pv_view, isolate.rep_style) == ("clone of view_1", "render view view_1", "Wireframe")
    assert isolate.colour == ("CELLS", "PORO") and isolate.after_show == session.scene.resync_bars
    assert session.core.displays.get("view_1", f"isolate:{grid}").kind == "isolate"
    assert session.told.scene_cuts == [("view_1", isolate)]
    # the composite gives the block up to it
    assert isolate.mode == "range" and isolate.shown is True and session.scene.isolated == {grid}
    card = session.state.ui_slicers__view_1
    assert (card["mode"], card["has_grid"], card["range_k"], card["volumes"]) == ("range", True, [0, 29], [])
    # the cards, the Geometry slicer's card and what follows the cuts are told, one frame drawn
    assert session.told.targets == session.told.published == session.told.cuts == ["view_1"]
    assert session.frames == [["view_1"]]
    session.call.slicer_mode("slice", "view_1")
    assert session.ctx.grid_isolates == {("view_1", grid): isolate} and isolate.mode == "slice"
    assert session.scenes["view_2"].isolated == set() and "ui_slicers__view_2" not in vars(session.state)


def test_slice_off_gives_the_grid_back_and_keeps_its_cuts(monkeypatch):
    session = _session(monkeypatch)
    grid, call = session.grid, session.call
    call.slicer_mode("slice", "view_1")
    call.slicer_positions(["k", [3, 9]], "view_1")
    call.slicer_visibility(["k", [True, 0]], "view_1")
    session.armed.add(("view_1", grid))
    call.slicer_mode("full", "view_1")
    isolate = session.ctx.grid_isolates[("view_1", grid)]
    assert isolate.mode == "full" and isolate.positions["k"] == [3, 9] and isolate.visible["k"] == [True, False]
    assert session.scene.isolated == set() and isolate.shown is False, "the composite paints it again"
    assert session.armed == set()
    card = session.state.ui_slicers__view_1
    assert (card["mode"], card["positions_k"], card["vis_k"]) == ("full", [3, 9], [True, False])
    call.slicer_mode("slice", "view_1")
    assert session.ctx.grid_isolates[("view_1", grid)] is isolate and session.scene.isolated == {grid}
    assert session.state.ui_slicers__view_1["positions_k"] == [3, 9]


def test_the_idle_card_reads_the_grid_s_extent_and_its_switch_the_armed_card(monkeypatch):
    session = _session(monkeypatch)
    session.unit.push_slicer_state("view_1")
    card = session.state.ui_slicers__view_1
    assert list(card) == [
        "mode", "has_grid", "range_i", "range_j", "range_k", "slice_range_i", "slice_range_j", "slice_range_k",
        "positions_i", "positions_j", "positions_k", "vis_i", "vis_j", "vis_k", "volume_visible", "volumes",
        "volumes_visible"]
    assert card == {"mode": "full", "has_grid": True, "range_i": [0, 9], "range_j": [0, 19], "range_k": [0, 29],
                    "slice_range_i": [0, 9], "slice_range_j": [0, 19], "slice_range_k": [0, 29],
                    "positions_i": [], "positions_j": [], "positions_k": [], "vis_i": [], "vis_j": [], "vis_k": [],
                    "volume_visible": True, "volumes": [[[0, 9], [0, 19], [0, 29]]], "volumes_visible": [True]}
    assert session.ctx.grid_isolates == {}, "showing the card builds nothing"
    session.armed.add(("view_1", session.grid))
    session.unit.push_slicer_state("view_1")
    assert session.state.ui_slicers__view_1["mode"] == "range"
    session.unit.push_slicer_state("view_3")
    card = session.state.ui_slicers__view_3
    assert (card["has_grid"], card["range_i"], card["volumes"]) == (False, [0, 0], [[[0, 0], [0, 0], [0, 0]]])
    assert session.told.cuts == ["view_1", "view_1", "view_3"]


# ---- one gesture, the whole state ---------------------------------------------------------------

def test_a_gesture_acts_on_the_cuts_as_they_are(monkeypatch, capsys):
    session = _session(monkeypatch)
    call = session.call
    call.slicer_edit({"op": "add_cut", "axis": "k", "at": 4}, "view_1")
    call.slicer_edit({"op": "add_cut", "axis": "k", "at": 8}, "view_1")
    isolate = session.ctx.grid_isolates[("view_1", session.grid)]
    assert isolate.mode == "slice" and isolate.positions["k"] == [4, 8] and isolate.visible["k"] == [True, True]
    call.slicer_edit({"op": "toggle_cut", "axis": "k", "idx": 0, "value": 4}, "view_1")
    assert isolate.visible["k"] == [False, True]
    # a drag sends its position again and again: the first send moves the cut
    call.slicer_edit({"op": "set_cut", "axis": "k", "idx": 1, "value": 12}, "view_1")
    frames = len(session.frames)
    call.slicer_edit({"op": "set_cut", "axis": "k", "idx": 1, "value": 12}, "view_1")
    assert isolate.positions["k"] == [4, 12] and len(session.frames) == frames
    # a cut whose index moved under the card is found by its value
    call.slicer_edit({"op": "del_cut", "axis": "k", "idx": 1, "value": 4}, "view_1")
    assert isolate.positions["k"] == [12] and isolate.visible["k"] == [True]
    for nothing in ({"op": "del_cut", "axis": "k", "idx": 5, "value": 99}, {"op": "add_cut", "axis": "x"},
                    {"op": "spin"}):
        call.slicer_edit(nothing, "view_1")
    assert isolate.positions["k"] == [12] and len(session.frames) == frames + 1
    assert "[fespp] slicer_edit (view_1): unknown gesture 'spin'" in capsys.readouterr().out
    card = session.state.ui_slicers__view_1
    assert (card["mode"], card["positions_k"], card["vis_k"]) == ("slice", [12], [True])


def test_a_gesture_acts_on_the_boxes_as_they_are(monkeypatch, capsys):
    session = _session(monkeypatch)
    call = session.call
    first, second = [[0, 4], [0, 9], [0, 9]], [[5, 9], [0, 19], [0, 29]]
    call.slicer_edit({"op": "add_volume", "box": first}, "view_1")
    call.slicer_edit({"op": "add_volume", "box": second}, "view_1")
    isolate = session.ctx.grid_isolates[("view_1", session.grid)]
    assert isolate.mode == "range" and isolate.volumes == [first, second] and isolate.volumes_visible == [True, True]
    call.slicer_edit({"op": "toggle_volume", "idx": 1, "box": second}, "view_1")
    assert isolate.volumes_visible == [True, False]
    call.slicer_edit({"op": "set_volume", "idx": 0, "box": [[1, 4], [0, 9], [0, 9]]}, "view_1")
    # a box whose index moved under the card is found by its value
    call.slicer_edit({"op": "del_volume", "idx": 0, "box": second}, "view_1")
    assert isolate.volumes == [[[1, 4], [0, 9], [0, 9]]] and isolate.volumes_visible == [True]
    call.slicer_edit({"op": "add_volume", "box": [[0], [0, 9]]}, "view_1")
    assert "[fespp] slicer_edit: not a box [[0], [0, 9]]" in capsys.readouterr().out
    assert session.state.ui_slicers__view_1["volumes"] == [[[1, 4], [0, 9], [0, 9]]]


def test_the_boxes_set_whole_get_one_eye_each(monkeypatch):
    session = _session(monkeypatch)
    call = session.call
    call.slicer_volumes([[[0, 4], [0, 9], [0, 9]], "no box", [[5, 9], ["10", 19], [0, 29]]], "view_1")
    isolate = session.ctx.grid_isolates[("view_1", session.grid)]
    boxes = [[[0, 4], [0, 9], [0, 9]], [[5, 9], [10, 19], [0, 29]]]
    assert isolate.mode == "range" and isolate.volumes == boxes and isolate.volumes_visible == [True, True]
    frames = len(session.frames)
    call.slicer_volumes(boxes, "view_1")
    assert len(session.frames) == frames, "the boxes it has: nothing to draw"
    call.slicer_volumes_visible([0], "view_1")
    assert isolate.volumes_visible == [False, True], "a box with no flag is shown"
    card = session.state.ui_slicers__view_1
    assert (card["volumes_visible"], card["volume_visible"]) == ([False, True], False)
    call.slicer_range(["i", [2, 5]], "view_1")
    assert isolate.volumes == [[[2, 5], [0, 19], [0, 29]]] and isolate.range["i"] == [2, 5]
    call.slicer_volume_visible(1, "view_1")
    assert isolate.volumes_visible == [True]
    # every box deleted is a state too: nothing renders
    call.slicer_volumes([], "view_1")
    assert isolate.volumes == [] and session.state.ui_slicers__view_1["volumes"] == []


def test_a_view_copies_another_view_s_slicing(monkeypatch):
    session = _session(monkeypatch)
    call = session.call
    call.slicer_volumes([[[0, 4], [0, 9], [0, 9]]], "view_2")
    call.slicer_volumes_visible([False], "view_2")
    call.slicer_copy_from("view_2", "view_1")
    mine = session.ctx.grid_isolates[("view_1", session.grid)]
    assert (mine.mode, mine.volumes, mine.volumes_visible) == ("range", [[[0, 4], [0, 9], [0, 9]]], [False])
    # a view that does not slice turns this one off
    call.slicer_mode("full", "view_2")
    call.slicer_copy_from("view_2", "view_1")
    assert mine.mode == "full" and session.state.ui_slicers__view_1["mode"] == "full"
    frames = len(session.frames)
    call.slicer_copy_from("view_1", "view_1")
    call.slicer_copy_from("", "view_1")
    assert len(session.frames) == frames


def test_the_globe_and_what_hosts_no_isolate_get_none(monkeypatch):
    session = _session(monkeypatch)
    paths, unit = session.paths, session.unit
    session.call.slicer_mode("range", "globe_1")
    session.call.slicer_mode("range", "view_3")
    assert unit.ensure_isolate("globe_1") == (None, None, None) and unit.hide_nan_grids("globe_1") == []
    for name in ("W", "N"):
        assert unit.ensure_isolate("view_1", (paths[name], paths[name], session.scene)) == (None, None, None)
    assert session.ctx.grid_isolates == {} and session.core.displays.entries() == [] and session.frames == []


# ---- what the colours ask of the isolate ------------------------------------------------------

def test_hide_nan_cells_masks_the_painting_array_and_says_when_it_cannot(monkeypatch, capsys):
    session = _session(monkeypatch)
    grid, unit = session.grid, session.unit
    assert unit.hide_nan_set("view_1", grid, True, auto=True) is True
    isolate = session.ctx.grid_isolates[("view_1", grid)]
    assert session.ctx.grid_hide_nan == {("view_1", grid): {"on": True, "auto": True}}
    assert isolate.mask == ("PORO", True, ()) and session.scene.isolated == {grid}
    # Slice off leaves the grid isolated: its mask lives there
    session.call.slicer_mode("full", "view_1")
    assert session.scene.isolated == {grid}
    assert unit.hide_nan_set("view_1", grid, False) is True
    assert session.ctx.grid_hide_nan == {} and isolate.mask == ("PORO", False, ())
    assert session.scene.isolated == set()
    assert unit.hide_nan_set("view_1", session.paths["W"], True) is False
    assert session.ctx.grid_hide_nan == {}
    assert "cannot be isolated in view_1" in capsys.readouterr().out
    assert [rep_path for rep_path, _selector, _entry in unit.hide_nan_grids("view_1", "PORO_real_2")] == [grid]


def test_nan_cells_are_hidden_by_default_once_and_stay_shown_when_unticked(monkeypatch, capsys):
    session = _session(monkeypatch)
    grid, ctx = session.grid, session.ctx
    ctx.assembly_index = SimpleNamespace(
        datasets=lambda rep_path: [(_Dataset(PORO=[0.1, float("nan")]), 0)] if rep_path == grid else [])
    session.frame("view_1")
    assert ctx.grid_hide_nan == {("view_1", grid): {"on": True, "auto": False}}
    assert ctx.grid_isolates[("view_1", grid)].mask == ("PORO", True, ())
    assert "journal hide NaN cells (view_1): G painted by PORO, its NaN cells hidden by default (12 cell(s)" \
        in capsys.readouterr().out
    # unticked by hand (the Colormap card): the next frames leave them shown
    session.unit.hide_nan_set("view_1", grid, False)
    ctx.grid_nan_shown.add(("view_1", grid))
    session.frame("view_1")
    assert ctx.grid_hide_nan == {}
    # unloaded, then read again: hidden by default again
    loads = session.watcher(("ui_loaded_rep_paths",))
    loads(ui_loaded_rep_paths=[session.ugrid])
    assert ctx.grid_nan_shown == set()
    loads(ui_loaded_rep_paths=[grid, session.ugrid])
    session.frame("view_1")
    assert ctx.grid_hide_nan[("view_1", grid)]["on"] is True
    # a view closed forgets what it was told
    ctx.grid_nan_shown.add(("view_1", grid))
    session.core.lifecycle.emit("view_closed", vid="view_1")
    assert ctx.grid_nan_shown == set()


def test_a_code_at_opacity_0_gives_the_grid_painted_by_it_an_isolate(monkeypatch):
    session = _session(monkeypatch)
    ugrid = session.ugrid
    session.unit.codes_mask_sync("view_1")
    assert list(session.ctx.grid_isolates) == [("view_1", ugrid)]
    isolate = session.ctx.grid_isolates[("view_1", ugrid)]
    assert isolate.mask == ("FACIES", False, (3.0,)) and session.scene.isolated == {ugrid}
    # every code shown again: the isolate follows its table and gives the grid back
    session.hidden.clear()
    session.unit.codes_mask_sync("view_1", "FACIES")
    assert isolate.mask == ("FACIES", False, ()) and session.scene.isolated == set()


# ---- the other cards, the view -------------------------------------------------------------------

def test_the_thresholds_find_their_grid_s_isolate_and_never_make_one(monkeypatch):
    session = _session(monkeypatch)
    unit, ugrid, scene = session.unit, session.ugrid, session.scene
    assert unit.slicer_grid("view_1") == (session.grid, session.grid, scene)
    assert unit.threshold_target("view_1") == (ugrid, ugrid, scene)
    assert unit.threshold_isolate("view_1") == (None, ugrid, scene) and session.ctx.grid_isolates == {}
    isolate = unit.ensure_isolate("view_1", unit.threshold_target("view_1"))[0]
    assert unit.threshold_isolate("view_1") == (isolate, ugrid, scene)
    # made, it waits for the card that made it to settle who draws the grid
    assert session.scene.isolated == set() and isolate.mask == ("FACIES", False, (3.0,))
    unit.settle_isolate("view_1", "", "", scene)
    assert session.scene.isolated == set()
    unit.settle_isolate("view_1", ugrid, ugrid, scene)
    assert session.scene.isolated == {ugrid} and isolate.shown is True


def test_the_view_s_style_and_its_closing_reach_the_isolate(monkeypatch):
    session = _session(monkeypatch)
    grid = session.grid
    session.call.slicer_mode("range", "view_1")
    session.unit.hide_nan_set("view_1", grid, True)
    isolate = session.ctx.grid_isolates[("view_1", grid)]
    session.core.displays.set_style("view_1", "Points")
    session.core.displays.set_zscale(3.0, "view_1")
    assert isolate.rep_style == "Points" and session.scene.isolated == {grid}
    session.core.displays.close_view("view_1")
    assert session.ctx.grid_isolates == {} and session.ctx.grid_hide_nan == {} and isolate.node_id is None


def test_a_controller_that_fails_says_so_and_raises_nothing(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.call.slicer_range("k", "view_1")
    session.call.slicer_edit({"op": "add_cut", "axis": "k", "at": "deep"}, "view_1")
    said = capsys.readouterr().out
    assert "[fespp] slicer_range error (view_1):" in said and "[fespp] slicer_edit error (view_1):" in said
    assert session.frames == []
