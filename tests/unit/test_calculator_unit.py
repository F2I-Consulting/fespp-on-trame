"""The derived-property calculator (units/calculator) over a fake session:
what the panel, its doors and the session call keep their names; the button
opens one panel, seeded once and followed, a property opens it on its grid
and a log channel says why it cannot; typing is debounced; the panel lists
the grids, the chips of the grid picked with the axes to pin, and previews
the formula at full resolution, or says why it cannot; a recipe created,
made as A − B or as percentiles, edited, cancelled or deleted reaches the
cross-plots (units/crossplot, their axes scrubbed of a deleted recipe) and
the Statistics view; an unloaded grid's recipes go stale."""
from types import SimpleNamespace

import numpy as np
import pytest

from fesviz.app.core import state_registry
from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine import crossplot_dispatch
from fesviz.engine import derived_props
from fesviz.engine import stats_dispatch
from fesviz.engine import vtk_log
from fesviz.engine.utils import numfmt
from fesviz.units.calculator import Calculator
from fesviz.units.crossplot import Crossplot
from tests.unit.test_colormap_unit import Journal, State

PANEL = "calculator_1"
GRID, OTHER, FRAME = "/data/_gridfolder_1/_grid_1", "/data/_gridfolder_2/_grid_2", "/data/_wellfolder_3/_frame_3"
PORO, PERM, SOIL, NTG = f"{GRID}/poro", f"{GRID}/perm", f"{GRID}/soil", f"{OTHER}/ntg"
GR = f"{FRAME}/gr"
PHI2 = derived_props.path_for(GRID, "Phi2")
P90 = derived_props.path_for(GRID, "P90_Poro")
# the tree: node -> (node id, kind, its representation's id)
NODES = {GRID: (1, "IjkGrid", 1), OTHER: (2, "IjkGrid", 2), FRAME: (3, "Frame", 3), PORO: (4, "Property", 1),
         GR: (5, "Property", 3), NTG: (6, "Property", 2)}
# the properties loaded per grid: path -> (title, kind)
PROPS = {GRID: {PORO: ("Porosity", "ContinuousProperty"), PERM: ("perm", "MultiRealization Continuous"),
                SOIL: ("Oil sat", "TimeSeries Continuous")}}


class _Controller:
    """A trame controller: `set(name)` binds a function; the other
    controllers the panel calls are noted; a name nothing bound is no
    attribute (a figure's widget not mounted yet)."""

    def __init__(self, journal):
        self._journal = journal

    def set(self, name):
        def bind(function):
            setattr(self, name, function)
            return function
        return bind

    def add_to_stats(self, path):
        self._journal.note("add_to_stats", path)


class _Store:
    """The derived store, its calls noted; `answers`: what preview,
    create and create_percentile give back."""

    def __init__(self, journal):
        self.journal = journal
        self.answers = {"preview": ({"n": 1200, "nan": 3, "min": 0.25, "values": np.array([0.1, np.nan, 0.3])}, ""),
                        "create": ("", {}), "percentile": {}}
        self.recipes = {PHI2: {"name": "Phi2", "rep_path": GRID, "expression": "poro*2", "uom": "m3/m3",
                               "prop_kind": "ContinuousProperty", "vtk_name": "Phi2"},
                        P90: {"name": "P90_Poro", "type": "percentile", "rep_path": GRID, "vtk_name": "P90_Poro",
                              "uom": ""}}

    def preview(self, state, tree, sources, rep_path, expression, editing_name=None):
        self.journal.note("preview", rep_path, expression, editing_name)
        answer = self.answers["preview"]
        if isinstance(answer, Exception):
            raise answer
        return dict(answer[0]) if answer[0] is not None else None, answer[1]

    def create(self, state, tree, rep_path, name, expression, uom="", prop_kind="", editing_name=None, role=""):
        self.journal.note("create", rep_path, name, expression, uom, prop_kind, editing_name, role)
        return self.answers["create"]

    def create_percentile(self, state, tree, rep_path, source_path, quantile, name=""):
        self.journal.note("create_percentile", rep_path, source_path, quantile, name)
        return self.answers["percentile"].get(name, ""), {}

    def publish(self, state):
        self.journal.note("publish")

    def get(self, path):
        return self.recipes.get(path)

    def delete(self, path):
        self.journal.note("delete", path)

    def mark_stale_for_loaded(self, loaded):
        self.journal.note("stale", list(loaded))

    def loaded_props_of_rep(self, state, tree, rep_path):
        return dict(PROPS.get(rep_path, {}))

    def defs_for_rep(self, rep_path):
        return [recipe for recipe in self.recipes.values() if recipe["rep_path"] == rep_path]


