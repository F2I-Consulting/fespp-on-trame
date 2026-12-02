"""The per-view wiring of the 3D views (units/view_wiring) over a fake
session: what the view manager, a view's panel, its cards and the panels'
trees call keep their names; a view wired gets its scene, its toolbar, its
axes, its reading mouse and what it follows of its own state, once while it
lives; the Globe's scene comes one turn later under its wait bar; the
toolbar greys what cannot act and closes a slicer card left with nothing to
act on; the active node feeds the cards; a colour asked from a tree opens
the Colormap card; a selection mode turns the mouse off and a slicer card
opens under its tree; a card's geometry keeps what a card may say; the
Values view follows a panel's tree until a 3D view is used; the log view's
focus counts the asks; new data opens the default cards and a lattice grid
moves a view's tree card to the Seismic one."""
import sys
import types
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.scene.cards import Cards
from fesviz.app.views import per_view_state
from fesviz.engine import geo
from fesviz.engine.tree import Tree
from fesviz.units.view_wiring import ViewWiring
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.test_colormap_unit import Controller, Journal, State

CALLS = ["card_geometry", "card_in_use", "card_visibility", "close_tool", "globe_build", "toggle_tool",
         "values_focus", "welllog_focus", "wire_bare_view", "wire_view"]
CRS = {"axis_order": "Easting Northing", "projected_unit": "m", "vertical_unit": "m"}
XML = '<data><_grid type="IjkGrid"/><_wb type="Wellbore"/></data>'
MODE_TOOLS = [{"key": "pick", "var": "ui_pick_mode__", "excludes": "frustum", "needs": "loaded"},
              {"key": "frustum", "var": "ui_frustum_mode__", "excludes": "pick", "needs": "loaded"}]
TOOLS = [{"key": "tree", "needs": "tree", "default_open": ("render",)},
         {"key": "tree_well", "needs": "tree_well"},
         {"key": "tree_seismic", "needs": "tree_seismic"},
         {"key": "globe", "kinds": ("globe",), "default_open": ("globe",)},
         {"key": "colormap", "needs": "property"},
         {"key": "slicers", "needs": "grid"},
         {"key": "thresholds", "needs": "thresholdable"},
         {"key": "timereal", "needs": "series"},
         {"key": "volumetrics", "needs": "volume"},
         {"key": "link", "needs": "views", "kinds": ("render",)},
         {"key": "navigation"}]
NEEDS_WHY = {"grid": "nothing drawn", "views": "one view", "series": "no series", "thresholdable": "no property"}


def _tools_config():
    """app/views/tools_config as the wiring reads it: the tools, the modes,
    why a tool is greyed, the toolbar (each tool and why it is greyed) and
    the cards a view opens with."""
    module = types.ModuleType("fesviz.app.views.tools_config")
    module.TOOLS, module.MODE_TOOLS, module.NEEDS_WHY = TOOLS, MODE_TOOLS, NEEDS_WHY
    module.NO_DATA_WHY = "import a file first"
    module.toolbar = lambda entries, gate: [(tool["key"], gate(tool)) for tool in entries]
    module.default_open_keys = lambda tools, kind, xml, lattice: [
        tool["key"] for tool in tools if kind in (tool.get("default_open") or ())]
    return module


def _card_dock():
    """app/views/widgets/card_dock's placing: under the tree card of the
    active node, else the first tree card open; the two slicers as tabs of
    one another."""
    module = types.ModuleType("fesviz.app.views.widgets.card_dock")
    module.UNDER_TREE = ("timereal", "slicers", "thresholds")

    def tree_anchor(key, open_keys, active_tree=""):
        trees = [open_key for open_key in open_keys if open_key.startswith("tree")]
        return active_tree if active_tree in trees else (trees[0] if trees else "")

    def anchored_specs(specs, key, anchor, mate=""):
        out = dict(specs or {})
        if isinstance(out.get(key), dict):
            out[key] = dict(out[key], below=anchor, mate=mate)
        return out
    module.tree_anchor, module.anchored_specs = tree_anchor, anchored_specs
    module.tab_mate = lambda key, open_keys: {"slicers": "thresholds", "thresholds": "slicers"}.get(key, "") \
        if {"slicers": "thresholds", "thresholds": "slicers"}.get(key) in open_keys else ""
    return module


