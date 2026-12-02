"""What lights cells in a view: the Values view's rows (`node_highlight`),
"highlight where" and the well cells, and the selection they leave. The
Values view itself is units/values; the pure numpy helpers of the matching
(`highlight_plan`, `composite_id_triplets`, `well_path_samples`) are
app/boot's, imported when first needed: boot makes the units."""
import time

import numpy as np
from paraview import servermanager
from paraview import simple as pvsimple

from fesviz.app.scene import selection_sources
from fesviz.engine import log_track
from fesviz.engine import node_facts
from fesviz.engine import property_values
from fesviz.engine import source_resolver
from fesviz.engine import stats_supports
from fesviz.engine.blocks import block_column
from fesviz.engine.utils.naming import make_valid_vtk_name
from fesviz.units.base import Unit


class ValuesHighlights(Unit):
    """The server side of the highlights: the rows of the Values view (the
    widget `fesviz_attributes`, mounted by app/views/values_panel) and the
    assistant's "light the cells where" and "the cells the wells cross"
    (app/assistant_host), lit in the 3D views and on the logs of the log
    view (`ui_log_lit`, app/views/welllog_panel).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the reader, the active source, the
    render scheduler, the selection of the 3D views, the active nodes and the
    multi-view. The rest is named:

    - `blocks`: the datasets and arrays of the session's nodes (engine/blocks.Blocks, made in app/boot);
    - `clear_selection_of(view_id, source)`: the source's selection cleared when the view holds it (units/selection_state);
    - `derived_array_name(path)`: a formula's name on screen, "ƒ name" (units/formulas);
    - `drop_block_highlight()`: the tree's block highlight dropped, a highlight taking the one selection channel (units/rep_highlight, made after this unit);
    - `is_property_path(path)`: whether a node carries values (app/features/stepped_read);
    - `own_selection(view_id)`: the source's selection made the view's, drawn there only (units/selection_state);
    - `publish_cell_counts(view_id)`: the highlighted cells counted per tree row, published (units/session_rows);
    - `real_idx_for(view_id, path)`: the realization a view shows of a property (app/boot);
    - `say_took(what, started, detail)`: how long a gesture took, in the session's log (units/property_slicer, made after this unit).
    """

    # the Values view's rows, and the assistant's highlights
    controllers = ("node_highlight", "highlight_where", "well_cells_where")
    # the samples lit on the logs the log view draws: {well: {log: [measured depths]}}
    owned_keys = {"ui_log_lit": {}}

    def __init__(self, core, *, blocks, clear_selection_of, derived_array_name, drop_block_highlight,
                 is_property_path, own_selection, publish_cell_counts, real_idx_for, say_took):
        self.active_data_source = core.active_data_source
        self.source_registry = core.source_registry
        self.scheduler = core.scheduler
        self.selection = core.selection
        self.activation = core.activation
        self.blocks = blocks
        self.clear_selection_of = clear_selection_of
        self.derived_array_name = derived_array_name
        self.drop_block_highlight = drop_block_highlight
        self.is_property_path = is_property_path
        self.own_selection = own_selection
        self.publish_cell_counts = publish_cell_counts
        self.real_idx_for = real_idx_for
        self.say_took = say_took
        # view -> {log path: [its samples highlighted]}: a log drawn as a graph is
        # no block of the source's representations, its graph draws them
        # (units/log_tracks)
        core.ctx.log_samples_lit = {}
        # view -> (the node the Values view reads, its rows highlighted): a row
        # held from the log view is said back to the table
        core.ctx.values_held = {}
        super().__init__(core)

    # ---- the Values view's rows --------------------------------------------------------

    def node_highlight(self, indices, view_id, centre=True):
        """Highlight the cells / points of the active node's block whose
        GLOBAL indices (the Values table's index column) are given — a
        ParaView ID selection on the composite source, drawn by every
        representation of that source. [] clears it."""
        self.ctx.values_held[str(view_id)] = (self.activation.values_path(str(view_id)),
                                              [int(index) for index in indices or []])
        try:
            is_log = self._lit_log_samples(view_id, list(indices or []), centre)
            # a log's samples (a frame's, read sample by sample) are lit by its
            # graph or tube alone: no selection of the source's, whose points
            # are no sample's place
            if is_log or not (indices or []):
                self.select_ids(None, "CELLS", [], str(view_id))
                self.selection.drop(str(view_id), pick=False)
            elif not self._rows_held(indices, view_id):
                return
            self.selection.clear_origin(str(view_id))
            self.publish_cell_counts(str(view_id))
        except Exception as exc:
            print(f"[fespp] node highlight error ({view_id}):", exc, flush=True)
            return
        self.scheduler.mark_all_dirty()
        self.scheduler.flush()

    def _rows_held(self, indices, view_id):
        """The rows `indices` of the view's page selected in 3D and held as
        the view's selection; False when they light nothing there."""
        blocks, association, _wanted, error = self.blocks.of_view_node(view_id)
        if error:
            return False
        page = (self.state.ui_node_values_by_view or {}).get(view_id) or {}
        if page.get("rows_lit") is False:
            return False      # rows that are no place in the view: a frame's logs
        # a geometry read by its points: the rows are points
        if page.get("geometry") and page.get("assoc") in ("CELLS", "POINTS"):
            association = page["assoc"]
        # a marker frame: a row is a marker, lit by every cell of what
        # is drawn for it — and not held: no cell to keep or remove
        ranges = page.get("row_cells")
        if ranges:
            indices = sorted({cell for index in indices if 0 <= int(index) < len(ranges)
                              for cell in range(ranges[int(index)][0], sum(ranges[int(index)]))})
            association = "CELLS"
            if not indices:
                return False
        # a property read on a part: a row is a cell (an interval) of
        # the part, drawn as the grid cell it lies in
        if page.get("part"):
            indices = self._part_cells(view_id, page["part"], indices)
            if not indices:
                return False
        self.select_ids(blocks, association, indices, str(view_id))
        # highlighted CELLS are a selection like a pick's: the grid's
        # tree row then offers "+" (keep / remove them)
        if association == "CELLS" and not ranges:
            self.selection.hold(str(view_id), _ids_by_flat(blocks, sorted(int(index) for index in indices)))
        elif association == "POINTS":
            # a point set's rows are its points: a selection of them,
            # kept as points (app/scene/selection_sources)
            by_flat = _ids_by_flat(blocks, indices, points=True)
            if by_flat:
                self.selection.hold(str(view_id), by_flat, points=set(by_flat))
        return True

    def _part_cells(self, view_id, part, indices):
        """The grid cells the rows `indices` of a property read on the part
        `part` lie in."""
        path = self.activation.values_path(view_id)
        cell_map = stats_supports.cell_map(self.source_registry, part, self.blocks.rep_path_of(path), self.tree)
        ids = cell_map[0] if cell_map is not None else []
        return sorted({int(ids[index]) for index in indices
                       if 0 <= int(index) < len(ids) and ids[int(index)] >= 0})

    # ---- the samples lit on the logs ---------------------------------------------------

    def _rows_logs(self, view_id, path):
        """The logs a row of the card is a sample of (engine/node_facts), a
        frame's when the card reads it sample by sample."""
        page = (self.state.ui_node_values_by_view or {}).get(view_id) or {}
        return node_facts.sampled_logs(self.tree, path, page.get("assoc") == "POINTS")

    def _lit_log_samples(self, view_id, indices, centre=False):
        """The samples of the logs the card's rows are (`indices`, its rows)
        highlighted on their graphs, or none any more; True when its rows are
        log samples. `centre`: the log view brings the first of them to its
        middle (a row clicked in the Values view, not a sample clicked in the
        log view itself)."""
        view_id = str(view_id)
        path = self.activation.values_path(view_id) if indices else ""
        logs = self._rows_logs(view_id, path)
        if logs:
            self.ctx.log_samples_lit[view_id] = {log: sorted(int(index) for index in indices) for log in logs}
        else:
            self.ctx.log_samples_lit.pop(view_id, None)
        # and in the log view: their measured depths, on the logs' curves of their well
        said = self._depths_lit(view_id, path, logs, indices, centre) if logs else {}
        if said != (getattr(self.state, "ui_log_lit", None) or {}):
            self.state.ui_log_lit = said
        return bool(logs)

    def _depths_lit(self, view_id, path, logs, indices, centre):
        """{well: {log title: [measured depths]}} of the samples `indices`
        of `logs`, the log views brought to the first one with `centre`; {}
        when their depths are not read."""
        depths = self._log_depths(view_id, path, logs)
        if not depths:
            return {}
        measured = np.concatenate(depths)
        picked = sorted(int(index) for index in indices if 0 <= int(index) < len(measured))[:5000]
        wellbore_id = self.tree.find_parent_node_id_with_type(self.tree.find_node_id(path), "Wellbore")
        well = (self.tree.find_title(wellbore_id) or "") if wellbore_id is not None else ""
        titles = [self.tree.find_title(self.tree.find_node_id(log)) or "" for log in logs]
        if not (well and picked):
            return {}
        said = {well: {title: [float(measured[index]) for index in picked] for title in titles if title}}
        if centre:
            self._log_view_centred(well, next((title for title in titles if title), ""), float(measured[picked[0]]))
        return said

    def _log_depths(self, view_id, path, logs):
        """The measured depths of the samples the view's node reads: the
        log's own, or a frame's (its rows are its nodes, which every log of
        it stands on: the depths of any of them)."""
        blocks, _association, wanted, error = self.blocks.of_view_node(view_id)
        if path in logs:
            read = ([log_track.samples(dataset, wanted[0]) for dataset, _flat in blocks or ()]
                    if wanted and not error else [])
            return [got[2] for got in read if got is not None and got[2] is not None]
        names = {make_valid_vtk_name(self.tree.find_title(self.tree.find_node_id(log)) or "") for log in logs}
        for dataset, _flat in (blocks or ()) if not error else ():
            point_data = dataset.GetPointData() if hasattr(dataset, "GetPointData") else None
            name = next((array_name for array_name in names
                         if point_data is not None and point_data.GetArray(array_name) is not None), None)
            got = log_track.samples(dataset, name) if name else None
            if got is not None and got[2] is not None:
                return [got[2]]
        return []

    def _log_view_centred(self, well, curve, measured_depth):
        """Every log view brings the measured depth `measured_depth` of the
        curve `curve` of the wellbore `well` to its middle (its focus, `n`
        counting the asks)."""
        multi_view = self.multi_view()
        for panel_id in (multi_view.panel_ids_of_kind("welllog") if multi_view is not None else ()):
            name = f"welllog_focus__{panel_id}"
            asks = int((getattr(self.state, name, None) or {}).get("n") or 0) + 1
            self.state[name] = {"well": well, "curve": curve, "md": measured_depth, "n": asks}

    # ---- the assistant's highlights -----------------------------------------------------

    def highlight_where(self, payload, view_id):
        """Highlight the cells / points of the active PROPERTY whose value is
        within `payload` = [lo, hi] (None = an open bound) — the assistant's
        "light the cells where PHIT > 0.2". The selection `node_highlight`
        draws, found here from the same blocks and the same array the Values
        table pages through: every other cell stays in sight, nothing is
        filtered. NaN never matches, nor does an inactive cell (its 0.0 fill
        is flagged by `vtkGhostType`, as property_values folds it). A vector
        is read on the session's chosen component (ui_vector_component), as
        the colour and the statistics read it. Returns {count, total, valid,
        array, assoc} — `valid` the cells that carry a value — or {error};
        past HIGHLIGHT_MAX_IDS matches nothing is selected (an earlier
        highlight is put out) and `too_many` carries the limit."""
        from fesviz.app.boot import highlight_plan
        try:
            bounds = _bounds(payload)
        except (TypeError, ValueError):
            return {"error": f"Bounds not understood: {payload!r}."}
        if bounds == (None, None):
            return {"error": "No bound given."}
        path = self.activation.values_path(view_id)
        if not self.is_property_path(path):
            return {"error": "The active node is not a property: activate one first."}
        try:
            read = self._where_values(view_id, path)
            if isinstance(read, str):
                return {"error": read}
            blocks, association, values, ghost, array = read
            plan = highlight_plan(values, ghost, *bounds)
            if plan["too_many"]:
                print(f"[fespp] highlight where ({view_id}): {plan['count']} matches,"
                      f" over {plan['too_many']} — nothing selected", flush=True)
            # past the limit the reply says nothing is lit: an earlier highlight goes out
            lit = [] if plan["too_many"] else plan["idx"]
            self._select_matches(blocks, association, lit, str(view_id))
            self.record_selection(str(view_id), blocks, association, lit)
        except Exception as exc:
            print(f"[fespp] highlight where error ({view_id}):", exc, flush=True)
            return {"error": f"Highlight unavailable: {exc}"}
        self.scheduler.mark_all_dirty()
        self.scheduler.flush()
        out = {key: plan[key] for key in ("count", "total", "valid")}
        out.update(array=array, assoc=association)
        if plan["too_many"]:
            out["too_many"] = plan["too_many"]
        return out

    def _where_values(self, view_id, path):
        """(blocks, association, values, ghost flags, array name) of the
        active property `path` as highlight_where matches it, or the error it
        says."""
        blocks, association, wanted, error = self.blocks.of_view_node(view_id)
        if error:
            return error
        if node_facts.is_derived(path):
            # a recipe's values, in its grid's blocks order (an inactive
            # cell is already NaN in them)
            values = property_values.values_for(self.state, self.tree, self.source_registry, path,
                                                self.blocks.rep_path_of(path))
            if values is None:
                return "The values of this derived property cannot be read now."
            return blocks, association, np.asarray(values, dtype=float).ravel(), None, self.derived_array_name(path)
        if not wanted:
            return "The active property has no values here."
        values = _block_component(blocks, association, wanted[0], property_values.component_choice(self.state, path))
        ghost = block_column(blocks, association, "vtkGhostType", ghosts=False)
        return blocks, association, values, ghost, wanted[0]

    def well_cells_where(self, payload, view_id):
        """Light the grid cells the wells go through (the assistant's
        "highlight the cells the wells cross").

        Found from the geometry, no blocked wellbore needed: each trajectory
        (`payload["trajectories"]`, rep paths) is walked a metre at a time
        (well_path_samples) and every point looked up in the grid
        (`payload["grid"]`, its rep path) with a static cell locator; a cell
        is crossed when a point falls in it. With `payload["array"]` (a
        property path of the grid) and `lo` / `hi`, a crossed cell is in the
        zone when its value is within (NaN and ghost cells never are). Those
        are lit (every crossed cell when no zone is given) as one composite
        ID selection, like highlight_where. Returns {"per": {trajectory
        path: {"crossed", "in"}}, "lit", "total"} (+ "too_many" past
        HIGHLIGHT_MAX_IDS, nothing lit) or {"error"}."""
        from vtkmodules.vtkCommonDataModel import vtkStaticCellLocator
        grid_path = str(payload.get("grid") or "")
        trajectories = [str(path) for path in (payload.get("trajectories") or []) if path]
        if not grid_path or not trajectories:
            return {"error": "No grid or no trajectory given."}
        try:
            blocks = self.blocks.of_rep(grid_path)
            if not blocks:
                return {"error": "The grid is not loaded."}
            locators, starts, total = _cell_locators(blocks, vtkStaticCellLocator)
            zone = self._zone(view_id, payload, grid_path, blocks, total) if payload.get("array") else None
            if isinstance(zone, str):
                return {"error": zone}
            started = time.perf_counter()
            crossed, lit = self._crossed(trajectories, locators, starts, zone)
            out = {"per": crossed, "lit": len(lit), "total": total}
            self._light_crossed(view_id, blocks, lit, out)
            self.say_took("well cells", started, f"({len(trajectories)} wells, {len(lit)} cells lit)")
        except Exception as exc:
            print(f"[fespp] well cells error ({view_id}):", exc, flush=True)
            return {"error": f"Well cells unavailable: {exc}"}
        self.scheduler.mark_all_dirty()
        self.scheduler.flush()
        return out

    def _zone(self, view_id, payload, grid_path, blocks, total):
        """[cell is in the zone] of the grid: its property `payload["array"]`
        within `lo` / `hi`; the error said when the array is not read."""
        from fesviz.app.boot import highlight_plan
        array_path = payload.get("array")
        _array, name, _source = source_resolver.resolve_array_for_path(
            self.source_registry, self.tree, grid_path, array_path,
            realization_idx=self.real_idx_for(view_id, array_path))
        if not name:
            return "Array not loaded (check it / open its eye)."
        values = _block_component(blocks, "CELLS", name, property_values.component_choice(self.state, array_path))
        ghost = block_column(blocks, "CELLS", "vtkGhostType", ghosts=False)
        low = float(payload["lo"]) if payload.get("lo") is not None else None
        high = float(payload["hi"]) if payload.get("hi") is not None else None
        plan = highlight_plan(values, ghost, low, high, limit=total + 1)
        zone = np.zeros(total, dtype=bool)
        zone[plan["idx"]] = True
        return zone

    def _crossed(self, trajectories, locators, starts, zone):
        """({trajectory: {"crossed", "in"}}, the cells lit) of the wells
        walked through the grid's cell locators."""
        from fesviz.app.boot import well_path_samples
        crossed, lit = {}, set()
        for trajectory in trajectories:
            points = self._trajectory_points(trajectory)
            if points is None:
                crossed[trajectory] = {"crossed": 0, "in": 0, "loaded": False}
                continue
            hit = set()
            for sample in well_path_samples(points):
                sample = (float(sample[0]), float(sample[1]), float(sample[2]))
                for index, locator in enumerate(locators):
                    cell_id = locator.FindCell(sample)
                    if cell_id >= 0:
                        hit.add(starts[index] + int(cell_id))
                        break
            inside = {cell for cell in hit if zone[cell]} if zone is not None else hit
            crossed[trajectory] = {"crossed": len(hit), "in": len(inside)}
            lit |= inside
        return crossed, lit

    def _light_crossed(self, view_id, blocks, lit, out):
        """The crossed cells `lit` selected in the view; past
        HIGHLIGHT_MAX_IDS none, and `out` says the limit."""
        from fesviz.app.boot import HIGHLIGHT_MAX_IDS
        if len(lit) > HIGHLIGHT_MAX_IDS:
            out["too_many"] = HIGHLIGHT_MAX_IDS
            lit_ids = []
        else:
            lit_ids = np.fromiter(sorted(lit), dtype=np.int64, count=len(lit))
        self._select_matches(blocks, "CELLS", lit_ids, str(view_id))
        self.record_selection(str(view_id), blocks, "CELLS", lit_ids)

    def _trajectory_points(self, rep_path):
        """The points of a trajectory's line(s), in order along them, as an
        (n, 3) array; None when the block is not loaded or has no point."""
        from vtkmodules.util.numpy_support import vtk_to_numpy
        lines = []
        for dataset, _flat in self.blocks.of_rep(rep_path):
            if dataset.GetNumberOfPoints() == 0 or dataset.GetPoints() is None:
                continue
            points = vtk_to_numpy(dataset.GetPoints().GetData()).astype(float)
            ids = []
            for cell_index in range(dataset.GetNumberOfCells()):
                cell = dataset.GetCell(cell_index)
                if cell.GetCellDimension() != 1:
                    continue
                point_ids = cell.GetPointIds()
                ids += [point_ids.GetId(index) for index in range(point_ids.GetNumberOfIds())]
            lines.append(points[ids] if ids else points)
        return np.concatenate(lines) if lines else None

    # ---- the selection they leave -------------------------------------------------------

    def record_selection(self, view_id, blocks, association, indices):
        """A highlight made by value or by the table is a SELECTION of this
        view like a pick's: its cells are kept per block, so the grid's tree
        row offers "+" (keep / remove them) and the Values card marks them
        (the PO, 15/10: a highlight asked of the assistant gave no "+")."""
        by_flat = {}
        if association == "CELLS" and indices is not None and len(indices):
            by_flat = _ids_by_flat(blocks, indices)
        if association == "POINTS" and indices is not None and len(indices):
            # a point set's points are a selection like its cells would be
            by_flat = _ids_by_flat(blocks, indices, points=True)
            if by_flat:
                self.selection.hold(view_id, by_flat, points=set(by_flat))
                self.publish_cell_counts(view_id)
                return
        if by_flat:
            self.selection.hold(view_id, by_flat)
        else:
            self.selection.drop(view_id, pick=False)
        self.publish_cell_counts(view_id)

    def _select_matches(self, blocks, association, indices, view_id):
        """highlight_where's selection: ONE composite ID selection, its
        triplets built in numpy (composite_id_triplets), view `view_id`'s; no
        match clears it."""
        from fesviz.app.boot import composite_id_triplets
        source = self._selection_source()
        sizes = [dataset.GetNumberOfPoints() if association == "POINTS" else dataset.GetNumberOfCells()
                 for dataset, _flat in blocks]
        triplets = composite_id_triplets(sizes, [flat for _dataset, flat in blocks], indices)
        self._select(triplets.tolist(), association, source, view_id)

    def select_ids(self, blocks, association, indices, view_id):
        """Turn GLOBAL indices (cumulative across the rep's blocks, the Values
        table's index column) into a composite ID selection on the active
        source, view `view_id`'s — drawn in that view only. Empty indices
        clear it."""
        source = self._selection_source()
        ids = [int(index) for index in (indices or [])]
        self._select(_page_triplets(blocks, association, ids) if ids and blocks else [],
                     association, source, view_id)

    def _selection_source(self):
        """The display source's proxy, its ONE selection channel taken from
        the tree's block highlight."""
        self.drop_block_highlight()
        return servermanager._getPyProxy(self.active_data_source.get_display_source())

    def _select(self, triplets, association, source, view_id):
        """The composite ids `triplets` ([flat, 0, id, ...]) selected on
        `source`, the view's selection; none clears it."""
        if triplets:
            pvsimple.SelectCompositeDataIDs(
                IDs=triplets,
                FieldType="POINT" if association == "POINTS" else "CELL",
                Source=source)
            self.own_selection(view_id)
        else:
            self.clear_selection_of(view_id, source)


