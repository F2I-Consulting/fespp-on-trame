"""A lattice IJK grid of the tree read as a velocity model (units/time_depth/models).

As a model to edit (`grid_cube`): its extent, the two-way times of its
layers, its velocities, which the model keeps as cells set by hand; a grid
in depth is read in two-way time on the way in
(engine/velocity_model.depth_model_in_time). As it is (`grid_as_is`), when
the editable model cannot hold it — over MAX_CELLS along an axis, its
columns not along X and Y, its vertical axis I or J (a seismic velocity
cube) — or when it is in time: full resolution, float32, not editable.

ValueError says what is wrong with a grid, NotRead what is not read yet.
"""
import types

import numpy as np

from fesviz.engine import node_facts, property_types
from fesviz.engine import time_depth_prefill as prefill
from fesviz.engine.time_depth import MAX_CELLS
from fesviz.engine.velocity_model import Cube, depth_model_in_time, read_velocities

#: the arrays of a grid that are no property
NOT_PROPERTIES = ("ConnectivityFlags", "vtkGhostType")
#: a VTK axis (I, J, K) -> its numpy axis in a (K, J, I) array
NUMPY_AXIS = {0: 2, 1: 1, 2: 0}


class NotRead(ValueError):
    """The grid or its velocity is not in the session yet: reading it may help."""


def array_values(vtk_array):
    """The values of a VTK array as numpy, no copy."""
    from vtkmodules.util.numpy_support import vtk_to_numpy
    return vtk_to_numpy(vtk_array)


# ---- the grid and its properties in the tree -----------------------------------------

def _under_container(tree, grid_id):
    """The nodes under the container of grid `grid_id` (under the grid
    itself without one), in the tree's order."""
    container_id = tree.find_parent_node_id_with_type(grid_id, "GridContainer")
    return (node for node, _children in tree.iter_nodes(container_id if container_id is not None else grid_id))


def grid_properties(tree, grid_id):
    """The nodes of the properties of grid `grid_id`, in the tree's order."""
    return [node for node in _under_container(tree, grid_id)
            if node_facts.is_property_kind(tree.find_type(node) or "")]


def velocity_leaf(tree, grid_id):
    """The node of the velocity of the grid `grid_id`, None when it has none."""
    for node in _under_container(tree, grid_id):
        if (node_facts.is_property_kind(tree.find_type(node) or "")
                and prefill.is_velocity_title(tree.find_title(node))):
            return node
    return None


def velocity_of(tree, grid_id):
    """The property of grid `grid_id` a model takes as its velocity until the
    card's list says another: one named as a velocity, else its first."""
    found = velocity_leaf(tree, grid_id)
    if found is not None:
        return found
    return next(iter(grid_properties(tree, grid_id)), None)


def grid_domain(ctx, rep_path):
    """The domain the CRS of the grid `rep_path` is in ("time" when nothing says)."""
    domain_of = getattr(ctx, "domain_of_path", None)
    return domain_of(rep_path) if domain_of is not None else "time"


def loaded_grid(tree, ctx, path):
    """(grid node, its path, its dataset) of the loaded IJK grid under the
    row `path`."""
    index = getattr(ctx, "assembly_index", None)
    node_id = tree.find_node_id(path) if tree is not None and path else None
    if node_id is None or index is None:
        raise ValueError("no such row")
    grid_id = tree.find_representation_node(node_id)
    if grid_id is None:
        raise ValueError("no grid under this row")
    rep_path = tree.find_path(grid_id)
    datasets = [dataset for dataset, _flat in (index.datasets(rep_path) or ())
                if dataset is not None and hasattr(dataset, "GetExtent")]
    if not datasets:
        raise NotRead("the grid is not loaded as an IJK grid: tick it first")
    return grid_id, rep_path, datasets[0]


def _source_of(rep_path, name):
    """What a model taken from the property `name` of the grid `rep_path` says it comes from."""
    return f"{rep_path.rsplit('/', 1)[-1]}:{name}"