class Scene:
    """A view's scene: what it was made with, and what it was asked."""

    def __init__(self, view_id, pv_view, source, scheduler, texture=None):
        self.made = (view_id, pv_view, source, scheduler, texture)
        self.asked = []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args: self.asked.append((name,) + args)


class Views:
    """The multi-view: its views' ParaView views and kinds."""

    def __init__(self, **kinds):
        self.kinds = kinds
        self.pv_views = {view_id: SimpleNamespace(OrientationAxesXLabelText="X", OrientationAxesYLabelText="Y",
                                                  OrientationAxesZLabelText="Z") for view_id in kinds}

    def get_pv_view(self, view_id):
        return self.pv_views.get(view_id)

    def kind_of(self, view_id):
        return self.kinds.get(view_id, "")


class Activation:
    """app/scene/activation as the wiring asks it, every call noted."""

    def __init__(self, journal):
        self.journal, self.values = journal, {}
        self.active, self.targets = {}, {}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args, **kwargs: self.journal.note(name, *args, *sorted(kwargs.items()))

    def values_path(self, view_id):
        self.journal.note("values_path", view_id)
        return self.values.get(view_id, "")

    def path(self, view_id):
        return self.active.get(view_id, "")

    def by_tab(self, view_id):
        return {}

    def target_of(self, view_id, tool):
        return self.targets.get((view_id, tool), "")


def _tree():
    """A grid with its porosity, a wellbore with a log frame and its GR."""
    assembly = FakeDataAssembly()
    grid = assembly.add_node_with_attrs("_grid", 0, title="Grid G", type="IjkGrid", typeCode="1")
    assembly.add_node_with_attrs("_poro", grid, title="PORO", type="ContinuousProperty", typeCode="4")
    well = assembly.add_node_with_attrs("_wb", 0, title="Well A", type="Wellbore", typeCode="1")
    frame = assembly.add_node_with_attrs("_frame", well, title="LOG", type="Frame", typeCode="1")
    assembly.add_node_with_attrs("_gr", frame, title="GR", type="ContinuousProperty", typeCode="4")
    tree = Tree(None)
    tree.set_tree(assembly)
    return tree


def _session(monkeypatch, has_data=True, **values):
    """The wiring of the 3D views view_1 and view_2 and of the Globe globe_1,
    nothing wired yet."""
    monkeypatch.setitem(sys.modules, "fesviz.app.views.tools_config", _tools_config())
    monkeypatch.setitem(sys.modules, "fesviz.app.views.widgets.card_dock", _card_dock())
    for name in ("pdc_scene", "globe_scene"):
        module = types.ModuleType(f"fesviz.engine.blockscope.{name}")
        module.PdcScene = module.GlobeScene = Scene
        monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(per_view_state, "_LIVE", set())
    journal = Journal()
    state = State(journal, **{
        "ui_has_data": has_data, "assembly_xml": XML, "ui_loaded_rep_paths": ["/data/_grid"],
        "ui_loaded_array_paths": [], "selected_paths": [], "ui_node_values_by_view": {}, "ui_open_tools_by_view": {},
        "ui_globe_texture": "low", "fespp_render_panels": [{"id": "view_1"}, {"id": "view_2"}], **values})
    controller = Controller()
    controller.on_eye_changed = lambda *args: journal.note("on_eye_changed", *args)
    controller.values_node_moved = lambda *args: journal.note("values_node_moved", *args)
    views = Views(view_1="render", view_2="render", globe_1="globe", log_1="welllog")
    ctx = SimpleNamespace(blockscope_scenes={}, grid_isolates={}, view_crs=lambda view_id: CRS,
                          attach_view_domain=lambda view_id, scene: journal.note("attach_view_domain", view_id))
    displays = SimpleNamespace(added=[], add=lambda *args, **kwargs: displays.added.append((args, kwargs)))
    core = SimpleNamespace(
        state=state, controller=controller, ctx=ctx, tree=_tree(), lifecycle=Lifecycle(), multi_view=lambda: views,
        active_data_source="the source",
        selector=SimpleNamespace(drop_view=lambda view_id: journal.note("drop_view", view_id)),
        scheduler=SimpleNamespace(mark_dirty=lambda view_id: journal.note("mark_dirty", view_id),
                                  flush=lambda: journal.note("flush")),
        activation=Activation(journal), cards=Cards(state, MODE_TOOLS), displays=displays,
        selection=SimpleNamespace(owner_vid=""))
    core.lifecycle.on("active_moved", lambda vid: journal.note("active_moved", vid))
    grid, deferred = ["/data/_grid"], []

    def noted(name):
        return lambda *args: journal.note(name, *args)
    unit = ViewWiring(
        core, apply_cmap_nodes=noted("apply_cmap_nodes"), axes_grid_titles=noted("axes_grid_titles"),
        cursor_mode_off=noted("cursor_mode_off"), cursor_pos=lambda view_id, sample: f"read at {sample}",
        defer=lambda name, function, view_ids: deferred.append((name, function, view_ids)),
        detect_crs=lambda: {"epsg": 32631}, push_array_label=noted("push_array_label"),
        push_card_arrays=noted("push_card_arrays"), push_colormap_state=noted("push_colormap_state"),
        push_globe_state=noted("push_globe_state"), push_slicer_state=noted("push_slicer_state"),
        push_threshold_note=noted("push_threshold_note"), push_threshold_state=noted("push_threshold_state"),
        push_volumetrics=noted("push_volumetrics"), pv_view_of=views.get_pv_view,
        rep_path_of=lambda path: path.rsplit("/", 1)[0] if path.endswith(("_poro", "_gr")) else path,
        selection_off=noted("selection_off"), slicer_grid=lambda view_id: (grid[0], None, None),
        threshold_isolate=lambda view_id: (f"isolate of {view_id}", None, None))
    return SimpleNamespace(unit=unit, core=core, call=controller, state=state, journal=journal, views=views,
                           ctx=ctx, grid=grid, deferred=deferred, displays=displays)


