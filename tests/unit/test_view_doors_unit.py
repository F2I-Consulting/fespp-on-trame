"""The doors of the views (units/view_doors) over a fake session: what the
top bar, the new view dialog, the views' tab rows and title bars, the
Synchronize camera card and the trees call keep their names; the log
frames' rows follow the assembly; "Add to Well Log view" sends a wellbore
with the logs of the node, keeps the well's other logs out and lights the
node in the log's own tree; a camera link copies the camera of the view it
starts from and refuses a view that is no open 3D view; the 3D views door
acts on 3D views alone; a new 3D view asks what it starts from, copies the
view named or opens blank; the Globe opens beside the 3D view in use; a
view's button closes it in sight and opens it else; a tab detaches and
fills the dock; the time-depth model's view turns the 3D view in use to
time; the Values view opens beside the 3D view it reads; a tree lays out
the known layouts only; the Explorer opens on the active node; a door that
fails says so."""
from contextlib import contextmanager
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine.tree import Tree
from fesviz.units.view_doors import ViewDoors
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.test_colormap_unit import Journal, State

CALLS = ["add_to_welllog", "ask_new_render_view", "camlink_follow", "camlink_toggle", "open_globe",
         "open_render_view", "open_stratigraphy", "open_time_depth", "open_values", "open_welllog",
         "open_xml_explorer", "tree_layout_set", "view_door", "view_fill", "view_float", "view_focus",
         "view_hidden_toggle"]


class Controller:
    """A trame controller: `set(name)` binds a function; the other
    controllers the doors call are noted."""

    def __init__(self, journal):
        self._journal = journal

    def set(self, name):
        def bind(function):
            setattr(self, name, function)
            return function
        return bind

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args, **kwargs: self._journal.note(name, *args, *sorted(kwargs.items()))


class Views:
    """The multi-view: its views and their kinds, every gesture noted."""

    def __init__(self, journal, **kinds):
        self.journal, self.kinds = journal, dict(kinds)
        self.shown_hidden, self.screen, self.fails = set(), set(), set()
        self.fill = SimpleNamespace(toggle=lambda title: journal.note("fill", title))

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args, **kwargs: self.journal.note(name, *args, *sorted(kwargs.items()))

    def add_view(self, kind, reference_panel_id=None):
        self.journal.note("add_view", kind, reference_panel_id)
        if kind in self.fails:
            raise RuntimeError(f"no {kind} today")
        same = [view_id for view_id, known in self.kinds.items() if known == kind]
        if same and kind in ("welllog", "globe", "stratigraphy"):
            return same[0]
        view_id = f"{kind}_{len(self.kinds) + 1}"
        self.kinds[view_id] = kind
        return view_id

    def view_ids(self):
        return list(self.kinds)

    def kind_of(self, view_id):
        return self.kinds.get(view_id, "")

    def panel_ids_of_kind(self, kind):
        return [view_id for view_id, known in self.kinds.items() if known == kind]

    def title_of(self, view_id):
        return f"3D view {view_id[-1]}"

    def hidden(self):
        return self.shown_hidden

    def on_screen(self, view_id):
        return view_id in self.screen

    @contextmanager
    def placed(self, side, beside):
        self.journal.note("placed", side, beside)
        yield


def _tree():
    """A grid; a wellbore with a log frame of two logs."""
    assembly = FakeDataAssembly()
    assembly.add_node_with_attrs("_grid", 0, title="Grid G", type="IjkGrid", typeCode="1")
    well = assembly.add_node_with_attrs("_wb", 0, title="Well A", type="Wellbore", typeCode="1")
    frame = assembly.add_node_with_attrs("_frame", well, title="LOG", type="Frame", typeCode="1")
    assembly.add_node_with_attrs("_gr", frame, title="GR", type="ContinuousProperty", typeCode="4")
    assembly.add_node_with_attrs("_rhob", frame, title="RHOB", type="ContinuousProperty", typeCode="4")
    tree = Tree(None)
    tree.set_tree(assembly)
    return tree


def _session(**values):
    """The doors over the 3D views view_1 and view_2 and the Globe globe_1."""
    journal = Journal()
    state = State(journal, **{
        "fespp_render_panels": [{"id": "view_1"}, {"id": "view_2"}, {"id": "globe_1", "globe": True}],
        "fespp_link_panels": [{"id": "view_1"}, {"id": "view_2"}, {"id": "globe_1", "globe": True}],
        "fespp_last_render_panel_id": "view_2", "view_links": {}, "selected_paths": [], **values})
    views = Views(journal, view_1="render", view_2="render", globe_1="globe")
    activation = SimpleNamespace(path=lambda view_id: {"view_2": "/data/_grid"}.get(view_id, ""))
    core = SimpleNamespace(state=state, controller=Controller(journal), ctx=SimpleNamespace(), tree=_tree(),
                           lifecycle=Lifecycle(), activation=activation, multi_view=lambda: views)

    def tick_read(paths, on_cancel=None, on_go=None):
        journal.note("tick_read", list(paths), on_cancel)
        state.selected_paths = sorted(set(state.selected_paths) | set(paths))
        on_go()
    unit = ViewDoors(core, panel_tick_read=tick_read, refresh_welllog=lambda: journal.note("refresh_welllog"),
                     xml_open_from_path=lambda path: journal.note("xml_open", path))
    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=state, journal=journal, views=views)


