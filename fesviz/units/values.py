"""The Values view: one page of the values of the node a 3D view has active
(a geometry by its cells or its points, a property on its whole grid or on
a part of it), every row it keeps as CSV, its Read and its Keep / Remove,
and the log view's pointer on the log it reads.

The view reads values, the highlights draw a selection: `node_highlight`,
its rows lit in the views, is app/features/values_highlights'. The table
itself (filter, page, CSV) is engine/values_table; the datasets of a node
and the columns read off them, engine/blocks."""
import numpy as np

from fesviz.engine import derived_props
from fesviz.engine import geo
from fesviz.engine import log_track
from fesviz.engine import node_facts
from fesviz.engine import property_values
from fesviz.engine import stats_supports
from fesviz.engine import values_table
from fesviz.engine import welllog_dispatch
from fesviz.engine.blocks import ARRAY_NOT_READ, NOT_READ, block_column, cell_points, geometry_columns
from fesviz.engine.utils import csv_export
from fesviz.engine.utils.naming import make_valid_vtk_name

# above as many rows the converted elevation is left out: it is computed
# for every row, at every page
CONVERT_MAX = 2_000_000

# how a log frame is read: its logs, one row each, or its samples
LOG_READINGS = [
    {"value": "CELLS", "label": "Logs",
     "title": "One row per log of the frame: its samples, the measured depths it runs between, its range"},
    {"value": "POINTS", "label": "Samples",
     "title": "One row per sample: its measured depth, where it is, the logs read"}]


