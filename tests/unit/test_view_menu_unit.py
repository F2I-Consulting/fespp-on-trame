"""The 3D view's right-click menu and settings (units/view_menu) over a fake
session: what the view's panel, its title bar and the Navigation card call
keep their names; a right-click picks one pixel and offers the camera
moves on a pick, the object's entries, those on the property colouring it,
its rows in the trees, the log view's on a wellbore and what features add —
nothing to aim at over nothing; an extract under the pointer names the
menu; the Globe offers its fly-to list, grids first, capped; each entry
runs on what it was offered on and closes the menu; a double click centres
on what is under the pointer and says when nothing is; the projection, the
interaction mode and Represent By of one view, drawn at once."""
import sys
import types
from types import SimpleNamespace

from fesviz.app.scene.cards import Cards
from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine.tree import Tree
from fesviz.units.view_menu import ViewMenu
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.test_colormap_unit import Journal, State
from tests.unit.test_view_doors_unit import Controller

CALLS = ["nav_projection", "set_rep_style", "view_center_here", "view_context_action", "view_context_close",
         "view_context_menu", "view_interaction_mode"]
EVENT = [400, 300, 800, 600]
BLOCKS = {7: "/data/_grid", 8: "/data/_grid/_poro", 9: "/data/_wb/_frame/_gr", 4: "/data/_wb"}


class Collection:
    """vtkCollection: a list."""

    def __init__(self):
        self.items = []

    def AddItem(self, item):
        self.items.append(item)

    def GetNumberOfItems(self):
        return len(self.items)

    def GetItemAsObject(self, index):
        return self.items[index]


class PvView:
    """A render view proxy whose hardware pick finds `picked`: [(rep, ids)]."""

    def __init__(self, journal, picked=()):
        self.fails = False
        self.picked = list(picked)
        self.CameraParallelProjection = 0
        self.InteractionMode = "3D"
        self.SMProxy = SimpleNamespace(SelectSurfaceCells=self._select)
        self.journal = journal

    def __setattr__(self, name, value):
        if getattr(self, "fails", False) and name in ("CameraParallelProjection", "InteractionMode"):
            raise RuntimeError(f"{name} refused")
        object.__setattr__(self, name, value)

    def _select(self, region, reps, sources, *flags):
        self.journal.note("select", list(region), flags)
        for rep, ids in self.picked:
            reps.AddItem(rep)
            sources.AddItem({"ids": ids})
        return bool(self.picked)


def _tree():
    """A grid with its porosity; a wellbore with a log frame and its GR."""
    assembly = FakeDataAssembly()
    grid = assembly.add_node_with_attrs("_grid", 0, title="Grid G", type="IjkGrid", typeCode="1")
    assembly.add_node_with_attrs("_poro", grid, title="PORO", type="ContinuousProperty", typeCode="4")
    well = assembly.add_node_with_attrs("_wb", 0, title="Well A", type="Wellbore", typeCode="1")
    frame = assembly.add_node_with_attrs("_frame", well, title="LOG", type="Frame", typeCode="1")
    assembly.add_node_with_attrs("_gr", frame, title="GR", type="ContinuousProperty", typeCode="4")
    tree = Tree(None)
    tree.set_tree(assembly)
    return tree


