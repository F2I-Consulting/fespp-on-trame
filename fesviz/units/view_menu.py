"""Right-click menu on the 3D view: the SAME actions as the tree's context
menu, but on what the pointer is over — plus the two camera moves that only
make sense against a picked point; the double click that centres the view
on what it is over; and three settings of a view: its projection, its
interaction mode and how it represents its objects."""
from fesviz.app.scene.tree_reveal import show_in_tree, targets as tree_targets
from fesviz.app.ui import action_icons
from fesviz.units.base import Unit
from fesviz.units.view_doors import wellbore_above

_CTX_ALWAYS = (("pivot", "Set rotation center here"),
               ("center", "Center view here"),
               ("zoom", "Zoom here"))
# "Show <name> in tree" (one entry per object under the pointer, the
# property colouring it first) is made per menu: the object's row made
# active in its tree card, as a click on it (app/scene/tree_reveal)
_CTX_ON_REP = (("xml", "Info"),
               # this object's slicer cards, in this view (28/10)
               ("geometry-slicer", "Geometry slicer"),
               ("property-slicer", "Property slicer"))
# Offered on the property the view COLOURS the picked object by — a
# representation carries no values of its own, and these read values.
# Nothing colouring it, nothing to offer.
_CTX_ON_PROP = (("add-to-stats", "Stats"),
                ("calculator", "Derived property"))
_CTX_WELL = (("add-to-welllog", "Add to Well Log view"),)
# the globe menu is one entry per object it can fly to, and the menu is
# rendered inside the panel — it scrolls past this, but a wall of wells is
# not a menu
_CTX_GLOBE_MAX = 12