class Values:
    """The server side of the Values view (the widget `fesviz_attributes`,
    mounted by app/views/values_panel).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the reader, the active nodes, the eyes,
    the selection, the app's events and the multi-view. The rest is named:

    - `blocks`: the datasets and arrays of the session's nodes (engine/blocks.Blocks, made in app/boot);
    - `derived_array_name(path)`: a formula's name on screen, "ƒ name" (app/features/formulas);
    - `derived_values`: {formula path: (values, assoc, array name)}, the formulas drawn (app/features/formulas);
    - `eye_driven_colors`: {view: {selector: eyed property path}}, what the eyes coloured (a dict of app/boot);
    - `is_property_path(path)`: whether a node carries values (app/features/stepped_read);
    - `real_idx_for(view_id, path)`: the realization a view shows of a property (app/boot);
    - `refresh_values(view_id)`: the view's page asked again as it stands (app/features/selection_state);
    - `panel_tick_read(paths, on_cancel)`: nodes read into no 3D view, a panel's tick (app/features/stepped_read);
    - `extract_cells(extract)`: {source flat: cell ids} a selection extract holds (app/features/picking).

    Without `panel_tick_read` no node is offered to be read; without
    `extract_cells` the cells of an extract are not read.
    """

    def __init__(self, core, *, blocks, derived_array_name, derived_values, eye_driven_colors,
                 is_property_path, real_idx_for, refresh_values, panel_tick_read=None, extract_cells=None):
        self.state = core.state
        self.controller = core.controller
        self.ctx = core.ctx
        self.tree = core.tree
        self.source_registry = core.source_registry
        self.active_data_source = core.active_data_source
        self.activation = core.activation
        self.eyes = core.eyes
        self.selection = core.selection
        self.lifecycle = core.lifecycle
        self.multi_view = core.mv
        self.blocks = blocks
        self.derived_array_name = derived_array_name
        self.derived_values = derived_values
        self.eye_driven_colors = eye_driven_colors
        self.is_property_path = is_property_path
        self.real_idx_for = real_idx_for
        self.refresh_values = refresh_values
        self.panel_tick_read = panel_tick_read
        self.extract_cells = extract_cells
        # view -> the node the view asked to read: its page comes again once it is
        self.reading = {}
        self._wire()

    def _wire(self):
        """What the widget and the log view call (controller name -> method),
        then the state and the events the page follows (keys -> method)."""
        controllers = {
            "node_values": self.node_values,
            "node_values_csv": self.node_values_csv,
            "values_node_moved": self.values_node_moved,
            "values_read": self.values_read,
            "values_extract": self.values_extract,
            "values_hover": self.values_hover,
            "welllog_cursor": self.welllog_cursor,
            "welllog_pick": self.welllog_pick,
        }
        for name, method in controllers.items():
            self.controller.set(name)(method)
        # a read asks again every page shown, then the page of a node the
        # view asked to read (`values_read`): asked last, that one is shown
        self.state.change("ui_loaded_array_paths", "ui_loaded_rep_paths")(self._values_follow_loads)
        self.state.change("ui_loaded_array_paths", "ui_loaded_rep_paths")(self._read_from_the_card)
        self.state.change("ui_active_node_by_view", "fespp_last_render_panel_id")(self._values_view_title)
        self.lifecycle.on("session_rows", self._values_follow_extracts)

    # ---- what the widget asks --------------------------------------------------------

    def node_values(self, request, view_id, limit=200):
        """One PAGE of the active node's values for the Attributes card
        (`values_table.query` reads the request, `_values_table` the columns,
        engine/values_table filters and pages them); the page says how many
        cells of the node are selected (`picked`) and which of its rows are
        (`picked_rows`). Numpy over the client-side blocks."""
        pages_by_view = dict(self.state.ui_node_values_by_view or {})
        query = values_table.query(request)
        try:
            table = self._values_table(view_id, query)
            page = table["page"] if "page" in table else self._page(view_id, table, query, limit)
        except Exception as exc:
            print(f"[fespp] node values error ({view_id}):", exc, flush=True)
            page = {"error": f"Values unavailable: {exc}"}
        # every page says its Hide NaN, an error's included: a page asked
        # again by the server (a read, a tick) keeps it
        pages_by_view[view_id] = dict(page, hide_nan=page.get("hide_nan", query["hide_nan"]))
        self.state.ui_node_values_by_view = pages_by_view

    def node_values_csv(self, request, view_id):
        """Every row the card keeps — all its pages, the first
        values_table.CSV_MAX_ROWS — as the CSV its Copy CSV hands over (the
        manager, 21/10). The answer goes to `ui_node_values_csv_by_view`
        under the request's number `n`, which the widget waits for: {n,
        name, text} or {n, error}."""
        request_number = request.get("n") if isinstance(request, dict) else None
        query = values_table.query(request)
        title = (self.state.ui_active_node_by_view or {}).get(view_id) or ""
        csv_name = self._csv_name(view_id)
        try:
            table = self._values_table(view_id, query)
            answer = (_page_csv(table["page"], title, csv_name) if "page" in table
                      else {"name": csv_name, "text": self._table_csv(table, query, title)})
        except Exception as exc:
            print(f"[fespp] node values csv error ({view_id}):", exc, flush=True)
            answer = {"error": str(exc)}
        # only the last answer is kept: a text can weigh megabytes
        self.state.ui_node_values_csv_by_view = {view_id: dict(answer, n=request_number)}

    def values_node_moved(self, view_id):
        """The card reads another node: its page goes, and the card asks for
        the new one as its key moves. A node with nothing read has nothing to
        wait for: its page, which says so, comes at once."""
        page = {}
        try:
            path = self.activation.values_path(view_id)
            if not derived_props.is_derived(path) and self._extract_at(view_id, path) is None:
                error = self.blocks.of_view_node(view_id)[3]
                if error:
                    page = self._error_page(view_id, error)
        except Exception as exc:
            print(f"[fespp] values of another node ({view_id}):", exc, flush=True)
        pages_by_view = dict(self.state.ui_node_values_by_view or {})
        pages_by_view[view_id] = page
        self.state.ui_node_values_by_view = pages_by_view

    def values_read(self, path, view_id):
        """The card's "Read": the node it shows read — into no 3D view, as a
        tick in a panel's tree —, its values paged once it is."""
        tree = self.tree
        if not path or self.panel_tick_read is None or tree.find_node_id(path) is None:
            return
        self.reading[str(view_id)] = path
        print(f"[fespp] journal values ({view_id}): {tree.find_title(tree.find_node_id(path))} read from the card",
              flush=True)
        self.panel_tick_read([path], lambda: self.reading.pop(str(view_id), None))

    def values_extract(self, mode, view_id):
        """The Values card's Keep / Remove (the manager, 29/10): the cells its
        rows highlight — or the 3D selection holds — kept, or taken out, as a
        new object under the grid: the tree row's own gesture
        (app/features/extracts.selection_extract)."""
        view_id = str(view_id or "")
        path = self.activation.values_path(view_id)
        rep_path = self.blocks.rep_path_of(path) if path else ""
        if not rep_path:
            print(f"[fespp] values extract ({view_id}): no object active", flush=True)
            return
        self.controller.selection_extract({"path": rep_path, "mode": "remove" if mode == "remove" else "keep"}, view_id)

    # ---- the log view ----------------------------------------------------------------

    def welllog_cursor(self, hit):
        """The log view's pointer: on a sample of the column holding the log
        the Values view reads, that view turns to the nearest row and marks
        it; anywhere else (another column, off the tracks: `hit` {}) it marks
        none. The sample is lit in the 3D views drawing the logs under the
        pointer, the Values view open or not (app/features/log_tracks)."""
        hit = hit if isinstance(hit, dict) else {}
        measured_depth = _hit_md(hit)
        light_cursor = getattr(self.ctx, "welllog_cursor_lit", None)
        if light_cursor is not None:
            light_cursor(str(hit.get("well") or ""),
                         [str(curve) for curve in hit.get("curves") or ()] if measured_depth is not None else [],
                         measured_depth if measured_depth is not None else 0.0)
        view_id = str(getattr(self.state, "fespp_last_render_panel_id", "") or "")
        page = (self.state.ui_node_values_by_view or {}).get(view_id) or {}
        if self._on_values_column(view_id, page, hit):
            self._page_again(view_id, page, measured_depth)
        elif page.get("cursor") is not None:
            self._page_said(view_id, cursor=None)

    def welllog_pick(self, hit):
        """A click in the log view: on the column holding the log the Values
        view reads, the sample nearest it is held — its row selected there,
        lit in the views —; a click anywhere else lets it go."""
        hit = hit if isinstance(hit, dict) else {}
        view_id = str(getattr(self.state, "fespp_last_render_panel_id", "") or "")
        page = (self.state.ui_node_values_by_view or {}).get(view_id) or {}
        if self._on_values_column(view_id, page, hit):
            self._page_again(view_id, page, _hit_md(hit), hold=True)
        elif self._held_rows(view_id) and self._values_logs(view_id, page)[1]:
            self.controller.node_highlight([], view_id)
            self._page_said(view_id, held=[])

    def values_hover(self, event, view_id):
        """A row of the Values view under the pointer (`event` {row, md}, None
        once it leaves the table), the view reading a log or a frame sample by
        sample: that sample lit in blue on its logs in the 3D views drawing
        them and crossed on their curves in the log view — what the log view's
        own cursor lights."""
        view_id = str(view_id or "")
        page = (self.state.ui_node_values_by_view or {}).get(view_id) or {}
        well_title, log_titles = self._values_logs(view_id, page) if isinstance(event, dict) else ("", set())
        pointed_sample = values_table.pointed_sample(event, well_title, log_titles)
        light_cursor = getattr(self.ctx, "welllog_cursor_lit", None)
        if light_cursor is not None:
            light_cursor(pointed_sample["well"] if pointed_sample else "",
                         pointed_sample["curves"] if pointed_sample else [],
                         pointed_sample["md"] if pointed_sample else 0.0)
        if pointed_sample != getattr(self.state, "ui_log_pointer", None):
            self.state.ui_log_pointer = pointed_sample

    def _values_logs(self, view_id, page):
        """(wellbore title, {log titles}) of what the Values view of `view_id`
        reads sample by sample: a log, or a log frame's logs read by their
        samples; ("", set()) for anything else."""
        tree = self.tree
        path = self.activation.values_path(view_id)
        log_paths = node_facts.sampled_logs(tree, path, page.get("assoc") == "POINTS") if path else []
        node_id = tree.find_node_id(path) if log_paths else None
        wellbore_id = tree.find_parent_node_id_with_type(node_id, "Wellbore") if node_id is not None else None
        log_titles = {tree.find_title(tree.find_node_id(log_path)) or "" for log_path in log_paths} - {""}
        return ((tree.find_title(wellbore_id) or "") if wellbore_id is not None else ""), log_titles

    def _on_values_column(self, view_id, page, hit):
        """The log view's pointer stands on a sample of the column holding
        the log the Values view reads (engine/values_table.on_log_column)."""
        well_title, log_titles = self._values_logs(view_id, page)
        return (_hit_md(hit) is not None and "MD" in (page.get("columns") or ())
                and values_table.on_log_column(hit, well_title, log_titles))

    def _page_again(self, view_id, page, measured_depth, hold=False):
        """The Values page of `view_id` again, the row nearest `measured_depth` marked
        (and held) — its filter, Hide NaN and reading kept."""
        self.node_values({"offset": 0, "only": page.get("only"), "hide_nan": page.get("hide_nan"),
                          "assoc": page.get("assoc") or "", "part": page.get("part") or "",
                          "filters": page.get("filters") or [], "cursor_md": measured_depth, "hold": hold}, view_id)

    def _held_rows(self, view_id):
        """The rows of the node the Values view of `view_id` reads that are held
        (highlighted), [] when they were another node's."""
        path, rows = (getattr(self.ctx, "values_held", None) or {}).get(str(view_id)) or ("", [])
        return list(rows) if path and path == self.activation.values_path(str(view_id)) else []

    def _page_said(self, view_id, **changes):
        """The page the Values view of `view_id` shows, with `changes` made."""
        pages_by_view = dict(self.state.ui_node_values_by_view or {})
        if pages_by_view.get(view_id):
            pages_by_view[view_id] = dict(pages_by_view[view_id], **changes)
            self.state.ui_node_values_by_view = pages_by_view

    # ---- what the page follows -------------------------------------------------------

    def _values_follow_loads(self, **_changes):
        """A property read after the card asked — its tick still loading:
        "Array not loaded" stayed beside a ticked, eyed row (the PO, 21/10)
        — one more ticked under a geometry, or a sub-representation or a
        blocked wellbore ticked (one more part to read a property on):
        every card showing a page, an error included, asks again."""
        for view_id, page in list((self.state.ui_node_values_by_view or {}).items()):
            if page:
                self.refresh_values(view_id)

    def _read_from_the_card(self, **_changes):
        """A node the view asked to read (`values_read`) is read: its page
        from the first row, its Hide NaN kept."""
        loaded_paths = set(getattr(self.state, "ui_loaded_array_paths", None) or ()) | set(
            getattr(self.state, "ui_loaded_rep_paths", None) or ())
        for view_id, path in list(self.reading.items()):
            if path in loaded_paths:
                self.reading.pop(view_id, None)
                page = (self.state.ui_node_values_by_view or {}).get(view_id) or {}
                self.controller.node_values({"offset": 0, "hide_nan": page.get("hide_nan")}, view_id)

    def _values_follow_extracts(self, vid):
        """An extract made, renamed or dropped, in any view: a property's
        "Read on" offers every view's extracts of its grid (the PO, 21/10:
        a new one showed only once something else moved)."""
        for view_id, page in list((self.state.ui_node_values_by_view or {}).items()):
            if page and page.get("supports"):
                self.refresh_values(view_id)

    def _values_view_title(self, **_changes):
        """The Values view's tab names what it reads."""
        multi_view = self.multi_view()
        view_in_use = getattr(self.state, "fespp_last_render_panel_id", "") or ""
        node_title = (self.state.ui_active_node_by_view or {}).get(view_in_use) or ""
        for panel_id in (multi_view.panel_ids_of_kind("values") if multi_view is not None else ()):
            multi_view.retitle(panel_id, f"Values · {node_title}" if node_title else "Values")

    # ---- the page --------------------------------------------------------------------

    def _page(self, view_id, table, query, limit):
        """The page of the `table` that the request `query` asks for, with
        what the widget shows around its rows."""
        conditions, filters_said = _conditions(table, query)
        offset, cursor = self._cursor_row(view_id, table, query, conditions, limit)
        page = values_table.page(table["names"], table["cols"], table["fcol"], table["picked"], query["only"],
                                 offset, limit, query["min"], query["max"], table["assoc"],
                                 table["geometry"], index=table["index"], total=table["total"],
                                 conds=conditions, hide_nan=query["hide_nan"], nan_all=table.get("nan_all", ()))
        page["cursor"] = cursor
        page["held"] = self._held_rows(view_id)
        labels, titles = self._labels(view_id, page.get("columns") or ())
        page.update(highlight=table["highlight"], supports=table["supports"], part=table["part"],
                    filters=filters_said, csv_name=self._csv_name(view_id), labels=labels, titles=titles)
        if self._frame_logs(view_id):
            page["readings"] = LOG_READINGS
        if table.get("row_names"):
            # a marker frame: each row under its marker's name
            page["row_names"] = {str(row[0]): table["row_names"][row[0]] for row in page["rows"]}
        for key in ("row_cells", "rows_lit", "single"):
            if table.get(key) is not None:
                page[key] = table[key]
        if table.get("cell_blocks"):
            # each row's cell: its points' ids and X Y Z, for this page
            cells = _row_cells(table, [row[0] for row in page["rows"]])
            points_of_cell = cell_points(table["cell_blocks"], [cell for cell in cells if cell >= 0])
            page["points"] = {str(row_index): points_of_cell.get(cell)
                              for row_index, cell in zip((row[0] for row in page["rows"]), cells)
                              if cell in points_of_cell}
            page["points_at"] = table["points_at"]
        return page

    def _cursor_row(self, view_id, table, query, conditions, limit):
        """(offset, cursor) of the page: with the log view's cursor
        (`query["cursor_md"]`) on a table with an MD column, the row nearest it
        and the offset of its page — held, it is selected —; else the
        request's offset and no cursor."""
        offset, cursor = query["offset"], None
        if query["cursor_md"] is not None and "MD" in table["names"]:
            # the row nearest the log view's cursor, among those the filter keeps: its page
            kept_rows, _filter_range = values_table.rows_of(
                table["cols"], table["fcol"], table["picked"], query["only"], query["min"], query["max"],
                table["total"], conditions, query["hide_nan"], table.get("nan_all", ()))
            nearest_row, page_offset = values_table.nearest_row(
                table["cols"][table["names"].index("MD")], kept_rows, query["cursor_md"], limit)
            if nearest_row is not None:
                cursor, offset = nearest_row, page_offset
                if query["hold"]:
                    # held: selected in the table, lit in the views and the log view
                    self.controller.node_highlight([nearest_row], view_id, centre=False)
        return offset, cursor

    def _table_csv(self, table, query, title):
        """The CSV text of the rows of `table` the request `query` keeps (the first
        values_table.CSV_MAX_ROWS), under a header saying how they were
        read and filtered."""
        conditions, _filters_said = _conditions(table, query)
        kept_rows, _filter_range = values_table.rows_of(
            table["cols"], table["fcol"], table["picked"], query["only"], query["min"], query["max"],
            table["total"], conditions, query["hide_nan"], table.get("nan_all", ()))
        max_rows = values_table.CSV_MAX_ROWS
        filter_text = values_table.conditions_text(table["names"], conditions)
        header = csv_export.header_lines("values", [
            ("node", title),
            ("read on", stats_supports.title_of(self.tree, table["part"]) if table["part"] else None),
            ("read by", table["index"] + "s" if table.get("row_names")
             else "points" if table["assoc"] == "POINTS" else "cells"),
            ("filter", filter_text),
            ("selected only", "yes" if query["only"] else None),
            ("NaN", values_table.nan_said(table["names"], table["cols"], table["fcol"], conditions,
                                          table.get("nan_all", ()))
             if query["hide_nan"] else None),
            ("rows", f"the first {max_rows} of {kept_rows.size}" if kept_rows.size > max_rows else kept_rows.size),
        ])
        points = None
        if table.get("cell_blocks"):
            # each row's cell's points, by id (their X Y Z are the rows
            # of the same node read by its points)
            cells = _row_cells(table, kept_rows[:max_rows].tolist())
            points_of_cell = cell_points(table["cell_blocks"], [cell for cell in cells if cell >= 0],
                                         xyz=False, cap=None)
            points = [(points_of_cell.get(cell) or {}).get("ids", []) for cell in cells]
        return values_table.csv_text(
            table["names"], table["cols"], kept_rows, header, index=table["index"],
            points=points, points_at=table.get("points_at", 0), row_names=table.get("row_names"))

    def _csv_name(self, view_id):
        """The file a Copy CSV of this view's card hands over: one rule, the
        server's (engine/utils/csv_export), said with every page."""
        return csv_export.file_name("values", (self.state.ui_active_node_by_view or {}).get(view_id) or "")

    def _labels(self, view_id, columns):
        """What the card writes over the columns of places: the horizontal
        axes as the object's CRS names them and the vertical as the elevation
        or the time it is in the file, each with its unit — the values are
        the file's, whatever domain the view draws (an object in depth read
        from a view in time stays in depth); a measured depth with the datum
        it counts from and its unit. (labels, titles): `titles` says of the
        elevation of an object in time that it is converted."""
        labels, titles = {}, {}
        ctx = self.ctx
        try:
            path = self.activation.values_path(view_id) or ""
            rep_path = self.blocks.rep_path_of(path) if path else ""
            domain_of, domain_crs = getattr(ctx, "domain_of_path", None), getattr(ctx, "domain_crs", None)
            own_domain = domain_of(rep_path) if domain_of is not None and rep_path else None
            if own_domain in ("depth", "time") and domain_crs is not None:
                crs = domain_crs(own_domain)
            else:
                view_crs = getattr(ctx, "view_crs", None)
                crs = view_crs(view_id) if view_crs is not None else None
            x_title, y_title, z_title = geo.axes_grid_titles(crs)
            labels.update(X=x_title, Y=y_title, Z=z_title)
            if "Elevation" in columns or "Time" in columns:
                converted = "Elevation" in columns and "Time" in columns
                depth_unit = geo.depth_unit(domain_crs("depth") if domain_crs is not None else None) or "m"
                time_unit = (str((crs or {}).get("time_unit") or "").strip() if own_domain == "time" else "") or "ms"
                labels["Elevation"] = f"Elevation ({depth_unit})" + (" · T→D" if converted else "")
                labels["Time"] = f"Time ({time_unit})"
                if converted:
                    titles["Elevation"] = "Converted from its time with the active velocity model"
            if "MD" in columns:
                md_label = self._md_label(view_id)
                if md_label is not None:
                    labels["MD"] = md_label
        except Exception as exc:
            print(f"[fespp] values: the columns keep their letters ({exc!r})", flush=True)
        try:
            # a property's or a log's column with its unit, as the file declares it
            labels.update(values_table.unit_labels(columns, self._column_units(view_id), labels))
        except Exception as exc:
            print(f"[fespp] values: the columns keep no unit ({exc!r})", flush=True)
        return labels, titles

    def _md_label(self, view_id):
        """The label over the measured depths of what the Values view of
        `view_id` reads under a well, "MD from <datum> (<unit>)"; None
        under no well."""
        tree = self.tree
        node_id = tree.find_node_id(self.activation.values_path(view_id) or "")
        assembly = getattr(tree, "_data_assembly", None)
        while node_id and assembly is not None and not welllog_dispatch.is_well(tree, node_id):
            node_id = assembly.GetParent(node_id)
        if not (node_id and node_id > 0):
            return None
        md_unit, _tvd_unit, datum, _xy_unit = welllog_dispatch._depth_refs(
            self.active_data_source.get_source(), tree, node_id)
        return ("MD" + (f" from {datum['ref']}" if datum and datum.get("ref") else "")
                + (f" ({md_unit})" if md_unit else ""))

    def _column_units(self, view_id):
        """{column name: unit} of the properties and logs under the object the
        Values view of `view_id` reads, a column being named as the view
        names its array (make_valid_vtk_name of the node's title)."""
        tree = self.tree
        path = self.activation.values_path(view_id) or ""
        extract = self._extract_at(view_id, path)
        rep_path = ((extract.get("rep_path") or "") if extract is not None
                    else (self.blocks.rep_path_of(path) if path else ""))
        units = {}
        if derived_props.is_derived(path):
            # a property made in the session: its recipe holds its name and unit
            store = derived_props.get_store()
            recipe = store.get(path) if store is not None else None
            if recipe and recipe.get("uom"):
                units[recipe.get("vtk_name") or ""] = recipe["uom"]
        assembly = getattr(tree, "_data_assembly", None)
        if assembly is None:
            return units
        # a frame's logs stand under it, a grid's properties beside it in its properties folder
        to_visit = [node_id for node_id in (tree.find_node_id(root_path)
                                            for root_path in node_facts.unit_roots(rep_path or path))
                    if node_id is not None]
        while to_visit:
            node_id = to_visit.pop()
            unit = node_facts.unit_of(tree, tree.find_path(node_id) or "")
            if unit:
                units.setdefault(make_valid_vtk_name(tree.find_title(node_id) or ""), unit)
            to_visit.extend(assembly.GetChild(node_id, child_index)
                            for child_index in range(assembly.GetNumberOfChildren(node_id)))
        return units

    def _error_page(self, view_id, error):
        """The page of a node the card cannot read: a marker's depth, else
        the reason — a node not read yet offered to be read (`read`)."""
        page = self._marker_md_page(view_id) or {"error": error}
        path = self.activation.values_path(view_id) if error in (NOT_READ, ARRAY_NOT_READ) else ""
        node_id = self.tree.find_node_id(path) if path else None
        if node_id is not None and self.panel_tick_read is not None and "error" in page:
            title = self.tree.find_title(node_id) or "This node"
            page = {"error": f"{title} is not read yet.", "read": path, "read_title": title}
        return page

    def _marker_md_page(self, view_id):
        """A wellbore marker's measured depth, shaped as the one row its
        Values panel shows.

        The MD is in no XML part: FESPP reads it from the frame's NodeMd
        array in the HDF5 and puts it on the assembly node. Markers are the
        bulk of a well tree, and their depth is the one number a reader
        wants, so this is where it belongs, next to the values of every
        other node. Returns None when the node has no MD.
        """
        path = self.activation.values_path(view_id)
        node_id = self.tree.find_node_id(path) if path else None
        assembly = getattr(self.tree, "_data_assembly", None)
        if node_id is None or assembly is None:
            return None
        try:
            md_attribute = assembly.GetAttributeOrDefault(node_id, "md", None)
            measured_depth = float(md_attribute) if md_attribute is not None else None
        except Exception as exc:
            print(f"[fespp] marker MD unreadable ({path}): {exc}", flush=True)
            return None
        if measured_depth is None:
            return None
        return {"count": 1, "total": 1, "offset": 0, "assoc": "POINTS",
                "columns": ["index", "MD"], "rows": [[0, measured_depth]],
                "min": None, "max": None}

    # ---- the tables ------------------------------------------------------------------

    def _values_table(self, view_id, query):
        """The columns the card shows for the active node: {names, cols,
        fcol (the column the filter reads), picked, assoc, geometry, index
        (the first column's name), highlight (the column painting the view),
        supports, part, cell_blocks, cell_of, points_at}; {"page": …} when
        the node has none to page through (an error, a marker's depth).
        Read by its cells, a row's cell has points (the PO, 21/10): the
        grid cell `cell_of[row]` (the row itself when None) of
        `cell_blocks`, listed in a column at `points_at`."""
        path = self.activation.values_path(view_id)
        if derived_props.is_derived(path):
            return self._property_table(view_id, path, query)
        extract = self._extract_at(view_id, path)
        if extract is not None:
            return self._extract_table(extract, query)
        blocks, assoc, array_names, error = self.blocks.of_view_node(view_id)
        # a marker carries no per-cell array to page through; its MD is
        # what it has, and it is not in the XML (see _marker_md_page)
        if error:
            return {"page": self._error_page(view_id, error)}
        # a property reads its own array (engine/blocks.Blocks.of_view_node's rule)
        if path != (self.blocks.rep_path_of(path) or "") and self.is_property_path(path) and array_names:
            return self._property_table(view_id, path, query, blocks, assoc, array_names[0])
        marker_table = self._markers_table(view_id, path, blocks, query)
        if marker_table is not None:
            return marker_table
        logs = self._frame_logs(view_id)
        # a log frame opens on its samples; "Logs" gives one row per log
        if logs and query["assoc"] == "CELLS":
            return _logs_table(blocks, logs, query)
        frame_table = self._frame_table(self.blocks.rep_path_of(path), blocks, logs, query) if logs else None
        if frame_table is not None:
            return frame_table
        return self._geometry_table(view_id, path, blocks, query)

    def _markers_table(self, view_id, path, blocks, query):
        """A marker frame: one row per marker, a marker its own row alone; a
        wellbore marker not drawn: its depth alone ({"page": …}). None for
        any other node."""
        rep_path = self.blocks.rep_path_of(path) or ""
        markers = _marker_rows(blocks)
        if markers is not None:
            position_columns = self._verticals(rep_path, list(zip(["MD", "X", "Y", "Z"], markers[1])))
            names = [name for name, _column in position_columns]
            marker_title = self.tree.find_title(self.tree.find_node_id(path)) if path != rep_path else None
            kept_markers = [marker_index for marker_index, marker_name in enumerate(markers[0])
                            if marker_title is None or marker_name == marker_title]
            if kept_markers:
                table = _table(names, [column[kept_markers] for _name, column in position_columns],
                               names.index(query["filter"]) if query["filter"] in names else 0,
                               np.zeros(0, dtype=np.int64), "CELLS", False, total=len(kept_markers), index="marker")
                table["row_names"] = [markers[0][marker_index] for marker_index in kept_markers]
                # a row lights its marker: the cells of what is drawn for it,
                # [first, how many] among the node's cells
                cell_counts = [dataset.GetNumberOfCells() for dataset, _flat_index in blocks]
                first_cells = np.concatenate([[0], np.cumsum(cell_counts)[:-1]]).astype(int).tolist()
                table["row_cells"] = [[first_cells[marker_index], cell_counts[marker_index]]
                                      for marker_index in kept_markers]
                return table
        if path and path != rep_path:
            # a wellbore marker not drawn: its depth alone
            marker_page = self._marker_md_page(view_id)
            if marker_page:
                return {"page": marker_page}
        return None

    def _geometry_table(self, view_id, path, blocks, query):
        """A GEOMETRY node shows where each cell or point is, then the values
        of its ticked properties (the PO, 15/10). Read by its cells: a
        cell's id, its I J K on an IJK grid; by its points: a point's id
        and X Y Z (the manager, 21/10: a cell's centre said nothing). A
        point set is read by its points unless the reader asks for its
        cells (the PO, 20/10)."""
        # a well's trajectory, or a log frame read by its samples: its
        # points, each at its measured depth — its one polyline says nothing
        along_hole = all(dataset.GetPointData().GetArray("MD") is not None for dataset, _flat_index in blocks)
        assoc = query["assoc"] or ("POINTS" if along_hole else self._default_assoc(path))
        position_columns = self._verticals(self.blocks.rep_path_of(path) or "", geometry_columns(blocks, assoc))
        property_names, component_of, eyed_column = self._shown_properties(view_id, path, blocks, assoc)
        # a formula drawn in place of the grid is its column, and the marked one
        formula_column = self._derived_column(view_id, path, assoc)
        extra_columns = [formula_column] if formula_column is not None else []
        # with no column, still one row per cell or point: their ids
        total = sum(dataset.GetNumberOfPoints() if assoc == "POINTS" else dataset.GetNumberOfCells()
                    for dataset, _flat_index in blocks)
        if not property_names and not position_columns and not extra_columns and not total:
            return {"page": self._marker_md_page(view_id) or
                    {"count": 0, "offset": 0, "assoc": assoc,
                     "columns": ["index"], "rows": [], "total": 0}}
        columns = ([column for _name, column in position_columns]
                   + [block_column(blocks, assoc, name, component_of.get(name)) for name in property_names]
                   + [column for _name, column in extra_columns])
        names = ([name for name, _column in position_columns] + property_names
                 + [name for name, _column in extra_columns])
        # the min/max filter reads the column the reader chose, else the
        # first PROPERTY, else the first column (the PO, 20/10: on a
        # geometry it could only read X)
        filter_column = (names.index(query["filter"]) if query["filter"] in names
                         else len(position_columns) if len(names) > len(position_columns) else 0)
        # the selected cells of THIS node, as global indices (blocks order);
        # read by its points, a point set's selected points
        return _table(names, columns, filter_column, self._picked_globals(view_id, blocks, points=assoc == "POINTS"),
                      assoc, True, total=total,
                      highlight=(formula_column[0] if formula_column is not None
                                 else (eyed_column[0] if eyed_column else "")),
                      cell_blocks=blocks if assoc == "CELLS" else None, points_at=1 + len(position_columns))

    def _shown_properties(self, view_id, path, blocks, assoc):
        """(names, {name: component}, eyed column) of the properties a geometry's
        table shows: its ticked ones, and first the one painting it in this
        view when it is none of them (`_eyed_column`)."""
        ticked_arrays = self.blocks.ticked(blocks, self.blocks.rep_path_of(path), assoc)
        # a vector column reads the component the session chose for its
        # property, as the colour, the pick and the highlights do
        component_of = {array["name"]: property_values.component_choice(self.state, array["path"])
                        for array in ticked_arrays}
        names = [array["name"] for array in ticked_arrays]
        # the property whose eye is open in THIS view, the one painting the
        # grid, is marked (the manager, 21/10)
        eyed_column = self._eyed_column(view_id, path, assoc)
        if eyed_column and eyed_column[0] not in names:
            names.insert(0, eyed_column[0])
            component_of[eyed_column[0]] = (property_values.component_choice(self.state, eyed_column[1])
                                            if eyed_column[1] else None)
        return names, component_of, eyed_column

    def _extract_at(self, view_id, path):
        """The selection extract a session row names (``session://<view>/<id>``),
        None for any other row."""
        if not str(path or "").startswith("session://"):
            return None
        return next((extract for extract in (self.selection.extracts.get(view_id) or [])
                     if extract.get("path") == path), None)

    def _extract_table(self, extract, query):
        """A selection extract: its grid read on the extract's cells alone, one
        row per cell — the grid cell, its I J K and points, the grid's ticked
        properties —, as a property is read on a part of its grid."""
        rep_path = extract.get("rep_path") or ""
        grid_blocks = self.blocks.of_rep(rep_path) or []
        held_cells = self.extract_cells(extract) if self.extract_cells is not None else {}
        first_cell_of, cell_count = {}, 0
        for dataset, flat_index in grid_blocks:
            first_cell_of[flat_index] = cell_count
            cell_count += dataset.GetNumberOfCells()
        grid_cells = sorted(int(first_cell_of[flat_index]) + int(cell)
                            for flat_index, cells in held_cells.items() if flat_index in first_cell_of
                            for cell in cells)
        if not grid_cells:
            return {"page": {"error": f"{extract.get('title') or 'This extract'}: its cells could not be read"
                                      " on its grid."}}
        grid_cells = np.asarray(grid_cells, dtype=np.int64)
        position_columns = self._verticals(rep_path, geometry_columns(grid_blocks, "CELLS"))
        ticked_arrays = self.blocks.ticked(grid_blocks, rep_path, "CELLS")
        columns = ([column for _name, column in position_columns]
                   + [block_column(grid_blocks, "CELLS", array["name"],
                                   property_values.component_choice(self.state, array["path"]))
                      for array in ticked_arrays])
        names = (["grid cell"] + [name for name, _column in position_columns]
                 + [array["name"] for array in ticked_arrays])
        columns = [grid_cells] + [np.asarray(column)[grid_cells] for column in columns]
        filter_column = (names.index(query["filter"]) if query["filter"] in names
                         else (1 + len(position_columns) if len(names) > 1 + len(position_columns) else 0))
        return _table(names, columns, filter_column, np.zeros(0, dtype=np.int64), "CELLS", False,
                      total=len(grid_cells), index="cell", cell_blocks=grid_blocks, cell_of=grid_cells,
                      points_at=2 + len(position_columns))

    def _property_table(self, view_id, path, query, blocks=None, assoc="CELLS", name=""):
        """A property node: its values over its grid, read like the grid
        (I J K, a cell's points; a point's X Y Z: the PO, 21/10), or over the
        part of the grid the reader picked (`query["part"]`, offered in
        `supports`: the manager, 21/10, wanted the values of one property on
        the whole grid, a sub-representation or a blocked wellbore). A
        formula is no array of the blocks (the PO, 15/10: "Array not loaded"
        on it): its recipe's values, in its grid's blocks order."""
        tree = self.tree
        is_derived = derived_props.is_derived(path)
        rep_path = derived_props.parse_path(path)[0] if is_derived else self.blocks.rep_path_of(path)
        parts = stats_supports.parts_of(tree, rep_path, getattr(self.state, "ui_loaded_rep_paths", None) or [])
        # the whole grid is always offered: the choice is seen before a
        # part exists (the PO, 21/10: it went unnoticed)
        supports = ([{"value": "", "label": "Whole grid"}]
                    + [{"value": part, "label": stats_supports.part_label(tree, part)} for part in parts])
        if is_derived:
            name = self.derived_array_name(path)
        if query["part"] in parts:
            return self._part_table(view_id, path, rep_path, query["part"], name, supports, query["filter"])
        if is_derived:
            formula_values = property_values.values_for(self.state, tree, self.source_registry, path, rep_path)
            if formula_values is None:
                reason = property_values.last_error()
                return {"page": {"error": "Values unavailable" + (f": {reason}" if reason else ".")}}
            property_column = np.asarray(formula_values, dtype=float).ravel()
            blocks = self.blocks.of_rep(rep_path) or []
            cell_count = sum(dataset.GetNumberOfCells() for dataset, _flat_index in blocks)
            point_count = sum(dataset.GetNumberOfPoints() for dataset, _flat_index in blocks)
            assoc = "POINTS" if property_column.size == point_count and property_column.size != cell_count else "CELLS"
        else:
            log_table = self._log_table(rep_path, blocks, name, query, supports)
            if log_table is not None:
                return log_table
            # the component the session chose for a vector property
            property_column = block_column(blocks, assoc, name, property_values.component_choice(self.state, path))
        position_columns = self._verticals(rep_path, geometry_columns(blocks, assoc))
        names = [column_name for column_name, _column in position_columns] + [name]
        return _table(names, [column for _column_name, column in position_columns] + [property_column],
                      names.index(query["filter"]) if query["filter"] in names else len(position_columns),
                      self._picked_globals(view_id, blocks, points=assoc == "POINTS"), assoc, False,
                      supports=supports, cell_blocks=blocks if assoc == "CELLS" else None,
                      points_at=1 + len(position_columns))

    def _log_table(self, rep_path, blocks, name, query, supports):
        """A well's log read as the log it is: one row per sample — its
        measured depth, where it is on the hole, its value, none where it
        holds none (engine/log_track.samples) —, not the points of the tube
        a view draws it with. None when its blocks are no log."""
        block_samples = [log_track.samples(dataset, name) for dataset, _flat_index in blocks or ()]
        if not block_samples or any(samples is None for samples in block_samples):
            return None
        centres = np.concatenate([samples[0] for samples in block_samples])
        values = np.concatenate([samples[1] for samples in block_samples])
        position_columns = [("X", centres[:, 0]), ("Y", centres[:, 1]), ("Z", centres[:, 2])]
        if all(samples[2] is not None for samples in block_samples):
            position_columns.insert(0, ("MD", np.concatenate([samples[2] for samples in block_samples])))
        position_columns = self._verticals(rep_path, position_columns)
        names = [column_name for column_name, _column in position_columns] + [name]
        table = _table(names, [column for _column_name, column in position_columns] + [values],
                       names.index(query["filter"]) if query["filter"] in names else len(position_columns),
                       np.zeros(0, dtype=np.int64), "POINTS", False, total=len(values),
                       supports=supports, index="sample")
        # a sample highlighted is lit on its graph or tube (app/features/log_tracks) and in the log view;
        # one at a time
        table["single"] = True
        return table

    def _part_table(self, view_id, path, rep_path, part, name, supports, filter_name=""):
        """The property read on a part of its grid (engine/stats_supports,
        the Statistics rows' reading): one row per cell of the part — per
        interval of a blocked wellbore, with its length — and the grid cell
        it lies in (-1: in none), with that cell's I J K and points (the PO,
        21/10: a part read like its grid)."""
        tree, source_registry = self.tree, self.source_registry
        part_values = stats_supports.part_values(self.state, tree, source_registry, part, path, rep_path,
                                                 real_idx=self.real_idx_for(view_id, path))
        cell_map = stats_supports.cell_map(source_registry, part, rep_path, tree) if part_values else None
        if cell_map is None:
            return {"page": {"error": f"{stats_supports.title_of(tree, part)}: "
                                      f"{stats_supports.last_error() or 'its values could not be read'}",
                             "supports": supports, "part": part}}
        grid_cells = np.asarray(cell_map[0], dtype=np.int64)
        grid_blocks = self.blocks.of_rep(rep_path) or []
        # the grid's I J K read at each row's grid cell (-1 where it lies in
        # none); the grid cells are the cell map's, the blocks' order
        ijk_columns = []
        if grid_blocks and sum(dataset.GetNumberOfCells() for dataset, _flat_index in grid_blocks) == cell_map[2]:
            in_a_cell = grid_cells >= 0
            for axis, column in geometry_columns(grid_blocks, "CELLS"):
                axis_values = np.full(grid_cells.size, -1, dtype=np.int64)
                axis_values[in_a_cell] = column[grid_cells[in_a_cell]]
                ijk_columns.append((axis, axis_values))
        names = ["grid cell"] + [axis for axis, _values in ijk_columns] + [name]
        columns = [grid_cells] + [values for _axis, values in ijk_columns] + [part_values["values"]]
        if part_values["length"] is not None:
            names.append("length")
            columns.append(np.asarray(part_values["length"], dtype=float))
        # the 3D selection holds grid cells, not the part's rows
        return _table(names, columns, names.index(filter_name) if filter_name in names else 1 + len(ijk_columns),
                      np.zeros(0, dtype=np.int64), "CELLS", False,
                      index="interval" if part_values["length"] is not None else "cell",
                      supports=supports, part=part, cell_blocks=grid_blocks or None, cell_of=grid_cells,
                      points_at=2 + len(ijk_columns))

    def _frame_logs(self, view_id):
        """[(title, unit, array name)] of the logs of the log frame the card
        reads, None when it reads anything else (a log itself, a trajectory,
        a grid)."""
        path = self.activation.values_path(view_id)
        rep_path = self.blocks.rep_path_of(path) if path else ""
        if not rep_path or (path != rep_path and self.is_property_path(path)):
            return None
        channels = welllog_dispatch.frame_channels(self.tree, self.tree.find_node_id(rep_path)) or ()
        return [(title, unit, make_valid_vtk_name(title)) for title, unit in channels] or None

    def _frame_table(self, rep_path, blocks, logs, query):
        """A log frame read sample by sample: one row per node of the frame —
        its measured depth, where it is on the hole, the value of each of its
        logs, none where a log holds none or is not read
        (engine/log_track.frame_table) —, not the points of the tubes a view
        draws them with. None when its blocks hold none of its logs."""
        frame_samples = log_track.frame_table([(name, _log_samples(blocks, name)) for _title, _unit, name in logs])
        if frame_samples is None:
            return None
        centres, measured_depths, log_columns = frame_samples
        position_columns = [("X", centres[:, 0]), ("Y", centres[:, 1]), ("Z", centres[:, 2])]
        if measured_depths is not None:
            position_columns.insert(0, ("MD", measured_depths))
        position_columns = self._verticals(rep_path, position_columns)
        names = [name for name, _column in position_columns] + [name for name, _column in log_columns]
        # the filter starts on the measured depth: each log holds values on a
        # stretch of its own, and Hide NaN on one of them would hide the others'
        filter_column = (names.index(query["filter"]) if query["filter"] in names
                         else names.index("MD") if "MD" in names else len(position_columns))
        # a sample highlighted is lit on its logs' graphs or tubes and in the log view; one at a time
        table = _table(names, [column for _name, column in position_columns]
                       + [column for _name, column in log_columns], filter_column,
                       np.zeros(0, dtype=np.int64), "POINTS", False, total=len(centres), index="sample")
        table["single"] = True
        # Hide NaN leaves out the samples where none of its logs holds a value
        table["nan_all"] = list(range(len(position_columns), len(names)))
        return table

    def _verticals(self, rep_path, position_columns):
        """`position_columns` [(name, vector)] with the file's Z given as the object's own
        vertical, whatever domain the view draws: the **Elevation** of an
        object in depth (negative downward, as a view in depth draws it), the
        two-way **Time** of an object in time (as the file counts it, positive
        downward) and, next to that time, the Elevation the active velocity
        model converts it to. Time to depth is the one conversion: a depth is
        never given a time. The converted elevation is left out without a
        model or above CONVERT_MAX rows."""
        index_of = {name: index for index, (name, _column) in enumerate(position_columns)}
        if not {"X", "Y", "Z"} <= set(index_of):
            return position_columns
        z_values = np.asarray(position_columns[index_of["Z"]][1], float)
        domain_of = getattr(self.ctx, "domain_of_path", None)
        if (domain_of(rep_path) if domain_of is not None and rep_path else "depth") != "time":
            return position_columns[:index_of["Z"]] + [("Elevation", z_values)] + position_columns[index_of["Z"] + 1:]
        vertical_columns = [("Time", -z_values)]
        convert_cube = getattr(self.ctx, "time_depth_convert_cube", None)
        cube = convert_cube() if convert_cube else None
        if cube is not None and 0 < len(z_values) <= CONVERT_MAX:
            try:
                x_values, y_values = (np.asarray(position_columns[index_of[axis]][1], float) for axis in ("X", "Y"))
                vertical_columns.append(("Elevation", -cube.to_depth(x_values, y_values, -z_values)))
            except Exception as exc:
                print(f"[fespp] values: the time not converted to an elevation ({exc!r})", flush=True)
        return position_columns[:index_of["Z"]] + vertical_columns + position_columns[index_of["Z"] + 1:]

    def _default_assoc(self, path):
        """How a geometry node is read when the reader has not said: a point
        set by its points (FESPP draws it as ONE poly-vertex cell holding
        every point: one row of cells says nothing), anything else by its
        cells."""
        rep_path = self.blocks.rep_path_of(path) if path else ""
        node_id = self.tree.find_node_id(rep_path) if rep_path else None
        return "POINTS" if node_id is not None and (self.tree.find_type(node_id) or "") == "PointSet" else "CELLS"

    def _eyed_column(self, view_id, path, assoc):
        """(array name, property path) of the property painting the node's
        grid in this view — the one whose eye is open — when its values are
        of `assoc`; None when the grid is drawn in one colour."""
        rep_path = self.blocks.rep_path_of(path) if path else ""
        scene = (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)
        if not rep_path or scene is None:
            return None
        selector = rep_path
        block_state = scene.block_state.get(selector)
        if block_state is None or not block_state.color_array or (block_state.assoc or "CELLS") != assoc:
            return None
        return block_state.color_array, (self.eye_driven_colors.get(view_id) or {}).get(selector) or ""

    def _derived_column(self, view_id, path, assoc):
        """("ƒ name", values) of the formula drawn in place of the node's
        grid in this view, its values of `assoc`; None when none is."""
        rep_path = self.blocks.rep_path_of(path) if path else ""
        for eyed_path in self.eyes.get(view_id):
            drawn_formula = self.derived_values.get(eyed_path) if derived_props.is_derived(eyed_path) else None
            if (rep_path and drawn_formula is not None and self.blocks.rep_path_of(eyed_path) == rep_path
                    and drawn_formula[1] == assoc):
                return self.derived_array_name(eyed_path), np.asarray(drawn_formula[0], dtype=float).ravel()
        return None

    def _picked_globals(self, view_id, blocks, points=False):
        """The cells of `blocks` this view's selection holds, as global
        indices in the blocks' order (the Values table's index column);
        with `points`, the points it holds of a point set's blocks (the
        selection keeps point ids for those, app/scene/selection)."""
        picked, block_start = [], 0
        selected_ids = self.selection.cells.get(view_id) or {}
        point_flats = self.selection.points_of(view_id)
        for dataset, flat_index in blocks:
            block_size = dataset.GetNumberOfPoints() if points else dataset.GetNumberOfCells()
            if (flat_index in point_flats) == points:
                picked += [block_start + local_id for local_id in selected_ids.get(flat_index, ())
                           if 0 <= local_id < block_size]
            block_start += block_size
        return np.array(sorted(set(picked)), dtype=np.int64)


