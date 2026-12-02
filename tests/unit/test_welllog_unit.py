"""The Well log view's server side (units/welllog) over a fake session: what
its tree and its panel call and the state it follows keep their names; a tick
in its tree holds the wellbore of what it names and reads it, an untick under
a well the log keeps drops that curve alone and unloads nothing, a read
refused takes the boxes off again; the curves other features add reach the
payload, a failing provider adding none; each log view's payload is written
under its own key, its cutoffs and its flattening applied, without the
samples only the statistics read."""
from types import SimpleNamespace

import pytest

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.scene.panel_trees import PanelTrees
from fesviz.engine import welllog_dispatch
from fesviz.engine.tree import Tree
from fesviz.engine.utils import csv_export
from fesviz.units.welllog import WellLog
from tests.unit.fake_assembly import FakeDataAssembly


class _Controller:
    """A trame controller as a unit uses it: `set(name)` binds a function,
    read back as an attribute; what the log asks of other features is kept
    in `calls`."""

    def __init__(self):
        self.calls = []

    def set(self, name):
        def bind(function):
            setattr(self, name, function)
            return function
        return bind

    def ensure_stratigraphy(self):
        self.calls.append("ensure_stratigraphy")

    def detect_crs(self, domain, loaded):
        self.calls.append(("detect_crs", domain, loaded))
        return {"unit": "m"}

    def highlight_rep(self, path):
        self.calls.append(("highlight_rep", path))


class _State(SimpleNamespace):
    """A trame state: names read and written at once, as attributes or as
    items; `change` keeps who watches which keys, in order."""

    def __setitem__(self, key, value):
        setattr(self, key, value)

    def __getitem__(self, key):
        return getattr(self, key, None)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function.__name__))
            return function
        return bind


class _Views:
    """The multi-view: the log views open and their tabs."""

    def __init__(self, *panel_ids):
        self.panel_ids = list(panel_ids)

    def panel_ids_of_kind(self, kind):
        return list(self.panel_ids) if kind == "welllog" else []

    def title_of(self, panel_id):
        return f"Log view {panel_id}"


def _tree():
    """Wellbores A (a frame of two logs, GR and RHOB, and a trajectory) and B
    (a frame of one log, GR) in a folder, and a grid of no well: the tree and
    {name: path}."""
    assembly = FakeDataAssembly()
    folder = assembly.add_node_with_attrs("_wells", 0, title="Wells", type="WellboreFolder")
    paths = {"folder": assembly.GetNodePath(folder)}
    for well, logs in (("A", ("GR", "RHOB")), ("B", ("GR",))):
        wellbore = assembly.add_node_with_attrs(f"_wb{well}", folder, title=well, type="Wellbore")
        frame = assembly.add_node_with_attrs(f"_frame{well}", wellbore, title="LOG", type="Frame")
        paths[well], paths[f"frame{well}"] = assembly.GetNodePath(wellbore), assembly.GetNodePath(frame)
        for log in logs:
            node_id = assembly.add_node_with_attrs(f"_{log}{well}", frame, title=log, type="ContinuousProperty")
            paths[f"{log}{well}"] = assembly.GetNodePath(node_id)
    trajectory = assembly.add_node_with_attrs("_trajA", assembly.FindFirstNodeWithName("_wbA"), title="A",
                                              type="Trajectory")
    paths["trajA"] = assembly.GetNodePath(trajectory)
    paths["grid"] = assembly.GetNodePath(assembly.add_node_with_attrs("_grid", 0, title="Grid G", type="IjkGrid"))
    return Tree(assembly), paths


def _session(read=True):
    """The log over `_tree`, the log view `welllog_1` open. A panel's tick
    reads what it names into `selected_paths` and the log takes it in; with
    `read` False the read is refused. (the unit, core, paths, what was
    asked: reads, words said, work deferred)."""
    tree, paths = _tree()
    state = _State(watchers=[], selected_paths=[], ui_strati_columns=["column"])
    asked = SimpleNamespace(reads=[], said=[], deferred=[])

    def panel_tick_read(want, on_cancel=None, on_go=None):
        asked.reads.append(list(want))
        if not read:
            on_cancel()
            return
        state.selected_paths = list(state.selected_paths) + [path for path in want
                                                             if path not in state.selected_paths]
        on_go()

    views = _Views("welllog_1")
    core = SimpleNamespace(
        state=state, controller=_Controller(), ctx=SimpleNamespace(), tree=tree, source_registry="sources",
        lifecycle=Lifecycle(), multi_view=lambda: views, panel_trees=PanelTrees())
    well_log = WellLog(core, defer=lambda name, function: asked.deferred.append((name, function)),
                       display_title=lambda path, fallback: tree.find_title(tree.find_node_id(path)) or fallback,
                       panel_tick_read=panel_tick_read, say=asked.said.append)
    return well_log, core, paths, asked


