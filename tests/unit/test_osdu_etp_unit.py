"""The OSDU tab's connection (units/osdu_etp) over a fake session: its call
and its keys keep their names; a connection says its steps, keeps its
credentials and lists the dataspaces; a connection not asked or refused
says why; a closed store says why nothing more is read; a lost session is
reopened when the plugin rebinds what was read and the token holds, and
said otherwise; the token's end is warned before and said after; a watcher
of an older connection stops.

The fakes of the session (the state, the connector, the plugin, the loop
and the clock the units read) serve units/osdu_explorer's tests too."""
import asyncio
import base64
import copy
import inspect
import json
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.views import camera
from fesviz.engine import etp_debug, repo_query, vtk_log
from fesviz.units import osdu_etp as osdu_etp_module
from fesviz.units.osdu_etp import OsduEtp
from tests.unit.test_colormap_unit import Journal

#: the fake clock's start, seconds since the epoch
NOW = 1_000_000.0
URL = "wss://osdu.example/api/reservoir-ddms-etp/v2/"
VOLVE, DROGON = "eml:///dataspace('demo/Volve')", "eml:///dataspace('demo/Drogon')"


def make_etp(core, *, list_dataspaces, say):
    """The unit under test as boot makes it."""
    return OsduEtp(core, list_dataspaces=list_dataspaces, say=say)


#: the modules whose waits, clock, VTK capture and ETP trace the session fakes
MODULES = (osdu_etp_module,)


def bearer(seconds_left):
    """A JWT whose `exp` claim is `seconds_left` after the fake clock's start."""
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    return f"{part({'alg': 'none'})}.{part({'exp': int(NOW + seconds_left)})}.signature"


class State:
    """A trame state: names read and written as attributes or items, a name
    never written reads None (as trame's); every write and flush noted."""

    def __init__(self, journal, **values):
        object.__setattr__(self, "_values", values)
        object.__setattr__(self, "_journal", journal)
        object.__setattr__(self, "watched", [])

    def __getattr__(self, name):
        return self._values.get(name)

    def __setattr__(self, name, value):
        self[name] = value

    def __getitem__(self, name):
        return self._values.get(name)

    def __setitem__(self, name, value):
        self._values[name] = value
        self._journal.note("state", name, copy.deepcopy(value))

    def flush(self):
        self._journal.note("flush")

    def change(self, *keys):
        def bind(function):
            self.watched.append((keys, function))
            return function
        return bind


class Controller:
    """A trame controller: `set(name)` binds a function, read back as an
    attribute; a name nothing bound is noted when called."""

    def __init__(self, journal):
        object.__setattr__(self, "_journal", journal)

    def set(self, name):
        def bind(function):
            object.__setattr__(self, name, function)
            return function
        return bind

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kwargs: self._journal.note("controller", name, args)


class Clock:
    """The units' `time`: the wall clock and the monotonic one, moved only
    by the waits."""

    gmtime = staticmethod(time.gmtime)
    strftime = staticmethod(time.strftime)

    def __init__(self):
        self.now = NOW

    def time(self):
        return self.now

    def monotonic(self):
        return self.now


class Loop:
    """The units' `asyncio`: a wait is noted, moves the clock and is one turn
    of the loop; a call for a thread runs at once, one turn later; the rest
    is the real asyncio's."""

    Semaphore = asyncio.Semaphore
    gather = staticmethod(asyncio.gather)
    ensure_future = staticmethod(asyncio.ensure_future)

    def __init__(self, journal, clock):
        self.journal, self.clock = journal, clock

    async def sleep(self, delay):
        self.journal.note("sleep", delay)
        self.clock.now += delay
        await asyncio.sleep(0)

    async def to_thread(self, function, *args):
        result = function(*args)
        await asyncio.sleep(0)
        return result


