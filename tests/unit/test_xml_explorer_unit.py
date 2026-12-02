"""The XML explorer's server side (units/xml_explorer) over a fake session:
its calls keep their names; an object opens as a new tab of the one explorer
panel; a row of the tree opens its object, or the grid of its folder and says
so, and nothing active opens a panel that says so; a reference followed walks
the tab's stack and back; the tabs are selected, closed and duplicated; the
panel's own find and its pick; the Graph reading's relationships merged per
repository, a time series marked, and the raw XML beside the graph; a plugin
build without the query channel, a view manager missing or refusing."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.engine import repo_query
from fesviz.units.xml_explorer import XmlExplorer
from tests.unit.test_colormap_unit import Controller, Journal, State
from tests.unit.test_globe_unit import Tree

GRID = "11111111-1111-1111-1111-111111111111"
PORO = "22222222-2222-2222-2222-222222222222"
CRS = "33333333-3333-3333-3333-333333333333"
STEPS = ["44444444-4444-4444-4444-44444444444" + str(index) for index in range(3)]
SERIES = "55555555-5555-5555-5555-555555555555"
GRID_PATH = f"/data/_gridfolder_{GRID}/_{GRID}"
PROPS_PATH = f"/data/_gridfolder_{GRID}/_propsfolder_{GRID}"
NODES = {f"/data/_gridfolder_{GRID}": ("GridContainer", "Grid"), GRID_PATH: ("IjkGrid", "SolidColor"),
         PROPS_PATH: ("PropertiesFolder", "properties"), f"{PROPS_PATH}/_{PORO}": ("ContinuousProperty", "PORO"),
         f"{PROPS_PATH}/_{SERIES}TimeSeries_SOIL": ("TimeSeries", "SOIL"), "/data/_nothing": ("Folder", "Nothing")}


class ExplorerTree(Tree):
    """The data tree, a node's label and representation title its title."""

    def find_rep_title(self, node_id):
        return self.find_title(node_id) if self.find_type(node_id) != "PropertiesFolder" else ""

    def find_label(self, node_id):
        return self.find_title(node_id)


class Repository:
    """The reader's repository as the explorer asks it (engine/repo_query
    patched to read it): the XML of its objects, their relationships, its
    index; `channel` False for a plugin build without the query channel."""

    def __init__(self, journal):
        self.journal, self.assembly_tag, self.channel, self.relations_ok = journal, 1, True, True
        self.xml = {GRID: f"<IjkGrid uuid='{GRID}'><Crs>{CRS}</Crs></IjkGrid>", PORO: f"<Prop uuid='{PORO}'/>",
                    CRS: f"<Crs uuid='{CRS}'/>", SERIES: f"<TimeSeries uuid='{SERIES}'/>"}
        self.xml.update({uuid: f"<Prop><TimeIndex><Index>{step}</Index></TimeIndex></Prop>"
                         for step, uuid in enumerate(STEPS)})
        self.relations = {GRID: {"target": [{"uuid": CRS, "type": "LocalDepth3dCrs", "title": "crs"}],
                                 "source": [{"uuid": uuid, "type": "ContinuousProperty", "title": "SOIL"}
                                            for uuid in STEPS]}}
        self.index = [{"uuid": GRID, "title": "Grid", "type": "IjkGridRepresentation"},
                      {"uuid": PORO, "title": "PORO", "type": "ContinuousProperty", "partial": True}]

    def ask(self, *entry):
        self.journal.note("repository", *entry)
        if not self.channel:
            raise repo_query.ChannelMissing("no query channel")


def _object_xml(source, uuids, cache_tag=None):
    source.ask("object_xml", uuids, cache_tag)
    if isinstance(uuids, list):
        return [source.xml.get(uuid, "") for uuid in uuids]
    if uuids == "unreadable":
        raise OSError("the store hung up")
    return source.xml.get(uuids, "")


def _object_relations(source, uuid, cache_tag=None):
    source.ask("object_relations", uuid, cache_tag)
    if uuid == "unreadable":
        raise OSError("the store hung up")
    return {side: [dict(item) for item in items] for side, items in source.relations.get(uuid, {}).items()}