def _built(monkeypatch, fails=False):
    """welllog_dispatch.build_payload replaced: what it was asked, kept in
    the list returned; one well, its samples for the statistics in `_full`."""
    built = []

    def build_payload(tree, source_registry, wells, selected_paths, **options):
        if fails:
            raise ValueError("unreadable frame")
        built.append((wells, selected_paths, options))
        return {"wells": [{"name": "A", "curves": ["GR"], "_full": {"GR": [[60.0, 1.0, 1.0]]}}],
                "markers": [], "flattenOn": None}

    monkeypatch.setattr(welllog_dispatch, "build_payload", build_payload)
    return built


# ---- the names ---------------------------------------------------------------------

def test_what_the_tree_and_the_panel_call_and_the_state_followed_keep_their_names():
    _well_log, core, _paths, _asked = _session()
    assert sorted(name for name in vars(core.controller) if name != "calls") == [
        "refresh_welllog", "welllog_tree_action", "welllog_tree_ticks", "welllog_tree_wells"]
    assert core.state.watchers == [
        (("ui_welllog_wells", "selected_paths", "ui_loaded_rep_paths", "ui_strati_columns"), "_on_welllog_inputs")]
    assert not any(core.lifecycle.subscribers(event) for event in EVENTS)
    assert core.state.ui_welllog_wells == []
    # the log in the panels' one grammar
    assert core.panel_trees.kinds() == ["welllog"]
    assert core.panel_trees.title("welllog", "welllog_1") == "Log view welllog_1"


# ---- a tick, an untick -------------------------------------------------------------

def test_a_tick_on_a_log_holds_its_wellbore_and_that_log_alone():
    well_log, core, paths, asked = _session()
    well_log.welllog_tree_wells("welllog_1", [paths["GRA"]])
    assert asked.reads == [[paths["GRA"]]], "the log ticked is read"
    assert core.state.ui_welllog_wells == [paths["A"]]
    # a well brought in by one of its logs brings that one: its other log stays out of this log
    assert core.state.welllog_dropped__welllog_1 == [paths["RHOBA"]]
    assert [name for name, _function in asked.deferred] == ["welllog"]


def test_an_untick_under_a_well_kept_drops_that_curve_alone_and_unloads_nothing():
    well_log, core, paths, _asked = _session()
    core.state.ui_welllog_wells = [paths["A"]]
    core.state.selected_paths = [paths["trajA"], paths["frameA"], paths["GRA"], paths["RHOBA"]]
    well_log.welllog_tree_ticks("welllog_1")
    ticks = core.state.welllog_tree_selected__welllog_1
    assert ticks == [paths["A"], paths["trajA"], paths["frameA"], paths["GRA"], paths["RHOBA"]]
    well_log.welllog_tree_wells("welllog_1", [tick for tick in ticks if tick != paths["GRA"]])
    assert core.state.ui_welllog_wells == [paths["A"]]
    assert core.state.welllog_dropped__welllog_1 == [paths["GRA"]]
    assert paths["GRA"] in core.state.selected_paths, "unticking in the log's tree unloads nothing"
    # the tree's boxes are what the log holds
    assert core.state.welllog_tree_selected__welllog_1 == [paths["A"], paths["trajA"], paths["frameA"],
                                                         paths["RHOBA"]]


def test_the_server_s_own_rewrite_coming_back_is_no_gesture():
    well_log, core, paths, asked = _session()
    core.state.ui_welllog_wells = [paths["A"]]
    core.state.selected_paths = [paths["GRA"]]
    well_log.welllog_tree_ticks("welllog_1")
    well_log.welllog_tree_wells("welllog_1", list(reversed(core.state.welllog_tree_selected__welllog_1)))
    assert asked.reads == [] and getattr(core.state, "welllog_dropped__welllog_1", None) is None


def test_a_tick_on_a_folder_holds_every_wellbore_under_it():
    well_log, core, paths, _asked = _session()
    well_log.welllog_tree_wells("welllog_1", [paths["folder"]])
    assert core.state.ui_welllog_wells == [paths["A"], paths["B"]]


def test_a_tick_that_stands_for_no_wellbore_says_so():
    well_log, core, paths, asked = _session()
    well_log.welllog_tree_wells("welllog_1", [paths["grid"]])
    assert asked.said == ["Grid G holds no wellbore — this log correlates wellbores."]
    assert core.state.ui_welllog_wells == []