def _notes(session, *names):
    return [entry for entry in session.journal if entry[0] in names]


def _said(capsys):
    return capsys.readouterr().out


def test_the_calls_keep_their_names_and_the_doors_start_shut():
    session = _session()
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == CALLS
    assert [keys for keys, _watcher in session.state.watched] == [("assembly_xml",)]
    assert session.state.ui_log_frame_rows == [] and session.state.ui_newview_open is False


def test_the_log_frames_rows_follow_the_assembly():
    session = _session()
    (_keys, watcher), = session.state.watched
    watcher(assembly_xml="<data/>")
    assert session.state.ui_log_frame_rows == ["/data/_wb/_frame"]
    writes = len(session.journal)
    watcher(assembly_xml="<data/>")
    assert len(session.journal) == writes


def test_a_log_sent_joins_the_log_with_its_wellbore_alone(monkeypatch):
    session = _session(selected_paths=["/data/_wb/_frame/_rhob"])
    session.call.add_to_welllog("/data/_wb/_frame/_gr")
    assert _notes(session, "add_view")[0] == ("add_view", "welllog", None)
    assert _notes(session, "tick_read") == [("tick_read", ["/data/_wb/_frame/_gr"], None)]
    assert session.state.ui_welllog_wells == ["/data/_wb"]
    assert session.state.welllog_dropped__welllog_4 == ["/data/_wb/_frame/_rhob"]
    assert _notes(session, "welllog_tree_ticks") == [("welllog_tree_ticks", "welllog_4")]
    assert session.state.welllog_tree_active__welllog_4 == "/data/_wb/_frame/_gr"
    assert len(_notes(session, "refresh_welllog")) == 2


def test_a_well_sent_again_takes_its_other_logs_and_selected_reads_only_the_node():
    session = _session(selected_paths=["/data/_wb/_frame/_rhob", "/data/_wb/_frame/_gr"],
                       ui_welllog_wells=["/data/_wb"])
    session.views.kinds["log_9"] = "welllog"
    session.state.welllog_dropped__log_9 = ["/data/_wb/_frame/_rhob"]
    session.call.add_to_welllog("/data/_wb/_frame", True)
    assert _notes(session, "tick_read") == [("tick_read", ["/data/_wb/_frame"], None)]
    assert session.state.welllog_dropped__log_9 == []
    assert _notes(session, "welllog_tree_ticks") == [("welllog_tree_ticks", "log_9")]
    assert session.state.ui_welllog_wells == ["/data/_wb"]
    # a node of no wellbore goes as it is; nothing at all, nothing
    session.call.add_to_welllog("/data/_grid", True)
    assert session.state.ui_welllog_wells == ["/data/_wb", "/data/_grid"]
    count = len(session.journal)
    session.call.add_to_welllog("")
    assert len(session.journal) == count


def test_a_camera_link_copies_the_camera_and_refuses_a_globe(capsys):
    session = _session()
    session.call.camlink_toggle("view_1", "globe_1")
    assert "is not an open 3D view" in _said(capsys) and session.state.view_links == {}
    session.call.camlink_toggle("view_1", "view_2")
    assert session.state.view_links == {"view_1": ["view_2"], "view_2": ["view_1"]}
    assert _notes(session, "apply_camera_links", "set_zscale_now", "copy_camera") == [
        ("apply_camera_links",), ("set_zscale_now", 1.0, "view_1"), ("copy_camera", "view_1", "view_2")]
    session.call.camlink_toggle("view_1", "view_2")
    assert session.state.view_links == {} and len(_notes(session, "copy_camera")) == 1


def test_a_view_of_its_own_follows_the_3d_view_used_last_or_lets_go(capsys):
    session = _session(fespp_last_render_panel_id="globe_1", ui_scale_z__view_1=2.0)
    session.call.camlink_follow("strati_1")
    assert session.state.view_links == {"strati_1": ["view_1"], "view_1": ["strati_1"]}
    assert _notes(session, "set_zscale_now", "copy_camera") == [("set_zscale_now", 2.0, "view_1"),
                                                                ("copy_camera", "view_1", "strati_1")]
    session.call.camlink_follow("strati_1")
    assert session.state.view_links == {} and len(_notes(session, "copy_camera")) == 1
    empty = _session(fespp_render_panels=[{"id": "globe_1", "globe": True}])
    empty.call.camlink_follow("strati_1")
    assert "no 3D view of the data" in _said(capsys) and empty.state.view_links == {}


def test_the_3d_views_door_acts_on_3d_views_alone(capsys):
    session = _session()
    session.views.shown_hidden.add("view_2")
    session.call.view_focus("globe_1")
    session.call.view_hidden_toggle("globe_1")
    session.call.view_focus("view_1")
    session.call.view_hidden_toggle("view_2")
    session.call.view_hidden_toggle("view_1")
    assert _notes(session, "focus_panel", "show_panel", "hide_panel") == [
        ("focus_panel", "view_1"), ("show_panel", "view_2"), ("hide_panel", "view_1")]
    said = _said(capsys)
    assert "3D view 1 active" in said and "3D view 2 shown again" in said and "3D view 1 hidden" in said


