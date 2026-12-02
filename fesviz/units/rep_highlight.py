"""A representation highlighted from a right-click, "Select <name>" (a
second call on the same node clears it): its whole block selected, so the
object lights up in the view, a trajectory's wellhead tinted with it; the
highlight put out, or an object taken out of the selection ("Unselect
<name>")."""
from paraview import servermanager
from paraview import simple as pvsimple

from fesviz.app.scene import selection_sources
from fesviz.engine import view_routing
from fesviz.units.base import Unit


class RepHighlight(Unit):
    """The server side of a representation lit whole in the 3D view and put
    out: the right-click menu of the well log's tree calls `highlight_rep`
    ("highlight-3d") and `unselect_rep` ("highlight-off", units/welllog);
    `clear_highlight` puts out whatever was lit.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, the tree, the active source, the selector (its
    wellheads), the render scheduler and the selection of the 3D views. The
    rest is named:

    - `clear_selection_of(view_id, source)`: a view's selected cells let go (app/features/selection_state);
    - `nav_note(view_id, text)`: a line said under a 3D view (units/navigation, made after this unit);
    - `own_selection(view_id)`: the source's one selection becomes the view's, drawn there only (selection_state);
    - `path_for_flat_index(flat)`: the tree path of a block of the composite (selection_state);
    - `publish_cell_counts(view_id)`: the cells a view holds, counted on its tree (app/features/session_rows);
    - `refresh_values(view_id)`: the Values card of a view read again (selection_state);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `row_of_rep(rep_path)`: the tree row that shows a representation (session_rows);
    - `unhighlight_extracts(view_id)`: the selection extracts of a view put out (selection_state).
    """

    controllers = ("clear_highlight", "unselect_rep", "highlight_rep")

    def __init__(self, core, *, clear_selection_of, nav_note, own_selection, path_for_flat_index,
                 publish_cell_counts, refresh_values, rep_path_of, row_of_rep, unhighlight_extracts):
        self.active_data_source = core.active_data_source
        self.selector = core.selector
        self.scheduler = core.scheduler
        self.selection = core.selection
        self.clear_selection_of = clear_selection_of
        self.nav_note = nav_note
        self.own_selection = own_selection
        self.path_for_flat_index = path_for_flat_index
        self.publish_cell_counts = publish_cell_counts
        self.refresh_values = refresh_values
        self.rep_path_of = rep_path_of
        self.row_of_rep = row_of_rep
        self.unhighlight_extracts = unhighlight_extracts
        # the block lit last by "Select <name>", so a second call on the same
        # node CLEARS instead of re-selecting — highlight / un-highlight with
        # one gesture, no extra menu entry; "" for none
        self.highlighted_rep = ""
        super().__init__(core)

    # ---- "Select <name>" -------------------------------------------------------------

    def highlight_rep(self, path, view_id=None):
        """Right-click "Select <name>": select the node's WHOLE block, so
        the object lights up in every view — among a hundred wellbores,
        "which tube is this row?" needs an answer that costs one click.
        Deliberately a RIGHT-CLICK action and not a side effect of activating
        the node: ParaView has ONE selection channel per source, and an
        implicit highlight on every tree click would keep destroying a
        cross-plot lasso. Same node again = clear (and "Remove the highlight"
        clears it from anywhere, which is the entry that says so)."""
        # the view it is asked from (the 3D view's menu), else the 3D view
        # one works in (a tree's menu, a panel's): it shows there only
        view_id = str(view_id or view_routing.resolve_active_render_panel(self.state) or "")
        try:
            rep_path = self.rep_path_of(path) if path else ""
            source = servermanager._getPyProxy(self.active_data_source.get_display_source())
            # The previous wellhead is untinted only AFTER each branch's
            # selection call succeeds: untinting first would, on a failure
            # right after, leave the old block lit with its name mute —
            # the exact state this companion tint exists to prevent.
            before = self.highlighted_rep
            if not rep_path or before == rep_path:
                self._put_out(source, before)
            else:
                self._light(source, rep_path, view_id, before)
        except Exception as exc:
            print("[fespp] highlight rep error:", exc, flush=True)
            return
        self._publish_highlight()
        self.scheduler.mark_all_dirty()
        self.scheduler.flush()

    def _put_out(self, source, before):
        """The source's selection cleared, `before` the block it lit."""
        pvsimple.ClearSelection(source)
        self.selection.owner_vid = ""
        self.highlighted_rep = ""
        self._tint_wellhead(before, False)

    def _light(self, source, rep_path, view_id, before):
        """The block `rep_path` selected whole, in view `view_id`, in place
        of `before`."""
        _select_block(source, rep_path)
        self.own_selection(view_id)
        self.highlighted_rep = rep_path
        self._tint_wellhead(before, False)
        self._tint_wellhead(rep_path, True)
        # a whole block lit is no set of cells: the last pick's go,
        # and the grid's "+" with them (D9)
        self.selection.drop(view_id, pick=False)
        self.selection.drop_inputs(view_id)
        self.publish_cell_counts(view_id)

    def _tint_wellhead(self, rep_path, on):
        """The wellhead (flag + name) of a highlighted TRAJECTORY follows the
        highlight: it is a companion text rep, outside the PDC, so the block
        selection cannot light it — without this the well body glows while
        its name stays mute, which is backwards when the point of the gesture
        is "which well is this?"."""
        node_id = self.tree.find_node_id(rep_path) if rep_path else None
        if node_id is None or (self.tree.find_type(node_id) or "") != "Trajectory":
            return
        owner = self.selection.owner_vid
        for wellhead in self.selector.wellheads():
            if getattr(wellhead, "node_id", None) != node_id:
                continue
            # lit in the view holding the selection only; put out everywhere
            if on and owner and getattr(wellhead, "view_id", None) not in (None, owner):
                continue
            try:
                wellhead.set_highlight(on)
            except Exception:
                pass

    def _publish_highlight(self):
        """The tree row whose object "Select <name>" lit: what the trees'
        right-click menus read to offer "Unselect <name>" there instead —
        a panel's tree whatever the view, a 3D view's tree in the view that
        holds the selection only."""
        row = self.row_of_rep(self.highlighted_rep) if self.highlighted_rep else ""
        self.state.ui_highlighted_row = row
        owner = self.selection.owner_vid
        self.state.ui_highlighted_row_by_view = {owner: row} if row and owner else {}

    def drop_block_highlight(self):
        """Another gesture (pick, crossplot lasso, Values-table row) just
        wrote the source's ONE selection channel: the tree-block highlight
        is gone with it, so its wellhead tint and toggle state must not
        outlive it — else the name stays lit on a dead highlight and the
        next right-click Highlight toggles OFF instead of on."""
        if self.highlighted_rep:
            self._tint_wellhead(self.highlighted_rep, False)
            self.highlighted_rep = ""
            self._publish_highlight()

    def clear_highlight(self):
        """Put out the whole-block selection "Select <name>" made, whichever
        row made it ("Unselect <name>" of that object, `unselect_rep`).
        Nothing silent: with nothing lit, the view says so rather than
        letting a click land on nothing."""
        view_id = view_routing.resolve_active_render_panel(self.state)
        if not self.highlighted_rep:
            if view_id:
                self.nav_note(view_id, "Nothing is highlighted in 3D")
            return
        try:
            source = servermanager._getPyProxy(self.active_data_source.get_display_source())
            pvsimple.ClearSelection(source)
            self.selection.owner_vid = ""
        except Exception as exc:
            print("[fespp] clear highlight:", exc, flush=True)
            if view_id:
                self.nav_note(view_id, f"The highlight could not be cleared ({exc})")
            return
        self.drop_block_highlight()
        if view_id:
            self.nav_note(view_id, "")
        self.scheduler.mark_all_dirty()
        self.scheduler.flush()

    # ---- "Unselect <name>" -----------------------------------------------------------

    def unselect_rep(self, path, view_id=None):
        """Right-click "Unselect <name>": the object of tree row `path`
        leaves the selection — its whole block when "Select <name>" lit it,
        else its cells picked in view `view_id` (every view when None); the
        other objects of the same pick stay selected."""
        rep_path = self.rep_path_of(path) or path
        if self.highlighted_rep and self.highlighted_rep == rep_path:
            self.clear_highlight()
            return
        row = self.row_of_rep(rep_path)
        source = servermanager._getPyProxy(self.active_data_source.get_display_source())
        for one_view in ([str(view_id)] if view_id else list(self.selection.cells)):
            self._unselect_in(one_view, row, source)
        self.scheduler.flush()

    def _unselect_in(self, view_id, row, source):
        """The cells of the tree row `row` leave the selection of view
        `view_id`; the view's other cells stay selected."""
        cells = self.selection.cells.get(view_id) or {}
        keep = self._kept_cells(cells, row)
        if len(keep) == len(cells):
            return        # nothing of it selected in this view
        # a point set's ids stay points (app/scene/selection_sources)
        kept_points = self.selection.points_of(view_id) & set(keep)
        try:
            self.unhighlight_extracts(view_id)
            if keep:
                selection_sources.set_on(source, *selection_sources.split(keep, kept_points))
            else:
                self.clear_selection_of(view_id, source)
        except Exception as exc:
            print(f"[fespp] unselect ({view_id}):", exc, flush=True)
            self.nav_note(view_id, f"The selection could not be changed ({exc})")
            return
        if keep:
            self.selection.hold(view_id, keep, pick=True, origin=self.selection.origin.get(view_id),
                                points=kept_points)
        else:
            self.selection.drop(view_id)
            self.state[f"ui_nav_has_pick__{view_id}"] = False
            self.state[f"ui_pick_info__{view_id}"] = "(no cell selected)"
        self.publish_cell_counts(view_id)
        self.refresh_values(view_id)
        self.scheduler.mark_dirty(view_id)

    def _kept_cells(self, cells, row):
        """{flat: ids} of `cells` that belong to another tree row than `row`."""
        keep = {}
        for flat, ids in cells.items():
            path = self.path_for_flat_index(flat)
            rep_path = (self.rep_path_of(path) if path else None) or path
            if not rep_path or self.row_of_rep(rep_path) != row:
                keep[flat] = ids
        return keep


def _select_block(source, rep_path):
    """Give `source` the selection of the block `rep_path`, whole."""
    block = pvsimple.BlockSelectorsSelectionSource(
        BlockSelectors=[rep_path],
        # FESPP's own assembly: under the default hierarchy a
        # /data selector matches nothing
        BlockSelectorsAssemblyName="Assembly")
    import paraview.vtk as pv_vtk
    from paraview import selection as pv_selection
    display = pvsimple.GetRepresentation(source)
    displays = pv_vtk.vtkCollection()
    displays.AddItem(display.SMProxy)
    blocks = pv_vtk.vtkCollection()
    blocks.AddItem(block.SMProxy)
    pv_selection._collectSelectionPorts(displays, blocks)
    source.UpdateVTKObjects()