def _axes(state, tree, path):
    if path == SOIL:
        return {"ts": [0, 1]}
    if path == PHI2:
        raise RuntimeError("no axis")
    return {"reals": [0, 1, 2]} if path == PERM else {}


def _session(monkeypatch, add_view=None, **values):
    """The calculator of a session holding PORO, PERM, SOIL, NTG and a log
    channel GR, a cross-plot panel open beside it."""
    journal = Journal()
    for name, fake in (("_rep_path_for_array_path", lambda tree, path: path.rsplit("/", 1)[0]),
                       ("_rep_title_for_array_path", lambda tree, path: "Grid 1" if path.startswith(GRID) else ""),
                       ("_unit_for_array_path", lambda tree, path: "m3/m3"),
                       ("_title_and_kind", lambda tree, path: (PROPS[GRID].get(path, ("",))[0], ""))):
        monkeypatch.setattr(stats_dispatch, name, fake)
    monkeypatch.setattr(crossplot_dispatch, "axis_options", _axes)
    monkeypatch.setattr(vtk_log, "time", SimpleNamespace(sleep=lambda seconds: None))
    state = State(journal, **{"ui_loaded_array_paths": [PORO, PERM, SOIL, NTG, GR],
                              "ui_loaded_rep_paths": [GRID, OTHER, FRAME], "ui_crossplot_panels": ["compare_1x"],
                              "ui_crossplot_x_compare_1x": PHI2, "ui_crossplot_ys_compare_1x": [{"path": PORO}],
                              **values})
    deferred, scheduled = [], {}

    def defer(name, function, views=None):
        journal.note("defer", name, views)
        deferred.append(function)

    def batch(key, callback, delay=None):
        journal.note("schedule", key)
        scheduled[key] = callback
    views = SimpleNamespace(add_view=add_view or (lambda kind: journal.note("add_view", kind) or PANEL))
    tree = SimpleNamespace(find_node_id=lambda path: NODES.get(path, (None,))[0],
                           find_type=lambda node_id: {n[0]: n[1] for n in NODES.values()}.get(node_id),
                           find_representation_node=lambda node_id: {n[0]: n[2] for n in NODES.values()}.get(node_id),
                           find_path=lambda node_id: {n[0]: path for path, n in NODES.items()}.get(node_id))
    store = _Store(journal)
    controller = _Controller(journal)
    core = SimpleNamespace(state=state, controller=controller, ctx=SimpleNamespace(), tree=tree, lifecycle=Lifecycle(),
                           multi_view=lambda: views, source_registry="sources", derived_store=store,
                           batcher=SimpleNamespace(schedule=batch), scheduler=None, selection=None)
    # the cross-plots' refreshes are noted, never run
    crossplot = Crossplot(core, blocks_for_rep=None, busy_flags={},
                          defer=lambda name, function, views=None: journal.note("defer", name, views),
                          record_selection=None, select_ids=None)
    unit = Calculator(core, defer=defer, node_title=lambda path: "GR" if path == GR else "",
                      property_or_note=lambda path, what: journal.note("asked", path, what) or path in NODES,
                      rebuild_compare_tree=lambda: journal.note("rebuild_compare_tree"),
                      refresh_crossplots=crossplot.refresh_all, say=lambda text: journal.note("say", text))

    def turn():
        """The deferred work runs."""
        while deferred:
            deferred.pop(0)()
    return SimpleNamespace(unit=unit, call=controller, state=state, journal=journal, store=store, views=views,
                           turn=turn, scheduled=scheduled)


def _writes(session, key):
    return [entry[2] for entry in session.journal if entry[:2] == ("state", key)]


def _key(name):
    return f"ui_calc_{name}_{PANEL}"


