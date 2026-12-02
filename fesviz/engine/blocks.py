"""The datasets a node is read from, and the columns read off them: what the
Values view, the Attributes and Thresholds cards and the cross-plot show.

`Blocks` answers from the session (the tree, what is ticked, the reader's
blocks); the functions below it read datasets only."""
from fesviz.engine import node_facts
from fesviz.engine import source_resolver

#: the active node's errors when its block, or its array, is not read: the Values view offers to read it
NOT_READ = "Block not loaded."
ARRAY_NOT_READ = "Array not loaded (check it / open its eye)."


class Blocks:
    """The blocks and arrays of the session's nodes.

    `core` gives the tree, the state, the reader (`source_registry`), the
    assembly index (`ctx.assembly_index`) and what each view reads
    (`activation`); `is_property_path(path)` and `real_idx_for(view_id, path)`
    (the realization a view shows) come from the scene."""

    def __init__(self, core, *, is_property_path, real_idx_for):
        self.tree = core.tree
        self.state = core.state
        self.ctx = core.ctx
        self.source_registry = core.source_registry
        self.activation = core.activation
        self.is_property_path = is_property_path
        self.real_idx_for = real_idx_for

    def rep_path_of(self, node_path):
        """The representation of a path — a derived recipe's grid included —
        or None (engine/node_facts, the one answer)."""
        return node_facts.rep_path_for(self.tree, node_path) or None

    def of_rep(self, rep_path):
        """The rep's block datasets on the client-side PDC of the active
        source, as (dataset, flat_index) pairs — the currency of a composite
        ID selection. [] when the block isn't loaded. Shared by the
        Attributes highlight AND the cross-plot lasso: both end in the same
        SelectCompositeDataIDs, so they must resolve blocks the same way —
        the assembly index (engine/blockscope/assembly_index)."""
        return self.ctx.assembly_index.datasets(rep_path)

    def tree_backed(self, rep_path, arrays, checked_only=False):
        """Only the arrays the tree shows as properties of that rep: a
        property node's title as FESPP sanitises it, or the VTK name a
        synthetic MR/TS node carries in propTitle (a realization suffix
        on the array is stripped first). VTK's own arrays (vtkGhostType,
        connectivityFlags, SolidColor…) never reach the cards.
        `checked_only`: only the properties TICKED in the tree (their node in
        `ui_loaded_array_paths`) — an unticked property's array may stay on
        the block, and a card listing it would offer what the tree says is
        off (the manager, 15/10: the Thresholds list and the Attributes
        columns did not follow the tree)."""
        from fesviz.engine.utils.naming import strip_realization_suffix
        tree = self.tree
        rep_node_id = tree.find_node_id(rep_path) if rep_path else None
        if rep_node_id is None:
            return []
        ticked_paths = set(self.state.ui_loaded_array_paths or []) if checked_only else None
        path_of_array = {}     # array name -> the property node's path
        try:
            for node_id in tree.find_all_descendant_ids(0):
                if not node_facts.is_property_kind(tree.find_type(node_id) or ""):
                    continue
                if tree.find_representation_node(node_id) != rep_node_id:
                    continue
                node_path = tree.find_path(node_id)
                if ticked_paths is not None and node_path not in ticked_paths:
                    continue
                # the name the block's array carries (a multi-realization
                # property whose name holds a space was missed before)
                path_of_array[node_facts.vtk_base_name(tree, node_path)] = node_path
        except Exception as exc:
            print(f"[fespp] tree arrays ({rep_path}):", exc, flush=True)
            return [array for array in arrays
                    if not array["name"].startswith("vtk")
                    and array["name"] not in ("SolidColor", "connectivityFlags")]
        path_of_array.pop("", None)
        # each array keeps its property's path: the session's choices
        # (the component of a vector) are keyed by it
        return [dict(array, path=path_of_array[strip_realization_suffix(array["name"])]) for array in arrays
                if strip_realization_suffix(array["name"]) in path_of_array]

    def card_arrays(self, rep_path):
        """The arrays of `rep_path` a card can act on: its properties ticked
        in the tree ([{name, assoc, path}]) — what the Property slicer
        lists for the object it was pointed at (28/10)."""
        if not rep_path:
            return []
        try:
            arrays = [{"name": name, "assoc": assoc}
                      for assoc, name in (self.source_registry.available_arrays(rep_path) or [])]
        except Exception as exc:
            print(f"[fespp] card arrays ({rep_path}):", exc, flush=True)
            return []
        return self.tree_backed(rep_path, arrays, checked_only=True)

    def ticked(self, blocks, rep_path, assoc="CELLS", limit=8):
        """[{name, assoc, path}] — the arrays of `assoc` on the node's
        first block whose property is ticked in the tree (the first
        `limit`), each with its property's path."""
        block_data = blocks[0][0].GetPointData() if assoc == "POINTS" else blocks[0][0].GetCellData()
        names = [block_data.GetArrayName(array_index) for array_index in range(block_data.GetNumberOfArrays())]
        return self.tree_backed(
            rep_path, [{"name": name, "assoc": assoc} for name in names if name],
            checked_only=True)[:limit]

    def of_view_node(self, view_id):
        """The active node's block datasets on the client-side PDC of the
        active source (builtin mode) + the arrays the Attributes card
        shows: (blocks, assoc, array names, error). A property node -> that
        array (this view's realization); a geometry node -> the cell arrays
        of its block whose property is ticked in the tree (first 8): an
        unticked property's column goes (the manager, 15/10). The node is
        the one the card reads (`activation.values_path`)."""
        path = self.activation.values_path(view_id)
        rep_path = self.rep_path_of(path) if path else ""
        if not rep_path:
            return None, "CELLS", [], "No representation for this node."
        blocks = self.of_rep(rep_path)
        if not blocks:
            return None, "CELLS", [], NOT_READ
        if node_facts.is_derived(path):
            # a recipe is no array of the blocks: its grid's blocks, its
            # values read through the seam by whoever needs them
            return blocks, "CELLS", [], ""
        # a property reads its own array; any other node (the representation,
        # the grid's own row above "geometry" and "properties", a folder)
        # reads the geometry it belongs to
        if path != rep_path and self.is_property_path(path):
            return self._property_blocks(view_id, path, rep_path, blocks)
        return blocks, "CELLS", [array["name"] for array in self.ticked(blocks, rep_path)], ""

    def _property_blocks(self, view_id, path, rep_path, blocks):
        """`of_view_node` for a property: its own array, in this view's
        realization, on its own block when it is one (a well's log)."""
        # a log not read: its frame read with other logs holds none of its values
        if node_facts.is_unread_log(self.tree, path, self.state.ui_loaded_array_paths):
            return None, "CELLS", [], ARRAY_NOT_READ
        assoc, array_name, _source = source_resolver.resolve_array_for_path(
            self.source_registry, self.tree, rep_path, path,
            realization_idx=self.real_idx_for(view_id, path))
        if not array_name:
            return None, "CELLS", [], ARRAY_NOT_READ
        # a property that is a block of its own — a well's log, one block
        # per log under its frame — is read on that block alone: the
        # frame's other logs are other blocks, without its array
        own_blocks = self.ctx.assembly_index.datasets(path)
        return (own_blocks or blocks), (assoc or "CELLS"), [array_name], ""


