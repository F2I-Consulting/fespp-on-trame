"""The cross-plot of the Statistics view (its panel id: the view's id + "x"):
one row of the view's tab against the others, coloured by a third property,
its charts read one by one and published as they come; the toolbar's
settings and its pinned snapshots; a box or a lasso on a chart lighting its
cells in the 3D view in use; the panel registered and dropped with its
view."""
import asyncio
import copy

from fesviz.app.core import state_registry
from fesviz.engine import crossplot_dispatch
from fesviz.engine import view_routing
from fesviz.engine.vtk_log import capture_vtk_messages
from fesviz.units.base import Unit

# what a panel's keys hold as it is registered. figures: ALWAYS a list, never
# None — the widget draws one plotly figure per entry, and a None there throws
# in the Vue render and blanks the whole panel.
_SEEDS = {"x": None, "xreal": None, "xts": None, "ys": [{"path": None, "real": None, "ts": None}],
          "color": None, "logx": False, "logy": False, "choices": [], "meta": {}, "charts": [],
          "focus": None, "figures": []}


class Crossplot(Unit):
    """The server side of the cross-plot of the Statistics view (the widget
    `fesviz_crossplot`, mounted by app/views/crossplot_panel; its axes are
    the Statistics view's to write, units/statistics).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx` (the derived store, the views' wait bars), the
    tree, the sources, the render scheduler and the selection of the 3D
    views. The rest is named:

    - `blocks_for_rep(rep_path)`: [(dataset, flat index)] of a representation's blocks (app/features/node_helpers);
    - `busy_flags`: {work: whether it runs}, what the controller `heavy_pending` reads (a dict of app/features/heavy);
    - `defer(name, fn, views)`: `fn` one turn later, the views' bar running until it is done (app/features/heavy);
    - `record_selection(view_id, blocks, association, ids)`: the cells a view selected, kept for its cards (app/features/values_highlights);
    - `select_ids(blocks, association, ids, view_id)`: those cells given to the source's selection (values_highlights).
    """

    controllers = ("crossplot_select", "crossplot_set")
    # every key of a panel, `ui_crossplot_<key>_<panel>` (app/core/state_registry)
    panel_keys = state_registry.CROSSPLOT.keys
    # what the toolbar widget may write — the keys also carry the
    # server-owned outputs, which a client must never set
    settable_keys = state_registry.CROSSPLOT.settable
    # a write to one of these recomputes the charts: those, and the axes the
    # Statistics view writes
    watched_keys = state_registry.CROSSPLOT_AXES + state_registry.CROSSPLOT.settable

    def __init__(self, core, *, blocks_for_rep, busy_flags, defer, record_selection, select_ids):
        self.source_registry = core.source_registry
        self.scheduler = core.scheduler
        self.selection = core.selection
        self.blocks_for_rep = blocks_for_rep
        self.busy_flags = busy_flags
        self.defer = defer
        self.record_selection = record_selection
        self.select_ids = select_ids
        # pinned snapshots per panel: frozen trace dicts, server-side only — a
        # pin survives any later change of the axes and the unload of its
        # properties, and never crosses the websocket twice
        self._pinned = {}
        # the run in progress per panel: a newer refresh bumps it
        self._generation = {}
        super().__init__(core)

    # ---- the panel, registered and dropped ---------------------------------------------

    def register_crossplot(self, panel_id):
        """The Statistics view's cross-plot (panel id = its view id + "x") was
        just mounted: registry entry, the per-panel vars seeded, the watchers
        that turn an axis edit into a refresh, and the first figure."""
        panels = list(self._panels())
        if panel_id not in panels:
            self.state.ui_crossplot_panels = panels + [panel_id]
        self._pinned.pop(panel_id, None)
        for key in self.panel_keys:
            self.state[f"ui_crossplot_{key}_{panel_id}"] = copy.deepcopy(_SEEDS[key])

        def refresh_on_change(**_changes):
            self.refresh_crossplot(panel_id)
        try:
            self.state.change(*(f"ui_crossplot_{key}_{panel_id}" for key in self.watched_keys))(refresh_on_change)
        except Exception:
            pass
        self.refresh_crossplot(panel_id)

    def drop_figures(self, panel_id):
        """The charts of a cross-plot panel go, its settings stay: what a
        failed reseed must not leave on screen as if it were fresh."""
        if panel_id in self._panels():
            self._generation[panel_id] = self._generation.get(panel_id, 0) + 1
            self.state[f"ui_crossplot_figures_{panel_id}"] = []
            self.state[f"ui_crossplot_charts_{panel_id}"] = []

    def drop_crossplot(self, panel_id):
        """A closed cross-plot leaves the registry, or its watcher keeps
        recomputing a figure nobody shows (and crossplot_set keeps
        accepting writes for it)."""
        panels = list(self._panels())
        if panel_id in panels:
            self.state.ui_crossplot_panels = [panel for panel in panels if panel != panel_id]
            for key in self.panel_keys:
                # the figures are the heavy part and are `.length`-read by
                # a possibly still-mounted widget: empty, never None; the
                # chart list the same way
                self.state[f"ui_crossplot_{key}_{panel_id}"] = [] if key in ("figures", "charts") else None
        self._pinned.pop(panel_id, None)

    def refresh_all(self, scrub_paths=()):
        """Every open cross-plot computed again, a recipe of the calculator
        created, changed or deleted: the paths `scrub_paths` leave its axes
        first."""
        scrub = set(scrub_paths or ())
        for panel_id in list(self._panels()):
            for axis in ("x", "color"):
                if self._setting(panel_id, axis) in scrub:
                    self.state[f"ui_crossplot_{axis}_{panel_id}"] = None
            # a Y row of a dropped recipe empties, it does not vanish; the
            # pinned snapshots are frozen and keep it on screen
            rows = self._y_rows(panel_id)
            if any(row["path"] in scrub for row in rows):
                self.state[f"ui_crossplot_ys_{panel_id}"] = [
                    dict(row, path=None) if row["path"] in scrub else row for row in rows]
            self.refresh_crossplot(panel_id)

    # ---- the toolbar -------------------------------------------------------------------

    def crossplot_set(self, key, value, panel_id):
        """One entry point for the cross-plot toolbar: the widget names the
        control, the server writes the per-panel var (which the watcher
        registered in register_crossplot turns into a refresh) — or performs
        the "pin" action."""
        # the WIDGET's contract, not the state-key list: the axes are the
        # Statistics view's, choices / meta / charts / figures are
        # server-owned, and `figures = None` is precisely the value that
        # blanks the panel
        if panel_id not in self._panels():
            return
        if key == "pin":
            self._pin(panel_id, value)
            return
        if key not in self.settable_keys:
            return
        if key == "focus":
            kind, _sep, index = str(value or "").partition(":")
            value = value if kind in ("live", "pin") and index.isdigit() else None
        self.state[f"ui_crossplot_{key}_{panel_id}"] = value

    def _pin(self, panel_id, key):
        """The "pin" action: "live:i" freezes that chart as a new snapshot,
        "pin:n" drops snapshot n. The focus follows the renumbering (the
        snapshots sit first), or clears when it pointed at the dropped
        snapshot."""
        pins = list(self._pinned.get(panel_id) or [])
        kind, _sep, index = str(key or "").partition(":")
        if not index.isdigit():
            return
        index = int(index)
        if kind == "live":
            snapshot = self._snapshot(panel_id, index)
            if snapshot is None:
                return
            pins.append(snapshot)
        elif kind == "pin" and index < len(pins):
            pins.pop(index)
            self._focus_after_unpin(panel_id, index)
        else:
            return
        self._pinned[panel_id] = pins
        self.refresh_crossplot(panel_id)

    def _snapshot(self, panel_id, index):
        """The live chart `index` frozen, or None: no such row, or a read that
        failed (said)."""
        rows = self._y_rows(panel_id)
        if index >= len(rows):
            return None
        try:
            with capture_vtk_messages(self.state):
                snapshot = crossplot_dispatch.snapshot_chart(
                    self.state, self.tree, self.source_registry, self._setting(panel_id, "x"), rows[index],
                    self._setting(panel_id, "color"), **self._axis_options(panel_id))
        except Exception as exc:
            print(f"[fespp] crossplot pin error ({panel_id}):", exc, flush=True)
            return None
        return snapshot

    def _focus_after_unpin(self, panel_id, index):
        """`pin:n` is POSITIONAL: the snapshots after the dropped one move
        up, so the magnifier that names one by that key moves with them, or
        it would quietly name another snapshot."""
        focus_key = f"ui_crossplot_focus_{panel_id}"
        kind, _sep, focused = str(getattr(self.state, focus_key, None) or "").partition(":")
        if kind == "pin" and focused.isdigit():
            if int(focused) == index:
                self.state[focus_key] = None
            elif int(focused) > index:
                self.state[focus_key] = f"pin:{int(focused) - 1}"

    # ---- a box or a lasso on a chart ---------------------------------------------------

    def crossplot_select(self, region, panel_id):
        """Box / lasso on a cross-plot. The client sends the selection's
        GEOMETRY only ({range} or {lasso}, ~100 bytes) — shipping the selected
        points would cost megabytes, and would only cover the SUBSAMPLED
        cloud. The geometry is keyed by the subplot's axis
        ids, which name the chart — hence the Y it was drawn against. The
        full-resolution mask is recomputed here and lights every cell of the
        region, in every 3D view. None clears."""
        try:
            if not self._select_region(region, panel_id):
                return
        except Exception as exc:
            print(f"[fespp] crossplot select error ({panel_id}):", exc, flush=True)
            return
        self.scheduler.mark_all_dirty()
        self.scheduler.flush()

    def _select_region(self, region, panel_id):
        """The cells of `region` given to the 3D view in use and the badge
        saying so; False when nothing was given (a well log's samples, a
        pinned chart, a region on no chart)."""
        meta = dict(self._setting(panel_id, "meta") or {})
        rep_path = meta.get("rep_path") or ""
        if self._is_frame(rep_path):
            # a channel's samples are frame nodes, not cells of one block:
            # the ring mapping is different and unwired — better no
            # highlight than the wrong cells lit, and the badge says so
            self._say_selected(panel_id, meta, "selection on a well log is not linked to the 3D view"
                               if region else "")
            return False
        ids, note = [], ""
        if region:
            key = crossplot_dispatch.chart_key_for_selection(meta.get("axes"), region)
            if key is None:
                return False
            if key.startswith("pin:"):
                # a snapshot's cells belong to a past state of the axes:
                # lighting them from today's arrays would lie
                self._say_selected(panel_id, meta, "pinned chart: selection off")
                return False
            ids, note = self._region_cells(panel_id, key, region)
        blocks = self.blocks_for_rep(rep_path) if rep_path and ids else []
        # the 3D view one works in: a selection shows in one view, and
        # its cells are that view's selection — the grid's "+" keeps or
        # removes THEM, not a pick's from before (D9)
        view_id = view_routing.resolve_active_render_panel(self.state) or ""
        self.select_ids(blocks, "CELLS", ids, view_id)
        if view_id:
            self.selection.drop_inputs(view_id)
            self.record_selection(view_id, blocks, "CELLS", ids)
        self._say_selected(panel_id, meta, note)
        return True

    def _region_cells(self, panel_id, key, region):
        """(cell ids, note) of `region` on the live chart `key`, read at full
        resolution."""
        row = self._y_rows(panel_id)[int(key.split(":", 1)[1])]
        return crossplot_dispatch.selection_cell_ids(
            self.state, self.tree, self.source_registry, self._setting(panel_id, "x"), row["path"],
            y_real=row["real"], y_ts=row["ts"], sel=region, **self._axis_options(panel_id))

    def _say_selected(self, panel_id, meta, text):
        """The badge of the panel saying what its selection lit."""
        meta["selected"] = text
        self.state[f"ui_crossplot_meta_{panel_id}"] = meta

    def _is_frame(self, rep_path):
        """Whether `rep_path` is a well log's frame."""
        node_id = self.tree.find_node_id(rep_path) if rep_path else None
        return node_id is not None and (self.tree.find_type(node_id) or "") == "Frame"

    # ---- the charts --------------------------------------------------------------------

    def refresh_crossplot(self, panel_id):
        """The charts of panel `panel_id` computed again, one turn later, the
        bar of its Statistics view running meanwhile."""
        self.defer(f"crossplot-plan:{panel_id}", lambda: self._refresh_now(panel_id),
                   views=[_statistics_view(panel_id)])

    def _refresh_now(self, panel_id):
        """The colour's choices and what the charts share, read now; the
        charts themselves read by a task of the loop."""
        if panel_id not in self._panels():
            return
        x_path = self._setting(panel_id, "x")
        rows = self._y_rows(panel_id)
        # the colour's choices follow X: it must share X's rep. Derived
        # recipes are candidates too — same_rep_choices filters them by rep
        # like any property.
        loaded = (list(getattr(self.state, "ui_loaded_array_paths", None) or [])
                  + self.ctx.derived_store.active_paths())
        self.state[f"ui_crossplot_choices_{panel_id}"] = crossplot_dispatch.same_rep_choices(self.tree, loaded, x_path)
        # The charts one by one, the loop breathing between two: dozens of
        # charts read in one go would block the session for the whole of it
        # and arrive all at once. The X context is read now; every chart then
        # comes up with its loading mark and fills as its values are read.
        # A refresh asked while one runs takes over: the older run sees its
        # generation gone and stops.
        generation = self._generation[panel_id] = self._generation.get(panel_id, 0) + 1
        try:
            with capture_vtk_messages(self.state):
                plan = crossplot_dispatch.crossplot_plan(
                    self.state, self.tree, self.source_registry, x_path, rows, self._setting(panel_id, "color"),
                    pins=self._pinned.get(panel_id) or [], focus=self._setting(panel_id, "focus"),
                    **self._axis_options(panel_id))
        except Exception as exc:
            print(f"[fespp] crossplot error ({panel_id}):", exc, flush=True)
            self._publish(panel_id, [], [], _failed_meta([]))
            self.busy_flags[_work(panel_id)] = False
            self.ctx.view_busy(_work(panel_id), (), False)
            return
        # the figures of before stay published (and on screen, under the
        # loading marks) until the first shipment replaces them
        self.state[f"ui_crossplot_charts_{panel_id}"] = [crossplot_dispatch.chart_public(head)
                                                        for head in plan["heads"]]
        self.busy_flags[_work(panel_id)] = True
        self.ctx.view_busy(_work(panel_id), [_statistics_view(panel_id)], True)
        from trame.app import asynchronous
        asynchronous.create_task(self._read_charts(panel_id, plan, generation))

    async def _read_charts(self, panel_id, plan, generation):
        """The charts of `plan` read one by one and published as they come,
        then the panel's badge — unless a newer refresh took over."""
        from trame_plotly.widgets.plotly import Figure as PlotlyFigure
        read = _ChartsRead(plan, generation, PlotlyFigure)
        try:
            if not await self._read_each(panel_id, read):
                return
            meta = read.finish()
        except Exception as exc:
            print(f"[fespp] crossplot error ({panel_id}):", exc, flush=True)
            meta = _failed_meta([crossplot_dispatch.chart_public(chart) for chart in read.charts])
        finally:
            # only the CURRENT run says it is done: a run a newer refresh
            # replaced must not clear the flag the newer one set
            if self._generation.get(panel_id) == generation:
                self.busy_flags[_work(panel_id)] = False
        if self._generation.get(panel_id) != generation:
            return
        with self.state:
            self._publish(panel_id, read.figures, meta.pop("charts", []), meta)
            self.ctx.view_busy(_work(panel_id), (), False)

    async def _read_each(self, panel_id, read):
        """Each chart of the plan read in turn; False when a newer refresh or
        the panel's close took over.

        The figures ship after the 1st, 2nd, 4th, 8th… chart, then at the
        end: a state var travels whole at every flush, so shipping the
        growing list after EVERY chart would cross the socket n²/2 times a
        figure; doubling keeps the total under twice the final list and the
        first charts still appear at once."""
        heads = read.plan["heads"]
        shipped = 0
        for index in range(len(heads)):
            if self._generation.get(panel_id) != read.generation or panel_id not in self._panels():
                return False
            with capture_vtk_messages(self.state):
                chart = crossplot_dispatch.crossplot_chart(read.plan, index, self.state, self.tree,
                                                           self.source_registry)
            read.charts.append(chart)
            read.add_figure(chart)
            if len(read.charts) >= max(1, 2 * shipped) and index + 1 < len(heads):
                with self.state:
                    # the charts read so far, whole, the rest still loading
                    self.state[f"ui_crossplot_charts_{panel_id}"] = read.public_charts()
                    self.state[f"ui_crossplot_figures_{panel_id}"] = list(read.figures)
                shipped = len(read.charts)
            await asyncio.sleep(0)
        return True

    def _publish(self, panel_id, figures, charts, meta):
        """What the panel shows: the figures (one per drawn chart, keyed),
        the caption list and the honest badge; the focus var cleared when the
        focused chart is not the one drawn."""
        meta.pop("drawn", None)
        self.state[f"ui_crossplot_charts_{panel_id}"] = charts
        self.state[f"ui_crossplot_figures_{panel_id}"] = figures
        self.state[f"ui_crossplot_meta_{panel_id}"] = meta
        focus_key = f"ui_crossplot_focus_{panel_id}"
        if getattr(self.state, focus_key, None) and meta.get("focus") is None:
            self.state[focus_key] = None

    # ---- the panel's keys --------------------------------------------------------------

    def _panels(self):
        """The ids of the cross-plot panels open."""
        return getattr(self.state, "ui_crossplot_panels", None) or ()

    def _setting(self, panel_id, key):
        """What the panel's key `key` holds."""
        return getattr(self.state, f"ui_crossplot_{key}_{panel_id}", None)

    def _axis_options(self, panel_id):
        """The X axis's realization and time step and the two log scales, as
        the engine's reads take them."""
        return {"x_real": self._setting(panel_id, "xreal"), "x_ts": self._setting(panel_id, "xts"),
                "log_x": bool(self._setting(panel_id, "logx")), "log_y": bool(self._setting(panel_id, "logy"))}

    def _y_rows(self, panel_id):
        """The Y rows of the panel, each {path, real, ts}."""
        return [crossplot_dispatch.y_entry(row) for row in (self._setting(panel_id, "ys") or [])]


