"""What the cards and panels say about a tree node (units/node_words) over a
fake session: no controller, the tool cards' keys owned and nothing written
as it is made; a node is shown by its title, a geometry leaf by its grid; the
"Colored by" names the array painting the active node, a formula while its eye
is open, and is written only when it changes; a tool card names what it acts
on, the whole scene included, and its list the objects it can take, the
cards listing properties told; the Thresholds' arrays follow the active node;
a node carrying no values is refused in the tree's own words; a word goes to
the snackbar."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine import property_values
from fesviz.units.node_words import NodeWords
from tests.unit.test_colormap_unit import Journal, State

GRID = "/data/_gridfolder_1/_grid_1"
FOLDER = "/data/_gridfolder_1/_propsfolder_2"
GEOMETRY = FOLDER + "/_geometry_3"
PORO = FOLDER + "/_poro_4"
WELL = "/data/_wellfolder_5/_traj_5"
FORMULA = "derived://" + GRID + "#ntg"
# the tree: path -> (node id, kind, title)
NODES = {GRID: (1, "IjkGrid", "Geogrid"), FOLDER: (2, "PropertiesFolder", "properties"),
         GEOMETRY: (3, "IjkGrid", "SolidColor"), PORO: (4, "ContinuousProperty", "PORO"),
         WELL: (5, "WellboreTrajectory", "Well A"), "/data/_gridfolder_1": (6, "GridContainer", "Geogrid")}


class _Tree:
    def find_node_id(self, path):
        return NODES.get(path, (None,))[0]

    def find_type(self, node_id):
        return next((kind for found, kind, _title in NODES.values() if found == node_id), None)

    def find_title(self, node_id):
        return next((title for found, _kind, title in NODES.values() if found == node_id), None)


def _session(monkeypatch, **values):
    """The words of a session whose 3D views are view_1 and view_2; view_1
    draws the grid coloured by PORO."""
    journal = Journal()
    monkeypatch.setattr(property_values, "display_label", lambda state, tree, path: f"label of {path}")
    state = State(journal, ui_active_array_by_view={}, ui_color_arrays_by_view={}, **values)
    entry = SimpleNamespace(label="Porosity (v/v)", color_array="PORO")
    scenes = {"view_1": SimpleNamespace(block_state={GRID: entry}), "view_2": SimpleNamespace(block_state={})}
    ctx = SimpleNamespace(blockscope_scenes=scenes,
                          slicer_listeners=[lambda view_id: journal.note("slicer listener", view_id)])
    eyes = {"view_1": [FORMULA]}
    targets = {("view_1", "slicers"): GRID, ("view_1", "thresholds"): WELL, ("view_2", "thresholds"): "@scene"}
    lists = {("view_1", "slicers"): [GRID], ("view_1", "thresholds"): [GRID, WELL]}
    core = SimpleNamespace(
        state=state, controller=None, ctx=ctx, tree=_Tree(), lifecycle=Lifecycle(), multi_view=lambda: None,
        notifier=SimpleNamespace(say=lambda text: journal.note("say", text)),
        eyes=SimpleNamespace(get=lambda view_id: list(eyes.get(view_id, []))),
        activation=SimpleNamespace(target_of=lambda view_id, tool: targets.get((view_id, tool), ""),
                                   targets=lambda view_id, tool: list(lists.get((view_id, tool), []))))
    blocks = SimpleNamespace(
        rep_path_of=lambda path: (GRID if path in (GRID, PORO, GEOMETRY) or path.startswith("derived://") else None),
        card_arrays=lambda rep_path: [{"name": "PORO", "path": PORO}] if rep_path == GRID else [])
    unit = NodeWords(core, blocks=blocks, derived_array_name=lambda path: "ƒ " + path.rsplit("#", 1)[-1],
                     is_property_path=lambda path: path in (PORO, FORMULA))
    return SimpleNamespace(unit=unit, core=core, state=state, journal=journal, ctx=ctx, eyes=eyes, entry=entry,
                           targets=targets)


def _writes(session):
    return [entry for entry in session.journal if entry[0] == "state"]


def test_it_answers_no_widget_call_and_writes_nothing_as_it_is_made(monkeypatch):
    session = _session(monkeypatch)
    assert (NodeWords.controllers, NodeWords.watches, NodeWords.events) == ((), (), ())
    assert NodeWords.owned_keys == {"ui_tool_target__": None, "ui_tool_targets__": None}
    assert session.journal == [] and session.state.watched == []


def test_a_node_is_shown_by_its_title_a_geometry_leaf_by_its_grid(monkeypatch):
    unit = _session(monkeypatch).unit
    assert unit.display_title(PORO) == "Geogrid" and unit.display_title(GEOMETRY) == "Geogrid"
    assert unit.display_title(WELL) == "Well A"
    assert unit.display_title("/data/nowhere", "fallback") == "fallback" and unit.display_title("") == ""
    assert unit.node_title(PORO) == "PORO" and unit.node_title("/data/nowhere") == ""
    assert unit.property_label(PORO) == f"label of {PORO}"


def test_the_colored_by_names_what_paints_the_active_node_once(monkeypatch):
    session = _session(monkeypatch, active_path__view_1=PORO, active_path__view_2=WELL)
    session.unit.push_array_label("view_1")
    assert _writes(session) == [("state", "ui_active_array_by_view", {"view_1": "Porosity (v/v)"})]
    session.unit.push_array_label("view_1")
    session.unit.push_array_label("view_2")
    assert len(_writes(session)) == 1, "the same words are not written again; no scene entry, no name"
    session.entry.label = ""
    session.unit.push_array_label("view_1")
    assert _writes(session)[-1] == ("state", "ui_active_array_by_view", {"view_1": "PORO"})
    session.entry.color_array = None
    session.unit.push_array_label("view_1")
    assert _writes(session)[-1] == ("state", "ui_active_array_by_view", {"view_1": ""}), "a solid colour"


def test_a_formula_is_named_while_its_eye_is_open(monkeypatch):
    session = _session(monkeypatch, active_path__view_1=FORMULA)
    session.unit.push_array_label("view_1")
    assert _writes(session) == [("state", "ui_active_array_by_view", {"view_1": "ƒ ntg"})]
    session.eyes["view_1"] = []
    session.unit.push_array_label("view_1")
    assert _writes(session)[-1] == ("state", "ui_active_array_by_view", {"view_1": ""})


def test_a_tool_card_names_what_it_acts_on_when_it_changes(monkeypatch):
    session = _session(monkeypatch)
    session.unit.set_tool_target("view_1", "slicers", "Geogrid")
    session.unit.set_tool_target("view_1", "slicers", "Geogrid")
    session.unit.set_tool_target("view_1", "thresholds", None)
    session.unit.set_tool_target("view_1", "thresholds", "Well A")
    session.unit.set_tool_target("view_1", "thresholds", None)
    assert _writes(session) == [
        ("state", "ui_tool_target__view_1", {"slicers": "Geogrid"}),
        ("state", "ui_tool_target__view_1", {"slicers": "Geogrid", "thresholds": "Well A"}),
        ("state", "ui_tool_target__view_1", {"slicers": "Geogrid", "thresholds": ""})]


def test_the_grid_cards_name_their_target_and_list_what_they_can_take(monkeypatch):
    session = _session(monkeypatch)
    session.unit.push_grid_targets("view_1")
    assert session.journal == [
        ("state", "ui_tool_target__view_1", {"slicers": "Geogrid"}),
        ("state", "ui_tool_target__view_1", {"slicers": "Geogrid", "thresholds": "Well A"}),
        ("state", "ui_tool_targets__view_1", {
            "slicers": [{"value": GRID, "label": "Geogrid"}],
            "thresholds": [{"value": GRID, "label": "Geogrid"}, {"value": WELL, "label": "Well A"}]}),
        ("slicer listener", "view_1")]
    session.journal.clear()
    session.unit.push_grid_targets("view_1")
    assert session.journal == [("slicer listener", "view_1")], "nothing written again"
    # the Geometry slicer's own target first; the whole scene named so
    session.ctx.geometry_target = lambda view_id: "@scene"
    session.unit.push_grid_targets("view_2")
    assert session.journal[1:] == [
        ("state", "ui_tool_target__view_2", {"slicers": "Whole scene"}),
        ("state", "ui_tool_target__view_2", {"slicers": "Whole scene", "thresholds": "Whole scene"}),
        ("state", "ui_tool_targets__view_2", {"slicers": [], "thresholds": []}),
        ("slicer listener", "view_2")]


def test_the_thresholds_arrays_follow_the_active_node(monkeypatch):
    session = _session(monkeypatch)
    session.unit.push_card_arrays("view_1", PORO)
    session.unit.push_card_arrays("view_1", PORO)
    session.unit.push_card_arrays("view_2", "")
    assert session.journal == [
        ("state", "ui_color_arrays_by_view", {"view_1": [{"name": "PORO", "path": PORO}]}),
        ("slicer listener", "view_1"), ("slicer listener", "view_1"),
        ("state", "ui_color_arrays_by_view", {"view_1": [{"name": "PORO", "path": PORO}], "view_2": []}),
        ("slicer listener", "view_2")]


def test_a_node_carrying_no_values_is_refused_in_the_tree_s_words(monkeypatch):
    session = _session(monkeypatch)
    unit = session.unit
    assert unit.property_or_note(PORO, "a slicer") is True and unit.property_or_note(FORMULA, "x") is True
    for path in (FOLDER, GEOMETRY, WELL, "/data/_unknown_9", ""):
        assert unit.property_or_note(path, "the Statistics view") is False
    assert [text for _say, text in session.journal] == [
        "The properties folder of Geogrid is not a property — the Statistics view needs one.",
        "The geometry of Geogrid is not a property — the Statistics view needs one.",
        "Well A is not a property — the Statistics view needs one.",
        "_unknown_9 is not a property — the Statistics view needs one.",
        "That node is not a property — the Statistics view needs one."]


def test_a_folder_without_a_grid_is_named_alone(monkeypatch):
    session = _session(monkeypatch)
    NODES["/data/_lone_7"] = (7, "PropertiesFolder", "")
    try:
        session.unit.property_or_note("/data/_lone_7", "a card")
    finally:
        del NODES["/data/_lone_7"]
    assert session.journal == [("say", "The properties folder is not a property — a card needs one.")]


def test_a_word_goes_to_the_session_s_snackbar(monkeypatch):
    session = _session(monkeypatch)
    session.unit.say("Nothing to show")
    assert session.journal == [("say", "Nothing to show")]
