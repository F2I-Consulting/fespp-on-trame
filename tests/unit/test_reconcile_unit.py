"""The Log ↔ Grid view and its own tree (units/reconcile) over a fake session:
its calls, its watch and its keys keep their names and the view follows the
one grammar; the table is made behind its view's bar, only while it is open,
on the inputs merged from its two doors, its step and pairs as the reader
sets them, a failure said in it; the tree's boxes are the channels of the
wells it holds and the grid properties not taken out; a tick reads what it
stands for and puts it in the table, a refused read putting the boxes back,
an untick taking it out and unloading nothing, the server's own rewrite
doing nothing, a tick standing for nothing said; the right-click adds and
removes; what the table reads moving, the table and its trees follow."""
from types import SimpleNamespace

import pytest

from fesviz.app.scene.panel_trees import PanelTrees
from fesviz.engine import reconcile_dispatch
from fesviz.engine.tree import Tree
from fesviz.units.reconcile import Reconcile
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.fake_session import Journal, Views, core_of

PROPERTY_KINDS = ("ContinuousProperty", "DiscreteProperty")


def make_reconcile(core, **lent):
    """The unit under test as boot makes it."""
    return Reconcile(core, **lent)


def _tree():
    """Wellbores A (a frame of two logs, GR and RHOB, a trajectory) and B (a
    frame of one log, GR) in a folder, and a grid of two properties, PORO
    and NTG: the tree and {name: path}."""
    assembly = FakeDataAssembly()
    paths = {}

    def add(name, parent, **attrs):
        node_id = assembly.add_node_with_attrs(f"_{name}", parent, **attrs)
        paths[name] = assembly.GetNodePath(node_id)
        return node_id

    folder = add("wells", 0, type="WellboreFolder", title="Wells")
    for well, logs in (("A", ("GR", "RHOB")), ("B", ("GR",))):
        frame = add(f"frame{well}", add(well, folder, type="Wellbore", title=well), type="Frame", title="LOG")
        for log in logs:
            add(f"{log}{well}", frame, type="ContinuousProperty", title=log)
    add("trajA", assembly.FindFirstNodeWithName("_A"), type="Trajectory", title="A")
    grid = add("gridfolder_g", 0, type="GridContainer", title="Grid G")
    props = add("propsfolder_g", grid, type="PropertiesFolder")
    add("g", props, type="IjkGrid", title="SolidColor")
    for prop in ("PORO", "NTG"):
        add(prop, props, type="ContinuousProperty", title=prop)
    return Tree(assembly), paths


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    tree, paths = _tree()
    views = Views(journal, view_1="render")
    asked = SimpleNamespace(read=True)

    def compute(state, tree, sources, pairs=None, step=None, wells=None, selected=None, dropped=None):
        journal.note("compute", pairs, step, list(wells), list(selected), list(dropped))
        if asked.read == "broken":
            raise ValueError("no zone")
        return {"rows": ["a row"]}

    monkeypatch.setattr(reconcile_dispatch, "compute", compute)
    monkeypatch.setattr(reconcile_dispatch, "csv_payload", lambda table: {"name": "log-grid"})

    def panel_tick_read(paths_read, on_cancel, on_go):
        journal.note("panel_tick_read", list(paths_read))
        if not asked.read:
            on_cancel()
            return
        state.selected_paths = list(state.selected_paths or []) + [path for path in paths_read
                                                                   if path not in (state.selected_paths or [])]
        on_go()

    def wellbore_of(path):
        node_id = tree.find_node_id(path)
        well = tree.find_parent_node_id_with_type(node_id, "Wellbore") if node_id is not None else None
        return tree.find_path(well) if well is not None else ""

    core = core_of(journal, views, tree=tree, source_registry="the sources", panel_trees=PanelTrees())
    state = core.state
    state.selected_paths = []
    make_reconcile(core, defer=lambda name, work: (journal.note("defer", name), work()),
                   display_title=lambda path, fallback="": tree.find_title(tree.find_node_id(path)) or fallback,
                   is_property_path=lambda path: (tree.find_type(tree.find_node_id(path)) or "") in PROPERTY_KINDS,
                   panel_tick_read=panel_tick_read, say=lambda text: journal.note("say", text),
                   wellbore_of=wellbore_of)
    journal.clear()
    return SimpleNamespace(core=core, call=core.controller, state=state, journal=journal, views=views, p=paths,
                           asked=asked, trees=core.panel_trees)