class Messages:
    """What the reader says while a block runs (engine/vtk_log
    capture_vtk_messages): the lines a call queued, kept in the state's
    `vtk_log_messages` as the real one does."""

    def __init__(self):
        self.queued = []

    def say(self, *texts, level="warn"):
        self.queued.extend({"text": text, "level": level} for text in texts)

    @contextmanager
    def capture(self, state, max_messages=500):
        captured = []
        try:
            yield captured
        finally:
            captured.extend(self.queued)
            self.queued = []
            if captured:
                state.vtk_log_messages = (list(state.vtk_log_messages or []) + captured)[-max_messages:]


class Plugin:
    """The FESPP plugin as engine/repo_query asks it (patched to read this):
    whether it rebinds what was read (`rebinds`, an exception for a probe
    that fails), the inventory of a dataspace's properties, the objects a
    lazy load left on the store (`waiting`)."""

    def __init__(self, journal):
        self.journal = journal
        self.source = SimpleNamespace(name="the ETP source")
        self.rebinds = True
        self.inventory = ["#info|fetched=3|from_cache=0|seconds=0.4",
                          f"{VOLVE}/p1|resqml20.obj_ContinuousProperty|p1|porosity|PORO",
                          f"{VOLVE}/p2|resqml20.obj_ContinuousProperty|p2|permeability|PERMX",
                          f"{VOLVE}/p3|resqml20.obj_DiscreteProperty|p3||FACIES"]
        self.inventory_raises = None
        self.lazy = True
        self.waiting = 0
        self.fetch_raises = None

    def has_inventory(self, source):
        self.journal.note("has_inventory")
        if isinstance(self.rebinds, Exception):
            raise self.rebinds
        return self.rebinds

    def inventory_lines(self, source, uri, types, tag):
        self.journal.note("inventory_lines", uri, tag)
        if self.inventory_raises:
            raise self.inventory_raises
        return list(self.inventory)

    def has_lazy_fetch(self, source):
        self.journal.note("has_lazy_fetch")
        return self.lazy

    def lazy_fetch(self, source, max_objects=200, nonce=0, uuids=None):
        self.journal.note("lazy_fetch", max_objects, nonce, tuple(uuids or ()))
        if self.fetch_raises:
            raise self.fetch_raises
        fetched = min(len(uuids) if uuids else max_objects, self.waiting)
        self.waiting -= fetched
        return self.waiting, fetched, 0.1

    def install(self, monkeypatch):
        for name in ("has_inventory", "inventory_lines", "has_lazy_fetch", "lazy_fetch"):
            monkeypatch.setattr(repo_query, name, getattr(self, name))


class Connector:
    """The store's connector (engine/sources/etp_connector): connects when
    `accepts`, lists `dataspaces`, loads a dataspace as `loads` scripts it —
    [(delivered, FESPP's words), ...], one per attempt, delivered and silent
    past the script; every call noted."""

    def __init__(self, journal, messages, source):
        self.journal, self.messages, self.source = journal, messages, source
        self.is_connected = False
        self.accepts = True
        self.raises = None
        self.disconnect_raises = None
        self.dataspaces = [VOLVE, DROGON]
        self.loads = {}

    async def connect(self, **request):
        self.journal.note("connect", request["etp_url"], request["data_partition"], request["token_type"])
        await asyncio.sleep(0)
        if self.raises:
            raise self.raises
        self.is_connected = bool(self.accepts)
        return self.is_connected

    async def get_dataspaces(self):
        self.journal.note("get_dataspaces")
        return list(self.dataspaces)

    async def set_dataspace(self, dataspace):
        self.journal.note("set_dataspace", dataspace)
        await asyncio.sleep(0)
        script = self.loads.get(dataspace) or []
        delivered, words = script.pop(0) if script else (True, ())
        self.messages.say(*words)
        return delivered

    def disconnect(self):
        self.journal.note("disconnect")
        if self.disconnect_raises:
            raise self.disconnect_raises
        self.is_connected = False

    def get_source(self):
        return self.source


class Views:
    """The view manager: the kinds of panel open."""

    def __init__(self):
        self.kinds = ["render"]

    def panel_ids_of_kind(self, kind):
        return [f"{kind}_1"] if kind in self.kinds else []


