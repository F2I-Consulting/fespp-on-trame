"""The Values card's Map (the PO, 03/11: "une visualisation en plus de
cells / points qui montre le tableau avec les valeurs et leur couleur de la
colormap"): one K layer of an IJK grid as a table — I across, J down as on
a map — each cell its value and its colour in the view's colour table, dressed
as its eye would dress it when no eye paints it: the active property, or on the
grid's own row the property that paints it. On the velocity model's grid
(units/time_depth_tree) a cell's value is edited: the model's cell set by
hand, the grid rewritten.

State:   ``ui_node_map_by_view[vid]`` = {array, k, nk, ni, nj, rows (nj rows
         of ni values, the last J first), colors (the same, "#rrggbb" | None),
         editable} | {error}.
Gestures: ``controller.node_values_map({k}, vid)``, ``controller.node_map_cell({i,
         j, k, v}, vid)``.
"""
import numpy as np

from fesviz.engine import categorical_palette
from fesviz.engine import ranges
from fesviz.engine import resqml_epc
from fesviz.engine import source_resolver
from fesviz.engine import stats_supports
from fesviz.engine import values_table
from fesviz.units.base import Unit

MAX_CELLS = 40000      # cells of one layer the map shows at most


class ValuesMap(Unit):
    """The server side of the Map of the Values view (the widget
    `fesviz_attributes`, mounted by app/views/values_panel).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the reader and the active nodes. The
    rest is named:

    - `blocks`: the datasets and arrays of the session's nodes (engine/blocks.Blocks, made in app/boot).
    """

    # the Map's layer asked, a cell of the velocity model edited
    controllers = ("node_values_map", "node_map_cell")
    # the layer each view's Map shows
    owned_keys = {"ui_node_map_by_view": {}}

    def __init__(self, core, *, blocks):
        self.source_registry = core.source_registry
        self.activation = core.activation
        self.blocks = blocks
        super().__init__(core)

    def node_values_map(self, request, view_id):
        """The Map of the layer `request["k"]` of the active node's grid in
        the view, read on `request["part"]` (the page's own part when None)."""
        view_id = str(view_id or "")
        try:
            self._said(view_id, self._layer(view_id, int((request or {}).get("k") or 0), (request or {}).get("part")))
        except Exception as exc:
            print(f"[fespp] values map error ({view_id}):", exc, flush=True)
            self._said(view_id, {"error": f"Map unavailable: {exc}"})

    def node_map_cell(self, edit, view_id):
        """A cell of the velocity model's grid set from the map: the model's
        cell set by hand (units/time_depth), the grid rewritten a second
        later (units/time_depth_tree)."""
        view_id = str(view_id or "")
        edit = dict(edit or {})
        path = self.activation.values_path(view_id)
        if not self._model_grid(self.blocks.rep_path_of(path) if path else ""):
            print(f"[fespp] values map ({view_id}): a cell edited off the velocity model refused", flush=True)
            return
        self.controller.time_depth_law_edit({"op": "cell", "i": edit.get("i"), "j": edit.get("j"),
                                             "k": edit.get("k"), "v": edit.get("v")})
        self.node_values_map({"k": edit.get("k")}, view_id)

    def _said(self, view_id, layer_map):
        """The view's Map shows `layer_map`."""
        maps = dict(getattr(self.state, "ui_node_map_by_view", None) or {})
        maps[view_id] = layer_map
        self.state.ui_node_map_by_view = maps

    def _model_grid(self, rep_path):
        """Whether `rep_path` is the grid of the velocity model in the tree."""
        current = self._hook("time_depth_tree_current", None)
        return bool(current) and rep_path in (current.get("grid"), current.get("container"))

    def _layer(self, view_id, k_layer, part=None):
        """The map of the layer `k_layer` of the active node's grid in
        `view_id`; `part` the part of it the Values view reads on ("" the
        whole grid; None: the one its page says)."""
        path = self.activation.values_path(view_id)
        rep_path = self.blocks.rep_path_of(path) if path else ""
        if not rep_path:
            return {"error": "No grid for this node."}
        scene = (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)
        entry = scene.block_state.get(rep_path) if scene is not None else None
        painting = entry.color_array if entry is not None and (entry.assoc or "CELLS") == "CELLS" else ""
        # the active property's own array, else what paints the grid
        _blocks, association, wanted, why = self.blocks.of_view_node(view_id)
        name = wanted[0] if path != rep_path and wanted and association == "CELLS" else painting
        if not name:
            return {"error": why or "The map reads a cell property: click one in the tree, or open its eye."}
        grid = self._grid_values(rep_path, name)
        if isinstance(grid, str):
            return {"error": grid}
        values, (width, height, layers) = grid
        k_layer = max(0, min(int(k_layer), layers - 1))
        layer = values.reshape(layers, height, width)[k_layer]
        keep = self._kept(view_id, part, rep_path, (layers, height, width), k_layer)
        lut = None if scene is None else (scene.scoped_lut(name) if name == painting
                                          else self._table(scene, rep_path, path, name, values))
        colors = None if lut is None else _layer_colours(lut, layer, keep)
        rows = [[None if (keep is not None and not keep[row, column]) or not np.isfinite(value)
                 else round(float(value), 4) for column, value in enumerate(layer[row])]
                for row in range(height - 1, -1, -1)]
        return {"array": (entry.label if entry is not None and name == painting else "") or name,
                "k": k_layer, "nk": layers, "ni": width, "nj": height, "rows": rows, "colors": colors,
                "editable": self._model_grid(rep_path) and name in resqml_epc.TITLES}

    def _grid_values(self, rep_path, name):
        """(the values of the cell array `name` of the grid's IJK block, one
        per cell — a vector's magnitude —, (ni, nj, nk)), or what the map
        says when it cannot read them."""
        from vtkmodules.util.numpy_support import vtk_to_numpy
        grids = [dataset for dataset, _flat in (self.ctx.assembly_index.datasets(rep_path) or ())
                 if hasattr(dataset, "GetExtent")]
        if not grids:
            return "The map reads an IJK grid: this node has none loaded."
        extent = grids[0].GetExtent()
        width, height, layers = extent[1] - extent[0], extent[3] - extent[2], extent[5] - extent[4]
        if width * height > MAX_CELLS:
            return f"A layer of {width} × {height} cells is too wide for the map ({MAX_CELLS} at most)."
        array = grids[0].GetCellData().GetArray(name)
        if array is None or array.GetNumberOfTuples() != width * height * layers:
            return f"{name} is not one value per cell of the grid."
        values = np.asarray(vtk_to_numpy(array), float)
        if values.ndim > 1:
            values = np.linalg.norm(values, axis=1)
        return values, (width, height, layers)

    def _kept(self, view_id, part, rep_path, shape, k_layer):
        """[j, i] -> whether a cell of the layer lies in the part read on
        (an extract, a subrepresentation: its cells alone, the others
        blank); None for the whole grid. `part` None: the page's own."""
        if part is None:
            part = ((getattr(self.state, "ui_node_values_by_view", None) or {}).get(view_id) or {}).get("part")
        part = str(part or "")
        if not part:
            return None
        cell_map = stats_supports.cell_map(self.source_registry, part, rep_path, self.tree)
        return values_table.layer_in_part(cell_map[0] if cell_map is not None else None, shape, k_layer)

    def _table(self, scene, rep_path, path, name, values):
        """The view's colour table of `name`. Painting nothing in this view,
        it is dressed as an eye would: by code when the property has codes,
        else on the range of its values."""
        lut = scene.scoped_lut(name)
        if lut is None or any(entry.color_array == name for entry in scene.block_state.values()):
            return lut
        _association, _name, source = source_resolver.resolve_array_for_path(self.source_registry, self.tree,
                                                                             rep_path, path)
        codes, _why = categorical_palette.categories_for(self.tree, rep_path, name, source, "CELLS",
                                                         reader=self.source_registry.shared_source())
        if codes:
            categorical_palette.apply(lut, codes)
            return lut
        categorical_palette.tame(lut)
        finite = values[np.isfinite(values)]
        if finite.size and not scene.range_pinned(lut):
            lut.RescaleTransferFunction(*ranges.widen_for_bar(float(finite.min()), float(finite.max())))
        return lut


def _layer_colours(lut, layer, keep):
    """The colours of the layer's cells in the table `lut`, "#rrggbb", the
    last J first; None for a cell outside the part kept."""
    from vtkmodules.util.numpy_support import numpy_to_vtk, vtk_to_numpy
    height, width = layer.shape
    flat = numpy_to_vtk(np.ascontiguousarray(layer.ravel()), deep=1)
    mapped = lut.GetClientSideObject().MapScalars(flat, 0, -1)
    rgba = vtk_to_numpy(mapped).reshape(height, width, -1)
    return [[None if keep is not None and not keep[row, column] else _hex(rgba[row, column])
             for column in range(width)] for row in range(height - 1, -1, -1)]


def _hex(rgba):
    """"#rrggbb" of an RGBA of 0-255 channels."""
    return "#%02x%02x%02x" % tuple(int(channel) for channel in rgba[:3])
