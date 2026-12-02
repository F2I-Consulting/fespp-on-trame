"""The lists of a 3D view's arrays as the trees' ticks move
(units/ticked_cards) over a fake session: the watch keeps its name; a tick
makes every live 3D view list its arrays again, on its active node, and read
its Values table again; a view that failed is said and the others still
follow."""
from types import SimpleNamespace

import pytest

from fesviz.app.views import per_view_state
from fesviz.units.ticked_cards import TickedCards
from tests.unit.fake_session import Journal, core_of


def make_ticked_cards(core, **lent):
    """The unit under test as boot makes it."""
    return TickedCards(core, **lent)


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    live = {"view_1", "view_3"}
    monkeypatch.setattr(per_view_state, "is_live", lambda view_id: view_id in live)
    core = core_of(journal)
    core.ctx.blockscope_scenes = {"view_1": "scene", "view_2": "scene of a closed view", "view_3": "scene"}
    core.state.active_path__view_1 = "/data/_grid"

    def push_card_arrays(view_id, active_path):
        journal.note("push_card_arrays", view_id, active_path)
        if view_id == "view_broken":
            raise ValueError("no such grid")

    make_ticked_cards(core, push_card_arrays=push_card_arrays,
                      refresh_values=lambda view_id: journal.note("refresh_values", view_id))
    journal.clear()
    return SimpleNamespace(core=core, state=core.state, journal=journal, live=live)


def test_the_watch_keeps_its_name(session):
    assert [keys for keys, _function in session.state.watched] == [("ui_loaded_array_paths",)]
    assert session.journal == [] and vars(session.core.ctx).keys() == {"blockscope_scenes"}


def test_a_tick_makes_every_live_view_list_its_arrays_on_its_active_node(session):
    session.state.moved("ui_loaded_array_paths")
    assert list(session.journal) == [("push_card_arrays", "view_1", "/data/_grid"), ("refresh_values", "view_1"),
                                     ("push_card_arrays", "view_3", ""), ("refresh_values", "view_3")]


def test_a_view_that_failed_is_said_and_the_others_still_follow(session, capsys):
    session.core.ctx.blockscope_scenes = {"view_broken": "scene", "view_3": "scene"}
    session.live.add("view_broken")
    session.state.moved("ui_loaded_array_paths")
    assert "ticked arrays (view_broken): no such grid" in capsys.readouterr().out
    assert list(session.journal)[-2:] == [("push_card_arrays", "view_3", ""), ("refresh_values", "view_3")]
    assert ("refresh_values", "view_broken") not in session.journal