def _title_of(tree, grid_id):
    """The name a reader knows the grid by."""
    return tree.find_rep_title(grid_id) or tree.find_title(grid_id) or "grid"


# ---- as a model to edit --------------------------------------------------------------

def grid_cube(tree, ctx, path):
    """A loaded IJK grid of the tree read as a velocity model: its extent,
    the two-way times of its layers (nk + 1, ms: the mean time of each K
    interface; a grid in depth is read in time), the velocities (nk, nj,
    ni) of the property `path` names — or the grid's velocity one, else its
    only array."""
    grid_id, rep_path, dataset = loaded_grid(tree, ctx, path)
    domain = grid_domain(ctx, rep_path)
    if domain not in ("time", "depth"):
        raise ValueError("its CRS says neither depth nor time")
    counts = _cell_counts(dataset)
    name, velocities = _velocities(tree, path, grid_id, dataset, counts)
    points, times = _layer_times(dataset, counts)
    surface = 0.0
    if domain == "depth":
        times, velocities, surface = depth_model_in_time(times, velocities)
        times = [float(twt) for twt in times]
    extent = (float(points[:, 0].min()), float(points[:, 0].max()), float(points[:, 1].min()),
              float(points[:, 1].max()))
    return types.SimpleNamespace(
        extent=extent, times=times, v=velocities, surface=surface, name=name, in_depth=domain == "depth",
        title=_title_of(tree, grid_id), source=_source_of(rep_path, name))


def _cell_counts(dataset):
    """(ni, nj, nk): the cells of the grid along I, J and K, as many as the
    editable model holds."""
    extent = dataset.GetExtent()
    counts = (extent[1] - extent[0], extent[3] - extent[2], extent[5] - extent[4])
    if min(counts) < 1:
        raise ValueError("the grid has no cell")
    if max(counts) > MAX_CELLS:
        raise ValueError(f"the velocity model holds {MAX_CELLS} cells per axis at most"
                         f" ({counts[0]} × {counts[1]} × {counts[2]} here)")
    return counts


def _velocities(tree, path, grid_id, dataset, counts):
    """(name, values (nk, nj, ni)) of the property read as the grid's
    velocity: the one the row `path` is, else the grid's velocity one,
    else its only array."""
    cell_data = dataset.GetCellData()
    names = [cell_data.GetArrayName(index) for index in range(cell_data.GetNumberOfArrays())]
    names = [name for name in names if name and name not in NOT_PROPERTIES]
    node_id = tree.find_node_id(path)
    own = node_facts.is_property_kind(tree.find_type(node_id) or "")
    leaf = node_id if own else velocity_leaf(tree, grid_id)
    wanted = tree.find_title(leaf) if leaf is not None else ""
    if wanted and wanted not in names:
        raise NotRead(f"{wanted} is not loaded on the grid: tick it first")
    if not wanted and len(names) != 1:
        if not names:
            raise NotRead("no property loaded on the grid: tick its velocity first")
        raise ValueError("no velocity among its properties: right-click the one to use")
    name = wanted or names[0]
    array = cell_data.GetArray(name)
    cells_i, cells_j, cells_k = counts
    if array is None or array.GetNumberOfComponents() != 1 or array.GetNumberOfTuples() != cells_i * cells_j * cells_k:
        raise ValueError(f"{name} is not one value per cell")
    return name, np.asarray(array_values(array), float).reshape(cells_k, cells_j, cells_i)


def _layer_times(dataset, counts):
    """(the grid's nodes, the depth or two-way time of each K interface,
    counted down: the mean of its nodes)."""
    cells_i, cells_j, cells_k = counts
    points = np.asarray(array_values(dataset.GetPoints().GetData()), float)
    per_face = (cells_i + 1) * (cells_j + 1)
    if len(points) != per_face * (cells_k + 1):
        raise ValueError("the grid's nodes are not those of a plain IJK lattice")
    # the view's z counts up, the depth or the two-way time its opposite
    downward = [0.0 - float(points[layer * per_face:(layer + 1) * per_face, 2].mean())
                for layer in range(cells_k + 1)]
    downward = [0.0 if abs(value) < 1e-9 else value for value in downward]   # a top at the zero reads 0, not -0
    if any(below <= above for above, below in zip(downward, downward[1:])):
        raise ValueError("the grid's layers do not go down")
    return points, downward


