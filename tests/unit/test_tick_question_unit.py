"""The question a tick asks and the session's selection (units/tick_question)
over the fake world of tests/unit/fake_load_family: its calls, watches and
keys keep their names; a tick in the data tree reads its property and its
grid, born visible, and tells the view's domain and the Statistics view; a
big tick asks first, a yes reads the very same tick and a no puts the boxes
back; one question stands at a time; a read the server decided goes
unasked in one step; a panel's tick reads into the panel alone; an untick
another view uses asks and names it; a closed store refuses its rows; a
veto ticks back and says why; a trajectory a blocked wellbore needs stays
and says why; logs are weighed by their values."""
import pytest

from fesviz.engine import repo_query
from fesviz.engine import tick_confirm
from fesviz.units.tick_question import TickQuestion
from tests.unit import fake_load_family as family
from tests.unit.fake_slicer_family import lent


def make_tick_question(core, *, is_object_path, panel_reads, prev_selected, say, set_selectors):
    """The unit under test as boot makes it."""
    return TickQuestion(core, is_object_path=is_object_path, panel_reads=panel_reads, prev_selected=prev_selected,
                        say=say, set_selectors=set_selectors)


@pytest.fixture
def world(monkeypatch):
    """The world, the unit made and its first values pushed (the server's
    start), the journal emptied."""
    world = family.core(monkeypatch)
    world.panel_reads = set()
    world.prev_selected = {"paths": []}
    world.unit = make_tick_question(
        world, is_object_path=lent(world.journal, "is_object_path", True), panel_reads=world.panel_reads,
        prev_selected=world.prev_selected, say=lent(world.journal, "say"),
        set_selectors=lent(world.journal, "set_selectors"))
    world.state.flush()
    world.journal.clear()
    return world


def paths(world, *names):
    return [world.paths[name] for name in names]


def tick(world, *names, view_id="view_1", kind="render"):
    """A click on a tree's checkbox: the whole set of its boxes after it."""
    world.state.tree_tick = {"vid": view_id, "kind": kind, "paths": paths(world, *names), "t": len(world.journal)}
    world.state.flush()


def reads(world):
    """What was read: the arguments of each read of the selection."""
    return [(args[0], kwargs) for name, args, kwargs in world.journal.of("lent") if name == "set_selectors"]


def said(world):
    return [args[0] for name, args, _kwargs in world.journal.of("lent") if name == "say"]


def test_its_calls_its_watches_and_its_keys_keep_their_names(monkeypatch):
    assert TickQuestion.controllers == ("tick_confirm_answer", "select_paths")
    assert TickQuestion.watches == (("tree_tick", "_on_tree_tick"), ("selected_paths", "_on_selected"))
    assert TickQuestion.owned_keys == {"ui_tick_confirm": {}, "tree_boxes_n": 0, "selected_paths": []}
    fresh = family.core(monkeypatch)
    make_tick_question(fresh, is_object_path=bool, panel_reads=set(), prev_selected={"paths": []},
                       say=print, set_selectors=print)
    assert [keys for keys, _watcher in fresh.state.watchers] == [("tree_tick",), ("selected_paths",)]
    assert (fresh.state.ui_tick_confirm, fresh.state.tree_boxes_n, fresh.state.selected_paths) == ({}, 0, [])
    assert "tree_tick" in fresh.state._values and fresh.state.tree_tick is None
    assert len(fresh.panel_trees.views_users) == 1, "the 3D views join the one grammar"


def test_a_tick_in_the_data_tree_reads_its_property_and_its_grid_born_visible(world):
    told = []
    world.ctx.view_domain_tick = lambda view_id, added: told.append(("domain", view_id, added))
    world.ctx.stats_follow_eyes = lambda added, closed: told.append(("statistics", added, closed))
    tick(world, "PORO")
    grid_and_poro = paths(world, "G", "PORO")
    assert world.state.selected_paths == grid_and_poro, "a property brings its grid"
    assert world.prev_selected["paths"] == grid_and_poro
    assert reads(world)[0] == (grid_and_poro, {"stepped": True, "veil": True})
    assert ("activation.ticked", "view_1", paths(world, "PORO")) in world.journal
    assert world.state.tree_boxes_n == 1, "the trees read the boxes again"
    assert told == [("domain", "view_1", paths(world, "PORO")), ("statistics", paths(world, "PORO"), ())]
    assert world.state.ui_tick_confirm == {} and not world.panel_reads


def test_a_big_tick_asks_first_and_a_yes_reads_the_very_same_tick(world, monkeypatch):
    monkeypatch.setattr(tick_confirm, "MAX_TICK_LOAD", 1)
    told = []
    world.ctx.view_domain_tick = lambda view_id, added: told.append(("domain", reads(world)))
    tick(world, "PORO", "PERM")
    question = world.state.ui_tick_confirm
    assert question == tick_confirm.question(2), "two unread properties, the box says so"
    assert reads(world) == [] and world.state.selected_paths == [] and told == [], "nothing read yet"
    world.controller.tick_confirm_answer(True)
    world.state.flush()
    assert world.state.ui_tick_confirm == {}
    assert reads(world)[0] == (paths(world, "G", "PORO", "PERM"), {"stepped": True, "veil": True})
    assert world.state.selected_paths == paths(world, "G", "PORO", "PERM")
    assert told and told[0][1], "the view's domain is told once the read went ahead"


def test_a_no_puts_the_boxes_back_and_reads_nothing(world, monkeypatch):
    monkeypatch.setattr(tick_confirm, "MAX_TICK_LOAD", 1)
    tick(world, "PORO", "PERM")
    boxes = world.state.tree_boxes_n
    world.controller.tick_confirm_answer(False)
    world.state.flush()
    assert world.state.ui_tick_confirm == {} and reads(world) == []
    assert world.state.selected_paths == [] and world.state.tree_boxes_n == boxes + 1
    assert world.prev_selected["paths"] == []


