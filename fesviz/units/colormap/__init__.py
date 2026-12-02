"""The Colormap card of a 3D view: the colour table of the array the view's
tree has active, projected into `ui_colormap__<vid>` and the node lists of
its graph, and the card's edits applied back on that table — the vector
component, the range and its scale, the presets, the codes' colours and
opacities, the below / above / NaN colours, the hidden NaN cells, the colour
and opacity nodes; the data / custom / all time steps / all realizations
rescales go through `apply_range` (app/features/exact_colours).

The tables are the view's own (engine/view_resources: one colour table and
one opacity function per array and view), the global ones before the view
has its own. A table IS its proxies plus three memories this unit holds per
(view, array) — the alphas of the out-of-range colours, the node positions
before the exponential spacing, the preset chosen — saved with the
proxies' properties and written back raw (`session_view_tables`,
`session_restore_view_tables`), so the card and the image come back exactly:
a pinned range stays pinned (AutomaticRescaleRangeMode).

The card's table is the view's one colour bar too (engine/legends): the bar
follows the array the tree's active node names, and the card falls back on
the table holding the bar when that node names none.

What reads and writes a table, units/colormap/tables; what the card shows of
it, units/colormap/card."""
from paraview import simple as pvsimple

from fesviz.app.views import per_view_state
from fesviz.engine import categorical_palette
from fesviz.engine import node_facts
from fesviz.engine import property_values
from fesviz.engine import source_resolver
from fesviz.engine import stats_dispatch
from fesviz.engine.utils.naming import strip_realization_suffix
from fesviz.units.base import Unit
from fesviz.units.colormap import card
from fesviz.units.colormap.tables import (SESSION_LUT_PROPS, color_nodes, core_opacity_nodes, exp_remap,
                                          find_scalar_bar, hex_of, lut_range, node_positions, opacity_points,
                                          out_of_range_rgb, points_equal, preset_name, proxy_props, rgb_of,
                                          set_node_positions, write_proxy_props)