def _bounds(payload):
    """(low, high) of highlight_where's `payload` [lo, hi] as numbers, None
    for an open bound; TypeError or ValueError when they are no numbers."""
    low, high = (list(payload or []) + [None, None])[:2]
    return (float(low) if low is not None else None), (float(high) if high is not None else None)


def _block_component(blocks, association, name, component):
    """`block_column` without the ghost mask: the highlights apply their own
    (blanked cells are left out of a match, not NaN-ed)."""
    return block_column(blocks, association, name, component, ghosts=False)


def _ids_by_flat(blocks, indices, points=False):
    """{flat: [local ids]} of the GLOBAL `indices` (the Values table's index
    column) in each block, in their order: cell ids, or with `points` the
    point ids of the point sets' blocks — the only blocks a selection keeps
    as points."""
    by_flat, start = {}, 0
    wanted = np.asarray(indices, dtype=np.int64)
    for dataset, flat in blocks:
        count = dataset.GetNumberOfPoints() if points else dataset.GetNumberOfCells()
        if flat >= 0 and (not points or selection_sources.is_point_cloud(dataset)):
            local = wanted[(wanted >= start) & (wanted < start + count)] - start
            if local.size:
                by_flat[flat] = local.tolist()
        start += count
    return by_flat


def _page_triplets(blocks, association, ids):
    """[flat, 0, local id, ...] of the GLOBAL `ids` of a page of the Values
    table, walked in Python (composite_id_triplets is the numpy one)."""
    triplets, start = [], 0
    wanted = set(ids)
    for dataset, flat in blocks:
        count = dataset.GetNumberOfPoints() if association == "POINTS" else dataset.GetNumberOfCells()
        for index in wanted:
            if start <= index < start + count and flat >= 0:
                triplets += [flat, 0, index - start]
        start += count
    return triplets


def _cell_locators(blocks, locator_class):
    """A built cell locator per dataset of `blocks`, the global index each
    starts at, and the cells they hold in all."""
    locators, starts, total = [], [], 0
    for dataset, _flat in blocks:
        locator = locator_class()
        locator.SetDataSet(dataset)
        locator.BuildLocator()
        locators.append(locator)
        starts.append(total)
        total += dataset.GetNumberOfCells()
    return locators, starts, total
