"""The player of a slicer card's rows (units/slicer_player) over a fake
session: published per card and view, with no row its pace and its loop
alone; a play starts the row where it stands and steps at each turn, looping
or stopping on the last step, a play from there starting again at the first;
the pace and the loop are the view's from one row to the next; a pause
cancels the play and is said again a moment later; a row of one step does
not play; steps asked by hand coalesce, the last one wins; a row typed in
while it plays is stepped from where it stands; a row gone or a view closed
lets the player go; each card has its own player."""
import pytest

from fesviz.units.slicer_player import SlicerPlayer
from tests.unit import fake_slicer_family as fsf

VIEW = fsf.VIEW


@pytest.fixture
def session(monkeypatch):
    world = fsf.family(monkeypatch)
    yield world
    world.tasks.close()


def _grid_row(session, low=None, high=None):
    """The Geometry slicer's card on G, its I range set to [low, high]: the
    range's id."""
    session.core.activation.active[(VIEW, "slicers")] = session.paths["G"]
    session.core.activation.listed[(VIEW, "slicers")] = [session.paths["G"]]
    session.call["geometry_slicer"]({"op": "target", "path": session.paths["G"]}, VIEW)
    row = session.state[f"ui_geometry_card__{VIEW}"]["card"]["boxes"][0]["ranges"]["i"][0]["id"]
    if low is not None:
        session.call["geometry_slicer"]({"op": "set_range", "id": row, "low": low, "high": high}, VIEW)
    return row


def _player(session, key="ui_geometry_player__"):
    return session.state[f"{key}{VIEW}"]


def _play(session, row, on=True, gesture="geometry_slicer"):
    session.call[gesture]({"op": "player", "id": row, "action": "play", "value": on}, VIEW)


def _shown(session):
    """The I ranges the isolate of G was cropped to, in order."""
    return [entry[4][0][0] for entry in session.journal if entry[0] == "isolate" and entry[3] == "apply_volumes"]


def test_the_player_is_published_per_card_and_view_its_pace_alone_with_no_row(session):
    assert SlicerPlayer.controllers == () and SlicerPlayer.watches == () and SlicerPlayer.events == ()
    assert set(SlicerPlayer.owned_keys) == {"ui_geometry_player__", "ui_property_player__", "ui_timereal_player__"}
    session.player.publish("thresholds", VIEW)
    assert _player(session, "ui_property_player__") == {"speed": 5, "loop": True, "rates": [1, 2, 5, 10, 20]}
    assert session.player.row("thresholds", VIEW) is None


def test_a_play_starts_the_row_where_it_stands_and_steps_at_each_turn(session):
    row = _grid_row(session, 4, 5)
    _play(session, row)
    player = _player(session)
    assert (player["entry"], player["kind"], player["index"], player["count"]) == (row, "Index", 4, 9)
    assert player["label"] == "I 4 – 5" and player["playing"] is True and player["moves"] == 1
    assert session.player.row("slicers", VIEW) == row
    session.tasks.run(3)
    assert _shown(session)[-3:] == [[4, 5], [5, 6], [6, 7]]
    assert _player(session)["index"] == 6 and _player(session)["moves"] == 3


def test_the_loop_off_stops_on_the_last_step_and_a_play_from_there_starts_again(session):
    row = _grid_row(session, 7, 8)
    session.call["geometry_slicer"]({"op": "player", "id": row, "action": "loop", "value": False}, VIEW)
    _play(session, row)
    session.tasks.run(4)
    assert _player(session)["index"] == 8 and _player(session)["playing"] is False, "once: it stays on the last step"
    assert not session.tasks.live()
    _play(session, row)
    assert _shown(session)[-1] == [0, 1] and _player(session)["index"] == 0 and _player(session)["playing"] is True


def test_the_pace_and_the_loop_are_the_view_s_from_one_row_to_the_next(session):
    row = _grid_row(session, 2, 3)
    for action, value in (("speed", 20), ("loop", False)):
        session.call["geometry_slicer"]({"op": "player", "id": row, "action": action, "value": value}, VIEW)
    other = session.state[f"ui_geometry_card__{VIEW}"]["card"]["boxes"][0]["ranges"]["j"][0]["id"]
    _play(session, other)
    assert (_player(session)["entry"], _player(session)["speed"], _player(session)["loop"]) == (other, 20.0, False)
    session.call["geometry_slicer"]({"op": "player", "id": row, "action": "speed", "value": 0.01}, VIEW)
    assert _player(session)["speed"] == 0.1, "a pace has a floor"


