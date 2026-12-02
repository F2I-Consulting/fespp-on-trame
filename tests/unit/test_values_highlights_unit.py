"""What lights cells in a view (units/values_highlights) over a fake
session: the names the Values view and the assistant call; rows of a grid
light their cells and are held as the view's selection, no rows put the
highlight out, rows that are no place in the view light nothing; a marker
frame's and a part's rows light the cells drawn for them, a point set's rows
are held as points; a log's samples are lit on its graph and bring the log
views to them; "highlight where" lights the matches of the active property
(a formula's too) and says their count, past the cap none; the cells the wells
cross are lit, in a zone of a property or not; a selection by value is held
like a pick's.

The matching's pure helpers are app/boot's; boot itself needs ParaView, so
they are compiled here from its source alone."""
import ast
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np

import fesviz
from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.scene import selection_sources
from fesviz.app.scene.selection import Selection
from fesviz.engine import log_track
from fesviz.engine import node_facts
from fesviz.engine import property_values
from fesviz.engine import source_resolver
from fesviz.engine import stats_supports
from fesviz.units import values_highlights as unit_module
from fesviz.units.values_highlights import ValuesHighlights
from tests.unit.test_colormap_unit import Journal, State
from tests.unit.test_view_doors_unit import Controller

GRID = "/data/_gridfolder_1/_grid_1"
PORO = "/data/_gridfolder_1/_propsfolder_2/_poro_3"
NTG = "derived://" + GRID + "#ntg"
CLOUD = "/data/_pointsfolder_4/_points_4"
LOG = "/data/_wellfolder_5/_frame_6/_gr_7"
FRAME = "/data/_wellfolder_5/_frame_6"
TRAJECTORY = "/data/_wellfolder_5/_traj_8"


def boot_helpers(cap=None):
    """app/boot's pure helpers of the highlights, compiled from its source;
    `cap` stands for HIGHLIGHT_MAX_IDS."""
    source = (Path(fesviz.__file__).parent / "app" / "boot.py").read_text(encoding="utf-8")
    wanted = {"HIGHLIGHT_MAX_IDS", "highlight_plan", "well_path_samples", "composite_id_triplets"}
    body = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and node.name in wanted:
            body.append(node)
        elif isinstance(node, ast.Assign) and any(getattr(target, "id", "") in wanted for target in node.targets):
            if cap is not None:
                node.value = ast.Constant(cap)
            body.append(node)
    module = ModuleType("fesviz.app.boot")
    exec(compile(ast.fix_missing_locations(ast.Module(body=body, type_ignores=[])), "boot.py", "exec"),
         module.__dict__)
    return module


class _Block:
    """A dataset of a node: its cells (and points), its columns, a point set
    or not; a grid's block a column of unit cells down from `top`."""

    def __init__(self, cells, points=None, cloud=False, columns=None, top=0.0):
        self.cells, self.points = cells, points if points is not None else cells
        self.cloud, self.columns, self.top = cloud, columns or {}, top

    def GetNumberOfCells(self):
        return self.cells

    def GetNumberOfPoints(self):
        return self.points

    def find(self, point):
        x, y, z = point
        inside = 0.0 <= x < 1.0 and 0.0 <= y < 1.0 and self.top - self.cells < z <= self.top
        return int(self.top - z) if inside else -1


class _Locator:
    def SetDataSet(self, dataset):
        self.dataset = dataset

    def BuildLocator(self):
        pass

    def FindCell(self, point):
        return self.dataset.find(point)


class _Line:
    """A trajectory's block: its points, one line cell through them."""

    def __init__(self, points):
        self.points = points

    def GetNumberOfPoints(self):
        return len(self.points)

    def GetPoints(self):
        return SimpleNamespace(GetData=lambda: self.points) if self.points else None

    def GetNumberOfCells(self):
        return 1

    def GetCell(self, index):
        ids = list(range(len(self.points)))
        return SimpleNamespace(GetCellDimension=lambda: 1, GetPointIds=lambda: SimpleNamespace(
            GetNumberOfIds=lambda: len(ids), GetId=lambda at: ids[at]))