def _fire(session, key):
    """What trame does when `key` changed: its watchers called with the state."""
    for keys, watcher in list(session.state.watched):
        if key in keys:
            watcher(**session.state._values)


def _set(session, key, value):
    session.state[key] = value
    _fire(session, key)


def _watched(session, view_id):
    """The keys of `view_id` watched, in the order they were."""
    return [key for keys, _watcher in session.state.watched for key in keys if key.endswith(f"__{view_id}")]


def _notes(session, *names):
    return [entry for entry in session.journal if entry[0] in names]


def test_the_calls_keep_their_names_and_the_unit_writes_its_maps(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if name not in ("on_eye_changed", "values_node_moved")) == CALLS
    assert [keys for keys, _watcher in session.state.watched] == [
        ("fespp_active_panel_id",),
        ("ui_loaded_rep_paths", "ui_loaded_array_paths", "selected_paths", "fespp_render_panels",
         "ui_open_tools_by_view", "assembly_rev", "ui_cube_grid_rows"),
        ("ui_has_data",), ("ui_cube_grid_rows",)]
    assert session.state.ui_active_node_by_view == {} and session.state.ui_values_key_by_view == {}
    assert session.ctx.apply_axes_labels == session.unit.apply_axes_labels


def test_a_view_wired_gets_its_scene_toolbar_axes_and_what_it_follows(monkeypatch):
    session = _session(monkeypatch)
    pv_view = session.views.get_pv_view("view_1")
    session.call.wire_view("view_1", pv_view, "render")
    scene = session.ctx.blockscope_scenes["view_1"]
    assert scene.made == ("view_1", pv_view, "the source", session.core.scheduler, None)
    assert scene.asked == [("show_selection", True), ("reconcile",)] and scene._zscale == 1.0
    assert ("attach_view_domain", "view_1") in session.journal
    (args, kwargs), = session.displays.added
    assert args == ("view_1", "wellheads", "wellhead", None) and kwargs["follows_z"] is False
    kwargs["close"]()
    assert session.journal[-1] == ("drop_view", "view_1")
    assert ("slicers", "") in session.state["view_tools_view_1"] and ("link", "") in session.state["view_tools_view_1"]
    labels = (pv_view.OrientationAxesXLabelText, pv_view.OrientationAxesYLabelText, pv_view.OrientationAxesZLabelText)
    assert labels == geo.axes_labels(CRS) and ("axes_grid_titles", "view_1", pv_view) in session.journal
    assert _watched(session, "view_1") == ["pos_ev__view_1", "ui_cmap_colors__view_1", "ui_cmap_opacities__view_1",
                                           "values_folder__view_1", "ui_values_node__view_1", "active_path__view_1",
                                           "colour_request__view_1"]
    _set(session, "ui_cmap_colors__view_1", [[0, [1, 0, 0]]])
    assert session.journal[-1] == ("apply_cmap_nodes", "view_1", "colors", [[0, [1, 0, 0]]])


