"""The Property slicer and the view's threshold chain (units/property_slicer)
over a fake session: what the card, the session and the assistant call keep
their names; with no object or nothing ticked the card says why; a property
added is a box drawn as one branch of the chain; a live step moves the
ranges on screen and rebuilds nothing; a cut of one value on a continuous
property keeps a thin window; a chain made elsewhere is read back one box a
branch; the threshold controllers edit the chain and say so; the note says
which object the thresholds act on; a property no longer read is no longer
cut on; a multi-realization property is one subject reading the
realization the view shows; the card opened starts on the active property;
the exaggeration applies at once to a view and its linked views; the camera
reset resets the active view; a timing line says the VTK backend."""
import re
import sys
import types
from types import SimpleNamespace

import pytest

from fesviz.app.views import camera
from fesviz.units.property_slicer import PropertySlicer
from tests.unit import fake_slicer_family as fsf

VIEW = fsf.VIEW
CHAIN = f"ui_thresholds__{VIEW}"


@pytest.fixture
def session(monkeypatch):
    world = fsf.family(monkeypatch)
    world.core.activation.active[(VIEW, "thresholds")] = world.paths["G"]
    world.core.activation.listed[(VIEW, "thresholds")] = [world.paths["G"]]
    yield world
    world.tasks.close()


def _gesture(session, edit):
    session.call["property_slicer"](edit, VIEW)


def _card(session):
    return session.state[f"ui_property_card__{VIEW}"]


def _isolate(session):
    return session.ctx.grid_isolates[(VIEW, session.paths["G"])]


def _chains(session):
    """The branches every chain rebuilt was given, in order."""
    return [entry[4] for entry in session.journal if entry[0] == "isolate" and entry[3] == "replace_chain"]


def test_what_the_card_the_session_and_the_assistant_call_keeps_its_name(session):
    assert PropertySlicer.controllers == (
        "property_slicer", "threshold_add", "threshold_remove", "threshold_range", "threshold_visible",
        "set_zscale_now", "set_zscale", "view_reset_camera")
    assert PropertySlicer.owned_keys == {"ui_scale_z__": None}
    assert set(PropertySlicer.controllers) <= set(session.call)
    assert len(session.ctx.slicer_listeners) == 2, "the Geometry and the Property slicers' cards"
    session.ctx.property_card_publish(VIEW)
    assert _card(session)["target"] == session.paths["G"]
    assert callable(session.ctx.property_card_redraw) and callable(session.ctx.property_card_open)


def test_with_no_object_or_nothing_ticked_the_card_says_why(session):
    session.core.activation.active[(VIEW, "thresholds")] = ""
    session.ctx.property_card_publish(VIEW)
    assert _card(session)["note"] == ("The Property slicer acts on a grid, a surface, a polyline or a point set"
                                  " — none is loaded in this view.")
    assert _card(session)["target"] == "" and _card(session)["subjects"] == []
    session.core.activation.active[(VIEW, "thresholds")] = session.paths["G"]
    session.arrays[session.paths["G"]].clear()
    session.ctx.property_card_publish(VIEW)
    assert _card(session)["note"] == "Tick a property of this object in the tree: its values are what the card cuts."
    assert _card(session)["addable"] == []


def test_a_property_added_is_a_box_drawn_as_one_branch_of_the_chain(session):
    _gesture(session, {"op": "add_subject", "subject": "PORO"})
    assert ("made isolate", VIEW, session.paths["G"]) in session.journal
    assert _chains(session) == [[[("PORO", 0.0, 0.4)]]]
    assert session.state[CHAIN] == [{"name": "t1", "array": "PORO", "low": 0.0, "high": 0.4, "visible": True,
                                 "parent_name": None}]
    assert ("lent", "settle", (VIEW, session.paths["G"]), {}) in session.journal
    card = _card(session)
    assert card["card"]["subjects"] == ["PORO"] and card["addable"] == [{"value": "FACIES", "label": "FACIES"}]
    _gesture(session, {"op": "add_subject", "subject": "FACIES"})
    assert _chains(session)[-1] == [[("PORO", 0.0, 0.4), ("FACIES", 0.0, 3.0)]], "one box: an intersection"


def test_a_live_step_moves_the_ranges_on_screen_and_rebuilds_nothing(session):
    _gesture(session, {"op": "add_subject", "subject": "PORO"})
    row = _card(session)["card"]["boxes"][0]["ranges"]["PORO"][0]["id"]
    _gesture(session, {"op": "set_range", "id": row, "low": 0.1, "high": 0.3, "live": True})
    session.tasks.run(2)
    assert len(_chains(session)) == 1
    assert ("isolate", VIEW, session.paths["G"], "set_range", "t1", 0.1, 0.3, False) in session.journal
    _gesture(session, {"op": "set_range", "id": row, "low": 0.15, "high": 0.3})
    assert _chains(session)[-1] == [[("PORO", 0.15, 0.3)]], "a hand let go rebuilds the chain"