def _has_relations(source):
    if source.relations_ok is None:
        raise RuntimeError("no proxy")
    return source.relations_ok


def _object_index(source):
    source.ask("object_index")
    if source.index is None:
        raise OSError("the store hung up")
    return list(source.index)


class Views:
    """The view manager: the one explorer panel, opened on demand."""

    def __init__(self, journal):
        self.journal, self.refuse = journal, False

    def add_view(self, kind=None):
        self.journal.note("add_view", kind)
        if self.refuse:
            raise RuntimeError("no room")
        return "xml_1"


def _session(monkeypatch, views=True):
    """The explorer of a session whose reader holds GRID, PORO, CRS and
    three steps of SOIL; view_1 is a 3D view."""
    journal = Journal()
    repository = Repository(journal)
    monkeypatch.setattr(repo_query, "object_xml", _object_xml)
    monkeypatch.setattr(repo_query, "object_relations", _object_relations)
    monkeypatch.setattr(repo_query, "has_relations", _has_relations)
    monkeypatch.setattr(repo_query, "object_index", _object_index)
    monkeypatch.setattr(repo_query, "tag", lambda source: source.assembly_tag)
    manager = Views(journal)
    state = State(journal, ui_xml_relations_ok=False)
    core = SimpleNamespace(state=state, controller=Controller(), ctx=SimpleNamespace(), tree=ExplorerTree(NODES),
                           lifecycle=Lifecycle(), multi_view=lambda: manager if views else None,
                           active_data_source=SimpleNamespace(get_source=lambda: repository))
    unit = XmlExplorer(core)
    journal.clear()
    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=state, journal=journal,
                           repository=repository, views=manager)


def _panel(session):
    """(tabs as (title, [uuid of each stack entry]), active, note, xml) of the explorer panel."""
    state = session.state
    tabs = [(tab["title"], [entry["uuid"] for entry in tab["stack"]]) for tab in state["xml_tabs__xml_1"] or []]
    return tabs, state["xml_tab__xml_1"], state["xml_note__xml_1"], state["xml_xml__xml_1"]


