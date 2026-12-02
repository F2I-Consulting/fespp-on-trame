"""What a load sets off (units/load_reactions) over the fake world of
tests/unit/fake_load_family: its watches and its key keep their names; a
load puts the veil up, reads and takes it down, the picks and the weights
forgotten; a step of a stepped read goes without the veil; the eyes of the
new ticks open in the 3D view in use and those of the unticked rows close;
an unreadable property, an object with no extent and a trajectory without a
point are said once; the wellheads go to the first plain view; the new reps
are born visible once and each scene follows, its isolates of a block gone
dropped, a Globe reading the CRS; an unload gives memory back; a failed load
says so; the ETP trace says what each view shows."""
import sys
from types import SimpleNamespace

import pytest

from fesviz.app.views import per_view_state
from fesviz.engine import cell_weights
from fesviz.engine import data_load
from fesviz.engine import etp_debug
from fesviz.engine import extent
from fesviz.engine import memory
from fesviz.engine import node_facts
from fesviz.units import load_reactions as load_reactions_module
from fesviz.units.load_reactions import LoadReactions, solid_rgb
from tests.unit import fake_load_family as family
from tests.unit.fake_slicer_family import lent
from tests.unit.test_osdu_etp_unit import Messages


def make_load_reactions(core, *, globe, panel_reads, progressive, push_slicer_state, push_threshold_state,
                        rep_path_of, view):
    """The unit under test as boot makes it."""
    return LoadReactions(core, globe=globe, panel_reads=panel_reads, progressive=progressive,
                         push_slicer_state=push_slicer_state, push_threshold_state=push_threshold_state,
                         rep_path_of=rep_path_of, view=view)


class Scene:
    """A 3D view's composite: its entries, what it shows once reconciled,
    each call journaled."""

    def __init__(self, journal, view_id):
        self.journal, self.view_id, self.epsg = journal, view_id, ""
        self.entries, self.shown = {}, set()

    def prune(self, selectors):
        self.journal.append(("scene.prune", self.view_id, sorted(selectors)))
        self.entries = {selector: entry for selector, entry in self.entries.items() if selector in selectors}

    def ensure_entry(self, selector):
        return self.entries.setdefault(selector, SimpleNamespace(solid_rgb=None))

    def set_epsg(self, epsg):
        self.journal.append(("scene.set_epsg", self.view_id, epsg))
        self.epsg = epsg

    def reconcile(self):
        self.journal.append(("scene.reconcile", self.view_id, sorted(self.entries)))
        self.shown = set(self.entries)

    def shown_selectors(self):
        return set(self.shown)


@pytest.fixture
def world(monkeypatch, tmp_path):
    """The world, the unit made; the reader, the extent checks, the memory
    and the ETP trace faked; the loaded reps what `world.reads` gives."""
    world = family.core(monkeypatch, selected_paths=[], fespp_data_selectors=[])
    journal = world.journal
    family.temp_dir(monkeypatch, tmp_path)
    world.messages, world.flat, world.pointless, world.tracing = Messages(), [], [], False
    world.reads = lambda selectors: [rep for rep in (node_facts.rep_path_for(world.tree, path) for path in selectors)
                                     if rep]

    def run(state, controller, server, active, tree, collector, etp_connector, source_registry, **hooks):
        journal.append(("data_load.run", list(state.fespp_data_selectors or []), getattr(active, "name", active)))
        if world.reads is None:
            raise RuntimeError("the reader stopped")
        state.ui_loaded_rep_paths = list(dict.fromkeys(world.reads(state.fespp_data_selectors or [])))
    monkeypatch.setattr(data_load, "run", run)
    monkeypatch.setattr(load_reactions_module, "capture_vtk_messages", world.messages.capture)
    monkeypatch.setattr(load_reactions_module, "pvsimple", SimpleNamespace(GetActiveView=lambda: None))
    monkeypatch.setattr(cell_weights, "clear", lambda: journal.append(("cell_weights.clear",)))
    monkeypatch.setattr(extent, "no_extent_paths", lambda collection, selected: [
        (path, title) for path, title in world.flat if path in selected])
    monkeypatch.setattr(extent, "pointless_paths", lambda collection, trajectories: [
        (path, title) for path, title in world.pointless if path in trajectories])
    monkeypatch.setattr(memory, "give_back", lambda: journal.append(("memory.give_back",)) or (900.0, 600.0))
    monkeypatch.setattr(load_reactions_module.asyncio, "get_event_loop", lambda: SimpleNamespace(
        call_later=lambda delay, function, *args: journal.append(("call_later", delay) + args)))
    monkeypatch.setattr(etp_debug, "enabled", lambda: world.tracing)
    monkeypatch.setattr(etp_debug, "etp_debug", lambda text: journal.append(("trace", text)))
    world.ctx.blockscope_scenes = {view_id: Scene(journal, view_id) for view_id in family.VIEWS}
    world.globe = SimpleNamespace(scenes={}, detect_crs=lent(journal, "detect_crs", {"epsg": 32631}),
                                  frame_first=lent(journal, "frame_first", True),
                                  refresh_marks=lent(journal, "refresh_marks"), push_state=lent(journal, "push_state"),
                                  scene_of=lambda view_id: world.globe.scenes.get(view_id))
    world.panel_reads, world.progressive = set(), {"gen": 0, "stepping": False}
    world.boot_view = SimpleNamespace(name="the boot view", Representations=[SimpleNamespace(Visibility=1)])
    make_load_reactions(world, globe=world.globe, panel_reads=world.panel_reads, progressive=world.progressive,
                        push_slicer_state=lent(journal, "push_slicer_state"),
                        push_threshold_state=lent(journal, "push_threshold_state"),
                        rep_path_of=lambda path: node_facts.rep_path_for(world.tree, path), view=world.boot_view)
    world.state.flush()
    journal.clear()
    return world


