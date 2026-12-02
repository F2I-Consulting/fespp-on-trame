"""The Data health view: what is wrong with the loaded data — partial
objects, unreadable datasets, kinds, units, CRS (engine/health_dispatch) —
as one table for the session, read again when the data moves."""
from fesviz.app.scene.tree_reveal import show_in_tree
from fesviz.engine import view_routing
from fesviz.engine.utils import csv_export
from fesviz.units.base import Unit


class DataHealth(Unit):
    """The server side of the Data health view (the widget `fesviz_health`,
    mounted by app/views/health_panel) and of its doors: the top bar's
    button and a tree's right-click "Data health".

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, the tree, the sources, the active nodes, the cards and
    the multi-view. The rest is named:

    - `any_usable_crs()`: (usable, first info, CRS count, reason) over every CRS the reader holds (units/globe);
    - `defer(name, fn)`: `fn` one turn later, the views of kind `name` busy until it is done (units/heavy);
    - `display_title(path, fallback)`: the name a node is shown by (app/features/node_helpers);
    - `node_title(path)`: the title of a tree node (app/features/node_helpers).
    """

    # the harness's probe, the top bar's door, the table's Refresh, a tree's
    # right-click and a row's click
    controllers = ("health_compute", "open_health", "health_refresh", "health_focus", "health_activate")
    watches = (("assembly_rev lazy_rev vtk_log_messages ui_invalid_node_errors ui_empty_geometry",
                "_on_health_inputs"),)
    # the table, and {text, n}: show ONE object in it
    owned_keys = {"ui_health": {}, "ui_health_focus": {}}

    def __init__(self, core, *, any_usable_crs, defer, display_title, node_title):
        self.active_data_source = core.active_data_source
        self.activation = core.activation
        self.cards = core.cards
        self.any_usable_crs = any_usable_crs
        self.defer = defer
        self.display_title = display_title
        self.node_title = node_title
        # how many times the table has been asked to focus on an object: the
        # same object twice in a row must still reach the panel
        self.focus_count = 0
        super().__init__(core)

    def _compute_health(self):
        """The table of the loaded data, its CSV with it."""
        from fesviz.engine import health_dispatch
        bounds = None
        try:
            bounds = list(self.active_data_source.get_source().GetDataInformation().GetBounds())
        except Exception:
            bounds = None
        table = health_dispatch.compute(self.state, self.tree, crs_probe=self.any_usable_crs,
                                        bounds=bounds, far=self.active_data_source.store_paths)
        table["csv"] = health_dispatch.csv_payload(table)
        return table

    def _refresh_health(self):
        """The table read again one turn later, behind its view's bar."""
        self.defer("health", self._refresh_now)

    def _refresh_now(self):
        """The table read again, while its view is open."""
        multi_view = self.multi_view()
        if multi_view is None or not multi_view.panel_ids_of_kind("health"):
            return
        try:
            self.state.ui_health = self._compute_health()
        except Exception as exc:
            print("[fespp] health error:", exc, flush=True)
            self.state.ui_health = {"summary": {}, "findings": [], "note": f"error: {exc}",
                                    "csv": dict(csv_export.EMPTY_PAYLOAD)}

    def health_compute(self):
        """The table without a panel — the harness probe reads it."""
        return self._compute_health()

    def open_health(self):
        """Open (or focus) the Data health table — session-level."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        try:
            multi_view.add_view(kind="health")      # singleton -> opens or focuses
        except Exception as exc:
            print("[fespp] open health view error:", exc, flush=True)
        if not self.state.ui_health:
            self.state.ui_health = {"note": "Reading the loaded data…"}
        self._refresh_health()

    def health_refresh(self, *_args):
        """The table's Refresh."""
        self._refresh_health()

    def health_focus(self, path):
        """Open Data health on ONE object — the right-click of a panel tree.

        The table is the session's, so the object is named in its filter
        rather than in a table of its own; the filter counts its rows, and
        says when a healthy object has none. The nonce is what makes the
        same object asked for twice arrive twice."""
        name = self.node_title(path) or self.display_title(path, "") or (
            (path or "").rsplit("/", 1)[-1])
        self.focus_count += 1
        self.state.ui_health_focus = {"text": name, "n": self.focus_count}
        self.open_health()

    def health_activate(self, path):
        """A row's object becomes the active tree node of a 3D view — the
        one the reader last worked in, else the first — and that view comes
        to the front, its tree opened on the node: an activation made behind
        the health panel, with nothing changing on screen, would read as a
        click that did nothing."""
        if not path:
            return
        multi_view = self.multi_view()
        if multi_view is None:
            return
        view_ids = list(multi_view.view_ids() or [])
        view_id = view_routing.resolve_active_render_panel(self.state)
        if view_id not in view_ids:
            view_id = view_ids[0] if view_ids else ""
        if not view_id:
            return
        try:
            multi_view.active_panel(view_id)
        except Exception:
            pass
        show_in_tree(self.activation, self.cards, self.state, view_id, path)

    def _on_health_inputs(self, **_changes):
        """The data moved: the table is read again."""
        self._refresh_health()