# ---- the tables, from what they are given alone --------------------------------------

def _table(names, columns, filter_column, picked, assoc, geometry, *, total=0, highlight="",
           supports=(), part="", cell_blocks=None, cell_of=None, points_at=0, index=None):
    """The card's table as node_values and node_values_csv read it (see
    Values._values_table for the keys); `index` names the first column, a
    point's id or a cell's unless said otherwise."""
    return {"names": names, "cols": columns, "fcol": filter_column, "picked": picked,
            "assoc": assoc, "geometry": geometry, "total": total,
            "index": index or ("point id" if assoc == "POINTS" else "cell id"),
            "highlight": highlight, "supports": list(supports), "part": part,
            "cell_blocks": cell_blocks, "cell_of": cell_of, "points_at": points_at}


def _conditions(table, query):
    """The card's rows of conditions for engine/values_table — [(column
    index, min, max, op)] — and as the page says them back, each
    column named ("" = the table's default, its first property)."""
    names = table["names"]
    filter_rows = query["filters"] or [{"column": query["filter"], "min": query["min"], "max": query["max"],
                                        "op": "and"}]
    conditions, filters_said = [], []
    for filter_row in filter_rows:
        column_name = filter_row["column"] or (names[table["fcol"]] if names else "")
        conditions.append((names.index(column_name) if column_name in names else -1,
                           filter_row["min"], filter_row["max"], filter_row["op"]))
        filters_said.append(dict(filter_row, column=column_name))
    return conditions, filters_said