def test_one_question_stands_at_a_time_and_a_dropped_one_runs_no_answer(world):
    answered = []
    world.unit.ask({"title": "First?"}, lambda: answered.append("yes 1"), lambda: answered.append("no 1"))
    world.unit.ask_tick(30, lambda: answered.append("yes 2"), lambda: answered.append("no 2"))
    assert world.state.ui_tick_confirm == {"title": "First?"}
    assert answered == ["no 2"], "the newcomer steps back at once"
    world.unit.drop_tick_question()
    assert world.state.ui_tick_confirm == {}
    world.controller.tick_confirm_answer(True)
    assert answered == ["no 2"], "a dropped question answers nothing"
    world.unit.ask({"title": "Which?", "third": "Both"}, None, None, lambda: answered.append("third"))
    world.controller.tick_confirm_answer("third")
    assert answered == ["no 2", "third"]


def test_a_read_the_server_decided_goes_unasked_in_one_step(world, monkeypatch):
    monkeypatch.setattr(tick_confirm, "MAX_TICK_LOAD", 0)
    world.controller.select_paths([world.paths["PORO"], ""])
    assert ("dirty", ("selected_paths",)) in world.journal
    world.state.flush()
    assert world.state.ui_tick_confirm == {}
    assert reads(world)[0] == (paths(world, "G", "PORO"), {"stepped": False, "veil": True})
    world.state.selected_paths = paths(world, "G", "PORO", "PERM")
    world.state.flush()
    assert world.state.ui_tick_confirm == tick_confirm.question(1), "a gesture after it asks again"


def test_a_panel_s_tick_reads_into_the_panel_born_hidden(world):
    tick(world, "PORO", view_id="compare_1", kind="compare")
    grid_and_poro = paths(world, "G", "PORO")
    assert reads(world)[0] == (grid_and_poro, {"stepped": True, "veil": False})
    assert world.panel_reads == set(grid_and_poro), "born with a closed eye in the 3D views"
    assert ("take", "compare", "compare_1", paths(world, "PORO")) in world.journal
    assert not [entry for entry in world.journal if entry[0] == "activation.ticked"]
    tick(world, "G", "PORO", "PERM")
    assert world.panel_reads == set(grid_and_poro), "ticked in the data tree, shown"


def test_an_untick_another_view_uses_asks_and_names_it(world):
    world.unit.apply_selection(paths(world, "G", "PORO"), push=True)
    world.state.flush()
    world.state["visible_paths__view_2"] = paths(world, "PORO")
    tick(world, "G")
    question = world.state.ui_tick_confirm
    assert question == tick_confirm.unload_question(["PORO"], ["3D view 2"])
    world.controller.tick_confirm_answer(True)
    world.state.flush()
    assert world.state.selected_paths == paths(world, "G")
    assert ("prune", paths(world, "PORO")) in world.journal
    assert ("activation.unloaded", paths(world, "PORO")) in world.journal


def test_a_closed_store_refuses_its_rows_and_says_why(world):
    world.active_data_source.store.update(paths(world, "S1", "S2"))
    world.ctx.store_closed = lambda: "Disconnected from the OSDU server: what is shown stays."
    undone = []
    world.unit.apply_selection(paths(world, "S1"), push=True, on_no=lambda: undone.append("panel"), origin="view_1")
    assert said(world) == ["Disconnected from the OSDU server: what is shown stays."]
    assert undone == ["panel"] and reads(world) == [] and world.state.tree_boxes_n == 1
    world.ctx.store_closed = lambda: ""
    world.unit.apply_selection(paths(world, "S1"), push=True)
    assert reads(world)[0][0] == paths(world, "S1"), "an open store reads its rows"


def test_a_veto_ticks_back_and_says_why_and_a_blocked_wellbore_keeps_its_trajectory(world):
    world.unit.apply_selection(paths(world, "G", "BW", "PORO"), push=True)
    world.state.flush()
    assert world.state.selected_paths == paths(world, "G", "BW", "PORO", "T"), "BW pulls T in"
    world.ctx.untick_vetoes = [lambda before, after: (
        [world.paths["PORO"]] if world.paths["PORO"] in before and world.paths["PORO"] not in after else [],
        "PORO is the velocity of the model: it stays read.")]
    tick(world, "G", "BW", "T")
    assert said(world) == ["PORO is the velocity of the model: it stays read."]
    assert world.paths["PORO"] in world.state.selected_paths
    tick(world, "G", "BW", "PORO")
    assert said(world)[-1].startswith("T stays checked: blocked wellbore BW still needs it.")
    assert world.paths["T"] in world.state.selected_paths


def test_logs_are_weighed_by_their_values(world, monkeypatch):
    monkeypatch.setattr(tick_confirm, "MAX_LOG_VALUES", 1000)
    asked = []
    monkeypatch.setattr(repo_query, "object_xml", lambda source, uuids: asked.append(list(uuids)) or [
        f"<resqml2:NodeCount>{600 if uuid == family.UUID['F1'] else 0}</resqml2:NodeCount>" for uuid in uuids])
    tick(world, "GR", "RHOB")
    assert world.state.ui_tick_confirm == tick_confirm.question(2, values=1200)
    assert sorted(asked[0]) == [family.UUID["F1"]], "the frames' XML read in one round trip"
    world.controller.tick_confirm_answer(False)
    world.state.flush()
    tick(world, "NPHI")
    assert world.state.ui_tick_confirm == {}, "a log whose frame says no count is a property"
    assert asked[1:] == [[family.UUID["F2"]]], "a frame read once is kept"