def open_session(monkeypatch, modules=None, tree=None, **seed):
    """A session as the units see it, everything they touch faked and
    noted in one journal: the state seeded as boot seeds it, the loop and
    the clock of `modules` (MODULES by default), the plugin, the store."""
    journal = Journal()
    clock = Clock()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    messages = Messages()
    plugin = Plugin(journal)
    plugin.install(monkeypatch)
    connector = Connector(journal, messages, plugin.source)
    fake_loop = Loop(journal, clock)
    for module in modules or MODULES:
        monkeypatch.setattr(module, "asyncio", fake_loop)
        monkeypatch.setattr(module, "time", clock)
        if hasattr(module, "capture_vtk_messages"):
            monkeypatch.setattr(module, "capture_vtk_messages", messages.capture)
        if hasattr(module, "etp_debug"):
            monkeypatch.setattr(module, "etp_debug", lambda text: journal.note("etp_debug", text))
    monkeypatch.setattr(etp_debug, "etp_debug", lambda text: journal.note("etp_debug", text))
    hands = SimpleNamespace(off=True)
    monkeypatch.setattr(camera, "ACTIVITY", SimpleNamespace(quiet=lambda: hands.off))
    monkeypatch.setitem(vtk_log.ETP_LOST, "count", 0)
    monkeypatch.setitem(vtk_log.ETP_LOST, "line", "")
    values = dict(etp_connected=False, etp_connecting=False, etp_step="", etp_dataspaces=[], etp_status="",
                  ui_etp_endpoint={}, ui_etp_loaded_dataspaces=[], vtk_log_messages=[], ui_load_progress={},
                  ui_loading=False)
    values.update(seed)
    state = State(journal, **values)
    views = Views()
    core = SimpleNamespace(state=state, controller=Controller(journal), ctx=SimpleNamespace(), tree=tree,
                           lifecycle=Lifecycle(), multi_view=lambda: views, etp_connector=connector)
    return SimpleNamespace(journal=journal, clock=clock, loop=loop, messages=messages, plugin=plugin,
                           connector=connector, state=state, core=core, views=views, hands=hands)


def call(session, name, *args):
    """What the widget's call `name` does, run on the session's loop to its end."""
    async def gesture():
        result = getattr(session.core.controller, name)(*args)
        return (await result) if inspect.isawaitable(result) else result
    return session.loop.run_until_complete(gesture())


def run(session, awaitable):
    """`awaitable` run on the session's loop to its end."""
    return session.loop.run_until_complete(awaitable)


def turns(session, count=20):
    """`count` turns of the session's loop: what runs in the background goes on."""
    for _turn in range(count):
        session.loop.run_until_complete(asyncio.sleep(0))


def close(session):
    """Every task still running cancelled, the loop closed."""
    pending = [task for task in asyncio.all_tasks(session.loop) if not task.done()]
    for task in pending:
        task.cancel()
    if pending:
        session.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
    session.loop.close()
    asyncio.set_event_loop(None)


def lose_session():
    """fetpapi's words that the ETP session is gone (engine/vtk_log)."""
    vtk_log.ETP_LOST["count"] += 1
    vtk_log.ETP_LOST["line"] = "Session has been disconnected, trying to reconnect... 1/10"


def writes(session, key):
    """The values `key` was given, in order."""
    return [entry[2] for entry in session.journal if entry[:2] == ("state", key)]


@pytest.fixture
def session(monkeypatch):
    """The OSDU tab's connection in a session, the explorer's list faked."""
    world = open_session(monkeypatch)

    async def list_dataspaces():
        world.journal.note("list_dataspaces", list(world.state.etp_dataspaces or []))

    world.unit = make_etp(world.core, list_dataspaces=list_dataspaces,
                          say=lambda text: world.journal.note("say", text))
    world.journal.clear()
    yield world
    close(world)