def _open(session, view_id="reconcile_2"):
    session.views.kinds[view_id] = "reconcile"
    return view_id


def _computes(session):
    return [entry[1:] for entry in session.journal if entry[0] == "compute"]


def test_its_calls_its_watch_and_its_keys_keep_their_names(session):
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == sorted(
        ["open_reconcile", "reconcile_compute", "reconcile_auto_pairs", "reconcile_set_pairs",
         "reconcile_tree_ticks", "reconcile_tree_paths", "reconcile_tree_action"])
    assert [keys for keys, _function in session.state.watched] == [
        ("ui_welllog_wells", "selected_paths", "ui_loaded_array_paths", "ui_strati_columns", "ui_reconcile_logs",
         "ui_reconcile_dropped", "ui_loaded_rep_paths")]
    assert Reconcile.owned_keys == {"ui_reconcile": {}, "ui_reconcile_logs": [], "ui_reconcile_dropped": [],
                                    "reconcile_tree_selected__": None}
    assert session.trees.kinds() == ["reconcile"] and session.journal == []


def test_the_view_opens_on_a_table_made_from_its_two_doors(session):
    p = session.p
    session.state.ui_welllog_wells = [p["A"]]
    session.state.ui_reconcile_logs = [p["GRB"]]
    session.state.selected_paths = [p["GRA"], p["RHOBA"], p["GRB"], p["PORO"]]
    session.state.ui_reconcile_dropped = [p["RHOBA"]]
    session.journal.clear()
    session.call.open_reconcile()
    assert session.journal[:2] == [("add_view", "reconcile"), ("defer", "reconcile")]
    assert _computes(session) == [(None, 1.0, [p["A"], p["B"]], [p["GRA"], p["GRB"], p["PORO"]], [p["RHOBA"]])]
    assert session.state.ui_reconcile == {"rows": ["a row"], "csv": {"name": "log-grid"}}


def test_the_table_is_made_only_while_its_view_is_open(session):
    session.call.reconcile_compute()
    assert _computes(session) == [] and session.journal == [("defer", "reconcile")]


def test_the_step_and_the_pairs_are_the_reader_s(session, capsys):
    _open(session)
    session.call.reconcile_compute("0.01")
    session.call.reconcile_compute("ten")
    assert "reconcile step kept at 0.05: 'ten' is not a number" in capsys.readouterr().out
    session.call.reconcile_set_pairs([{"log": "GR", "prop": "PORO"}, {"log": "RHOB"},
                                      {"log": "NTG", "prop": "NTG", "basis": "kind"}])
    session.call.reconcile_auto_pairs("the button's event")
    assert [(pairs, step) for pairs, step, *_inputs in _computes(session)] == [
        (None, 0.05), (None, 0.05),
        ([{"log": "GR", "prop": "PORO", "basis": "manual"}, {"log": "NTG", "prop": "NTG", "basis": "kind"}], 0.05),
        (None, 0.05)]


def test_a_failure_is_said_in_the_table(session, capsys):
    _open(session)
    session.asked.read = "broken"
    session.call.reconcile_compute(2)
    assert session.state.ui_reconcile == {"rows": [], "pairs": [], "logs": [], "props": [], "note": "error: no zone",
                                          "csv": {"name": "", "header": []}}
    assert "reconcile error: no zone" in capsys.readouterr().out


def test_the_boxes_are_the_held_wells_channels_and_the_grid_properties_kept(session):
    p = session.p
    session.state.ui_welllog_wells = [p["A"]]
    session.state.selected_paths = [p["GRA"], p["GRB"], p["trajA"]]
    session.state.ui_loaded_array_paths = [p["GRA"], p["PORO"], p["NTG"]]
    session.state.ui_reconcile_dropped = [p["NTG"]]
    session.call.reconcile_tree_ticks(_open(session))
    assert session.journal[-1] == ("state", "reconcile_tree_selected__reconcile_2", [p["GRA"], p["PORO"]])
    assert session.trees.users([p["PORO"]]) == ["reconcile_2"]


def test_a_tick_reads_what_it_stands_for_and_puts_it_in_the_table(session):
    p = session.p
    view_id = _open(session)
    session.call.reconcile_tree_ticks(view_id)
    session.call.reconcile_tree_paths(view_id, [p["B"], p["PORO"]])
    assert ("panel_tick_read", [p["PORO"], p["GRB"], p["B"]]) in session.journal
    assert session.state.ui_reconcile_logs == [p["GRB"]] and session.state.ui_reconcile_dropped == []