def _session(monkeypatch, picked=(), nothing=False, fallback=None, extract=None, globe=None, broken=False):
    """The menu of the 3D view view_1, whose pixel under the pointer holds
    `picked` ([(rep, [flat, proc, cell, ...])]); `nothing`: the cursor's
    locators see nothing there; `fallback`: what the pick through the
    isolates finds; `extract`: the extract the ids were picked on; `globe`:
    the view's Globe scene; `broken`: the ids picked are not mapped back."""
    collections = types.ModuleType("vtkmodules.vtkCommonCore")
    collections.vtkCollection = Collection
    monkeypatch.setitem(sys.modules, collections.__name__, collections)
    journal = Journal()
    state = State(journal, assembly_xml='<data><_grid type="IjkGrid"/><_wb type="Wellbore"/></data>')
    controller = Controller(journal)
    controller.cursor_hit = lambda view_id, x, y: ([1.0, 2.0, -3.0], "cell") if (x, y) == (400, 300) else (None, "")
    pv_view = PvView(journal, picked)
    views = SimpleNamespace(get_pv_view=lambda view_id: pv_view if view_id == "view_1" else None)
    scene = SimpleNamespace(apply_rep_style=lambda style: journal.note("apply_rep_style", style))
    ctx = SimpleNamespace(blockscope_scenes={"view_1": scene})
    selection = SimpleNamespace(set_pick=lambda view_id, by_flat: journal.note("set_pick", view_id, by_flat),
                                drop_pick=lambda view_id: journal.note("drop_pick", view_id))
    core = SimpleNamespace(
        state=state, controller=controller, ctx=ctx, tree=_tree(), lifecycle=Lifecycle(), multi_view=lambda: views,
        scheduler=SimpleNamespace(mark_dirty=lambda view_id: journal.note("mark_dirty", view_id),
                                  flush=lambda: journal.note("flush")),
        activation=SimpleNamespace(activate=lambda view_id, path: journal.note("activate", view_id, path)),
        cards=Cards(state),
        displays=SimpleNamespace(set_style=lambda view_id, style: journal.note("set_style", view_id, style)),
        selection=selection)
    unit = ViewMenu(
        core,
        colormap_array_path=lambda view_id, path: {"/data/_grid": "/data/_grid/_poro"}.get(path, path),
        display_title=lambda path: f"title of {path}",
        globe_scene=lambda view_id: globe,
        ids_to_source=lambda view_id, rep, ids: (ids, extract) if not broken else 1 / 0,
        is_property_path=lambda path: str(path).endswith(("_poro", "_gr")),
        nav_note=lambda view_id, text: journal.note("nav_note", view_id, text),
        nothing_under=lambda view_id, pv_view, region: nothing,
        path_for_flat_index=BLOCKS.get,
        pick_region=lambda event, pv_view: [int(event[0]), int(event[1]), int(event[2]), int(event[3])],
        pv_view_of=views.get_pv_view,
        rep_path_of=lambda path: path.rsplit("/", 1)[0] if path.endswith(("_poro", "_gr")) else path,
        selection_ids=lambda source: source["ids"],
        surface_fallback=lambda pv_view, region, view_id: fallback or (None, None, None),
        xml_open_from_path=lambda path: journal.note("xml_open", path))
    return SimpleNamespace(unit=unit, core=core, call=controller, state=state, journal=journal, pv_view=pv_view,
                           ctx=ctx)


def _notes(session, *names):
    return [entry for entry in session.journal if entry[0] in names]


def _keys(session):
    return [item["key"] for item in session.state.ui_ctx_menu__view_1["items"]]


def test_the_calls_keep_their_names_and_nothing_is_written_as_it_is_made(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith("_") and name != "cursor_hit") == CALLS
    assert session.state.watched == [] and session.journal == []


def test_a_right_click_on_a_grid_offers_its_entries_and_the_property_colouring_it(monkeypatch):
    session = _session(monkeypatch, picked=[("rep", [7, 0, 11, 7, 0, 12, 4, 0, 5])])
    session.ctx.view_menu_extras = [lambda view_id, path: [("lit", f"Light {path}")]]
    session.call.view_context_menu(EVENT, "view_1")
    menu = session.state.ui_ctx_menu__view_1
    assert (menu["open"], menu["x"], menu["y"], menu["w"], menu["h"]) == (True, 400.0, 300.0, 800.0, 600.0)
    assert (menu["title"], menu["path"], menu["prop"]) == ("title of /data/_grid", "/data/_grid", "/data/_grid/_poro")
    assert menu["shows"] == ["/data/_grid/_poro", "/data/_grid", "/data/_wb"]
    assert set(_keys(session)) == {"pivot", "center", "zoom", "xml", "geometry-slicer", "property-slicer",
                                   "add-to-stats", "calculator", "show-in-tree:0", "show-in-tree:1",
                                   "show-in-tree:2", "lit"}
    labels = [item["label"] for item in menu["items"]]
    assert {"Show PORO in tree", "Show title of /data/_grid in tree", "Show Well A in tree",
            "Light /data/_grid/_poro"} <= set(labels)
    assert _notes(session, "set_pick") == [("set_pick", "view_1", {7: [11, 12], 4: [5]})]
    assert session.state.ui_nav_has_pick__view_1 is True
    session.call.view_context_action("pivot", "view_1")
    assert _notes(session, "nav_set_pivot") == [("nav_set_pivot", "view_1", ("at", [1.0, 2.0, -3.0]))]
    assert session.state.ui_ctx_menu__view_1 == {"open": False, "items": []}


