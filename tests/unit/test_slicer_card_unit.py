"""The shared slicer card (units/slicer_card) over a fake session: each card
is published under its own key, the card a copy, with what its tool shows;
an object picked pins the card and stops its player; a range or a cut set by
hand keeps whole numbers on an index and its bounds in order; a drag draws
once, its last value; a gesture the card cannot take is refused and said;
the card's eye shows the object whole and keeps the card; ⟲ gives a fixed
card its defaults and empties a card on properties; a property goes in one
box and out of one box; deleting the row played stops its player; the doors
open a card on the object right-clicked, the Property slicer on the property
clicked or painting it."""
import pytest

from fesviz.units.slicer_card import SlicerCard
from tests.unit import fake_slicer_family as fsf

VIEW = fsf.VIEW


@pytest.fixture
def session(monkeypatch):
    world = fsf.family(monkeypatch)
    yield world
    world.tasks.close()


def _on(session, tool, *objects):
    """The card `tool` of the view on the first of `objects`, listed with the others."""
    session.core.activation.active[(VIEW, tool)] = objects[0]
    session.core.activation.listed[(VIEW, tool)] = list(objects)


def _card(session, key="ui_geometry_card__"):
    return session.state[f"{key}{VIEW}"]


def _range(session, axis, key="ui_geometry_card__"):
    return _card(session, key)["card"]["boxes"][0]["ranges"][axis][0]


def _geometry(session, edit):
    session.call["geometry_slicer"](edit, VIEW)


def _properties(session, edit):
    session.call["property_slicer"](edit, VIEW)


def _isolate_calls(session, what):
    return [entry[4:] for entry in session.journal if entry[0] == "isolate" and entry[3] == what]


def test_what_the_menus_call_keeps_its_name_and_each_card_its_key(session):
    assert SlicerCard.controllers == ("open_slicer",)
    assert set(SlicerCard.owned_keys) == {"ui_geometry_card__", "ui_property_card__", "ui_timereal_card__"}
    assert {"open_slicer", "geometry_slicer", "property_slicer", "timereal_slicer"} <= set(session.call)
    _on(session, "slicers", session.paths["G"])
    _on(session, "thresholds", session.paths["G"])
    session.state[f"ui_tool_targets__{VIEW}"] = {"slicers": [{"value": "/g", "label": "G"}],
                                             "thresholds": [{"value": "/g", "label": "G"}]}
    for tool in ("slicers", "thresholds", "timereal"):
        session.card.publish(tool, VIEW)
    geometry, properties = _card(session), _card(session, "ui_property_card__")
    assert geometry["targets"] == [{"value": "@scene", "label": "Whole scene"}, {"value": "/g", "label": "G"}]
    assert (geometry["target"], geometry["fixed"], geometry["shape"]) == (session.paths["G"], True, {})
    assert [s["value"] for s in geometry["subjects"]] == ["i", "j", "k"] and geometry["all_visible"] is True
    assert properties["targets"] == [{"value": "/g", "label": "G"}] and properties["fixed"] is False
    assert properties["addable"] == [{"value": "PORO", "label": "PORO"}, {"value": "FACIES", "label": "FACIES"}]
    times = _card(session, "ui_timereal_card__")
    assert (times["target"], times["subjects"], times["addable"]) == ("", [], [])
    assert times["shape"] == {"boxes": False, "modes": False, "cmp": False, "many": False}


def test_an_object_picked_pins_the_card_and_stops_its_player(session):
    _on(session, "slicers", session.paths["G"], session.paths["S"])
    _geometry(session, {"op": "target", "path": session.paths["G"]})
    row = _range(session, "i")["id"]
    _geometry(session, {"op": "set_range", "id": row, "low": 2, "high": 3})
    _geometry(session, {"op": "player", "id": row, "action": "play", "value": True})
    task = session.tasks.live()[-1]
    _geometry(session, {"op": "target", "path": session.paths["S"]})
    assert ("pin", VIEW, "slicers", session.paths["S"]) in session.journal
    assert task.cancelled and "entry" not in session.state[f"ui_geometry_player__{VIEW}"]
    assert _card(session)["target"] == session.paths["S"]
    assert [s["value"] for s in _card(session)["subjects"]] == ["i", "j", "x", "y", "z"]