def _row_cells(table, rows):
    """The grid cell of each row of a table: the row itself, or a part's
    `cell_of` (-1 where it lies in none)."""
    cell_of = table.get("cell_of")
    if cell_of is None:
        return [int(row) for row in rows]
    return [int(cell_of[row]) if 0 <= row < cell_of.size else -1 for row in rows]


def _page_csv(page, title, csv_name):
    """The answer of a Copy CSV on a page with no table: its error, or the
    one row of a marker's depth."""
    if not page.get("columns"):
        return {"error": page.get("error") or "nothing to export"}
    # a marker's depth: the one row it shows
    return {"name": csv_name, "text": csv_export.render(
        csv_export.header_lines("values", [("node", title)]),
        page["columns"], page["rows"])}


def _hit_md(hit):
    """The measured depth the log view's pointer stands at, None off its tracks."""
    measured_depth = next((depth.get("value") for depth in (hit or {}).get("depths") or ()
                           if str(depth.get("ref") or "").upper() == "MD"), None)
    return float(measured_depth) if isinstance(measured_depth, (int, float)) else None


def _marker_rows(blocks):
    """(names, [MD, X, Y, Z]) of the markers of a marker frame, one per
    block — FESPP draws each as a disk or a sphere, whose facets say
    nothing: its name (the block's "MarkerNames" table at its
    "MarkerNameId"), its measured depth (the block's "MD" field), the
    centre of what is drawn. None when a block is no marker."""
    names, rows = [], []
    for dataset, _flat_index in blocks:
        name_ids = dataset.GetCellData().GetArray("MarkerNameId") if dataset.GetNumberOfCells() else None
        name_table = dataset.GetFieldData().GetAbstractArray("MarkerNames")
        if name_ids is None or name_table is None:
            return None
        name_id = int(name_ids.GetTuple1(0))
        names.append(name_table.GetValue(name_id) if 0 <= name_id < name_table.GetNumberOfValues() else "")
        md_array = dataset.GetFieldData().GetArray("MD")
        bounds = dataset.GetBounds()
        rows.append([md_array.GetTuple1(0) if md_array is not None and md_array.GetNumberOfTuples() else np.nan,
                     (bounds[0] + bounds[1]) / 2, (bounds[2] + bounds[3]) / 2, (bounds[4] + bounds[5]) / 2])
    columns = np.asarray(rows, float).reshape(-1, 4).T
    return names, [columns[0], columns[1], columns[2], columns[3]]