def test_a_refused_read_puts_the_boxes_back(session):
    p = session.p
    view_id = _open(session)
    session.call.reconcile_tree_ticks(view_id)
    session.asked.read = False
    session.journal.clear()
    session.call.reconcile_tree_paths(view_id, [p["GRA"]])
    assert list(session.journal) == [("panel_tick_read", [p["GRA"]])]
    session.state.reconcile_tree_selected__reconcile_2 = [p["GRA"]]
    session.call.reconcile_tree_paths(view_id, [p["GRA"]])
    assert session.journal[-1] == ("state", "reconcile_tree_selected__reconcile_2", [])
    assert session.state.ui_reconcile_logs is not None and session.state.ui_reconcile_logs == []


def test_an_untick_takes_it_out_and_unloads_nothing_the_server_s_rewrite_doing_nothing(session):
    p = session.p
    view_id = _open(session)
    session.state.selected_paths = [p["GRA"], p["PORO"]]
    session.state.ui_reconcile_logs = [p["GRA"]]
    session.state.ui_loaded_array_paths = [p["GRA"], p["PORO"]]
    session.call.reconcile_tree_ticks(view_id)
    session.journal.clear()
    session.call.reconcile_tree_paths(view_id, [p["GRA"], p["PORO"]])
    assert session.journal == []
    session.call.reconcile_tree_paths(view_id, [p["PORO"]])
    assert session.state.ui_reconcile_logs == [] and session.state.ui_reconcile_dropped == [p["GRA"]]
    assert session.state.selected_paths == [p["GRA"], p["PORO"]]
    assert ("panel_tick_read", []) in session.journal


def test_a_tick_standing_for_nothing_is_said(session):
    view_id = _open(session)
    session.call.reconcile_tree_paths(view_id, [session.p["trajA"], session.p["g"]])
    assert [entry for entry in session.journal if entry[0] == "say"] == [
        ("say", "SolidColor holds no log channel and no grid property — this table sets logs against grid"
                " properties.")]


def test_the_right_click_adds_and_removes(session):
    p = session.p
    view_id = _open(session)
    session.call.reconcile_tree_ticks(view_id)
    session.call.reconcile_tree_action(view_id, {"action": "reconcile-add", "path": p["A"]})
    assert session.state.ui_reconcile_logs == [p["GRA"], p["RHOBA"]]
    # what the table holds moved: its tree shows it
    session.state.moved("ui_reconcile_logs")
    session.call.reconcile_tree_action(view_id, {"action": "reconcile-remove", "path": p["frameA"]})
    assert session.state.ui_reconcile_logs == [] and set(session.state.ui_reconcile_dropped) == {p["GRA"], p["RHOBA"]}
    before = len(session.journal)
    session.call.reconcile_tree_action(view_id, "not a menu entry")
    session.call.reconcile_tree_action(view_id, {"action": "reconcile-add"})
    assert len(session.journal) == before


def test_what_the_table_reads_moving_the_table_and_its_trees_follow(session):
    p = session.p
    session.call.reconcile_tree_ticks("reconcile_gone")
    view_id = _open(session)
    session.state.ui_welllog_wells = [p["B"]]
    session.state.selected_paths = [p["GRB"]]
    session.state.moved("selected_paths")
    assert _computes(session)[-1][2:] == ([p["B"]], [p["GRB"]], [])
    assert session.journal[-1] == ("state", f"reconcile_tree_selected__{view_id}", [p["GRB"]])
    session.journal.clear()
    session.state.moved("ui_strati_columns")
    assert [entry[0] for entry in session.journal] == ["defer", "compute", "state"]
    assert session.trees.users([p["GRB"]]) == [view_id]


def test_the_view_follows_the_one_grammar(session):
    p = session.p
    view_id = _open(session)
    session.trees.take("reconcile", view_id, [p["PORO"]])
    assert session.trees._kinds["reconcile"]["title"](view_id) == f"reconcile {view_id}"
    session.state.ui_loaded_array_paths = [p["PORO"]]
    assert session.trees._kinds["reconcile"]["held"](view_id) == [p["PORO"]]
    assert session.trees._kinds["reconcile"]["vids"]() == [view_id]
    session.views.kinds.clear()
    assert session.trees._kinds["reconcile"]["vids"]() == []
