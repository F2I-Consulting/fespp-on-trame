"""The derived-property calculator (engine/derived_props): its one panel —
the grids it offers, the properties of the grid picked, the formula's
preview at full resolution — and the recipes it makes (a formula, A − B,
the percentiles of a multi-realization property), edits and deletes.

The store holds RECIPES, not data: zero proxies, nothing for a FESPP
re-execution to wipe. Consumers read through property_values.values_for."""
import numpy as np

from fesviz.app.core import state_registry
from fesviz.engine import crossplot_dispatch
from fesviz.engine import derived_props
from fesviz.engine import stats_dispatch
from fesviz.engine.utils import numfmt
from fesviz.engine.utils.naming import make_valid_vtk_name
from fesviz.engine.vtk_log import capture_vtk_messages
from fesviz.units.base import Unit


class Calculator(Unit):
    """The server side of the calculator panel (the widget
    `fesviz_calculator`, mounted by app/views/calculator_panel) and of its
    doors: the top bar's button and the right-click "Derived property".

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, the tree, the sources, the state batcher, the derived
    store and the multi-view. The rest is named:

    - `defer(name, fn, views)`: `fn` one turn later, the views' bar running until it is done (app/features/heavy);
    - `node_title(path)`: the name a node is shown by (app/features/node_helpers);
    - `property_or_note(path, what)`: whether a node carries values, the snackbar saying why not (node_helpers);
    - `rebuild_compare_tree()`: the Statistics view's docked tree built again (units/statistics, made after this unit);
    - `refresh_crossplots(scrub_paths)`: every cross-plot computed again, `scrub_paths` out of its axes (units/crossplot);
    - `say(text)`: a word in the session's snackbar (node_helpers).
    """

    controllers = ("open_calculator", "calc_diff", "calc_create", "calc_make_percentiles", "calc_act",
                   "calc_edit", "calc_cancel_edit", "calc_delete")
    watches = (("ui_loaded_rep_paths", "_on_loaded_grids"),)
    # every key of the panel, `ui_calc_<key>_<panel>` (app/core/state_registry)
    panel_keys = state_registry.CALCULATOR.keys

    def __init__(self, core, *, defer, node_title, property_or_note, rebuild_compare_tree, refresh_crossplots, say):
        self.source_registry = core.source_registry
        self.batcher = core.batcher
        self.derived_store = core.derived_store
        self.defer = defer
        self.node_title = node_title
        self.property_or_note = property_or_note
        self.rebuild_compare_tree = rebuild_compare_tree
        self.refresh_crossplots = refresh_crossplots
        self.say = say
        super().__init__(core)

    # ---- the panel opened --------------------------------------------------------------

    def open_calculator(self, path=None):
        """Open (or focus) THE calculator.

        Two doors, one controller: the right-click "Derived property" passes a
        property and the panel comes up preseeded with its grid, while the
        toolbar button passes nothing and the panel comes up on its own grid
        select. Registering a second, argument-less controller under the same
        name would silently REPLACE this one."""
        views = self.multi_view()
        if views is None:
            return
        if path and not self.property_or_note(path, "a derived property"):
            return
        rep_path, channel = self._grid_of(path) if path else (None, False)
        if channel:
            # a log channel is no grid property: the calculator works
            # per cell of a grid (_rep_choices leaves frames out),
            # and opening it on some grid would drop the clicked log
            # without a word
            name = self.node_title(path) or "That channel"
            self.say(f"{name} is a well-log channel — a derived property"
                     " needs a grid property: right-click one under a grid.")
            return
        try:
            panel_id = views.add_view(kind="calculator")
        except Exception as exc:
            print("[fespp] open calculator error:", exc, flush=True)
            return
        panels = list(self._panels())
        if panel_id not in panels:
            self.state.ui_calc_panels = panels + [panel_id]
            self._seed(panel_id, rep_path)
        elif rep_path:
            self.state[f"ui_calc_rep_{panel_id}"] = rep_path
        self.derived_store.publish(self.state)
        self.refresh_calculator(panel_id)

    def _grid_of(self, path):
        """(the representation the property `path` belongs to, or None;
        whether that is a well log's frame)."""
        node_id = self.tree.find_node_id(path)
        rep_id = self.tree.find_representation_node(node_id) if node_id is not None else None
        rep_path = self.tree.find_path(rep_id) if rep_id is not None else None
        return rep_path, rep_id is not None and (self.tree.find_type(rep_id) or "") == "Frame"

    def _seed(self, panel_id, rep_path):
        """A new panel's keys, and the watcher of its grid and its formula."""
        seeds = {"rep": rep_path, "expr": "", "name": "", "uom": "", "kind": "ContinuousProperty",
                 "status": _no_status(), "preview": {}, "figure": _no_figure(), "rep_choices": [],
                 "prop_chips": [], "editing": "", "mr_props": [], "mr_pick": None}
        for key in self.panel_keys:
            self.state[f"ui_calc_{key}_{panel_id}"] = seeds[key]

        def on_calc_input(**_changes):
            # DEBOUNCED: the preview reads its inputs at FULL resolution
            # (a whole grid's array per identifier), and the formula box
            # fires on every keystroke — without this, typing "log10("
            # is six full evaluations.
            self.batcher.schedule(f"calc:{panel_id}", lambda: self.refresh_calculator(panel_id))
        try:
            self.state.change(f"ui_calc_rep_{panel_id}", f"ui_calc_expr_{panel_id}")(on_calc_input)
        except Exception:
            pass

    # ---- what the panel shows ----------------------------------------------------------

    def refresh_calculator(self, panel_id):
        """The panel `panel_id` computed again, one turn later, its bar
        running meanwhile."""
        self.defer(f"calculator:{panel_id}", lambda: self._refresh_now(panel_id), views=[panel_id])

    def _refresh_now(self, panel_id):
        """The grids, the chips of the grid picked and the preview of the
        formula, published."""
        if panel_id not in self._panels():
            return
        rep_path = self._field(panel_id, "rep")
        self._publish_choices(panel_id, rep_path)
        formula = (self._field(panel_id, "expr") or "").strip()
        status = _no_status()
        if not formula or not rep_path:
            if formula and not rep_path:
                status["error"] = "Pick a grid first."
            self._no_preview(panel_id, status)
            return
        stats, error = self._previewed(panel_id, rep_path, formula)
        if error or stats is None:
            status["error"] = error or "compute failed"
            self._no_preview(panel_id, status)
            return
        values = stats.pop("values", None)
        # raw values: the card formats them on screen with the shared rule
        self.state[f"ui_calc_preview_{panel_id}"] = {
            key: (float(value) if isinstance(value, float) else value) for key, value in stats.items()}
        status["ok"] = True
        status["summary"] = (f"{numfmt.fmt_int(stats.get('n', 0))} cells · "
                             f"{numfmt.fmt_int(stats.get('nan', 0))} NaN · ready")
        self.state[f"ui_calc_status_{panel_id}"] = status
        # ALWAYS push a figure: an all-NaN formula returns no values, and
        # leaving the previous one on screen would show the PREVIOUS
        # formula's distribution under the new formula's stats.
        self._push_figure(panel_id, _preview_figure(values if values is not None else np.array([], dtype=float),
                                                    revision=f"{rep_path}|{formula}"))

    def _publish_choices(self, panel_id, rep_path):
        """The grids offered, the chips of the grid picked, their axes and
        its multi-realization properties."""
        self.state[f"ui_calc_rep_choices_{panel_id}"] = self._rep_choices()
        chips = self._prop_chips(rep_path)
        self.state[f"ui_calc_prop_chips_{panel_id}"] = chips
        self.state[f"ui_calc_axes_{panel_id}"] = self._chip_axes(chips)
        self.state[f"ui_calc_mr_props_{panel_id}"] = ([
            {"title": title, "value": path}
            for path, (title, kind) in self.derived_store.loaded_props_of_rep(self.state, self.tree, rep_path).items()
            if "MultiRealization" in kind] if rep_path else [])

    def _rep_choices(self):
        """The loaded representations carrying >= 1 property; Frames
        excluded (channels correlate in the well-log view, not in a cell
        calculator)."""
        seen = {}
        for path in list(getattr(self.state, "ui_loaded_array_paths", None) or []):
            rep_path = stats_dispatch._rep_path_for_array_path(self.tree, path)
            if not rep_path or rep_path in seen:
                continue
            node_id = self.tree.find_node_id(rep_path)
            if node_id is not None and (self.tree.find_type(node_id) or "") == "Frame":
                continue
            seen[rep_path] = (stats_dispatch._rep_title_for_array_path(self.tree, path)
                              or rep_path.rsplit("/", 1)[-1])
        return [{"title": title, "value": rep_path} for rep_path, title in seen.items()]

    def _prop_chips(self, rep_path):
        """The chips of the grid's properties loaded, by title, then of its
        recipes ("ƒ name")."""
        chips = []
        if not rep_path:
            return chips
        props = self.derived_store.loaded_props_of_rep(self.state, self.tree, rep_path)
        for path, (title, kind) in sorted(props.items(), key=lambda item: item[1][0].lower()):
            badge = (" (MR)" if "MultiRealization" in kind
                     else (" (TS)" if "TimeSeries" in kind else ""))
            chips.append({"label": title + badge, "ident": make_valid_vtk_name(title),
                          "uom": stats_dispatch._unit_for_array_path(self.tree, path),
                          "derived": False, "path": path})
        for recipe in self.derived_store.defs_for_rep(rep_path):
            chips.append({"label": "ƒ " + recipe["name"], "ident": recipe["vtk_name"],
                          "uom": recipe["uom"], "derived": True,
                          "path": derived_props.path_for(rep_path, recipe["name"])})
        return chips

    def _chip_axes(self, chips):
        """{ident: {reals, ts}} of the chips that have an axis to pin — a
        multi-realization or time-series property — for the A − B row."""
        axes_of = {}
        for chip in chips:
            try:
                axes = crossplot_dispatch.axis_options(self.state, self.tree, chip.get("path"))
            except Exception:
                continue
            if axes.get("reals") or axes.get("ts"):
                axes_of[chip["ident"]] = {"reals": axes.get("reals") or [], "ts": axes.get("ts") or []}
        return axes_of

    def _previewed(self, panel_id, rep_path, formula):
        """(statistics, error) of the formula on its grid, the recipe being
        edited left out."""
        editing = self._field(panel_id, "editing") or None
        try:
            with capture_vtk_messages(self.state):
                stats, error = self.derived_store.preview(self.state, self.tree, self.source_registry, rep_path,
                                                          formula, editing_name=editing)
        except Exception as exc:
            stats, error = None, f"compute failed: {exc}"
        return stats, error

    def _no_preview(self, panel_id, status):
        """No preview: its numbers and its figure emptied, `status` said."""
        self.state[f"ui_calc_preview_{panel_id}"] = {}
        self.state[f"ui_calc_figure_{panel_id}"] = _no_figure()
        self.state[f"ui_calc_status_{panel_id}"] = status

    def _push_figure(self, panel_id, figure):
        """The preview's figure, through its widget once mounted."""
        update = getattr(self.controller, f"update_calc_figure_{panel_id}", None)
        try:
            if update is None:
                raise RuntimeError("no widget yet")
            update(figure)
        except Exception:
            self.state[f"ui_calc_figure_{panel_id}"] = figure.to_plotly_json()

    # ---- the recipes -------------------------------------------------------------------

    def calc_diff(self, panel_id, expr, name, uom):
        """The card's A − B row: the formula (pinned identifiers when a
        realization or a time step was picked), its name and unit, then
        the ordinary create."""
        self.state[f"ui_calc_expr_{panel_id}"] = expr or ""
        self.state[f"ui_calc_name_{panel_id}"] = name or ""
        self.state[f"ui_calc_uom_{panel_id}"] = uom or ""
        self.state[f"ui_calc_kind_{panel_id}"] = "ContinuousProperty"
        self.state[f"ui_calc_editing_{panel_id}"] = ""
        self.calc_create(panel_id, role="difference")

    def calc_create(self, panel_id, role=""):
        """The panel's formula kept as a recipe (or the recipe being edited
        replaced): the consumers follow."""
        error, _recipe = self.derived_store.create(
            self.state, self.tree, self._field(panel_id, "rep"), self._field(panel_id, "name") or "",
            self._field(panel_id, "expr") or "", uom=self._field(panel_id, "uom") or "",
            prop_kind=self._field(panel_id, "kind") or "ContinuousProperty",
            editing_name=self._field(panel_id, "editing") or None, role=role)
        if error:
            self._say_error(panel_id, error)
            return
        self.calc_cancel_edit(panel_id)
        self._recipes_changed(panel_id)

    def calc_make_percentiles(self, panel_id, source_path):
        """One click = the three uncertainty deliverables of an MR property,
        in the PRMS EXCEEDANCE convention: P90 = conservative case = the
        10th numpy percentile across realizations, P10 = upside = the 90th.
        Existing names are skipped (re-click is idempotent)."""
        rep_path = self._field(panel_id, "rep")
        if not rep_path or not source_path:
            return
        base = make_valid_vtk_name(stats_dispatch._title_and_kind(self.tree, source_path)[0] or "p")
        first_error = ""
        for label, percentile in (("P90", 10), ("P50", 50), ("P10", 90)):
            error, _recipe = self.derived_store.create_percentile(
                self.state, self.tree, rep_path, source_path, percentile, name=f"{label}_{base}")
            if error and "collides" not in error and not first_error:
                first_error = error
        if first_error:
            self._say_error(panel_id, first_error)
        self._recipes_changed(panel_id)

    def calc_act(self, what, path, panel_id):
        """One entry point for the recipe-row buttons — the widget says WHAT
        was clicked, the routing stays server-side."""
        if not path:
            return
        if what == "stats":
            self.controller.add_to_stats(path)
        elif what == "edit":
            self.controller.calc_edit(path, panel_id)
        elif what == "delete":
            self.controller.calc_delete(path, panel_id)

    def calc_edit(self, path, panel_id):
        """The recipe `path` back in the panel's form, to be saved over."""
        recipe = self.derived_store.get(path)
        if recipe is None:
            return
        if recipe.get("type") == "percentile":
            # its "expression" is prose; saved back through the formula box
            # it would replace the percentile with a broken formula
            self._say_error(panel_id, "A percentile recipe has no formula to edit — delete"
                                      " it and make it again from the P10 / P50 / P90 buttons")
            return
        self.state[f"ui_calc_rep_{panel_id}"] = recipe["rep_path"]
        self.state[f"ui_calc_expr_{panel_id}"] = recipe["expression"]
        self.state[f"ui_calc_name_{panel_id}"] = recipe["name"]
        self.state[f"ui_calc_uom_{panel_id}"] = recipe["uom"]
        self.state[f"ui_calc_kind_{panel_id}"] = recipe["prop_kind"]
        self.state[f"ui_calc_editing_{panel_id}"] = recipe["name"]
        self.refresh_calculator(panel_id)

    def calc_cancel_edit(self, panel_id):
        """The form leaves the recipe it was editing."""
        self.state[f"ui_calc_editing_{panel_id}"] = ""
        self.state[f"ui_calc_name_{panel_id}"] = ""

    def calc_delete(self, path, panel_id):
        """The recipe `path` deleted: the consumers drop it."""
        self.derived_store.delete(path)
        self._recipes_changed(panel_id, scrub_paths=[path])

    def derived_fanout(self, scrub_paths=()):
        """A recipe was created / updated / deleted: every consumer that can
        hold a derived path refreshes; `scrub_paths` are dropped first."""
        self.refresh_crossplots(scrub_paths)
        # the Statistics view's rows with it, the recipe's item scrubbed
        self.rebuild_compare_tree()

    def _recipes_changed(self, panel_id, scrub_paths=()):
        """The store's mirror published, the panel and the consumers
        computed again."""
        self.derived_store.publish(self.state)
        self.refresh_calculator(panel_id)
        self.derived_fanout(scrub_paths=scrub_paths)

    def _panels(self):
        """The ids of the calculator panels open (one at most)."""
        return getattr(self.state, "ui_calc_panels", None) or ()

    def _field(self, panel_id, key):
        """What the panel's key `key` holds."""
        return getattr(self.state, f"ui_calc_{key}_{panel_id}", None)

    def _say_error(self, panel_id, error):
        """The panel's status says `error`."""
        status = dict(self._field(panel_id, "status") or {})
        status["error"], status["ok"] = error, False
        self.state[f"ui_calc_status_{panel_id}"] = status

    def _on_loaded_grids(self, **_changes):
        """Recipes of an unloaded grid are KEPT and flagged stale (its value
        cache is evicted): the consumers fail soft with their usual notes,
        and re-ticking the grid revives everything."""
        self.derived_store.mark_stale_for_loaded(getattr(self.state, "ui_loaded_rep_paths", None) or [])
        self.derived_store.publish(self.state)
        for panel_id in list(self._panels()):
            self.refresh_calculator(panel_id)


def _no_status():
    """A panel's status when nothing is previewed."""
    return {"error": "", "ok": False, "summary": ""}


def _no_figure():
    """An empty plotly figure: the widget reads its members, never None."""
    return {"data": [], "layout": {}}


def _preview_figure(values, revision=""):
    """Small full-resolution histogram of the UNSAVED formula.
    `revision` names what is on the axes (the grid and the formula):
    while it holds, a refresh keeps the user's zoom."""
    import plotly.graph_objects as go
    finite = values[np.isfinite(values)]
    figure = go.Figure()
    if len(finite):
        counts, edges = np.histogram(finite, bins=40)
        centers = (edges[:-1] + edges[1:]) / 2.0
        figure.add_trace(go.Bar(x=centers.tolist(), y=counts.tolist(), marker_color="#3949ab"))
    figure.update_layout(margin=dict(l=40, r=10, t=10, b=30), bargap=0, showlegend=False, uirevision=revision)
    return figure