def test_a_new_3d_view_asks_copies_or_opens_blank(capsys):
    session = _session(ui_scale_z__view_2=3.0)
    session.call.ask_new_render_view()
    assert session.state.ui_newview_open is True and not _notes(session, "add_view")
    session.call.open_render_view("view_2")
    assert session.state.ui_newview_open is False
    assert _notes(session, "add_view", "set_zscale_now", "inherit_eyes", "copy_camera") == [
        ("add_view", "render", "view_2"), ("set_zscale_now", 3.0, "render_4"), ("inherit_eyes", "render_4", "view_2"),
        ("copy_camera", "view_2", "render_4")]
    session.call.open_render_view("globe_1")
    assert _notes(session, "add_view")[-1] == ("add_view", "render", None) and len(_notes(session, "copy_camera")) == 1
    session.views.fails.add("render")
    session.call.open_render_view("view_1")
    assert "[fespp] open render view error: no render today" in _said(capsys)
    blank = _session()
    blank.views.kinds = {"globe_1": "globe"}
    blank.call.ask_new_render_view()
    assert _notes(blank, "add_view") == [("add_view", "render", None)] and blank.state.ui_newview_open is False


def test_the_globe_opens_beside_the_3d_view_in_use_and_says_a_failure(capsys):
    session = _session(fespp_last_render_panel_id="view_9")
    session.call.open_globe()
    session.state.fespp_last_render_panel_id = "view_2"
    session.call.open_globe()
    assert _notes(session, "add_view") == [("add_view", "globe", "view_1"), ("add_view", "globe", "view_2")]
    session.views.fails.add("globe")
    session.call.open_globe()
    assert "[fespp] open globe view error: no globe today" in _said(capsys)


def test_a_view_button_closes_its_view_in_sight_and_opens_it_else():
    session = _session()
    session.views.kinds["values_7"] = "values"
    session.call.view_door("values")
    assert _notes(session, "open_values", "placed", "add_view")[:1] == [("placed", "right", "view_2")]
    session.views.screen.add("values_7")
    session.call.view_door("values")
    assert _notes(session, "remove_panel") == [("remove_panel", "values_7")]
    session.call.view_door("nothing")
    session.call.view_door("calculator")
    assert _notes(session, "open_calculator") == [("open_calculator",)]


def test_a_tab_detaches_anchors_and_fills_the_dock():
    session = _session(ui_floating_views=["view_2"])
    session.call.view_float("view_1", 800, 600)
    session.call.view_float("view_2", 800, 600)
    session.call.view_float("view_2", 800, 600, 10, 20)
    session.call.view_fill("3D view 2")
    assert _notes(session, "detach_panel", "anchor_panel", "fill") == [
        ("detach_panel", "view_1", 800, 600), ("anchor_panel", "view_2"), ("detach_panel", "view_2", 800, 600, 10, 20),
        ("fill", "3D view 2")]


def test_the_model_view_turns_the_3d_view_in_use_to_time_and_shows_the_model(capsys):
    session = _session()
    session.call.open_time_depth()
    assert _notes(session, "add_view") == [("add_view", "timedepth", None)]
    session.core.ctx.view_domain_set = lambda view_id, domain: session.journal.note("domain", view_id, domain)
    session.core.ctx.time_depth_show = lambda view_id: session.journal.note("show", view_id)
    session.call.open_time_depth()
    assert _notes(session, "domain", "show") == [("domain", "view_2", "time"), ("show", "view_2")]
    assert "the time-depth model's view opened, 3D view in use view_2" in _said(capsys)


def test_a_tree_lays_out_known_layouts_and_the_explorer_opens_on_the_active_node():
    session = _session()
    session.call.tree_layout_set("kind", "view_1")
    session.call.tree_layout_set("by_size", "view_1")
    session.call.tree_layout_set("flat")
    assert session.state.ui_tree_layout__view_1 == "kind" and len(_notes(session, "state")) == 3
    session.call.open_xml_explorer()
    session.state.fespp_render_panels = []
    session.call.open_xml_explorer()
    assert _notes(session, "xml_open") == [("xml_open", "/data/_grid"), ("xml_open", "")]


def test_the_stratigraphy_and_the_log_view_doors(capsys):
    session = _session()
    session.call.open_stratigraphy()
    session.call.open_welllog()
    session.call.open_welllog()
    assert _notes(session, "add_view", "ensure_stratigraphy") == [
        ("add_view", "stratigraphy", None), ("ensure_stratigraphy",), ("add_view", "welllog", None),
        ("add_view", "welllog", None)]
    session.views.fails.update({"stratigraphy", "welllog"})
    session.call.open_stratigraphy()
    session.call.open_welllog()
    assert len(_notes(session, "ensure_stratigraphy")) == 1
    said = _said(capsys)
    assert "open stratigraphy view error: no stratigraphy today" in said
    assert "open well-log view error: no welllog today" in said
