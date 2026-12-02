"""The time and the realizations a 3D view shows, and the Time &
Realizations card (units/time_realization), over a fake session: what the
card, the assistant and the session call keep their names; the view's time
and realizations are published and the card follows them; a time step
asked is shown by that view alone; the time plays step after step until it
is stopped; a realization asked paints the view again; the card lists the
time steps, the realizations and the vector components the view can step
through; a cut moved shows its value in the view; a cut follows the view
another hand moved, not the value it asked itself; new time steps keep the
view's step or go to the first; a closed view forgets its time, its card
and its player; new data reads the series' steps again; another active
row is read by the card."""
import pytest

from fesviz.units.time_realization import TimeRealization
from tests.unit import fake_slicer_family as fsf

VIEW = fsf.VIEW
SHOWN = f"ui_timereal__{VIEW}"
CARD = f"ui_timereal_card__{VIEW}"


@pytest.fixture
def session(monkeypatch):
    world = fsf.family(monkeypatch)
    world.paraview(time_steps=[0.0, 10.0, 20.0])
    world.core.views = fsf.MultiView(world.journal, [VIEW])
    yield world
    world.tasks.close()


def _coloured(session, *names):
    """The view coloured by the properties `names`."""
    session.colors[VIEW] = {f"block {name}": session.paths[name] for name in names}


def _cut(session, subject):
    return session.state[CARD]["card"]["boxes"][0]["cuts"][subject][0]


def _gesture(session, edit):
    session.call["timereal_slicer"](edit, VIEW)


def test_what_the_card_the_assistant_and_the_session_call_keeps_its_name(session):
    assert TimeRealization.controllers == ("timereal_slicer", "time_index", "time_speed", "time_play",
                                           "set_realization")
    assert set(TimeRealization.controllers) <= set(session.call)
    assert [event for event, _method in TimeRealization.events] == ["view_closed", "new_data", "active_moved"]
    assert TimeRealization.owned_keys == {}


def test_the_view_s_time_and_realizations_are_published_and_the_card_follows(session):
    _coloured(session, "PORV")
    session.times.push_timereal_state(VIEW)
    assert session.state[SHOWN] == {
        "time": {"nb": 3, "index": 0, "value": 0.0, "label": "time0.000000", "playing": False, "speed": 1.0},
        "specs": [{"array_path": session.paths["PORV"], "title": "PORV", "available_indices": [0, 1, 2],
                   "current_idx": 0}]}
    card = session.state[CARD]
    assert card["target"] == "@view" and [s["value"] for s in card["subjects"]] == [f"real:{session.paths['PORV']}"]
    assert card["fixed"] is True and card["card"]["boxes"][0]["mode"] == "slice"


def test_a_time_step_asked_is_shown_by_that_view_alone(session, capsys):
    session.call["time_index"]("2", VIEW)
    assert ("pv_view", VIEW, "ViewTime", 20.0) in session.journal
    assert session.state.ui_per_view_time_pulse == 1, "the Statistics view follows the pulse"
    assert session.state[SHOWN]["time"]["index"] == 2 and session.state[SHOWN]["time"]["value"] == 20.0
    assert ("lent", "push_colormap_state", (VIEW,), {}) in session.journal and session.journal[-1] == ("frame", [VIEW])
    session.call["time_index"](9, VIEW)
    assert session.state[SHOWN]["time"]["index"] == 2, "clamped to the last step"
    session.call["time_index"]("late", VIEW)
    assert "time index refused (view_1): 'late' is not a whole number" in capsys.readouterr().out
    session.paraview(time_steps=[])
    mark = len(session.journal)
    session.call["time_index"](1, VIEW)
    assert not session.journal.since(mark), "no time step: nothing to show"


def test_the_time_plays_step_after_step_until_it_is_stopped(session, capsys):
    _coloured(session, "SOIL")
    session.call["time_speed"](4, VIEW)
    session.call["time_speed"]("fast", VIEW)
    assert "time speed refused (view_1): 'fast' is not a number" in capsys.readouterr().out
    session.call["time_play"](True, VIEW)
    assert session.state[SHOWN]["time"]["playing"] is True and session.state[SHOWN]["time"]["speed"] == 4.0
    session.tasks.run(3)
    assert session.state[SHOWN]["time"]["index"] == 2
    session.tasks.run(1)
    assert session.state[SHOWN]["time"]["index"] == 0, "a play loops"
    task = session.tasks.live()[-1]
    session.call["time_play"](False, VIEW)
    assert task.cancelled and session.state[SHOWN]["time"]["playing"] is False
    session.tasks.run(1)
    assert not session.tasks.live()


def test_a_time_with_fewer_than_two_steps_stops_playing(session):
    session.call["time_play"](True, VIEW)
    session.tasks.run(2)
    assert not session.tasks.live(), "the view colours by no time series"
    assert session.state[SHOWN]["time"]["playing"] is True, "said when the player is asked again"
    session.call["time_play"](False, VIEW)
    assert session.state[SHOWN]["time"]["playing"] is False


def test_a_realization_asked_paints_the_view_again(session):
    session.state[f"visible_paths__{VIEW}"] = [session.paths["PORV"]]
    session.call["set_realization"]([session.paths["PORV"], "2"], VIEW)
    assert session.state.ui_active_realization_by_array_by_view == {VIEW: {session.paths["PORV"]: 2}}
    assert session.journal[-1] == ("lent", "on_eye_changed", (VIEW, [session.paths["PORV"]]), {})
    mark = len(session.journal)
    session.call["set_realization"]([session.paths["PORV"]], VIEW)
    session.call["set_realization"]([session.paths["PORV"], "two"], VIEW)
    assert not session.journal.since(mark), "a payload it cannot read changes nothing"