def test_a_live_view_is_wired_once_and_again_once_closed(monkeypatch):
    session = _session(monkeypatch)
    pv_view = session.views.get_pv_view("view_1")
    session.call.wire_view("view_1", pv_view, "render")
    session.call.wire_view("view_1", pv_view, "render")
    assert len(_watched(session, "view_1")) == 7
    session.unit.forget_wiring("view_1")
    session.call.wire_view("view_1", pv_view, "render")
    assert len(_watched(session, "view_1")) == 14
    # a bare view draws one thing: its reading mouse and its axes, no scene
    session.call.wire_bare_view("strati_1", None, "bare")
    session.call.wire_bare_view("strati_1", None, "bare")
    assert _watched(session, "strati_1") == ["pos_ev__strati_1"] and "strati_1" not in session.ctx.blockscope_scenes


def test_the_globe_is_built_one_turn_later_under_its_wait_bar(monkeypatch):
    session = _session(monkeypatch, visible_paths__globe_1=["/data/_grid"])
    session.call.wire_view("globe_1", session.views.get_pv_view("globe_1"), "globe")
    assert session.state.ui_globe_mode__globe_1 is True and session.state.ui_globe_busy__globe_1 is True
    assert "globe_1" not in session.ctx.blockscope_scenes
    (name, build, view_ids), = session.deferred
    assert (name, view_ids) == ("globe:globe_1", ["globe_1"])
    build()
    scene = session.ctx.blockscope_scenes["globe_1"]
    granted = geo.earth_texture_affordable("low")[0]
    assert session.state.ui_globe_texture == granted and scene.made[4] == geo.earth_texture_path(granted)
    assert [ask[0] for ask in scene.asked] == ["set_zscale", "set_epsg", "ensure_earth", "reconcile", "frame"]
    assert ("set_epsg", 32631) in scene.asked and ("push_globe_state", "globe_1") in session.journal
    assert ("on_eye_changed", "globe_1", ["/data/_grid"]) in session.journal
    assert session.state.ui_globe_busy__globe_1 is False
    tools = [key for key, _why in session.state["view_tools_globe_1"]]
    assert "globe" in tools and "link" not in tools and "pick" not in tools
    session.call.globe_build("globe_1")
    assert list(session.ctx.blockscope_scenes) == ["globe_1"] and session.ctx.blockscope_scenes["globe_1"] is scene


def test_the_toolbar_greys_what_cannot_act_and_closes_an_idle_slicer(monkeypatch):
    session = _session(monkeypatch, has_data=False)
    session.call.wire_view("view_1", session.views.get_pv_view("view_1"), "render")
    assert {why for _key, why in session.state["view_tools_view_1"]} == {"import a file first"}
    session.state.ui_has_data = True
    session.state.fespp_render_panels = [{"id": "view_1"}, {"id": "globe_1", "globe": True}]
    session.core.cards.set("view_1", ["slicers"])
    _fire(session, "ui_loaded_rep_paths")
    tools = dict(session.state["view_tools_view_1"])
    assert tools["link"] == "one view" and tools["timereal"] == "no series" and tools["slicers"] == ""
    assert tools["tree"] == "" and tools["tree_seismic"] == "nothing to act on yet"
    # the grid unticked: the open slicer card closes, its button greyed
    session.grid[0] = ""
    _fire(session, "ui_loaded_rep_paths")
    assert session.core.cards.keys("view_1") == [] and dict(session.state["view_tools_view_1"])["slicers"] == \
        "nothing drawn"
    # a card opened before its object is drawn is not closed under the reader
    session.core.cards.set("view_1", ["slicers"])
    _fire(session, "ui_loaded_rep_paths")
    assert session.core.cards.keys("view_1") == ["slicers"]


