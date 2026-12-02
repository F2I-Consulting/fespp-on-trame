"""engine/time_realization.followed_paths: what the Time & Realizations card
follows in a view — the active row when it is a property, else what the view
colours by; an active row that is no node of the tree (an extract the session
made) falls back without asking the tree for its type."""
import pytest

pytest.importorskip("paraview")

from tests.unit.fake_assembly import FakeDataAssembly  # noqa: E402
from fesviz.engine.tree import Tree  # noqa: E402
from fesviz.engine.time_realization import followed_paths  # noqa: E402


def _tree():
    assembly = FakeDataAssembly()
    grid = assembly.add_node_with_attrs("_grid", 0, label="IjkGrid_A", title="A", type="IjkGrid", typeCode="2")
    poro = assembly.add_node_with_attrs("_poro", grid, label="Properties_PORO", title="PORO",
                                        type="ContinuousProperty", typeCode="4")
    gas = assembly.add_node_with_attrs("_gas", grid, label="TimeSeries_GasSat", title="GasSat",
                                       type="TimeSeries", typeCode="4")
    paths = {"grid": assembly.GetNodePath(grid), "poro": assembly.GetNodePath(poro),
             "gas": assembly.GetNodePath(gas)}
    return Tree(assembly), paths


def test_an_active_property_is_followed_whatever_the_view_colours_by():
    tree, paths = _tree()
    assert followed_paths(tree, paths["poro"], {"sel": paths["gas"]}) == [paths["poro"]]
    assert followed_paths(tree, "derived://grid/PHIE", {}) == ["derived://grid/PHIE"]


def test_an_active_row_that_is_no_property_falls_back_on_the_colours():
    tree, paths = _tree()
    coloured_by = {"a": paths["gas"], "b": paths["gas"], "c": ""}
    assert followed_paths(tree, paths["grid"], coloured_by) == [paths["gas"]]
    assert followed_paths(tree, "", coloured_by) == [paths["gas"]]
    assert followed_paths(tree, None, None) == []


def test_an_active_extract_of_the_session_falls_back_without_error():
    tree, paths = _tree()
    assert followed_paths(tree, "session://view_1/extract_1", {"a": paths["gas"]}) == [paths["gas"]]