def test_a_pause_cancels_the_play_and_is_said_again_a_moment_later(session):
    row = _grid_row(session, 2, 3)
    _play(session, row)
    task = session.tasks.live()[-1]
    _play(session, row, on=False)
    assert task.cancelled and _player(session)["playing"] is False
    mark = len(session.journal)
    session.tasks.fire_later()
    said = session.journal.since(mark)
    assert said.state(f"ui_geometry_player__{VIEW}")[-1]["playing"] is False
    assert ((f"ui_geometry_player__{VIEW}",),) in said.of("dirty")


def test_a_row_of_one_step_does_not_play(session):
    session.paraview(time_steps=[5.0])
    session.colors[VIEW] = {"block": session.paths["SOIL"]}
    session.times.push_timereal_state(VIEW)
    cut = session.state[f"ui_timereal_card__{VIEW}"]["card"]["boxes"][0]["cuts"]["time"][0]["id"]
    _play(session, cut, gesture="timereal_slicer")
    assert not session.tasks.live()
    assert _player(session, "ui_timereal_player__")["playing"] is False
    assert _player(session, "ui_timereal_player__")["count"] == 1


def test_steps_asked_by_hand_coalesce_the_last_one_wins(session):
    row = _grid_row(session, 2, 3)
    for index in (5, 6, 7):
        session.call["geometry_slicer"]({"op": "player", "id": row, "action": "step", "value": index}, VIEW)
    before = len(_shown(session))
    session.tasks.run(3)
    assert _shown(session)[before:] == [[7, 8]], "one frame for the burst, the last asked"
    assert _player(session)["index"] == 7 and _player(session)["playing"] is False


def test_a_row_typed_in_while_it_plays_is_stepped_from_where_it_stands(session):
    row = _grid_row(session, 2, 3)
    _play(session, row)
    session.call["geometry_slicer"]({"op": "set_range", "id": row, "low": 6, "high": 7}, VIEW)
    assert _player(session)["index"] == 6 and _player(session)["entry"] == row
    session.call["geometry_slicer"]({"op": "box_mode", "id": "b1", "mode": "slice"}, VIEW)
    assert "entry" not in _player(session), "a box made a slice stops the player of its range"


def test_a_row_gone_while_it_plays_lets_the_player_go_and_says_why(session, capsys):
    row = _grid_row(session, 2, 3)
    _play(session, row)
    session.ctx.blockscope_scenes.clear()
    session.tasks.run(2)
    assert "entry" not in _player(session) and not session.tasks.live()
    assert f"slicer player ({VIEW}) stopped: its row is gone" in capsys.readouterr().out


def test_a_step_asked_on_a_row_gone_before_it_is_drawn_lets_the_player_go(session, capsys):
    row = _grid_row(session, 2, 3)
    session.call["geometry_slicer"]({"op": "player", "id": row, "action": "step", "value": 4}, VIEW)
    session.ctx.blockscope_scenes.clear()
    session.tasks.run(2)
    assert "entry" not in _player(session)
    assert f"slicer player ({VIEW}) stopped: its row is gone" in capsys.readouterr().out


def test_what_has_no_step_does_not_play_and_says_so(session, capsys):
    _grid_row(session, 2, 3)
    _play(session, "b1")
    assert not session.tasks.live() and "entry" not in _player(session)
    assert f"slicer player ({VIEW}): row 'b1' has nothing to step through" in capsys.readouterr().out


def test_a_closed_view_forgets_its_player_and_publishes_nothing(session, monkeypatch):
    from fesviz.app.views import per_view_state
    row = _grid_row(session, 2, 3)
    session.call["geometry_slicer"]({"op": "player", "id": row, "action": "speed", "value": 20}, VIEW)
    monkeypatch.setattr(per_view_state, "_LIVE", set())
    mark = len(session.journal)
    session.player.drop("slicers", VIEW, "the view closed")
    assert not session.journal.since(mark).of("state")
    monkeypatch.setattr(per_view_state, "_LIVE", {VIEW})
    session.player.publish("slicers", VIEW)
    assert _player(session)["speed"] == 5, "its pace went with it"


def test_each_card_has_its_own_player(session):
    row = _grid_row(session, 2, 3)
    session.core.activation.active[(VIEW, "thresholds")] = session.paths["G"]
    session.call["property_slicer"]({"op": "add_subject", "subject": "PORO"}, VIEW)
    poro = session.state[f"ui_property_card__{VIEW}"]["card"]["boxes"][0]["ranges"]["PORO"][0]["id"]
    _play(session, row)
    _play(session, poro, gesture="property_slicer")
    assert len(session.tasks.live()) == 2
    assert session.player.row("slicers", VIEW) == row and session.player.row("thresholds", VIEW) == poro
    _play(session, row, on=False)
    assert _player(session)["playing"] is False
    assert _player(session, "ui_property_player__")["playing"] is True