def _session(monkeypatch, cap=None, tree=None, **values):
    """The highlights of a session whose view_1 reads the grid's PORO (two
    blocks of 3 cells, flats 4 and 5) and whose log views are log_1 and
    log_2."""
    values.setdefault("ui_node_values_by_view", {})
    journal = Journal()
    monkeypatch.setitem(sys.modules, "fesviz.app.boot", boot_helpers(cap))
    monkeypatch.setitem(sys.modules, "vtkmodules.vtkCommonDataModel", SimpleNamespace(vtkStaticCellLocator=_Locator))
    monkeypatch.setitem(sys.modules, "vtkmodules.util.numpy_support",
                        SimpleNamespace(vtk_to_numpy=lambda data: np.asarray(data, dtype=float)))
    monkeypatch.setattr(unit_module, "pvsimple", SimpleNamespace(
        SelectCompositeDataIDs=lambda **selected: journal.note("SelectCompositeDataIDs", sorted(selected.items()))))
    monkeypatch.setattr(unit_module, "servermanager", SimpleNamespace(_getPyProxy=lambda source: f"proxy of {source}"))
    monkeypatch.setattr(unit_module, "block_column", lambda blocks, association, name, component=None, ghosts=True: (
        np.concatenate([np.asarray(block.columns[name], dtype=float) for block, _flat in blocks])))
    monkeypatch.setattr(selection_sources, "is_point_cloud", lambda dataset: dataset.cloud)
    monkeypatch.setattr(property_values, "component_choice", lambda state, path: None)
    monkeypatch.setattr(node_facts, "sampled_logs", lambda tree, path, by_samples: [])
    poro = [0.1, 0.3, np.nan, 0.25, 0.05, 0.4]
    grid = [(_Block(3, columns={"PORO": poro[:3], "vtkGhostType": [0, 0, 0]}), 4),
            (_Block(3, top=-3.0, columns={"PORO": poro[3:], "vtkGhostType": [0, 32, 0]}), 5)]
    nodes = {"view_1": (grid, "CELLS", ["PORO"], "")}
    paths = {"view_1": PORO}
    reps = {GRID: grid, TRAJECTORY: [(_Line([(0.5, 0.5, -0.5), (0.5, 0.5, -5.5)]), 9)]}
    selection = Selection()
    core = SimpleNamespace(
        state=State(journal, **values), controller=Controller(journal), ctx=SimpleNamespace(),
        tree=tree, lifecycle=Lifecycle(), selection=selection, source_registry="registry",
        multi_view=lambda: SimpleNamespace(panel_ids_of_kind=lambda kind: ["log_1", "log_2"] if kind == "welllog" else []),
        activation=SimpleNamespace(values_path=lambda view_id: paths.get(view_id, "")),
        active_data_source=SimpleNamespace(get_display_source=lambda: "source"),
        scheduler=SimpleNamespace(mark_all_dirty=lambda: journal.note("mark_all_dirty"),
                                  flush=lambda: journal.note("flush")))
    blocks = SimpleNamespace(of_view_node=lambda view_id: nodes.get(view_id, (None, "CELLS", [], "No block.")),
                             of_rep=lambda rep_path: list(reps.get(rep_path, [])),
                             rep_path_of=lambda path: GRID if path in (GRID, PORO, NTG) else None)

    def noted(name):
        return lambda *args, **kwargs: journal.note(name, *args, *sorted(kwargs.items()))

    def own_selection(view_id):
        selection.owner_vid = view_id
        journal.note("own_selection", view_id)
    unit = ValuesHighlights(
        core, blocks=blocks, clear_selection_of=noted("clear_selection_of"),
        derived_array_name=lambda path: "ƒ " + path.rsplit("#", 1)[-1], drop_block_highlight=noted("drop_block_highlight"),
        is_property_path=lambda path: path in (PORO, NTG, LOG), own_selection=own_selection,
        publish_cell_counts=noted("publish_cell_counts"), real_idx_for=lambda view_id, path: 0,
        say_took=lambda what, started, detail: journal.note("say_took", what, detail))
    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=core.state, journal=journal,
                           selection=selection, nodes=nodes, paths=paths, grid=grid, reps=reps)


def _notes(session, *names):
    return [entry for entry in session.journal if entry[0] in names]