def connect(session, token=None, **payload):
    """The Connect button with `token` (an hour left by default)."""
    form = {"url": URL, "partition": "opendes", "token": token or bearer(3600)}
    form.update(payload)
    call(session, "etp_connect", form)


def test_its_call_its_keys_and_its_hook_keep_their_names(session):
    assert OsduEtp.controllers == ("etp_connect",)
    assert callable(session.core.controller.etp_connect)
    assert set(OsduEtp.owned_keys) == {"etp_connected", "etp_connecting", "etp_step", "etp_dataspaces",
                                      "etp_status"}
    assert session.core.ctx.store_closed() == ("Disconnected from the OSDU server: what is shown stays;"
                                                " connect again from the Import dialog to read more.")
    bound = osdu_etp_module.widget_bindings(session.core.controller)
    assert bound["etp_step"] == ("etp_step", "") and bound["etp_select"][1] == "[$event]"
    # the unit sets its keys as it is made
    journal = Journal()
    bare = SimpleNamespace(state=State(journal), controller=Controller(journal), ctx=SimpleNamespace(), tree=None,
                           lifecycle=Lifecycle(), multi_view=lambda: None, etp_connector=session.connector)
    make_etp(bare, list_dataspaces=None, say=None)
    assert {key: bare.state[key] for key in OsduEtp.owned_keys} == {
        "etp_connected": False, "etp_connecting": False, "etp_step": "", "etp_dataspaces": [], "etp_status": ""}


def test_a_connection_says_its_steps_keeps_its_credentials_and_lists_the_dataspaces(session):
    connect(session)
    assert writes(session, "etp_connecting") == [True, False]
    assert writes(session, "etp_step") == ["Requesting new ETP session", "Reading the dataspace list", ""]
    assert writes(session, "etp_status")[0] == f"Connecting to {URL} …"
    # (the step's turn of the loop took 0.05 s of the hour)
    assert writes(session, "etp_status")[-1] == "Connected — 2 dataspace(s) · token valid for 59 min"
    assert writes(session, "etp_dataspaces") == [[VOLVE, DROGON]]
    assert writes(session, "ui_etp_endpoint") == [{"url": URL, "partition": "opendes"}]
    assert ("list_dataspaces", [VOLVE, DROGON]) in session.journal
    assert ("connect", URL, "opendes", "Bearer") in session.journal
    unit = session.unit
    assert unit.credentials["url"] == URL and unit.credentials["expiry"] == NOW + 3600
    assert unit.connection == {"gen": 1, "lost_mark": 0, "lost_said": False}
    # the step reaches the browser before the plugin holds the loop
    first_connect = session.journal.index(("connect", URL, "opendes", "Bearer"))
    assert ("flush",) in session.journal[:first_connect] and ("sleep", 0.05) in session.journal[:first_connect]
    assert session.core.ctx.store_closed() == ""


def test_nothing_is_asked_without_a_url_or_a_token(session):
    call(session, "etp_connect", {"url": URL, "token": " "})
    call(session, "etp_connect", {"url": "", "token": "abc"})
    call(session, "etp_connect", {"url": URL, "auth": "basic", "user": "ana"})
    call(session, "etp_connect", None)
    assert list(session.journal) == []


def test_a_refused_connection_says_what_to_check(session):
    session.connector.accepts = False
    connect(session)
    assert writes(session, "etp_status")[-1] == ("Connection failed (timeout or refused) — check URL,"
                                                  " data partition and token.")
    assert writes(session, "etp_step")[-1] == "" and writes(session, "etp_connected") == [False]
    connect(session, auth="basic", user="ana", password="secret")
    assert writes(session, "etp_status")[-1].endswith("user and password.")
    assert session.unit.credentials == {} and not [e for e in session.journal if e[0] == "list_dataspaces"]
    # a connector that raises is a refusal too
    session.connector.raises = RuntimeError("TLS handshake failed")
    connect(session)
    assert writes(session, "etp_connected")[-1] is False
    assert session.unit.connection["gen"] == 0


