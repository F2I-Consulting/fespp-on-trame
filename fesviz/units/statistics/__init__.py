"""The Statistics view, `compare` in the code (engine/compare_dispatch): ONE
selection (state `ui_compare_items`) for the singleton view, expanded at each
refresh into the rows of the matrix (engine/compare_rows); one tab per kind,
each with its own state; the matrix, the overlaid distributions and the
cross-plot of the tab shown; the docked tree over what the file holds (its
gestures are units/statistics_tree's).

The view's memory, `compare`: `views` = the open view ids (one at most — a
reopened view gets a fresh id, so a closed one never matches again),
`path_map` = the docked tree's synthetic paths -> real paths of the
properties and parts of the current tree xml. `pending` = the properties a
tick in the docked tree asked the session to load, path -> "loading" until
the values arrive, "failed" once a load cycle has run without bringing them
in. `confirm`: the tick waiting for an answer — {vid, ticked} — kept here and
not in state, because it is the SERVER's memory of what to replay, not
something the panel renders.

What the rows follow beside the selection:

* The parts of a grid (`ui_compare_parts`, engine/stats_supports): a
  sub-representation, a blocked wellbore, a selection extract whose eye is open
  in the view's tree. An extract is no leaf of that tree but a row of the
  session (`ui_compare_session_rows`), under the view that made it; it leaves
  the parts when it is deleted there.
* What moves elsewhere: a part's rows follow the reads (`_on_stats_inputs`); a
  3D view's rows follow what the 3D view draws, which no state says
  (`view_cuts`), once a burst of gestures is over.
* "Stats", the door of the data trees: the property joins the selection.

The selection and the kind tabs read off it are units/statistics/tabs; what
the docked tree lists, units/statistics/listing."""
import time

from fesviz.app.core.state_registry import COMPARE_DIST_OPTS, COMPARE_PAYLOAD
from fesviz.engine import compare_dispatch
from fesviz.engine import compare_matrix
from fesviz.engine import compare_rows
from fesviz.engine import compare_tree
from fesviz.engine import stats_supports
from fesviz.engine.vtk_log import capture_vtk_messages
from fesviz.units.base import Unit
from fesviz.units.statistics import listing, tabs

# seconds of quiet after a gesture on a 3D view before its rows are read again:
# a slider dragged or a player running moves what the view draws at each step,
# and those rows read every cell it draws
_CUTS_QUIET = 0.4


