"""The read of the selection (units/stepped_read) over the fake world of
tests/unit/fake_load_family: its calls and keys keep their names; a read in
one go puts the veil up first and loads one loop turn later, unless a newer
selection superseded it; the same selection reads nothing and takes a stale
veil down; a panel's read goes at once; a server's read goes in lots and the
pill says how far, its pace learned; Stop, an expired token, a lost session,
a disconnection and a failure end it and untick what was not read, saying
why; a view framed during the read is framed again; a newer selection owns
the pill; a big grid is announced; a restored session and a panel's tick
read born hidden."""
from types import SimpleNamespace

import pytest

from fesviz.app.views import per_view_state
from fesviz.engine import data_load
from fesviz.engine import repo_query
from fesviz.units.stepped_read import SteppedRead, veil_text
from tests.unit import fake_load_family as family
from tests.unit.fake_slicer_family import lent

URL = "wss://osdu.example/api/reservoir-ddms-etp/v2/"


def make_stepped_read(core, *, apply_selection, frame_first, osdu_etp, progressive, say, set_selection):
    """The unit under test as boot makes it."""
    return SteppedRead(core, apply_selection=apply_selection, frame_first=frame_first, osdu_etp=osdu_etp,
                       progressive=progressive, say=say, set_selection=set_selection)


@pytest.fixture
def world(monkeypatch):
    """The world, the unit made; the loads its selectors' writes set off
    journaled (`load`); its tasks run by hand."""
    world = family.core(monkeypatch)
    world.tasks = family.tasks(monkeypatch)
    family.run_steps_by_hand(monkeypatch)
    monkeypatch.setattr(data_load, "LAST_READ_SECONDS", 0.0)
    monkeypatch.setattr(data_load, "LAST_PHASES", [])
    monkeypatch.setattr(repo_query, "object_xml", lambda source, uuids: ["" for _uuid in uuids])
    world.progressive = {"gen": 0, "stop": False, "stepping": False, "expired": False, "lost": False,
                         "disconnected": False, "per_object": {}}
    world.osdu_etp = SimpleNamespace(credentials={"url": URL}, connection={"gen": 1, "lost_said": False},
                                     expired=False, lost=False, token_expired=lambda: world.osdu_etp.expired,
                                     session_lost=lambda: world.osdu_etp.lost,
                                     next_after_loss=lambda: "Connect again to read the rest.")
    world.unit = make_stepped_read(
        world, apply_selection=lent(world.journal, "apply_selection"),
        frame_first=lent(world.journal, "frame_first", True), osdu_etp=world.osdu_etp,
        progressive=world.progressive, say=lent(world.journal, "say"),
        set_selection=lent(world.journal, "set_selection",
                           lambda loaded: world.state.__setattr__("selected_paths", list(loaded))))
    world.state.change("fespp_data_selectors")(lambda fespp_data_selectors=None, **_values: world.journal.append(
        ("load", list(fespp_data_selectors or []), world.progressive["stepping"], data_load.INTERMEDIATE_STEP)))
    world.state.flush()
    world.journal.clear()
    yield world
    world.tasks.close()


def paths(world, *names):
    return [world.paths[name] for name in names]


def loads(world):
    return [entry[1:] for entry in world.journal if entry[0] == "load"]


def lent_calls(world, name):
    return [(args, kwargs) for called, args, kwargs in world.journal.of("lent") if called == name]


def pills(world):
    return world.journal.state("ui_load_progress")


def on_the_server(world, *names):
    world.active_data_source.store.update(paths(world, *names))


def test_its_calls_and_its_keys_keep_their_names(world):
    assert SteppedRead.controllers == ("load_stop", "session_select")
    assert SteppedRead.owned_keys == {"ui_load_progress": {}, "ui_loading": False,
                                      "view_loading_message": "Loading... Please wait."}
    assert (world.state.ui_load_progress, world.state.ui_loading) == ({}, False)
    assert world.state.view_loading_message == "Loading... Please wait."
    assert [veil_text(delta) for delta in (1, 3, -1, -2, 0)] == [
        "Loading 1 checked item…", "Loading 3 checked items…", "Unloading 1 item…", "Unloading 2 items…",
        "Updating the selection…"]


