"""The OSDU tab's dataspace explorer (units/osdu_explorer) over a fake
session: its calls and its key keep their names; the rows come with the
connection and their facts by the scan, names only without a facade; a
second visit keeps the facts of what the store did not write since; the
kinds of a dataspace are read one at a time and the search ranks with
them; the search box and the catalogue; a Load marks its row, reads once
more over a new session when nothing came, and says why when nothing did;
the Disconnect stops a stepped read and empties the explorer; what a lazy
load left on the store is read when a tree node opens, and all of it in
the background while a view weighs every property."""
import pytest

from fesviz.engine import osdu_explorer as explorer_engine
from fesviz.engine.tree import Tree
from fesviz.units import osdu_etp as osdu_etp_module
from fesviz.units import osdu_explorer as explorer_module
from fesviz.units.osdu_etp import OsduEtp
from fesviz.units.osdu_explorer import OsduExplorer
from fesviz.units.osdu_explorer import lazy_reads as lazy_reads_module
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.test_osdu_etp_unit import (DROGON, NOW, URL, VOLVE, bearer, call, close, lose_session,
                                           open_session, turns, writes)

GRID = "11111111-1111-1111-1111-111111111111"
PORO = "22222222-2222-2222-2222-222222222222"
VELOCITY = "33333333-3333-3333-3333-333333333333"
EMPTY = "There is no dataobject in the dataspace : "


def make_units(core, *, say, progress, progressive, publish_lazy_read):
    """The OSDU tab's two units as boot makes them: (the connection, the explorer)."""
    connection = OsduEtp(core, list_dataspaces=lambda *a, **k: explorer.list_dataspaces(*a, **k), say=say)
    explorer = OsduExplorer(core, osdu_etp=connection, progress=progress, progressive=progressive,
                            publish_lazy_read=publish_lazy_read)
    return connection, explorer


#: the modules whose waits, clock, VTK capture and ETP trace the session fakes
MODULES = (osdu_etp_module, explorer_module, lazy_reads_module)


class Facade:
    """The REST facade beside the ETP endpoint and the OSDU Search
    (engine/osdu_explorer patched to ask it): the rows, each dataspace's
    facts and object names, the catalogue; a call named in `refuse`
    ("list", "facts", "catalogue") answers OsduError."""

    def __init__(self, journal):
        self.journal = journal
        self.written = {"demo/Volve": "2026-11-01T10:00:00Z", "demo/Drogon": "2026-11-20T10:00:00Z"}
        self.refuse = set()

    def _refused(self, call_name):
        if call_name in self.refuse:
            raise explorer_engine.OsduError(f"401 on /{call_name}: token refused")

    def list_dataspaces(self, rest, uris):
        self.journal.note("rest_list", rest.base, tuple(uris))
        self._refused("list")
        rows = []
        for uri in uris:
            row = explorer_engine.entry(explorer_engine.dataspace_path(uri), uri)
            row["last_write"] = self.written.get(row["path"])
            rows.append(row)
        return rows

    def dataspace_facts(self, rest, path):
        self.journal.note("rest_facts", path)
        self._refused("facts")
        return {"objects": 12, "grids": 1, "wells": 2, "properties": 6, "epsg": [23031], "error": None}

    def dataspace_inventory(self, rest, path):
        self.journal.note("rest_inventory", path)
        return [("WellboreTrajectoryRepresentation", "A-4"), ("ContinuousProperty", "PORO"),
                ("ContinuousProperty", "PERMX")]

    def catalogue_search(self, rest, text):
        self.journal.note("rest_search", text)
        self._refused("catalogue")
        return {"total": 1, "dataspaces": [{"name": "demo/Volve", "uri": VOLVE, "components": 3}],
                "components": []}

    def install(self, monkeypatch):
        for name in ("list_dataspaces", "dataspace_facts", "dataspace_inventory", "catalogue_search"):
            monkeypatch.setattr(explorer_engine, name, getattr(self, name))


