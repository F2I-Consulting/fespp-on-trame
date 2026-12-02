"""The session's documents and native routes (units/session_api) over a fake
session: its calls, the page's triggers and its key keep their names; a
document is applied through the Session door, a refused one said in the
door's report; the session is one document; the page's query opens what it
names, a refused query and a fetched state that cannot be read said in red;
a state is fetched over http(s) only, under a size; the objects a session
reads, shows and lets go, its catalogue and its sources (the HTTP side:
tests/unit/test_session_native.py); the page's mount and the host page's
plugin."""
import json
import sys
import types
from types import SimpleNamespace

import pytest

from fesviz.engine.tree import Tree
from fesviz.units import session_api as session_api_module
from fesviz.units.session_api import SessionApi
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.fake_session import Journal, Views, core_of

U1 = "0eb751ef-219b-4e1f-8e4e-06187f16e61a"
U2 = "5af3641f-5a55-43a9-bb31-d7f81ab0ba70"
GONE = "11111111-2222-3333-4444-555555555555"

CALLS = ["session_apply_doc", "session_state", "session_open_from_url", "session_objects", "session_show",
         "session_remove", "session_catalogue", "session_sources", "session_load_file"]


def make_session_api(core, **lent):
    """The unit under test as boot makes it."""
    return SessionApi(core, **lent)


def _tree():
    """FESPP's tree: a grid drawn as its SolidColor leaf, in folders of its
    uuid, a property beside it: the tree and the paths of the leaf (A) and
    of the property (B)."""
    assembly = FakeDataAssembly()
    grid = assembly.add_node_with_attrs(f"_gridfolder_{U1}", 0, type="Grid2dRepresentation", title="Top")
    props = assembly.add_node_with_attrs(f"_propsfolder_{U1}", grid, type="PropertiesFolder", title="properties")
    leaf = assembly.add_node_with_attrs(f"_{U1}", props, type="Grid2dRepresentation", title="SolidColor")
    prop = assembly.add_node_with_attrs(f"_{U2}", props, type="ContinuousProperty", title="Depth")
    return Tree(assembly), assembly.GetNodePath(leaf), assembly.GetNodePath(prop)


class Host:
    """The application's session: its objects by uuid, its files, its
    store, a file read on demand, the session collected."""

    def __init__(self, journal, state, paths):
        self.journal, self.state, self.paths = journal, state, paths

    def path_by_uuid(self, uuid):
        return self.paths.get(uuid)

    def loaded_files(self):
        return list(self.state.ui_loaded_files or [])

    def etp_state(self):
        return {"connected": True, "loaded": ["eml:///dataspace('demo/Drogon')"]}

    def load_file(self, path):
        if path != "explorer/demo.epc":
            self.state.load_error = f"{path}: no such file on the server."
            return False
        self.state.ui_loaded_files = [{"name": "demo.epc", "size_mb": 0.1, "objects": 2, "failed": False}]
        return True

    def collect(self, citations=True):
        self.journal.note("collect", citations)
        return {"views": [{"id": "view_1"}]}


class SessionFileError(ValueError):
    """fesviz_session.format's refusal."""


def _document(parsed, partial=False):
    if not isinstance(parsed, dict) or "views" not in parsed and "sources" not in parsed:
        raise SessionFileError("not a FESVIZ session")
    return dict(parsed, partial=partial)


