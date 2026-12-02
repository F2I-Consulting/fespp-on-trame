"""The well log's "From grid" curves (units/log_sample) over a fake session:
the watches, the key and the curves' door keep their names; a request asks
the log views again; the editor offers the log view's wellbores and the
loaded properties of a grid, never a log; the curves are those the session's
requests ask for, and none while the sampling is not offered."""
from types import SimpleNamespace

import pytest

from fesviz.engine import trajectory_sampling
from fesviz.units.log_sample import LogSample
from tests.unit.fake_session import Journal, core_of
from tests.unit.test_data_facts import _tree

PORO, GR, WELL = "/data/_gridfolder_g/_propsfolder_g/_poro", "/data/_w/_f/_gr", "/data/_w"


def make_log_sample(core, **lent):
    """The unit under test as boot makes it."""
    return LogSample(core, **lent)


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    tree = _tree()
    tree._data_assembly.SetAttribute(tree.find_node_id(PORO), "uom", "m3/m3")
    monkeypatch.setattr(trajectory_sampling, "curves_for",
                        lambda state, tree, sources, requests: {"asked": list(requests), "sources": sources})
    core = core_of(journal, tree=tree, source_registry="the sources")
    core.ctx.welllog_curve_providers = ["the measured logs' provider"]
    make_log_sample(core, refresh_welllog=lambda: journal.note("refresh_welllog"))
    journal.clear()
    return SimpleNamespace(core=core, state=core.state, journal=journal)


def test_the_watches_the_key_and_the_curves_door_keep_their_names(session):
    assert [keys for keys, _function in session.state.watched] == [
        ("ui_welllog_synth",), ("ui_welllog_wells", "ui_loaded_array_paths")]
    assert LogSample.owned_keys == {"welllog_synth_choices": {}} and session.state.welllog_synth_choices == {}
    assert session.core.ctx.welllog_curve_providers[0] == "the measured logs' provider"
    assert len(session.core.ctx.welllog_curve_providers) == 2


def test_a_request_asks_the_log_views_again(session):
    session.state.moved("ui_welllog_synth")
    assert list(session.journal) == [("refresh_welllog",)]


def test_the_editor_offers_the_wellbores_and_the_grid_properties_never_a_log(session):
    session.state.ui_welllog_wells = [WELL, "/data/_gone"]
    session.state.ui_loaded_array_paths = [GR, PORO]
    session.state.moved("ui_loaded_array_paths")
    assert session.state.welllog_synth_choices == {
        "wells": [{"title": "W-1", "value": WELL}, {"title": "/data/_gone", "value": "/data/_gone"}],
        "props": [{"title": "PORO", "value": PORO, "unit": "m3/m3", "kind": ""}]}


def test_the_curves_are_those_the_requests_ask_for_while_the_sampling_is_offered(session, monkeypatch):
    curves = session.core.ctx.welllog_curve_providers[-1]
    session.state.ui_welllog_synth = [{"well": WELL, "prop": PORO, "step": 2.0}]
    monkeypatch.setenv("FESPP_LOG_SAMPLE", "1")
    assert curves() == {"asked": [{"well": WELL, "prop": PORO, "step": 2.0}], "sources": "the sources"}
    monkeypatch.setenv("FESPP_LOG_SAMPLE", "0")
    assert curves() == {"asked": [], "sources": "the sources"}


def test_nothing_asked_offers_nothing(session):
    session.state.moved("ui_welllog_wells")
    assert session.state.welllog_synth_choices == {"wells": [], "props": []}
    assert session.journal == [("state", "welllog_synth_choices", {"wells": [], "props": []})]