def _opened(monkeypatch, **values):
    """A session whose panel is open on GRID, its work run, then holding
    `values`."""
    session = _session(monkeypatch)
    session.call.open_calculator(PORO)
    session.turn()
    for key, value in values.items():
        session.state[key] = value
    session.journal.clear()
    return session


def test_the_names_the_panel_and_its_doors_call(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith(("_", "crossplot_"))) == [
        "calc_act", "calc_cancel_edit", "calc_create", "calc_delete", "calc_diff", "calc_edit",
        "calc_make_percentiles", "open_calculator"]
    assert [keys for keys, _watcher in session.state.watched] == [("ui_loaded_rep_paths",)]
    assert session.journal == [] and tuple(session.unit.panel_keys) == state_registry.CALCULATOR.keys
    for name in ("refresh_calculator", "derived_fanout"):
        assert callable(getattr(session.unit, name))


def test_the_button_opens_one_panel_seeded_and_followed(monkeypatch):
    session = _session(monkeypatch)
    session.call.open_calculator()
    seeded = {entry[1]: entry[2] for entry in session.journal if entry[0] == "state" and entry[1].endswith(PANEL)}
    assert list(seeded) == [_key(name) for name in state_registry.CALCULATOR.keys]
    assert seeded[_key("rep")] is None and seeded[_key("kind")] == "ContinuousProperty"
    assert seeded[_key("status")] == {"error": "", "ok": False, "summary": ""}
    assert seeded[_key("figure")] == {"data": [], "layout": {}} and seeded[_key("mr_pick")] is None
    assert session.journal[:2] == [("add_view", "calculator"), ("state", "ui_calc_panels", [PANEL])]
    assert session.journal[-2:] == [("publish",), ("defer", f"calculator:{PANEL}", [PANEL])]
    assert [keys for keys, _watcher in session.state.watched][1:] == [(_key("rep"), _key("expr"))]
    session.journal.clear()
    session.call.open_calculator(NTG)
    assert session.journal == [("asked", NTG, "a derived property"), ("add_view", "calculator"),
                               ("state", _key("rep"), OTHER), ("publish",), ("defer", f"calculator:{PANEL}", [PANEL])]
    assert len(session.state.watched) == 2, "followed once"