class Answer:
    """What `requests.get` answers: a body, or a status that fails."""

    def __init__(self, body, failed=None):
        self.raw = SimpleNamespace(read=lambda size: body[:size])
        self.failed = failed

    def raise_for_status(self):
        if self.failed:
            raise RuntimeError(self.failed)


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    session_format = types.ModuleType("fesviz_session.format")
    session_format.SCHEMA, session_format.SessionFileError, session_format.document = 1, SessionFileError, _document
    package = types.ModuleType("fesviz_session")
    package.format = session_format
    monkeypatch.setitem(sys.modules, "fesviz_session", package)
    monkeypatch.setitem(sys.modules, "fesviz_session.format", session_format)
    web = SimpleNamespace(answers={})
    requests = types.ModuleType("requests")
    requests.get = lambda url, timeout=None, stream=False: (journal.note("get", url, timeout, stream),
                                                            web.answers[url])[1]
    monkeypatch.setitem(sys.modules, "requests", requests)
    views = Views(journal, view_1="render", stats_1="compare", view_2="render")
    tree, leaf, prop = _tree()
    triggers = {}
    server = SimpleNamespace(trigger=lambda name: lambda function: triggers.setdefault(name, function))
    core = core_of(journal, views, tree=tree, server=server)
    host = Host(journal, core.state, {U1: leaf, U2: prop})
    door = SimpleNamespace(status_var="ui_session_status",
                           open_document=lambda document, name: journal.note("open_document", document, name))
    make_session_api(core, session_door=door, session_host=host)
    journal.clear()
    return SimpleNamespace(core=core, call=core.controller, state=core.state, journal=journal, views=views,
                           triggers=triggers, web=web, leaf=leaf, prop=prop)


def test_its_calls_the_page_s_triggers_and_its_key_keep_their_names(session):
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == sorted(CALLS)
    assert session.triggers == {"session_apply_doc": session.call.session_apply_doc,
                                "session_state": session.call.session_state}
    assert SessionApi.owned_keys == {"ui_session_state": {}} and session.state.ui_session_state == {}
    assert session.state.watched == [] and session.journal == []


def test_a_document_is_applied_through_the_door_its_text_or_its_dict(session):
    session.triggers["session_apply_doc"]('{"views": [{"kind": "render"}]}')
    session.call.session_apply_doc({"sources": {"files": []}})
    assert list(session.journal) == [
        ("open_document", {"views": [{"kind": "render"}], "partial": True}, "document"),
        ("open_document", {"sources": {"files": []}, "partial": True}, "document")]


@pytest.mark.parametrize("doc, error", [("{not json", "Expecting property name"), ({"a": 1}, "not a FESVIZ session"),
                                        (42, "not a FESVIZ session")])
def test_a_refused_document_is_said_in_the_door_s_report(session, capsys, doc, error):
    session.call.session_apply_doc(doc)
    report = session.state.ui_session_status
    assert (report["phase"], report["file"]) == ("error", "document") and error in report["error"]
    assert "session document refused" in capsys.readouterr().out
    assert not [entry for entry in session.journal if entry[0] == "open_document"]


def test_the_session_is_one_document(session):
    session.triggers["session_state"]()
    assert session.journal[0] == ("collect", False)
    assert session.state.ui_session_state == {"schema": 1, "views": [{"id": "view_1"}]}


def test_the_page_s_query_opens_what_it_names(session, monkeypatch):
    monkeypatch.setenv("FESPP_OPEN_DIR", "/deploy/data")
    session.call.session_open_from_url(f"?epc=demo/a.epc&uuid={U1}")
    assert session.journal[-1] == ("open_document", {
        "sources": {"files": [{"name": "a.epc", "path": "/deploy/data/demo/a.epc"}]},
        "session": {"selected_paths": [f"uuid:{U1}"]}, "views": [{"kind": "render", "eyes": [f"uuid:{U1}"]}],
        "partial": True}, "document")
    session.journal.clear()
    session.call.session_open_from_url("")
    session.call.session_open_from_url("?lang=fr")
    assert session.journal == []


def test_a_refused_query_is_said_in_red(session):
    session.call.session_open_from_url("?epc=../../etc/passwd")
    assert session.state.load_error.startswith("An EPC is named by its path under the open directory")
    session.call.session_open_from_url("?etp=wss://store")
    assert session.state.load_error == "An ETP store is opened with at least one dataspace (&dataspace=…)."


def test_a_state_is_fetched_over_http_only_under_its_size(session):
    url, big = "https://host/state.json", "https://host/big.json"
    session.web.answers[url] = Answer(json.dumps({"views": [{"kind": "render"}]}).encode("utf-8"))
    session.call.session_open_from_url(f"?state={url}")
    assert session.journal[0] == ("get", url, 10, True)
    assert session.journal[-1] == ("open_document", {"views": [{"kind": "render"}], "partial": True}, "document")
    session.call.session_open_from_url("?state=file:///etc/state.json")
    assert session.state.load_error == "A state document is fetched over http(s) only."
    session.web.answers[big] = Answer(b" " * (2 * 1024 * 1024 + 10))
    session.call.session_open_from_url(f"?state={big}")
    assert session.state.load_error == f"The state document could not be read from {big}: the document is over 2 MB"