def test_a_cut_of_one_value_on_a_continuous_property_keeps_a_thin_window(session):
    _gesture(session, {"op": "add_subject", "subject": "PORO"})
    _gesture(session, {"op": "box_mode", "id": "b1", "mode": "slice"})
    _gesture(session, {"op": "add_cut", "box": "b1", "subject": "PORO"})
    cut = _card(session)["card"]["boxes"][0]["cuts"]["PORO"][0]["id"]
    _gesture(session, {"op": "set_cut", "id": cut, "at": 0.2})
    (array, low, high), = _chains(session)[-1][0]
    assert array == "PORO" and (low, high) == (pytest.approx(0.19), pytest.approx(0.21))
    _gesture(session, {"op": "add_subject", "subject": "FACIES", "box": "b1"})
    _gesture(session, {"op": "add_cut", "box": "b1", "subject": "FACIES"})
    _gesture(session, {"op": "set_cut", "id": _card(session)["card"]["boxes"][0]["cuts"]["FACIES"][0]["id"], "at": 2})
    assert ("FACIES", 2.0, 2.0) in [entry for branch in _chains(session)[-1] for entry in branch], (
        "a categorical value is kept alone")


def test_a_chain_made_elsewhere_is_read_back_one_box_a_branch(session):
    session.call["threshold_add"](["PORO", None], VIEW)
    session.call["threshold_add"](["FACIES", "t1"], VIEW)
    session.call["threshold_add"](["FACIES", "t9"], VIEW)
    assert [(entry["array"], entry["parent_name"]) for entry in session.state[CHAIN]] == [
        ("PORO", None), ("FACIES", "t1"), ("FACIES", None)]
    # two branches: PORO then FACIES, and FACIES alone
    assert len(_card(session)["card"]["boxes"]) == 2
    session.call["threshold_add"]("PORO", VIEW)
    assert session.state[CHAIN][-1]["parent_name"] == "t3", "a bare name chains under the last entry"


def test_the_threshold_controllers_edit_the_chain_and_say_so(session, capsys):
    session.call["threshold_range"](["t1", [0.1, 0.2]], VIEW)
    assert not session.ctx.grid_isolates, "no isolate made to move a range"
    session.call["threshold_add"](["PORO", None], VIEW)
    session.call["threshold_range"](["t1", ["0.1", 0.2]], VIEW)
    assert session.state[CHAIN][0]["low"] == 0.1 and session.journal[-1] == ("frame", [VIEW])
    session.call["threshold_visible"](["t1", 0], VIEW)
    assert session.state[CHAIN][0]["visible"] is False
    session.call["threshold_remove"]("t1", VIEW)
    assert session.state[CHAIN] == []
    settled = session.journal.of("lent")[-1]
    assert settled[0] == "settle_isolate" and settled[1][:3] == (VIEW, session.paths["G"], session.paths["G"])
    session.call["threshold_add"](["PORO", None], VIEW)
    session.call["threshold_range"](["t2"], VIEW)
    assert "threshold_range error (view_1):" in capsys.readouterr().out


def test_the_note_says_which_object_the_thresholds_act_on(session):
    note = f"ui_thresholds_note__{VIEW}"
    session.properties.push_threshold_note(VIEW)
    assert session.state[note] == ("Thresholds act on _G: click it, or one of its properties, in the tree to"
                                   " list its arrays.")
    session.state[f"active_path__{VIEW}"] = session.paths["PORO"]
    session.properties.push_threshold_note(VIEW)
    assert session.state[note] == ""
    session.properties.push_threshold_note(VIEW, session.paths["S"], session.paths["S"])
    assert session.state[note] == ("Thresholds act on _G — _S is not it. Click the grid, or one of its"
                                   " properties, in the tree.")
    session.core.activation.active[(VIEW, "thresholds")] = ""
    session.properties.push_threshold_note(VIEW)
    assert session.state[note] == ("Thresholds act on a grid, a surface, a polyline or a point set — none is"
                                   " loaded in this view.")
    assert session.journal.of("lent").count(("push_grid_targets", (VIEW,), {})) == 4


def test_a_property_no_longer_read_is_no_longer_cut_on(session, monkeypatch):
    _gesture(session, {"op": "add_subject", "subject": "PORO"})
    _gesture(session, {"op": "add_subject", "subject": "FACIES"})
    monkeypatch.delitem(fsf.DOMAINS, "FACIES")
    session.ctx.property_card_publish(VIEW)
    assert _card(session)["card"]["subjects"] == ["PORO"]
    assert [sorted(box["ranges"]) for box in _card(session)["card"]["boxes"]] == [["PORO"]]


