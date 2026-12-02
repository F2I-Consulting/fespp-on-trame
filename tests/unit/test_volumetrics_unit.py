"""The Volumetrics card of a 3D view (units/volumetrics) over a fake session:
its calls, its watch and its key keep their names; the card shows its view's
grid, the terms picked from its kinds, its result and its CSV, a closed view
none; a grid the reader picked stays while it is loaded, a gone one replaced
and its terms picked again, a term whose property went emptied; what the
card sets is read as numbers, a flag or a path; the contacts are planes
through the data at the view's exaggeration, never on the Earth nor without
bounds, put away as they change; the volumes are computed, a failure said;
what is read moving, every live view's card follows."""
from types import SimpleNamespace

import pytest

from fesviz.app.views import per_view_state
from fesviz.engine import grid_cells
from fesviz.engine import volumetrics_dispatch
from fesviz.units import volumetrics as volumetrics_module
from fesviz.units.volumetrics import Volumetrics
from tests.unit.fake_session import Journal, Views, core_of

GRID, OTHER = "/data/_grid", "/data/_other"
PROPS = {GRID: [{"path": f"{GRID}/_phi", "kind": "porosity"}, {"path": f"{GRID}/_sw", "kind": "water saturation"}],
         OTHER: [{"path": f"{OTHER}/_ntg", "kind": "net to gross ratio"}]}
# the term of the card each kind is picked for (engine/grid_cells.auto_pick)
TERM_OF_KIND = {"porosity": "poro", "net to gross ratio": "ntg", "water saturation": "sw"}


def make_volumetrics(core, **lent):
    """The unit under test as boot makes it."""
    return Volumetrics(core, **lent)


class Simple:
    """paraview.simple as the contacts use it: planes made, shown, hidden
    and deleted, each noted."""

    def __init__(self, journal):
        self.journal = journal

    def Plane(self, registrationName):
        self.journal.note("Plane", registrationName)
        return SimpleNamespace(name=registrationName)

    def Show(self, plane, view):
        self.journal.note("Show", plane.name, view)
        return SimpleNamespace()

    def Hide(self, plane, view):
        self.journal.note("Hide", plane.name, view)

    def Delete(self, plane):
        self.journal.note("Delete", plane.name)


class Displays:
    """The displays a view draws outside its composite."""

    def __init__(self, journal):
        self.journal, self.entries = journal, {}

    def add(self, view_id, key, kind, display=None, close=None):
        self.journal.note("displays.add", view_id, key, kind)
        self.entries[(view_id, key)] = (display, close)

    def remove(self, view_id, key):
        self.journal.note("displays.remove", view_id, key)
        self.entries.pop((view_id, key), None)


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    loaded = SimpleNamespace(grids=[GRID, OTHER], live={"view_1", "view_2"})
    monkeypatch.setattr(per_view_state, "is_live", lambda view_id: view_id in loaded.live)
    monkeypatch.setattr(volumetrics_dispatch, "grid_choices",
                        lambda state, tree: [{"path": grid, "title": grid[7:]} for grid in loaded.grids])
    monkeypatch.setattr(volumetrics_dispatch, "csv_payload", lambda result: {"rows": len(result.get("rows", []))})
    monkeypatch.setattr(volumetrics_dispatch, "percentile_warnings", lambda params, props: [params["poro"]])
    monkeypatch.setattr(grid_cells, "property_choices", lambda state, tree, grid: list(PROPS.get(grid, [])))
    monkeypatch.setattr(grid_cells, "auto_pick", lambda props: {TERM_OF_KIND[prop["kind"]]: prop["path"]
                                                                 for prop in props})
    monkeypatch.setattr(volumetrics_module, "pvsimple", Simple(journal))
    views = Views(journal, view_1="render", view_2="render", globe_1="globe")
    views.views = {"view_1": "pv view_1", "view_2": "pv view_2", "globe_1": "pv globe_1"}
    source = SimpleNamespace(bounds=[0.0, 100.0, 0.0, 50.0, -3000.0, -2000.0])
    core = core_of(journal, views, tree="the tree", source_registry="the sources", displays=Displays(journal),
                   scheduler=SimpleNamespace(mark_dirty=lambda view_id: journal.note("mark_dirty", view_id),
                                             flush=lambda: journal.note("render")),
                   active_data_source=SimpleNamespace(get_source=lambda: SimpleNamespace(
                       GetDataInformation=lambda: SimpleNamespace(GetBounds=lambda: list(source.bounds)))))
    unit = make_volumetrics(
        core, display_title=lambda path: f"title of {path}",
        globe_scene=lambda view_id: "the Earth" if view_id == "globe_1" else None,
        pv_view_of=lambda view_id: views.views.get(view_id),
        set_tool_target=lambda view_id, tool, title: journal.note("set_tool_target", view_id, tool, title),
        volumetrics_rep=lambda view_id: {"view_2": OTHER}.get(view_id, ""))
    journal.clear()
    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=core.state, journal=journal,
                           loaded=loaded, source=source, displays=core.displays)