class ViewMenu(Unit):
    """The server side of the right-click menu of a 3D view
    (`ViewContextMenu` of the widget `fesviz_navigation`, mounted by
    app/views/view_panel), of its double click (app/views/render_panel), of
    the Navigation card's projection (app/views/tools_config) and of the
    title bar's interaction mode and Represent By (app/views/render_panel).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the render scheduler, the active nodes,
    the open cards, the displays and the selection of the 3D views. The rest
    is named:

    - `colormap_array_path(view_id, path)`: the array the view colours a node by (units/colormap);
    - `display_title(path)`: the name a node is shown by (app/features/node_helpers);
    - `globe_scene(view_id)`: the view's Globe scene, None for a 3D view (app/features/globe);
    - `ids_to_source(view_id, rep_proxy, ids)`: (ids picked, on the source's cells; the extract they were picked on or None) (units/picking);
    - `is_property_path(path)`: whether a node carries values (app/features/stepped_read);
    - `nav_note(view_id, text)`: a note said under the view (units/navigation);
    - `nothing_under(view_id, pv_view, region)`: whether a pick region covers nothing the view draws (units/picking);
    - `path_for_flat_index(flat_index)`: the node of a block (app/features/selection_state);
    - `pick_region(event, pv_view)`: the display pixels of a pointer's region (app/features/selection_state);
    - `pv_view_of(view_id)`: the ParaView view of a view, or None (units/navigation);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `selection_ids(source)`: the ids a selection source holds (app/features/selection_state);
    - `surface_fallback(pv_view, region, view_id)`: (representation, source, ids) picked through what an isolate draws (units/picking);
    - `xml_open_from_path(path)`: the XML explorer opened on a node (app/features/xml_explorer).
    """

    controllers = ("view_center_here", "view_context_menu", "view_context_action", "view_context_close",
                   "nav_projection", "view_interaction_mode", "set_rep_style")
    # per view: its menu, its projection, its interaction mode and how its
    # composite represents its objects
    owned_keys = {"ui_ctx_menu__": None, "ui_nav_parallel__": None, "ui_interaction_mode__": None,
                  "ui_rep_style__": None}

    def __init__(self, core, *, colormap_array_path, display_title, globe_scene, ids_to_source, is_property_path,
                 nav_note, nothing_under, path_for_flat_index, pick_region, pv_view_of, rep_path_of, selection_ids,
                 surface_fallback, xml_open_from_path):
        self.scheduler = core.scheduler
        self.activation = core.activation
        self.cards = core.cards
        self.displays = core.displays
        self.selection = core.selection
        self.colormap_array_path = colormap_array_path
        self.display_title = display_title
        self.globe_scene = globe_scene
        self.ids_to_source = ids_to_source
        self.is_property_path = is_property_path
        self.nav_note = nav_note
        self.nothing_under = nothing_under
        self.path_for_flat_index = path_for_flat_index
        self.pick_region = pick_region
        self.pv_view_of = pv_view_of
        self.rep_path_of = rep_path_of
        self.selection_ids = selection_ids
        self.surface_fallback = surface_fallback
        self.xml_open_from_path = xml_open_from_path
        # the extract a right-click landed on, per view: the menu says its name
        self._pixel_extract = {}
        # the point of the data under the right-click, per view (data space):
        # "Set rotation center here" turns around it
        self._clicked = {}
        super().__init__(core)

    # ---- what is under the pointer --------------------------------------------------

    def _pixel_region(self, pv_view, event):
        """The display pixels of the one pixel under the pointer (press ==
        release), `event` = [ox, oy, clientW, clientH] in element coordinates."""
        return self.pick_region([event[0], event[1], event[0], event[1], event[2], event[3]], pv_view)

    def _pick_pixel(self, view_id, pv_view, event):
        """{flat index: [cell ids]} of what is under ONE pixel of the render, or
        {}. The camera actions then act on THIS pick: it becomes the view's
        last pick."""
        region = self._pixel_region(pv_view, event)
        by_flat = {}
        # the selection's own chain (view_pick), so the right-click and the
        # double-click name what the hand would select: the hardware pick,
        # else the fallback through what an isolate draws (a crop, a
        # threshold), each hit's ids mapped back to the source's cells (an
        # extract's are the grid's) — 04-verification D11
        if not self.nothing_under(view_id, pv_view, region):
            hits = self._hits_under(view_id, pv_view, region)
            self._pixel_extract.pop(view_id, None)
            for rep_proxy, ids in hits:
                ids, origin = self.ids_to_source(view_id, rep_proxy, ids)
                if origin is not None:
                    self._pixel_extract[view_id] = origin.get("title")
                for at in range(0, len(ids) - 2, 3):
                    by_flat.setdefault(ids[at], []).append(ids[at + 2])
        if by_flat:
            self.selection.set_pick(view_id, by_flat)
        else:
            # nothing there: "Centre view here" must not fly to an old pick
            self.selection.drop_pick(view_id)
        self.state[f"ui_nav_has_pick__{view_id}"] = bool(by_flat)
        return by_flat

    def _hits_under(self, view_id, pv_view, region):
        """[(representation, ids)] under `region`: the hardware pick, else
        the pick through what an isolate draws."""
        from vtkmodules.vtkCommonCore import vtkCollection
        hits = []
        reps, sources = vtkCollection(), vtkCollection()
        if pv_view.SMProxy.SelectSurfaceCells(region, reps, sources, False, 0, False):
            for at in range(min(reps.GetNumberOfItems(), sources.GetNumberOfItems())):
                source = sources.GetItemAsObject(at)
                hits.append((reps.GetItemAsObject(at), self.selection_ids(source)))
        if not hits:
            rep_proxy, source, ids = self.surface_fallback(pv_view, region, view_id)
            if source is not None:
                hits = [(rep_proxy, ids)]
        return hits

    def _point_under(self, view_id, pv_view, event):
        """The point of the data under the pointer (`event`, element
        coordinates), data space; None over nothing."""
        region = self._pixel_region(pv_view, event)
        point, _what = self.controller.cursor_hit(view_id, region[0], region[1])
        return list(point) if point is not None else None

    def view_center_here(self, ev, view_id):
        """Double-click on the render: centre the view on what is under the
        pointer (the manager, 15/10), the camera turning from where it
        stands as "Centre view here" does. Nothing under the pointer,
        nothing moves; the Globe has its own fly-to menu."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        if pv_view is None or not ev or len(ev) < 4 or self.globe_scene(view_id) is not None:
            return
        try:
            by_flat = self._pick_pixel(view_id, pv_view, ev)
        except Exception as exc:
            print(f"[fespp] double-click pick ({view_id}):", exc, flush=True)
            return
        if not by_flat:
            self.nav_note(view_id, "Nothing under the pointer to center on")
            return
        self.controller.nav_center_on_pick(view_id, False, at=self._point_under(view_id, pv_view, ev))

    # ---- the menu -----------------------------------------------------------------------

    def view_context_menu(self, ev, view_id):
        """Right-click on the render: pick what is under the pointer, then
        publish the menu for THAT object. `ev` is
        [ox, oy, clientW, clientH] in element coordinates."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        if pv_view is None or not ev or len(ev) < 4:
            return
        # the Globe first: a hardware surface pick does not come back on its
        # scene, and its menu does not need one (below)
        scene = self.globe_scene(view_id)
        picked, path, title, by_flat = self._picked_for_menu(view_id, pv_view, ev, scene)
        self._clicked.pop(view_id, None)
        if by_flat:
            point = self._point_under(view_id, pv_view, ev)
            if point is not None:
                self._clicked[view_id] = point
        if scene is not None:
            menu = self._globe_menu(scene, title, path)
        else:
            menu = self._object_menu(view_id, picked, path, title, by_flat)
        self.state[f"ui_ctx_menu__{view_id}"] = {"open": True, "x": float(ev[0]), "y": float(ev[1]),
                                                   "w": float(ev[2]), "h": float(ev[3]), **menu}

    def _picked_for_menu(self, view_id, pv_view, event, scene):
        """(picked, path, title, by_flat): the block the pointer is on before
        it is resolved, its representation, its name, and what the pixel
        holds — nothing on the Globe, nor what a failed pick did not reach."""
        picked = path = title = ""
        by_flat = {}
        try:
            by_flat = self._pick_pixel(view_id, pv_view, event) if scene is None else {}
            if by_flat:
                flat = max(by_flat, key=lambda index: len(by_flat[index]))
                block_path = self.path_for_flat_index(flat)
                if block_path:
                    picked = block_path
                    path = self.rep_path_of(block_path) or block_path
                    title = self._pixel_extract.get(view_id) or self.display_title(path)
        except Exception as exc:
            print(f"[fespp] context pick ({view_id}):", exc, flush=True)
        return picked, path, title, by_flat

    def _globe_menu(self, scene, title, path):
        """On the Earth the camera actions of _CTX_ALWAYS are meaningless
        (they aim with local-CRS bounds, guarded by nav_blocked) and a
        surface pick cannot resolve a field that is a third of a pixel
        wide. Offer what the view CAN do instead: fly to a named object."""
        items = [action_icons.entry("globe:earth", "Whole Earth")]
        labels = scene._mark_spec.get("labels") or {}
        shown = scene._mark_spec.get("shown")
        targets = [(selector, label) for selector, (label, _is_grid) in labels.items()
                   if (shown is None or selector in shown) and label]
        # grids first — they are what the user means by "the zone"
        targets.sort(key=lambda target: (not labels[target[0]][1], target[1].lower()))
        items += [action_icons.entry(f"globe:{selector}", f"Zoom on {label}")
                  for selector, label in targets[:_CTX_GLOBE_MAX]]
        return {"title": title or "Globe", "path": path, "items": items}

    def _object_menu(self, view_id, picked, path, title, by_flat):
        """The menu on what the pointer is over: the camera actions act on the
        pick, offered only on something (D11); on an object, its own
        entries, those on the property colouring it, its rows in the trees,
        the log view's on a wellbore and what features add."""
        items = _entries(_CTX_ALWAYS) if by_flat else []
        prop = ""
        shows = []
        if path:
            items += _entries(_CTX_ON_REP)
            prop = self._property_under(view_id, picked, path)
            if prop:
                items += _entries(_CTX_ON_PROP)
            # each object under the pointer, by its name: its row in its tree
            shows = tree_targets(prop, path, self._objects_under(by_flat))
            items += [action_icons.entry(f"show-in-tree:{index}", f"Show {self._name_of(shown, path, title)} in tree")
                      for index, shown in enumerate(shows)]
            # a well-log track only means something on a wellbore
            if wellbore_above(self.tree, path) is not None:
                items += _entries(_CTX_WELL)
            # what features add on the picked property, else on the block
            # under the pointer (`ctx.view_menu_extras`: [(view, path) ->
            # [(key, label)]], run by `ctx.context_actions_extra`)
            for extra in getattr(self.ctx, "view_menu_extras", None) or ():
                items += _entries(extra(view_id, prop or picked))
        return {"title": title or ("nothing under the pointer" if not path else "object"),
                "path": path, "prop": prop, "items": action_icons.ordered(items), "shows": shows}

    def _property_under(self, view_id, picked, path):
        """The property the value entries act on: a pick may land ON a
        property — a well-log channel is its own block. Otherwise the values
        under the pointer are those of the property the view colours the
        object by; "" for none."""
        array_path = self.colormap_array_path(view_id, path)
        if self.is_property_path(picked):
            return picked
        if array_path != path and self.is_property_path(array_path):
            return array_path
        return ""

    def _objects_under(self, by_flat):
        """The objects of the blocks under the pointer."""
        objects = []
        for flat in by_flat:
            block_path = self.path_for_flat_index(flat)
            if block_path:
                objects.append(self.rep_path_of(block_path) or block_path)
        return objects

    def _name_of(self, shown, path, title):
        """The name a "Show <name> in tree" entry gives the node `shown`."""
        if shown == path:
            return title
        return self.tree.find_title(self.tree.find_node_id(shown)) or self.display_title(shown) or ""

    def view_context_action(self, action, view_id):
        """Run one entry of the render's right-click menu, then close it."""
        view_id = str(view_id or "")
        menu = dict(getattr(self.state, f"ui_ctx_menu__{view_id}", None) or {})
        path = menu.get("path") or ""
        # the four value actions were offered on what the view colours the
        # picked object by, not on the object
        prop = menu.get("prop") or ""
        self._close_menu(view_id)
        if action.startswith("globe:"):
            target = action[len("globe:"):]
            self.controller.globe_frame("earth" if target == "earth" else "block",
                                        view_id, None if target == "earth" else target)
        elif action == "pivot":
            self.controller.nav_set_pivot(view_id, at=self._clicked.get(view_id))
        elif action in ("center", "zoom"):
            self.controller.nav_center_on_pick(view_id, action == "zoom", at=self._clicked.get(view_id))
        elif path:
            self._act_on_object(action, view_id, path, prop, menu.get("shows"))

    def _act_on_object(self, action, view_id, path, prop, shows):
        """An entry of the menu on an object: on its row, its XML, its slicer
        cards, the property colouring it, its wellbore, or a feature's own."""
        if action.startswith("show-in-tree"):
            shows = shows or [path]
            index = int(action.split(":", 1)[1]) if ":" in action else 0
            show_in_tree(self.activation, self.cards, self.state, view_id,
                         shows[index] if 0 <= index < len(shows) else path)
        elif action == "xml":
            self.xml_open_from_path(path)
        elif action in ("geometry-slicer", "property-slicer"):
            self.controller.open_slicer(action, path, view_id)
        elif action == "add-to-stats":
            self.controller.add_to_stats(prop)
        elif action == "calculator":
            self.controller.open_calculator(prop)
        elif action == "add-to-welllog":
            # on a log drawn on its hole: that log; else the well with its logs read
            on_log = wellbore_above(self.tree, prop) is not None
            self.controller.add_to_welllog(prop if on_log else path, True)
        elif action in (getattr(self.ctx, "context_actions_extra", None) or {}):
            self.ctx.context_actions_extra[action](prop or path, view_id)

    def view_context_close(self, view_id):
        self._close_menu(str(view_id or ""))

    def _close_menu(self, view_id):
        self.state[f"ui_ctx_menu__{view_id}"] = {"open": False, "items": []}

    # ---- the view's settings --------------------------------------------------------------

    def nav_projection(self, view_id, parallel):
        """Perspective <-> parallel. Parallel is what makes two thicknesses
        comparable by eye — a perspective view makes the near one look
        bigger."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        if pv_view is None:
            return
        try:
            pv_view.CameraParallelProjection = 1 if parallel else 0
            self.state[f"ui_nav_parallel__{view_id}"] = bool(parallel)
        except Exception as exc:
            print(f"[fespp] nav projection ({view_id}):", exc, flush=True)
            return
        self._draw(view_id)
        # linked views share the camera, the projection included
        self.controller.camera_link_sync(view_id)

    def view_interaction_mode(self, view_id, mode):
        """3D <-> 2D interaction of ONE view (its title bar). 2D locks the
        rotation, which is what makes a map-like read possible without
        knocking the camera off axis on the first drag.

        Kept PER VIEW: with one global mode, the button of one view would
        show — and write — the mode of another."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        wanted = "2D" if str(mode or "").upper() == "2D" else "3D"
        if pv_view is None:
            return
        try:
            pv_view.InteractionMode = wanted
        except Exception as exc:
            print(f"[fespp] interaction mode ({view_id}):", exc, flush=True)
            return
        self.state[f"ui_interaction_mode__{view_id}"] = wanted
        self._draw(view_id)

    def set_rep_style(self, view_id, style):
        """Represent By of one view's composite rep (Display card)."""
        view_id = str(view_id or "")
        if not view_id or not style:
            return
        self.state[f"ui_rep_style__{view_id}"] = style
        scene = (getattr(self.ctx, "blockscope_scenes", {}) or {}).get(view_id)
        if scene is not None and hasattr(scene, "apply_rep_style"):
            scene.apply_rep_style(style)
        # and what the view draws outside it: isolates (crops, threshold
        # tips), extracts and the copies formulas colour (E1)
        self.displays.set_style(view_id, style)
        self._draw(view_id)

    def _draw(self, view_id):
        """The view drawn again, now."""
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()


def _entries(pairs):
    """The menu entries of (key, label) pairs."""
    return [action_icons.entry(key, label) for key, label in pairs]