def _log_samples(blocks, name):
    """`log_track.samples` of the block holding the log `name` (each log
    of a frame is a block of its own), None when none is read."""
    for dataset, _flat_index in blocks or ():
        point_data = dataset.GetPointData() if hasattr(dataset, "GetPointData") else None
        if point_data is not None and point_data.GetArray(name) is not None:
            return log_track.samples(dataset, name)
    return None


def _logs_table(blocks, logs, query):
    """The logs of a frame, one row each: how many samples hold a value,
    the measured depths of the shallowest and deepest of them, its least
    and greatest value (engine/log_track.log_summary) — blank for a log
    not read."""
    names = ["samples", "MD top", "MD base", "min", "max"]
    rows = []
    for _title, _unit, name in logs:
        samples = _log_samples(blocks, name)
        rows.append(log_track.log_summary(samples[1], samples[2]) if samples is not None else [np.nan] * len(names))
    columns = np.asarray(rows, float).reshape(-1, len(names)).T
    table = _table(names, list(columns), names.index(query["filter"]) if query["filter"] in names else 0,
                   np.zeros(0, dtype=np.int64), "CELLS", True, total=len(logs), index="log")
    table["row_names"] = [f"{title} ({unit})" if unit else title for title, unit, _name in logs]
    # a log is no place in the view: its row lights nothing
    table["rows_lit"] = False
    return table