def test_the_active_node_feeds_the_cards_in_order(monkeypatch):
    session = _session(monkeypatch)
    session.call.wire_view("view_1", session.views.get_pv_view("view_1"), "render")
    session.core.activation.values["view_1"] = "/data/_grid/_poro"
    session.state["values_folder__view_1"] = ["/data/_grid"]
    session.ctx.grid_isolates[("view_1", "/data/_grid")] = "the isolate"
    session.journal.clear()
    _set(session, "active_path__view_1", "/data/_grid/_poro")
    assert [entry[0] for entry in session.journal if entry[0] != "state"] == [
        "unpinned", "push_card_arrays", "push_volumetrics", "unfocused",
        "values_update", "values_path", "push_array_label", "active_moved", "push_colormap_state", "flush",
        "push_slicer_state", "push_threshold_note", "push_threshold_state"]
    assert session.state["values_folder__view_1"] == []
    assert session.state.ui_active_node_by_view == {"view_1": "PORO"}
    assert session.state.ui_values_key_by_view == {"view_1": "/data/_grid/_poro"}
    assert ("push_slicer_state", "view_1", "the isolate") in session.journal
    assert ("push_threshold_note", "view_1", "/data/_grid/_poro", "/data/_grid") in session.journal
    assert ("push_threshold_state", "view_1", "isolate of view_1") in session.journal
    # the page shown asks again for another node only
    session.state.ui_node_values_by_view = {"view_1": {"rows": []}}
    _set(session, "ui_values_node__view_1", "")
    assert not _notes(session, "values_node_moved")
    session.core.activation.values["view_1"] = "/data/_grid"
    _set(session, "ui_values_node__view_1", "")
    assert _notes(session, "values_node_moved") == [("values_node_moved", "view_1")]


def test_a_colour_asked_activates_the_array_and_opens_the_colormap_card(monkeypatch):
    session = _session(monkeypatch)
    session.call.wire_view("view_1", session.views.get_pv_view("view_1"), "render")
    _set(session, "colour_request__view_1", {"kind": "eye", "path": "/data/_grid/_poro"})
    _set(session, "colour_request__view_1", {"kind": "colormap"})
    assert not _notes(session, "activate") and session.core.cards.keys("view_1") == []
    _set(session, "colour_request__view_1", {"kind": "solid", "path": "/data/_grid/_poro"})
    assert _notes(session, "activate") == [("activate", "view_1", "/data/_grid/_poro")]
    assert session.core.cards.keys("view_1") == ["colormap"]


def test_the_reading_mouse_fills_the_readout_in_mouse_mode_only(monkeypatch):
    session = _session(monkeypatch)
    session.call.wire_view("view_1", session.views.get_pv_view("view_1"), "render")
    _set(session, "pos_ev__view_1", [10, 20, 800, 600])
    assert getattr(session.state, "ui_cursor_pos__view_1", None) == ""
    session.state.ui_cursor_mode__view_1 = True
    _set(session, "pos_ev__view_1", [10, 20, 800, 600])
    assert session.state.ui_cursor_pos__view_1 == "read at [10, 20, 800, 600]"
    per_view_state._LIVE.discard("view_1")
    _set(session, "pos_ev__view_1", [1, 2, 800, 600])
    assert session.state.ui_cursor_pos__view_1 == "read at [10, 20, 800, 600]"


def test_a_mode_turns_the_mouse_off_and_a_slicer_opens_under_its_tree(monkeypatch):
    session = _session(monkeypatch)
    session.call.wire_view("view_1", session.views.get_pv_view("view_1"), "render")
    session.call.toggle_tool("pick", "view_1")
    assert session.state.ui_pick_mode__view_1 is True and _notes(session, "cursor_mode_off") == [
        ("cursor_mode_off", "view_1")]
    session.call.toggle_tool("frustum", "view_1")
    assert session.core.cards.keys("view_1") == ["frustum"] and session.state.ui_pick_mode__view_1 is False
    session.call.toggle_tool("frustum", "view_1")
    assert _notes(session, "selection_off") == [("selection_off", "view_1")] and session.core.cards.keys("view_1") == []
    session.core.cards.set("view_1", ["tree", "tree_well"])
    session.state["ui_card_specs__view_1"] = {"slicers": {"title": "Geometry slicer"}}
    session.core.activation.active["view_1"] = "/data/_wb/_frame"
    session.ctx.grid_isolates[("view_1", "/data/_grid")] = "the isolate"
    session.call.toggle_tool("slicers", "view_1")
    assert session.state["ui_card_specs__view_1"]["slicers"] == {"title": "Geometry slicer", "below": "tree_well",
                                                                 "mate": ""}
    assert session.core.cards.keys("view_1") == ["tree", "tree_well", "slicers"]
    assert session.journal[-1] == ("push_slicer_state", "view_1", "the isolate")
    session.ctx.property_card_open = lambda view_id: session.journal.note("property_card_open", view_id)
    session.call.toggle_tool("thresholds", "view_1")
    assert session.journal[-1] == ("property_card_open", "view_1")
    session.call.close_tool("slicers", "view_1")
    session.call.close_tool("slicers", "view_1")
    assert session.core.cards.keys("view_1") == ["tree", "tree_well", "thresholds"]