def test_a_closed_store_says_why_nothing_more_is_read(session):
    connect(session)
    store_closed = session.core.ctx.store_closed
    assert store_closed() == ""
    lose_session()
    assert store_closed() == ("The connection to the OSDU server was lost. What is shown stays; connect"
                              " again from the Import dialog (a fresh token if the old one expired): what"
                              " was read is kept and reads on.")
    session.plugin.rebinds = False
    assert store_closed().endswith("reload the page and resume from the Session button, which keeps the last state.")
    session.plugin.rebinds = RuntimeError("no proxy")
    assert session.unit.plugin_rebinds() is False
    session.clock.now = NOW + 3600
    assert session.unit.token_expired()
    assert store_closed().startswith("The OSDU token has expired")


def test_a_lost_session_is_reopened_when_the_plugin_rebinds_and_the_token_holds(session):
    connect(session)
    session.journal.clear()
    lose_session()
    turns(session, 6)
    assert writes(session, "etp_status") == [
        "The connection to the server was lost: reconnecting …",
        "Reconnected to the server (it had closed the session); what was read is kept."]
    assert ("say", "The OSDU server had closed the session: reconnected, what was read is kept.") in session.journal
    assert [entry[0] for entry in session.journal if entry[0] in ("disconnect", "connect")] == ["disconnect", "connect"]
    assert session.unit.connection == {"gen": 2, "lost_mark": 1, "lost_said": False}
    assert session.core.ctx.store_closed() == ""


def test_a_lost_session_that_cannot_be_reopened_says_what_next(session):
    connect(session)
    session.journal.clear()
    session.connector.accepts = False
    lose_session()
    turns(session, 6)
    assert writes(session, "etp_status")[-1] == (
        "The connection to the server was lost and could not be reopened. What is shown stays; connect again"
        " from the Import dialog (a fresh token if the old one expired): what was read is kept and reads on.")
    assert [entry for entry in session.journal if entry[0] == "say"] == [
        ("say", "The connection to the OSDU server was lost and could not be reopened. What is shown stays;"
                " connect again from the Import dialog (a fresh token if the old one expired): what was read is"
                " kept and reads on.")]
    assert session.unit.connection["gen"] == 1 and not session.connector.is_connected


def test_a_lost_session_on_an_old_plugin_is_said_once_and_not_reopened(session):
    connect(session)
    session.plugin.rebinds = False
    session.journal.clear()
    lose_session()
    turns(session, 12)
    assert writes(session, "etp_status") == [
        "The connection to the server was lost. What is shown stays; to read more, reload the page and resume"
        " from the Session button, which keeps the last state."]
    assert len([entry for entry in session.journal if entry[0] == "say"]) == 1
    assert not [entry for entry in session.journal if entry[0] in ("connect", "disconnect")]
    assert session.unit.connection["lost_said"] is True


def test_the_token_s_end_is_warned_five_minutes_before_and_said_when_past(session):
    connect(session, token=bearer(310))
    turns(session, 200)
    said = [entry[1] for entry in session.journal if entry[0] == "say"]
    assert said == ["The OSDU token expires in 4 min: connect again with a fresh one to keep reading from the server.",
                    "The OSDU token has expired: nothing more can be read from the server. Connect again with a"
                    " fresh token."]
    assert writes(session, "etp_status")[-1] == ("The token has expired: connect again with a fresh one to keep"
                                                  " reading from the server.")
    assert not [task for task in asyncio.all_tasks(session.loop) if not task.done()]


def test_a_watch_of_an_older_connection_stops_saying_nothing(session):
    connect(session)
    generation = session.unit.connection["gen"]
    session.unit.connection["gen"] += 1
    session.journal.clear()
    run(session, session.unit.watch_session(generation, NOW + 10))
    assert list(session.journal) == []
    session.connector.is_connected = False
    run(session, session.unit.watch_session(session.unit.connection["gen"], NOW + 10))
    assert list(session.journal) == []