def test_a_multi_realization_property_is_one_subject_reading_the_realization_shown(session):
    session.arrays[session.paths["G"]] += [{"name": "PORV_real_1", "path": session.paths["PORV"]},
                                   {"name": "PORV_real_2", "path": session.paths["PORV"]}]
    session.ctx.property_card_publish(VIEW)
    assert [entry["value"] for entry in _card(session)["addable"]] == ["PORO", "FACIES", "PORV"]
    _gesture(session, {"op": "add_subject", "subject": "PORV"})
    assert _chains(session)[-1] == [[("PORV_real_0", 0.0, 1000.0)]], "the first realization by default"
    session.call["set_realization"]([session.paths["PORV"], 2], VIEW)
    session.ctx.property_card_redraw(VIEW)
    assert _chains(session)[-1] == [[("PORV_real_2", 0.0, 1000.0)]]
    assert _card(session)["card"]["subjects"] == ["PORV"]


def test_the_card_opened_starts_on_the_active_property(session):
    session.core.activation.paths[VIEW] = session.paths["S"]
    session.ctx.property_card_open(VIEW)
    assert not _chains(session), "the active node is not a property of the card's object"
    session.core.activation.paths[VIEW] = session.paths["FACIES"]
    session.ctx.property_card_open(VIEW)
    assert _card(session)["card"]["subjects"] == ["FACIES"]
    session.core.activation.paths[VIEW] = session.paths["PORO"]
    session.ctx.property_card_open(VIEW)
    assert _card(session)["card"]["subjects"] == ["FACIES"], "a card with a box keeps it"


def test_the_exaggeration_applies_at_once_to_a_view_and_its_linked_views(session, monkeypatch, capsys):
    followed = []
    monkeypatch.setattr(camera, "follow_z_scale", lambda pv_view, factor: followed.append((pv_view, factor)))
    session.core.views = fsf.MultiView(session.journal, [VIEW, "view_2", "view_3"])
    session.state.view_links = {VIEW: ["view_2"], "view_2": [VIEW]}
    session.state[f"ui_nav_axes_grid__{VIEW}"] = True
    session.ctx.time_depth_pins_refresh = lambda view_id: session.journal.append(("pins", view_id))
    session.call["set_zscale_now"]("2.5", VIEW)
    assert (session.state[f"ui_scale_z__{VIEW}"], session.state["ui_scale_z__view_2"]) == (2.5, 2.5)
    assert "ui_scale_z__view_3" not in session.state._values
    assert followed == [(f"pv {VIEW}", 2.5), ("pv view_2", 2.5)]
    assert ("scene_zscale", 2.5) in session.journal and ("wellheads", 2.5, "view_2") in session.journal
    assert ("lent", "axes_grid_scale", (f"pv {VIEW}", VIEW), {}) in session.journal
    assert session.journal[-3:] == [("pins", VIEW), ("pins", "view_2"), ("frame", [VIEW, "view_2"])]
    session.call["set_zscale_now"]("tall", VIEW)
    session.call["set_zscale_now"](500, VIEW)
    printed = capsys.readouterr().out
    assert "exaggeration refused: 'tall'" in printed and "500.0 is not between 0.01 and 100" in printed
    session.call["set_zscale"](4, "view_3")
    assert "ui_scale_z__view_3" not in session.state._values, "the slider's burst is committed once"
    session.core.batcher.fire()
    assert session.state["ui_scale_z__view_3"] == 4.0
    session.core.views = None
    session.call["set_zscale_now"](3, None)
    assert session.ctx.zscale_no_view == 3.0, "kept for the first view made"


def test_the_camera_reset_resets_the_active_view_and_draws_every_view(session, monkeypatch):
    reset = []
    monkeypatch.setattr(camera, "reset_camera_centered", reset.append)
    session.call["view_reset_camera"]()
    assert reset == [] and session.journal[-1] == ("controller", "view_update_all", (), {})
    session.paraview(active_view="the active view")
    session.call["view_reset_camera"]("click", button=1)
    assert reset == ["the active view"]
    assert session.journal[-2:] == [("render", "the active view"), ("controller", "view_update_all", (), {})]


def test_a_timing_line_says_the_vtk_backend_and_a_failing_gesture_says_so(session, monkeypatch, capsys):
    tools = types.ModuleType("vtkmodules.vtkCommonCore")
    tools.vtkSMPTools = SimpleNamespace(GetBackend=lambda: "STDThread", GetEstimatedNumberOfThreads=lambda: 12)
    monkeypatch.setitem(sys.modules, "vtkmodules", types.ModuleType("vtkmodules"))
    monkeypatch.setitem(sys.modules, "vtkmodules.vtkCommonCore", tools)
    session.call["threshold_add"](["PORO", None], VIEW)
    assert re.search(r"\[fespp\] threshold add: \d+ ms \(PORO\) — VTK STDThread/12", capsys.readouterr().out)
    _gesture(session, {"op": "set_range", "id": "r9", "low": "low", "high": 1})
    _gesture(session, {"op": "add_subject", "subject": "PORO"})
    row = _card(session)["card"]["boxes"][0]["ranges"]["PORO"][0]["id"]
    _gesture(session, {"op": "set_range", "id": row, "low": "low", "high": 1})
    assert "property slicer error (view_1): could not convert string to float: 'low'" in capsys.readouterr().out