def test_a_right_click_on_a_log_offers_the_log_view_on_its_hole(monkeypatch):
    session = _session(monkeypatch, picked=[("rep", [9, 0, 3])], extract={"title": "Extract 2"})
    session.call.view_context_menu(EVENT, "view_1")
    menu = session.state.ui_ctx_menu__view_1
    assert (menu["title"], menu["path"], menu["prop"]) == ("Extract 2", "/data/_wb/_frame", "/data/_wb/_frame/_gr")
    assert "add-to-welllog" in _keys(session)
    session.call.view_context_action("add-to-welllog", "view_1")
    assert _notes(session, "add_to_welllog") == [("add_to_welllog", "/data/_wb/_frame/_gr", True)]


def test_over_nothing_the_menu_says_so_and_offers_nothing_to_aim_at(monkeypatch):
    session = _session(monkeypatch, nothing=True)
    session.call.view_context_menu(EVENT, "view_1")
    menu = session.state.ui_ctx_menu__view_1
    assert (menu["title"], menu["path"], menu["items"], menu["shows"]) == ("nothing under the pointer", "", [], [])
    assert _notes(session, "drop_pick", "select") == [("drop_pick", "view_1")]
    assert session.state.ui_nav_has_pick__view_1 is False
    session.call.view_context_action("xml", "view_1")
    session.call.view_context_action("center", "view_1")
    assert not _notes(session, "xml_open")
    assert _notes(session, "nav_center_on_pick") == [("nav_center_on_pick", "view_1", False, ("at", None))]
    session.call.view_context_menu([1, 2], "view_1")
    session.call.view_context_menu(EVENT, "view_9")
    assert len(_notes(session, "drop_pick")) == 1


def test_the_pick_through_an_isolate_stands_in_for_the_hardware_pick(monkeypatch):
    session = _session(monkeypatch, fallback=("crop", {"ids": []}, [8, 0, 21]))
    session.call.view_context_menu(EVENT, "view_1")
    assert session.state.ui_ctx_menu__view_1["prop"] == "/data/_grid/_poro"
    assert _notes(session, "set_pick") == [("set_pick", "view_1", {8: [21]})]


def test_the_globe_offers_its_fly_to_list_grids_first_capped(monkeypatch):
    labels = {f"well_{number:02d}": (f"Well {number:02d}", False) for number in range(15)}
    labels.update({"grid": ("Grid G", True), "hidden": ("Hidden", True), "nameless": ("", True)})
    globe = SimpleNamespace(_mark_spec={"labels": labels, "shown": set(labels) - {"hidden"}})
    session = _session(monkeypatch, picked=[("rep", [7, 0, 1])], globe=globe)
    session.call.view_context_menu(EVENT, "view_1")
    menu = session.state.ui_ctx_menu__view_1
    assert (menu["title"], menu["path"]) == ("Globe", "")
    assert _keys(session)[:3] == ["globe:earth", "globe:grid", "globe:well_00"] and len(_keys(session)) == 13
    assert not _notes(session, "select", "set_pick")
    session.call.view_context_action("globe:earth", "view_1")
    session.call.view_context_action("globe:well_03", "view_1")
    assert _notes(session, "globe_frame") == [("globe_frame", "earth", "view_1", None),
                                              ("globe_frame", "block", "view_1", "well_03")]
    session.call.view_center_here(EVENT, "view_1")
    assert not _notes(session, "nav_center_on_pick")