def _card(session, view_id="view_1"):
    return getattr(session.state, f"ui_volumetrics__{view_id}")


def _named(session, *names):
    return [entry for entry in session.journal if entry[0] in names]


def test_its_calls_its_watch_and_its_key_keep_their_names(session):
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == [
        "volumetrics_compute", "volumetrics_refresh", "volumetrics_set"]
    assert [keys for keys, _function in session.state.watched] == [("ui_loaded_array_paths", "ui_loaded_rep_paths")]
    assert Volumetrics.owned_keys == {"ui_volumetrics__": None}
    assert session.unit.by_view == {} and session.journal == []


def test_the_card_shows_its_view_s_grid_its_terms_and_its_csv(session):
    session.call.volumetrics_refresh("view_2")
    card = _card(session, "view_2")
    assert card["grids"] == [{"path": GRID, "title": "grid"}, {"path": OTHER, "title": "other"}]
    assert card["props"] == PROPS[OTHER] and card["params"]["grid"] == OTHER
    assert (card["params"]["ntg"], card["params"]["poro"]) == (f"{OTHER}/_ntg", "")
    assert card["csv"] == {"rows": 0} and card["percentile_terms"] == [""]
    assert session.journal[-1] == ("set_tool_target", "view_2", "volumetrics", f"title of {OTHER}")
    session.call.volumetrics_refresh("view_9")
    session.unit.push_volumetrics("")
    assert getattr(session.state, "ui_volumetrics__view_9") is None


def test_a_picked_grid_stays_while_loaded_a_gone_one_is_replaced(session):
    session.call.volumetrics_set("grid", OTHER, "view_1")
    assert _card(session)["params"]["grid"] == OTHER
    session.call.volumetrics_set("ntg", f"{OTHER}/_ntg_old", "view_1")
    session.call.volumetrics_refresh("view_1")
    assert _card(session)["params"]["ntg"] == ""
    session.loaded.grids = [GRID]
    session.call.volumetrics_refresh("view_1")
    params = _card(session)["params"]
    assert (params["grid"], params["poro"], params["sw"]) == (GRID, f"{GRID}/_phi", f"{GRID}/_sw")
    session.loaded.grids = []
    session.call.volumetrics_refresh("view_1")
    assert _card(session)["params"]["grid"] == "" and session.journal[-1][-1] == ""


def test_what_the_card_sets_is_read_as_numbers_a_flag_or_a_path(session):
    for key, value in (("goc", "2100.5"), ("owc", "deep"), ("bo", 1.2), ("rf_gas", ""), ("show_contacts", "yes"),
                       ("region", None), ("no such term", 3)):
        session.call.volumetrics_set(key, value, "view_1")
    params = _card(session)["params"]
    assert (params["goc"], params["owc"], params["bo"], params["rf_gas"]) == (2100.5, None, 1.2, None)
    assert params["show_contacts"] is True and params["region"] == "" and "no such term" not in params


