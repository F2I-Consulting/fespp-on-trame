"""A panel closes (`on_panel_closed`): every family forgets it — its
per-view state, its listeners, its selection, its isolates — and the
right-click menu of the trees (`context_action`) dispatched by action."""
import time

from fesviz.app.views import per_view_state
from fesviz.units.base import Unit

# how long an entry chosen on a property not read yet waits for its read
# (the question of a big read included) before it is forgotten
_READ_WAIT = 300.0


class Panels(Unit):
    """The server side of the panels' close (the dockview's ×, through
    app/views/view_manager) and of the trees' right-click menu
    (app/views/widgets/data_tree, written as `context_action`).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the app's events, the displays and the selection
    of the 3D views. The rest is named:

    - `calc_keys`: the calculator panel's own keys, `ui_calc_<key>_<panel>` (app/features/calculator);
    - `clear_selection_of(view_id)`: a view's selected cells let go (app/features/selection_state);
    - `close_compare_view(panel_id)`: what a Statistics view held, let go (units/statistics);
    - `crossplot_watched`: the cross-plot settings a panel's handlers follow, `ui_crossplot_<key>_<panel>x` (app/features/crossplot_charts);
    - `derived_gc(closing=view_id)`: the formulas' arrays no view shows any more out of the blocks (app/features/formulas);
    - `drop_block_highlight()`: the highlighted cells put out (app/features/crossplot_charts);
    - `forget_wiring(view_id)`: a view opened again under the id wired again (units/view_wiring);
    - `slicer_armed`: {(view, grid)} whose Geometry slicer shows Volume mode with no isolate yet (a set of app/boot);
    - `volumetrics_by_view`: {view: its Volumetrics card's parameters, result and contact planes} (app/features/volumetrics);
    - `xml_open_from_path(path)`: the XML explorer opened on a node (app/features/xml_explorer).
    """

    controllers = ("on_panel_closed",)
    watches = (("context_action", "_on_context_action"), ("ui_loaded_array_paths", "_on_read"))
    events = (("view_closed", "_closed_panel"),)

    def __init__(self, core, *, calc_keys, clear_selection_of, close_compare_view, crossplot_watched, derived_gc,
                 drop_block_highlight, forget_wiring, slicer_armed, volumetrics_by_view, xml_open_from_path):
        self.displays = core.displays
        self.selection = core.selection
        self.calc_keys = calc_keys
        self.clear_selection_of = clear_selection_of
        self.close_compare_view = close_compare_view
        self.crossplot_watched = crossplot_watched
        self.derived_gc = derived_gc
        self.drop_block_highlight = drop_block_highlight
        self.forget_wiring = forget_wiring
        self.slicer_armed = slicer_armed
        self.volumetrics_by_view = volumetrics_by_view
        self.xml_open_from_path = xml_open_from_path
        # entries chosen on a property not read yet: {path: (action, since)}
        self._after_read = {}
        super().__init__(core)

    # ---- a panel closes ---------------------------------------------------------------

    def on_panel_closed(self, panel_id):
        """A panel closes (the dockview's ×): every family forgets it
        (app/core/lifecycle, "view_closed")."""
        self.lifecycle.emit("view_closed", vid=str(panel_id))

    def _closed_panel(self, vid):
        """What the panel itself held: its displays, its extracts, formulas,
        selection, slicer, contact planes, its figure and its listeners.
        (`vid`: the event's keyword, app/core/lifecycle.)"""
        panel_id = vid
        self.close_compare_view(panel_id)
        # a render view's per-view grid isolates too (view_manager releases
        # the composite scene itself right after this), its selection
        # extracts and its selection
        # everything it drew outside its composite (app/scene/displays):
        # isolates, extracts, overlay, contact planes, wellheads
        self.displays.close_view(str(panel_id))
        # its cells, its pick target and its selection extracts
        self.selection.close_view(str(panel_id))
        # its formulas' arrays leave the blocks unless another view shows them
        self.derived_gc(closing=str(panel_id))
        self.volumetrics_by_view.pop(str(panel_id), None)
        marks = dict(getattr(self.state, "ui_strati_titles", None) or {})
        if marks.pop(str(panel_id), None) is not None:
            self.state.ui_strati_titles = marks
        self.slicer_armed.difference_update(
            {armed for armed in self.slicer_armed if armed[0] == str(panel_id)})
        if self.selection.owner_vid == str(panel_id):
            try:
                self.clear_selection_of(str(panel_id))
                self.drop_block_highlight()
            except Exception as exc:
                print(f"[fespp] selection of a closed view ({panel_id}):", exc, flush=True)
        # the panel's change handlers (its cross-plot's settings, calculator
        # input) go with it — trame never unregisters
        per_view_state.drop_listeners(
            self.state,
            [f"ui_crossplot_{key}_{panel_id}x" for key in self.crossplot_watched]
            + [f"ui_calc_rep_{panel_id}", f"ui_calc_expr_{panel_id}"])
        self.forget_wiring(str(panel_id))
        self._forget_calculator(panel_id)

    def _forget_calculator(self, panel_id):
        """The calculator panel's vars die, the RECIPES survive (session
        store) — reopening lists them again, as the Statistics view's
        selection comes back with its panel."""
        panels = list(getattr(self.state, "ui_calc_panels", None) or [])
        if panel_id in panels:
            self.state.ui_calc_panels = [panel for panel in panels if panel != panel_id]
            for key in self.calc_keys:
                # the figure var is member-accessed by a possibly still-
                # mounted plotly widget (second tab): empty, never None
                self.state[f"ui_calc_{key}_{panel_id}"] = (
                    {"data": [], "layout": {}} if key == "figure" else None)

    # ---- the trees' right-click menu ----------------------------------------------------

    def _on_context_action(self, context_action=None, **_changes):
        """A right-click menu choice from any render tree, dispatched by
        action."""
        request = context_action or {}
        action, path = request.get("action"), request.get("path")
        if not action or not path:
            return
        if request.get("read") and path not in (getattr(self.state, "ui_loaded_array_paths", None) or ()):
            # its box ticked first, in the tree of the 3D view in use, as a
            # click on it would (the question of a big read included); the
            # entry runs once it is read
            self._after_read[path] = (action, time.monotonic())
            selected = list(getattr(self.state, "selected_paths", None) or [])
            self.state.tree_tick = {"vid": str(getattr(self.state, "fespp_last_render_panel_id", "") or ""),
                                    "kind": "render", "paths": selected + ([path] if path not in selected else []),
                                    "t": time.time() * 1000}
            return
        self._dispatch(action, path)

    def _on_read(self, ui_loaded_array_paths=None, **_changes):
        """What was read: the entries waiting for it run; those waiting past
        _READ_WAIT are forgotten."""
        loaded = set(ui_loaded_array_paths or ())
        now = time.monotonic()
        for path, (action, since) in list(self._after_read.items()):
            if path in loaded or now - since > _READ_WAIT:
                self._after_read.pop(path, None)
                if path in loaded:
                    self._dispatch(action, path)

    def _dispatch(self, action, path):
        """Run the entry `action` of the trees' menu on the node `path`."""
        if action == "add-to-stats":
            self.controller.add_to_stats(path)
        elif action == "add-to-welllog":
            self.controller.add_to_welllog(path)
        elif action == "add-selected-to-welllog":
            self.controller.add_to_welllog(path, True)
        elif action == "calculator":
            self.controller.open_calculator(path)
        elif action in ("center-3d", "zoom-3d"):
            # the active 3D view turns to the object, or comes closer too
            self.controller.nav_frame_node(path, None, action == "zoom-3d")
        elif action in ("geometry-slicer", "property-slicer"):
            self.controller.open_slicer(action, path)
        elif action == "use-as-cube":
            self.controller.time_depth_from_grid(path)
        elif action in (getattr(self.ctx, "context_actions_extra", None) or {}):
            # an entry a feature added to the menu (data_tree's ``ui_tree_extra_actions``)
            self.ctx.context_actions_extra[action](path)
        elif action == "xml":
            self.xml_open_from_path(path)