def paths(world, *names):
    return [world.paths[name] for name in names]


def load(world, *names):
    """The rows `names` ticked and read, as the read of the selection writes them."""
    world.state.selected_paths = paths(world, *names)
    world.state.fespp_data_selectors = paths(world, *names)
    world.state.flush()


def eyes(world, view_id):
    return getattr(world.state, f"visible_paths__{view_id}", None)


def dispatched(world):
    return [args for name, args, _kwargs in world.journal.of("controller") if name == "on_eye_changed"]


def test_its_watches_and_its_key_keep_their_names(monkeypatch):
    assert LoadReactions.watches == (("fespp_data_selectors", "_on_selectors"),
                                     ("ui_loaded_array_paths", "_on_loaded_arrays"),
                                     ("ui_loaded_rep_paths", "_on_loaded_reps"))
    assert LoadReactions.owned_keys == {"ui_empty_geometry": {}}
    fresh = family.core(monkeypatch)
    globe = SimpleNamespace(detect_crs=None, frame_first=None, refresh_marks=None, scene_of=None, push_state=None)
    make_load_reactions(fresh, globe=globe, panel_reads=set(), progressive={}, push_slicer_state=None,
                        push_threshold_state=None, rep_path_of=None, view=None)
    assert fresh.state.ui_empty_geometry == {}
    assert [keys for keys, _watcher in fresh.state.watchers] == [
        ("fespp_data_selectors",), ("ui_loaded_array_paths",), ("ui_loaded_rep_paths",)]


def test_a_load_puts_the_veil_up_reads_and_takes_it_down(world):
    load(world, "G", "PORO")
    journal = world.journal
    start = journal.index(("cell_weights.clear",))
    assert journal[start:start + 6] == [
        ("cell_weights.clear",), ("forget_picks",), ("state", "ui_nav_has_pick__view_1", False),
        ("state", "ui_nav_has_pick__view_2", False), ("rebind_clone_inputs",),
        ("state", "view_loading_message", "Loading 2 checked items…")]
    assert journal[start + 6:start + 9] == [("state", "ui_loading", True), ("flush",),
                                            ("data_load.run", paths(world, "G", "PORO"), "the boot view")]
    assert journal.state("ui_loading") == [True, False]
    assert world.ctx.load_generation == 1, "the debounced callbacks of the last load go stale"
    load(world, "G")
    assert journal.state("view_loading_message")[-1] == "Unloading 1 item…"


def test_a_step_of_a_stepped_read_goes_without_the_veil(world):
    world.progressive["stepping"] = True
    load(world, "S1")
    assert world.journal.state("ui_loading") == [False]
    assert world.journal.state("view_loading_message") == ["Loading 1 checked item…"]