def test_the_contacts_are_planes_through_the_data_at_the_view_s_exaggeration(session):
    session.state.ui_scale_z__view_1 = 2.0
    session.call.volumetrics_set("grid", GRID, "view_1")
    session.call.volumetrics_set("goc", 2100, "view_1")
    session.call.volumetrics_set("owc", "2300", "view_1")
    session.journal.clear()
    session.call.volumetrics_set("show_contacts", True, "view_1")
    assert _named(session, "Plane", "Show", "displays.add", "render") == [
        ("Plane", "contact_goc__view_1"), ("Show", "contact_goc__view_1", "pv view_1"),
        ("displays.add", "view_1", "plane:goc", "contact_plane"),
        ("Plane", "contact_owc__view_1"), ("Show", "contact_owc__view_1", "pv view_1"),
        ("displays.add", "view_1", "plane:owc", "contact_plane"), ("render",)]
    planes = session.unit.by_view["view_1"]["planes"]
    assert sorted(planes) == ["goc", "owc"]
    assert (planes["goc"].Origin, planes["goc"].Point1, planes["goc"].Point2) == (
        [-5.0, -5.0, -2100.0], [105.0, -5.0, -2100.0], [-5.0, 55.0, -2100.0])
    display, _close = session.displays.entries[("view_1", "plane:owc")]
    assert (display.Opacity, display.Scale, display.DiffuseColor, display.Pickable) == (
        0.35, [1.0, 1.0, 2.0], [0.15, 0.45, 0.9], 0)


def test_the_contacts_are_put_away_as_they_change_and_by_their_display(session):
    session.call.volumetrics_set("grid", GRID, "view_1")
    session.call.volumetrics_set("goc", 2100, "view_1")
    session.call.volumetrics_set("show_contacts", True, "view_1")
    session.journal.clear()
    session.call.volumetrics_set("show_contacts", False, "view_1")
    assert _named(session, "Plane", "Hide", "Delete", "displays.remove", "mark_dirty") == [
        ("displays.remove", "view_1", "plane:goc"), ("Hide", "contact_goc__view_1", "pv view_1"),
        ("Delete", "contact_goc__view_1"), ("mark_dirty", "view_1")]
    session.call.volumetrics_set("show_contacts", True, "view_1")
    _display, close = session.displays.entries[("view_1", "plane:goc")]
    close()
    assert session.unit.by_view["view_1"]["planes"] == {} and session.journal[-1] == ("Delete", "contact_goc__view_1")


def test_no_contact_on_the_earth_nor_without_bounds(session):
    for view_id in ("globe_1", "view_2"):
        session.call.volumetrics_set("grid", GRID, view_id)
        session.call.volumetrics_set("goc", 2100, view_id)
    session.source.bounds = [0.0, 1e13, 0.0, 1.0, 0.0, 1.0]
    session.journal.clear()
    for view_id in ("globe_1", "view_2"):
        session.call.volumetrics_set("show_contacts", True, view_id)
    assert _named(session, "Plane", "mark_dirty", "render") == [("mark_dirty", "view_2"), ("render",)]


def test_the_volumes_are_computed_a_failure_said(session, monkeypatch, capsys):
    results = iter([{"rows": ["oil", "gas"], "totals": []}, ValueError("no porosity")])

    def compute(state, tree, sources, params):
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return dict(result, grid=params["grid"])

    monkeypatch.setattr(volumetrics_dispatch, "compute", compute)
    session.call.volumetrics_set("grid", GRID, "view_1")
    assert session.call.volumetrics_compute("view_1")["grid"] == GRID
    assert _card(session)["rows"] == ["oil", "gas"] and _card(session)["csv"] == {"rows": 2}
    assert session.call.volumetrics_compute("view_1") == {"rows": [], "totals": [], "note": "error: no porosity"}
    assert "volumetrics compute error (view_1): no porosity" in capsys.readouterr().out


def test_what_is_read_moving_every_live_view_s_card_follows(session, monkeypatch, capsys):
    session.core.ctx.blockscope_scenes = {"view_1": "scene", "view_2": "scene", "view_closed": "scene"}
    session.state.moved("ui_loaded_rep_paths")
    assert [entry[1] for entry in _named(session, "set_tool_target")] == ["view_1", "view_2"]
    monkeypatch.setattr(grid_cells, "property_choices", lambda state, tree, grid: 1 / 0)
    session.state.moved("ui_loaded_array_paths")
    assert "volumetrics error (view_1): division by zero" in capsys.readouterr().out
