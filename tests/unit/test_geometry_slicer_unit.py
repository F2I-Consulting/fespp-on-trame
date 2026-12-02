"""The Geometry slicer (units/geometry_slicer) over a fake session: what the
card calls keeps its name and the hooks other parts call are lent; the card
cuts what the view draws, the whole scene by default; the scene is cut by
planes, its isolates with it, and a gesture on it keeps the scene the card's
object; a grid is cut by its isolate and given back whole; a live step moves
the crops on screen only; a slicing made elsewhere is read back from the
isolate; a grid not read yet has no card; a surface on its 2D grid is cut on
I, J, X, Y and Z; the ranges holding the whole follow a new extent; a closed
view forgets its cards; a new isolate of a cut scene is cut as the scene; a
card that cannot be drawn says why."""
import pytest

from fesviz.units.geometry_slicer import GeometrySlicer
from tests.unit import fake_slicer_family as fsf

VIEW = fsf.VIEW
SCENE = "@scene"


@pytest.fixture
def session(monkeypatch):
    world = fsf.family(monkeypatch)
    yield world
    world.tasks.close()


def _on_grid(session):
    session.core.activation.active[(VIEW, "slicers")] = session.paths["G"]
    session.core.activation.listed[(VIEW, "slicers")] = [session.paths["G"], session.paths["S"]]


def _gesture(session, edit):
    session.call["geometry_slicer"](edit, VIEW)


def _card(session):
    return session.state[f"ui_geometry_card__{VIEW}"]


def _range(session, axis, box=0):
    return _card(session)["card"]["boxes"][box]["ranges"][axis][0]


def _isolate_calls(session, what):
    return [entry[4:] for entry in session.journal if entry[0] == "isolate" and entry[3] == what]


def test_what_the_card_calls_keeps_its_name_and_its_hooks_are_lent(session):
    assert GeometrySlicer.controllers == ("geometry_slicer",) and GeometrySlicer.owned_keys == {}
    assert GeometrySlicer.events == (("view_closed", "_forget_view"),)
    session.ctx.geometry_card_publish(VIEW)
    assert _card(session)["target"] == SCENE
    assert session.ctx.geometry_target(VIEW) == SCENE
    assert callable(session.ctx.scene_cut_for_isolate)


def test_the_card_cuts_what_the_view_draws_the_whole_scene_by_default(session):
    scene = session.ctx.blockscope_scenes[VIEW]
    painted = dict(scene.block_state)
    scene.block_state.clear()
    session.ctx.geometry_card_publish(VIEW)
    assert _card(session)["note"] == "The Geometry slicer cuts what this view draws — nothing is drawn in it yet."
    assert _card(session)["targets"] == [] and session.ctx.geometry_target(VIEW) == ""
    scene.block_state.update(painted)
    assert session.ctx.geometry_target(VIEW) == SCENE
    _on_grid(session)
    assert session.ctx.geometry_target(VIEW) == session.paths["G"]
    _gesture(session, {"op": "target", "path": SCENE})
    assert session.ctx.geometry_target(VIEW) == SCENE, "the scene picked stays the card's object"


def test_the_scene_is_cut_by_planes_and_its_isolates_with_it(session):
    isolate, _rep, _scene = fsf.isolate_maker(session.core)(VIEW)
    session.ctx.geometry_card_publish(VIEW)
    _gesture(session, {"op": "set_range", "id": _range(session, "x")["id"], "low": 10, "high": 20})
    box = [[[10.0, 20.0], [0.0, 200.0], [-50.0, 0.0]]]
    assert session.journal.of("crop")[-1] == (box, fsf.BOUNDS, False)
    assert _isolate_calls(session, "set_scene_cut")[-1] == (box, fsf.BOUNDS, False)
    _gesture(session, {"op": "set_range", "id": _range(session, "x")["id"], "low": 30, "high": 40, "live": True})
    session.tasks.run(2)
    assert session.journal.of("crop")[-1] == ([[[30.0, 40.0], [0.0, 200.0], [-50.0, 0.0]]], fsf.BOUNDS, True)
    _gesture(session, {"op": "all_visible", "on": False})
    assert session.journal.of("crop")[-1] == (None, fsf.BOUNDS, False), "the scene whole"
    assert _isolate_calls(session, "set_scene_cut")[-1] == (None, fsf.BOUNDS, False)
    assert isolate.mode == "full", "the isolate keeps its own slicing"


