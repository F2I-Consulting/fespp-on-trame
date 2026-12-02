"""The session's own objects in a view's tree: selection extracts, derived
rows. A grid with cells highlighted offers "+" on its tree row (the PO,
15/10): KEEP the selection (those cells only) or REMOVE it (every other
cell). Either is an ExtractSelection of the grid's block — the collection's
structure, its names and each cell's original id survive it — shown in that
view in place of the grid and listed under it in the tree (units/extracts
makes them). The calculator's derived properties are listed there too. All
are made in the session and never written to the file: the tree draws them
in a colour of their own, "disposable".

Who draws a grid in a view is decided here too, in one place
(app/scene/occupancy): an extract, else its isolate while needed and seen,
else the composite — and the highlight of a grid its isolate draws: ParaView
draws a selection on the composite's display, which has given the grid up,
and the isolate's displays draw none (the PO, 15/10: on a threshold no
selection showed). Its own overlay then: the selected cells, outlined in the
selection's pink, one per view."""
from functools import partial

from paraview import servermanager
from paraview import simple as pvsimple

from fesviz.app.scene.occupancy import Occupancy, replaced_rows
from fesviz.engine import derived_props
from fesviz.engine.state_defaults import z_scale_of
from fesviz.units.base import Unit

# the selection's pink, the overlay's outline
OVERLAY_RGB = [1.0, 0.0, 1.0]


