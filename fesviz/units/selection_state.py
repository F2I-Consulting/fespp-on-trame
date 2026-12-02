"""The selection state of a view, shared by picking, the cursor, the Values
view and the extracts: the picked cells by view, their owner, the ids under a
pick region, and the clearing of a view's selection — the Values view's Clear
included.

The shared source has ONE selection (ParaView's). It belongs to the view
that made it, the only one that draws it (the PO, 16/10: a selection made in
one view must not show in the others): selecting in another view moves it
there, and the first view's cards forget theirs."""
from paraview import servermanager
from paraview import simple as pvsimple

from fesviz.units.base import Unit


class SelectionState(Unit):
    """The server side of a view's selection: the Values view's Clear (the
    widget `fesviz_attributes`, mounted by app/views/values_panel), and what
    the pick, the cursor, the highlights and the extracts read and let go.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the active source, the render scheduler and the
    selection of the 3D views. The rest is named:

    - `publish_cell_counts(view_id)`: the highlighted cells counted per tree row, published (units/session_rows, made after this unit).
    """

    # the Values view's Clear
    controllers = ("selection_clear",)

    def __init__(self, core, *, publish_cell_counts):
        self.active_data_source = core.active_data_source
        self.scheduler = core.scheduler
        # the per-view selection itself — cells, last pick, origin, inputs,
        # owner, extracts — is app/scene/selection's
        self.selection = core.selection
        self.publish_cell_counts = publish_cell_counts
        super().__init__(core)
        self.state.setdefault("ui_highlighted_row_by_view", {})

    # ---- where a pick lands --------------------------------------------------------

    def display_xy(self, event, pv_view):
        """Client element offsets [ox, oy, cw, ch] -> VTK display pixel
        (origin bottom-left) in the PV view's own size."""
        offset_x, offset_y, client_w, client_h = [float(value) for value in event[:4]]
        width, height = [int(value) for value in pv_view.ViewSize]
        pixel_x = int(round(offset_x * width / max(1.0, client_w)))
        pixel_y = int(round((client_h - offset_y) * height / max(1.0, client_h)))
        return max(0, min(width - 1, pixel_x)), max(0, min(height - 1, pixel_y))

    def pick_region(self, event, pv_view):
        """Client [x0, y0, x1, y1, cw, ch] (element offsets of the press and
        the release) -> VTK display rectangle [xmin, ymin, xmax, ymax]; a
        click is a one-pixel region."""
        press_x, press_y = self.display_xy([event[0], event[1], event[4], event[5]], pv_view)
        release_x, release_y = self.display_xy([event[2], event[3], event[4], event[5]], pv_view)
        return [min(press_x, release_x), min(press_y, release_y),
                max(press_x, release_x), max(press_y, release_y)]

    def path_for_flat_index(self, flat):
        """Assembly node path of the PDC leaf dataset with PV composite
        (flat) index `flat` — what a surface pick reports: the deepest
        node owning it (the assembly index)."""
        return self.ctx.assembly_index.selector_for_flat(flat)

    def leaf_dataset(self, flat):
        """The source's leaf dataset with flat index `flat` (the index)."""
        return self.ctx.assembly_index.dataset(flat)

    def selection_ids(self, selection_source):
        """[flat, proc, cell, ...] triples of an index selection source."""
        ids = selection_source.GetProperty("IDs") if selection_source is not None else None
        if ids is None:
            return []
        return [int(ids.GetElement(index)) for index in range(ids.GetNumberOfElements())]

    # ---- what the cards show of it -------------------------------------------------

    def unhighlight_extracts(self, view_id):
        """A pick on an extract highlights ITS cells: cleared with the rest."""
        for extract in list(self.selection.extracts.get(view_id) or []):
            try:
                pvsimple.ClearSelection(extract["ex"])
            except Exception as exc:
                print(f"[fespp] extract highlight ({view_id}):", exc, flush=True)

    def refresh_values(self, view_id):
        """Recompute the Attributes card's page as it stands (same offset,
        filters and "selected only"), when it shows one — an error page
        too: the property it could not read may have arrived since (the PO,
        21/10). A property ticked or unticked, or a new selection, changes
        what it holds."""
        page = (self.state.ui_node_values_by_view or {}).get(view_id) or {}
        if not page:
            return
        self.controller.node_values({"offset": 0 if page.get("only") else page.get("offset", 0),
                                     "min": page.get("min"), "max": page.get("max"),
                                     "only": bool(page.get("only")),
                                     "hide_nan": page.get("hide_nan"),
                                     "filter": page.get("filter_on") or "",
                                     "filters": page.get("filters") or [],
                                     "part": page.get("part") or "",
                                     "assoc": page.get("assoc") if page.get("geometry") else None}, view_id)

    # ---- who holds it ---------------------------------------------------------------

    def own_selection(self, view_id):
        """The source's selection is now view `view_id`'s: drawn there only."""
        view_id = str(view_id or "")
        self.selection.owner_vid = view_id
        for other, scene in list((getattr(self.ctx, "blockscope_scenes", None) or {}).items()):
            try:
                scene.show_selection(other == view_id)
            except Exception as exc:
                print(f"[fespp] selection owner ({other}):", exc, flush=True)
            if other != view_id:
                self._forget_selection(other)

    def clear_selection_of(self, view_id, source=None):
        """Clear the source's selection when view `view_id` holds it, or
        nobody does: a view holding none must not take another view's away
        (an empty click there, its selection tool turned off). `source`: the
        proxy to clear, the display source's by default. True if cleared."""
        if self.selection.owner_vid not in ("", str(view_id or "")):
            return False
        display_source = self.active_data_source.get_display_source() if source is None else None
        if source is None and display_source is None:
            return False
        pvsimple.ClearSelection(source if source is not None else servermanager._getPyProxy(display_source))
        self.selection.owner_vid = ""
        return True

    def _forget_selection(self, view_id):
        """View `view_id` no longer holds the selection: its cards say so."""
        had = self.selection.drop(view_id)
        self.selection.drop_inputs(view_id)
        self.unhighlight_extracts(view_id)
        if had:
            self.state[f"ui_nav_has_pick__{view_id}"] = False
            self.state[f"ui_pick_info__{view_id}"] = "(no cell selected)"
            self.publish_cell_counts(view_id)
            self.refresh_values(view_id)
            self.scheduler.mark_dirty(view_id)

    # ---- letting it go --------------------------------------------------------------

    def selection_off(self, view_id):
        """No selection tool left on in this view: its selection goes, in
        3D and in the Attributes card (the manager, 15/10: turning the tool
        off left the cells highlighted) — another view's stays."""
        if getattr(self.state, f"ui_pick_mode__{view_id}", False) or getattr(
                self.state, f"ui_frustum_mode__{view_id}", False):
            return
        self._let_go(view_id, "")

    def selection_clear(self, view_id):
        """The Values view's Clear: the rows highlighted there AND the cells
        the 3D selection holds let go; the selection tool stays on."""
        view_id = str(view_id or "")
        self.controller.node_highlight([], view_id)
        self._let_go(view_id, "(no cell selected)")

    def _let_go(self, view_id, info):
        """The selection of view `view_id` let go, in 3D and in the cards;
        `info` what its pick line says then."""
        try:
            self.clear_selection_of(view_id)
        except Exception as exc:
            print(f"[fespp] selection off ({view_id}):", exc, flush=True)
        self.selection.drop(view_id)
        self.selection.drop_inputs(view_id)
        self.unhighlight_extracts(view_id)
        self.state[f"ui_nav_has_pick__{view_id}"] = False
        self.state[f"ui_pick_info__{view_id}"] = info
        self.publish_cell_counts(view_id)
        self.refresh_values(view_id)
        self.scheduler.mark_all_dirty()
        self.scheduler.flush()