def test_a_read_in_one_go_puts_the_veil_up_first_and_loads_a_turn_later(world):
    world.unit.set_selectors(paths(world, "G", "PORO"))
    assert world.journal == [("state", "view_loading_message", "Loading 2 checked items…"),
                             ("state", "ui_loading", True), ("flush",)], "the veil goes out first"
    world.tasks.run(2)
    assert loads(world) == [(paths(world, "G", "PORO"), False, False)]
    assert world.journal.state("ui_loading")[-1] is False, "a load that ran no handler takes the veil down"
    assert world.progressive["gen"] == 1


def test_a_newer_selection_supersedes_a_veiled_one(world):
    world.unit.set_selectors(paths(world, "G", "PORO"))
    world.unit.set_selectors(paths(world, "G"))
    world.tasks.run(2)
    assert loads(world) == [(paths(world, "G"), False, False)], "only the newer one loads"


def test_the_same_selection_reads_nothing_and_a_stale_veil_goes(world):
    world.state.fespp_data_selectors = paths(world, "G", "PORO")
    world.state.ui_loading = True
    world.state.flush()
    world.progressive.update(stop=True, lost=True)
    world.journal.clear()
    world.unit.set_selectors(paths(world, "PORO", "G"))
    assert world.journal == [("state", "ui_loading", False)] and world.tasks.live() == []
    assert world.progressive["stop"] is False and world.progressive["lost"] is False


def test_a_panel_s_read_and_a_decided_read_go_at_once(world):
    world.unit.set_selectors(paths(world, "G", "PORO"), veil=False)
    world.state.flush()
    world.unit.set_selectors(paths(world, "G"), stepped=False)
    world.state.flush()
    assert loads(world) == [(paths(world, "G", "PORO"), False, False), (paths(world, "G"), False, False)]
    assert world.journal.state("view_loading_message") == [] and world.tasks.live() == []


def test_a_server_s_read_goes_in_lots_and_the_pill_says_how_far(world):
    on_the_server(world, "S1", "S2", "G", "PORO", "PERM")
    world.unit.set_selectors(paths(world, "S1", "S2", "G", "PORO", "PERM"))
    world.tasks.run(5)
    assert loads(world) == [(paths(world, "S1", "S2"), True, True),
                            (paths(world, "S1", "S2", "G", "PORO", "PERM"), True, False)], "the grid's lot whole"
    where = {"where": "from the server", "note": "", "stopping": False}
    assert pills(world) == [dict(running=True, done=0, total=5, **where), dict(running=True, done=2, total=5, **where),
                            dict(running=True, done=5, total=5, **where), {"running": False}]
    assert world.progressive["per_object"] == {URL: 0.0}, "the pace of this server, learned"
    assert world.progressive["stepping"] is False and lent_calls(world, "say") == []


def test_stop_ends_the_read_after_the_object_being_read_and_unticks_the_rest(world):
    on_the_server(world, "S1", "S2", "G", "PORO", "PERM")
    world.unit.set_selectors(paths(world, "S1", "S2", "G", "PORO", "PERM"))
    world.tasks.run(2)
    world.controller.load_stop()
    assert pills(world)[-1]["stopping"] is True
    world.tasks.run(3)
    assert loads(world) == [(paths(world, "S1", "S2"), True, True)]
    assert lent_calls(world, "set_selection") == [((paths(world, "S1", "S2"),), {})]
    assert world.state.selected_paths == paths(world, "S1", "S2")
    assert lent_calls(world, "say") == [(("Stopped: 2 of 5 objects read, the others are unticked.",), {})]
    world.controller.load_stop()
    assert pills(world)[-1] == {"running": False}, "nothing to stop any more"


@pytest.mark.parametrize("why, says", [
    ("expired", "The OSDU token has expired: the download stopped after 2 of 3 objects. Connect again with a"
                " fresh token to read the rest."),
    ("lost", "The connection to the OSDU server was lost: the download stopped after 2 of 3 objects. Connect"
             " again to read the rest."),
    ("disconnected", "Disconnected: the download stopped after 2 of 3 objects; the others are unticked.")])