def test_a_read_refused_takes_the_boxes_off_again():
    well_log, core, paths, _asked = _session(read=False)
    core.state.ui_welllog_wells = [paths["A"]]
    core.state.selected_paths = [paths["GRA"]]
    well_log.welllog_tree_ticks("welllog_1")
    # the reader ticks B: its box is on before the read is asked
    core.state.welllog_tree_selected__welllog_1 = [paths["A"], paths["GRA"], paths["B"]]
    well_log.welllog_tree_wells("welllog_1", core.state.welllog_tree_selected__welllog_1)
    assert core.state.ui_welllog_wells == [paths["A"]], "nothing is held before the read goes ahead"
    assert core.state.welllog_tree_selected__welllog_1 == [paths["A"], paths["GRA"]]


def test_an_eye_in_the_log_s_tree_holds_the_wellbore_and_reads_nothing():
    _well_log, core, paths, asked = _session()
    core.panel_trees.eye("welllog", "welllog_1", [paths["B"]], on=True)
    assert core.state.ui_welllog_wells == [paths["B"]] and asked.reads == []


def test_the_menu_takes_a_wellbore_out_with_everything_under_it():
    well_log, core, paths, asked = _session()
    core.state.ui_welllog_wells = [paths["A"], paths["B"]]
    core.state.selected_paths = [paths["GRA"], paths["GRB"]]
    well_log.welllog_tree_ticks("welllog_1")
    well_log.welllog_tree_action("welllog_1", {"action": "welllog-remove", "path": paths["A"]})
    assert asked.reads == [[paths["B"], paths["GRB"]]]
    assert core.state.ui_welllog_wells == [paths["B"]]
    well_log.welllog_tree_action("welllog_1", {"action": "highlight-3d", "path": paths["B"]})
    assert core.controller.calls == [("highlight_rep", paths["B"])]


# ---- the payload -------------------------------------------------------------------

def test_the_payload_of_a_log_view_is_written_under_its_own_key(monkeypatch):
    well_log, core, paths, asked = _session()
    built = _built(monkeypatch)
    heard = []
    core.ctx.welllog_listeners = [lambda panel_id, payload: heard.append((panel_id, payload))]
    core.state.ui_welllog_wells = [paths["A"]]
    core.state.selected_paths = [paths["GRA"], paths["RHOBA"]]
    core.state.welllog_dropped__welllog_1 = [paths["RHOBA"]]
    core.state.welllog_flatten__welllog_1 = "Top Hugin"
    well_log.refresh_welllog()
    assert [name for name, _function in asked.deferred] == ["welllog"] and built == [], "built one turn later"
    asked.deferred[0][1]()
    payload = core.state.welllog_data__welllog_1
    # the samples the statistics read stay on the server
    assert payload == {"wells": [{"name": "A", "curves": ["GR"]}], "markers": [], "flattenOn": "Top Hugin",
                       "csv": csv_export.EMPTY_PAYLOAD}
    # what the log draws: the read curves its tree has not taken out
    assert built == [([paths["A"]], [paths["GRA"]],
                      {"strati_columns": ["column"], "synthetics": [], "depth_crs": {"unit": "m"}})]
    assert heard == [("welllog_1", payload)]
    assert core.controller.calls == ["ensure_stratigraphy", ("detect_crs", "depth", True)]


def test_a_log_view_applies_its_own_cutoffs(monkeypatch):
    well_log, core, paths, _asked = _session()
    _built(monkeypatch)
    rules = [{"curve": "GR", "op": "<", "value": 75}]
    monkeypatch.setattr(welllog_dispatch, "with_cutoffs", lambda payload, cutoffs: dict(payload, pay=cutoffs))
    core.state.ui_welllog_wells = [paths["A"]]
    core.state.welllog_cutoffs__welllog_1 = rules
    well_log._refresh_welllog_now()
    assert core.state.welllog_data__welllog_1["pay"] == rules


def test_the_curves_other_features_add_reach_the_payload_a_failing_one_adding_none(monkeypatch):
    well_log, core, paths, _asked = _session()
    built = _built(monkeypatch)

    def failing():
        raise RuntimeError("no grid read")

    core.ctx.welllog_curve_providers = [lambda: [{"name": "PORO from grid"}], failing, lambda: None]
    core.state.ui_welllog_wells = [paths["A"]]
    well_log._refresh_welllog_now()
    assert built[0][2]["synthetics"] == [{"name": "PORO from grid"}]


@pytest.mark.parametrize("panels, fails", [((), False), (("welllog_1",), True)])
def test_no_log_view_or_a_payload_not_built_writes_nothing(monkeypatch, panels, fails):
    well_log, core, paths, _asked = _session()
    built = _built(monkeypatch, fails=fails)
    core.multi_view().panel_ids = list(panels)
    core.state.ui_welllog_wells = [paths["A"]]
    well_log._refresh_welllog_now()
    assert built == [] and getattr(core.state, "welllog_data__welllog_1", None) is None
