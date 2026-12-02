"""A property's kind and position as the session knows them
(units/property_types) over a fake session: the hooks keep their names and
the session's kinds are seeded once; a kind other than the file's is kept by
the property's uuid and told to whoever reads kinds, the file's kind or an
unknown one taken back; a position is kept, the default taken back, an
unknown one refused; a node the tree does not hold, or whose row names no
uuid, sets nothing."""
from types import SimpleNamespace

import pytest

from fesviz.engine.tree import Tree
from fesviz.units.property_types import PropertyTypes
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.fake_session import Journal, State, core_of

U1 = "0eb751ef-219b-4e1f-8e4e-06187f16e61a"
U2 = "5af3641f-5a55-43a9-bb31-d7f81ab0ba70"


def make_property_types(core):
    """The unit under test as boot makes it."""
    return PropertyTypes(core)


def _tree():
    """A grid holding two velocities (one of the file's kind "interval
    velocity", one with no kind) and a row that names no uuid: the tree and
    {name: path}."""
    assembly = FakeDataAssembly()
    grid = assembly.add_node_with_attrs("_gridfolder_g", 0, type="GridContainer", title="grid")
    paths = {}
    for name, node, attrs in (("vint", f"_{U1}", {"propertyKind": "interval velocity", "title": "VINT"}),
                              ("vavg", f"_{U2}", {"title": "VAVG"}),
                              ("folder", "_propsfolder", {"title": "properties"})):
        paths[name] = assembly.GetNodePath(assembly.add_node_with_attrs(node, grid, **attrs))
    return Tree(assembly), paths


@pytest.fixture
def session():
    journal = Journal()
    tree, paths = _tree()
    core = core_of(journal, tree=tree)
    listened = []
    core.ctx.property_kind_listeners = [listened.append]
    make_property_types(core)
    journal.clear()
    return SimpleNamespace(core=core, ctx=core.ctx, state=core.state, journal=journal, paths=paths,
                           listened=listened)


def test_the_hooks_keep_their_names_and_the_session_s_kinds_are_seeded_once():
    journal = Journal()
    core = core_of(journal, tree=_tree()[0], state=State(journal, property_positions={U1: "bottom"}))
    make_property_types(core)
    assert [entry for entry in journal if entry[0] == "state"] == [("state", "property_kinds", {})]
    assert {name for name in vars(core.ctx)} == {"property_kind_of", "property_position_of", "property_type_set",
                                                  "property_position_set", "property_kind_listeners"}
    assert core.ctx.property_kind_listeners == [] and core.state.watched == []
    assert sorted(name for name in vars(core.controller) if not name.startswith("_")) == []


def test_a_kind_other_than_the_file_s_is_kept_by_uuid_and_told(session, capsys):
    session.ctx.property_type_set(session.paths["vint"], "  RMS Velocity ")
    assert session.state.property_kinds == {U1: "rms velocity"}
    assert session.listened == [session.paths["vint"]]
    assert "journal property type: VINT is rms velocity" in capsys.readouterr().out
    assert session.ctx.property_kind_of(session.core.tree.find_node_id(session.paths["vint"])) == "rms velocity"


def test_the_file_s_kind_or_an_unknown_one_takes_the_kind_back(session, capsys):
    session.ctx.property_type_set(session.paths["vint"], "rms velocity")
    session.ctx.property_type_set(session.paths["vint"], "Interval Velocity")
    assert session.state.property_kinds == {}
    assert "VINT is of the file’s kind" in capsys.readouterr().out
    session.ctx.property_type_set(session.paths["vavg"], "avg seismic velocity")
    session.ctx.property_type_set(session.paths["vavg"], "no such kind")
    assert session.state.property_kinds == {} and len(session.listened) == 4
    assert session.ctx.property_kind_of(session.core.tree.find_node_id(session.paths["vint"])) == "interval velocity"


def test_a_kind_set_again_writes_nothing_and_tells_nobody(session):
    session.ctx.property_type_set(session.paths["vavg"], "avg seismic velocity")
    session.journal.clear()
    session.ctx.property_type_set(session.paths["vavg"], "avg seismic velocity")
    session.ctx.property_type_set(session.paths["vint"], "")
    assert session.journal == [] and session.listened == [session.paths["vavg"]]


def test_a_position_is_kept_the_default_taken_back_and_an_unknown_one_refused(session, capsys):
    vint = session.core.tree.find_node_id(session.paths["vint"])
    assert session.ctx.property_position_of(vint) == "top"
    session.ctx.property_position_set(session.paths["vint"], "centre")
    assert session.state.property_positions == {U1: "centre"} and session.ctx.property_position_of(vint) == "centre"
    assert "VINT stands at the centre of its cells" in capsys.readouterr().out
    session.ctx.property_position_set(session.paths["vint"], "middle")
    assert session.state.property_positions == {U1: "centre"}
    session.ctx.property_position_set(session.paths["vint"], "top")
    assert session.state.property_positions == {} and session.listened == [session.paths["vint"]] * 2


def test_a_node_the_tree_does_not_hold_or_without_uuid_sets_nothing(session):
    for path in ("/data/nowhere", session.paths["folder"], ""):
        session.ctx.property_type_set(path, "rms velocity")
        session.ctx.property_position_set(path, "bottom")
    assert session.journal == [] and session.listened == []