class SessionRows(Unit):
    """The server side of the rows the session adds to a 3D view's tree (the
    widget `fesviz_tree`, mounted by app/views/widgets/data_tree): the
    extracts and the derived properties, the highlighted cells counted per
    row, the geometries an extract stands in for — and who draws each grid.

    `core` (app/core/context.Core) gives the shared services: the state,
    `ctx`, the tree, the active source, the render scheduler, the eyes, the
    displays, the views' colour tables, the selection of the 3D views and the
    app's events. The rest is named:

    - `derived_forget(path)`: a formula's values dropped (units/formulas);
    - `derived_values`: {formula path: (values, assoc, array name)}, the formulas drawn (units/formulas);
    - `live_view_ids()`: the ids of the 3D views alive (units/formulas);
    - `path_for_flat_index(flat)`: the assembly node a block belongs to (units/selection_state);
    - `pv_view_of(view_id)`: the ParaView view of a 3D view, or None (units/navigation, made after this unit);
    - `rep_path_of(path)`: the representation a node belongs to (engine/blocks.Blocks).
    """

    # a recipe changed: the formulas shown follow it
    watches = (("ui_derived_props", "_on_derived_rows"),)
    # per view: the highlighted cells by tree row, the session's rows, the
    # geometries an extract stands in for
    owned_keys = {"ui_sel_counts__": None, "ui_session_rows__": None, "replaced_paths__": None}

    def __init__(self, core, *, derived_forget, derived_values, live_view_ids, path_for_flat_index,
                 pv_view_of, rep_path_of):
        self.active_data_source = core.active_data_source
        self.scheduler = core.scheduler
        self.eyes = core.eyes
        self.displays = core.displays
        self.selection = core.selection
        self.view_resources = core.view_resources
        self.derived_forget = derived_forget
        self.derived_values = derived_values
        self.live_view_ids = live_view_ids
        self.path_for_flat_index = path_for_flat_index
        self.pv_view_of = pv_view_of
        self.rep_path_of = rep_path_of
        # view -> {"ex", "disp"}: its selection overlay
        self.overlays = {}
        super().__init__(core)
        self.occupancy = Occupancy(scene_of=self._scene_of, isolate_of=self._isolate_of,
                                   replaced=self._replaced_in, on_settled=self._settled)
        self.ctx.occupancy = self.occupancy

    def _scene_of(self, view_id):
        """The composite scene of a 3D view, or None."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    def _isolate_of(self, view_id, rep_path):
        """The isolate of a grid in a view, or None."""
        return (getattr(self.ctx, "grid_isolates", None) or {}).get((view_id, rep_path))

    # ---- the rows ---------------------------------------------------------------

    def row_of_rep(self, rep_path):
        """The tree row standing for a representation: its GridContainer
        (the grid's own row, above "geometry" / "properties") when it has
        one, else the representation itself."""
        node_id = self.tree.find_node_id(rep_path) if rep_path else None
        if node_id is None:
            return rep_path
        container_id = self.tree.find_parent_node_id_with_type(node_id, "GridContainer")
        return (self.tree.find_path(container_id) if container_id is not None else None) or rep_path

    def publish_cell_counts(self, view_id):
        """{tree row: highlighted cells} of this view: the rows that offer
        "+" (keep / remove the selection)."""
        counts = {}
        for flat, cells in (self.selection.cells.get(view_id) or {}).items():
            try:
                rep_path = self._rep_of_flat(flat)
            except Exception as exc:
                print(f"[fespp] selection counts ({view_id}):", exc, flush=True)
                rep_path = None
            if not rep_path:
                continue
            row = self.row_of_rep(rep_path)
            counts[row] = counts.get(row, 0) + len(cells)
        self.state[f"ui_sel_counts__{view_id}"] = counts
        self._sync_overlay(view_id)

    def _rep_of_flat(self, flat):
        """The representation a block of the composite belongs to, else its
        node."""
        path = self.path_for_flat_index(flat)
        return (self.rep_path_of(path) if path else None) or path

    def publish_session_rows(self, view_id):
        """The rows the session adds to this view's tree: its extracts, and
        the calculator's derived properties under their grid's
        "properties"."""
        extracts = self.selection.extracts.get(view_id, [])
        rows = [{"path": extract["path"], "parent": extract["row"], "title": extract["title"],
                 "kind": "extract", "type": "SelectionExtract",
                 "visible": extract["visible"], "info": extract["info"]} for extract in extracts]
        rows += self._formula_rows(view_id)
        self.state[f"ui_session_rows__{view_id}"] = rows
        # the geometries an extract shown stands in for: their eye shown closed
        replaced = replaced_rows(self.selection.extracts.get(view_id, []))
        if replaced != list(getattr(self.state, f"replaced_paths__{view_id}", None) or []):
            self.state[f"replaced_paths__{view_id}"] = replaced
        self.lifecycle.emit("session_rows", vid=view_id)

    def _formula_rows(self, view_id):
        """The rows of the calculator's derived properties, each under its
        grid's "properties" (else under the grid's row)."""
        rows = []
        for recipe in (getattr(self.state, "ui_derived_props", None) or []):
            if recipe.get("stale") or recipe.get("error"):
                continue
            rep_path = recipe.get("rep_path") or ""
            parent = rep_path.rsplit("/", 1)[0] if rep_path else ""
            parent_id = self.tree.find_node_id(parent) if parent else None
            if parent_id is None or (self.tree.find_type(parent_id) or "") != "PropertiesFolder":
                parent = self.row_of_rep(rep_path)
            rows.append({"path": recipe["path"], "parent": parent, "title": recipe.get("name") or "",
                         "kind": "derived", "type": "ContinuousProperty",
                         "visible": recipe["path"] in self.eyes.get(view_id),
                         "info": "ƒ = " + (recipe.get("expression") or "")
                                 + " — computed in this session, not in the file"})
        return rows

    def _on_derived_rows(self, **_changes):
        """A shown formula follows its recipe: computed again (its values
        are a snapshot), or its eye closes with the recipe."""
        alive = {recipe.get("path") for recipe in (getattr(self.state, "ui_derived_props", None) or [])
                 if not recipe.get("stale") and not recipe.get("error")}
        for path in list(self.derived_values):
            self.derived_forget(path)
        for view_id in self.live_view_ids():
            shown = self.eyes.get(view_id)
            kept = [path for path in shown if not derived_props.is_derived(path) or path in alive]
            if kept != shown:
                self.eyes.set(view_id, kept)
            elif any(derived_props.is_derived(path) for path in shown):
                self.eyes.apply(view_id)
            self.publish_session_rows(view_id)

    # ---- an extract in its grid's place ------------------------------------------------

    def extract_colour(self, extract):
        """The extract wears what its grid wears in that view: the same
        property and colour table, or its solid colour."""
        scene = self._scene_of(extract["vid"])
        entry = scene.block_state.get(extract["selector"]) if scene is not None else None
        display = extract["disp"]
        try:
            if entry is not None and entry.color_array:
                resources = self.view_resources.get(extract["vid"])
                lut = (resources.get_or_create_lut(entry.color_array) if resources is not None
                       else pvsimple.GetColorTransferFunction(entry.color_array))
                display.ColorArrayName = [entry.assoc or "CELLS", entry.color_array]
                display.LookupTable = lut
            else:
                display.ColorArrayName = ["POINTS", ""]
                if entry is not None and entry.solid_rgb:
                    display.DiffuseColor = list(entry.solid_rgb)
        except Exception as exc:
            print(f"[fespp] extract color ({extract['vid']}):", exc, flush=True)

    def extract_layout(self, view_id, selector, rep_path):
        """The grid gives its place to a visible extract of it; with none
        visible it is drawn again, by the composite or by its isolate."""
        scene = self._scene_of(view_id)
        if scene is None:
            return
        self.occupancy.settle(view_id, rep_path, selector)
        scene.resync_bars()
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def _replaced_in(self, view_id, selector):
        """A visible extract of the grid is drawn in its place in `view_id`
        (a formula only colours the grid: engine/derived_arrays)."""
        return any(extract["visible"] and extract["selector"] == selector
                   for extract in self.selection.extracts.get(view_id, []))

    def _settled(self, view_id, _rep_path):
        """Who draws the grid changed: the selected cells' highlight follows
        (the composite's own, or the overlay over an isolate) — D10 — and
        what reads what the view draws."""
        self._sync_overlay(view_id)
        self.lifecycle.emit("view_cuts", vid=view_id)

    def collection_flats(self, collection, path, subtree=False):
        """The flat composite indices of the datasets the assembly node
        `path` owns in the partitioned collection `collection`, in order —
        the numbering a selection's composite ids use (0 the collection,
        then each partitioned dataset followed by its partitions). Computed
        on the collection itself, the same way for the reader's output and
        for an extract of it."""
        assembly = collection.GetDataAssembly() if collection is not None else None
        node = assembly.GetFirstNodeByPath(path) if assembly is not None else -1
        if (node is None or node < 0) and assembly is not None and path.count("/") >= 2:
            # an extract's assembly keeps the hierarchy under another root
            # name ("assembly" where the reader says "data")
            node = assembly.GetFirstNodeByPath("/" + assembly.GetRootNodeName() + "/" + path.split("/", 2)[2])
        if node is None or node < 0:
            return []
        own = set(assembly.GetDataSetIndices(node, bool(subtree)))
        flats, flat = [], 1
        for index in range(collection.GetNumberOfPartitionedDataSets()):
            partitioned = collection.GetPartitionedDataSet(index)
            count = partitioned.GetNumberOfPartitions() if partitioned is not None else 0
            if index in own:
                flats += [flat + 1 + partition for partition in range(count)]
            flat += 1 + count
        return flats

    # ---- the selection's overlay over an isolate -----------------------------------------

    def _drop_overlay(self, view_id):
        """The view's selection overlay put away."""
        self.displays.remove(view_id, "selection_overlay")
        overlay = self.overlays.pop(view_id, None)
        if not overlay:
            return
        try:
            pv_view = self.pv_view_of(view_id)
            if pv_view is not None:
                pvsimple.Hide(overlay["ex"], pv_view)
            pvsimple.Delete(overlay["ex"])
        except Exception as exc:
            print(f"[fespp] selection overlay drop ({view_id}):", exc, flush=True)

    def _sync_overlay(self, view_id):
        """Draw (or redraw, or remove) this view's selection overlay: only
        for the selected cells whose grid the composite does not draw in
        this view; the composite's own highlight shows the others."""
        self._drop_overlay(view_id)
        cells = self.selection.cells.get(view_id) or {}
        scene = self._scene_of(view_id)
        pv_view = self.pv_view_of(view_id)
        if not cells or scene is None or pv_view is None or not scene.isolated:
            return
        ids = self._isolated_ids(view_id, cells, set(scene.isolated))
        if not ids:
            return
        try:
            self._draw_overlay(view_id, ids, pv_view)
            scene.resync_bars()
        except Exception as exc:
            print(f"[fespp] selection overlay ({view_id}):", exc, flush=True)
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def _isolated_ids(self, view_id, cells, isolated):
        """[flat, 0, cell, ...] of the selected `cells` whose grid an
        isolate draws."""
        ids = []
        for flat, held in cells.items():
            try:
                rep_path = self._rep_of_flat(flat)
            except Exception as exc:
                print(f"[fespp] selection overlay: block ({view_id}):", exc, flush=True)
                continue
            if rep_path in isolated:
                for cell in held:
                    ids += [flat, 0, int(cell)]
        return ids

    def _draw_overlay(self, view_id, ids, pv_view):
        """The cells `ids` outlined in the selection's pink in the view."""
        source = self.active_data_source.get_display_source()
        proxy = source if hasattr(source, "SMProxy") else servermanager._getPyProxy(source)
        id_source = servermanager.sources.CompositeDataIDSelectionSource(IDs=ids, FieldType="CELL")
        extracted = pvsimple.ExtractSelection(registrationName=f"selection_highlight__{view_id}",
                                              Input=proxy, Selection=id_source)
        display = pvsimple.Show(extracted, pv_view)
        display.Representation = "Wireframe"
        display.ColorArrayName = ["POINTS", ""]
        display.AmbientColor = list(OVERLAY_RGB)
        display.DiffuseColor = list(OVERLAY_RGB)
        display.LineWidth = 2.0
        display.Pickable = 0
        display.Scale = [1.0, 1.0, z_scale_of(self.state, view_id)]
        self.overlays[view_id] = {"ex": extracted, "disp": display}
        self.displays.add(view_id, "selection_overlay", "selection", display,
                          close=partial(self._drop_overlay, view_id))
