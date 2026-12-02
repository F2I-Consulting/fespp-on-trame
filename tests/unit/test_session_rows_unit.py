"""The session's own rows in a 3D view's tree (units/session_rows) over a
fake session: the tree's keys are its own, the recipes followed and the
occupancy shared; a representation's row is its grid's; the highlighted
cells are counted per row, those of a grid its isolate draws outlined by an
overlay of their own, redrawn and put away; the rows list the extracts and
the formulas, the geometries an extract stands in for, and say so; a recipe
changed closes the eyes of the formulas gone; an extract wears its grid's
colours; the grid gives its place to a visible extract; the flats a node
owns are counted in a collection."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.scene.selection import Selection
from fesviz.units import session_rows as unit_module
from fesviz.units.session_rows import SessionRows
from tests.unit.test_colormap_unit import Journal, State

CONTAINER = "/data/_gridfolder_1"
GRID = CONTAINER + "/_grid_1"
FOLDER = CONTAINER + "/_propsfolder_2"
WELL = "/data/_wellfolder_5/_traj_5"
NTG = "derived://" + GRID + "#ntg"
SAT = "derived://" + WELL + "#sat"
# the tree: path -> (node id, kind); a grid's nodes under its container
NODES = {CONTAINER: (1, "GridContainer"), GRID: (2, "IjkGrid"), FOLDER: (3, "PropertiesFolder"),
         WELL: (5, "WellboreTrajectory")}
# the composite's blocks: flat -> node path
FLATS = {4: GRID + "/geometry", 5: WELL}


class _Tree:
    def find_node_id(self, path):
        return NODES.get(path, (None,))[0]

    def find_type(self, node_id):
        return next((kind for found, kind in NODES.values() if found == node_id), None)

    def find_path(self, node_id):
        return next((path for path, (found, _kind) in NODES.items() if found == node_id), None)

    def find_parent_node_id_with_type(self, node_id, kind):
        return 1 if kind == "GridContainer" and node_id in (1, 2, 3) else None


class _Proxy:
    """A pipeline proxy or a display, every property set noted."""

    def __init__(self, journal, name):
        object.__setattr__(self, "journal", journal)
        object.__setattr__(self, "name", name)

    def __setattr__(self, key, value):
        self.journal.note("set", self.name, key, value)

    def __repr__(self):
        return self.name


class _PvSimple:
    def __init__(self, journal):
        self.journal, self.failing = journal, set()

    def _call(self, name, *args):
        if name in self.failing:
            raise RuntimeError(f"{name} refused")
        self.journal.note(name, *args)

    def ExtractSelection(self, **properties):
        self._call("ExtractSelection", sorted(properties.items()))
        return _Proxy(self.journal, properties["registrationName"])

    def Show(self, proxy, view):
        self._call("Show", proxy.name, view)
        return _Proxy(self.journal, f"display of {proxy.name}")

    def Hide(self, proxy, view):
        self._call("Hide", repr(proxy), view)

    def Delete(self, proxy):
        self._call("Delete", repr(proxy))

    def GetColorTransferFunction(self, name):
        self._call("GetColorTransferFunction", name)
        return f"shared lut {name}"


def _session(monkeypatch, **values):
    """The rows of a session whose 3D views are view_1 (its scene, drawn in
    "pv view_1") and view_2 (no ParaView view)."""
    journal = Journal()
    pvsimple = _PvSimple(journal)
    monkeypatch.setattr(unit_module, "pvsimple", pvsimple)
    monkeypatch.setattr(unit_module, "servermanager", SimpleNamespace(
        _getPyProxy=lambda source: f"proxy of {source}",
        sources=SimpleNamespace(CompositeDataIDSelectionSource=lambda **properties: (
            journal.note("CompositeDataIDSelectionSource", sorted(properties.items())) or "id source"))))
    state = State(journal, **values)
    scene = SimpleNamespace(isolated=[], block_state={},
                            resync_bars=lambda: journal.note("resync_bars"),
                            set_isolated=lambda selector, on: journal.note("set_isolated", selector, on),
                            shown_selectors=lambda: [GRID])
    lifecycle = Lifecycle()
    for event in ("session_rows", "view_cuts"):
        lifecycle.on(event, lambda vid, event=event: journal.note(event, vid))
    eyes = {"view_1": [], "view_2": []}
    displays = {}

    def add(view_id, key, kind, display, close=None):
        displays[(view_id, key)] = close
        journal.note("display add", view_id, key, kind, display.name)
    resources = {"view_1": SimpleNamespace(get_or_create_lut=lambda name: f"view_1 lut {name}")}
    selection = Selection()

    def path_for_flat_index(flat):
        if flat == 6:
            raise RuntimeError("no such block")
        return FLATS.get(flat)
    core = SimpleNamespace(
        state=state, controller=None, ctx=SimpleNamespace(blockscope_scenes={"view_1": scene}, grid_isolates={}),
        tree=_Tree(), lifecycle=lifecycle, multi_view=lambda: None, selection=selection,
        active_data_source=SimpleNamespace(get_display_source=lambda: "source"),
        scheduler=SimpleNamespace(mark_dirty=lambda view_id: journal.note("mark_dirty", view_id),
                                  flush=lambda: journal.note("flush")),
        eyes=SimpleNamespace(get=lambda view_id: list(eyes.get(view_id, [])),
                             set=lambda view_id, paths: journal.note("eyes set", view_id, list(paths)),
                             apply=lambda view_id: journal.note("eyes apply", view_id)),
        displays=SimpleNamespace(add=add, remove=lambda view_id, key: journal.note("display remove", view_id, key)),
        view_resources=SimpleNamespace(get=lambda view_id: resources.get(view_id)))
    derived_values = {NTG: "values", SAT: "values"}
    unit = SessionRows(
        core, derived_forget=lambda path: journal.note("derived_forget", path), derived_values=derived_values,
        live_view_ids=lambda: ["view_1", "view_2"], path_for_flat_index=path_for_flat_index,
        pv_view_of=lambda view_id: "pv view_1" if view_id == "view_1" else None,
        rep_path_of=lambda path: GRID if path.startswith(GRID) else (WELL if path == WELL else None))
    return SimpleNamespace(unit=unit, core=core, state=state, journal=journal, scene=scene, selection=selection,
                           eyes=eyes, displays=displays, pvsimple=pvsimple)


def _extract(view_id="view_1", visible=True, number=1, rep_path=GRID):
    return {"id": f"x{number}", "vid": view_id, "path": f"session://{view_id}/x{number}", "row": CONTAINER,
            "rep_path": rep_path, "selector": rep_path, "visible": visible, "title": f"Kept #{number}",
            "info": "made in this session", "disp": None}


def test_the_tree_s_keys_are_its_own_and_the_recipes_followed(monkeypatch):
    session = _session(monkeypatch)
    assert [keys for keys, _watcher in session.state.watched] == [("ui_derived_props",)]
    assert SessionRows.owned_keys == {"ui_sel_counts__": None, "ui_session_rows__": None, "replaced_paths__": None}
    assert session.core.ctx.occupancy is session.unit.occupancy and session.journal == []


def test_a_representation_s_row_is_its_grid_s(monkeypatch):
    unit = _session(monkeypatch).unit
    assert unit.row_of_rep(GRID) == CONTAINER and unit.row_of_rep(FOLDER) == CONTAINER
    assert unit.row_of_rep(WELL) == WELL and unit.row_of_rep("") == "" and unit.row_of_rep("/x") == "/x"


def test_the_highlighted_cells_are_counted_per_row_a_failure_said(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.selection.hold("view_1", {4: [1, 2], 5: [3], 6: [9], 7: [1]})
    session.unit.publish_cell_counts("view_1")
    session.unit.publish_cell_counts("view_2")
    assert session.journal == [
        ("state", "ui_sel_counts__view_1", {CONTAINER: 2, WELL: 1}), ("display remove", "view_1", "selection_overlay"),
        ("state", "ui_sel_counts__view_2", {}), ("display remove", "view_2", "selection_overlay")], (
        "nothing isolated: the composite draws the highlight")
    assert "[fespp] selection counts (view_1): no such block" in capsys.readouterr().out


def test_cells_of_a_grid_its_isolate_draws_are_outlined_redrawn_and_put_away(monkeypatch):
    session = _session(monkeypatch, ui_scale_z__view_1=2.0)
    session.scene.isolated = [GRID]
    session.selection.hold("view_1", {4: [1, 2], 5: [3]})
    session.unit.publish_cell_counts("view_1")
    assert session.journal[2:] == [
        ("CompositeDataIDSelectionSource", [("FieldType", "CELL"), ("IDs", [4, 0, 1, 4, 0, 2])]),
        ("ExtractSelection", [("Input", "proxy of source"), ("Selection", "id source"),
                              ("registrationName", "selection_highlight__view_1")]),
        ("Show", "selection_highlight__view_1", "pv view_1"),
        ("set", "display of selection_highlight__view_1", "Representation", "Wireframe"),
        ("set", "display of selection_highlight__view_1", "ColorArrayName", ["POINTS", ""]),
        ("set", "display of selection_highlight__view_1", "AmbientColor", [1.0, 0.0, 1.0]),
        ("set", "display of selection_highlight__view_1", "DiffuseColor", [1.0, 0.0, 1.0]),
        ("set", "display of selection_highlight__view_1", "LineWidth", 2.0),
        ("set", "display of selection_highlight__view_1", "Pickable", 0),
        ("set", "display of selection_highlight__view_1", "Scale", [1.0, 1.0, 2.0]),
        ("display add", "view_1", "selection_overlay", "selection", "display of selection_highlight__view_1"),
        ("resync_bars",), ("mark_dirty", "view_1"), ("flush",)]
    session.journal.clear()
    session.selection.hold("view_1", {5: [3]})
    session.unit.publish_cell_counts("view_1")
    assert session.journal == [
        ("state", "ui_sel_counts__view_1", {WELL: 1}), ("display remove", "view_1", "selection_overlay"),
        ("Hide", "selection_highlight__view_1", "pv view_1"), ("Delete", "selection_highlight__view_1")], \
        "the old overlay goes, no cell of the isolated grid is left"
    session.selection.hold("view_1", {4: [7]})
    session.unit.publish_cell_counts("view_1")
    session.journal.clear()
    session.displays[("view_1", "selection_overlay")]()
    assert session.journal == [("display remove", "view_1", "selection_overlay"),
                               ("Hide", "selection_highlight__view_1", "pv view_1"),
                               ("Delete", "selection_highlight__view_1")]


def test_a_failed_overlay_is_said_and_the_view_drawn_again(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.scene.isolated = [GRID]
    session.selection.hold("view_1", {4: [1]})
    session.pvsimple.failing.add("ExtractSelection")
    session.unit.publish_cell_counts("view_1")
    assert session.journal[-2:] == [("mark_dirty", "view_1"), ("flush",)]
    assert "[fespp] selection overlay (view_1): ExtractSelection refused" in capsys.readouterr().out
    assert ("display add", "view_1") not in [entry[:2] for entry in session.journal]


def test_the_rows_list_the_extracts_and_the_formulas_and_say_so(monkeypatch):
    inner = "derived://" + FOLDER + "/_grid_9#phi"
    session = _session(monkeypatch, ui_derived_props=[
        {"path": NTG, "rep_path": GRID, "name": "ntg", "expression": "PORO > 0.1"},
        {"path": inner, "rep_path": FOLDER + "/_grid_9", "name": "phi"},
        {"path": SAT, "rep_path": WELL, "name": "sat"},
        {"path": "derived://stale#x", "rep_path": GRID, "stale": True},
        {"path": "derived://broken#y", "rep_path": GRID, "error": "no"}])
    session.selection.extracts["view_1"] = [_extract(), _extract(visible=False, number=2, rep_path=WELL)]
    session.eyes["view_1"] = [NTG]
    session.unit.publish_session_rows("view_1")
    rows = session.state.ui_session_rows__view_1
    assert [(row["path"], row["parent"], row["kind"], row["visible"]) for row in rows] == [
        ("session://view_1/x1", CONTAINER, "extract", True), ("session://view_1/x2", CONTAINER, "extract", False),
        (NTG, CONTAINER, "derived", True), (inner, FOLDER, "derived", False), (SAT, WELL, "derived", False)]
    assert rows[2]["info"] == "ƒ = PORO > 0.1 — computed in this session, not in the file"
    assert rows[4]["title"] == "sat" and rows[0]["type"] == "SelectionExtract" and rows[3]["type"] == "ContinuousProperty"
    assert session.journal[-2:] == [("state", "replaced_paths__view_1", [GRID]), ("session_rows", "view_1")]
    session.journal.clear()
    session.unit.publish_session_rows("view_1")
    assert [entry[:2] for entry in session.journal] == [("state", "ui_session_rows__view_1"),
                                                        ("session_rows", "view_1")], "the same geometries"


def test_a_recipe_changed_closes_the_eyes_of_the_formulas_gone(monkeypatch):
    session = _session(monkeypatch, ui_derived_props=[{"path": SAT, "rep_path": WELL, "name": "sat"}])
    session.eyes.update(view_1=[GRID, NTG], view_2=[SAT, WELL])
    (_keys, watcher), = session.state.watched
    watcher(ui_derived_props=session.state.ui_derived_props)
    assert [entry for entry in session.journal if entry[0] not in ("state",)] == [
        ("derived_forget", NTG), ("derived_forget", SAT),
        ("eyes set", "view_1", [GRID]), ("session_rows", "view_1"),
        ("eyes apply", "view_2"), ("session_rows", "view_2")]


def test_an_extract_wears_its_grid_s_colours_a_failure_said(monkeypatch, capsys):
    session = _session(monkeypatch)
    entry = SimpleNamespace(color_array="PORO", assoc=None, solid_rgb=None)
    session.scene.block_state[GRID] = entry
    session.core.ctx.blockscope_scenes["view_3"] = session.scene
    extract = dict(_extract(), disp=_Proxy(session.journal, "display x1"))
    session.unit.extract_colour(extract)
    session.unit.extract_colour(dict(extract, vid="view_3"))
    session.unit.extract_colour(dict(extract, vid="view_2"))
    entry.color_array, entry.solid_rgb = "", (0.5, 0.5, 0.5)
    session.unit.extract_colour(extract)
    session.unit.extract_colour(dict(extract, selector=WELL))
    assert session.journal == [
        ("set", "display x1", "ColorArrayName", ["CELLS", "PORO"]),
        ("set", "display x1", "LookupTable", "view_1 lut PORO"),
        ("GetColorTransferFunction", "PORO"), ("set", "display x1", "ColorArrayName", ["CELLS", "PORO"]),
        ("set", "display x1", "LookupTable", "shared lut PORO"),
        ("set", "display x1", "ColorArrayName", ["POINTS", ""]),
        ("set", "display x1", "ColorArrayName", ["POINTS", ""]),
        ("set", "display x1", "DiffuseColor", [0.5, 0.5, 0.5]),
        ("set", "display x1", "ColorArrayName", ["POINTS", ""])]
    entry.color_array = "PORO"
    session.unit.extract_colour(dict(extract, disp=None))
    assert "[fespp] extract color (view_1):" in capsys.readouterr().out


def test_the_grid_gives_its_place_to_a_visible_extract(monkeypatch):
    session = _session(monkeypatch)
    session.selection.extracts["view_1"] = [_extract()]
    session.unit.extract_layout("view_1", GRID, GRID)
    session.selection.extracts["view_1"][0]["visible"] = False
    session.unit.extract_layout("view_1", GRID, GRID)
    session.unit.extract_layout("view_2", GRID, GRID)
    assert session.journal == [
        ("set_isolated", GRID, True), ("display remove", "view_1", "selection_overlay"), ("view_cuts", "view_1"),
        ("resync_bars",), ("mark_dirty", "view_1"), ("flush",),
        ("set_isolated", GRID, False), ("display remove", "view_1", "selection_overlay"), ("view_cuts", "view_1"),
        ("resync_bars",), ("mark_dirty", "view_1"), ("flush",)], "no scene in view_2: nothing"
    assert session.unit.occupancy.decide("view_1", GRID) == "composite"


def test_the_flats_a_node_owns_in_a_collection(monkeypatch):
    unit = _session(monkeypatch).unit
    # two partitioned datasets of 2 and 1 partitions: flats 1 [2, 3] 4 [5]

    class Assembly:
        def GetFirstNodeByPath(self, path):
            return {"/data/grid": 7, "/extract/grid/block": 8}.get(path, -1)

        def GetRootNodeName(self):
            return "extract"

        def GetDataSetIndices(self, node, subtree):
            return {7: [0], 8: [1]}[node] if not subtree else [0, 1]
    sizes = [2, 1]
    collection = SimpleNamespace(
        GetDataAssembly=lambda: Assembly(), GetNumberOfPartitionedDataSets=lambda: 2,
        GetPartitionedDataSet=lambda index: SimpleNamespace(GetNumberOfPartitions=lambda: sizes[index]))
    assert unit.collection_flats(collection, "/data/grid") == [2, 3]
    assert unit.collection_flats(collection, "/data/grid", subtree=True) == [2, 3, 5]
    assert unit.collection_flats(collection, "/data/grid/block") == [5], "an extract's root name"
    assert unit.collection_flats(collection, "/nowhere") == [] and unit.collection_flats(None, "/data/grid") == []