def lazy_tree():
    """A grid a lazy load left on the store: its row, its properties (one a
    vector of three components)."""
    assembly = FakeDataAssembly()
    folder = assembly.add_node_with_attrs(f"_gridfolder_{GRID}", 0, title="Grid", type="GridContainer")
    grid = assembly.add_node_with_attrs(f"_{GRID}", folder, title="Grid", type="IjkGrid")
    assembly.add_node_with_attrs(f"_{PORO}", grid, title="PORO", type="ContinuousProperty", componentCount="1")
    assembly.add_node_with_attrs(f"_{VELOCITY}", grid, title="V", type="ContinuousProperty", componentCount="3")
    return Tree(assembly), assembly.GetNodePath(grid)


@pytest.fixture
def session(monkeypatch):
    """The OSDU tab of a session: its connection and its explorer, the
    stepped read and the trees faked."""
    tree, grid_path = lazy_tree()
    world = open_session(monkeypatch, modules=MODULES, tree=tree)
    world.grid_path = grid_path
    world.facade = Facade(world.journal)
    world.facade.install(monkeypatch)
    world.progressive = {"gen": 0, "stop": False, "stepping": False, "expired": False, "lost": False,
                         "disconnected": False, "per_object": {}}
    world.connection, world.unit = make_units(
        world.core, say=lambda text: world.journal.note("say", text),
        progress=lambda **fields: world.journal.note("progress", fields),
        progressive=world.progressive,
        publish_lazy_read=lambda xml=True: world.journal.note("publish_lazy_read", xml))
    world.journal.clear()
    yield world
    close(world)


def connected(session, token=None):
    """The Connect button, then the facts scan run to its end."""
    call(session, "etp_connect", {"url": URL, "partition": "opendes", "token": token or bearer(3600)})
    turns(session, 30)


def explorer(session):
    return session.state.osdu_explorer


def rows(session):
    return {row["path"]: row for row in explorer(session)["dataspaces"]}


def test_its_calls_and_its_key_keep_their_names(session):
    assert OsduExplorer.controllers == ("osdu_scan", "osdu_kinds", "osdu_find", "osdu_search", "lazy_read_all",
                                        "tree_node_open", "etp_select", "etp_disconnect")
    for name in OsduExplorer.controllers:
        assert callable(getattr(session.core.controller, name))
    assert OsduExplorer.owned_keys == {"osdu_explorer": explorer_engine.empty_state()}
    assert explorer(session) == explorer_engine.empty_state()


def test_the_rows_come_with_the_connection_and_their_facts_by_the_scan(session):
    connected(session)
    statuses = [value["status"] for value in writes(session, "osdu_explorer")]
    assert statuses[0] == "listing" and "idle" in statuses and "scanning" in statuses and statuses[-1] == "done"
    assert ("rest_list", "https://osdu.example/api/reservoir-ddms/v2", (VOLVE, DROGON)) in session.journal
    # the most recently written first
    assert [entry[1] for entry in session.journal if entry[0] == "rest_facts"] == ["demo/Drogon", "demo/Volve"]
    volve = rows(session)["demo/Volve"]
    assert volve["scan"] == "done" and volve["progress"] == 1.0 and volve["facts"]["wells"] == 2
    assert explorer(session)["scanned"] == 2 and explorer(session)["rest"] is True
    progress = []
    for value in writes(session, "osdu_explorer"):
        volve = next(row for row in value["dataspaces"] if row["path"] == "demo/Volve")
        if volve.get("progress") is not None and volve["progress"] not in progress[-1:]:
            progress.append(volve["progress"])
    assert progress == [0.0, 0.15, 0.6, 1.0]