# ---- as it is --------------------------------------------------------------------------

def axes_of(dataset):
    """The axes of the grid, from its nodes (no copy of them):
    SimpleNamespace(vertical: which of I, J, K (0, 1, 2) runs down; first,
    second: the two others; steps: the step of one cell along each axis;
    origin: the first node; cells: the cells along each axis;
    node_at(i, j, k): a node)."""
    extent = dataset.GetExtent()
    cells = (extent[1] - extent[0], extent[3] - extent[2], extent[5] - extent[4])
    points = array_values(dataset.GetPoints().GetData())
    nodes = (cells[0] + 1, cells[1] + 1, cells[2] + 1)

    def node_at(along_i, along_j, along_k):
        return np.asarray(points[along_i + nodes[0] * (along_j + nodes[1] * along_k)], float)

    origin = node_at(0, 0, 0)
    steps = [node_at(1, 0, 0) - origin, node_at(0, 1, 0) - origin, node_at(0, 0, 1) - origin]
    down = [abs(step[2]) / (np.hypot(step[0], step[1]) + 1e-12) for step in steps]
    vertical = int(np.argmax(down))
    first, second = [axis for axis in range(3) if axis != vertical]
    return types.SimpleNamespace(vertical=vertical, first=first, second=second, steps=steps, origin=origin,
                                 cells=cells, node_at=node_at)


def as_is_needed(dataset):
    """Whether the editable model cannot hold the grid: too many cells
    along an axis, its columns not along X and Y, or not K that runs down."""
    axes = axes_of(dataset)
    step_first, step_second = axes.steps[axes.first], axes.steps[axes.second]
    along = abs(step_first[1]) < 1e-6 * abs(step_first[0]) and abs(step_second[0]) < 1e-6 * abs(step_second[1])
    return axes.vertical != 2 or not along or max(axes.cells) > MAX_CELLS


def grid_as_is(tree, ctx, path):
    """A lattice grid of the tree read as it is (see the module):
    SimpleNamespace(cube, title, source, rep_path, name, kind, note, path,
    at, reading, properties)."""
    grid_id, rep_path, dataset = loaded_grid(tree, ctx, path)
    if grid_domain(ctx, rep_path) != "time":
        raise ValueError("a grid read as it is must be in time")
    node_id = tree.find_node_id(path)
    leaf = node_id if node_facts.is_property_kind(tree.find_type(node_id) or "") else velocity_of(tree, grid_id)
    if leaf is None:
        raise ValueError("the grid holds no property to read as its velocity")
    name = tree.find_title(leaf)
    array = dataset.GetCellData().GetArray(name)
    if array is None:
        raise NotRead(f"{name} is not loaded on the grid: tick it first")
    axes = axes_of(dataset)
    cells = axes.cells
    if array.GetNumberOfComponents() != 1 or array.GetNumberOfTuples() != cells[0] * cells[1] * cells[2]:
        raise ValueError(f"{name} is not one value per cell")
    times, velocities = _columns_in_time(axes, array)
    corners = _corners(axes)
    kind, reading, position = _velocity_kind(tree, ctx, leaf)
    top_depth, stands, replaced = read_velocities(velocities, times, reading, property_types.POSITIONS[position])
    step_first, step_second = axes.steps[axes.first], axes.steps[axes.second]
    cube = Cube(corners[:, 0].min(), corners[:, 0].max(), corners[:, 1].min(), corners[:, 1].max(),
                cells[axes.first], cells[axes.second], times, velocities, ztop=top_depth,
                frame=(axes.origin[0], axes.origin[1], step_first[0], step_first[1], step_second[0], step_second[1]),
                average=reading == "average", at=stands)
    kind = kind or "no kind"
    title = _title_of(tree, grid_id)
    note = _as_is_note(title, axes, times, name, kind, position, reading) + _as_is_fixes(times, top_depth, replaced)
    properties = [{"value": tree.find_path(node), "label": tree.find_title(node)}
                  for node in grid_properties(tree, grid_id)]
    return types.SimpleNamespace(cube=cube, title=title, source=_source_of(rep_path, name), rep_path=rep_path,
                                 name=name, kind=kind, note=note, path=tree.find_path(leaf), at=position,
                                 reading=reading, properties=properties)