def test_the_eyes_of_new_ticks_open_in_the_view_in_use_and_unticked_ones_close(world):
    world.state["visible_paths__view_2"] = paths(world, "S1")
    world.panel_reads.add(world.paths["PERM"])
    load(world, "G", "PORO", "PERM", "C", "S2")
    assert eyes(world, "view_1") == paths(world, "G", "PORO", "S2"), "a folder and a panel's read stay closed"
    assert eyes(world, "view_2") == [], "an unticked row loses its eye"
    assert [args[0] for args in dispatched(world)].count("view_1") >= 1
    assert ("eyes.invalidate",) in world.journal
    world.state["visible_paths__view_1"] = paths(world, "G")
    load(world, "G", "PORO", "PERM", "C", "S2")
    assert eyes(world, "view_1") == paths(world, "G"), "an eye closed by the reader stays closed"


def test_the_view_in_use_is_a_3d_view_or_none(world):
    world.state.fespp_active_panel_id = "compare_1"
    world.state.fespp_last_render_panel_id = "view_2"
    load(world, "S1")
    assert eyes(world, "view_2") == paths(world, "S1") and not eyes(world, "view_1")
    world.state.fespp_render_panels = []
    load(world, "S1", "S2")
    assert eyes(world, "view_2") == paths(world, "S1"), "no 3D view known: no eye opens"


def test_a_property_the_reader_could_not_read_is_said_once(world, monkeypatch):
    uuid = family.UUID["PORO"]
    world.messages.say(f"Error when initialize uuid: {uuid}\nThe HDF5 file /data/poro.h5 does not exist.",
                       level="error")
    load(world, "G", "PORO")
    said = ("PORO could not be read: poro.h5 is missing — import it too, then untick and tick the property again.")
    assert world.state.load_error == said and ("dirty", ("load_error",)) in world.journal
    world.journal.clear()

    def run(state, *args, **hooks):
        state.load_error = "The render failed."
    world.messages.say(f"Error when initialize uuid: {uuid}", level="error")
    monkeypatch.setattr(data_load, "run", run)
    load(world, "G", "PORO", "PERM")
    assert world.state.load_error == "The render failed.", "what the load said stands"


def test_an_object_with_no_extent_is_said_once_per_tick(world):
    world.flat = [(world.paths["S1"], "S1")]
    load(world, "S1")
    assert world.state.ui_empty_geometry == {world.paths["S1"]: "S1"}
    assert world.state.load_error == extent.note(["S1"])
    world.state.load_error = ""
    load(world, "S1", "S2")
    assert world.state.load_error == "", "said once while it stays ticked"
    load(world, "S2")
    load(world, "S1", "S2")
    assert world.state.load_error == extent.note(["S1"]), "ticked again, said again"


def test_a_trajectory_read_without_a_point_has_no_head_and_is_said(world):
    world.pointless = [(world.paths["T"], "T")]
    load(world, "T", "F1", "GR")
    assert world.journal.of("sync_wellheads")[-1] == ([], "view_1", "view_1")
    assert world.state.ui_empty_geometry == {world.paths["T"]: "T"}
    assert world.state.load_error == extent.pointless_note(["T"])
    world.pointless = []
    load(world, "T", "F1", "GR", "RHOB")
    trajectory = world.tree.find_node_id(world.paths["T"])
    assert world.journal.of("sync_wellheads")[-1] == ([trajectory], "view_1", "view_1")


def test_the_wellheads_go_to_the_first_plain_view_never_a_globe(world):
    world.views.kinds["view_1"] = "globe"
    load(world, "T")
    trajectory = world.tree.find_node_id(world.paths["T"])
    assert world.journal.of("sync_wellheads")[-1] == ([trajectory], "view_2", "view_2")
    assert eyes(world, "view_1") == paths(world, "T"), "the eyes are born in the Globe in use"