def test_the_names_the_values_view_and_the_assistant_call(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == [
        "highlight_where", "node_highlight", "well_cells_where"]
    assert session.journal == [("state", "ui_log_lit", {})]
    assert session.core.ctx.log_samples_lit == {} and session.core.ctx.values_held == {}


def test_rows_of_a_grid_light_their_cells_and_are_held(monkeypatch):
    session = _session(monkeypatch)
    session.journal.clear()
    session.selection.hold("view_1", {4: [0]}, origin="x1")
    session.call.node_highlight([4, "1", 0, 4], "view_1")
    assert session.journal == [
        ("drop_block_highlight",),
        ("SelectCompositeDataIDs", [("FieldType", "CELL"), ("IDs", [4, 0, 0, 4, 0, 1, 5, 0, 1]),
                                    ("Source", "proxy of source")]),
        ("own_selection", "view_1"), ("publish_cell_counts", "view_1"), ("mark_all_dirty",), ("flush",)]
    assert session.selection.cells["view_1"] == {4: [0, 1], 5: [1, 1]} and session.selection.origin.get("view_1") is None
    assert session.core.ctx.values_held == {"view_1": (PORO, [4, 1, 0, 4])}


def test_no_rows_put_the_highlight_out(monkeypatch):
    session = _session(monkeypatch)
    session.selection.hold("view_1", {4: [0]}, pick=True)
    session.journal.clear()
    session.call.node_highlight(None, "view_1")
    assert session.journal == [("drop_block_highlight",), ("clear_selection_of", "view_1", "proxy of source"),
                               ("publish_cell_counts", "view_1"), ("mark_all_dirty",), ("flush",)]
    assert "view_1" not in session.selection.cells and "view_1" in session.selection.last_pick, "the pick stays"


def test_rows_that_are_no_place_in_the_view_light_nothing(monkeypatch, capsys):
    session = _session(monkeypatch, ui_node_values_by_view={"view_2": {"rows_lit": False}})
    session.journal.clear()
    session.call.node_highlight([1], "view_3")
    session.nodes["view_2"] = session.nodes["view_1"]
    session.call.node_highlight([1], "view_2")
    assert session.journal == [], "no block, then a frame's logs: nothing lit, nothing said"
    session.nodes["view_4"] = None
    session.call.node_highlight([1], "view_4")
    assert "[fespp] node highlight error (view_4):" in capsys.readouterr().out and session.journal == []


def test_a_marker_frame_s_and_a_part_s_rows_light_the_cells_drawn_for_them(monkeypatch):
    session = _session(monkeypatch, ui_node_values_by_view={
        "view_1": {"row_cells": [[0, 2], [4, 1]]}, "view_2": {"part": "/part"}, "view_3": {"row_cells": [[0, 2]]}})
    session.nodes["view_2"] = session.nodes["view_3"] = session.nodes["view_1"]
    session.paths["view_2"] = PORO
    monkeypatch.setattr(stats_supports, "cell_map", lambda registry, part, rep_path, tree: (
        [5, -1, 2] if (registry, part, rep_path) == ("registry", "/part", GRID) else None, None))
    session.journal.clear()
    session.call.node_highlight([1, 0, 7], "view_1")
    assert _notes(session, "SelectCompositeDataIDs")[-1][1][1] == ("IDs", [4, 0, 0, 4, 0, 1, 5, 0, 1])
    assert "view_1" not in session.selection.cells, "a marker is no cell to keep"
    session.call.node_highlight([0, 1, 2, 3], "view_2")
    assert _notes(session, "SelectCompositeDataIDs")[-1][1][1] == ("IDs", [4, 0, 2, 5, 0, 2])
    assert session.selection.cells["view_2"] == {4: [2], 5: [2]}
    session.journal.clear()
    session.call.node_highlight([5], "view_3")
    session.call.node_highlight([1], "view_2")
    assert session.journal == [], "no marker, no cell of the part: nothing lit"


def test_a_point_set_s_rows_are_held_as_points(monkeypatch):
    session = _session(monkeypatch, ui_node_values_by_view={"view_1": {"geometry": True, "assoc": "POINTS"}})
    session.nodes["view_1"] = ([(_Block(1, points=4, cloud=True), 7), (_Block(1, points=2), 8)], "CELLS", [], "")
    session.journal.clear()
    session.call.node_highlight([1, 3, 5], "view_1")
    assert _notes(session, "SelectCompositeDataIDs") == [
        ("SelectCompositeDataIDs", [("FieldType", "POINT"), ("IDs", [7, 0, 1, 7, 0, 3, 8, 0, 1]),
                                    ("Source", "proxy of source")])]
    assert session.selection.cells["view_1"] == {7: [1, 3]} and session.selection.points_of("view_1") == {7}


def test_a_log_s_samples_are_lit_on_its_graph_and_bring_the_log_views_to_them(monkeypatch):
    titles = {7: "GR", 5: "Well A", 9: "NPHI"}
    ids = {LOG: 7, FRAME: 6, FRAME + "/_nphi_9": 9}
    tree = SimpleNamespace(find_node_id=ids.get, find_title=titles.get,
                           find_parent_node_id_with_type=lambda node_id, kind: 5 if kind == "Wellbore" else None)
    session = _session(monkeypatch, tree=tree, ui_node_values_by_view={"view_2": {"assoc": "POINTS"}})
    monkeypatch.setattr(node_facts, "sampled_logs", lambda tree_, path, by_samples: (
        [LOG] if path == LOG else ([LOG, FRAME + "/_nphi_9"] if path == FRAME and by_samples else [])))
    depths = np.array([1000.0, 1001.0, 1002.0, 1003.0])
    monkeypatch.setattr(log_track, "samples", lambda dataset, name: (None, None, depths) if name in ("GR", "NPHI")
                        else None)
    session.paths.update(view_1=LOG, view_2=FRAME)
    log_block = SimpleNamespace(GetPointData=lambda: SimpleNamespace(GetArray=lambda name: name if name == "NPHI" else None))
    session.nodes["view_1"] = ([(log_block, 3)], "POINTS", ["GR"], "")
    session.nodes["view_2"] = ([(log_block, 3)], "POINTS", [], "")
    session.journal.clear()
    session.call.node_highlight([2, 0, 9], "view_1")
    assert session.core.ctx.log_samples_lit == {"view_1": {LOG: [0, 2, 9]}}
    assert session.journal[:3] == [
        ("state", "welllog_focus__log_1", {"well": "Well A", "curve": "GR", "md": 1000.0, "n": 1}),
        ("state", "welllog_focus__log_2", {"well": "Well A", "curve": "GR", "md": 1000.0, "n": 1}),
        ("state", "ui_log_lit", {"Well A": {"GR": [1000.0, 1002.0]}})]
    assert session.journal[3:5] == [("drop_block_highlight",), ("clear_selection_of", "view_1", "proxy of source")]
    session.journal.clear()
    session.call.node_highlight([3], "view_2", centre=False)
    assert session.journal[0] == ("state", "ui_log_lit", {"Well A": {"GR": [1003.0], "NPHI": [1003.0]}})
    session.call.node_highlight([1], "view_1")
    assert session.state.welllog_focus__log_1["n"] == 2
    session.call.node_highlight([], "view_1")
    assert session.core.ctx.log_samples_lit == {"view_2": {LOG: [3], FRAME + "/_nphi_9": [3]}}
    assert session.state.ui_log_lit == {}


def test_highlight_where_lights_the_matches_and_says_why_it_cannot(monkeypatch):
    session = _session(monkeypatch)
    session.journal.clear()
    assert session.call.highlight_where([0.2, None], "view_1") == {
        "count": 3, "total": 6, "valid": 4, "array": "PORO", "assoc": "CELLS"}
    assert session.journal == [
        ("drop_block_highlight",),
        ("SelectCompositeDataIDs", [("FieldType", "CELL"), ("IDs", [4, 0, 1, 5, 0, 0, 5, 0, 2]),
                                    ("Source", "proxy of source")]),
        ("own_selection", "view_1"), ("publish_cell_counts", "view_1"), ("mark_all_dirty",), ("flush",)]
    assert session.selection.cells["view_1"] == {4: [1], 5: [0, 2]}
    assert session.call.highlight_where(["a", 1], "view_1") == {"error": "Bounds not understood: ['a', 1]."}
    assert session.call.highlight_where(5, "view_1") == {"error": "Bounds not understood: 5."}
    assert session.call.highlight_where([None], "view_1") == {"error": "No bound given."}
    assert session.call.highlight_where([0, 1], "view_2") == {
        "error": "The active node is not a property: activate one first."}
    session.paths["view_2"] = PORO
    assert session.call.highlight_where([0, 1], "view_2") == {"error": "No block."}
    session.nodes["view_1"] = (session.grid, "CELLS", [], "")
    assert session.call.highlight_where([0, 1], "view_1") == {"error": "The active property has no values here."}
    session.nodes["view_1"] = (session.grid, "CELLS", ["MISSING"], "")
    assert session.call.highlight_where([0, 1], "view_1") == {"error": "Highlight unavailable: 'MISSING'"}


def test_past_the_cap_nothing_is_lit_and_a_formula_is_matched_on_its_values(monkeypatch, capsys):
    session = _session(monkeypatch, cap=2)
    session.selection.hold("view_1", {4: [0]})
    session.journal.clear()
    assert session.call.highlight_where([0.2, 1.0], "view_1")["too_many"] == 2
    assert session.journal[:2] == [("drop_block_highlight",), ("clear_selection_of", "view_1", "proxy of source")]
    assert "view_1" not in session.selection.cells
    assert "[fespp] highlight where (view_1): 3 matches, over 2 — nothing selected" in capsys.readouterr().out
    session.paths["view_1"] = NTG
    monkeypatch.setattr(property_values, "values_for", lambda state, tree, registry, path, rep_path: (
        [1.0, 0.0, 1.0, 0.0, 0.0, np.nan] if (path, rep_path) == (NTG, GRID) else None))
    assert session.call.highlight_where([0.5, None], "view_1") == {
        "count": 2, "total": 6, "valid": 5, "array": "ƒ ntg", "assoc": "CELLS"}
    monkeypatch.setattr(property_values, "values_for", lambda *args: None)
    assert session.call.highlight_where([0.5, None], "view_1") == {
        "error": "The values of this derived property cannot be read now."}


def test_the_cells_the_wells_cross_are_lit_in_a_zone_or_not(monkeypatch):
    session = _session(monkeypatch)
    monkeypatch.setattr(source_resolver, "resolve_array_for_path", lambda registry, tree, grid, path, realization_idx=None: (
        "CELLS", "PORO" if path == PORO else None, None))
    session.journal.clear()
    out = session.call.well_cells_where({"grid": GRID, "trajectories": [TRAJECTORY, "/data/_lost_9", ""]}, "view_1")
    assert out == {"per": {TRAJECTORY: {"crossed": 6, "in": 6}, "/data/_lost_9": {"crossed": 0, "in": 0, "loaded": False}},
                   "lit": 6, "total": 6}
    assert _notes(session, "SelectCompositeDataIDs", "say_took")[0][1][1] == (
        "IDs", [4, 0, 0, 4, 0, 1, 4, 0, 2, 5, 0, 0, 5, 0, 1, 5, 0, 2])
    assert _notes(session, "say_took") == [("say_took", "well cells", "(2 wells, 6 cells lit)")]
    zone = session.call.well_cells_where({"grid": GRID, "trajectories": [TRAJECTORY], "array": PORO, "lo": 0.2}, "view_1")
    assert zone["per"] == {TRAJECTORY: {"crossed": 6, "in": 3}} and session.selection.cells["view_1"] == {4: [1], 5: [0, 2]}
    assert session.call.well_cells_where({"grid": GRID, "trajectories": []}, "view_1") == {
        "error": "No grid or no trajectory given."}
    assert session.call.well_cells_where({"grid": "/data/_none", "trajectories": [TRAJECTORY]}, "view_1") == {
        "error": "The grid is not loaded."}
    assert session.call.well_cells_where({"grid": GRID, "trajectories": [TRAJECTORY], "array": "/x"}, "view_1") == {
        "error": "Array not loaded (check it / open its eye)."}


def test_past_the_cap_no_crossed_cell_is_lit(monkeypatch):
    session = _session(monkeypatch, cap=5)
    session.journal.clear()
    out = session.call.well_cells_where({"grid": GRID, "trajectories": [TRAJECTORY]}, "view_1")
    assert out["too_many"] == 5 and out["lit"] == 6
    assert session.journal[:2] == [("drop_block_highlight",), ("clear_selection_of", "view_1", "proxy of source")]


def test_a_selection_by_value_is_held_like_a_pick_s(monkeypatch):
    session = _session(monkeypatch)
    cloud = [(_Block(1, points=3, cloud=True), 7), (_Block(2), -1)]
    session.unit.record_selection("view_1", session.grid, "CELLS", np.array([5, 1, 2]))
    assert session.selection.cells["view_1"] == {4: [1, 2], 5: [2]} and session.selection.points_of("view_1") == set()
    session.unit.record_selection("view_1", cloud, "POINTS", [2, 0])
    assert session.selection.cells["view_1"] == {7: [2, 0]} and session.selection.points_of("view_1") == {7}
    session.unit.record_selection("view_1", cloud, "POINTS", [4])
    session.unit.record_selection("view_2", session.grid, "CELLS", None)
    assert "view_1" not in session.selection.cells and "view_2" not in session.selection.cells
    assert _notes(session, "publish_cell_counts") == [("publish_cell_counts", view_id)
                                                      for view_id in ("view_1", "view_1", "view_1", "view_2")]
