"""A representation lit whole from a right-click (units/rep_highlight) over a
fake session: what the log tree's menu and the scenarios call keep their names;
"Select <name>" selects the node's whole block in the view it is asked
from, in place of that view's cells, a trajectory's wellhead tinted in that
view only; the same node again puts it out; "Remove the highlight" says when
nothing is lit, puts it out, or says why it could not; another gesture on the
one selection drops the highlight; "Unselect <name>" takes one object out of
a view's cells, the last one letting the view's pick go, or puts out the
block it lit; a failure is said and the other views go on."""
import sys
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.scene import selection_sources
from fesviz.app.scene.selection import Selection
from fesviz.engine import view_routing
from fesviz.units import rep_highlight as unit_module
from fesviz.units.rep_highlight import RepHighlight
from tests.unit.test_colormap_unit import Journal, State
from tests.unit.test_view_doors_unit import Controller

WELL = "/data/_wellfolder_1/_traj_1"
GRID = "/data/_gridfolder_2/_grid_2"
FAULT = "/data/_faultfolder_3/_fault_3"
# the tree: node ids and kinds
NODES = {WELL: (1, "Trajectory"), GRID: (2, "IjkGrid"), FAULT: (3, "PolylineSet")}
# the blocks of the composite: flat index -> tree path
FLATS = {4: GRID, 5: FAULT, 6: WELL}


class _PvSimple:
    """paraview.simple as the unit calls it, every call noted; the calls
    named in `failing` raise."""

    def __init__(self, journal):
        self.journal, self.failing = journal, set()

    def _call(self, name, *args):
        if name in self.failing:
            raise RuntimeError(f"{name} refused")
        self.journal.note(name, *args)

    def ClearSelection(self, source):
        self._call("ClearSelection", source)

    def BlockSelectorsSelectionSource(self, **properties):
        self._call("BlockSelectorsSelectionSource", sorted(properties.items()))
        return SimpleNamespace(SMProxy="block selection")

    def GetRepresentation(self, source):
        return SimpleNamespace(SMProxy=f"display of {source.name}")


class _Collection:
    def __init__(self):
        self.items = []

    def AddItem(self, item):
        self.items.append(item)


def _session(monkeypatch, active="view_1"):
    """The highlight of a session whose 3D view in use is `active`; three
    wellheads: the trajectory's in view_1 and view_2, another well's."""
    journal = Journal()
    pvsimple = _PvSimple(journal)
    monkeypatch.setattr(unit_module, "pvsimple", pvsimple)
    source = SimpleNamespace(name="source", UpdateVTKObjects=lambda: journal.note("UpdateVTKObjects"))
    monkeypatch.setattr(unit_module, "servermanager", SimpleNamespace(
        _getPyProxy=lambda proxy: source if proxy == "display source" else None))
    monkeypatch.setitem(sys.modules, "paraview.vtk", SimpleNamespace(vtkCollection=_Collection))
    monkeypatch.setitem(sys.modules, "paraview.selection", SimpleNamespace(
        _collectSelectionPorts=lambda displays, blocks: journal.note("ports", displays.items, blocks.items)))
    monkeypatch.setattr(selection_sources, "set_on",
                        lambda proxy, cells, points: journal.note("set_on", proxy.name, cells, points))
    state = State(journal, active_view=active)
    monkeypatch.setattr(view_routing, "resolve_active_render_panel", lambda state_: state_.active_view)
    selection = Selection()

    def own_selection(view_id):
        selection.owner_vid = view_id
        journal.note("own_selection", view_id)

    def tinted(name):
        return lambda on: journal.note("tint", name, on)
    wellheads = [SimpleNamespace(node_id=1, view_id="view_1", set_highlight=tinted("well view_1")),
                 SimpleNamespace(node_id=1, view_id="view_2", set_highlight=tinted("well view_2")),
                 SimpleNamespace(node_id=9, view_id="view_1", set_highlight=tinted("other well"))]
    tree = SimpleNamespace(find_node_id=lambda path: NODES.get(path, (None,))[0],
                           find_type=lambda node_id: {n: kind for n, kind in NODES.values()}.get(node_id))
    scheduler = SimpleNamespace(mark_all_dirty=lambda: journal.note("mark_all_dirty"),
                                mark_dirty=lambda view_id: journal.note("mark_dirty", view_id),
                                flush=lambda: journal.note("flush"))

    def noted(name):
        return lambda *args: journal.note(name, *args)
    refused = set()

    def unhighlight_extracts(view_id):
        if view_id in refused:
            raise RuntimeError("extracts busy")
        journal.note("unhighlight_extracts", view_id)
    core = SimpleNamespace(
        state=state, controller=Controller(journal), ctx=SimpleNamespace(), tree=tree, lifecycle=Lifecycle(),
        multi_view=lambda: None, selection=selection, scheduler=scheduler,
        selector=SimpleNamespace(wellheads=lambda: wellheads),
        active_data_source=SimpleNamespace(get_display_source=lambda: "display source"))
    unit = RepHighlight(
        core, clear_selection_of=noted("clear_selection_of"), nav_note=noted("nav_note"),
        own_selection=own_selection, path_for_flat_index=FLATS.get,
        publish_cell_counts=noted("publish_cell_counts"), refresh_values=noted("refresh_values"),
        rep_path_of=lambda path: path.split("|")[0] if path else None,
        row_of_rep=lambda rep_path: f"row {rep_path}", unhighlight_extracts=unhighlight_extracts)
    return SimpleNamespace(unit=unit, call=core.controller, state=state, journal=journal, pvsimple=pvsimple,
                           selection=selection, wellheads=wellheads, source=source, refused=refused)