def test_a_server_without_a_facade_or_refusing_it_is_listed_by_name(session):
    call(session, "etp_connect", {"url": "wss://elsewhere.example/etp", "token": bearer(3600)})
    assert explorer(session)["status"] == "done"
    assert explorer(session)["message"] == "No REST facade beside this ETP endpoint: names only."
    assert sorted(rows(session)) == ["demo/Drogon", "demo/Volve"]
    session.facade.refuse.add("list")
    call(session, "etp_connect", {"url": URL, "token": bearer(3600)})
    assert explorer(session)["message"] == ("REST facade not reachable (401 on /list: token refused):"
                                            " names only.")
    call(session, "osdu_scan")
    assert not [entry for entry in session.journal if entry[0] == "rest_facts"]


def test_a_second_visit_keeps_the_facts_of_what_the_store_did_not_write_since(session):
    connected(session)
    call(session, "etp_select", {"dataspace": VOLVE})
    took = rows(session)["demo/Volve"]["load_seconds"]
    session.facade.written["demo/Drogon"] = "2026-12-01T10:00:00Z"
    session.connector.dataspaces = [VOLVE, DROGON, "eml:///dataspace('demo/Hugin')"]
    session.journal.clear()
    connected(session)
    assert [entry[1] for entry in session.journal if entry[0] == "rest_facts"] == ["demo/Drogon", "demo/Hugin"]
    listed = rows(session)
    assert listed["demo/Volve"]["changed"] is False and listed["demo/Volve"]["scan"] == "done"
    assert listed["demo/Volve"]["load_seconds"] == took
    assert listed["demo/Drogon"]["changed"] is True and listed["demo/Hugin"]["changed"] is True


def test_the_kinds_of_a_dataspace_are_read_one_at_a_time_and_the_search_ranks_with_them(session):
    connected(session)
    call(session, "osdu_find", {"text": "porosity"})
    assert not [why for hit in explorer(session)["find"]["results"] for why in hit["why"] if "of kind" in why]
    session.journal.clear()
    call(session, "osdu_kinds", {"uri": VOLVE})
    assert ("inventory_lines", VOLVE, "1:2026-11-01T10:00:00Z:0") in session.journal
    kinds = [row["kinds"] for value in writes(session, "osdu_explorer") for row in value["dataspaces"]
             if row["uri"] == VOLVE and "kinds" in row]
    assert kinds[0] == "reading"
    assert kinds[-1] == {"total": 3, "kinds": [{"kind": "permeability", "count": 1},
                                               {"kind": "porosity", "count": 1}], "unknown": 1}
    # the search typed meanwhile ranks with them
    assert explorer(session)["find"]["results"][0]["why"][0] == "1 property of kind porosity"
    # one at a time, never while a dataspace loads, and an old plugin says why not
    session.state.etp_connecting = True
    call(session, "osdu_kinds", {"uri": VOLVE})
    assert rows(session)["demo/Volve"]["kinds"] == {"error": "a dataspace is being read: ask again when it is done"}
    session.state.etp_connecting = False
    session.plugin.rebinds = False
    call(session, "osdu_kinds", {"uri": DROGON})
    assert rows(session)["demo/Drogon"]["kinds"]["error"].startswith("the FESPP plugin of this server predates")
    session.plugin.rebinds = True
    session.plugin.inventory_raises = RuntimeError("store hung up")
    call(session, "osdu_kinds", {"uri": DROGON, "refresh": True})
    assert rows(session)["demo/Drogon"]["kinds"] == {"error": "store hung up"}


def test_the_search_box_ranks_at_once_and_the_catalogue_completes_it(session):
    connected(session)
    call(session, "osdu_find", {"text": "A-4"})
    found = explorer(session)["find"]
    assert [hit["path"] for hit in found["results"]] == ["demo/Drogon", "demo/Volve"]
    assert any(hit.get("published") for hit in found["results"])
    assert ("rest_search", "A-4") in session.journal
    session.journal.clear()
    call(session, "osdu_find", {"text": "A4"})
    assert not [entry for entry in session.journal if entry[0] == "rest_search"]
    session.facade.refuse.add("catalogue")
    call(session, "osdu_find", {"text": "PORO"})
    assert not any(hit.get("published") for hit in explorer(session)["find"]["results"])