def test_a_property_opens_it_on_its_grid_a_log_channel_says_why_not(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.call.open_calculator(PORO)
    assert _writes(session, _key("rep")) == [GRID]
    session.journal.clear()
    session.call.open_calculator(GR)
    assert session.journal == [("asked", GR, "a derived property"), (
        "say", "GR is a well-log channel — a derived property needs a grid property: right-click one under a grid.")]
    session.journal.clear()
    session.call.open_calculator("/data/not/a/property")
    assert session.journal == [("asked", "/data/not/a/property", "a derived property")]

    def refused(kind):
        raise RuntimeError("no room")
    broken = _session(monkeypatch, add_view=refused)
    broken.call.open_calculator()
    assert "[fespp] open calculator error: no room" in capsys.readouterr().out and broken.journal == []


def test_typing_is_debounced(monkeypatch):
    session = _opened(monkeypatch)
    watcher = session.state.watched[1][1]
    watcher(**session.state._values)
    watcher(**session.state._values)
    assert session.journal == [("schedule", f"calc:{PANEL}")] * 2
    session.journal.clear()
    session.scheduled[f"calc:{PANEL}"]()
    assert session.journal == [("defer", f"calculator:{PANEL}", [PANEL])]


def test_the_panel_lists_the_grids_the_chips_and_what_they_can_pin(monkeypatch):
    session = _opened(monkeypatch)
    session.unit.refresh_calculator(PANEL)
    session.turn()
    assert _writes(session, _key("rep_choices")) == [[{"title": "Grid 1", "value": GRID},
                                                       {"title": "_grid_2", "value": OTHER}]]
    chips = _writes(session, _key("prop_chips"))[0]
    assert [(chip["label"], chip["ident"], chip["derived"]) for chip in chips] == [
        ("Oil sat (TS)", "Oilsat", False), ("perm (MR)", "perm", False), ("Porosity", "Porosity", False),
        ("ƒ Phi2", "Phi2", True), ("ƒ P90_Poro", "P90_Poro", True)]
    assert chips[0]["uom"] == "m3/m3" and chips[3]["path"] == PHI2
    assert _writes(session, _key("axes")) == [{"Oilsat": {"reals": [], "ts": [0, 1]},
                                               "perm": {"reals": [0, 1, 2], "ts": []}}]
    assert _writes(session, _key("mr_props")) == [[{"title": "perm", "value": PERM}]]


def test_a_formula_is_previewed_at_full_resolution(monkeypatch):
    session = _opened(monkeypatch, **{_key("expr"): " poro*2 ", _key("editing"): "Phi2"})
    session.unit.refresh_calculator(PANEL)
    session.turn()
    assert ("preview", GRID, "poro*2", "Phi2") in session.journal
    assert _writes(session, _key("preview")) == [{"n": 1200, "nan": 3, "min": 0.25}]
    assert _writes(session, _key("status")) == [{"error": "", "ok": True, "summary": (
        f"{numfmt.fmt_int(1200)} cells · {numfmt.fmt_int(3)} NaN · ready")}]
    figure = _writes(session, _key("figure"))[0]
    assert figure["layout"]["uirevision"] == f"{GRID}|poro*2" and len(figure["data"]) == 1
    assert sum(figure["data"][0]["y"]) == 2, "the finite values only"
    shown = []
    setattr(session.call, f"update_calc_figure_{PANEL}", shown.append)
    session.store.answers["preview"] = ({"n": 5, "nan": 5}, "")
    session.journal.clear()
    session.unit.refresh_calculator(PANEL)
    session.turn()
    assert _writes(session, _key("figure")) == [] and len(shown) == 1 and len(shown[0].data) == 0


@pytest.mark.parametrize("values, answer, says", [
    ({"ui_calc_rep_calculator_1": None, "ui_calc_expr_calculator_1": "poro*2"}, None, "Pick a grid first."),
    ({"ui_calc_expr_calculator_1": "  "}, None, ""),
    ({"ui_calc_expr_calculator_1": "poro*"}, (None, "syntax error"), "syntax error"),
    ({"ui_calc_expr_calculator_1": "poro*2"}, ({"n": 1}, "no grid"), "no grid"),
    ({"ui_calc_expr_calculator_1": "poro*2"}, (None, ""), "compute failed"),
    ({"ui_calc_expr_calculator_1": "poro*2"}, RuntimeError("boom"), "compute failed: boom"),
])
def test_no_preview_says_why(monkeypatch, values, answer, says):
    session = _opened(monkeypatch)
    for key, value in values.items():
        session.state[key] = value
    if answer is not None:
        session.store.answers["preview"] = answer
    session.journal.clear()
    session.unit.refresh_calculator(PANEL)
    session.turn()
    assert _writes(session, _key("preview")) == [{}]
    assert _writes(session, _key("figure")) == [{"data": [], "layout": {}}]
    assert _writes(session, _key("status")) == [{"error": says, "ok": False, "summary": ""}]


def test_a_closed_panel_is_not_computed(monkeypatch):
    session = _opened(monkeypatch, ui_calc_panels=[])
    session.unit.refresh_calculator(PANEL)
    session.turn()
    assert session.journal == [("defer", f"calculator:{PANEL}", [PANEL])]


def test_create_keeps_the_recipe_and_tells_every_consumer(monkeypatch):
    session = _opened(monkeypatch, **{_key("name"): "Phi3", _key("expr"): "poro*3", _key("uom"): "",
                                      _key("kind"): None, _key("editing"): ""})
    session.call.calc_create(PANEL)
    assert session.journal == [
        ("create", GRID, "Phi3", "poro*3", "", "ContinuousProperty", None, ""),
        ("state", _key("editing"), ""), ("state", _key("name"), ""), ("publish",),
        ("defer", f"calculator:{PANEL}", [PANEL]), ("defer", "crossplot-plan:compare_1x", ["compare_1"]),
        ("rebuild_compare_tree",)]
    session.store.answers["create"] = ("Phi3 collides with a property", {})
    session.state[_key("status")] = {"error": "", "ok": True, "summary": "ready"}
    session.journal.clear()
    session.call.calc_create(PANEL)
    assert session.journal[1:] == [("state", _key("status"), {"error": "Phi3 collides with a property", "ok": False,
                                                              "summary": "ready"})]


def test_the_difference_row_is_a_create_with_its_role(monkeypatch):
    session = _opened(monkeypatch)
    session.call.calc_diff(PANEL, "poro - perm", "dPP", None)
    assert session.journal[:6] == [
        ("state", _key("expr"), "poro - perm"), ("state", _key("name"), "dPP"), ("state", _key("uom"), ""),
        ("state", _key("kind"), "ContinuousProperty"), ("state", _key("editing"), ""),
        ("create", GRID, "dPP", "poro - perm", "", "ContinuousProperty", None, "difference")]


def test_percentiles_make_the_three_deliverables(monkeypatch):
    session = _opened(monkeypatch)
    session.store.answers["percentile"] = {"P90_perm": "P90_perm collides", "P50_perm": "no realization",
                                           "P10_perm": "out of memory"}
    session.call.calc_make_percentiles(PANEL, PERM)
    assert [entry[3:] for entry in session.journal if entry[0] == "create_percentile"] == [
        (10, "P90_perm"), (50, "P50_perm"), (90, "P10_perm")]
    assert _writes(session, _key("status"))[0]["error"] == "no realization"
    assert session.journal[-4:] == [("publish",), ("defer", f"calculator:{PANEL}", [PANEL]),
                                    ("defer", "crossplot-plan:compare_1x", ["compare_1"]), ("rebuild_compare_tree",)]
    session.journal.clear()
    session.call.calc_make_percentiles(PANEL, "")
    session.state[_key("rep")] = None
    session.call.calc_make_percentiles(PANEL, PERM)
    assert session.journal == [("state", _key("rep"), None)]


def test_a_recipe_is_edited_cancelled_or_deleted(monkeypatch):
    session = _opened(monkeypatch)
    session.call.calc_edit(PHI2, PANEL)
    assert [entry[1:] for entry in session.journal] == [
        (_key("rep"), GRID), (_key("expr"), "poro*2"), (_key("name"), "Phi2"), (_key("uom"), "m3/m3"),
        (_key("kind"), "ContinuousProperty"), (_key("editing"), "Phi2"), (f"calculator:{PANEL}", [PANEL])]
    session.journal.clear()
    session.call.calc_edit(P90, PANEL)
    session.call.calc_edit("derived:///nowhere#X", PANEL)
    assert _writes(session, _key("status"))[0]["error"].startswith("A percentile recipe has no formula to edit")
    assert len(session.journal) == 1
    session.journal.clear()
    session.call.calc_cancel_edit(PANEL)
    assert session.journal == [("state", _key("editing"), ""), ("state", _key("name"), "")]
    session.journal.clear()
    session.call.calc_delete(PHI2, PANEL)
    assert session.journal == [("delete", PHI2), ("publish",), ("defer", f"calculator:{PANEL}", [PANEL]),
                               ("state", "ui_crossplot_x_compare_1x", None),
                               ("defer", "crossplot-plan:compare_1x", ["compare_1"]), ("rebuild_compare_tree",)]


def test_the_recipe_buttons_are_routed_here(monkeypatch):
    session = _opened(monkeypatch)
    session.call.calc_act("stats", PHI2, PANEL)
    session.call.calc_act("edit", "derived:///nowhere#X", PANEL)
    session.call.calc_act("delete", PHI2, PANEL)
    session.call.calc_act("stats", "", PANEL)
    session.call.calc_act("rename", PHI2, PANEL)
    assert [entry[0] for entry in session.journal] == ["add_to_stats", "delete", "publish", "defer", "state",
                                                       "defer", "rebuild_compare_tree"]


def test_an_unloaded_grid_s_recipes_go_stale(monkeypatch):
    session = _opened(monkeypatch)
    session.state.ui_loaded_rep_paths = [OTHER]
    session.journal.clear()
    session.state.watched[0][1](**session.state._values)
    assert session.journal == [("stale", [OTHER]), ("publish",), ("defer", f"calculator:{PANEL}", [PANEL])]