class Colormap(Unit):
    """The server side of the Colormap card of a 3D view (the widget
    `fesviz_colormap` and its graph, trame's colour / opacity editor, mounted
    by app/views/tools_config) and of the view's colour tables the session,
    the assistant and the other cards act on.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the reader, the sources, the view
    resources, the render scheduler, the app's events and the multi-view.
    The rest is named:

    - `codes_mask_sync(view_id, array=None)`: the cells of the codes at opacity 0 taken out of their grids (units/slicers);
    - `eye_driven_colors`: {view: {selector: eyed property path}}, what the eyes coloured (a dict of app/boot);
    - `hide_nan_grids(view_id, array)`: [(rep_path, selector, entry)] of the visible grids a cell array paints (units/slicers);
    - `hide_nan_set(view_id, rep_path, on, auto=False)`: one grid's NaN cells hidden or shown (units/slicers);
    - `is_property_path(path)`: whether a node carries values (app/features/stepped_read);
    - `property_label(array_path)`: the name a property is shown by, its component said (app/features/node_helpers);
    - `push_array_label(view_id)`: the view's "Colored by" said again (app/features/node_helpers);
    - `real_idx_for(view_id, path)`: the realization a view shows of a property (app/boot);
    - `refresh_compare()`: the Statistics view read again (app/features/compare);
    - `refresh_crossplot(panel_id)`: a cross-plot drawn again (app/features/crossplot_charts);
    - `refresh_welllog()`: the log views' payloads built again (units/welllog);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `set_tool_target(view_id, tool, text)`: what a card of the view says it acts on (app/features/node_helpers).
    """

    # what the card, the session, the assistant and the Time & Realizations card call
    controllers = ("set_vector_component", "cmap_component", "cmap_category_color", "cmap_category_opacity",
                   "cmap_preset", "cmap_range", "cmap_scale", "cmap_below", "cmap_above", "cmap_nan",
                   "cmap_hide_nan", "cmap_bar", "session_view_tables", "session_restore_view_tables",
                   "session_hide_nan")
    events = (("view_closed", "_forget_colormaps_of"),)
    # per view: the card's state, the colour and opacity nodes of its graph
    # (edited by the client too, read back by `apply_cmap_nodes`), and the
    # titles the view's cards take from its active node
    owned_keys = {"ui_colormap__": None, "ui_cmap_colors__": None, "ui_cmap_opacities__": None,
                  "ui_tool_title__": None}

    def __init__(self, core, *, codes_mask_sync, eye_driven_colors, hide_nan_grids, hide_nan_set, is_property_path,
                 property_label, push_array_label, real_idx_for, refresh_compare, refresh_crossplot,
                 refresh_welllog, rep_path_of, set_tool_target):
        self.active_data_source = core.active_data_source
        self.source_registry = core.source_registry
        self.view_resources = core.view_resources
        self.scheduler = core.scheduler
        self.codes_mask_sync = codes_mask_sync
        self.eye_driven_colors = eye_driven_colors
        self.hide_nan_grids = hide_nan_grids
        self.hide_nan_set = hide_nan_set
        self.is_property_path = is_property_path
        self.property_label = property_label
        self.push_array_label = push_array_label
        self.real_idx_for = real_idx_for
        self.refresh_compare = refresh_compare
        self.refresh_crossplot = refresh_crossplot
        self.refresh_welllog = refresh_welllog
        self.rep_path_of = rep_path_of
        self.set_tool_target = set_tool_target
        # (view, array) -> {"below", "above"}: the out-of-range opacities,
        # boundary points of the opacity function (`_apply_opacity`)
        self.edges = {}
        # (view, array) -> the colour nodes' positions before the
        # exponential spacing, restored when leaving it
        self.exp_spacing = {}
        # the preset chosen per (view, array): a ramp for a continuous property,
        # a qualitative palette for one painted by code (the palette's default,
        # Brewer Set1, until the reader picks another). One memory for both, so
        # the card names the preset of THE array it edits, and a session keeps it
        self.presets = {}
        # (view, array) -> True: the tables a session wrote back
        self.restored = {}
        # view -> the array the card was last projected for ("" = none): the
        # Legends card's flush projects it again when the table it falls back
        # to moved (`push_if_moved`)
        self.pushed = {}
        super().__init__(core)
        # what other features read and write of the tables (app/features/time_depth_pins, units/log_tracks)
        self.ctx.colormap_presets = self.presets
        self.ctx.colormap_restored = self.restored
        self.ctx.colormap_push = self.push_colormap_state

    # ---- the table the card edits ---------------------------------------------------

    def _scene_of(self, view_id):
        """The view's scene (engine/blockscope), None before it exists."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    def _active_target(self, view_id):
        """(name, assoc, node_path, scene) the tree's active node names: the
        DISPLAYED tab's active node when it is an array node, else the
        array currently colouring the active rep. None = the node names no
        array."""
        path = getattr(self.state, f"active_path__{view_id}", None) or ""
        if node_facts.is_derived(path):
            # a formula is no array of its grid's block: its table is the
            # view's bar while it is shown (`target` falls back to it),
            # never the array the hidden grid was coloured with
            return None
        rep_path = self.rep_path_of(path) if path else ""
        scene = self._scene_of(view_id)
        if not rep_path or scene is None:
            return None
        entry = scene.block_state.get(rep_path)
        name, assoc = "", "CELLS"
        if path != rep_path:
            try:
                realization = self.real_idx_for(view_id, path)
                found_assoc, found_name, _source = source_resolver.resolve_array_for_path(
                    self.source_registry, self.tree, rep_path, path, realization_idx=realization)
                if found_name:
                    name, assoc = found_name, found_assoc or "CELLS"
            except Exception:
                pass
        if not name and entry is not None and entry.color_array:
            name, assoc = entry.color_array, entry.assoc or "CELLS"
        if not name:
            return None
        return name, assoc, path, scene

    def target(self, view_id):
        """(name, assoc, node_path, scene) the card edits: the array the
        tree's active node names (`_active_target`), else the table holding
        the view's one colour bar (engine/legends) — so the card and the bar
        never name two tables, and a view coloured through an eye opened
        without a click still has a table to edit. None = nothing colours
        the view either."""
        found = self._active_target(view_id)
        return found if found is not None else self._bar_table_target(view_id)

    def table_path(self, view_id, table):
        """The tree node a table of the view stands for: the property whose
        eye paints its first block (a log channel is its own block)."""
        eyed = self.eye_driven_colors.get(view_id) or {}
        selectors = list(table.get("selectors") or ())
        for selector in selectors:
            if eyed.get(selector):
                return eyed[selector]
        return next((selector for selector in selectors if self.is_property_path(selector)), "")

    def _bar_table_target(self, view_id):
        """`target` for the table holding the view's bar."""
        scene = self._scene_of(view_id)
        table = scene.bar_table() if scene is not None else None
        if table is None:
            return None
        selectors = list(table.get("selectors") or ())
        entry = scene.block_state.get(selectors[0]) if selectors else None
        name = (entry.color_array if entry is not None else "") or table["arrays"][0]
        assoc = (entry.assoc if entry is not None else "") or "CELLS"
        return name, assoc, self.table_path(view_id, table), scene

    def _sync_bar_focus(self, view_id):
        """The view's one colour bar follows the array the tree's active
        node names (engine/legends); the scene marks the view dirty when the
        bar moved, the caller's flush draws it."""
        scene = self._scene_of(view_id)
        if scene is None:
            return
        found = self._active_target(view_id)
        try:
            scene.set_bar_target(found[0] if found is not None else "")
        except Exception as exc:
            print(f"[fespp] bar focus error ({view_id}):", exc, flush=True)

    def _painted_entry(self, scene, path, name):
        """The block entry painted by `name` the card's node stands for: the
        node's own block first — a log channel IS its block, its frame owns
        none — then its representation's."""
        if scene is None or not path:
            return None
        rep_path = self.rep_path_of(path) or ""
        for selector in (path, rep_path):
            if not selector:
                continue
            entry = scene.block_state.get(selector)
            if entry is not None and entry.color_array == name:
                return entry
        return None

    def tables_of(self, view_id, name):
        """(lut, pwf) of the array `name` in the view, resolved as
        PdcScene._scoped_lut does: the view's scoped colour table and
        opacity function, else the global ones (a single view, early boot);
        (None, None) when ParaView gives none."""
        resources = self.view_resources.get(view_id)
        if resources is not None:
            lut = resources.get_or_create_lut(name)
            if lut is not None:
                return lut, resources.get_or_create_pwf(name)
        try:
            return pvsimple.GetColorTransferFunction(name), pvsimple.GetOpacityTransferFunction(name)
        except Exception:
            return None, None

    def _edited(self, view_id):
        """(name, lut, pwf) of the table the card edits in the view; None
        when nothing colours the view or ParaView gives no table."""
        found = self.target(view_id)
        if found is None:
            return None
        lut, pwf = self.tables_of(view_id, found[0])
        return None if lut is None else (found[0], lut, pwf)

    def _array_info(self, name, assoc):
        """The array's data information: off the reader (its own arrays,
        current after every read), else off the derived-arrays filter (a
        computed array, current once put)."""
        try:
            for source in (self.active_data_source.get_source(), self.active_data_source.get_display_source()):
                information = source.GetDataInformation()
                arrays = (information.GetPointDataInformation() if assoc == "POINTS"
                          else information.GetCellDataInformation())
                found = arrays.GetArrayInformation(name)
                if found is not None:
                    return found
        except Exception:
            return None
        return None

    def data_range(self, name, assoc, component=-1):
        """(low, high) of the array's values, None when unknown. `component`
        -1 is the magnitude (VTK's convention), which for a scalar is the
        value itself; a vector property asks for its chosen component."""
        try:
            information = self._array_info(name, assoc)
            if information is not None:
                values = information.GetComponentRange(component)
                if values is not None and values[0] <= values[1]:
                    return float(values[0]), float(values[1])
        except Exception:
            pass
        return None

    def _components(self, name, assoc):
        """How many values per element the array carries (1 = a scalar)."""
        try:
            information = self._array_info(name, assoc)
            return int(information.GetNumberOfComponents()) if information is not None else 1
        except Exception:
            return 1

    def array_path(self, view_id, path):
        """The ARRAY the card edits for the node `path`: the node when it
        carries values, else what colours its representation — the key of
        the component map. A grid's container node differs from its rep
        path too, and is no array: the card would then be titled by the
        grid it does not edit."""
        rep_path = self.rep_path_of(path) if path else ""
        if path and self.is_property_path(path):
            return path
        # a rep node: the array its EYE colours it with, from the live
        # per-view memory (ui_active_array_by_rep_by_view stays empty in
        # this app; keyed on the rep path, the component choice would not
        # be the one the analysis panels read)
        try:
            eyed = (self.eye_driven_colors.get(view_id) or {}).get(rep_path)
            if eyed:
                return eyed
        except Exception:
            pass
        by_view = getattr(self.state, "ui_active_array_by_rep_by_view", None) or {}
        return ((by_view.get(view_id) or {}).get(rep_path)) or path

    def _edges_of(self, view_id, name):
        """The out-of-range opacities {"below", "above"} of the array's
        table in the view; full until edited."""
        return self.edges.setdefault((view_id, name), {"below": 1.0, "above": 1.0})

    def _apply_opacity(self, view_id, name, lut, pwf, curve):
        """The opacity function = the below boundary + the user's `curve`
        ([[x, opacity], ...]) + the above boundary; the opacity mapping ON
        only when something is translucent (VTK ignores NanOpacity while it
        is on)."""
        if lut is None or pwf is None:
            return
        edges = self._edges_of(view_id, name)
        pwf.Points = opacity_points(lut_range(lut), edges, curve)
        translucent = (edges["below"] < 0.999 or edges["above"] < 0.999
                       or any(float(opacity) < 0.999 for _position, opacity in curve))
        # a property painted by code: its indexed table ignores the opacity
        # function and reads one opacity per code (IndexedOpacities, the
        # card's code sliders) — the mapping follows those; a range or an
        # edge edit never rewrites them (the graph does: apply_cmap_nodes)
        if categorical_palette.is_indexed(lut):
            translucent = any(code["opacity"] < 0.999 for code in categorical_palette.read(lut))
        lut.EnableOpacityMapping = 1 if translucent else 0

    def _forget_colormaps_of(self, vid):
        """A closed view's colour-map memories go with it — out-of-range
        edges, exponential spacing, presets by array (02-carte M6)."""
        for memo in (self.edges, self.exp_spacing, self.presets, self.restored):
            for key in [key for key in memo if isinstance(key, tuple) and key and key[0] == vid]:
                memo.pop(key, None)
        self.pushed.pop(vid, None)

    # ---- what the card shows --------------------------------------------------------

    def push_colormap_state(self, view_id, note=""):
        """The card's state and its graph's nodes, projected from the table
        it edits (`target`); the card emptied when nothing colours the
        view. `note` is what the last action has to say (a range that could
        not be applied, a preset this ParaView lacks); the next push clears
        it."""
        geometry = self._publish_look(view_id)
        # first: the view's one bar follows the card (engine/legends), and
        # the card's fallback target is the table holding that bar
        self._sync_bar_focus(view_id)
        found = self.target(view_id)
        self.pushed[view_id] = found[0] if found is not None else ""
        card_key = f"ui_colormap__{view_id}"
        if found is None:
            if getattr(self.state, card_key, None):
                self.state[card_key] = {}
            self.set_tool_target(view_id, "colormap", geometry)
            return
        lut, pwf = self.tables_of(view_id, found[0])
        if lut is None:
            self.state[card_key] = {}
            self.set_tool_target(view_id, "colormap", geometry)
            return
        self._project(view_id, found, (lut, pwf), geometry, note)

    def push_if_moved(self, view_id):
        """The card projected again when the table it falls back to is no
        longer the one it was last projected for (a load pruned the old
        one, an eye opened without a click)."""
        found = self.target(view_id)
        if (found[0] if found is not None else "") != self.pushed.get(view_id, ""):
            self.push_colormap_state(view_id)

    def done(self, view_id, note=""):
        """An edit done: the card projected again, `note` said on it, the
        view drawn."""
        self.push_colormap_state(view_id, note=note)
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def _publish_look(self, view_id):
        """The active object's own colour and opacity, at the top of the
        card (app/features/object_look): an eye opened changes what paints
        it. On a geometry node the card shows the object's colour and is
        titled so: returns that geometry's label, "" on any other node."""
        look = getattr(self.ctx, "object_look_publish", None)
        if look is not None:
            look(view_id)
        seen = getattr(self.state, f"ui_object_look__{view_id}", None) or {}
        geometry = seen.get("label", "") if seen.get("node") == "geometry" else ""
        titles = {"colormap": "Color"} if geometry else {}
        if (getattr(self.state, f"ui_tool_title__{view_id}", None) or {}) != titles:
            self.state[f"ui_tool_title__{view_id}"] = titles
        return geometry

    def _project(self, view_id, found, tables, geometry, note):
        """The card's state for the table `tables` ((lut, pwf)) of `found`
        ((name, assoc, node_path, scene)): named after the property it edits,
        after `geometry` on a geometry node."""
        name, assoc, path, scene = found
        lut = tables[0]
        low, high = lut_range(lut)
        count = self._components(name, assoc)
        array_path = self.array_path(view_id, path)
        chosen = property_values.component_choice(self.state, array_path)
        entry = self._painted_entry(scene, path, name)
        label = self._card_label(array_path, entry, name)
        self.set_tool_target(view_id, "colormap", geometry or label)
        # a property painted by code: the card lists the codes, their
        # names and their colours instead of a ramp and a range
        categories = categorical_palette.read(lut) if entry is not None and entry.categories else []
        codes_note = entry.categories_note if entry is not None else ""
        data_range = self.data_range(name, assoc, -1 if chosen is None else chosen) or (low, high)
        is_ts, is_mr = self._series_flags(name, path)
        graph = self._publish_graph(view_id, name, tables, data_range)
        look = self._table_look(view_id, name, lut, scene, categories)
        self.state[f"ui_colormap__{view_id}"] = {
            "array": name,
            "label": label,
            "preset": look["preset"],
            # one colour per code, the reader's edits included; and why a
            # discrete property is nevertheless painted with a ramp
            "categorical": bool(categories),
            "categories": categories,
            "categories_note": codes_note,
            "min": low, "max": high, "data_min": data_range[0], "data_max": data_range[1],
            "graph_min": graph["low"], "graph_max": graph["high"],
            "log": look["log"], "scale": look["scale"],
            "below": hex_of(graph["below"]), "below_alpha": graph["edges"]["below"],
            "above": hex_of(graph["above"]), "above_alpha": graph["edges"]["above"],
            "nan": hex_of(getattr(lut, "NanColor", None) or [1, 0, 0]),
            "nan_opacity": look["nan_opacity"],
            # "Hide NaN cells": on, checked by the opacity, possible (else why)
            **self._hide_nan_shown(view_id, name, assoc),
            "bar": look["bar"],
            "is_ts": bool(is_ts), "is_mr": bool(is_mr),
            # a vector property: how many values per element, and which one
            # the session reads (the magnitude when none is chosen)
            "components": count,
            "component": "magnitude" if chosen is None else chosen,
            "note": note or "",
        }

    def _card_label(self, array_path, entry, name):
        """The card names the PROPERTY it edits the way the colour bar does:
        the property node's display name, else the bar's own title (the
        block entry's label), else the VTK name — never the grid node the
        reader clicked, which the card does not edit."""
        return ((self.property_label(array_path) if self.is_property_path(array_path) else "")
                or (entry.label if entry is not None else "") or name)

    def _series_flags(self, name, path):
        """(is_ts, is_mr) of the array `name` the node `path` stands for."""
        node_id = self.tree.find_node_id(path) if path else None
        kind = (self.tree.find_type(node_id) or "") if node_id is not None else ""
        try:
            steps = len(list(pvsimple.GetTimeKeeper().TimestepValues or []))
        except Exception:
            steps = 0
        return card.series_flags(kind, name, steps)

    def _publish_graph(self, view_id, name, tables, data_range):
        """The graph's colour and opacity nodes published: the table's own
        over its range, flat bands out to the DATA range, the graph's axis
        (card.graph_nodes). Returns the graph's ends, the effective
        out-of-range colours and the table's out-of-range opacities."""
        lut, pwf = tables
        table_range = lut_range(lut)
        colors = color_nodes(list(lut.RGBPoints or []))
        below, above = out_of_range_rgb(lut, colors)
        edges = self._edges_of(view_id, name)
        colors, opacities, graph_low, graph_high = card.graph_nodes(
            colors, core_opacity_nodes(pwf, *table_range), table_range, data_range,
            (below, edges["below"]), (above, edges["above"]))
        self.state[f"ui_cmap_colors__{view_id}"] = colors
        self.state[f"ui_cmap_opacities__{view_id}"] = opacities
        return {"low": graph_low, "high": graph_high, "below": below, "above": above, "edges": edges}

    def _table_look(self, view_id, name, lut, scene, categories):
        """How the table paints: its scale, its bar on, its NaN opacity and
        its preset — the preset said for the assistant too (its undo puts
        it back)."""
        is_log = bool(int(getattr(lut, "UseLogScale", 0) or 0))
        scale = "log" if is_log else ("exp" if (view_id, name) in self.exp_spacing else "linear")
        # the box says whether THIS table's bar is on — the reader's choice,
        # read from the scene: the bar widget itself may not exist yet, or
        # show another table (one bar per view, engine/legends)
        bar = scene.bar_visible(name) if scene is not None else True
        try:
            nan_opacity = float(getattr(lut, "NanOpacity", 1.0))
        except Exception:
            nan_opacity = 1.0
        preset = self.presets.get((view_id, name), categorical_palette.DEFAULT_PRESET if categories else "")
        presets_by_view = dict(self.state.ui_active_colormap_by_view or {})
        if presets_by_view.get(view_id) != preset:
            presets_by_view[view_id] = preset
            self.state.ui_active_colormap_by_view = presets_by_view
        return {"log": is_log, "scale": scale, "bar": bar, "nan_opacity": nan_opacity, "preset": preset}

    def _hide_nan_shown(self, view_id, name, assoc):
        """What the card shows of "Hide NaN cells" for its array: checked
        when a grid painted by it has the mask on, "auto" when the opacity
        did it everywhere, disabled with the reason where the mask cannot
        act, and how many cells it hides."""
        scene = self._scene_of(view_id)
        if scene is not None and type(scene).__name__ == "GlobeScene":
            return card.hide_nan_box(why="Not available in a Globe view")
        logs = self._drawn_log(view_id, name)
        if logs is not None:
            # a log drawn as a graph: its stretches without a value
            return card.hide_nan_box(on=logs[1](view_id, name), ok=True)
        if (assoc or "CELLS") != "CELLS":
            return card.hide_nan_box(why="Only a cell property can hide cells: this one is on the nodes")
        flagged = self._hide_nan_flagged(view_id, name)
        if not flagged and not self.hide_nan_grids(view_id, name):
            return card.hide_nan_box(why="No visible grid is painted by this property")
        isolates = self.ctx.grid_isolates
        hidden = [isolates[(view_id, rep_path)].hide_nan_hidden for rep_path in flagged
                  if (view_id, rep_path) in isolates]
        hidden = [cells for cells in hidden if cells is not None]
        return {
            "hide_nan": bool(flagged),
            "hide_nan_auto": bool(flagged) and all(self._nan_flag(view_id, rep_path).get("auto")
                                                   for rep_path in flagged),
            "hide_nan_ok": True, "hide_nan_why": "",
            "hide_nan_hidden": sum(hidden) if hidden else None,
        }

    def _drawn_log(self, view_id, name):
        """The hooks of "Hide NaN cells" on a log drawn as a graph — (drawn,
        hidden, hide) of units/log_tracks — when `name` is such a log's
        array in the view; else None."""
        logs = getattr(self.ctx, "log_nan", None)
        return logs if logs is not None and logs[0](view_id, name) else None

    def _nan_flag(self, view_id, rep_path):
        """The NaN mask's flag of a grid in the view, {"on", "auto"}
        (units/slicers); {} while the mask is off."""
        return self.ctx.grid_hide_nan.get((view_id, rep_path)) or {}

    def _hide_nan_flagged(self, view_id, array, auto_only=False):
        """The grids of this view whose NaN mask is on and painted by
        `array` (realization suffix aside) — visible or not; with
        `auto_only`, those the NaN opacity checked alone."""
        scene = self._scene_of(view_id)
        wanted = strip_realization_suffix(array or "")
        flagged = []
        for (flag_view, rep_path), flag in list(self.ctx.grid_hide_nan.items()):
            if flag_view != view_id or not flag.get("on") or (auto_only and not flag.get("auto")):
                continue
            entry = scene.block_state.get(rep_path) if scene is not None else None
            if entry is not None and strip_realization_suffix(entry.color_array or "") == wanted:
                flagged.append(rep_path)
        return flagged

    # ---- the vector component ----------------------------------------------------------

    def set_vector_component(self, array_path, value, name=None, assoc="CELLS"):
        """One choice per vector property, session-wide: the colour, the
        statistics, every plot and the synthetic logs all read the same
        component — or the magnitude, the default. The LUT is per array
        name, so every view colouring by the array follows at once."""
        choice = card.component_of(value)
        chosen = dict(getattr(self.state, "ui_vector_component", None) or {})
        if choice is None:
            chosen.pop(array_path, None)
        else:
            chosen[array_path] = choice
        self.state.ui_vector_component = chosen
        if not name:
            _title, _kind, name = stats_dispatch._resolve_vtk_name(self.tree, array_path)
        # The count comes from the live array, the same source the card's
        # Component row spells its X / Y / Z from — published so every
        # label names the component the way the reader chose it. The
        # assembly says nothing about the components of a time series or of
        # a multi-realization property.
        self._publish_count(array_path, self._components(name, assoc) if name else 1)
        multi_view = self.multi_view()
        view_ids = list(multi_view.view_ids()) if multi_view is not None else []
        if name:
            self._tables_follow(view_ids, name, assoc, choice)
            self._bars_follow(multi_view, view_ids, name, array_path)
        for view_id in view_ids:
            self.push_colormap_state(view_id)
            self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()
        # every analysis panel reads through the same seam: recompute
        self.refresh_compare()
        for panel_id in list(getattr(self.state, "ui_crossplot_panels", None) or ()):
            self.refresh_crossplot(panel_id)
        self.refresh_welllog()

    def _publish_count(self, array_path, count):
        """How many components the vector property `array_path` has, said
        once known (a scalar says nothing)."""
        if count > 1:
            counts = dict(getattr(self.state, "ui_vector_component_count", None) or {})
            if counts.get(array_path) != count:
                counts[array_path] = count
                self.state.ui_vector_component_count = counts

    def _tables_follow(self, view_ids, name, assoc, choice):
        """Every table of the array shows the component `choice` (None: the
        magnitude). Every view colours through its OWN scoped table (seeded
        once from the global one): set on the global table alone, the 3D
        colouring would stay on the magnitude while every panel reported
        the component."""
        luts = []
        for view_id in view_ids:
            lut = self.tables_of(view_id, name)[0]
            if lut is not None and all(lut is not other for other in luts):
                luts.append(lut)
        try:
            shared = pvsimple.GetColorTransferFunction(name)
            if all(shared is not other for other in luts):
                luts.append(shared)
        except Exception:
            pass
        data_range = self.data_range(name, assoc, -1 if choice is None else choice)
        for lut in luts:
            try:
                lut.VectorMode = "Magnitude" if choice is None else "Component"
                lut.VectorComponent = 0 if choice is None else choice
                # the range follows the component, unless the user pinned it
                if ("Never" not in str(getattr(lut, "AutomaticRescaleRangeMode", ""))
                        and data_range is not None and data_range[1] > data_range[0]):
                    lut.RescaleTransferFunction(data_range[0], data_range[1])
            except Exception as exc:
                print("[fespp] vector component error:", exc, flush=True)

    def _bars_follow(self, multi_view, view_ids, name, array_path):
        """Every colour bar of the array says the component it now shows."""
        label = self.property_label(array_path) or name
        for view_id in view_ids:
            scene = self._scene_of(view_id)
            if scene is not None:
                scene.relabel(name, label)
                self.push_array_label(view_id)
                continue
            pv_view = multi_view.get_pv_view(view_id) if multi_view is not None else None
            bar = find_scalar_bar(self.tables_of(view_id, name)[0], pv_view)
            if bar is not None:
                bar.Title = label

    def cmap_component(self, value, view_id):
        """The card's Component row: the component of the array it edits."""
        found = self.target(view_id)
        if found is None:
            return
        name, assoc, path, _scene = found
        self.set_vector_component(self.array_path(view_id, path), value, name=name, assoc=assoc)

    # ---- the range, the scale, the presets ------------------------------------------------

    def apply_range(self, view_id, low, high, pin=True, note=""):
        """The card's table rescaled to [low, high], its opacity curve
        carried along: pinned (`pin`, no automatic rescale snaps it back to
        the data) or growing with it; `note` said on the card."""
        edited = self._edited(view_id)
        if edited is None:
            return
        name, lut, pwf = edited
        low, high = float(low), float(high)
        if not high > low:
            high = low + 1e-6
        if int(getattr(lut, "UseLogScale", 0) or 0) and low <= 0:
            low = max(high * 1e-4, 1e-12)
        # Capture the user's opacity curve on the OLD range first — the
        # boundary points sit outside it and must not be squeezed in.
        old_low, old_high = lut_range(lut)
        curve = core_opacity_nodes(pwf, old_low, old_high)
        try:
            lut.RescaleTransferFunction(low, high)
            # 'Never' = pinned: the auto-rescale sites (eye toggles,
            # reconcile's rescale) must not snap it back to the data.
            lut.AutomaticRescaleRangeMode = "Never" if pin else "Grow and update on 'Apply'"
        except Exception as exc:
            print(f"[fespp] cmap range error ({view_id}):", exc, flush=True)
            return
        try:
            old_span = (old_high - old_low) or 1.0
            self._apply_opacity(view_id, name, lut, pwf,
                                [[low + (position - old_low) / old_span * (high - low), opacity]
                                 for position, opacity in curve])
        except Exception:
            pass
        self.done(view_id, note=note)

    def cmap_range(self, bounds, view_id):
        """The card's range, [min, max], pinned."""
        try:
            low, high = float(bounds[0]), float(bounds[1])
        except (TypeError, ValueError, IndexError):
            self.push_colormap_state(view_id, note=f"range not applied: {bounds!r} is not two numbers")
            return
        self.apply_range(view_id, low, high, pin=True)

    def cmap_scale(self, mode, view_id):
        """The card's scale: 'linear', 'log' (ParaView's UseLogScale) or
        'exp' (the colour nodes re-spaced, tables.exp_remap)."""
        edited = self._edited(view_id)
        if edited is None:
            return
        name, lut, _pwf = edited
        key = (view_id, name)
        is_log = int(getattr(lut, "UseLogScale", 0) or 0) == 1
        try:
            if key in self.exp_spacing and mode != "exp":
                positions = self.exp_spacing.pop(key)
                if len(positions) == len(node_positions(lut)):
                    set_node_positions(lut, positions)
            if mode == "log":
                if not is_log:
                    low, high = lut_range(lut)
                    if low <= 0:
                        lut.RescaleTransferFunction(max(high * 1e-4, 1e-12), high)
                    lut.UseLogScale = 1
                    lut.MapControlPointsToLogSpace()
            else:
                if is_log:
                    lut.MapControlPointsToLinearSpace()
                    lut.UseLogScale = 0
                if mode == "exp" and key not in self.exp_spacing:
                    self.exp_spacing[key] = exp_remap(lut)
        except Exception as exc:
            print(f"[fespp] cmap scale error ({view_id}):", exc, flush=True)
        self.done(view_id)

    def cmap_preset(self, preset, view_id):
        """A preset on the card's table, by the name ParaView knows it by:
        new colours for the codes of a property painted by code (the codes
        and their names stay), else ParaView's table over the same range."""
        found = self.target(view_id)
        if found is None or not preset:
            return
        chosen = preset_name(str(preset), list(getattr(self.state, "ui_colormap_presets", None) or []))
        if not chosen:
            self.push_colormap_state(view_id, note=f"no color table named {preset!r} in this ParaView")
            return
        lut = self.tables_of(view_id, found[0])[0]
        if lut is None:
            return
        coded = card.coded_entry(found[3], found[0])
        if coded is not None:
            note = categorical_palette.recolor(lut, coded.categories, chosen)
            self.presets[(view_id, found[0])] = chosen
            self.done(view_id, note=note)
            return
        low, high = lut_range(lut)
        try:
            lut.ApplyPreset(chosen, True)
            if high > low:
                lut.RescaleTransferFunction(low, high)  # keep the range
            self.exp_spacing.pop((view_id, found[0]), None)  # fresh node positions
        except Exception as exc:
            print(f"[fespp] cmap preset error ({view_id}):", exc, flush=True)
            return
        self.presets[(view_id, found[0])] = chosen
        self.done(view_id)

    # ---- the codes, the out-of-range and NaN colours -------------------------------------

    def cmap_category_color(self, payload, view_id):
        """One code's colour from the card's picker: [code, '#rrggbb']."""
        found = self.target(view_id)
        if found is None:
            return
        try:
            code, hex_color = float(payload[0]), str(payload[1])
        except (TypeError, ValueError, IndexError):
            return
        lut = self.tables_of(view_id, found[0])[0]
        if lut is None or not categorical_palette.set_code_color(lut, code, hex_color):
            self._code_not_painted(view_id, payload)
            return
        self.done(view_id)

    def cmap_category_opacity(self, payload, view_id):
        """One code's opacity from the card's slider: [code, alpha]; a code
        of None sets every code (the card's "Opacity" row)."""
        found = self.target(view_id)
        if found is None:
            return
        try:
            code = None if payload[0] is None else float(payload[0])
            alpha = float(payload[1])
        except (TypeError, ValueError, IndexError):
            print(f"[fespp] code opacity ({view_id}): unreadable {payload!r}", flush=True)
            return
        lut = self.tables_of(view_id, found[0])[0]
        if lut is None or categorical_palette.set_code_opacity(lut, code, alpha) is None:
            self._code_not_painted(view_id, payload)
            return
        # a code at 0 takes its cells out, so their neighbours' faces show
        # (a see-through hole otherwise); back above 0, they return
        try:
            self.codes_mask_sync(view_id, found[0])
        except Exception as exc:
            print(f"[fespp] codes at opacity 0 ({view_id}):", exc, flush=True)
        self.done(view_id)

    def _code_not_painted(self, view_id, payload):
        """The card says the code `payload` names is not painted here."""
        self.push_colormap_state(view_id, note=f"code {payload[0]} is not painted here")

    def cmap_below(self, payload, view_id):
        """The colour and opacity below the range: ['#rrggbb', alpha]."""
        self._set_side(view_id, "below", payload)

    def cmap_above(self, payload, view_id):
        """The colour and opacity above the range: ['#rrggbb', alpha]."""
        self._set_side(view_id, "above", payload)

    def _set_side(self, view_id, which, payload):
        """An out-of-range colour, `which` "below" or "above": the colour
        goes on the table (always enabled: the default IS the clamp
        colour), the alpha as a boundary point of the opacity function (the
        below / above alpha byte)."""
        edited = self._edited(view_id)
        if edited is None:
            return
        name, lut, pwf = edited
        try:
            hex_color = payload[0] if len(payload) > 0 else ""
            alpha = float(payload[1]) if len(payload) > 1 else 1.0
        except (TypeError, ValueError, IndexError):
            return
        color_prop, use_prop = (("BelowRangeColor", "UseBelowRangeColor") if which == "below"
                                else ("AboveRangeColor", "UseAboveRangeColor"))
        try:
            if hex_color:
                setattr(lut, color_prop, rgb_of(hex_color))
                setattr(lut, use_prop, 1)
            self._edges_of(view_id, name)[which] = max(0.0, min(1.0, alpha))
            low, high = lut_range(lut)
            self._apply_opacity(view_id, name, lut, pwf, core_opacity_nodes(pwf, low, high))
        except Exception as exc:
            print(f"[fespp] cmap {which} error ({view_id}):", exc, flush=True)
        self.done(view_id)

    def cmap_nan(self, payload, view_id):
        """The NaN colour and opacity: ['#rrggbb', alpha]."""
        edited = self._edited(view_id)
        if edited is None:
            return
        name, lut, _pwf = edited
        previous = None
        try:
            previous = float(lut.NanOpacity)
            lut.NanColor = rgb_of(payload[0])
            lut.NanOpacity = float(payload[1])
        except Exception as exc:
            print(f"[fespp] cmap nan error ({view_id}):", exc, flush=True)
        try:
            self._nan_mask_follows(view_id, name, previous, float(payload[1]))
        except Exception as exc:
            print(f"[fespp] cmap nan: hide NaN cells follow-up ({view_id}):", exc, flush=True)
        self.done(view_id)

    def _nan_mask_follows(self, view_id, name, previous, alpha):
        """"Hide NaN cells" checks itself when the NaN opacity CROSSES from
        `previous` to 0 (`alpha`) — a transparent NaN cell is a see-through
        hole, the user wants the faces behind it — and unchecks itself when
        the opacity comes back above 0, only where it was the opacity that
        checked it. A colour change at opacity 0 crosses nothing: a
        hand-made uncheck stays."""
        if previous is not None and previous > 0 and alpha <= 0:
            for rep_path, _selector, _entry in self.hide_nan_grids(view_id, name):
                if not self._nan_flag(view_id, rep_path).get("on"):
                    self.hide_nan_set(view_id, rep_path, True, auto=True)
        elif alpha > 0:
            for rep_path in self._hide_nan_flagged(view_id, name, auto_only=True):
                self.hide_nan_set(view_id, rep_path, False)

    def cmap_hide_nan(self, on, view_id):
        """"Hide NaN cells" on every grid of this view painted by the card's
        array: the NaN opacity is that array's (one table per view and
        array), so is the box. A hand on it clears "auto" — the choice wins
        over the opacity."""
        found = self.target(view_id)
        if found is None:
            return
        name = found[0]
        logs = self._drawn_log(view_id, name)
        if logs is not None:
            logs[2](view_id, name, bool(on))
            self.done(view_id)
            return
        try:
            if on:
                grids = [rep_path for rep_path, _selector, _entry in self.hide_nan_grids(view_id, name)]
                if not grids:
                    print(f"[fespp] hide NaN cells ({view_id}): no visible grid is"
                          f" painted by {name!r} as a cell property", flush=True)
            else:
                grids = self._hide_nan_flagged(view_id, name)
            for rep_path in grids:
                self.hide_nan_set(view_id, rep_path, bool(on), auto=False)
                # the hand on the box wins over the default (slicers._hide_nan_defaults)
                (self.ctx.grid_nan_shown.discard if on else self.ctx.grid_nan_shown.add)((view_id, rep_path))
        except Exception as exc:
            print(f"[fespp] cmap hide nan error ({view_id}):", exc, flush=True)
        self.done(view_id)

    def cmap_bar(self, on, view_id):
        """The bar of the ONE table the card edits (its array), in this
        view: the view shows one bar, that table's (engine/legends), and the
        choice stays with the table. Per view, on by default."""
        found = self.target(view_id)
        if found is None:
            return
        name, _assoc, _path, scene = found
        try:
            scene.set_bar_visible(name, bool(on))
        except Exception as exc:
            print(f"[fespp] cmap bar error ({view_id}):", exc, flush=True)
        self.done(view_id)

    # ---- the graph -------------------------------------------------------------------------

    def apply_cmap_nodes(self, view_id, kind, nodes):
        """A graph edit back on the card's table: colour nodes ([[x, [r, g,
        b]], ...], `kind` "colors") on the colour table, opacity nodes
        ([[x, a], ...]) on the opacity function. Skips when the table
        already holds these points — the projection writes the same lists
        back, so this is what keeps the two-way binding from looping."""
        if not per_view_state.is_live(view_id):
            return
        nodes = nodes or []
        edited = self._edited(view_id)
        if edited is None:
            return
        name, lut, pwf = edited
        # Drop the below / above BAND decorations (outside the LUT core)
        # the projection added for the graph's data-range axis.
        low, high = lut_range(lut)
        margin = ((high - low) or 1.0) * 1e-5
        nodes = [node for node in nodes if low - margin <= float(node[0]) <= high + margin]
        if len(nodes) < 2:
            return
        try:
            if kind == "colors":
                written = self._colors_to_table(lut, nodes)
            else:
                written = self._opacities_to_table(view_id, name, lut, pwf, nodes)
        except Exception as exc:
            print(f"[fespp] cmap {kind} nodes error ({view_id}):", exc, flush=True)
            return
        if written:
            self.done(view_id)

    def _colors_to_table(self, lut, nodes):
        """The colour nodes as the table's points; False when it holds them
        already."""
        points = [value for node in nodes
                  for value in (float(node[0]), float(node[1][0]), float(node[1][1]), float(node[1][2]))]
        if points_equal(points, list(lut.RGBPoints or [])):
            return False
        lut.RGBPoints = points
        return True

    def _opacities_to_table(self, view_id, name, lut, pwf, nodes):
        """The opacity nodes as the opacity function's curve; False when it
        holds them already, or with no opacity function."""
        if pwf is None:
            return False
        curve = [[float(node[0]), float(node[1])] for node in nodes]
        held = core_opacity_nodes(pwf, *lut_range(lut))
        if points_equal([value for node in curve for value in node], [value for node in held for value in node]):
            return False
        # the graph on a property painted by code: each code takes the
        # curve's value (its indexed table reads no curve), and a code at 0
        # takes its cells out
        by_code = categorical_palette.apply_opacity_curve(lut, curve) is not None
        self._apply_opacity(view_id, name, lut, pwf, curve)
        if by_code:
            self.codes_mask_sync(view_id, name)
        return True

    # ---- the session's tables ----------------------------------------------------------------

    def session_view_tables(self, view_id):
        """Every colour table of a view — the ones colouring it and the one
        the card edits — as the session file keeps them."""
        view_id = str(view_id or "")
        scene = self._scene_of(view_id)
        names = []
        if scene is not None:
            for table in scene.legend_tables()[0]:
                names += [array for array in table["arrays"] if array not in names]
        found = self.target(view_id)
        if found is not None and found[0] not in names:
            names.append(found[0])
        saved = []
        for name in names:
            lut, pwf = self.tables_of(view_id, name)
            if lut is None:
                continue
            key = (view_id, name)
            saved.append({
                "array": name,
                "lut": proxy_props(lut, SESSION_LUT_PROPS),
                "pwf": proxy_props(pwf, ("Points",)),
                "edges": dict(self.edges.get(key) or {}),
                "exp": list(self.exp_spacing[key]) if key in self.exp_spacing else None,
                "preset": self.presets.get(key),
            })
        return saved

    def session_restore_view_tables(self, view_id, tables):
        """The colour tables of a view written back as saved, then the card
        projected again from them."""
        view_id = str(view_id or "")
        for table in tables or ():
            self._restore_table(view_id, table)
        # the codes a saved table puts at opacity 0 take their cells out
        try:
            self.codes_mask_sync(view_id)
        except Exception as exc:
            print(f"[fespp] session codes at opacity 0 ({view_id}):", exc, flush=True)
        self.push_colormap_state(view_id)
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def _restore_table(self, view_id, table):
        """One saved table written back: its proxies and what this unit
        remembers of it."""
        name = table.get("array")
        lut, pwf = self.tables_of(view_id, name) if name else (None, None)
        if lut is None:
            return
        key = (view_id, name)
        write_proxy_props(lut, table.get("lut"))
        self.restored[key] = True
        if pwf is not None:
            write_proxy_props(pwf, table.get("pwf"))
        if table.get("edges"):
            self.edges[key] = dict(table["edges"])
        if table.get("exp") is not None:
            self.exp_spacing[key] = list(table["exp"])
        else:
            self.exp_spacing.pop(key, None)
        # "cat_preset": the key of the files saved before 16/10/2026,
        # when only a palette of codes was remembered
        preset = table.get("preset", table.get("cat_preset"))
        if preset:
            self.presets[key] = preset
        elif "preset" in table or "cat_preset" in table:
            # the saved table had none: a preset set since (an undone
            # assistant palette change, say) is forgotten too
            self.presets.pop(key, None)

    def session_hide_nan(self, view_id, rep_path, auto=False):
        """One grid's NaN mask as the session saved it."""
        self.hide_nan_set(str(view_id or ""), rep_path, True, auto=bool(auto))
        self.scheduler.flush()
