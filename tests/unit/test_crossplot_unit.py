"""The cross-plot of the Statistics view (units/crossplot) over a fake
session: what the widget and the Statistics view call keep their names; a
panel registered is seeded, followed and drawn; a refresh reads what the
charts share at once, then the charts one by one, shipped after the 1st,
2nd, 4th… and published whole at the end, a newer refresh or the panel's
close stopping an older run; a failure is said on the panel; a focus that
cannot be drawn gives the grid back; the toolbar writes its own keys only;
a pin freezes a chart and its drop renumbers the focus; a box or a lasso
lights its cells in the 3D view in use, never a pinned chart's nor a well
log's; a failed reseed and a close drop what the panel holds; a recipe
changed scrubs the axes of every panel."""
import sys
import types
from types import SimpleNamespace

import pytest

from fesviz.app.core import state_registry
from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine import crossplot_dispatch
from fesviz.engine import view_routing
from fesviz.engine import vtk_log
from fesviz.units.crossplot import Crossplot
from tests.unit.test_colormap_unit import Journal, State
from tests.unit.test_view_doors_unit import Controller

PANEL, VIEW = "compare_1x", "compare_1"
GRID, LOG_FRAME = "/data/_gridfolder_1/_grid_1", "/data/_wellfolder_2/_frame_2"
PORO, PERM = f"{GRID}/poro", f"{GRID}/perm"


# the tasks handed to the loop, closed after each test
_UNFINISHED = []


@pytest.fixture(autouse=True)
def _close_the_tasks():
    yield
    while _UNFINISHED:
        _UNFINISHED.pop().close()


class _State(State):
    """The trame state: its `with` block, which flushes it, noted."""

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self._journal.note("flushed")
        return False


class _Engine:
    """The reads of engine/crossplot_dispatch the panel makes, faked: a plan
    with one head per Y row, chart i keeping 10 + i points, a figure for
    every chart but the ones a focus leaves out; `failing`: what raises."""

    def __init__(self, journal):
        self.journal, self.failing = journal, set()

    def _fail(self, what):
        if what in self.failing:
            raise RuntimeError(f"{what} failed")

    def plan(self, state, tree, sources, x_path, rows, color, **options):
        self._fail("plan")
        self.journal.note("plan", x_path, rows, color, sorted(options.items()))
        heads = [{"key": f"live:{index}", "title": f"Y{index}", "pinned": False, "kept": 0, "note": "",
                  "loading": True} for index, _row in enumerate(rows)]
        return {"ctx": {}, "heads": heads, "focus": options["focus"], "legend_seen": {"Y0"}, "scale_shown": True}

    def chart(self, plan, index, state, tree, sources):
        self._fail(f"chart {index}")
        return {"key": f"live:{index}", "title": f"Y{index}", "pinned": False, "kept": 10 + index, "note": "",
                "traces": [index]}

    def figure(self, plan, chart):
        if plan["focus"] and chart["key"] != plan["focus"]:
            return None
        return {"of": chart["key"], "legend": sorted(plan["legend_seen"])}

    def meta(self, plan, charts, drawn):
        return {"kept": max((chart["kept"] for chart in charts), default=0), "total": 50, "nan": 0,
                "rep_path": GRID, "axes": {key: ["x", "y"] for key in drawn}, "drawn": list(drawn),
                "focus": plan["focus"] if plan["focus"] in drawn else None,
                "charts": [crossplot_dispatch.chart_public(chart) for chart in charts]}

    def snapshot(self, state, tree, sources, x_path, row, color, **options):
        self._fail("snapshot")
        self.journal.note("snapshot", x_path, row, color, sorted(options.items()))
        return None if row["path"] is None else {"frozen": row["path"]}

    def cells(self, state, tree, sources, x_path, y_path, **options):
        self._fail("cells")
        self.journal.note("cells", x_path, y_path, sorted(options.items()))
        return [3, 4], "2 cells selected"