def test_a_row_set_by_hand_keeps_whole_indices_and_its_bounds_in_order(session):
    _on(session, "slicers", session.paths["G"])
    _geometry(session, {"op": "target", "path": session.paths["G"]})
    _geometry(session, {"op": "set_range", "id": _range(session, "i")["id"], "low": 7.6, "high": 2.4})
    assert (_range(session, "i")["low"], _range(session, "i")["high"]) == (2.0, 8.0)
    assert _isolate_calls(session, "apply_volumes")[-1] == ([[[2, 8], [0, 19], [0, 29]]], [True])
    assert session.journal[-1] == ("view_cuts", VIEW)
    _geometry(session, {"op": "add_cut", "box": "b1", "subject": "k"})
    cut = _card(session)["card"]["boxes"][0]["cuts"]["k"][0]
    _geometry(session, {"op": "set_cut", "id": cut["id"], "at": 12.7})
    assert _card(session)["card"]["boxes"][0]["cuts"]["k"][0]["at"] == 13.0
    # the scene's coordinates are not whole numbers
    session.core.activation.active[(VIEW, "slicers")] = ""
    _geometry(session, {"op": "target", "path": "@scene"})
    _geometry(session, {"op": "set_range", "id": _range(session, "x")["id"], "low": 20.5, "high": 10.25})
    assert (_range(session, "x")["low"], _range(session, "x")["high"]) == (10.25, 20.5)


def test_a_drag_draws_once_its_last_value_and_journals_nothing(session, capsys):
    _on(session, "slicers", session.paths["G"])
    _geometry(session, {"op": "target", "path": session.paths["G"]})
    row = _range(session, "i")["id"]
    capsys.readouterr()
    drawn = len(_isolate_calls(session, "apply_volumes"))
    for low in (1, 2, 3):
        _geometry(session, {"op": "set_range", "id": row, "low": low, "high": 6, "live": True})
    assert len(_isolate_calls(session, "apply_volumes")) == drawn, "nothing drawn before the loop is free"
    session.tasks.run(3)
    assert _isolate_calls(session, "apply_volumes")[drawn:] == [([[[3, 6], [0, 19], [0, 29]]], [True])]
    assert "journal card" not in capsys.readouterr().out
    assert _range(session, "i")["low"] == 3.0


def test_a_gesture_the_card_cannot_take_is_refused_and_said(session, capsys):
    _on(session, "slicers", session.paths["G"])
    _geometry(session, {"op": "target", "path": session.paths["G"]})
    mark = len(session.journal)
    for edit in ({"op": "del_range", "id": "r99"}, {"op": "add_subject", "subject": "i"},
                 {"op": "add_range", "box": "b9", "subject": "i"}, {"op": "box_mode", "id": "r2", "mode": "slice"},
                 {"op": "cut_cmp", "id": "b1", "cmp": "below"}, {"op": "fly"}):
        _geometry(session, edit)
    assert not session.journal.since(mark).of("state"), "nothing changed"
    assert capsys.readouterr().out.count("slicers card (view_1): gesture refused") == 6


def test_the_card_s_eye_shows_the_object_whole_and_keeps_the_card(session):
    _on(session, "slicers", session.paths["G"])
    _geometry(session, {"op": "target", "path": session.paths["G"]})
    _geometry(session, {"op": "set_range", "id": _range(session, "i")["id"], "low": 2, "high": 5})
    _geometry(session, {"op": "all_visible", "on": False})
    assert _isolate_calls(session, "apply_mode")[-1] == ("full",)
    assert _card(session)["all_visible"] is False and _range(session, "i")["low"] == 2.0
    assert session.card.whole_shown("slicers", VIEW, session.paths["G"])
    _geometry(session, {"op": "all_visible", "on": True})
    assert _isolate_calls(session, "apply_mode")[-1] == ("range",) and _card(session)["all_visible"] is True
    assert _isolate_calls(session, "apply_volumes")[-1] == ([[[2, 5], [0, 19], [0, 29]]], [True])