def test_the_explorer_s_calls_keep_their_names_and_nothing_is_shown_as_it_is_made(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(vars(session.call)) == ["xml_back", "xml_close_tab", "xml_follow", "xml_new_tab", "xml_open",
                                          "xml_open_active", "xml_pick", "xml_raw", "xml_relations",
                                          "xml_search", "xml_select_tab"]
    assert not any(session.core.lifecycle.subscribers(event) for event in EVENTS) and session.state.watched == []
    assert session.state.ui_xml_relations_ok is False and session.journal == []


def test_an_object_opens_as_a_new_tab_of_the_one_panel(monkeypatch):
    session = _session(monkeypatch)
    session.call.xml_open(f" {GRID} ", "Grid")
    session.call.xml_open(CRS, "")
    assert _panel(session) == ([("Grid", [GRID]), (CRS[:8], [CRS])], 1, "", session.repository.xml[CRS])
    assert session.state.ui_xml_relations_ok is True and len([e for e in session.journal if e[0] == "add_view"]) == 2
    session.journal.clear()
    session.call.xml_open("  ", "nothing")
    assert session.journal == []


def test_a_row_opens_its_object_or_the_grid_of_its_folder_and_says_so(monkeypatch):
    session = _session(monkeypatch)
    session.unit.open_from_path(PROPS_PATH)
    assert _panel(session) == ([("Grid", [GRID])], 0, "", session.repository.xml[GRID]), "named by its grid"
    session.unit.open_from_path(f"{PROPS_PATH}/_{SERIES}TimeSeries_SOIL")
    tabs, active, note, xml = _panel(session)
    assert (tabs[-1], active, xml) == (("SOIL", [SERIES]), 1, session.repository.xml[SERIES])
    assert note.startswith("SOIL is a time series of one property"), "another object than the row: said above it"
    session.unit.open_from_path("/data/_nothing")
    tabs, active, note, xml = _panel(session)
    assert (len(tabs), active, xml) == (2, 1, session.repository.xml[SERIES]) and note.startswith(
        "Nothing is not a RESQML object of its own"), "a row with no object says so"
    session.unit.open_from_path("")
    assert _panel(session)[2] == ("Nothing is active in this view: click a row of the tree, or right-click an"
                                  " object, and explore from there.")


def test_the_attributes_card_explores_the_active_node_of_its_view(monkeypatch):
    session = _session(monkeypatch)
    session.state.active_path__view_1 = GRID_PATH
    session.call.xml_open_active("view_1")
    assert _panel(session)[:3] == ([("SolidColor", [GRID])], 0, "")
    session.call.xml_open_active(None)
    assert _panel(session)[2].startswith("Nothing is active in this view")


def test_a_reference_followed_walks_the_tab_s_stack_and_back(monkeypatch):
    session = _session(monkeypatch)
    session.call.xml_open(GRID, "Grid")
    session.call.xml_follow({"uuid": CRS, "title": "crs"}, "xml_1")
    assert _panel(session) == ([("crs", [GRID, CRS])], 0, "", session.repository.xml[CRS])
    session.call.xml_follow({"uuid": "elsewhere"}, "xml_1")
    assert _panel(session) == ([("crs", [GRID, CRS])], 0, "This object is not in the loaded data — the reference"
                                                           " points outside it.", "")
    session.call.xml_back(1, "xml_1")
    assert _panel(session) == ([("Grid", [GRID])], 0, "", session.repository.xml[GRID])
    session.call.xml_back(9, "xml_1")
    session.call.xml_follow({"uuid": ""}, "xml_1")
    assert _panel(session)[0] == [("Grid", [GRID])]


def test_the_tabs_are_selected_closed_and_duplicated(monkeypatch):
    session = _session(monkeypatch)
    session.call.xml_open(GRID, "Grid")
    session.call.xml_new_tab("xml_1")
    session.call.xml_follow({"uuid": CRS, "title": "crs"}, "xml_1")
    assert _panel(session)[:2] == ([("Grid", [GRID]), ("crs", [GRID, CRS])], 1)
    session.call.xml_select_tab(7, "xml_1")
    assert _panel(session)[1] == 1, "kept within the tabs"
    session.call.xml_select_tab(None, "xml_1")
    assert _panel(session)[1:] == (0, "", session.repository.xml[GRID])
    session.call.xml_close_tab(0, "xml_1")
    assert _panel(session)[:2] == ([("crs", [GRID, CRS])], 0)
    session.call.xml_close_tab(0, "xml_1")
    assert _panel(session)[:2] == ([("crs", [GRID, CRS])], 0), "the last tab stays"


def test_the_panel_s_find_lists_objects_and_a_pick_opens_one_in_this_panel(monkeypatch):
    session = _session(monkeypatch)
    session.call.xml_search(" po ", "xml_1")
    assert session.state.xml_hits__xml_1 == {"query": "po", "total": 1, "note": "", "hits": [
        {"uuid": PORO, "title": "PORO", "type": "ContinuousProperty", "partial": True}]}
    session.call.xml_pick({"uuid": PORO, "title": "PORO"}, "xml_1")
    assert _panel(session)[:2] == ([("PORO", [PORO])], 0)
    assert session.state.xml_hits__xml_1 == {"query": "", "hits": [], "total": 0, "note": ""}
    session.repository.index = []
    session.call.xml_search("grid", "xml_1")
    assert session.state.xml_hits__xml_1["note"] == ("Nothing to find: no file is loaded, or this FESPP build does"
                                                     " not list its objects (rebuild the plugin).")
    session.repository.index = None
    session.call.xml_search("grid", "xml_1")
    assert session.state.xml_hits__xml_1["note"] == "The repository could not be listed: the store hung up"
    session.call.xml_search("", "xml_1")
    assert session.state.xml_hits__xml_1 == {"query": "", "hits": [], "total": 0, "note": ""}


def test_the_graph_reading_merges_relations_per_repository_and_marks_a_series(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.call.xml_relations(GRID, "xml_1")
    have = session.state.xml_relations__xml_1
    assert have["__tag"] == 1 and have[GRID]["target"] == [{"uuid": CRS, "type": "LocalDepth3dCrs", "title": "crs"}]
    assert [(item["uuid"], item.get("ts")) for item in have[GRID]["source"]] == list(zip(STEPS, (0, 1, 2)))
    assert "3 repeated properties (source), 3 with a time step or a realization" in capsys.readouterr().out
    asked = len([entry for entry in session.journal if entry[1:2] == ("object_relations",)])
    session.call.xml_relations(GRID, "xml_1")
    assert len([entry for entry in session.journal if entry[1:2] == ("object_relations",)]) == asked
    session.repository.assembly_tag = 2
    session.call.xml_relations(CRS, "xml_1")
    assert set(session.state.xml_relations__xml_1) == {"__tag", CRS}, "another repository, another map"
    session.call.xml_relations("unreadable", "xml_1")
    assert session.state.xml_note__xml_1 == "The relationships of this object could not be read (the store hung up)."


def test_a_raw_xml_is_shown_pinned_and_closed_beside_the_graph(monkeypatch):
    session = _session(monkeypatch)
    session.call.xml_raw({"uuid": GRID, "title": "Grid", "type": "IjkGrid"}, "xml_1")
    session.call.xml_raw({"uuid": GRID}, "xml_1")
    raws = session.state.xml_raws__xml_1
    assert raws == [{"uuid": GRID, "title": "Grid", "type": "IjkGrid", "xml": session.repository.xml[GRID],
                     "pinned": False}]
    session.call.xml_raw({"uuid": GRID, "action": "pin"}, "xml_1")
    session.call.xml_raw({"uuid": CRS}, "xml_1")
    assert [(raw["uuid"], raw["pinned"]) for raw in session.state.xml_raws__xml_1] == [(GRID, True), (CRS, False)]
    session.call.xml_raw({"uuid": PORO}, "xml_1")
    assert [raw["uuid"] for raw in session.state.xml_raws__xml_1] == [GRID, PORO], "the unpinned one replaced"
    session.call.xml_raw({"uuid": GRID, "action": "close"}, "xml_1")
    assert [raw["uuid"] for raw in session.state.xml_raws__xml_1] == [PORO]
    session.call.xml_raw({"uuid": "unreadable"}, "xml_1")
    assert session.state.xml_note__xml_1 == "The XML of this object could not be read (the store hung up)."


def test_a_build_without_the_query_channel_says_so(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.repository.relations_ok = None
    session.repository.channel = False
    session.call.xml_open(GRID, "Grid")
    assert session.state.ui_xml_relations_ok is False and "[fespp] xml relations probe: no proxy" in (
        capsys.readouterr().out)
    assert _panel(session)[2:] == ("This FESPP build has no query channel — rebuild the plugin to browse objects.",
                                   "")
    session.call.xml_relations(GRID, "xml_1")
    assert session.state.xml_note__xml_1 == ("This FESPP build has no query channel — rebuild the plugin to walk"
                                             " the object graph.")
    session.call.xml_search("grid", "xml_1")
    assert session.state.xml_hits__xml_1["note"] == ("This FESPP build has no query channel — rebuild the plugin"
                                                     " to find objects here.")


def test_no_view_manager_or_a_panel_refused_opens_nothing(monkeypatch, capsys):
    session = _session(monkeypatch, views=False)
    session.call.xml_open(GRID, "Grid")
    session.unit.open_from_path("")
    assert session.journal == []
    session = _session(monkeypatch)
    session.views.refuse = True
    session.call.xml_open(GRID, "Grid")
    session.unit.open_from_path("/data/_nothing")
    assert capsys.readouterr().out.count("[fespp] open xml explorer error: no room") == 2
    assert [entry[0] for entry in session.journal] == ["add_view", "add_view"]
