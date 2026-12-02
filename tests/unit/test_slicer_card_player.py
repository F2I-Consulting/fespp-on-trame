"""The player of a slicer card (units/slicer_card, units/slicer_player):
the button shows the player's state as the server says it, a click asks for
the other one — a pause the server let pass left the button on "pause" for
good (the PO, 20-23/11, the Time & Realizations card after another node was
made active). A pause always pauses and says so, whatever the card holds by
then."""
import pytest

from tests.unit import fake_slicer_family as fsf

VIEW = fsf.VIEW
PLAYER = f"ui_timereal_player__{VIEW}"


@pytest.fixture
def session(monkeypatch):
    world = fsf.family(monkeypatch)
    yield world
    world.tasks.close()


def _time_card(session, steps):
    """The Time & Realizations card of the view coloured by a time series of
    `steps`: the id of its time step's cut."""
    session.paraview(time_steps=steps)
    session.colors[VIEW] = {"block": session.paths["SOIL"]}
    session.times.push_timereal_state(VIEW)
    return session.state[f"ui_timereal_card__{VIEW}"]["card"]["boxes"][0]["cuts"]["time"][0]["id"]


def _player_gesture(session, cut, on):
    session.call["timereal_slicer"]({"op": "player", "id": cut, "action": "play", "value": on}, VIEW)


def test_a_pause_pauses_when_the_card_has_nothing_to_cut_any_more(session):
    cut = _time_card(session, [0.0, 10.0, 20.0])
    _player_gesture(session, cut, True)
    task = session.tasks.live()[-1]
    assert session.state[PLAYER]["playing"] is True
    # no time step while a read goes on: the card has no object, the pause still pauses
    session.colors[VIEW] = {}
    _player_gesture(session, cut, False)
    assert task.cancelled
    assert session.state[PLAYER]["playing"] is False


def test_a_row_of_one_step_does_not_play(session):
    # the view coloured by a series of one time step: a play would show the same image for ever
    cut = _time_card(session, [12.0])
    _player_gesture(session, cut, True)
    assert not session.tasks.live()
    assert session.state[PLAYER]["playing"] is False


def test_a_pause_pauses_when_the_card_was_made_again(session):
    # the card made again: its row has another id, the pause of the old one still pauses
    cut = _time_card(session, [0.0, 10.0, 20.0])
    _player_gesture(session, cut, True)
    task = session.tasks.live()[-1]
    _player_gesture(session, "c9", False)
    assert task.cancelled and session.state[PLAYER]["playing"] is False


def test_a_play_the_card_cannot_serve_leaves_the_player_as_it_is(session):
    _player_gesture(session, "c3", True)
    assert not session.tasks.live()
    assert not (session.state[PLAYER] or {}).get("playing")
