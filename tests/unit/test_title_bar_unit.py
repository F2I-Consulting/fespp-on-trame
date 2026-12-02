"""The title bar's hand and mouse (units/title_bar) over a fake session: the
title bar's call keeps its name; the mouse holds the scene and turns the
selection modes off, letting their cells go; the hand turns the mouse off
and empties its readout; each view has its own."""
import sys
import types
from types import SimpleNamespace

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.scene.cards import Cards
from fesviz.units.title_bar import TitleBar
from tests.unit.test_colormap_unit import Controller, Journal, State

# the selection tools of a 3D view's toolbar (app/views/tools_config)
MODE_TOOLS = [{"key": "pick", "var": "ui_pick_mode__"}, {"key": "frustum", "var": "ui_frustum_mode__"}]


def _session(monkeypatch, open_cards=None):
    """The title bar of the views view_1 and view_2; `open_cards` {view:
    [card keys]} the cards open in them."""
    registry = types.ModuleType("fesviz.app.views.tools_config")
    registry.MODE_TOOLS = MODE_TOOLS
    monkeypatch.setitem(sys.modules, registry.__name__, registry)
    journal = Journal()
    state = State(journal, ui_open_tools_by_view=dict(open_cards or {}))
    core = SimpleNamespace(state=state, controller=Controller(), ctx=SimpleNamespace(), tree=None,
                           lifecycle=Lifecycle(), multi_view=lambda: None, cards=Cards(state, MODE_TOOLS))
    unit = TitleBar(core, selection_off=lambda view_id: journal.note("selection_off", view_id))
    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=state, journal=journal)


def _writes(session):
    """The state's writes, in order: (key, value)."""
    return [entry[1:] for entry in session.journal if entry[0] == "state"]


def test_the_title_bar_s_call_keeps_its_name_and_nothing_is_written_as_it_is_made(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(vars(session.call)) == ["view_cursor_mode"]
    assert not any(session.core.lifecycle.subscribers(event) for event in EVENTS)
    assert session.state.watched == [] and session.journal == []


def test_the_mouse_holds_the_scene(monkeypatch):
    session = _session(monkeypatch)
    session.call.view_cursor_mode("view_1", True)
    assert _writes(session) == [("ui_cursor_mode__view_1", True)]
    assert "selection_off" not in [entry[0] for entry in session.journal]


def test_the_mouse_turns_the_selection_modes_off_and_lets_their_cells_go(monkeypatch):
    session = _session(monkeypatch, {"view_1": ["tree", "frustum", "colormap", "pick"]})
    session.call.view_cursor_mode("view_1", True)
    assert session.state.ui_open_tools_by_view == {"view_1": ["tree", "colormap"]}
    assert (session.state.ui_pick_mode__view_1, session.state.ui_frustum_mode__view_1) == (False, False)
    assert session.journal[-1] == ("selection_off", "view_1")
    assert _writes(session)[0] == ("ui_cursor_mode__view_1", True)


def test_the_cards_that_are_no_mode_stay_open(monkeypatch):
    session = _session(monkeypatch, {"view_1": ["colormap", "tree"]})
    session.call.view_cursor_mode("view_1", 1)
    assert session.state.ui_open_tools_by_view == {"view_1": ["colormap", "tree"]}
    assert _writes(session) == [("ui_cursor_mode__view_1", True)]


def test_the_hand_turns_the_mouse_off_and_empties_its_readout(monkeypatch):
    session = _session(monkeypatch)
    session.call.view_cursor_mode("view_1", True)
    session.state.ui_cursor_pos__view_1 = "X 10  Y 20  Z -1500"
    session.call.view_cursor_mode("view_1", False)
    assert _writes(session)[-2:] == [("ui_cursor_mode__view_1", False), ("ui_cursor_pos__view_1", "")]


def test_the_hand_writes_nothing_when_the_mouse_is_not_on(monkeypatch):
    session = _session(monkeypatch)
    session.call.view_cursor_mode("view_1", None)
    session.unit.cursor_mode_off("view_2")
    assert session.journal == []


def test_another_module_turns_the_mouse_off_the_same_way(monkeypatch):
    session = _session(monkeypatch)
    session.call.view_cursor_mode("view_2", True)
    session.unit.cursor_mode_off("view_2")
    assert session.state.ui_cursor_mode__view_2 is False and session.state.ui_cursor_pos__view_2 == ""


def test_each_view_has_its_own_mouse(monkeypatch):
    session = _session(monkeypatch, {"view_1": ["pick"], "view_2": ["pick"]})
    session.call.view_cursor_mode("view_1", True)
    assert session.state.ui_open_tools_by_view == {"view_1": [], "view_2": ["pick"]}
    session.call.view_cursor_mode("view_2", False)
    assert getattr(session.state, "ui_cursor_mode__view_2", None) is None
    assert session.state.ui_cursor_mode__view_1 is True


def test_a_view_is_named_by_its_text(monkeypatch):
    session = _session(monkeypatch)
    session.call.view_cursor_mode(3, True)
    session.call.view_cursor_mode(None, True)
    assert _writes(session) == [("ui_cursor_mode__3", True), ("ui_cursor_mode__", True)]
    session.unit.cursor_mode_off(3)
    assert session.state.ui_cursor_mode__3 is False