def test_the_catalogue_search_says_searching_then_what_it_found_or_why_not(session):
    call(session, "osdu_search", {"text": "Volve"})
    assert writes(session, "osdu_explorer") == []
    connected(session)
    session.journal.clear()
    call(session, "osdu_search", {"text": "Volve"})
    searches = [value["search"] for value in writes(session, "osdu_explorer")]
    assert searches[0]["status"] == "searching" and searches[-1]["status"] == "done"
    assert searches[-1]["dataspaces"] == [{"name": "demo/Volve", "uri": VOLVE, "components": 3}]
    session.facade.refuse.add("catalogue")
    call(session, "osdu_search", {"text": "Volve"})
    assert explorer(session)["search"] == {"text": "Volve", "status": "error", "total": 0, "dataspaces": [],
                                           "components": [], "message": "401 on /catalogue: token refused"}


def test_a_load_marks_its_row_with_the_seconds_it_took(session):
    connected(session)
    call(session, "etp_select", {"dataspace": VOLVE})
    assert writes(session, "etp_connecting")[-2:] == [True, False]
    assert writes(session, "etp_status")[-2:] == [f"Loading dataspace {VOLVE} …", f"Dataspace {VOLVE} loaded."]
    assert writes(session, "ui_etp_loaded_dataspaces") == [[VOLVE]]
    volve = rows(session)["demo/Volve"]
    assert isinstance(volve["load_seconds"], float) and volve["loaded"] is True
    assert not [entry for entry in session.journal if entry[0] == "lazy_fetch"]
    # a load while an assistant view is open: what it left on the store is
    # read in the background
    session.views.kinds.append("assistant")
    session.plugin.waiting = 50
    session.journal.clear()
    call(session, "etp_select", {"dataspace": DROGON})
    assert writes(session, "ui_etp_loaded_dataspaces") == [[VOLVE, DROGON]]
    turns(session, 10)
    assert [entry for entry in session.journal if entry[0] == "lazy_fetch"] == [("lazy_fetch", 40, 1, ()),
                                                                                  ("lazy_fetch", 40, 2, ())]
    assert ("publish_lazy_read", True) in session.journal


def test_a_load_that_gives_nothing_reads_once_more_over_a_new_session(session):
    connected(session)
    session.connector.loads[VOLVE] = [(True, [EMPTY + VOLVE]), (True, ())]
    session.journal.clear()
    call(session, "etp_select", {"dataspace": VOLVE})
    assert [entry[0] for entry in session.journal if entry[0] in ("set_dataspace", "disconnect", "connect")] == [
        "set_dataspace", "disconnect", "connect", "set_dataspace"]
    assert writes(session, "etp_status")[-1] == f"Dataspace {VOLVE} loaded."
    assert session.connection.connection["gen"] == 2
    debug = [entry[1] for entry in session.journal if entry[0] == "etp_debug"]
    assert debug[0].startswith("etp_select: first attempt ok=False empty=True lost=False; vtk tail=[")
    assert debug[1:3] == ["etp_select: old session closed before reconnect",
                          f"etp_select: retry after reconnect ok=True; vtk tail={[EMPTY + VOLVE]}"]