def test_each_entry_runs_on_what_it_was_offered_on_and_closes_the_menu(monkeypatch):
    session = _session(monkeypatch, picked=[("rep", [7, 0, 11, 4, 0, 5])])
    session.ctx.context_actions_extra = {"lit": lambda path, view_id: session.journal.note("lit", path, view_id)}
    for action in ("show-in-tree:2", "xml", "geometry-slicer", "add-to-stats", "calculator", "add-to-welllog",
                   "lit", "zoom", "show-in-tree:9", "unknown"):
        session.call.view_context_menu(EVENT, "view_1")
        session.call.view_context_action(action, "view_1")
        assert session.state.ui_ctx_menu__view_1 == {"open": False, "items": []}
    assert _notes(session, "activate") == [("activate", "view_1", "/data/_wb"), ("activate", "view_1", "/data/_grid")]
    assert session.core.cards.keys("view_1") == ["tree_well", "tree"]
    assert _notes(session, "xml_open", "open_slicer", "add_to_stats", "open_calculator", "add_to_welllog", "lit") == [
        ("xml_open", "/data/_grid"), ("open_slicer", "geometry-slicer", "/data/_grid", "view_1"),
        ("add_to_stats", "/data/_grid/_poro"), ("open_calculator", "/data/_grid/_poro"),
        ("add_to_welllog", "/data/_grid", True), ("lit", "/data/_grid/_poro", "view_1")]
    assert _notes(session, "nav_center_on_pick") == [("nav_center_on_pick", "view_1", True, ("at", [1.0, 2.0, -3.0]))]
    session.call.view_context_close("view_1")
    assert session.state.ui_ctx_menu__view_1 == {"open": False, "items": []}


def test_a_double_click_centres_on_what_is_under_the_pointer(monkeypatch, capsys):
    session = _session(monkeypatch, picked=[("rep", [7, 0, 11])])
    session.call.view_center_here(EVENT, "view_1")
    assert _notes(session, "nav_center_on_pick") == [("nav_center_on_pick", "view_1", False, ("at", [1.0, 2.0, -3.0]))]
    empty = _session(monkeypatch, nothing=True)
    empty.call.view_center_here(EVENT, "view_1")
    assert _notes(empty, "nav_note") == [("nav_note", "view_1", "Nothing under the pointer to center on")]
    empty.call.view_center_here([1], "view_1")
    broken = _session(monkeypatch, picked=[("rep", [7, 0, 11])], broken=True)
    broken.call.view_center_here(EVENT, "view_1")
    assert "[fespp] double-click pick (view_1):" in capsys.readouterr().out
    assert not _notes(broken, "nav_center_on_pick")


def test_the_projection_and_the_interaction_mode_of_one_view(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.call.nav_projection("view_1", True)
    assert session.pv_view.CameraParallelProjection == 1 and session.state.ui_nav_parallel__view_1 is True
    assert _notes(session, "mark_dirty", "flush", "camera_link_sync") == [
        ("mark_dirty", "view_1"), ("flush",), ("camera_link_sync", "view_1")]
    session.call.view_interaction_mode("view_1", "2d")
    session.call.view_interaction_mode("view_1", None)
    assert session.state.ui_interaction_mode__view_1 == "3D" and session.pv_view.InteractionMode == "3D"
    assert ("state", "ui_interaction_mode__view_1", "2D") in session.journal
    session.call.nav_projection("view_2", True)
    session.call.view_interaction_mode("view_2", "2D")
    assert getattr(session.state, "ui_nav_parallel__view_2", None) is None
    session.pv_view.fails = True
    session.call.view_interaction_mode("view_1", "2D")
    session.call.nav_projection("view_1", False)
    said = capsys.readouterr().out
    assert "[fespp] interaction mode (view_1): InteractionMode refused" in said
    assert "[fespp] nav projection (view_1): CameraParallelProjection refused" in said
    assert session.state.ui_interaction_mode__view_1 == "3D" and session.state.ui_nav_parallel__view_1 is True
    assert len(_notes(session, "camera_link_sync")) == 1


def test_represent_by_styles_the_scene_and_what_the_view_draws_outside_it(monkeypatch):
    session = _session(monkeypatch)
    session.call.set_rep_style("view_1", "Wireframe")
    assert session.state.ui_rep_style__view_1 == "Wireframe"
    assert _notes(session, "apply_rep_style", "set_style", "mark_dirty", "flush") == [
        ("apply_rep_style", "Wireframe"), ("set_style", "view_1", "Wireframe"), ("mark_dirty", "view_1"), ("flush",)]
    count = len(session.journal)
    session.call.set_rep_style("view_1", "")
    session.call.set_rep_style("", "Points")
    assert len(session.journal) == count
    session.call.set_rep_style("view_2", "Points")
    assert _notes(session, "set_style")[-1] == ("set_style", "view_2", "Points")