class _Figure:
    """trame_plotly's Figure: what it ships of a figure."""

    @staticmethod
    def to_data(figure):
        return {"data": [figure["of"]], "legend": figure["legend"]}


def _session(monkeypatch, active="view_1", **values):
    """A session holding the cross-plot panel PANEL of the Statistics view
    VIEW (its axes X = PORO, Y = PERM and PORO), the 3D view in use
    `active`; the turns of the loop and its tasks run by the test."""
    journal = Journal()
    engine = _Engine(journal)
    for name, fake in (("crossplot_plan", engine.plan), ("crossplot_chart", engine.chart),
                       ("crossplot_figure", engine.figure), ("crossplot_meta", engine.meta),
                       ("snapshot_chart", engine.snapshot), ("selection_cell_ids", engine.cells),
                       ("same_rep_choices", lambda tree, loaded, x_path: [{"x": x_path, "of": list(loaded)}])):
        monkeypatch.setattr(crossplot_dispatch, name, fake)
    monkeypatch.setattr(vtk_log, "time", SimpleNamespace(sleep=lambda seconds: None))
    monkeypatch.setattr(view_routing, "resolve_active_render_panel", lambda state_: state_.active_view)
    tasks = []

    def create_task(coroutine):
        tasks.append(coroutine)
        _UNFINISHED.append(coroutine)
    monkeypatch.setitem(sys.modules, "trame.app.asynchronous", SimpleNamespace(create_task=create_task))
    plotly = types.ModuleType("trame_plotly.widgets.plotly")
    plotly.Figure = _Figure
    monkeypatch.setitem(sys.modules, "trame_plotly.widgets.plotly", plotly)
    state = _State(journal, **{"active_view": active, "ui_loaded_array_paths": [PORO, PERM],
                               "ui_crossplot_panels": [PANEL], f"ui_crossplot_x_{PANEL}": PORO,
                               f"ui_crossplot_ys_{PANEL}": [{"path": PERM}, {"path": PORO, "real": "2"}],
                               f"ui_crossplot_color_{PANEL}": None, f"ui_crossplot_logx_{PANEL}": 1, **values})
    deferred = []

    def defer(name, function, views=None):
        journal.note("defer", name, views)
        deferred.append(function)

    def noted(name):
        return lambda *args: journal.note(name, *args)
    tree = SimpleNamespace(find_node_id=lambda path: {GRID: 1, LOG_FRAME: 2}.get(path),
                           find_type=lambda node_id: {1: "IjkGrid", 2: "Frame"}.get(node_id))
    core = SimpleNamespace(
        state=state, controller=Controller(journal), tree=tree, lifecycle=Lifecycle(), multi_view=lambda: None,
        ctx=SimpleNamespace(derived_store=SimpleNamespace(active_paths=lambda: ["derived:///g#F"]),
                            view_busy=lambda name, views, on: journal.note("view_busy", name, list(views), on)),
        source_registry="sources", selection=SimpleNamespace(drop_inputs=noted("drop_inputs")),
        scheduler=SimpleNamespace(mark_all_dirty=noted("mark_all_dirty"), flush=noted("flush")))
    busy = {}
    unit = Crossplot(core, blocks_for_rep=lambda rep_path: [("block", rep_path)], busy_flags=busy, defer=defer,
                     record_selection=noted("record_selection"), select_ids=noted("select_ids"))

    def turn():
        """The deferred work runs."""
        while deferred:
            deferred.pop(0)()

    return SimpleNamespace(unit=unit, call=core.controller, state=state, journal=journal, engine=engine,
                           tasks=tasks, busy=busy, turn=turn)


def _run(task, steps=None):
    """`task` run for `steps` turns of the loop, or to its end: True once
    it is over."""
    try:
        while steps is None or steps > 0:
            task.send(None)
            steps = None if steps is None else steps - 1
    except StopIteration:
        return True
    return False


def _plans(session):
    """The options of every plan read."""
    return [dict(entry[4]) for entry in session.journal if entry[0] == "plan"]


