"""A panel's close and the trees' right-click menu (units/panels) over a fake
session: the dockview's close keeps its name and tells every family; a
closed panel lets go of its Statistics, its displays, its selection, its
formulas, its Volumetrics card, its stratigraphic mark, its armed slicers,
its listeners and its wiring; a view holding the selection lets it go, a
failure said; a closed calculator panel empties its keys but keeps the
recipes; each entry of the trees' menu goes to its controller; an entry
asked on a property not read ticks it in the 3D view in use and runs once
it is read, or is forgotten after a while."""
import sys
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.units.panels import Panels
from tests.unit.test_colormap_unit import Journal, State
from tests.unit.test_view_doors_unit import Controller

CROSSPLOT = ("x", "y")
CALCULATOR = ("figure", "rep", "note")


def _session(monkeypatch, failing=False, **values):
    """The panels of a session whose 3D views are view_1 and view_2, the
    clock at 1000 s; `failing`: letting a selection go fails."""
    journal = Journal()
    clock = [1000.0]
    monkeypatch.setattr(sys.modules[Panels.__module__], "time",
                        SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 1700000000.0))
    callbacks = {key: ["handler"] for key in ("ui_crossplot_x_cross_3x", "ui_crossplot_y_cross_3x",
                                              "ui_calc_rep_cross_3", "ui_calc_expr_cross_3", "ui_calc_rep_calc_4")}
    state = State(journal, **{"_change_callbacks": callbacks, "selected_paths": ["/data/_grid"],
                              "ui_loaded_array_paths": [], "fespp_last_render_panel_id": "view_2", **values})
    controller = Controller(journal)
    selection = SimpleNamespace(owner_vid="", close_view=lambda view_id: journal.note("selection_close", view_id))
    core = SimpleNamespace(state=state, controller=controller, ctx=SimpleNamespace(), tree=None, lifecycle=Lifecycle(),
                           multi_view=lambda: None, selection=selection,
                           displays=SimpleNamespace(close_view=lambda view_id: journal.note("displays_close", view_id)))
    slicer_armed = {("view_1", "/data/_grid"), ("view_2", "/data/_grid"), ("view_1", "/data/_other")}
    volumetrics = {"view_1": {"params": {}}, "view_2": {"params": {}}}

    def noted(name):
        return lambda *args, **kwargs: journal.note(name, *args, *sorted(kwargs.items()))

    def clear_selection_of(view_id):
        if failing:
            raise RuntimeError("the selection is busy")
        journal.note("clear_selection_of", view_id)
    unit = Panels(core, calc_keys=CALCULATOR, clear_selection_of=clear_selection_of,
                  close_compare_view=noted("close_compare_view"), crossplot_watched=CROSSPLOT,
                  derived_gc=noted("derived_gc"), drop_block_highlight=noted("drop_block_highlight"),
                  forget_wiring=noted("forget_wiring"), slicer_armed=slicer_armed, volumetrics_by_view=volumetrics,
                  xml_open_from_path=noted("xml_open"))
    return SimpleNamespace(unit=unit, core=core, call=controller, state=state, journal=journal, clock=clock,
                           armed=slicer_armed, volumetrics=volumetrics, callbacks=callbacks, selection=selection)


def _notes(session, *names):
    return [entry for entry in session.journal if entry[0] in names]


def _fire(session, key):
    for keys, watcher in list(session.state.watched):
        if key in keys:
            watcher(**session.state._values)


def _ask(session, **request):
    session.state.context_action = request
    _fire(session, "context_action")