def geometry_columns(blocks, assoc):
    """[(name, numpy vector)] — where each row of a geometry node is,
    over its blocks in the Values table's index order: POINTS -> X, Y, Z
    (the file's coordinates: Z is not exaggerated), then the measured
    depth of the points of a well's trajectory, log or markers (the
    reader's "MD" point array); CELLS -> I, J, K
    (1-based) on an IJK grid, nothing on any other (the manager, 21/10:
    a cell's centre X Y Z said nothing, its id and I J K do)."""
    import numpy as np
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from fesviz.engine.node_kinds import is_ijk_grid
    if assoc == "POINTS":
        xyz = []
        for dataset, _flat_index in blocks:
            points = dataset.GetPoints()
            point_count = dataset.GetNumberOfPoints()
            xyz.append(vtk_to_numpy(points.GetData()).astype(float).reshape(-1, 3)
                       if points is not None and point_count else np.zeros((0, 3)))
        xyz = np.concatenate(xyz) if xyz else np.zeros((0, 3))
        columns = [("X", xyz[:, 0]), ("Y", xyz[:, 1]), ("Z", xyz[:, 2])]
        md_arrays = [dataset.GetPointData().GetArray("MD") for dataset, _flat_index in blocks]
        if md_arrays and all(md_array is not None and md_array.GetNumberOfComponents() == 1
                             and md_array.GetNumberOfTuples() == dataset.GetNumberOfPoints()
                             for md_array, (dataset, _flat_index) in zip(md_arrays, blocks)):
            columns.insert(0, ("MD", np.concatenate([vtk_to_numpy(md_array).astype(float) for md_array in md_arrays])))
        return columns
    if not blocks or not all(is_ijk_grid(dataset) for dataset, _flat_index in blocks):
        return []
    ijk = []
    for dataset, _flat_index in blocks:
        cell_count = dataset.GetNumberOfCells()
        extent = list(dataset.GetExtent())
        cells_along_i, cells_along_j = max(1, extent[1] - extent[0]), max(1, extent[3] - extent[2])
        cells = np.arange(cell_count, dtype=np.int64)
        ijk.append(np.stack([cells % cells_along_i + extent[0] + 1,
                             (cells // cells_along_i) % cells_along_j + extent[2] + 1,
                             cells // (cells_along_i * cells_along_j) + extent[4] + 1], axis=1))
    ijk = np.concatenate(ijk)
    return [("I", ijk[:, 0]), ("J", ijk[:, 1]), ("K", ijk[:, 2])]


def cell_points(blocks, cells, xyz=True, cap=32):
    """{cell: {"ids", "xyz", "more"}} — the points of each of `cells`
    (global cell indices, blocks order) by their global ids (the Values
    table's point id, blocks order too) and, with `xyz`, their file
    coordinates; at most `cap` a cell (None: all), `more` the rest (a
    point set's one cell holds every point). One VTK lookup a cell: for
    a page, or an export's rows, never a whole grid at once."""
    import bisect
    from vtkmodules.vtkCommonCore import vtkIdList
    first_cells, first_points, cell_count, point_count = [], [], 0, 0
    for dataset, _flat_index in blocks:
        first_cells.append(cell_count)
        first_points.append(point_count)
        cell_count += dataset.GetNumberOfCells()
        point_count += dataset.GetNumberOfPoints()
    point_ids, points_of_cell = vtkIdList(), {}
    for global_cell in cells:
        global_cell = int(global_cell)
        if global_cell < 0 or global_cell >= cell_count or global_cell in points_of_cell:
            continue
        block_index = bisect.bisect_right(first_cells, global_cell) - 1
        dataset = blocks[block_index][0]
        dataset.GetCellPoints(global_cell - first_cells[block_index], point_ids)
        points_in_cell = point_ids.GetNumberOfIds()
        local_ids = [point_ids.GetId(id_index)
                     for id_index in range(points_in_cell if cap is None else min(points_in_cell, cap))]
        entry = {"ids": [first_points[block_index] + local_id for local_id in local_ids],
                 "more": points_in_cell - len(local_ids)}
        if xyz:
            entry["xyz"] = [list(dataset.GetPoint(local_id)) for local_id in local_ids]
        points_of_cell[global_cell] = entry
    return points_of_cell


def block_column(blocks, assoc, name, component=None, ghosts=True):
    """The whole array `name` over the node's blocks as ONE numpy vector
    (global index order = blocks order), read the way the colour reads
    it: a vector's chosen `component`, its magnitude when none is
    (property_values.reduce_components). With `ghosts`, the cells a
    block blanks (vtkGhostType: inactive cells carry a 0.0 fill) are
    NaN, as every value reader masks them."""
    import numpy as np
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from fesviz.engine import property_values
    block_values = []
    for dataset, _flat_index in blocks:
        value_count = dataset.GetNumberOfPoints() if assoc == "POINTS" else dataset.GetNumberOfCells()
        block_data = dataset.GetPointData() if assoc == "POINTS" else dataset.GetCellData()
        array = block_data.GetArray(name)
        if array is None:
            block_values.append(np.full(value_count, np.nan))
            continue
        values = property_values.reduce_components(vtk_to_numpy(array), component)
        ghost_array = block_data.GetArray("vtkGhostType") if ghosts else None
        if ghost_array is not None:
            ghost_flags = vtk_to_numpy(ghost_array).ravel()
            if ghost_flags.size == values.size:
                values[ghost_flags != 0] = np.nan
        block_values.append(values)
    return np.concatenate(block_values) if block_values else np.zeros(0)