def test_a_state_that_cannot_be_read_is_said_in_red(session):
    url = "http://host/gone.json"
    session.web.answers[url] = Answer(b"", failed="404 Not Found")
    session.call.session_open_from_url(f"?state={url}")
    assert session.state.load_error == f"The state document could not be read from {url}: 404 Not Found"
    assert not [entry for entry in session.journal if entry[0] == "open_document"]


def test_the_objects_a_session_reads_shows_and_lets_go(session):
    selected = []
    session.call.session_select = lambda paths, replace=False: (
        selected.append(list(paths)), setattr(session.state, "selected_paths", list(paths)))
    session.call.on_eye_changed = lambda view_id, eyes: session.journal.note("eyes", view_id, list(eyes))
    session.state.ui_loaded_rep_paths = [session.leaf]
    answer = session.call.session_show([U1, GONE])
    assert answer["view"] == "view_1" and answer["missing"] == [GONE] and selected == [[session.leaf]]
    assert answer["objects"] == [{"uuid": U1, "type": "Grid2dRepresentation", "title": "Top", "shown": True,
                                  "loaded": True}]
    assert session.journal[-1] == ("eyes", "view_1", [session.leaf])
    assert session.call.session_objects(view="view_2")["objects"][0]["shown"] is False
    answer = session.call.session_remove([U2])
    assert answer["missing"] == [U2] and answer["objects"][0]["uuid"] == U1
    assert session.call.session_remove()["objects"] == [] and session.state.visible_paths__view_1 == []


def test_the_catalogue_and_the_sources_are_the_session_s(session):
    catalogue = session.call.session_catalogue(kind="continuousproperty")
    assert [row["uuid"] for row in catalogue["objects"]] == [U2] and catalogue["view"] == "view_1"
    assert session.call.session_sources() == {"files": [], "etp": None}
    assert session.call.session_load_file("nowhere.epc") == "nowhere.epc: no such file on the server."
    assert session.call.session_load_file("explorer/demo.epc") is None and session.state.load_error == ""
    session.state.ui_etp_endpoint = {"url": "ws://h:9002/", "partition": "osdu"}
    session.state.etp_dataspaces = ["eml:///dataspace('demo/Drogon')", "eml:///dataspace('demo/Volve')"]
    assert session.call.session_sources() == {
        "files": [{"name": "demo.epc", "size_mb": 0.1, "failed": False}],
        "etp": {"url": "ws://h:9002/", "partition": "osdu", "connected": True,
                "dataspaces": ["eml:///dataspace('demo/Drogon')"], "available": session.state.etp_dataspaces}}


def test_the_page_s_mount_and_the_host_page_s_plugin(session, monkeypatch):
    done = []
    client = types.ModuleType("trame.widgets.client")
    client.ClientTriggers = lambda mounted=None: done.append(mounted)
    widgets = types.ModuleType("trame.widgets")
    widgets.client = client
    monkeypatch.setitem(sys.modules, "trame.widgets", widgets)
    monkeypatch.setitem(sys.modules, "trame.widgets.client", client)
    server = SimpleNamespace(controller=session.call, enable_module=lambda module: done.append(module))
    session_api_module.mount(server)
    assert done == [(session.call.session_open_from_url, "[window.location.search]")]
    embed = types.ModuleType("fesviz_embed")
    embed.module = SimpleNamespace(serve={"fesviz_embed": "serve"}, scripts=["fesviz_embed.umd.js"])
    monkeypatch.setitem(sys.modules, "fesviz_embed", embed)
    monkeypatch.setenv("FESPP_EMBED_ORIGINS", " https://a.example, ,https://b.example")
    assert session_api_module.enable_embed(server) == [embed.module]
    assert done[-1] == {"serve": {"fesviz_embed": "serve"}, "scripts": ["fesviz_embed.umd.js"],
                           "vue_use": [("fesviz_embed", {"origins": ["https://a.example", "https://b.example"]})]}