class _ChartsRead:
    """What one refresh of a panel has read so far: its charts, the figures
    of those drawn and their keys."""

    def __init__(self, plan, generation, plotly_figure):
        self.plan = plan
        self.generation = generation
        self.plotly_figure = plotly_figure
        self.charts, self.figures, self.drawn = [], [], []

    def add_figure(self, chart):
        """The chart's figure, when the plan draws it. Every figure carries a
        `rev`, unchanged from one shipment to the next, so the widget redraws
        only the new ones."""
        figure = crossplot_dispatch.crossplot_figure(self.plan, chart)
        if figure is not None:
            self.figures.append(dict(self.plotly_figure.to_data(figure), key=chart["key"],
                                     rev=f"{self.generation}:{chart['key']}"))
            self.drawn.append(chart["key"])

    def public_charts(self):
        """The charts read so far, whole, the rest still loading."""
        heads = self.plan["heads"]
        return ([crossplot_dispatch.chart_public(chart) for chart in self.charts]
                + [crossplot_dispatch.chart_public(head) for head in heads[len(self.charts):]])

    def finish(self):
        """The panel's badge once every chart is read."""
        if self.plan["focus"] and not self.drawn:
            # the focused chart is not drawable (its row removed, its
            # Y cleared or moved to another rep): the grid is drawn
            # instead, and meta says so, so the focus var is cleared
            self.plan["focus"] = None
            self.plan["legend_seen"], self.plan["scale_shown"] = set(), False
            for chart in self.charts:
                self.add_figure(chart)
        return crossplot_dispatch.crossplot_meta(self.plan, self.charts, self.drawn)


def _statistics_view(panel_id):
    """The Statistics view a cross-plot's wait shows on: the panel of the
    chart it holds is "<its id>x"."""
    return panel_id[:-1]


def _work(panel_id):
    """A panel's refresh, as the heavy works name it."""
    return f"crossplot:{panel_id}"


def _failed_meta(charts):
    """The badge of a refresh that failed, `charts` its captions."""
    return {"kept": 0, "total": 0, "nan": 0, "axes": {}, "drawn": [], "focus": None, "charts": charts,
            "note": "compute failed — see the server log"}