def _times_down(axes, column):
    """The two-way times of the nodes down the vertical axis from the node
    `column` ([i, j, k], its vertical index left aside)."""
    times = []
    for layer in range(axes.cells[axes.vertical] + 1):
        node = list(column)
        node[axes.vertical] = layer
        times.append(-float(axes.node_at(*node)[2]))
    return np.asarray(times)


def _columns_in_time(axes, array):
    """(the two-way times of the layers, the velocities (layers, second
    axis, first axis), float32, the model's own): the layers the same in
    every column of a lattice, checked at its far corner."""
    corner = [0, 0, 0]
    corner[axes.first], corner[axes.second] = axes.cells[axes.first], axes.cells[axes.second]
    times = _times_down(axes, [0, 0, 0])
    if np.abs(_times_down(axes, corner) - times).max() > 1e-3 * max(1.0, abs(times).max()):
        raise ValueError("its layers are not flat in time")
    cells = axes.cells
    values = array_values(array).reshape(cells[2], cells[1], cells[0])         # K, J, I
    velocities = values.transpose(NUMPY_AXIS[axes.vertical], NUMPY_AXIS[axes.second], NUMPY_AXIS[axes.first])
    if times[-1] < times[0]:
        times, velocities = times[::-1], velocities[::-1]
    if np.any(np.diff(times) <= 0):
        raise ValueError("its layers do not go down")
    return times, np.array(velocities, dtype=np.float32, order="C")      # its own: the model works in place


def _corners(axes):
    """The four corners (x, y) of the grid's footprint."""
    origin = axes.origin[:2]
    side_first = axes.cells[axes.first] * axes.steps[axes.first][:2]
    side_second = axes.cells[axes.second] * axes.steps[axes.second][:2]
    return np.array([origin, origin + side_first, origin + side_second, origin + side_first + side_second])


def _velocity_kind(tree, ctx, leaf):
    """(kind, reading, position) of the property `leaf` read as a velocity:
    its kind — set in the session, else the file's; the name never decides
    (app/features/property_types) —, how a velocity of that kind is read,
    and where its values stand in their cells."""
    kind_of = getattr(ctx, "property_kind_of", None)
    kind = (kind_of(leaf) if kind_of is not None else tree.find_attribute_value(leaf, "propertyKind")) or ""
    reading = property_types.velocity_reading(kind)
    position_of = getattr(ctx, "property_position_of", None)
    position = position_of(leaf) if position_of is not None else property_types.DEFAULT_POSITION
    return kind, reading, position


def _as_is_note(title, axes, times, name, kind, position, reading):
    """What the card says of a grid read as it is: its columns, its layers,
    its velocity and how it is read."""
    letters = "IJK"
    cells = axes.cells
    how = f"an {reading} velocity"
    if reading == "rms":
        how = "an RMS velocity, made interval velocities by Dix's formula, not smoothed"
    return (f"{title} read as it is: {cells[axes.first]} × {cells[axes.second]} columns"
            f" ({letters[axes.first]}, {letters[axes.second]}),"
            f" {cells[axes.vertical]} layers along {letters[axes.vertical]}, {times[0]:g} to {times[-1]:g} ms;"
            f" velocity: {name} (kind: {kind}, its values at the {position} of their cells),"
            f" read as {how}")


def _as_is_fixes(times, top_depth, replaced):
    """What the card says the reading made up: the velocity above the first
    layer, the cells that held none."""
    return ((f"; above {times[0]:g} ms its first velocity carries on up to time 0" if top_depth is not None else "")
            + (f"; {replaced} cell(s) held no velocity and took the nearest one of their column"
               if replaced else ""))