def test_reset_gives_a_fixed_card_its_defaults_and_empties_a_card_on_properties(session):
    _on(session, "slicers", session.paths["G"])
    _on(session, "thresholds", session.paths["G"])
    _geometry(session, {"op": "target", "path": session.paths["G"]})
    _geometry(session, {"op": "add_box", "mode": "slice"})
    _geometry(session, {"op": "reset"})
    boxes = _card(session)["card"]["boxes"]
    assert len(boxes) == 1 and boxes[0]["mode"] == "range" and _range(session, "k")["high"] == 29.0
    _properties(session, {"op": "add_subject", "subject": "PORO"})
    _properties(session, {"op": "reset"})
    card = _card(session, "ui_property_card__")["card"]
    assert (card["subjects"], card["boxes"]) == ([], [])


def test_a_property_goes_in_one_box_and_out_of_one_box(session):
    _on(session, "thresholds", session.paths["G"])
    _properties(session, {"op": "add_subject", "subject": "PORO"})
    _properties(session, {"op": "add_box"})
    second = _card(session, "ui_property_card__")["card"]["boxes"][1]["id"]
    _properties(session, {"op": "add_subject", "subject": "FACIES", "box": second})
    boxes = _card(session, "ui_property_card__")["card"]["boxes"]
    assert [sorted(box["ranges"]) for box in boxes] == [["PORO"], ["FACIES"]]
    _properties(session, {"op": "del_subject", "subject": "FACIES", "box": second})
    boxes = _card(session, "ui_property_card__")["card"]["boxes"]
    assert [sorted(box["ranges"]) for box in boxes] == [["PORO"], []]
    assert {"value": "FACIES", "label": "FACIES"} in _card(session, "ui_property_card__")["addable"]


def test_deleting_the_row_played_stops_its_player(session):
    _on(session, "slicers", session.paths["G"])
    _geometry(session, {"op": "target", "path": session.paths["G"]})
    _geometry(session, {"op": "add_range", "box": "b1", "subject": "j", "join": "and"})
    row = _card(session)["card"]["boxes"][0]["ranges"]["j"][1]
    assert row["op"] == "and"
    _geometry(session, {"op": "set_range", "id": row["id"], "low": 4, "high": 5})
    _geometry(session, {"op": "player", "id": row["id"], "action": "play", "value": True})
    task = session.tasks.live()[-1]
    _geometry(session, {"op": "del_range", "id": row["id"]})
    assert task.cancelled and "entry" not in session.state[f"ui_geometry_player__{VIEW}"]
    assert len(_card(session)["card"]["boxes"][0]["ranges"]["j"]) == 1


def test_a_door_opens_the_card_on_the_object_right_clicked(session, capsys):
    session.call["open_slicer"]("ruler", session.paths["G"], VIEW)
    assert "open slicer: unknown door 'ruler'" in capsys.readouterr().out
    session.call["open_slicer"]("geometry-slicer", session.paths["W"], VIEW)
    assert session.journal[-1] == ("say", "The Geometry slicer cannot cut this object.")
    _on(session, "thresholds", session.paths["S"], session.paths["G"])
    session.call["open_slicer"]("property-slicer", session.paths["FACIES"], VIEW)
    assert ("pin", VIEW, "thresholds", session.paths["G"]) in session.journal
    assert _card(session, "ui_property_card__")["card"]["subjects"] == ["FACIES"], "on the property clicked"
    assert session.journal.of("controller")[-1] == ("toggle_tool", ("thresholds", VIEW), {})
    session.core.cards.opened.add((VIEW, "thresholds"))
    calls = len(session.journal.of("controller"))
    session.call["open_slicer"]("property-slicer", session.paths["G"], VIEW)
    assert len(session.journal.of("controller")) == calls, "an open card is not toggled"


def test_a_door_on_an_object_starts_the_property_slicer_on_what_paints_it(session):
    _on(session, "thresholds", session.paths["G"])
    # no view named: the 3D view in use
    session.state.fespp_render_panels = [{"id": "view_2"}, {"id": VIEW}]
    session.state.fespp_last_render_panel_id = VIEW
    session.call["open_slicer"]("property-slicer", session.paths["G"])
    assert _card(session, "ui_property_card__")["card"]["subjects"] == ["PORO"], "the scene paints G by PORO"
    session.ctx.blockscope_scenes[VIEW].block_state[session.paths["G"]].color_array = "NTG"
    session.call["property_slicer"]({"op": "reset"}, VIEW)
    session.call["open_slicer"]("property-slicer", session.paths["G"], VIEW)
    assert _card(session, "ui_property_card__")["card"]["subjects"] == [], "NTG is not ticked"
