"""The heavy recomputes (units/heavy) over a fake session: the runner's call
and the views' bar keep their names; a work holds the bar of its views and
lets it go, a bar running until the last work lets go; a recompute runs one
turn later behind the bar, requests of one turn coalesced, a failure said and
the bar let go; outside a loop it runs at once; a closed view forgets its
works."""
import asyncio
import sys
import types
from types import SimpleNamespace

import pytest

from fesviz.units.heavy import Heavy
from tests.unit.fake_session import Journal, Views, core_of


def make_heavy(core):
    """The unit under test as boot makes it."""
    return Heavy(core)


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    views = Views(journal, view_1="render", view_2="render", stats_1="compare")
    core = core_of(journal, views)
    # trame's tasks: on the test's own loop
    trame_app = types.ModuleType("trame.app")
    trame_app.asynchronous = SimpleNamespace(create_task=asyncio.ensure_future)
    monkeypatch.setitem(sys.modules, "trame.app", trame_app)
    heavy = make_heavy(core)
    return SimpleNamespace(heavy=heavy, core=core, journal=journal, views=views, state=core.state)


def _writes(session):
    return [entry[1:] for entry in session.journal if entry[0] == "state"]


def _run(coroutine):
    """The gesture `coroutine` on a loop of its own, as the server's."""
    return asyncio.run(coroutine)


def test_the_runner_s_call_the_bar_and_the_closing_keep_their_names(session):
    assert sorted(name for name in vars(session.core.controller) if not name.startswith("_")) == ["heavy_pending"]
    assert session.core.lifecycle.subscribers("view_closed") == ["_forget_heavy_of"]
    assert Heavy.owned_keys == {"ui_view_busy__": None}
    assert session.core.ctx.view_busy == session.heavy.view_busy
    assert session.journal == [] and session.core.controller.heavy_pending() is False


def test_a_bar_runs_until_the_last_work_holding_it_lets_go(session):
    session.core.ctx.view_busy("eye:view_1", ["view_1"], True)
    session.core.ctx.view_busy("crossplot:stats_1", ["view_1", "stats_1"], True)
    session.core.ctx.view_busy("eye:view_1", (), False)
    assert _writes(session) == [("ui_view_busy__view_1", True), ("ui_view_busy__view_1", True),
                                ("ui_view_busy__stats_1", True)]
    session.core.ctx.view_busy("crossplot:stats_1", (), False)
    assert _writes(session)[-2:] == [("ui_view_busy__view_1", False), ("ui_view_busy__stats_1", False)]


def test_outside_a_loop_the_work_runs_at_once_with_no_bar(session, capsys):
    done = []
    session.heavy.defer("health", lambda: done.append("computed"))
    assert done == ["computed"] and session.journal == []
    assert "health: no event loop, computed at once" in capsys.readouterr().out


def test_a_recompute_runs_one_turn_later_behind_the_bar_of_its_views(session):
    seen = []

    async def gesture():
        session.heavy.defer("compare", lambda: seen.append(session.core.controller.heavy_pending()))
        assert seen == [] and session.core.controller.heavy_pending() is True
        assert session.journal[-2:] == [("state", "ui_view_busy__stats_1", True), ("flush",)]
        await asyncio.sleep(0.1)

    _run(gesture())
    assert seen == [True] and session.core.controller.heavy_pending() is False
    assert session.journal[-2:] == [("state", "ui_view_busy__stats_1", False), ("flush",)]


def test_requests_of_one_turn_make_one_compute_on_the_views_named(session):
    computed = []

    async def gesture():
        for _ in range(3):
            session.heavy.defer("stratigraphy", lambda: computed.append("column"), views=["view_2"])
        await asyncio.sleep(0.1)

    _run(gesture())
    assert computed == ["column"]
    assert [entry for entry in _writes(session)] == [("ui_view_busy__view_2", True)] * 3 + [
        ("ui_view_busy__view_2", False)]


def test_a_failed_recompute_is_said_and_lets_the_bar_go(session, capsys):
    def broken():
        raise ValueError("no cells")

    async def gesture():
        session.heavy.defer("compare", broken)
        await asyncio.sleep(0.1)

    _run(gesture())
    assert "compare: the recompute failed (ValueError('no cells'))" in capsys.readouterr().out
    assert _writes(session)[-1] == ("ui_view_busy__stats_1", False)
    assert session.core.controller.heavy_pending() is False


def test_a_closed_view_forgets_its_works_and_its_bar(session):
    session.heavy.busy_flags.update({"globe:view_1": True, "crossplot:stats_1": True, "compare": False})
    session.core.ctx.view_busy("globe:view_1", ["view_1"], True)
    session.core.lifecycle.emit("view_closed", vid="view_1")
    assert session.heavy.busy_flags == {"crossplot:stats_1": True, "compare": False}
    session.core.ctx.view_busy("globe:view_1", (), False)
    assert ("ui_view_busy__view_1", False) not in _writes(session)
    assert session.core.controller.heavy_pending() is True


def test_without_views_open_a_recompute_still_runs(session):
    session.core.multi_view = lambda: None
    heavy = make_heavy(session.core)
    done = []

    async def gesture():
        heavy.defer("health", lambda: done.append("table"))
        await asyncio.sleep(0.1)

    _run(gesture())
    assert done == ["table"] and not [entry for entry in _writes(session) if entry[0].startswith("ui_view_busy")]