def test_a_load_that_gives_nothing_says_why(session):
    connected(session)
    session.connector.loads[DROGON] = [(True, [EMPTY + DROGON]), (True, [EMPTY + DROGON])]
    call(session, "etp_select", {"dataspace": DROGON})
    assert writes(session, "etp_status")[-1].startswith(f"Nothing received for {DROGON}: it holds nothing")
    session.connector.loads[DROGON] = [(True, [EMPTY + DROGON])]
    session.connector.accepts = False
    call(session, "etp_select", {"dataspace": DROGON})
    assert ("etp_debug", "etp_select: reconnect FAILED") in session.journal
    assert writes(session, "etp_status")[-1] == ("Reconnection failed — the token may have expired. Connect"
                                                  " again with a fresh one.")
    # a session lost on an old plugin, something read already: no new session
    session.connector.accepts = True
    connected(session)
    call(session, "etp_select", {"dataspace": VOLVE})
    session.plugin.rebinds = False
    lose_session()
    session.connector.loads[DROGON] = [(True, ())]
    call(session, "etp_select", {"dataspace": DROGON})
    assert writes(session, "etp_status")[-1] == (f"Nothing received for {DROGON}: the connection to the server"
                                                 " was lost. What is shown stays; to read more, reload the page"
                                                 " and resume from the Session button, which keeps the last state.")
    session.clock.now = NOW + 7200
    session.connector.loads[DROGON] = [(False, ())]
    call(session, "etp_select", {"dataspace": DROGON})
    assert writes(session, "etp_status")[-1] == ("The token has expired: connect again with a fresh one to read"
                                                  " this dataspace.")


def test_disconnect_stops_a_stepped_read_and_empties_the_explorer(session):
    connected(session)
    call(session, "etp_select", {"dataspace": VOLVE})
    session.state.ui_load_progress = {"running": True, "done": 3, "total": 9}
    session.journal.clear()
    call(session, "etp_disconnect")
    assert session.progressive["stop"] is True and session.progressive["disconnected"] is True
    assert ("progress", {"running": True, "done": 3, "total": 9, "stopping": True}) in session.journal
    assert session.connection.credentials == {}
    assert explorer(session) == explorer_engine.empty_state()
    for key, empty in (("etp_connected", False), ("etp_dataspaces", []), ("etp_status", ""),
                       ("ui_etp_endpoint", {}), ("ui_etp_loaded_dataspaces", [])):
        assert writes(session, key) == [empty], key
    assert session.core.ctx.store_closed().startswith("Disconnected from the OSDU server")
    call(session, "osdu_scan")
    assert not [entry for entry in session.journal if entry[0] == "rest_facts"]


def test_a_tree_node_opened_reads_what_its_rows_name_in_one_request(session):
    call(session, "tree_node_open", session.grid_path)
    assert list(session.journal) == []         # nothing loaded from the store
    connected(session)
    call(session, "etp_select", {"dataspace": VOLVE})
    session.plugin.waiting = 2
    session.journal.clear()
    call(session, "tree_node_open", session.grid_path)
    assert ("lazy_fetch", 3000, 1, (GRID, PORO, VELOCITY)) in session.journal
    assert ("publish_lazy_read", True) in session.journal
    # nothing waits any more: a node opened asks nothing
    session.journal.clear()
    call(session, "tree_node_open", session.grid_path)
    assert not [entry for entry in session.journal if entry[0] == "lazy_fetch"]


def test_the_background_read_waits_for_the_hands_and_stops_at_a_newer_load(session):
    connected(session)
    call(session, "etp_select", {"dataspace": VOLVE})
    session.plugin.waiting = 2000
    session.hands.off = False
    session.journal.clear()
    call(session, "lazy_read_all")
    turns(session, 5)
    assert not [entry for entry in session.journal if entry[0] == "lazy_fetch"]
    assert ("sleep", 0.3) in session.journal
    session.hands.off = True
    turns(session, 3)
    assert [entry for entry in session.journal if entry[0] == "lazy_fetch"][:1] == [("lazy_fetch", 40, 1, ())]
    # a newer load takes the loop over: the read of the older one stops
    call(session, "etp_select", {"dataspace": DROGON})
    turns(session, 10)
    assert ("publish_lazy_read", True) not in session.journal
    assert session.plugin.waiting > 0
    call(session, "lazy_read_all")
    turns(session, 60)
    assert session.plugin.waiting == 0 and ("publish_lazy_read", True) in session.journal
    # all read: nothing more is asked
    session.journal.clear()
    call(session, "lazy_read_all")
    turns(session, 3)
    assert not [entry for entry in session.journal if entry[0] == "lazy_fetch"]
