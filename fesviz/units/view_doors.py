"""The doors of the views: a new 3D view, the Globe, the Explorer, the
Stratigraphy and the log view (a wellbore sent to it from a right-click), the
camera links between views, and the layout of a view's tree."""
from functools import partial

from fesviz.engine import node_facts, view_routing
from fesviz.engine.node_kinds import LOG_FRAMES
from fesviz.engine.state_defaults import z_scale_of
from fesviz.units.base import Unit

TREE_LAYOUTS = ("flat", "by_interpretation", "by_feature_and_interpretation", "kind")

# the views a button of the top bar opens and closes, by what opens them
DOORS = {"globe": "open_globe", "values": "open_values", "timedepth": "open_time_depth", "xml": "open_xml_explorer",
         "compare": "open_compare", "calculator": "open_calculator", "stratigraphy": "open_stratigraphy",
         "welllog": "open_welllog", "reconcile": "open_reconcile", "health": "open_health"}


def wellbore_above(tree, path):
    """The node id of the wellbore the node `path` lies under, or None."""
    node_id = tree.find_node_id(path) if path else None
    return tree.find_parent_node_id_with_type(node_id, "Wellbore") if node_id is not None else None


class ViewDoors(Unit):
    """The server side of the doors of the views: the top bar's view buttons,
    its 3D views door and the new view dialog (fesviz/__main__), a view's tab
    row (app/views/view_manager), the Synchronize camera card
    (app/views/tools_config) and the title bar's link
    (app/views/render_panel), and the trees' layout strip and their "Add to
    Well Log view" (app/views/widgets/data_tree).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the active nodes and the multi-view.
    The rest is named:

    - `panel_tick_read(paths, on_cancel, on_go)`: a panel's tick read, born hidden in the 3D views, `on_go` run once the read goes ahead (app/features/stepped_read);
    - `refresh_welllog()`: the log views' payloads built again (units/welllog);
    - `xml_open_from_path(path)`: the XML explorer opened on a node (app/features/xml_explorer).
    """

    # what the top bar, the new view dialog, the views' tab rows and title
    # bars, the Synchronize camera card and the trees call
    controllers = ("add_to_welllog", "camlink_toggle", "camlink_follow", "view_focus", "view_hidden_toggle",
                   "ask_new_render_view", "open_render_view", "open_globe", "view_door", "view_float", "view_fill",
                   "open_time_depth", "open_values", "tree_layout_set", "open_xml_explorer", "open_stratigraphy",
                   "open_welllog")
    watches = (("assembly_xml", "_log_frame_rows"),)
    # the log frames' rows (the trees offer "Add to Well Log view" on the
    # logs under them), the new view dialog open, and per view how its tree
    # lays out the forest
    owned_keys = {"ui_log_frame_rows": [], "ui_newview_open": False, "ui_tree_layout__": None}

    def __init__(self, core, *, panel_tick_read, refresh_welllog, xml_open_from_path):
        self.activation = core.activation
        self.panel_tick_read = panel_tick_read
        self.refresh_welllog = refresh_welllog
        self.xml_open_from_path = xml_open_from_path
        super().__init__(core)

    # ---- the log view -------------------------------------------------------------------

    def _log_frame_rows(self, **_changes):
        """The log frames' rows: the trees offer "Add to Well Log view" on the
        logs under them (app/views/widgets/data_tree)."""
        rows = [self.tree.find_path(node_id) for node_id, _children in self.tree.iter_nodes()
                if (self.tree.find_type(node_id) or "") in LOG_FRAMES]
        rows = [row for row in rows if row]
        if rows != list(getattr(self.state, "ui_log_frame_rows", None) or []):
            self.state.ui_log_frame_rows = rows

    def add_to_welllog(self, path, selected=False):
        """Right-click "Add to Well Log view": the wellbore goes in the
        correlation panel (opened or focused) with the logs of the node
        right-clicked — a log; EVERY log of a frame, read first ("Add
        selected to Well Log view", `selected`: the frame's logs read
        already); the logs read of a wellbore."""
        if not path:
            return
        # the wellbore is what correlates, whatever node was right-clicked
        wellbore_id = wellbore_above(self.tree, path)
        well_path = self.tree.find_path(wellbore_id) if wellbore_id is not None else path
        multi_view = self.multi_view()
        if multi_view is not None:
            self._add_view(multi_view, "well-log", kind="welllog")   # singleton -> opens or focuses
        # one grammar: what a panel shows is loaded (the checkbox, common to
        # every view) — the node is read, hidden in the 3D views, and joins
        # the log once the read goes ahead; a frame's every log read with it
        every = [] if selected else node_facts.frame_logs(self.tree, path)
        self.panel_tick_read([path] + every, None, partial(self._join_log, path, wellbore_id, well_path, multi_view))
        # the ui_welllog_wells watcher already fired — but on the FIRST
        # add the panel did not exist yet, so it found nothing to fill.
        self.refresh_welllog()

    def _join_log(self, path, wellbore_id, well_path, multi_view):
        """The read went ahead: the wellbore in the log, the logs under the
        node in it, the node lit in the log's own tree."""
        wells = list(getattr(self.state, "ui_welllog_wells", None) or [])
        new = bool(well_path) and well_path not in wells
        if new:
            self.state.ui_welllog_wells = wells + [well_path]
        if wellbore_id is not None:
            self._keep_logs_of(path, wellbore_id, well_path, new, multi_view)
        # the node sent, found in the log's own tree: unfolded to, lit
        for panel_id in _log_views(multi_view):
            self.state[f"welllog_tree_active__{panel_id}"] = path
        self.refresh_welllog()

    def _keep_logs_of(self, path, wellbore_id, well_path, new, multi_view):
        """The logs under the node, in the log; a well new to it brings
        those alone — the well's other logs read stay out of it."""
        under = path.rstrip("/") + "/"
        logs = self._logs_read_of(wellbore_id)
        mine = set(logs) if path == well_path else {log for log in logs if log == path or log.startswith(under)}
        for panel_id in _log_views(multi_view):
            dropped_key = f"welllog_dropped__{panel_id}"
            dropped = set(getattr(self.state, dropped_key, None) or ())
            if new:
                dropped |= set(logs) - mine
            dropped -= mine
            if dropped != set(getattr(self.state, dropped_key, None) or ()):
                self.state[dropped_key] = sorted(dropped)
                # the log's own tree ticks what it now holds
                self.controller.welllog_tree_ticks(panel_id)

    def _logs_read_of(self, wellbore_id):
        """The logs read under the wellbore `wellbore_id`."""
        return [read for read in (getattr(self.state, "selected_paths", None) or ())
                if wellbore_above(self.tree, read) == wellbore_id
                and node_facts.is_property_kind(self.tree.find_type(self.tree.find_node_id(read)) or "")]

    def open_welllog(self):
        """Open (or focus) the log view, with no context at all.

        Session-level like the data import: WHICH wells the view holds is
        chosen in the view's own tree, so the button needs nothing selected
        and belongs in the layout toolbar rather than in a right-click.
        """
        multi_view = self.multi_view()
        if multi_view is None:
            return
        self._add_view(multi_view, "well-log", kind="welllog")   # singleton -> opens or focuses

    # ---- the camera links -----------------------------------------------------------------

    def camlink_toggle(self, view_id, other_id):
        """The Synchronize camera card's tick: synchronize this view with
        `other_id`, or stop, symmetrically. A closed or Globe view is
        refused."""
        from fesviz.app.views.widgets.view_link_menu import toggle_link
        live = {panel.get("id") for panel in (self.state.fespp_link_panels or [])
                if not panel.get("globe")}
        if other_id not in live:
            print(f"[fespp] camera link refused ({view_id}): {other_id!r} is"
                  " not an open 3D view", flush=True)
            return
        toggle_link(self.state, str(view_id), str(other_id))
        multi_view = self.multi_view()
        if multi_view is None:
            return
        multi_view.apply_camera_links()
        # a view just linked starts where the card's view stands, instead of
        # waiting for whichever of the two renders first
        if str(other_id) in ((self.state.view_links or {}).get(str(view_id)) or []):
            self.controller.set_zscale_now(z_scale_of(self.state, view_id), view_id)
            multi_view.copy_camera(str(view_id), str(other_id))

    def camlink_follow(self, view_id):
        """The title-bar link of a view drawing one thing on its own (the
        Stratigraphy panel's 3D, which has no cards): linked with the last
        3D view of the data used, from where that view stands; linked
        already, unlinked from every view."""
        from fesviz.app.views.widgets.view_link_menu import toggle_link
        view_id = str(view_id)
        mine = list((self.state.view_links or {}).get(view_id) or [])
        other = ""
        if mine:
            for linked in mine:
                toggle_link(self.state, view_id, linked)
        else:
            other = self._last_or_first([panel.get("id") for panel in (self.state.fespp_render_panels or [])
                                         if not panel.get("globe")])
            if not other:
                print(f"[fespp] camera link refused ({view_id}): no 3D view of the data", flush=True)
                return
            toggle_link(self.state, view_id, other)
        multi_view = self.multi_view()
        if multi_view is None:
            return
        multi_view.apply_camera_links()
        if other:
            self.controller.set_zscale_now(z_scale_of(self.state, other), other)
            multi_view.copy_camera(other, view_id)

    # ---- the 3D views ---------------------------------------------------------------------

    def view_focus(self, view_id):
        """A tile of the top bar's 3D views door: that 3D view the active
        one, its tab in front — shown again first when it was hidden."""
        multi_view, view_id = self._a_3d_view(view_id)
        if multi_view is None:
            return
        multi_view.focus_panel(view_id)
        print(f"[fespp] journal views: {multi_view.title_of(view_id)} active", flush=True)

    def view_hidden_toggle(self, view_id):
        """The eye of a tile of the top bar's 3D views door: that 3D view
        hidden (out of the screen, its objects, camera and cards kept) or
        shown again where it was."""
        multi_view, view_id = self._a_3d_view(view_id)
        if multi_view is None:
            return
        hidden = view_id in multi_view.hidden()
        (multi_view.show_panel if hidden else multi_view.hide_panel)(view_id)
        print(f"[fespp] journal views: {multi_view.title_of(view_id)} {'shown again' if hidden else 'hidden'}",
              flush=True)

    def ask_new_render_view(self):
        """Open the dialog asking what the new view starts from.

        The top bar's button asks instead of deciding: a copy of the current
        view suits the same data side by side, a blank view suits building
        something else, and only the reader knows which. With no 3D view
        open there is nothing to copy: the view opens empty, nothing asked."""
        multi_view = self.multi_view()
        if multi_view is not None and not _render_views(multi_view):
            self.open_render_view(None)
            return
        self.state.ui_newview_open = True

    def open_render_view(self, source_id=None):
        """Add a 3D view.

        One button in the app toolbar rather than one in every panel's title
        bar: adding a view is an application action, not a per-view one.

        `source_id` names an existing render view to COPY — its eyes, its
        camera and its exaggeration, so the second view starts where the
        first one is, without eyes to reopen one by one. Empty or unknown
        opens a blank view, which is also what the first view of a session
        is.

        It does NOT synchronize the two cameras. A copy is a starting point:
        a second view is often there to look at the same data ANOTHER way,
        and a view that dragged its neighbour along from the first click
        would take that away. Synchronizing is one tick in the view's own
        card, and it stays where the reader puts it."""
        self.state.ui_newview_open = False
        multi_view = self.multi_view()
        if multi_view is None:
            return
        source = str(source_id or "")
        if source not in (multi_view.view_ids() or []) or multi_view.kind_of(source) != "render":
            source = ""
        # a tab of its own, as every view but the T→D model
        opened, view_id = self._add_view(multi_view, "render", kind="render", reference_panel_id=source or None)
        if not opened or not source or not view_id:
            return
        try:
            self.controller.set_zscale_now(z_scale_of(self.state, source), view_id)
            self.controller.inherit_eyes(view_id, source)
            multi_view.copy_camera(source, view_id)
        except Exception as exc:
            print(f"[fespp] second view setup error ({view_id} from {source}):",
                  exc, flush=True)

    def open_globe(self):
        """The Globe, a tab showing what the 3D view in use shows; its camera
        then goes its own way. The one Globe of the session, open already,
        comes to the front."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        source = self._last_or_first(_render_views(multi_view))
        self._add_view(multi_view, "globe", kind="globe", reference_panel_id=source or None)

    # ---- the views' doors and tabs ----------------------------------------------------------

    def view_door(self, kind):
        """A view's button in the top bar: it opens the view, or brings it to
        the front from behind another tab; in sight, it closes it."""
        multi_view = self.multi_view()
        panels = list(multi_view.panel_ids_of_kind(kind) or ()) if multi_view is not None else []
        if any(multi_view.on_screen(panel_id) for panel_id in panels):
            multi_view.remove_panel(panels[0])
        elif kind in DOORS:
            getattr(self.controller, DOORS[kind])()

    def view_float(self, view_id, room_w, room_h, left=None, top=None):
        """A view's detach button in its tab row: detached from the dock, or
        anchored again. Its tab dropped where nothing docks it (`left`, `top`:
        the drop point in the dock): detached there."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        if left is not None and top is not None:
            multi_view.detach_panel(view_id, room_w, room_h, left, top)
        elif view_id in (getattr(self.state, "ui_floating_views", None) or ()):
            multi_view.anchor_panel(view_id)
        else:
            multi_view.detach_panel(view_id, room_w, room_h)

    def view_fill(self, title):
        """A double click on the tab row of a detached view: it fills the dock
        with the other views as its tabs, or lets go."""
        multi_view = self.multi_view()
        if multi_view is not None:
            multi_view.fill.toggle(title)

    def open_time_depth(self):
        """The model's view, along the bottom; the model comes with it in the
        3D view in use (app/features/time_depth_tree)."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        multi_view.add_view(kind="timedepth")
        in_use = view_routing.model_view(self.state)
        # the velocity model is in time: the 3D view in use goes there (the
        # manager, 12/11)
        to_time = getattr(self.ctx, "view_domain_set", None)
        print(f"[fespp] journal view: the time-depth model's view opened, 3D view in use {in_use or 'none'}",
              flush=True)
        if in_use and to_time is not None:
            to_time(in_use, "time")
        show = getattr(self.ctx, "time_depth_show", None)
        if in_use and show is not None:
            show(in_use)

    def open_values(self):
        """The Values view, beside the 3D view it reads: a tab would hide the
        scene whose row is clicked."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        beside = getattr(self.state, "fespp_last_render_panel_id", "") or None
        with multi_view.placed("right", beside):
            multi_view.add_view(kind="values")

    def tree_layout_set(self, mode, view_id=None):
        """How a view's tree lays out the forest. Its widget draws it on the same
        paths: nothing is unticked, read again or moved."""
        if view_id and mode in TREE_LAYOUTS:
            self.state[f"ui_tree_layout__{view_id}"] = mode

    def open_xml_explorer(self):
        """Open the XML explorer on whatever node is active in the active
        render view — the object the Attributes card is showing. With nothing
        active it still opens, and says where to start."""
        if self.multi_view() is None:
            return
        # the last 3D view, not the focused panel: a Statistics panel just
        # opened has the focus and no active node (D21)
        view_id = view_routing.resolve_active_render_panel(self.state)
        self.xml_open_from_path(self.activation.path(view_id) if view_id else "")

    def open_stratigraphy(self):
        """Open a stratigraphic column panel. Like the log view, it needs no
        selection: the column comes from the loaded files, not from a scene."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        opened, _view_id = self._add_view(multi_view, "stratigraphy", kind="stratigraphy")
        if opened:
            self.controller.ensure_stratigraphy()

    # ---- helpers ------------------------------------------------------------------------------

    def _add_view(self, multi_view, what, **where):
        """(True, its id) once the multi-view added the view `where` names or
        brought it to the front; (False, None) when it failed, said as the
        opening of `what`."""
        try:
            return True, multi_view.add_view(**where)
        except Exception as exc:
            print(f"[fespp] open {what} view error:", exc, flush=True)
            return False, None

    def _a_3d_view(self, view_id):
        """(the multi-view, the view's id) when `view_id` is a 3D view, else
        (None, the view's id)."""
        multi_view = self.multi_view()
        view_id = str(view_id or "")
        if multi_view is None or multi_view.kind_of(view_id) != "render":
            return None, view_id
        return multi_view, view_id

    def _last_or_first(self, views):
        """The 3D view used last when it is one of `views`, else the first of
        them, else ""."""
        last = getattr(self.state, "fespp_last_render_panel_id", None) or ""
        if last in views:
            return last
        return views[0] if views else ""


def _render_views(multi_view):
    """The 3D views open."""
    return [view_id for view_id in (multi_view.view_ids() or []) if multi_view.kind_of(view_id) == "render"]


def _log_views(multi_view):
    """The log views open."""
    return multi_view.panel_ids_of_kind("welllog") if multi_view is not None else ()