def test_the_card_lists_the_time_steps_realizations_and_vector_components(session):
    _coloured(session, "PORV", "SOIL", "VEC")
    session.times.push_timereal_state(VIEW)
    subjects = {s["value"]: s for s in session.state[CARD]["subjects"]}
    assert list(subjects) == ["time", f"real:{session.paths['PORV']}", f"vec:{session.paths['VEC']}"]
    assert subjects["time"]["label"] == "Time step" and subjects["time"]["values"] == [0, 1, 2]
    assert subjects["time"]["single_label"] == "Unique time step"
    vector = subjects[f"vec:{session.paths['VEC']}"]
    assert vector["label"] == "VEC component" and vector["values"] == [-1, 0, 1, 2]
    assert [c["label"] for c in vector["categories"]] == ["|v|", "X", "Y", "Z"]
    assert _cut(session, "time")["at"] == 0.0 and _cut(session, f"vec:{session.paths['VEC']}")["at"] == -1.0, (
        "what the view shows: its first step, the vector's magnitude")
    session.call["set_realization"]([session.paths["PORV"], 2], VIEW)
    session.times.push_timereal_state(VIEW)
    assert _cut(session, f"real:{session.paths['PORV']}")["at"] == 2.0


def test_a_cut_moved_shows_its_value_in_the_view(session):
    _coloured(session, "PORV", "SOIL", "VEC")
    session.times.push_timereal_state(VIEW)
    session.ctx.property_card_redraw = lambda view_id: session.journal.append(("property card redrawn", view_id))
    porv, vec = f"real:{session.paths['PORV']}", f"vec:{session.paths['VEC']}"
    _gesture(session, {"op": "set_cut", "id": _cut(session, "time")["id"], "at": 1.4})
    assert ("pv_view", VIEW, "ViewTime", 10.0) in session.journal and session.state[SHOWN]["time"]["index"] == 1
    _gesture(session, {"op": "set_cut", "id": _cut(session, porv)["id"], "at": 2})
    assert session.state.ui_active_realization_by_array_by_view == {VIEW: {session.paths["PORV"]: 2}}
    assert ("property card redrawn", VIEW) in session.journal
    _gesture(session, {"op": "set_cut", "id": _cut(session, vec)["id"], "at": 1})
    assert session.journal.of("controller")[-1] == ("set_vector_component", (session.paths["VEC"], 1), {})
    # the Colormap card shows the component asked
    session.state.ui_vector_component = {session.paths["VEC"]: 1}
    _gesture(session, {"op": "set_cut", "id": _cut(session, vec)["id"], "at": -1})
    assert session.journal.of("controller")[-1] == ("set_vector_component", (session.paths["VEC"], None), {})


def test_a_cut_follows_the_view_another_hand_moved_not_its_own_ask(session):
    _coloured(session, "SOIL", "PORV")
    session.times.push_timereal_state(VIEW)
    session.call["time_index"](2, VIEW)
    assert _cut(session, "time")["at"] == 2.0, "the assistant moved the view: the card follows"
    _gesture(session, {"op": "set_cut", "id": _cut(session, "time")["id"], "at": 1, "live": True})
    session.times.push_timereal_state(VIEW)
    assert _cut(session, "time")["at"] == 1.0, "the hand's value stands while its drawing waits"
    session.tasks.run(2)
    assert session.state[SHOWN]["time"]["index"] == 1


def test_new_time_steps_keep_the_view_s_step_or_go_to_the_first(session):
    _coloured(session, "SOIL")
    session.call["time_index"](2, VIEW)
    cut = _cut(session, "time")["id"]
    session.call["timereal_slicer"]({"op": "player", "id": cut, "action": "step", "value": 1}, VIEW)
    assert session.state[f"ui_timereal_player__{VIEW}"]["count"] == 3
    session.paraview(time_steps=[0.0, 10.0])
    session.times.push_timereal_state(VIEW)
    assert session.state[SHOWN]["time"]["index"] == 0, "the view's step is gone: the first"
    assert session.state[f"ui_timereal_player__{VIEW}"]["count"] == 2, "the player steps through the new ones"


def test_a_closed_view_forgets_its_time_its_card_and_its_player(session, monkeypatch):
    from fesviz.app.views import per_view_state
    _coloured(session, "SOIL")
    session.call["time_index"](2, VIEW)
    session.call["time_play"](True, VIEW)
    task = session.tasks.live()[-1]
    monkeypatch.setattr(per_view_state, "_LIVE", set())
    mark = len(session.journal)
    session.core.lifecycle.emit("view_closed", vid=VIEW)
    assert task.cancelled and not session.journal.since(mark).of("state")
    monkeypatch.setattr(per_view_state, "_LIVE", {VIEW})
    session.times.push_timereal_state(VIEW)
    assert session.state[SHOWN]["time"]["index"] == 0 and session.state[SHOWN]["time"]["playing"] is False


def test_new_data_reads_the_series_steps_again(session, capsys):
    _coloured(session, "SOIL")
    session.times.push_timereal_state(VIEW)
    session.times.push_timereal_state(VIEW)
    assert capsys.readouterr().out.count("time steps of 'SOIL': None") == 1, "read once"
    session.core.lifecycle.emit("new_data")
    session.times.push_timereal_state(VIEW)
    assert capsys.readouterr().out.count("time steps of 'SOIL': None") == 1, "read again"


def test_another_active_row_is_read_by_the_card(session):
    _coloured(session, "SOIL")
    session.core.activation.paths[VIEW] = session.paths["PORV"]
    session.core.lifecycle.emit("active_moved", vid=VIEW)
    assert [s["value"] for s in session.state[CARD]["subjects"]] == [f"real:{session.paths['PORV']}"], (
        "the active property, not what the view colours by")