def test_new_reps_are_born_visible_once_and_each_scene_follows(world):
    world.state.solid_color_by_rep = {world.paths["G"]: "#ff8000ff", world.paths["S1"]: "#zz"}
    world.panel_reads.add(world.paths["S2"])
    world.state.ui_loaded_rep_paths = paths(world, "G", "S1", "S2")
    world.state.flush()
    assert eyes(world, "view_1") == paths(world, "G", "S1"), "a panel's read is born hidden"
    assert ("index.refresh",) in world.journal and ("eyes.invalidate",) in world.journal
    scene = world.ctx.blockscope_scenes["view_1"]
    assert scene.entries[world.paths["G"]].solid_rgb == (1.0, 128 / 255, 0.0)
    assert scene.entries[world.paths["S1"]].solid_rgb is None
    assert world.journal.of("lent").count(("frame_first", ("view_1",), {})) == 1
    assert per_view_state.FRAMED == {"view_1", "view_2"}
    world.state["visible_paths__view_1"] = paths(world, "G")
    world.state.ui_loaded_rep_paths = paths(world, "G", "S1", "S2", "T")
    world.state.flush()
    assert eyes(world, "view_1") == paths(world, "G", "T"), "only the new rep opens"
    assert world.journal.of("lent").count(("frame_first", ("view_1",), {})) == 1, "framed once"
    assert ("scene.prune", "view_2", sorted(paths(world, "G", "S1", "S2", "T"))) in world.journal


def test_an_isolate_of_a_block_no_longer_loaded_goes_and_a_globe_reads_the_crs(world):
    dropped = []
    world.ctx.grid_isolates[("view_1", world.paths["G"])] = SimpleNamespace(set_node_id=dropped.append)
    world.ctx.grid_hide_nan[("view_1", world.paths["G"])] = "PORO"
    world.globe.scenes["view_2"] = "the Earth"
    world.state.ui_loaded_rep_paths = paths(world, "S1")
    world.state.flush()
    assert world.ctx.grid_isolates == {} and world.ctx.grid_hide_nan == {} and dropped == [None]
    assert ("lent", "push_slicer_state", ("view_1",), {}) in world.journal
    assert ("lent", "push_threshold_state", ("view_1", None), {}) in world.journal
    assert ("scene.set_epsg", "view_2", 32631) in world.journal
    assert not [entry for entry in world.journal if entry[:2] == ("scene.set_epsg", "view_1")]


def test_an_unload_gives_memory_back_now_and_once_the_views_followed(world, capsys):
    load(world, "S1", "S2", "G")
    assert ("memory.give_back",) not in world.journal
    load(world, "S1")
    assert world.journal.count(("memory.give_back",)) == 1
    assert ("call_later", 3.0, "once the views followed") in world.journal
    assert "[fespp] memory: 900 -> 600 MiB given back after the unload" in capsys.readouterr().err


def test_a_failed_load_says_so_and_stops_there(world, capsys):
    world.reads = None
    load(world, "G")
    assert world.journal.state("ui_loading") == [True, False]
    assert "[fespp] data_load error: the reader stopped" in capsys.readouterr().err
    assert dispatched(world) == [] and ("eyes.invalidate",) not in world.journal


def test_the_etp_trace_says_what_each_view_shows(world):
    world.tracing = True
    shown = SimpleNamespace(Visibility=1, Input=SimpleNamespace(
        SMProxy=SimpleNamespace(GetLogNameOrDefault=lambda: "the grid"),
        GetDataInformation=lambda: SimpleNamespace(GetNumberOfCells=lambda: 8, GetBounds=lambda: [0.04] * 6)))
    world.views.pv_views["view_1"].Representations = [shown, SimpleNamespace(Visibility=0)]
    load(world, "G")
    traces = [text for (text,) in world.journal.of("trace")]
    assert "post-load: view view_1 reps=2 visible=1 cam=[0.0, 0.0, 1.0]" in traces
    assert "    visible in view_1: input=the grid cells=8 bounds=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0]" in traces
    assert traces[-1] == "post-load: BOOT view reps=1 visible=1"
    world.tracing = False
    world.journal.clear()
    load(world, "G", "PORO")
    assert [text for (text,) in world.journal.of("trace") if "view view_1" in text] == []


def test_loaded_arrays_drop_the_weights_and_a_solid_colour_is_read_once(world):
    world.state.ui_loaded_array_paths = paths(world, "PORO")
    world.state.flush()
    assert world.journal == [("state", "ui_loaded_array_paths", paths(world, "PORO")), ("flush",),
                             ("cell_weights.clear",)]
    assert solid_rgb("#00ff0080") == (0.0, 1.0, 0.0) and solid_rgb("") is None and solid_rgb("#12") is None
    assert solid_rgb("#gg0000") is None
    assert sys.modules["fesviz.engine.io.temp_dir"].temp_dir