def test_a_card_geometry_keeps_what_a_card_may_say(monkeypatch):
    session = _session(monkeypatch)
    session.call.card_geometry("colormap", "view_1", {"x": 3, "y": 4.5, "w": float("nan"), "h": "tall",
                                                      "dock": "top", "z": 9})
    assert session.state["ui_card_geometry__view_1"] == {"colormap": {"x": 3.0, "y": 4.5, "dock": "float"}}
    writes = len(session.journal)
    session.call.card_geometry("colormap", "view_1", {"x": 3, "y": 4.5, "dock": "float"})
    session.call.card_geometry("", "view_1", {"x": 1})
    session.call.card_geometry("colormap", "view_1", None)
    assert len(session.journal) == writes
    session.call.card_geometry("tree", "view_1", {"dock": "left"})
    assert session.state["ui_card_geometry__view_1"]["tree"] == {"dock": "left"}


def test_the_values_view_follows_a_panel_tree_until_a_3d_view_is_used(monkeypatch):
    session = _session(monkeypatch, welllog_tree_active__log_1="/data/_wb/_frame/_gr")
    session.call.values_focus("compare", "")
    session.call.values_focus("compare", "/data/_grid/_poro")
    assert _notes(session, "focused") == [("focused", "compare", "/data/_grid/_poro")]
    _set(session, "fespp_active_panel_id", "log_1")
    assert _notes(session, "focused")[-1] == ("focused", "welllog", "/data/_wb/_frame/_gr")
    _set(session, "fespp_active_panel_id", "view_2")
    assert session.journal[-1] == ("unfocused",)
    session.core.activation.targets[("view_2", "volumetrics")] = "/data/_grid"
    assert session.unit.volumetrics_rep("view_2") == "/data/_grid"


def test_the_log_view_focus_counts_the_asks(monkeypatch):
    session = _session(monkeypatch)
    session.call.welllog_focus("log_1", "/data/_wb/_frame/_gr")
    session.call.welllog_focus("log_1", "/data/_wb/_frame/_gr")
    assert session.state.welllog_focus__log_1 == {"well": "Well A", "curve": "GR", "n": 2}
    session.call.welllog_focus("log_1", "/data/_grid")
    assert session.state.welllog_focus__log_1 is None


def test_a_family_card_brings_back_its_node_and_says_it_was_seen(monkeypatch):
    session = _session(monkeypatch, selected_paths=["/data/_wb/_frame/_gr"])
    session.call.card_in_use("tree_well", "view_1")
    assert not _notes(session, "activate")
    session.call.wire_view("view_1", session.views.get_pv_view("view_1"), "render")
    session.call.card_in_use("navigation", "view_1")
    session.call.card_in_use("tree_well", "view_1")
    (note,) = _notes(session, "activate")
    assert note[:2] == ("activate", "view_1") and note[-1] == ("tab", "well")
    session.call.card_visibility({"id": "tree_well", "visible": True}, "view_1")
    assert session.ctx.last_tree_family == "Well" and not session.core.cards.hidden("view_1", "tree_well")


def test_new_data_opens_the_default_cards_and_a_lattice_moves_the_tree_card(monkeypatch):
    session = _session(monkeypatch, has_data=False)
    session.call.wire_view("view_1", session.views.get_pv_view("view_1"), "render")
    session.call.wire_view("view_2", session.views.get_pv_view("view_2"), "render")
    session.core.cards.set("view_2", ["colormap"])
    _set(session, "ui_has_data", True)
    assert session.core.cards.keys("view_1") == ["tree"] and session.core.cards.keys("view_2") == ["colormap"]
    session.state.assembly_xml = '<data><_cube type="IjkGrid"/></data>'
    session.core.cards.set("view_2", ["tree", "colormap"])
    _set(session, "ui_cube_grid_rows", ["/data/_cube"])
    assert session.core.cards.keys("view_1") == ["tree_seismic"]
    assert session.core.cards.keys("view_2") == ["tree_seismic", "colormap"]