def test_a_read_from_a_server_that_went_stops_and_says_why(world, why, says):
    on_the_server(world, "S1", "S2", "PORO")
    world.unit.set_selectors(paths(world, "S1", "S2", "PORO"))
    world.tasks.run(2)
    if why == "disconnected":
        world.progressive["disconnected"] = True
    else:
        setattr(world.osdu_etp, why, True)
    world.tasks.run(3)
    assert lent_calls(world, "say") == [((says,), {})]
    assert world.progressive[why] is True
    assert world.osdu_etp.connection["lost_said"] is (why == "lost"), "said here, the watcher need not"


def test_a_failing_read_says_so_and_a_newer_selection_owns_the_pill(world):
    on_the_server(world, "S1", "S2", "PORO")

    def broken(fespp_data_selectors=None, **_values):
        if len(fespp_data_selectors or []) > 2:
            raise RuntimeError("the reader stopped")
    world.state.change("fespp_data_selectors")(broken)
    world.unit.set_selectors(paths(world, "S1", "S2", "PORO"))
    world.tasks.run(5)
    # what the reader was given when it failed counts as read
    assert lent_calls(world, "say") == [(("The read failed after 3 of 3 objects; the others are unticked.",), {})]
    world.journal.clear()
    world.unit.set_selectors(paths(world, "S1", "S2", "PORO"))
    world.tasks.run(1)
    world.unit.set_selectors([])
    world.tasks.run(5)
    assert {"running": False} not in pills(world)[:-1] and lent_calls(world, "say") == [], "superseded: it says nothing"


def test_a_view_framed_during_the_read_is_framed_again_at_its_end(world):
    on_the_server(world, "S1", "S2")
    world.state.change("fespp_data_selectors")(lambda **_values: per_view_state.FRAMED.add("view_2"))
    world.unit.set_selectors(paths(world, "S1", "S2"))
    world.tasks.run(5)
    assert lent_calls(world, "frame_first") == [(("view_2",), {})]
    assert world.journal.of("frame")[-1] == (["view_2"],)


def test_a_big_grid_is_announced_on_the_veil_and_the_pill(world, monkeypatch):
    monkeypatch.setattr(repo_query, "object_xml", lambda source, uuids: [
        "<resqml2:Ni>200</resqml2:Ni><resqml2:Nj>200</resqml2:Nj><resqml2:Nk>150</resqml2:Nk>" for _u in uuids])
    world.unit.set_selectors(paths(world, "G", "PORO"))
    assert world.journal[0] == ("state", "view_loading_message", "Loading G: 6.0 M cells — a long read…")
    world.tasks.run(2)
    on_the_server(world, "G", "PORO", "PERM")
    world.unit.set_selectors(paths(world, "G", "PORO", "PERM", "FACIES"))
    world.tasks.run(1)
    assert pills(world)[-1]["note"] == "G: 6.0 M cells"


def test_what_a_server_reads_one_by_one_and_what_carries_values(world):
    assert [world.unit.is_object_path(world.paths[name]) for name in ("S1", "PORO", "C", "F1")] == [
        True, True, False, False], "a folder is read whole at the end"
    assert world.unit.is_object_path("/data/_nothing") is False
    assert [world.unit.is_property_path(world.paths[name]) for name in ("PORO", "GR", "G")] == [True, True, False]


def test_a_restored_session_and_a_panel_s_tick_read_born_hidden(world):
    world.state.selected_paths = paths(world, "G")
    world.controller.session_select([world.paths["PORO"], "", world.paths["G"]])
    world.controller.session_select(paths(world, "G"), replace=True)
    world.controller.session_select(paths(world, "S1"), replace=True)
    taken = []
    world.unit.panel_tick_read(paths(world, "G"), on_go=lambda: taken.append("now"))
    world.unit.panel_tick_read(paths(world, "PERM"), on_cancel="undo", on_go="take")
    assert lent_calls(world, "apply_selection") == [
        ((paths(world, "G", "PORO"),), {"ask": False, "push": True, "shown": False}),
        ((paths(world, "S1"),), {"ask": False, "push": True, "shown": False}),
        ((paths(world, "G", "PERM"),), {"on_no": "undo", "push": True, "on_go": "take", "shown": False})]
    assert taken == ["now"], "nothing to read: the panel takes it in at once"
