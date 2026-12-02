"""engine/blocks: the arrays a card offers (only the tree's properties, the
ticked ones when asked), the node a view reads, and the columns read off
datasets (a missing array, a blanked cell, a vector's component)."""
from types import SimpleNamespace

import pytest

from tests.unit.fake_assembly import FakeDataAssembly
from fesviz.engine.tree import Tree
from fesviz.engine import blocks as bl


def _session(ticked=(), datasets=None, arrays=(), values_path=""):
    """A grid with two properties, PORO and NTG, as the session holds it."""
    asm = FakeDataAssembly()
    grid = asm.add_node_with_attrs("_grid", 0, label="IjkGrid_A", title="A", type="IjkGrid", typeCode="2")
    poro = asm.add_node_with_attrs("_poro", grid, label="Properties_PORO", title="PORO",
                                   type="ContinuousProperty", typeCode="4", propertyKind="porosity")
    ntg = asm.add_node_with_attrs("_ntg", grid, label="Properties_NTG", title="NTG",
                                  type="ContinuousProperty", typeCode="4", propertyKind="net to gross")
    paths = {"grid": asm.GetNodePath(grid), "poro": asm.GetNodePath(poro), "ntg": asm.GetNodePath(ntg)}
    core = SimpleNamespace(
        tree=Tree(asm),
        state=SimpleNamespace(ui_loaded_array_paths=[paths[k] for k in ticked]),
        ctx=SimpleNamespace(assembly_index=SimpleNamespace(datasets=lambda path: (datasets or {}).get(path, []))),
        source_registry=SimpleNamespace(available_arrays=lambda rep: list(arrays)),
        activation=SimpleNamespace(values_path=lambda vid: paths.get(values_path, values_path)),
    )
    blocks = bl.Blocks(core, is_property_path=lambda p: p in (paths["poro"], paths["ntg"]),
                       real_idx_for=lambda vid, p: None)
    return blocks, paths


def test_a_card_offers_the_tree_properties_only():
    blocks, paths = _session()
    arrays = [{"name": "PORO", "assoc": "CELLS"}, {"name": "vtkGhostType", "assoc": "CELLS"},
              {"name": "SolidColor", "assoc": "CELLS"}, {"name": "NTG", "assoc": "CELLS"}]
    got = blocks.tree_backed(paths["grid"], arrays)
    assert [(a["name"], a["path"]) for a in got] == [("PORO", paths["poro"]), ("NTG", paths["ntg"])]


def test_a_card_offers_only_what_the_tree_ticks_when_asked():
    blocks, paths = _session(ticked=("poro",),
                             arrays=[("CELLS", "PORO"), ("CELLS", "NTG"), ("CELLS", "vtkGhostType")])
    assert [a["name"] for a in blocks.card_arrays(paths["grid"])] == ["PORO"]
    assert blocks.card_arrays("") == []


def test_a_view_node_without_representation_or_block_says_why():
    blocks, _paths = _session(values_path="")
    assert blocks.of_view_node("view_1")[3] == "No representation for this node."
    blocks, _paths = _session(values_path="grid")
    assert blocks.of_view_node("view_1") == (None, "CELLS", [], bl.NOT_READ)


def _triangles(cell_arrays=None, md=None):
    """Two triangles over four points, with cell arrays {name: values} and an
    optional point array MD."""
    vtk = pytest.importorskip("vtkmodules.vtkCommonDataModel")
    from vtkmodules.util.numpy_support import numpy_to_vtk
    import numpy as np
    from vtkmodules.vtkCommonCore import vtkPoints
    pts = vtkPoints()
    for x, y, z in ((0, 0, -1), (1, 0, -2), (0, 1, -3), (1, 1, -4)):
        pts.InsertNextPoint(x, y, z)
    pd = vtk.vtkPolyData()
    pd.SetPoints(pts)
    cells = vtk.vtkCellArray()
    for tri in ((0, 1, 2), (1, 3, 2)):
        cells.InsertNextCell(3, tri)
    pd.SetPolys(cells)
    for name, values in (cell_arrays or {}).items():
        a = numpy_to_vtk(np.asarray(values), deep=True)
        a.SetName(name)
        pd.GetCellData().AddArray(a)
    if md is not None:
        a = numpy_to_vtk(np.asarray(md, dtype=float), deep=True)
        a.SetName("MD")
        pd.GetPointData().AddArray(a)
    return pd


def test_a_column_blanks_the_ghost_cells_and_fills_a_missing_array():
    import numpy as np
    ds = _triangles({"PORO": [0.2, 0.3], "vtkGhostType": np.array([0, 32], dtype=np.uint8)})
    col = bl.block_column([(ds, 1)], "CELLS", "PORO")
    assert col[0] == pytest.approx(0.2) and np.isnan(col[1])
    assert np.isnan(bl.block_column([(ds, 1)], "CELLS", "NTG")).all()


def test_a_column_reads_a_vector_component():
    import numpy as np
    ds = _triangles({"V": np.array([[3.0, 4.0], [6.0, 8.0]])})
    assert list(bl.block_column([(ds, 1)], "CELLS", "V", component=1)) == [4.0, 8.0]


def test_the_points_of_a_cell_by_their_global_ids():
    ds = _triangles()
    out = bl.cell_points([(ds, 1), (ds, 2)], [1, 2], cap=2)
    assert out[1]["ids"] == [1, 3] and out[1]["more"] == 1
    # the second block's cells and points follow the first block's
    assert out[2]["ids"] == [4, 5] and out[2]["xyz"][0] == [0.0, 0.0, -1.0]


def test_where_the_points_are_with_their_measured_depth():
    ds = _triangles(md=[10, 20, 30, 40])
    names = [n for n, _v in bl.geometry_columns([(ds, 1)], "POINTS")]
    assert names == ["MD", "X", "Y", "Z"]
    assert bl.geometry_columns([(ds, 1)], "CELLS") == []     # no IJK grid