def _writes(session, key):
    return [entry[2] for entry in session.journal if entry[:2] == ("state", key)]


def _key(name):
    return f"ui_crossplot_{name}_{PANEL}"


def test_the_names_the_widget_and_the_statistics_view_call(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == [
        "crossplot_select", "crossplot_set"]
    assert session.state.watched == [] and session.journal == []
    for name in ("register_crossplot", "drop_crossplot", "drop_figures", "refresh_crossplot", "refresh_all"):
        assert callable(getattr(session.unit, name))
    assert tuple(session.unit.watched_keys) == state_registry.CROSSPLOT_AXES + state_registry.CROSSPLOT.settable


def test_a_panel_registered_is_seeded_followed_and_drawn(monkeypatch):
    session = _session(monkeypatch, ui_crossplot_panels=["other_1x"])
    session.unit.register_crossplot(PANEL)
    assert _writes(session, "ui_crossplot_panels") == [["other_1x", PANEL]]
    seeded = {entry[1]: entry[2] for entry in session.journal if entry[0] == "state" and entry[1].endswith(PANEL)}
    assert list(seeded) == [_key(name) for name in state_registry.CROSSPLOT.keys]
    assert seeded[_key("figures")] == [] and seeded[_key("charts")] == [] and seeded[_key("meta")] == {}
    assert seeded[_key("ys")] == [{"path": None, "real": None, "ts": None}] and seeded[_key("logx")] is False
    assert [keys for keys, _watcher in session.state.watched] == [
        tuple(_key(name) for name in session.unit.watched_keys)]
    assert session.journal[-1] == ("defer", f"crossplot-plan:{PANEL}", [VIEW])
    session.unit.register_crossplot(PANEL)
    assert len(_writes(session, "ui_crossplot_panels")) == 1, "registered once"
    session.journal.clear()
    session.state.watched[0][1](**session.state._values)
    assert session.journal == [("defer", f"crossplot-plan:{PANEL}", [VIEW])]


def test_a_refresh_reads_the_charts_one_by_one(monkeypatch):
    session = _session(monkeypatch, **{_key("ys"): [{"path": f"{GRID}/y{index}"} for index in range(5)]})
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    assert _writes(session, _key("choices")) == [[{"x": PORO, "of": [PORO, PERM, "derived:///g#F"]}]]
    assert [entry[0] for entry in session.journal if entry[0] == "plan"] == ["plan"]
    assert [chart["loading"] for chart in _writes(session, _key("charts"))[0]] == [True] * 5
    assert session.busy == {f"crossplot:{PANEL}": True}
    assert ("view_busy", f"crossplot:{PANEL}", [VIEW], True) in session.journal
    session.journal.clear()
    assert _run(session.tasks[0])
    shipped = _writes(session, _key("figures"))
    assert [len(figures) for figures in shipped] == [1, 2, 4, 5], "after the 1st, 2nd, 4th chart, then at the end"
    assert shipped[-1][0] == {"data": ["live:0"], "legend": ["Y0"], "key": "live:0", "rev": "1:live:0"}
    assert [[chart["loading"] for chart in charts] for charts in _writes(session, _key("charts"))[:2]] == [
        [False, True, True, True, True], [False, False, True, True, True]]
    assert _writes(session, _key("meta")) == [{"kept": 14, "total": 50, "nan": 0, "rep_path": GRID,
                                              "axes": {f"live:{index}": ["x", "y"] for index in range(5)},
                                              "focus": None}]
    assert session.journal[-2:] == [("view_busy", f"crossplot:{PANEL}", [], False), ("flushed",)]
    assert session.busy == {f"crossplot:{PANEL}": False}


def test_the_plan_reads_the_panel_s_settings(monkeypatch):
    session = _session(monkeypatch, **{_key("color"): PERM, _key("xreal"): 1, _key("focus"): "live:1"})
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    assert [entry for entry in session.journal if entry[0] == "plan"] == [
        ("plan", PORO, [{"path": PERM, "real": None, "ts": None}, {"path": PORO, "real": 2, "ts": None}], PERM,
         [("focus", "live:1"), ("log_x", True), ("log_y", False), ("pins", []), ("x_real", 1), ("x_ts", None)])]


def test_a_newer_refresh_takes_over(monkeypatch):
    session = _session(monkeypatch)
    session.unit.refresh_crossplot(PANEL)
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    session.journal.clear()
    assert _run(session.tasks[0])
    assert session.journal == [] and session.busy == {f"crossplot:{PANEL}": True}, "the older run stops quietly"
    assert _run(session.tasks[1])
    assert _writes(session, _key("figures"))[-1][0]["rev"] == "2:live:0"
    assert session.busy == {f"crossplot:{PANEL}": False}


def test_a_panel_closed_or_reseeded_stops_its_run(monkeypatch):
    session = _session(monkeypatch, **{_key("ys"): [{"path": PERM}, {"path": PORO}, {"path": PERM}]})
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    assert not _run(session.tasks[0], steps=1)
    session.unit.drop_figures(PANEL)
    session.journal.clear()
    assert _run(session.tasks[0])
    assert session.journal == [] and session.busy == {f"crossplot:{PANEL}": True}
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    assert not _run(session.tasks[1], steps=1)
    session.unit.drop_crossplot(PANEL)
    session.journal.clear()
    assert _run(session.tasks[1])
    assert session.journal == [] and session.busy == {f"crossplot:{PANEL}": False}, "its flag let go, nothing shown"


def test_a_plan_that_fails_says_so_on_the_panel(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.engine.failing.add("plan")
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    assert f"[fespp] crossplot error ({PANEL}): plan failed" in capsys.readouterr().out
    assert _writes(session, _key("charts")) == [[]] and _writes(session, _key("figures")) == [[]]
    assert _writes(session, _key("meta")) == [{"kept": 0, "total": 0, "nan": 0, "axes": {}, "focus": None,
                                              "charts": [], "note": "compute failed — see the server log"}]
    assert session.busy == {f"crossplot:{PANEL}": False} and session.tasks == []
    assert session.journal[-1] == ("view_busy", f"crossplot:{PANEL}", [], False)


def test_a_chart_that_fails_keeps_what_was_read(monkeypatch, capsys):
    session = _session(monkeypatch, **{_key("ys"): [{"path": PERM}, {"path": PORO}, {"path": PERM}]})
    session.engine.failing.add("chart 2")
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    assert _run(session.tasks[0])
    assert f"[fespp] crossplot error ({PANEL}): chart 2 failed" in capsys.readouterr().out
    assert [figure["key"] for figure in _writes(session, _key("figures"))[-1]] == ["live:0", "live:1"]
    assert [chart["key"] for chart in _writes(session, _key("charts"))[-1]] == ["live:0", "live:1"]
    assert _writes(session, _key("meta"))[-1] == {"kept": 0, "total": 0, "nan": 0, "axes": {}, "focus": None,
                                                 "note": "compute failed — see the server log"}
    assert session.busy == {f"crossplot:{PANEL}": False}


def test_a_focus_that_cannot_be_drawn_gives_the_grid_back(monkeypatch):
    session = _session(monkeypatch, **{_key("focus"): "live:7"})
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    assert _run(session.tasks[0])
    figures = _writes(session, _key("figures"))[-1]
    assert [(figure["key"], figure["legend"]) for figure in figures] == [("live:0", []), ("live:1", [])]
    assert _writes(session, _key("focus")) == [None]
    drawn = _session(monkeypatch, **{_key("focus"): "live:1"})
    drawn.unit.refresh_crossplot(PANEL)
    drawn.turn()
    assert _run(drawn.tasks[0])
    assert [figure["key"] for figure in _writes(drawn, _key("figures"))[-1]] == ["live:1"]
    assert _writes(drawn, _key("focus")) == [], "the focus drawn stays"


def test_the_toolbar_writes_its_own_keys_only(monkeypatch):
    session = _session(monkeypatch)
    session.call.crossplot_set("color", PERM, PANEL)
    session.call.crossplot_set("logy", True, PANEL)
    for key, value in (("x", PERM), ("figures", None), ("meta", {}), ("nope", 1)):
        session.call.crossplot_set(key, value, PANEL)
    session.call.crossplot_set("color", PORO, "closed_9x")
    assert [entry[1:] for entry in session.journal] == [(_key("color"), PERM), (_key("logy"), True)]
    session.journal.clear()
    for value in ("live:2", "pin:0", "pin:x", "bad", None):
        session.call.crossplot_set("focus", value, PANEL)
    assert _writes(session, _key("focus")) == ["live:2", "pin:0", None, None, None]


def test_a_pin_freezes_a_chart_the_next_plan_draws(monkeypatch, capsys):
    session = _session(monkeypatch, **{_key("color"): PERM})
    session.call.crossplot_set("pin", "live:1", PANEL)
    assert [entry for entry in session.journal if entry[0] == "snapshot"] == [
        ("snapshot", PORO, {"path": PORO, "real": 2, "ts": None}, PERM,
         [("log_x", True), ("log_y", False), ("x_real", None), ("x_ts", None)])]
    session.turn()
    assert _plans(session)[0]["pins"] == [{"frozen": PORO}]
    session.journal.clear()
    for key in ("live:5", "pin:3", "live:x", "both:1"):
        session.call.crossplot_set("pin", key, PANEL)
    assert session.journal == [], "nothing to pin or to drop"
    session.state[_key("ys")] = [{"path": None}]
    session.journal.clear()
    session.call.crossplot_set("pin", "live:0", PANEL)
    assert [entry[0] for entry in session.journal] == ["snapshot"], "an empty row is not pinned"
    session.engine.failing.add("snapshot")
    session.call.crossplot_set("pin", "live:0", PANEL)
    assert f"[fespp] crossplot pin error ({PANEL}): snapshot failed" in capsys.readouterr().out


def test_dropping_a_pin_renumbers_the_focus(monkeypatch):
    session = _session(monkeypatch)
    for _pin in range(3):
        session.call.crossplot_set("pin", "live:0", PANEL)
    session.state[_key("focus")] = "pin:2"
    session.call.crossplot_set("pin", "pin:0", PANEL)
    assert session.state[_key("focus")] == "pin:1"
    session.call.crossplot_set("pin", "pin:1", PANEL)
    assert session.state[_key("focus")] is None
    session.state[_key("focus")] = "live:0"
    session.journal.clear()
    session.call.crossplot_set("pin", "pin:0", PANEL)
    assert _writes(session, _key("focus")) == [] and session.journal[-1][0] == "defer"
    session.turn()
    assert _plans(session)[-1]["pins"] == []


def test_a_box_lights_its_cells_in_the_view_in_use(monkeypatch):
    meta = {"rep_path": GRID, "axes": {"live:0": ["x", "y"], "live:1": ["x", "y"]}}
    session = _session(monkeypatch, **{_key("meta"): meta})
    session.call.crossplot_select({"chart": "live:1", "range": {"x": [0, 1], "y": [0, 1]}}, PANEL)
    blocks = [("block", GRID)]
    assert session.journal == [
        ("cells", PORO, PORO, [("log_x", True), ("log_y", False), ("sel", {"chart": "live:1", "range": {
            "x": [0, 1], "y": [0, 1]}}), ("x_real", None), ("x_ts", None), ("y_real", 2), ("y_ts", None)]),
        ("select_ids", blocks, "CELLS", [3, 4], "view_1"), ("drop_inputs", "view_1"),
        ("record_selection", "view_1", blocks, "CELLS", [3, 4]),
        ("state", _key("meta"), dict(meta, selected="2 cells selected")), ("mark_all_dirty",), ("flush",)]
    assert session.state[_key("meta")] is not meta and "selected" not in meta
    nowhere = _session(monkeypatch, active=None, **{_key("meta"): meta})
    nowhere.call.crossplot_select(None, PANEL)
    assert nowhere.journal == [("select_ids", [], "CELLS", [], ""), ("state", _key("meta"), dict(meta, selected="")),
                               ("mark_all_dirty",), ("flush",)]


def test_a_pinned_chart_a_well_log_or_no_chart_selects_nothing(monkeypatch, capsys):
    session = _session(monkeypatch, **{_key("meta"): {"rep_path": GRID, "axes": {"pin:0": ["x", "y"]}}})
    session.call.crossplot_select({"chart": "pin:0"}, PANEL)
    session.call.crossplot_select({"chart": "live:4"}, PANEL)
    assert session.journal == [("state", _key("meta"), {"rep_path": GRID, "axes": {"pin:0": ["x", "y"]},
                                                        "selected": "pinned chart: selection off"})]
    log = _session(monkeypatch, **{_key("meta"): {"rep_path": LOG_FRAME}})
    log.call.crossplot_select({"chart": "live:0"}, PANEL)
    log.call.crossplot_select(None, PANEL)
    assert [entry[2]["selected"] for entry in log.journal] == [
        "selection on a well log is not linked to the 3D view", ""]
    broken = _session(monkeypatch, **{_key("meta"): {"rep_path": GRID, "axes": {"live:0": ["x", "y"]}}})
    broken.engine.failing.add("cells")
    broken.call.crossplot_select({"chart": "live:0"}, PANEL)
    assert f"[fespp] crossplot select error ({PANEL}): cells failed" in capsys.readouterr().out
    assert broken.journal == []


def test_a_closed_panel_lets_go_of_its_keys_and_pins(monkeypatch):
    session = _session(monkeypatch, ui_crossplot_panels=[PANEL, "other_1x"])
    session.call.crossplot_set("pin", "live:0", PANEL)
    session.journal.clear()
    session.unit.drop_figures(PANEL)
    assert session.journal == [("state", _key("figures"), []), ("state", _key("charts"), [])]
    session.journal.clear()
    session.unit.drop_crossplot(PANEL)
    assert _writes(session, "ui_crossplot_panels") == [["other_1x"]]
    dropped = {entry[1]: entry[2] for entry in session.journal if entry[1].endswith(PANEL)}
    assert dropped == {_key(name): [] if name in ("figures", "charts") else None
                       for name in state_registry.CROSSPLOT.keys}
    session.journal.clear()
    session.unit.drop_figures(PANEL)
    session.call.crossplot_set("color", PERM, PANEL)
    assert session.journal == [], "closed: nothing written for it"
    session.state.ui_crossplot_panels = [PANEL]
    session.state[_key("ys")] = [{"path": PERM}]
    session.unit.refresh_crossplot(PANEL)
    session.turn()
    assert _plans(session)[-1]["pins"] == [], "its pins forgotten"


@pytest.mark.parametrize("scrubbed, x_after, rows_after", [
    ([PORO], None, [{"path": PERM, "real": None, "ts": None}, {"path": None, "real": 2, "ts": None}]),
    ([], PORO, None),
])
def test_a_recipe_changed_scrubs_every_panel_and_draws_it_again(monkeypatch, scrubbed, x_after, rows_after):
    session = _session(monkeypatch, ui_crossplot_panels=[PANEL, "other_1x"], **{_key("color"): PERM})
    session.unit.refresh_all(scrubbed)
    assert session.state[_key("x")] == x_after and session.state[_key("color")] == PERM
    assert _writes(session, _key("ys")) == ([rows_after] if rows_after else [])
    assert [entry[1] for entry in session.journal if entry[0] == "defer"] == [
        f"crossplot-plan:{PANEL}", "crossplot-plan:other_1x"]