def _notes(session, *names):
    return [entry for entry in session.journal if entry[0] in names]


def test_the_names_the_log_menu_and_scenarios_call(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == [
        "clear_highlight", "highlight_rep", "unselect_rep"]
    assert session.state.watched == [] and session.journal == []


def test_select_lights_the_whole_block_in_the_view_asked(monkeypatch):
    session = _session(monkeypatch)
    session.selection.hold("view_2", {4: [1, 2]}, pick=True)
    session.call.highlight_rep(GRID + "|a property", "view_2")
    assert session.journal == [
        ("BlockSelectorsSelectionSource", [("BlockSelectors", [GRID]), ("BlockSelectorsAssemblyName", "Assembly")]),
        ("ports", ["display of source"], ["block selection"]), ("UpdateVTKObjects",),
        ("own_selection", "view_2"), ("publish_cell_counts", "view_2"),
        ("state", "ui_highlighted_row", f"row {GRID}"), ("state", "ui_highlighted_row_by_view", {"view_2": f"row {GRID}"}),
        ("mark_all_dirty",), ("flush",)]
    assert "view_2" not in session.selection.cells, "a whole block lit is no set of cells"
    assert session.selection.last_pick["view_2"] == {4: [1, 2]}, "the pick stays"


def test_the_same_node_again_puts_it_out(monkeypatch):
    session = _session(monkeypatch, active="view_1")
    session.call.highlight_rep(GRID)
    session.journal.clear()
    session.call.highlight_rep(GRID + "|again")
    assert session.journal == [("ClearSelection", session.source), ("state", "ui_highlighted_row", ""),
                               ("state", "ui_highlighted_row_by_view", {}), ("mark_all_dirty",), ("flush",)]
    assert session.selection.owner_vid == ""
    session.journal.clear()
    session.call.highlight_rep(GRID)
    assert _notes(session, "own_selection") == [("own_selection", "view_1")], "lit again, not put out"


def test_a_trajectory_s_wellhead_is_tinted_in_its_view_only(monkeypatch):
    session = _session(monkeypatch)
    session.call.highlight_rep(WELL, "view_1")
    assert _notes(session, "tint") == [("tint", "well view_1", True)]
    session.journal.clear()
    session.call.highlight_rep(GRID, "view_2")
    assert _notes(session, "tint") == [("tint", "well view_1", False), ("tint", "well view_2", False)]
    session.wellheads[0].set_highlight = lambda on: 1 / 0
    session.call.highlight_rep(WELL, "view_1")
    session.call.highlight_rep(WELL, "view_1")
    assert session.state.ui_highlighted_row == "", "a wellhead that fails does not stop the highlight"


def test_remove_the_highlight_says_when_nothing_is_lit(monkeypatch):
    session = _session(monkeypatch, active="view_3")
    session.call.clear_highlight()
    assert session.journal == [("nav_note", "view_3", "Nothing is highlighted in 3D")]
    quiet = _session(monkeypatch, active=None)
    quiet.call.clear_highlight()
    assert quiet.journal == []


def test_remove_the_highlight_puts_it_out_or_says_why_not(monkeypatch):
    session = _session(monkeypatch, active="view_1")
    session.call.highlight_rep(WELL)
    session.journal.clear()
    session.call.clear_highlight()
    assert [entry[0] for entry in session.journal] == ["ClearSelection", "tint", "tint", "state", "state",
                                                       "nav_note", "mark_all_dirty", "flush"]
    assert _notes(session, "nav_note") == [("nav_note", "view_1", "")]
    session.call.highlight_rep(WELL)
    session.pvsimple.failing.add("ClearSelection")
    session.journal.clear()
    session.call.clear_highlight()
    assert session.journal == [("nav_note", "view_1", "The highlight could not be cleared (ClearSelection refused)")]
    assert session.state.ui_highlighted_row == f"row {WELL}", "still lit"


def test_another_gesture_drops_the_highlight(monkeypatch):
    session = _session(monkeypatch)
    session.unit.drop_block_highlight()
    assert session.journal == []
    session.call.highlight_rep(WELL, "view_1")
    session.journal.clear()
    session.unit.drop_block_highlight()
    assert session.journal == [("tint", "well view_1", False), ("tint", "well view_2", False),
                               ("state", "ui_highlighted_row", ""), ("state", "ui_highlighted_row_by_view", {})]
    session.journal.clear()
    session.call.highlight_rep(WELL, "view_1")
    assert _notes(session, "own_selection"), "the next Select lights, it does not toggle off"


def test_a_highlight_that_fails_is_said_and_changes_nothing(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.pvsimple.failing.add("BlockSelectorsSelectionSource")
    session.call.highlight_rep(GRID, "view_1")
    assert "[fespp] highlight rep error: BlockSelectorsSelectionSource refused" in capsys.readouterr().out
    assert session.journal == []
    session.pvsimple.failing.clear()
    session.call.highlight_rep(GRID, "view_1")
    assert _notes(session, "own_selection") == [("own_selection", "view_1")]


def test_unselect_takes_one_object_out_of_a_view_s_cells(monkeypatch):
    session = _session(monkeypatch)
    session.selection.hold("view_1", {4: [1, 2], 5: [7], 6: [0, 3]}, pick=True, origin="x1", points={6})
    session.selection.hold("view_2", {4: [8]})
    session.call.unselect_rep(FAULT + "|a row", "view_1")
    assert session.journal == [
        ("unhighlight_extracts", "view_1"), ("set_on", "source", [4, 0, 1, 4, 0, 2], [6, 0, 0, 6, 0, 3]),
        ("publish_cell_counts", "view_1"), ("refresh_values", "view_1"), ("mark_dirty", "view_1"), ("flush",)]
    assert session.selection.cells == {"view_1": {4: [1, 2], 6: [0, 3]}, "view_2": {4: [8]}}
    assert session.selection.points_of("view_1") == {6} and session.selection.origin["view_1"] == "x1"
    assert session.selection.last_pick["view_1"] == {4: [1, 2], 6: [0, 3]}


def test_unselect_the_last_object_lets_the_view_s_pick_go(monkeypatch):
    session = _session(monkeypatch)
    session.selection.hold("view_1", {4: [1]}, pick=True)
    session.selection.hold("view_2", {4: [8], 5: [2]}, pick=True)
    session.call.unselect_rep(GRID)
    assert session.journal == [
        ("unhighlight_extracts", "view_1"), ("clear_selection_of", "view_1", session.source),
        ("state", "ui_nav_has_pick__view_1", False), ("state", "ui_pick_info__view_1", "(no cell selected)"),
        ("publish_cell_counts", "view_1"), ("refresh_values", "view_1"), ("mark_dirty", "view_1"),
        ("unhighlight_extracts", "view_2"), ("set_on", "source", [5, 0, 2], []),
        ("publish_cell_counts", "view_2"), ("refresh_values", "view_2"), ("mark_dirty", "view_2"), ("flush",)]
    assert "view_1" not in session.selection.cells and "view_1" not in session.selection.last_pick
    session.journal.clear()
    session.call.unselect_rep(WELL)
    assert session.journal == [("flush",)], "nothing of it selected"


def test_unselect_the_block_lit_puts_the_highlight_out(monkeypatch):
    session = _session(monkeypatch, active="view_2")
    session.call.highlight_rep(GRID)
    session.journal.clear()
    session.call.unselect_rep(GRID + "|its property")
    assert [entry[0] for entry in session.journal] == ["ClearSelection", "state", "state", "nav_note",
                                                       "mark_all_dirty", "flush"]


def test_an_unselect_that_fails_is_said_and_the_other_views_go_on(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.selection.hold("view_1", {4: [1], 5: [2]})
    session.selection.hold("view_2", {4: [3], 5: [4]})
    session.refused.add("view_1")
    session.call.unselect_rep(GRID)
    assert "[fespp] unselect (view_1): extracts busy" in capsys.readouterr().out
    assert _notes(session, "nav_note") == [("nav_note", "view_1", "The selection could not be changed (extracts busy)")]
    assert session.selection.cells == {"view_1": {4: [1], 5: [2]}, "view_2": {5: [4]}}
    assert _notes(session, "mark_dirty") == [("mark_dirty", "view_2")]