def test_a_gesture_on_the_scene_card_keeps_the_scene_its_object(session):
    session.ctx.geometry_card_publish(VIEW)
    _gesture(session, {"op": "set_range", "id": _range(session, "y")["id"], "low": 5, "high": 50})
    assert ("pin", VIEW, "slicers", SCENE) in session.journal
    _on_grid(session)
    session.ctx.geometry_card_publish(VIEW)
    assert _card(session)["target"] == SCENE, "an active node clicked afterwards does not take the card"
    assert (_range(session, "y")["low"], _range(session, "y")["high"]) == (5.0, 50.0)


def test_a_grid_is_cut_by_its_isolate_and_given_back_whole(session):
    _on_grid(session)
    _gesture(session, {"op": "target", "path": session.paths["G"]})
    assert not session.ctx.grid_isolates, "a card keeping the whole grid builds no isolate"
    _gesture(session, {"op": "set_range", "id": _range(session, "k")["id"], "low": 3, "high": 9})
    assert _isolate_calls(session, "apply_mode") == [("range",)]
    assert _isolate_calls(session, "apply_volumes") == [([[[0, 9], [0, 19], [3, 9]]], [True])]
    settled, pushed = session.journal.of("lent")[-2:]
    assert settled[0] == "settle_isolate" and settled[1][:3] == (VIEW, session.paths["G"], session.paths["G"])
    assert pushed[0] == "push_slicer_state" and pushed[1][0] == VIEW
    _gesture(session, {"op": "set_range", "id": _range(session, "k")["id"], "low": 0, "high": 29})
    assert _isolate_calls(session, "apply_mode")[-1] == ("full",), "the whole grid again: the composite draws it"


def test_a_live_step_moves_the_crops_on_screen_only(session):
    _on_grid(session)
    _gesture(session, {"op": "target", "path": session.paths["G"]})
    _gesture(session, {"op": "set_range", "id": _range(session, "i")["id"], "low": 1, "high": 4})
    mark = len(session.journal)
    _gesture(session, {"op": "set_range", "id": _range(session, "i")["id"], "low": 2, "high": 5, "live": True})
    session.tasks.run(2)
    moved = session.journal.since(mark)
    assert [entry[3] for entry in moved if entry[0] == "isolate"] == ["apply_volumes"]
    assert not moved.of("lent") and ("frame", [VIEW]) in moved


def test_a_slicing_made_elsewhere_is_read_back_from_the_isolate(session):
    _on_grid(session)
    isolate, _rep, _scene = fsf.isolate_maker(session.core)(VIEW)
    isolate.mode, isolate.volumes, isolate.volumes_visible = "range", [[[1, 2], [3, 4], [5, 6]]], [True]
    session.ctx.geometry_card_publish(VIEW)
    assert [(_range(session, axis)["low"], _range(session, axis)["high"]) for axis in "ijk"] == [
        (1.0, 2.0), (3.0, 4.0), (5.0, 6.0)]
    isolate.mode = "slice"
    isolate.positions = {"i": [4], "j": [], "k": [7, 8]}
    isolate.visible = {"i": [True], "j": [], "k": [True, False]}
    session.ctx.geometry_card_publish(VIEW)
    box = _card(session)["card"]["boxes"][0]
    assert box["mode"] == "slice"
    assert [(cut["at"], cut["visible"]) for cut in box["cuts"]["k"]] == [(7.0, True), (8.0, False)]


def test_a_grid_not_read_yet_has_no_card(session):
    _on_grid(session)
    session.core.source_registry.get_ijk_grid = lambda rep_path: None
    session.ctx.geometry_card_publish(VIEW)
    assert _card(session)["note"] == "This grid is being read." and _card(session)["subjects"] == []
    assert _card(session)["card"] == {"subjects": ["i", "j", "k"], "boxes": []}


