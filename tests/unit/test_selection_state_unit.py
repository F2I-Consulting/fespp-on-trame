"""The selection state of a view (units/selection_state) over a fake
session: the Values view's Clear keeps its name; a click is a pixel of the
view, bottom up, a rectangle its corners; a block and its ids are read from
the assembly index; owning the source's ONE selection draws it in that view
only, the other views' cards forgetting theirs; a view holding none leaves
another view's selection alone; the selection tool turned off, or the Clear,
lets the view's cells go; the Values page is asked again as it stands; an
extract's highlight is cleared, a failure said."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.scene.selection import Selection
from fesviz.units import selection_state as unit_module
from fesviz.units.selection_state import SelectionState
from tests.unit.test_colormap_unit import Journal, State
from tests.unit.test_view_doors_unit import Controller

GRID = "/data/_gridfolder_1/_grid_1"


class _State(State):
    """The trame state, its `setdefault` too."""

    def setdefault(self, name, value):
        if name not in self._values:
            self[name] = value
        return self._values[name]


class _Input:
    """A proxy given a selection besides the source (an isolate's crop)."""

    def __init__(self, journal, name):
        self.journal, self.name = journal, name

    def CleanSelectionInputs(self, port):
        self.journal.note("CleanSelectionInputs", self.name, port)


def _session(monkeypatch, **values):
    """The selection of a session whose 3D views are view_1 and view_2, both
    with a scene; the display source is "source"."""
    values.setdefault("ui_node_values_by_view", {})
    journal = Journal()
    failing = set()

    def clear(proxy):
        if "ClearSelection" in failing:
            raise RuntimeError("ClearSelection refused")
        journal.note("ClearSelection", proxy)
    monkeypatch.setattr(unit_module, "pvsimple", SimpleNamespace(ClearSelection=clear))
    monkeypatch.setattr(unit_module, "servermanager",
                        SimpleNamespace(_getPyProxy=lambda proxy: f"proxy of {proxy}"))
    state = _State(journal, **values)

    def scene(view_id):
        def show(on):
            if f"show {view_id}" in failing:
                raise RuntimeError("scene gone")
            journal.note("show_selection", view_id, on)
        return SimpleNamespace(show_selection=show)
    display = {"source": "source"}
    ctx = SimpleNamespace(
        blockscope_scenes={"view_1": scene("view_1"), "view_2": scene("view_2")},
        assembly_index=SimpleNamespace(selector_for_flat=lambda flat: {4: GRID}.get(flat),
                                       dataset=lambda flat: f"dataset {flat}" if flat == 4 else None))
    selection = Selection()
    core = SimpleNamespace(
        state=state, controller=Controller(journal), ctx=ctx, tree=None, lifecycle=Lifecycle(),
        multi_view=lambda: None, selection=selection,
        active_data_source=SimpleNamespace(get_display_source=lambda: display["source"]),
        scheduler=SimpleNamespace(mark_dirty=lambda view_id: journal.note("mark_dirty", view_id),
                                  mark_all_dirty=lambda: journal.note("mark_all_dirty"),
                                  flush=lambda: journal.note("flush")))
    unit = SelectionState(core, publish_cell_counts=lambda view_id: journal.note("publish_cell_counts", view_id))
    return SimpleNamespace(unit=unit, call=core.controller, state=state, journal=journal, selection=selection,
                           failing=failing, display=display)


def test_the_values_view_s_clear_keeps_its_name(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == ["selection_clear"]
    assert session.journal == [("state", "ui_highlighted_row_by_view", {})] and session.state.watched == []
    again = _session(monkeypatch, ui_highlighted_row_by_view={"view_1": GRID})
    assert again.journal == [] and again.state.ui_highlighted_row_by_view == {"view_1": GRID}


def test_a_click_is_a_pixel_of_the_view_counted_from_its_bottom(monkeypatch):
    unit = _session(monkeypatch).unit
    view = SimpleNamespace(ViewSize=[400, 200])
    # an element of 800 x 400 pixels drawing a view of 400 x 200
    assert unit.display_xy([200, 100, 800, 400], view) == (100, 150)
    assert unit.display_xy([-50, 900, 800, 400], view) == (0, 0), "clamped to the view"
    assert unit.display_xy([5000, -10, 800, 400], view) == (399, 199)
    assert unit.pick_region([600, 300, 200, 100, 800, 400], view) == [100, 50, 300, 150]
    assert unit.pick_region([10, 10, 10, 10, 0, 0], view) == [399, 0, 399, 0], "no element size: one pixel"


def test_a_block_and_its_ids_are_read_from_the_index(monkeypatch):
    unit = _session(monkeypatch).unit
    assert unit.path_for_flat_index(4) == GRID and unit.path_for_flat_index(5) is None
    assert unit.leaf_dataset(4) == "dataset 4"
    ids = SimpleNamespace(GetNumberOfElements=lambda: 3, GetElement=lambda index: [4.0, 0, 17][index])
    source = SimpleNamespace(GetProperty=lambda name: ids if name == "IDs" else None)
    assert unit.selection_ids(source) == [4, 0, 17]
    assert unit.selection_ids(None) == []
    assert unit.selection_ids(SimpleNamespace(GetProperty=lambda name: None)) == []


def test_owning_the_selection_draws_it_in_that_view_only(monkeypatch, capsys):
    session = _session(monkeypatch, ui_node_values_by_view={"view_1": {"offset": 40}})
    session.unit.own_selection(2)
    assert session.selection.owner_vid == "2"
    session.journal.clear()
    session.selection.hold("view_1", {4: [1, 2]}, pick=True)
    session.selection.add_input("view_1", _Input(session.journal, "crop"))
    session.failing.add("show view_2")
    session.unit.own_selection("view_2")
    assert session.selection.owner_vid == "view_2"
    assert session.journal == [
        ("show_selection", "view_1", False), ("CleanSelectionInputs", "crop", 0),
        ("state", "ui_nav_has_pick__view_1", False), ("state", "ui_pick_info__view_1", "(no cell selected)"),
        ("publish_cell_counts", "view_1"),
        ("node_values", {"offset": 40, "min": None, "max": None, "only": False, "hide_nan": None, "filter": "",
                         "filters": [], "part": "", "assoc": None}, "view_1"),
        ("mark_dirty", "view_1")]
    assert "[fespp] selection owner (view_2): scene gone" in capsys.readouterr().out
    session.journal.clear()
    session.failing.clear()
    session.unit.own_selection("view_1")
    assert session.journal == [("show_selection", "view_1", True), ("show_selection", "view_2", False)], \
        "a view that held nothing says nothing"


def test_a_view_holding_none_leaves_another_view_s_selection(monkeypatch):
    session = _session(monkeypatch)
    session.journal.clear()
    session.selection.owner_vid = "view_2"
    assert session.unit.clear_selection_of("view_1") is False and session.journal == []
    assert session.unit.clear_selection_of("view_2") is True
    assert session.journal == [("ClearSelection", "proxy of source")] and session.selection.owner_vid == ""
    assert session.unit.clear_selection_of("view_1", "a crop") is True
    assert session.journal[-1] == ("ClearSelection", "a crop")
    session.display["source"] = None
    assert session.unit.clear_selection_of("view_1") is False, "no source to clear"


def test_the_selection_tool_turned_off_lets_the_view_s_cells_go(monkeypatch):
    session = _session(monkeypatch, ui_pick_mode__view_1=True)
    session.journal.clear()
    session.unit.selection_off("view_1")
    assert session.journal == [], "a selection tool is still on"
    session.selection.hold("view_2", {4: [1]})
    session.selection.owner_vid = "view_2"
    session.unit.selection_off("view_2")
    assert session.journal == [
        ("ClearSelection", "proxy of source"), ("state", "ui_nav_has_pick__view_2", False),
        ("state", "ui_pick_info__view_2", ""), ("publish_cell_counts", "view_2"),
        ("mark_all_dirty",), ("flush",)]
    assert "view_2" not in session.selection.cells and session.selection.owner_vid == ""


def test_the_clear_puts_out_the_rows_and_the_cells_and_says_a_failure(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.journal.clear()
    session.selection.hold("view_1", {4: [3]}, pick=True)
    session.failing.add("ClearSelection")
    session.call.selection_clear(None)
    assert session.journal == [
        ("node_highlight", [], ""), ("state", "ui_nav_has_pick__", False),
        ("state", "ui_pick_info__", "(no cell selected)"), ("publish_cell_counts", ""),
        ("mark_all_dirty",), ("flush",)]
    assert "[fespp] selection off (): ClearSelection refused" in capsys.readouterr().out
    session.journal.clear()
    session.call.selection_clear("view_1")
    assert session.journal[0] == ("node_highlight", [], "view_1")
    assert "view_1" not in session.selection.cells and "view_1" not in session.selection.last_pick


def test_the_values_page_is_asked_again_as_it_stands(monkeypatch):
    session = _session(monkeypatch, ui_node_values_by_view={
        "view_1": {"only": True, "offset": 80, "min": 1, "max": 9, "hide_nan": True, "filter_on": "PORO",
                   "filters": [{"column": "PORO"}], "part": "/part", "geometry": True, "assoc": "POINTS"},
        "view_2": {"offset": 20, "assoc": "CELLS"}, "view_3": {}})
    session.journal.clear()
    for view_id in ("view_1", "view_2", "view_3", "view_9"):
        session.unit.refresh_values(view_id)
    assert session.journal == [
        ("node_values", {"offset": 0, "min": 1, "max": 9, "only": True, "hide_nan": True, "filter": "PORO",
                         "filters": [{"column": "PORO"}], "part": "/part", "assoc": "POINTS"}, "view_1"),
        ("node_values", {"offset": 20, "min": None, "max": None, "only": False, "hide_nan": None, "filter": "",
                         "filters": [], "part": "", "assoc": None}, "view_2")]


def test_an_extract_s_highlight_is_cleared_a_failure_said(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.journal.clear()
    session.selection.extracts["view_1"] = [{"ex": "extract x1"}, {"ex": "extract x2"}]
    session.unit.unhighlight_extracts("view_1")
    session.unit.unhighlight_extracts("view_2")
    assert session.journal == [("ClearSelection", "extract x1"), ("ClearSelection", "extract x2")]
    session.failing.add("ClearSelection")
    session.unit.unhighlight_extracts("view_1")
    assert capsys.readouterr().out.count("[fespp] extract highlight (view_1): ClearSelection refused") == 2
