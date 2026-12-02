"""The Data health view (units/data_health) over a fake session: its calls,
its watch and its keys keep their names; the table is read with the data's
bounds and its CSV, behind its view's bar, only while the view is open; its
door opens the view and says it is reading; a failure is said in the table;
a tree's right-click names ONE object, twice in a row arriving twice; a
row's click activates its object in the 3D view in use, brought to the
front."""
from types import SimpleNamespace

import pytest

from fesviz.engine import health_dispatch
from fesviz.units import data_health as data_health_module
from fesviz.units.data_health import DataHealth
from tests.unit.fake_session import Journal, Views, core_of


def make_data_health(core, **lent):
    """The unit under test as boot makes it."""
    return DataHealth(core, **lent)


class Source:
    """The active source: its bounds, or none to give."""

    def __init__(self, bounds):
        self.bounds = bounds

    def GetDataInformation(self):
        if self.bounds is None:
            raise RuntimeError("no data information")
        return SimpleNamespace(GetBounds=lambda: tuple(self.bounds))


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    views = Views(journal, view_1="render", view_2="render")
    source = Source([0.0, 1.0, 0.0, 1.0, -10.0, 0.0])

    def compute(state, tree, crs_probe=None, bounds=None, far=None):
        journal.note("compute", tree, crs_probe(), bounds, far)
        if source.bounds == "broken":
            raise ValueError("a node vanished")
        return {"summary": {"errors": 1}, "findings": [{"text": "PORO has no unit"}]}

    monkeypatch.setattr(health_dispatch, "compute", compute)
    monkeypatch.setattr(health_dispatch, "csv_payload", lambda table: {"name": "health", "rows": len(table["findings"])})
    monkeypatch.setattr(data_health_module, "show_in_tree",
                        lambda activation, cards, state, view_id, path: journal.note("show_in_tree", view_id, path))
    core = core_of(journal, views, tree="the tree", activation="activation", cards="cards",
                   active_data_source=SimpleNamespace(get_source=lambda: source, store_paths="the store's rows"))
    make_data_health(core, any_usable_crs=lambda: "crs usable",
                     defer=lambda name, work: (journal.note("defer", name), work()),
                     display_title=lambda path, fallback="": {"/data/_w": "W-1"}.get(path, fallback),
                     node_title=lambda path: {"/data/_g": "Grid G"}.get(path))
    journal.clear()
    return SimpleNamespace(core=core, call=core.controller, state=core.state, journal=journal, views=views,
                           source=source)


def _tables(session):
    return [entry[2] for entry in session.journal if entry[:2] == ("state", "ui_health")]


def test_its_calls_its_watch_and_its_keys_keep_their_names(session):
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == sorted(
        ["health_compute", "open_health", "health_refresh", "health_focus", "health_activate"])
    assert [keys for keys, _function in session.state.watched] == [
        ("assembly_rev", "lazy_rev", "vtk_log_messages", "ui_invalid_node_errors", "ui_empty_geometry")]
    assert DataHealth.owned_keys == {"ui_health": {}, "ui_health_focus": {}}
    assert (session.state.ui_health, session.state.ui_health_focus) == ({}, {})


def test_the_table_is_read_with_the_bounds_and_its_csv_while_its_view_is_open(session):
    session.state.moved("lazy_rev")
    assert _tables(session) == [] and session.journal == [("defer", "health")]
    session.views.kinds["health_3"] = "health"
    session.state.moved("assembly_rev", "ui_empty_geometry")
    assert session.journal[-2] == ("compute", "the tree", "crs usable", [0.0, 1.0, 0.0, 1.0, -10.0, 0.0],
                                   "the store's rows")
    assert _tables(session) == [{"summary": {"errors": 1}, "findings": [{"text": "PORO has no unit"}],
                                 "csv": {"name": "health", "rows": 1}}]


def test_no_bounds_to_give_reads_the_table_without(session):
    session.source.bounds = None
    assert session.call.health_compute()["csv"] == {"name": "health", "rows": 1}
    assert session.journal[-1][3] is None


def test_the_door_opens_the_view_and_says_it_is_reading(session):
    session.call.open_health()
    assert session.journal[:3] == [("add_view", "health"), ("state", "ui_health", {"note": "Reading the loaded data…"}),
                                   ("defer", "health")]
    assert _tables(session)[-1]["summary"] == {"errors": 1}
    session.call.health_refresh("the button's event")
    assert session.journal[-3][0] == "defer" and len(_tables(session)) == 3


def test_a_failure_is_said_in_the_table(session, capsys):
    session.views.kinds["health_3"] = "health"
    session.source.bounds = "broken"
    session.call.health_refresh()
    assert _tables(session)[-1] == {"summary": {}, "findings": [], "note": "error: a node vanished",
                                    "csv": {"name": "", "header": []}}
    assert "health error: a node vanished" in capsys.readouterr().out


def test_a_tree_s_right_click_names_one_object_twice_in_a_row_arriving_twice(session):
    session.call.health_focus("/data/_g")
    session.call.health_focus("/data/_g")
    session.call.health_focus("/data/_w")
    session.call.health_focus("/data/folder/_unnamed")
    focus = [entry[2] for entry in session.journal if entry[:2] == ("state", "ui_health_focus")]
    assert focus == [{"text": "Grid G", "n": 1}, {"text": "Grid G", "n": 2}, {"text": "W-1", "n": 3},
                     {"text": "_unnamed", "n": 4}]
    assert session.journal.count(("add_view", "health")) == 4


def test_a_row_s_click_activates_its_object_in_the_3d_view_in_use(session):
    session.state.fespp_render_panels = [{"id": "view_1"}, {"id": "view_2"}]
    session.state.fespp_active_panel_id = "stats_1"
    session.state.fespp_last_render_panel_id = "view_2"
    session.journal.clear()
    session.call.health_activate("/data/_g")
    assert list(session.journal) == [("active_panel", "view_2"), ("show_in_tree", "view_2", "/data/_g")]
    session.state.fespp_render_panels = []
    session.call.health_activate("/data/_w")
    assert session.journal[-2:] == [("active_panel", "view_1"), ("show_in_tree", "view_1", "/data/_w")]


def test_a_row_s_click_without_a_path_or_a_view_does_nothing(session):
    session.call.health_activate("")
    session.views.kinds = {}
    session.call.health_activate("/data/_g")
    assert session.journal == []