class Statistics(Unit):
    """The server side of the Statistics view (the widget `fesviz_compare`,
    mounted by app/views/compare_view_panel) and of what its docked tree
    lists (app/views/widgets/compare_tree; the tree's gestures are
    units/statistics_tree's).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the sources, the derived store, the
    state batcher, the app's events and the multi-view. The rest is named:

    - `apply_selection(paths, ask, push, shown)`: the session's selection set, what joins it read (tick_question);
    - `compare_add(entries)`: "Stats", entries joining the selection (units/statistics_tree, made after this unit);
    - `defer(name, fn, views)`: `fn` one turn later, the views' bar running until it is done (app/features/heavy);
    - `drop_crossplot(panel_id)`: a cross-plot panel out of the registry (app/features/crossplot_panel);
    - `drop_xplot_figures(panel_id)`: a cross-plot panel's charts emptied, its settings kept (crossplot_panel);
    - `drop_tick_question()`: the question a tick asks taken away, no answer run (app/features/tick_question);
    - `property_label(path)`: a property's name on screen, "" when the tree knows no title (app/features/node_helpers);
    - `property_or_note(path, what)`: whether a node carries values, the snackbar saying why not (node_helpers);
    - `refresh_crossplot(panel_id)`: a cross-plot panel's figure computed again (app/features/crossplot_charts);
    - `register_crossplot(panel_id)`: a cross-plot panel registered and seeded (app/features/crossplot_panel);
    - `sync_compare_eyes()`: the docked tree's boxes and eyes published (units/statistics_tree, made after this unit).
    """

    # what the top bar, the docked tree and the data trees' "Stats" call
    controllers = ("open_compare", "compare_session_eye", "add_to_stats")
    watches = (("ui_loaded_array_paths ui_loaded_rep_paths", "_on_loaded"),
               ("ui_loading", "_on_loading"),
               ("assembly_rev", "_on_assembly"),
               ("lazy_rev", "_on_lazy_read"),
               ("ui_cube_grid_rows", "_on_lattice"),
               ("ui_compare_parts fespp_render_panels ui_compare_tree_xml", "_on_parts_rows"),
               ("ui_compare_parts fespp_render_panels ui_active_realization_by_array_by_view"
                " ui_loaded_array_paths ui_loaded_rep_paths", "_on_stats_inputs"),
               ("ui_per_view_time_pulse", "_on_view_time"))
    events = (("session_rows", "_session_rows_follow"), ("view_cuts", "_on_view_cuts"))
    owned_keys = {
        # one free selection of loaded properties, [{path, real, ts, uid,
        # pinned}] in selection order, which survives a close of the view
        "ui_compare_items": [],
        # One tab per PWLS kind, each showing at once its matrix, its overlaid
        # distributions and the cross-plot of two of its rows. `ui_compare_tab`
        # is a kind label; what follows up to `ui_compare_dist_opts` is the
        # projection of the current kind's own state (`compare["kinds"]`):
        # baseline, sort, metrics, distribution options, one set per kind.
        "ui_compare_kinds": [],      # [{kind, count}]
        "ui_compare_tab": "",
        "ui_compare_xplot_axes": {},
        "ui_compare_baseline": "",   # item key, "" = the first item of the kind
        "ui_compare_chips": [],
        "ui_compare_blocks": [],
        "ui_compare_rows": {},
        "ui_compare_annotations": {},
        "ui_compare_deltas": {},      # {key: {metric: {abs, rel}}} to the kind's baseline
        "ui_compare_visible_metrics": list(compare_matrix._METRIC_KEYS),
        "ui_compare_sort_key": "",
        "ui_compare_sort_asc": True,
        "ui_compare_dist_opts": dict(COMPARE_DIST_OPTS),
        "ui_compare_dist_figure": {"data": [], "layout": {}},
        "ui_compare_dist_meta": {},
        "ui_compare_xplot_note": "",
        "ui_compare_note": "",       # what the panel did not do, said on screen
        "ui_compare_note_severity": "warn",   # "warn" | "error"
        "ui_compare_note_next": "",  # an error's next step, said apart (UI rule R10)
        "ui_compare_tree_xml": "",
        # the tree's Reservoir / Surface / Well tabs (+ Other while needed)
        "ui_compare_tree_tabs": compare_tree.tree_tabs(""),
        "ui_compare_tree_families": [],
        "ui_compare_csv": {"name": "", "header": []},   # the Copy CSV's file name + header
        # the 3D views' selection extracts as the docked tree lists them
        "ui_compare_session_rows": [],
        # per view, the docked tree's eyes: what the view holds, in its synthetic paths
        "compare_tree_selected__": None,
    }

    def __init__(self, core, *, apply_selection, compare_add, defer, drop_crossplot, drop_xplot_figures,
                 drop_tick_question, property_label, property_or_note, refresh_crossplot, register_crossplot,
                 sync_compare_eyes):
        self.source_registry = core.source_registry
        self.derived_store = core.derived_store
        self.batcher = core.batcher
        self.apply_selection = apply_selection
        self.compare_add = compare_add
        self.defer = defer
        self.drop_crossplot = drop_crossplot
        self.drop_xplot_figures = drop_xplot_figures
        self.drop_tick_question = drop_tick_question
        self.property_label = property_label
        self.property_or_note = property_or_note
        self.refresh_crossplot = refresh_crossplot
        self.register_crossplot = register_crossplot
        self.sync_compare_eyes = sync_compare_eyes
        # the view's memory (the module's docstring); `extract_folders` = the
        # folders of the tree xml the rows of the extracts hang under
        self.compare = {"views": [], "path_map": {}, "extract_folders": set(), "uid": 0,
                        "pending": {}, "confirm": None, "unread_said": set(),
                        # what the 3D views' rows read, as they last read it
                        "cuts": {},
                        # kind label -> its own state, kept for the session even
                        # while no item of the kind is selected (it comes back with
                        # the item)
                        "kinds": {}}
        # What the server last PUBLISHED as each Statistics tree's ticks
        # (`sync_tree_selection`). The tree is two-way, so the rewrite
        # comes back through its own watcher; this record lets the watcher tell
        # that echo from a gesture (read as a gesture, it would replay the tick,
        # re-derive `pending` from what is already in and swallow the arrival
        # note). Same guard as the well log's `published_ticks`.
        self.compare_published = {}
        super().__init__(core)

    # ---- the view opened and closed -------------------------------------------------

    def open_compare(self):
        """Open (or focus) THE view. Which properties it holds is chosen in
        its own docked tree, or by "Stats" from a data tree."""
        views = self.multi_view()
        if views is None:
            return
        try:
            view_id = views.add_view(kind="compare")
        except Exception as exc:
            print("[fespp] open compare view error:", exc, flush=True)
            return
        self._ensure_view(str(view_id))

    def _ensure_view(self, view_id):
        """The Statistics view `view_id` was just mounted: its cross-plot
        registers as a cross-plot panel, its tree is built and the
        selection that survived a close is read again."""
        if view_id in self.compare["views"]:
            return
        self.compare["views"].append(view_id)
        self.register_crossplot(f"{view_id}x")
        self.rebuild_compare_tree()
        # its kind tree files every property: what a lazy load left on
        # the store is read in the background (lazy_rev rebuilds it)
        self.controller.lazy_read_all()

    def close_compare_view(self, panel_id):
        """The view `panel_id` closed: the question of a tick it asked goes
        with it, its cross-plot leaves the registry and what it computed goes
        back to its empty default (app/core/state_registry.COMPARE_PAYLOAD)."""
        if panel_id not in self.compare["views"]:
            return
        if (self.compare["confirm"] or {}).get("vid") == panel_id:
            self.compare["confirm"] = None   # the question closed with its panel
            self.drop_tick_question()
        self.compare["views"] = [view_id for view_id in self.compare["views"] if view_id != panel_id]
        self.compare_published.pop(panel_id, None)
        self.drop_crossplot(f"{panel_id}x")
        for key, value in COMPARE_PAYLOAD.items():
            self.state[f"ui_compare_{key}"] = value

    # ---- the selection ------------------------------------------------------------

    @staticmethod
    def compare_item_key(item):
        """An item's key: its property at its realization and time step."""
        return tabs.item_key(item)

    def compare_uid(self):
        """A stable identity per selection entry: two items of the same
        property at the same realization and time share an item key, so the
        key alone cannot say which row a gesture came from."""
        self.compare["uid"] += 1
        return f"i{self.compare['uid']}"

    def compare_items(self):
        """The selection, normalised (`tabs.normalised`)."""
        return tabs.normalised(getattr(self.state, "ui_compare_items", None) or [])

    def compare_index(self, items, ref):
        """The index in `items` of the item a widget event names (`tabs.index_of`)."""
        return tabs.index_of(items, ref)

    def set_compare_items(self, items):
        """The selection written, a new item given its uid; the tree's eyes
        follow at once and the view is computed again."""
        items = [dict(item) for item in items]
        for item in items:
            if not item.get("uid"):
                item["uid"] = self.compare_uid()
        if items != list(getattr(self.state, "ui_compare_items", None) or []):
            self.state.ui_compare_items = items
        self.sync_tree_selection()
        self.refresh_compare()

    def compare_loaded_paths(self):
        """The properties whose values the session holds, the active formulas
        among them."""
        return (list(getattr(self.state, "ui_loaded_array_paths", None) or [])
                + self.derived_store.active_paths())

    def compare_parts(self):
        """The parts of a grid whose eye is open: their rows follow the items
        of their grid."""
        return list(getattr(self.state, "ui_compare_parts", None) or [])

    def set_compare_parts(self, parts):
        """The rows follow through the watcher of `ui_compare_parts`
        (`_on_stats_inputs`), the eyes of the tree at once."""
        parts = list(dict.fromkeys(parts))
        if parts != self.compare_parts():
            self.state.ui_compare_parts = parts
        self.sync_tree_selection()

    def sync_tree_selection(self):
        """The docked tree's eyes follow the selection, in every open view: the
        synthetic paths whose real path still has an item, or is a part with
        its rows. The leaves are the whole truth — a ticked folder the widget
        sent is written away here, its leaves carrying the tick instead."""
        if self.compare["confirm"]:
            # A tick is waiting for an answer: its boxes must stay as the
            # user left them, or the question would be about a selection
            # the screen no longer shows.
            return
        held = {item["path"] for item in self.compare_items()} | set(self.compare_parts())
        leaves = [leaf for leaf, real in self.compare["path_map"].items() if real in held]
        for view_id in list(self.compare["views"]):
            key = f"compare_tree_selected__{view_id}"
            shown = list(getattr(self.state, key, None) or [])
            self.compare_published[view_id] = set(leaves)
            if set(shown) != set(leaves):
                self.state[key] = leaves

    def compare_names(self, paths):
        """Properties as a note names them."""
        return ", ".join(self.property_label(path) or path.rsplit("/", 1)[-1] for path in paths)

    # ---- a kind tab -------------------------------------------------------------------

    def kind_state(self, kind):
        """The state of one kind tab: its baseline, sort, metrics,
        distribution options and cross-plot axes (the rows' uids). Created on
        first sight (`tabs.new_kind_state`)."""
        tab = self.compare["kinds"].get(kind)
        if tab is None:
            tab = self.compare["kinds"][kind] = tabs.new_kind_state()
        return tab

    def compare_current_kind(self):
        """The kind tab shown."""
        return getattr(self.state, "ui_compare_tab", "") or ""

    def project_kind_state(self):
        """The current kind's state into the flat vars the widget reads."""
        kind = self.compare_current_kind()
        if not kind:
            return
        tab = self.kind_state(kind)
        self.state.ui_compare_baseline = tab["baseline"]
        self.state.ui_compare_sort_key = tab["sort_key"]
        self.state.ui_compare_sort_asc = tab["sort_asc"]
        self.state.ui_compare_visible_metrics = list(tab["visible_metrics"])
        self.state.ui_compare_dist_opts = dict(tab["dist_opts"])

    def _items_of_kind(self, kind):
        """The selection's items of `kind`, by the chips last computed."""
        chips = list(getattr(self.state, "ui_compare_chips", None) or [])
        return tabs.kind_items(self.compare_items(), chips, kind)

    def compare_set_axis(self, which, uid):
        """X or Y of the tab's cross-plot picked, or the two swapped: that chart
        alone is drawn again."""
        kind = self.compare_current_kind()
        if not kind or which not in ("x", "y", "swap"):
            return
        tab = self.kind_state(kind)
        if which == "swap":
            axes = getattr(self.state, "ui_compare_xplot_axes", None) or {}
            tab["xplot_x"], tab["xplot_y"] = axes.get("y") or "", axes.get("x") or ""
        else:
            tab["xplot_" + which] = str(uid or "")
        self._tab_xplot(kind, self._items_of_kind(kind))

    # ---- what the view shows, computed --------------------------------------------------

    def refresh_compare(self):
        """Deferred one turn behind the view's bar (see `defer`): a tick
        and its echo in the same turn compute the matrix once, not twice."""
        if not self.compare["views"]:
            return
        self.defer("compare", self.refresh_compare_now)

    def refresh_compare_now(self):
        """The chips always, then the ACTIVE tab's matrix and charts —
        switching tab computes the one just shown."""
        if not self.compare["views"]:
            return
        items = self.compare_items()
        tab = self.compare_current_kind()
        try:
            with capture_vtk_messages(self.state):
                chips = self._resolve_chips(items)
                labels, tab = self._tabs_follow(chips, tab)
                self._flag_baselines(chips, labels)
                self.state.ui_compare_chips = chips
                self.project_kind_state()
                self._compute_tab(tab, items, chips)
        except Exception as exc:
            self._recompute_error(exc)

    def _resolve_chips(self, items):
        """The chips of `items`: the engine works on {path, real, ts}; the
        widget needs the item's identity to name the row a gesture came from."""
        chips = compare_dispatch.resolve_items(self.state, self.tree, items, "", self.compare["pending"])
        for chip, item in zip(chips, items):
            chip["uid"] = item["uid"]
        return chips

    def _tabs_follow(self, chips, tab):
        """The tabs follow the selection: a tab whose last item left goes with
        it, and the panel lands on the first kind. Gives the kind labels and
        the tab shown."""
        kinds = tabs.kind_tabs(chips)
        self.state.ui_compare_kinds = kinds
        labels = [kind["kind"] for kind in kinds]
        if tab not in labels:
            tab = labels[0] if labels else ""
            self.state.ui_compare_tab = tab
        return labels, tab

    def _flag_baselines(self, chips, labels):
        """Each chip's flag is its KIND's baseline: the item (by its uid) the
        kind holds, while it is selected; none by default."""
        for kind in labels:
            tab = self.kind_state(kind)
            same_kind = [chip for chip in chips if tabs.chip_kind(chip) == kind]
            if tab["baseline"] not in [chip["uid"] for chip in same_kind]:
                tab["baseline"] = ""
            for chip in same_kind:
                chip["baseline"] = chip["uid"] == tab["baseline"]

    def _compute_tab(self, tab, items, chips):
        """The matrix and the charts of the tab shown; an empty matrix when no
        tab is."""
        if tab:
            kind_items = tabs.kind_items(items, chips, tab)
            self._tab_stats(tab, kind_items)
            self._tab_dist(tab, kind_items)
            self._tab_xplot(tab, kind_items)
        else:
            self._empty_matrix()
            self.state.ui_compare_deltas = {}
            self.compare["cuts"] = {}

    def _matrix_rows(self, items):
        """The rows of the matrix over `items`: each item, and the rows that
        follow it."""
        return compare_rows.with_following(self.state, self.tree, items, self.compare_parts())

    def _cuts_read(self):
        """What the 3D views' rows of the selection read now, whichever tab
        they are in (engine/compare_rows.cuts_read)."""
        return compare_rows.cuts_read(self.state, self.tree, self.compare_items(),
                                      getattr(self.ctx, "grid_isolates", None) or {},
                                      getattr(self.ctx, "blockscope_scenes", None) or {})

    def _tab_stats(self, kind, items):
        """The matrix of ONE kind: its items and the rows that follow them,
        its baseline, its sort. The value reads of the items come from the
        session's row cache (compare_dispatch.READS): a row read once is not
        read again while its values cannot have changed — re-reading every
        pinned time step at each tick would cost minutes of pipeline runs for
        a matrix that has not moved."""
        tab = self.kind_state(kind)
        items = self._matrix_rows(items)
        started = time.monotonic()
        blocks, rows, annotations = compare_dispatch.matrix(
            self.state, self.tree, self.source_registry, items, tab["baseline"],
            tab["sort_key"], tab["sort_asc"], self.compare["pending"],
            cache=compare_dispatch.READS, loaded=set(self.compare_loaded_paths()))
        took = time.monotonic() - started
        if took > 1.0:
            print(f"[fespp] compare matrix: {len(rows)} rows in {took:.1f} s"
                  f" ({compare_dispatch.READS.get('_hits', 0)} from the cache,"
                  f" {compare_dispatch.READS.get('_reads', 0)} read)",
                  flush=True)
        self.state.ui_compare_blocks = blocks
        self.state.ui_compare_rows = rows
        self.state.ui_compare_annotations = annotations
        self.state.ui_compare_deltas = compare_dispatch.deltas_from_rows(items, rows, tab["baseline"])
        self.state.ui_compare_csv = compare_dispatch.csv_payload(items, rows, tab["baseline"], kind=kind)
        self.compare["cuts"] = self._cuts_read()

    def compare_resort(self):
        """A sort only reorders rows that are already computed: the blocks
        are rebuilt from ui_compare_rows, no array is read again."""
        if not self.compare["views"]:
            return
        kind = self.compare_current_kind()
        rows = getattr(self.state, "ui_compare_rows", None) or {}
        if not kind or not rows:
            self.refresh_compare()
            return
        tab = self.kind_state(kind)
        items = self._matrix_rows(self._items_of_kind(kind))
        blocks, annotations = compare_dispatch.blocks_from_rows(
            items, rows, tab["baseline"], tab["sort_key"], tab["sort_asc"])
        self.state.ui_compare_blocks = blocks
        self.state.ui_compare_annotations = annotations
        self.state.ui_compare_deltas = compare_dispatch.deltas_from_rows(items, rows, tab["baseline"])

    def _push_dist_figure(self, figure):
        """The overlay's figure to its plotly widget, into the state while
        there is no widget to take it."""
        # an EMPTY figure, never None: the plotly widget reads .data off it
        if figure is None:
            self.state.ui_compare_dist_figure = {"data": [], "layout": {}}
            return
        update = getattr(self.controller, "update_compare_dist_figure", None)
        try:
            if update is None:
                raise RuntimeError("no widget yet")
            update(figure)
        except Exception:
            self.state.ui_compare_dist_figure = figure.to_plotly_json()

    def _tab_dist(self, kind, items):
        """The overlaid histograms of ONE kind under its own options, the rows
        that follow an item among them."""
        options = dict(COMPARE_DIST_OPTS, **self.kind_state(kind)["dist_opts"])
        figure, meta = compare_dispatch.dist_figure(
            self.state, self.tree, self.source_registry, self._matrix_rows(items), options, self.compare["pending"],
            cache=compare_dispatch.TRACES, loaded=set(self.compare_loaded_paths()))
        self.state.ui_compare_dist_meta = meta
        self._push_dist_figure(figure)

    def _tab_xplot(self, kind, items):
        """The cross-plot of a kind tab is a cross-plot panel of its own (id =
        view id + "x"), seeded from the rows of its matrix: the X and the Y
        picked among them (`tabs.xplot_pair`). A row on another grid than X
        cannot pair with it: said in the note."""
        x_uid, y_uid = tabs.xplot_pair(self.kind_state(kind), [item["uid"] for item in items if item.get("uid")])
        self.state.ui_compare_xplot_axes = {"x": x_uid, "y": y_uid}
        seeds = compare_dispatch.xplot_seeds(self.state, self.tree,
                                             [dict(item, xplot=item.get("uid") == y_uid) for item in items],
                                             x_uid, self.compare["pending"])
        skipped = seeds.get("skipped") or []
        self.state.ui_compare_xplot_note = "left out: " + "; ".join(skipped) if y_uid and skipped else ""
        axes = tabs.xplot_axes(seeds)
        for view_id in list(self.compare["views"]):
            self._seed_xplot(f"{view_id}x", axes)

    def _seed_xplot(self, panel_id, axes):
        """The cross-plot panel `panel_id` seeded with `axes`; its figure
        computed again."""
        changed = False
        for name, value in axes.items():
            key = f"ui_crossplot_{name}_{panel_id}"
            if getattr(self.state, key, None) != value:
                self.state[key] = value
                changed = True
        # an axis write refreshes through the panel's own watcher; an
        # unchanged seeding still needs the figure recomputed
        if not changed:
            self.refresh_crossplot(panel_id)

    def _empty_matrix(self):
        """No matrix: no block, no row, no annotation."""
        self.state.ui_compare_blocks = []
        self.state.ui_compare_rows = {}
        self.state.ui_compare_annotations = {}

    def _failed(self, what):
        """A failed recompute must never leave the previous numbers on
        screen as if they were fresh: the matrix and the charts are emptied
        and the panel says so."""
        self.compare_note(what, "error", "see the server log")
        self.state.ui_compare_dist_meta = {"kept": 0, "total": 0, "traces": 0, "note": what}
        self._push_dist_figure(None)
        self.state.ui_compare_xplot_note = what
        for view_id in list(self.compare["views"]):
            self.drop_xplot_figures(f"{view_id}x")
        self._empty_matrix()

    def _recompute_error(self, exc):
        """A recompute that raised: said in the server log and on the view."""
        print("[fespp] compare error:", exc, flush=True)
        self._failed("the last recompute failed")

    def _refresh_rows(self):
        """What a 3D view draws may have moved: when its rows would read
        something else, only what reads it comes again. The matrix and the
        overlay have their items from their caches (`READS`, `TRACES`), the
        chips and the cross-plot read the items alone."""
        if self.compare["views"] and self._cuts_read() != self.compare["cuts"]:
            self.defer("compare-rows", self._refresh_rows_now, views=list(self.compare["views"]))

    def _refresh_rows_now(self):
        """The matrix and the overlay of the tab shown, computed again."""
        kind = self.compare_current_kind()
        if not self.compare["views"] or not kind:
            return
        items = self._items_of_kind(kind)
        try:
            with capture_vtk_messages(self.state):
                self._tab_stats(kind, items)
                self._tab_dist(kind, items)
        except Exception as exc:
            self._recompute_error(exc)

    # ---- the view's note ---------------------------------------------------------------

    def compare_note(self, what, severity="warn", next_step=""):
        """The panel's one note line. It is a BAND under the bar, not a chip
        between the buttons, and it stays until its cause is gone or the
        reader closes it — nothing here clears it on the next refresh. An
        error names its next step apart, so the band can say it (R10)."""
        self.state.ui_compare_note_severity = severity
        self.state.ui_compare_note_next = next_step
        self.state.ui_compare_note = what
        self.compare["unread_said"] = set()

    def compare_tick_note(self, stuck):
        """What a tick did NOT do, said where the panel says everything
        else, and never blanking a note it has nothing to add to."""
        self._say_unread(stuck, "already selected in the data tree, yet the reader never brought the values in.",
                         "see Data health for what it said")

    def _load_note(self, failed):
        """A read asked from this tree that brought nothing says so."""
        self._say_unread(failed, "the read did not bring the values in.",
                         "see Data health for what the reader said, then untick it here and tick it again to retry")

    def _say_unread(self, paths, what, next_step):
        """The note on `paths` whose values did not come (`what` happened, and
        `next_step`); it goes once they are in (`_unread_note_goes`)."""
        if paths:
            self.compare_note(f"{self.compare_names(paths)}: {what}", "error", next_step)
            self.compare["unread_said"] = set(paths)

    def _unread_note_goes(self):
        """The values a note said were missing are in: the note goes."""
        said = self.compare["unread_said"]
        if said and said <= set(self.compare_loaded_paths()):
            self.compare_note("")

    # ---- the docked tree -----------------------------------------------------------------

    def rebuild_compare_tree(self, items=None):
        """The docked tree — kind -> representation -> property, or the data
        tree's layout down to the representation, then the parts of the grids —
        over every property and part the FILE holds, derived
        recipes included, each leaf saying whether it is in the session; the
        items of a property no longer there are scrubbed (and the open view
        refreshed).

        `items` is the selection the caller has just computed: it is then
        written ONCE, here, instead of once before the tree and once again
        with it — each write recomputes the matrix, values included.
        Nothing is built while the Statistics view is closed: a tick in the data
        tree would otherwise walk the whole assembly and push a tree the
        session is not showing (opening a view builds it)."""
        if not self.compare["views"]:
            return
        keep = self.compare_items() if items is None else items
        # a recipe outlives its grid: its row says why it has no figures, and
        # reads again when the grid is read again
        recipes = {item["path"] for item in keep if self.derived_store.get(item["path"]) is not None}
        loaded = self.compare_loaded_paths()
        pending = dict(self.compare["pending"])
        path_map = self._build_tree(recipes, loaded, pending)
        if path_map is None:
            return
        # a property the tree no longer lists at all (another file was
        # opened) is not being waited for any more
        listed = set(path_map.values())
        pending = {path: status for path, status in pending.items() if path in listed}
        self.compare["pending"] = pending
        # the selection follows what is LOADED, not what the tree managed to
        # title: a property the tree cannot show for a beat keeps its item —
        # and so does one whose load was asked for and has not landed yet,
        # which would otherwise be scrubbed between the tick and the values
        present = set(loaded) | set(pending) | recipes
        # a part unloaded with no view open to let it go goes now; an extract
        # is its view's (`_publish_extracts`)
        selected = set(getattr(self.state, "selected_paths", None) or [])
        self.set_compare_parts([part for part in self.compare_parts()
                                if stats_supports.is_extract(part) or part in selected])
        self.set_compare_items([item for item in keep if item["path"] in present])
        # The eyes are drawn in the paths this rebuild has just renamed, and
        # over the properties it has just found loaded: publish them HERE too,
        # or a tree opened on a session that already holds properties shows no
        # eye at all until an unrelated eye is clicked in a 3D view.
        self.sync_compare_eyes()

    def _build_tree(self, recipes, loaded, pending):
        """The tree's xml over what the file holds (units/statistics/listing),
        published with its tabs and its families; its path map and the folders
        of its extracts kept. Gives the path map, None when the tree could not
        be built (said)."""
        hidden = list(getattr(self.state, "ui_model_tree_rows", None) or [])
        try:
            xml, path_map = compare_tree.kind_tree_xml(
                self.tree, listing.listed_paths(self.tree, loaded, recipes, hidden),
                # a part is read as a representation
                loaded=set(loaded) | set(getattr(self.state, "ui_loaded_rep_paths", None) or []) | recipes,
                pending=pending, parts=listing.listed_parts(self.tree, hidden),
                by_kind=(getattr(self.state, "ui_compare_tree_layout", "kind") or "kind") == "kind")
        except Exception as exc:
            print("[fespp] compare tree error:", exc, flush=True)
            self.compare_note("the selection tree could not be built", "error", "see the server log")
            return None
        self.compare["path_map"] = dict(path_map)
        self.compare["extract_folders"] = listing.extract_folders(self.tree)
        self.state.ui_compare_tree_xml = xml
        tree_tabs = compare_tree.tree_tabs(xml)
        if tree_tabs != (getattr(self.state, "ui_compare_tree_tabs", None) or []):
            self.state.ui_compare_tree_tabs = tree_tabs
        families = compare_tree.families_present(xml)
        if families != (getattr(self.state, "ui_compare_tree_families", None) or []):
            self.state.ui_compare_tree_families = families
        return path_map

    # ---- what the session reads for the view ---------------------------------------------

    def compare_request_load(self, to_load):
        """Ask the session to READ these properties, through the very
        channel the data tree writes — born hidden: they enter the
        view and no 3D view, their eye in this tree being the door
        to the scene. A path already in `selected_paths` moves nothing —
        trame drops a write equal to the value it has pushed, so no load
        cycle runs and a wait for one would never end: such a path is
        declared failed at once instead, unless that selection is still being
        written (this tree's own tick) or has not reached the reader yet (a
        read going step by step): it waits like the others. Returns those
        declared failed.

        `ask=False`: this read has already been decided here (a tick under
        the cap, or one the user answered), so the data tree's own question
        must not be asked a second time about the very same properties;
        `push`, because nothing has written `selected_paths` for it."""
        if not to_load:
            return []
        selection = list(getattr(self.state, "selected_paths", None) or [])
        fresh = [path for path in to_load if path not in selection]
        handed = set(getattr(self.state, "fespp_data_selectors", None) or [])
        stuck = ([] if self.state.is_dirty("selected_paths")
                 else [path for path in to_load if path in selection and path in handed])
        if fresh:
            self.apply_selection(selection + fresh, ask=False, push=True, shown=False)
        for path in stuck:
            self.compare["pending"][path] = compare_dispatch.FAILED
        return stuck

    def _settle_pending(self, finished=False):
        """A load has run: the properties that arrived stop waiting. When the
        cycle is OVER, one that did not arrive is not waited on for ever — it
        turns "failed". Returns the properties that never came, None when
        nothing was waiting or nothing changed."""
        if not self.compare["pending"]:
            return None
        pending, failed = compare_tree.settle_pending(self.compare["pending"], self.compare_loaded_paths(), finished)
        if pending == self.compare["pending"]:
            return None
        self.compare["pending"] = pending
        return failed

    def _on_loaded(self, **_changes):
        """Values read or let go: what waited for them stops waiting, the tree
        says what the session holds, a read that brought nothing is said and
        a note whose values came goes."""
        failed = self._settle_pending()
        self.rebuild_compare_tree()
        self._load_note(failed)
        self._unread_note_goes()

    def _on_loading(self, ui_loading=False, **_changes):
        """The load cycle is over: a property still waiting never came."""
        if ui_loading:
            return
        failed = self._settle_pending(finished=True)
        if failed is None:
            return
        self.rebuild_compare_tree()
        self._load_note(failed)

    def _on_assembly(self, **_changes):
        """Another file: the tree lists what the session holds now, what it no
        longer lists is not being waited for any more (`rebuild_compare_tree`)
        and a question about the properties of a file gone has lost its
        subject."""
        if self.compare["confirm"]:
            self.compare["confirm"] = None
            self.drop_tick_question()
        self.rebuild_compare_tree()

    def _on_lazy_read(self, **_changes):
        """Properties read from the store: their kind folders are known now."""
        if self.compare["views"]:
            self.rebuild_compare_tree()

    def _on_lattice(self, **_changes):
        """The lattice grids are listed after the assembly: their properties
        are filed under Seismic from now on."""
        self.rebuild_compare_tree()

    # ---- what the rows follow beside the selection ----------------------------------------

    def add_to_stats(self, path):
        """"Stats", from a data tree (`compare_add`)."""
        if path and self.property_or_note(path, "a statistics row"):
            self.compare_add([{"path": path}])

    def compare_session_eye(self, event, _view_id):
        """The eye of an extract in the docked tree."""
        path = str((event if isinstance(event, dict) else {}).get("path") or "")
        if stats_supports.is_extract(path):
            parts = self.compare_parts()
            self.set_compare_parts([part for part in parts if part != path] if path in parts else parts + [path])

    def _publish_extracts(self):
        """Every 3D view's extracts in the docked tree, named with their view:
        an extract's eye adds its rows under the items of its grid, deleting it
        is its 3D view's business and takes those rows with it."""
        views = self.multi_view()
        parts = self.compare_parts()
        rows, seen = listing.extract_rows(self.state, self.tree, views, parts)
        kept = [part for part in parts if not stats_supports.is_extract(part) or part in seen]
        if kept != parts:
            self.set_compare_parts(kept)
        if rows != list(getattr(self.state, "ui_compare_session_rows", None) or []):
            self.state.ui_compare_session_rows = rows

    def _session_rows_follow(self, vid):
        """Published at the end of every eye pass, too: an eye of the view.
        (`vid`: the event's keyword, app/core/lifecycle.)"""
        if listing.extract_folders(self.tree) != self.compare["extract_folders"]:
            self.rebuild_compare_tree()
        self._publish_extracts()
        # an extract of the rows renamed (its pencil): the rows take the new name
        if listing.part_rows_stale(self.tree, getattr(self.state, "ui_compare_rows", None) or {}):
            self.refresh_compare()
        self._cuts_moved()

    def _on_parts_rows(self, **_changes):
        """The parts, the 3D views or the tree moved: the extracts' rows and
        the tree's eyes follow."""
        self._publish_extracts()
        self.sync_tree_selection()

    def _on_stats_inputs(self, **_changes):
        """What the rows read moved: the view is computed again."""
        self.refresh_compare()

    def _cuts_moved(self):
        """What a 3D view draws may have moved: its rows are weighed again once
        the gestures are quiet."""
        if self.compare["views"]:
            self.batcher.schedule("compare:cuts", self._refresh_rows, delay=_CUTS_QUIET)

    def _on_view_cuts(self, vid):
        """A cut, a threshold, a mask or an eye moved in a 3D view. (`vid`: the
        event's keyword, app/core/lifecycle.)"""
        self._cuts_moved()

    def _on_view_time(self, **_changes):
        """A 3D view's time moved."""
        self._cuts_moved()