def test_the_close_keeps_its_name_and_tells_every_family(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == ["on_panel_closed"]
    assert [keys for keys, _watcher in session.state.watched] == [("context_action",), ("ui_loaded_array_paths",)]
    assert session.core.lifecycle.subscribers("view_closed") == ["_closed_panel"] and session.journal == []
    heard = []
    session.core.lifecycle.on("view_closed", lambda vid: heard.append(vid))
    session.call.on_panel_closed(3)
    assert heard == ["3"]


def test_a_closed_view_lets_go_of_what_it_held(monkeypatch):
    session = _session(monkeypatch, ui_strati_titles={"view_1": "Top A", "strati_2": "Top B"})
    session.call.on_panel_closed("view_1")
    assert _notes(session, "close_compare_view", "displays_close", "selection_close", "derived_gc",
                  "forget_wiring") == [
        ("close_compare_view", "view_1"), ("displays_close", "view_1"), ("selection_close", "view_1"),
        ("derived_gc", ("closing", "view_1")), ("forget_wiring", "view_1")]
    assert session.volumetrics == {"view_2": {"params": {}}}
    assert session.state.ui_strati_titles == {"strati_2": "Top B"}
    assert session.armed == {("view_2", "/data/_grid")}
    assert not _notes(session, "clear_selection_of", "drop_block_highlight")
    session.call.on_panel_closed("view_9")
    assert len(_notes(session, "state")) == 1


def test_a_closed_panel_s_handlers_go_with_it(monkeypatch):
    session = _session(monkeypatch)
    session.call.on_panel_closed("cross_3")
    assert sorted(session.callbacks) == ["ui_calc_rep_calc_4"]


def test_a_closed_view_holding_the_selection_lets_it_go_and_says_a_failure(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.selection.owner_vid = "view_2"
    session.call.on_panel_closed("view_2")
    assert _notes(session, "clear_selection_of", "drop_block_highlight") == [
        ("clear_selection_of", "view_2"), ("drop_block_highlight",)]
    broken = _session(monkeypatch, failing=True)
    broken.selection.owner_vid = "view_1"
    broken.call.on_panel_closed("view_1")
    assert "[fespp] selection of a closed view (view_1): the selection is busy" in capsys.readouterr().out
    assert not _notes(broken, "drop_block_highlight") and _notes(broken, "forget_wiring") == [
        ("forget_wiring", "view_1")]


def test_a_closed_calculator_empties_its_keys_and_keeps_the_others(monkeypatch):
    session = _session(monkeypatch, ui_calc_panels=["calc_4", "calc_5"])
    session.call.on_panel_closed("calc_4")
    assert session.state.ui_calc_panels == ["calc_5"]
    assert session.state.ui_calc_figure_calc_4 == {"data": [], "layout": {}}
    assert session.state.ui_calc_rep_calc_4 is None and session.state.ui_calc_note_calc_4 is None
    count = len(_notes(session, "state"))
    session.call.on_panel_closed("calc_9")
    assert len(_notes(session, "state")) == count


def test_each_entry_of_the_trees_menu_goes_to_its_controller(monkeypatch):
    session = _session(monkeypatch)
    session.core.ctx.context_actions_extra = {"lit": lambda path: session.journal.note("lit", path)}
    for action in ("add-to-stats", "add-to-welllog", "add-selected-to-welllog", "calculator", "center-3d", "zoom-3d",
                   "geometry-slicer", "property-slicer", "use-as-cube", "lit", "xml", "unknown"):
        _ask(session, action=action, path="/data/_grid/_poro", n=1)
    _ask(session, action="xml", path="")
    _ask(session, path="/data/_grid")
    session.state.context_action = None
    _fire(session, "context_action")
    assert [entry for entry in session.journal if entry[0] != "state"] == [
        ("add_to_stats", "/data/_grid/_poro"), ("add_to_welllog", "/data/_grid/_poro"),
        ("add_to_welllog", "/data/_grid/_poro", True), ("open_calculator", "/data/_grid/_poro"),
        ("nav_frame_node", "/data/_grid/_poro", None, False), ("nav_frame_node", "/data/_grid/_poro", None, True),
        ("open_slicer", "geometry-slicer", "/data/_grid/_poro"),
        ("open_slicer", "property-slicer", "/data/_grid/_poro"),
        ("time_depth_from_grid", "/data/_grid/_poro"), ("lit", "/data/_grid/_poro"), ("xml_open", "/data/_grid/_poro")]


def test_an_entry_on_a_property_not_read_ticks_it_and_runs_once_it_is_read(monkeypatch):
    session = _session(monkeypatch)
    _ask(session, action="add-to-stats", path="/data/_grid/_poro", read=True)
    assert session.state.tree_tick == {"vid": "view_2", "kind": "render", "t": 1700000000000.0,
                                       "paths": ["/data/_grid", "/data/_grid/_poro"]}
    assert not _notes(session, "add_to_stats")
    session.state.ui_loaded_array_paths = ["/data/_grid/_other"]
    _fire(session, "ui_loaded_array_paths")
    assert not _notes(session, "add_to_stats")
    session.state.ui_loaded_array_paths = ["/data/_grid/_poro"]
    _fire(session, "ui_loaded_array_paths")
    _fire(session, "ui_loaded_array_paths")
    assert _notes(session, "add_to_stats") == [("add_to_stats", "/data/_grid/_poro")]
    # read already: at once, no tick
    _ask(session, action="calculator", path="/data/_grid/_poro", read=True)
    assert _notes(session, "open_calculator") == [("open_calculator", "/data/_grid/_poro")]


def test_an_entry_waiting_for_a_read_is_forgotten_after_five_minutes(monkeypatch):
    session = _session(monkeypatch, selected_paths=["/data/_grid/_poro"])
    _ask(session, action="add-to-stats", path="/data/_grid/_poro", read=True)
    assert session.state.tree_tick["paths"] == ["/data/_grid/_poro"]
    session.clock[0] += 299.0
    _fire(session, "ui_loaded_array_paths")
    session.state.ui_loaded_array_paths = ["/data/_grid/_poro"]
    _fire(session, "ui_loaded_array_paths")
    assert _notes(session, "add_to_stats") == [("add_to_stats", "/data/_grid/_poro")]
    _ask(session, action="calculator", path="/data/_grid/_soil", read=True)
    session.clock[0] += 301.0
    _fire(session, "ui_loaded_array_paths")
    session.state.ui_loaded_array_paths = ["/data/_grid/_soil"]
    _fire(session, "ui_loaded_array_paths")
    assert not _notes(session, "open_calculator")