def test_a_surface_on_its_2d_grid_is_cut_on_i_j_x_y_z(session):
    session.core.activation.active[(VIEW, "slicers")] = session.paths["S"]
    session.ctx.geometry_card_publish(VIEW)
    session.ctx.geometry_card_publish(VIEW)
    subjects = _card(session)["subjects"]
    assert [(s["value"], s["label"], s["kind"], s["extent"]) for s in subjects] == [
        ("i", "I", "Index", [0, 4]), ("j", "J", "Index", [0, 6]),
        ("x", "X", "Continuous", [0.0, 100.0]), ("y", "Y", "Continuous", [0.0, 200.0]),
        ("z", "Elevation", "Continuous", [-50.0, 0.0])]
    assert [name for name, *_rest in session.journal.of("lent")].count("blocks_for_rep") == 1, "read once"
    _gesture(session, {"op": "set_range", "id": _range(session, "i")["id"], "low": 1.4, "high": 3.6})
    assert _isolate_calls(session, "apply_volumes")[-1][0] == [
        [[1, 4], [0, 6], [0.0, 100.0], [0.0, 200.0], [-50.0, 0.0]]], "whole indices beside the coordinates"


def test_the_ranges_holding_the_whole_follow_a_new_extent(session):
    session.ctx.geometry_card_publish(VIEW)
    _gesture(session, {"op": "set_range", "id": _range(session, "y")["id"], "low": 50, "high": 150})
    session.bounds[session.paths["S"]] = [-100.0, 300.0, 0.0, 400.0, -80.0, 10.0]
    session.ctx.blockscope_scenes[VIEW].block_state[session.paths["S"]] = None
    session.ctx.geometry_card_publish(VIEW)
    assert (_range(session, "x")["low"], _range(session, "x")["high"]) == (-100.0, 300.0), "it held the whole"
    assert (_range(session, "y")["low"], _range(session, "y")["high"]) == (50.0, 150.0), "it did not"


def test_a_closed_view_forgets_its_cards(session):
    session.core.activation.active[(VIEW, "slicers")] = session.paths["S"]
    session.ctx.geometry_card_publish(VIEW)
    session.core.activation.active[(VIEW, "slicers")] = ""
    session.ctx.geometry_card_publish(VIEW)
    _gesture(session, {"op": "set_range", "id": _range(session, "x")["id"], "low": 10, "high": 20})
    session.core.lifecycle.emit("view_closed", vid=VIEW)
    session.ctx.geometry_card_publish(VIEW)
    assert (_range(session, "x")["low"], _range(session, "x")["high"]) == (0.0, 100.0), "a new card"
    session.core.activation.pins.clear()
    session.core.activation.active[(VIEW, "slicers")] = session.paths["S"]
    session.ctx.geometry_card_publish(VIEW)
    assert [name for name, *_rest in session.journal.of("lent")].count("blocks_for_rep") == 2, "read again"


def test_a_new_isolate_of_a_cut_scene_is_cut_as_the_scene(session):
    session.ctx.geometry_card_publish(VIEW)
    newcomer = fsf.Isolate(session.journal, VIEW, session.paths["G"])
    session.ctx.scene_cut_for_isolate(VIEW, newcomer)
    assert not _isolate_calls(session, "set_scene_cut"), "the scene is whole"
    _gesture(session, {"op": "set_range", "id": _range(session, "z")["id"], "low": -20, "high": -10})
    session.ctx.scene_cut_for_isolate(VIEW, newcomer)
    assert _isolate_calls(session, "set_scene_cut") == [
        ([[[0.0, 100.0], [0.0, 200.0], [-20.0, -10.0]]], fsf.BOUNDS, False)]


def test_a_card_that_cannot_be_drawn_says_why(session, capsys):
    session.ctx.geometry_card_publish(VIEW)
    for _box in range(64):
        _gesture(session, {"op": "add_box"})
    assert session.journal.of("note")[-1] == (
        VIEW, "Geometry slicer: more than 64 pieces to draw: fewer ∪ ranges or cuts")
    _gesture(session, {"op": "set_range", "id": "b1", "low": 1, "high": 2})
    assert "gesture refused" in capsys.readouterr().out
