"""The eye pass of one view (run by the eye service, app/scene/eyes): the eye
set of the view's tree made true on its scene — blocks shown or hidden, each
grid coloured by its one colouring eye, one log per wellbore, the colour bar
chosen once per gesture — with the memories it keeps per view."""
import functools

from fesviz.app.views import per_view_state
from fesviz.engine import derived_props
from fesviz.engine import etp_debug
from fesviz.engine import source_resolver
from fesviz.units.base import Unit


class EyePass(Unit):
    """The server side of the eyes of a 3D view's tree (its eye set
    `visible_paths__<view>`, app/views/widgets/data_tree: the tree's watcher
    calls `on_eye_watch`, the explicit callers `on_eye_changed`): the pass
    that makes them true on the view's scene, run by the eye service
    (app/scene/eyes, which calls `run`).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the sources, the selector, the render
    scheduler, the app's events, the eyes, the active nodes and the
    selection of the 3D views. The rest is named:

    - `codes_mask_sync(view_id)`: the mask of the codes a table puts at opacity 0 (units/slicers);
    - `derived_array_name(path)`: what a formula is called on screen (units/formulas);
    - `derived_gc()`: the formulas no view shows any more forgotten (units/formulas);
    - `derived_rep_paths(rep_path)`: the loaded reps a grid's properties paint too (app/boot);
    - `derived_resolved(view_id, path, just_opened)`: (association, array name) of a formula (units/formulas);
    - `extract_colour(extract)`: a selection extract coloured as its grid (app/features/session_rows);
    - `eye_driven_colors`: {view: {block: the eye that coloured it}}, the colours the eyes drove (a dict of app/boot);
    - `frame_first(view_id)`: a view framed on its data, True when it was (units/globe);
    - `globe_refresh_marks(view_id)`: the Globe's marks of a view drawn again (units/globe);
    - `globe_scene(view_id)`: the Globe scene of a view, None for a plain 3D view (units/globe);
    - `loaded_content()`: what the reader holds, as a hashable key (units/globe);
    - `property_label(path)`: a property's name on screen (app/features/node_helpers);
    - `publish_session_rows(view_id)`: the session's own rows of the view's tree (app/features/session_rows);
    - `push_array_label(view_id)`: the name of what the view colours by (app/features/node_helpers);
    - `push_colormap_state(view_id)`: the Colormap card projected from its table (units/colormap);
    - `push_timereal_state(view_id)`: the Time & Realizations card's state (units/time_realization);
    - `real_idx_for(view_id, path)`: the realization of a property the view shows (app/boot);
    - `refresh_values(view_id)`: the view's Values card read again (app/features/selection_state);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `settle_isolate(view_id, path, selector, scene)`: a grid's isolate kept or let go (units/slicers);
    - `sync_isolate_colour(isolate, selector, scene)`: an isolate coloured, True if its mask moved (units/slicers);
    - `sync_panel_tree_eyes()`: the docked trees' eyes as the 3D views show them (units/statistics_tree).

    A view's wellheads follow its eyes through `ctx.wellheads_follow`.
    """

    controllers = ("on_eye_changed", "on_eye_watch")
    events = (("view_closed", "_forget_eyes_of"),)

    def __init__(self, core, *, codes_mask_sync, derived_array_name, derived_gc, derived_rep_paths,
                 derived_resolved, extract_colour, eye_driven_colors, frame_first, globe_refresh_marks,
                 globe_scene, loaded_content, property_label, publish_session_rows, push_array_label,
                 push_colormap_state, push_timereal_state, real_idx_for, refresh_values, rep_path_of,
                 settle_isolate, sync_isolate_colour, sync_panel_tree_eyes):
        self.source_registry = core.source_registry
        self.selector = core.selector
        self.scheduler = core.scheduler
        self.eyes = core.eyes
        self.activation = core.activation
        self.extracts = core.selection.extracts
        self.codes_mask_sync = codes_mask_sync
        self.derived_array_name = derived_array_name
        self.derived_gc = derived_gc
        self.derived_rep_paths = derived_rep_paths
        self.derived_resolved = derived_resolved
        self.extract_colour = extract_colour
        self.eye_driven_colors = eye_driven_colors
        self.frame_first = frame_first
        self.globe_refresh_marks = globe_refresh_marks
        self.globe_scene = globe_scene
        self.loaded_content = loaded_content
        self.property_label = property_label
        self.publish_session_rows = publish_session_rows
        self.push_array_label = push_array_label
        self.push_colormap_state = push_colormap_state
        self.push_timereal_state = push_timereal_state
        self.real_idx_for = real_idx_for
        self.refresh_values = refresh_values
        self.rep_path_of = rep_path_of
        self.settle_isolate = settle_isolate
        self.sync_isolate_colour = sync_isolate_colour
        self.sync_panel_tree_eyes = sync_panel_tree_eyes
        # Per-view previous eye set: the "just opened" delta of the implicit
        # un-hide (a property eye opening shows its rep).
        self.prev_eye = {}
        # What the eyes resolved — (association, array name, categories,
        # their note) by (view, rep, path, realization) under the loaded
        # content (`loaded_content`): a step of a stepped read re-dispatches
        # every open eye of every view, and resolving each one again read the
        # data information of every visible channel and property, 26 ms each
        # (measured 12/10, bench `step_cost`). An entry lives while its eye
        # stays open; an eye closed drops it, so a rep unloaded and loaded
        # again is resolved anew.
        self.eye_memo = {}
        super().__init__(core)
        self.ctx.wellheads_follow = self.wellheads_follow

    # ---- the eye pass ---------------------------------------------------------------

    def on_eye_changed(self, view_id, paths):
        """Apply `paths` as the view's eye set now (its callers have
        written it)."""
        self.eyes.apply(view_id, paths)

    def on_eye_watch(self, view_id, paths):
        """The tree's state watcher: the set changed in the state."""
        self.eyes.on_watch(view_id, paths)

    def _forget_eyes_of(self, vid):
        """A closed view's eye memories go with it (02-carte M6)."""
        self.eye_driven_colors.pop(vid, None)
        self.prev_eye.pop(vid, None)
        for key in [key for key in self.eye_memo if isinstance(key, tuple) and key and key[0] == vid]:
            self.eye_memo.pop(key, None)
        self.eyes.forget(vid)

    def run(self, view_id, paths):
        """The eye pass of the view `view_id` on the eye set `paths`, run by
        the eye service (app/scene/eyes): per-block BlockSelectors on that
        view's PdcScene (a rep is a selector string, not a proxy)."""
        if not per_view_state.is_live(view_id):
            return
        # Busy flag for the slow Globe paths. When this runs from the eye
        # watcher it is already INSIDE a flush, so `state.flush()` is a no-op
        # (trame skips a re-entrant flush) and the flag never reaches the
        # client; eye clicks are fast enough for that not to matter. It does
        # reach the client on the paths called outside a flush, which are the
        # slow ones (opening a Globe view, inheriting eyes), and the final
        # flush below guarantees the bar switches back off there.
        busy = self.globe_scene(view_id) is not None
        if busy:
            self.ctx.view_busy(f"eye:{view_id}", [view_id], True)
            self.state.flush()
        try:
            # A grid shows ONE property at a time, a formula included (the
            # PO, 16/10: the derived eye stayed open): the exclusivity rule
            # of the pass covers it, its eye being in the same set
            self._apply_eye_change(view_id, paths)
            # the docked trees draw the same eyes and have no view of
            # their own: whatever any 3D view shows, they must show too
            self.sync_panel_tree_eyes()
            # the Values card of a geometry shows the property its eye
            # opened: another eye, another column (the PO, 16/10); on a
            # folder, another eye can be another node
            self.activation.values_update(view_id)
            self.refresh_values(view_id)
            # the formulas no view shows any more leave the blocks
            self.derived_gc()
            self.publish_session_rows(view_id)
        finally:
            if busy:
                self.ctx.view_busy(f"eye:{view_id}", (), False)
                self.state.flush()

    def _scene_of(self, view_id):
        """The scene of the 3D view `view_id` (engine/blockscope), None
        before it is wired."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    def _apply_eye_change(self, view_id, paths):
        """The eye set `paths` made true on the scene of `view_id`."""
        scene = self._scene_of(view_id)
        if scene is None:
            # no scene yet (a view not wired): its eyes are applied when the
            # scene is born
            self.scheduler.flush()
            return
        paths = list(paths or [])
        # the view's one colour bar is chosen once for the whole pass
        # (engine/legends), against the tables before it
        scene.begin_bar_gesture()
        rep_of = {path: self.rep_path_of(path) for path in paths}
        paths = self._one_colour_each(view_id, paths, rep_of)
        prev = self.prev_eye.get(view_id, set())
        self._show_their_reps(view_id, paths, rep_of, prev)
        self.prev_eye[view_id] = set(paths)
        resolve = functools.partial(self._resolved, view_id, prev, self._memo_of(view_id, paths))
        want, eye_colored = self._paint(view_id, scene, paths, rep_of, resolve)
        self._unpaint(view_id, scene, eye_colored)
        self._show_blocks(view_id, scene, paths, want)
        scene.end_bar_gesture()
        self._push_cards(view_id)
        self._settle_isolates(view_id, scene)
        self._after_pass(view_id, scene)
        self.scheduler.flush()

    # ---- which eyes stay open -------------------------------------------------------

    def _rep_kind(self, rep_path):
        """The tree's kind of the representation `rep_path` ("" for none)."""
        node_id = self.tree.find_node_id(rep_path) if rep_path else None
        return (self.tree.find_type(node_id) or "") if node_id is not None else ""

    def _log_wellbore(self, rep_path):
        """The node id of the wellbore whose log frame `rep_path` is; None
        for any other representation, or a frame under no wellbore."""
        node_id = self.tree.find_node_id(rep_path) if rep_path else None
        if node_id is None or (self.tree.find_type(node_id) or "") != "Frame":
            return None
        return self.tree.find_parent_node_id_with_type(node_id, "Wellbore")

    def _colours_its_rep(self, path):
        """Is this leaf one that COLOURS its rep — a property rather than a
        marker?

        A rep carries ONE ColorArrayName, so two such eyes on the same rep
        cannot both be true: the second silently replaces the first, and the
        tree would show N open eyes for a single visible colouring.
        Exclusivity is therefore a property of the CHILD, not of the rep's
        visibility policy (a ONE_AT_A_TIME test would catch log frames and
        miss grids). Markers are VISIBILITY_ONLY — their own geometry, many
        at once — and are left alone. A formula colours its grid."""
        if derived_props.is_derived(path):
            return True
        try:
            from fesviz.engine.element_type import registry
            from fesviz.engine.element_type.enums import ColorPolicy
            element = registry.for_kind(self._rep_kind(path))
            return element is not None and element.color_policy() == ColorPolicy.COLORABLE
        except Exception:
            return False

    def _one_colour_each(self, view_id, paths, rep_of):
        """The eye set with ONE colouring eye per rep: the most recently
        opened (last in the list: the widget and the born-visible echo both
        APPEND) closes its siblings. Only colouring leaves are exclusive: a
        log Frame shows one channel at a time, a MarkerFrame shows all its
        markers at once. Every earlier colouring leaf is dropped from the eye
        set, so the tree shows exactly what is actually painted. A wellbore
        shows one log at a time, whichever of its log frames holds it: the
        log opened last closes those of its other frames, and a frame left
        without a log closes with them (alone it draws nothing)."""
        last_array, well_of, last_well = {}, {}, {}
        for path in paths:
            rep_path = rep_of[path]
            if rep_path and path != rep_path and self._colours_its_rep(path):
                last_array[rep_path] = path
                well = self._log_wellbore(rep_path)
                if well is not None:
                    well_of[path] = well
                    last_well[well] = path
        cleaned = [path for path in paths
                   if not (rep_of[path] and path != rep_of[path]
                           and ((rep_of[path] in last_array and last_array[rep_of[path]] != path)
                                or (path in well_of and last_well[well_of[path]] != path)))]
        bare = ({rep_of[path] for path in well_of if path not in cleaned}
                - {rep_of[path] for path in cleaned if rep_of[path] and path != rep_of[path]})
        cleaned = [path for path in cleaned if path not in bare]
        if cleaned == paths:
            return paths
        # Echo back so the loser chips close in the widget; the watcher
        # re-fires with the cleaned list and converges.
        self.state[f"visible_paths__{view_id}"] = cleaned
        return cleaned

    def _show_their_reps(self, view_id, paths, rep_of, prev):
        """"Implicit un-hide": a property eye that just OPENED shows its rep
        in this view (a 2nd view starts with every eye closed, so eyeing the
        property alone would show nothing). DELTA only: a geometry the user
        closed later stays closed while the property eye merely persists.
        `paths` and `rep_of` take the reps shown."""
        added = []
        for path in list(paths):
            rep_path = rep_of.get(path)
            if rep_path and path != rep_path and path not in prev and rep_path not in paths:
                paths.append(rep_path)
                rep_of[rep_path] = rep_path
                added.append(rep_path)
        if added:
            self.state[f"visible_paths__{view_id}"] = list(paths)

    # ---- the colours ----------------------------------------------------------------

    def _memo_of(self, view_id, paths):
        """The memo of the eyes resolved under the loaded content, the closed
        eyes of `view_id` out of it."""
        memo = self.eye_memo.setdefault(self.loaded_content(), {})
        open_now = set(paths)
        for key in [key for key in memo if key[0] == view_id and key[2] not in open_now]:
            memo.pop(key, None)
        return memo

    def _block_datasets(self, selector):
        """The leaf datasets of the block `selector` of the shared source."""
        index = getattr(self.ctx, "assembly_index", None)
        return [dataset for dataset, _flat in (index.datasets(selector) if index is not None and selector else ())]

    def _holds(self, selector, name):
        """Whether the block `selector` can be painted by the array `name`:
        true while its datasets are not read yet (it is painted once they
        are), else when one of them holds it."""
        index = getattr(self.ctx, "assembly_index", None)
        sets = index.datasets(selector) if index is not None and name else []
        if not sets:
            return True
        for dataset, _flat in sets:
            for data in (dataset.GetCellData(), dataset.GetPointData()):
                if data is not None and data.GetArray(name) is not None:
                    return True
        return False

    def _held_assoc(self, selector, name, assoc):
        """Where the block `selector` holds `name`: the shared source says
        where ANY of its blocks does, and a grid's property is on cells where
        a log of the same name is on points."""
        from fesviz.engine import categorical_palette
        for dataset in self._block_datasets(selector):
            array, where = categorical_palette.held_array(dataset, name, assoc)
            if array is not None:
                return where
        return assoc

    def _categories_of(self, rep_path, name, source, assoc, selector=None):
        """The codes of a discrete or categorical property and their names,
        for the view's LUT to paint one colour per code; (None, why) when
        the property is continuous ("" then) or cannot be painted by code.
        Read on the block `selector` the property colours."""
        from fesviz.engine import categorical_palette
        try:
            reader = self.source_registry.shared_source()
        except Exception:
            reader = None
        try:
            return categorical_palette.categories_for(
                self.tree, rep_path, name, source, assoc, reader=reader, datasets=self._block_datasets(selector))
        except Exception as exc:
            print(f"[fespp] categories of {name!r}:", exc, flush=True)
            return None, f"could not read the codes of {name}: {exc}"

    def _resolved(self, view_id, prev, memo, rep_path, path, default_assoc, selector):
        """(association, array name, categories, their note) of the eye
        `path` on the block `selector` it colours, from the memo while the
        eye stayed open, from the data information otherwise; None when it
        colours nothing."""
        if derived_props.is_derived(path):
            # a formula: its array on the grid's blocks
            found = self.derived_resolved(view_id, path, path not in prev)
            return None if found is None else (found[0], found[1], None, "")
        realization = self.real_idx_for(view_id, path)
        key = (view_id, rep_path, path, realization)
        hit = memo.get(key) if path in prev else None
        if hit is not None:
            return hit
        assoc, name, source = source_resolver.resolve_array_for_path(
            self.source_registry, self.tree, rep_path, path, realization_idx=realization)
        if not name:
            return None
        assoc = self._held_assoc(selector, name, assoc or default_assoc)
        categories, categories_note = self._categories_of(rep_path, name, source, assoc, selector)
        memo[key] = (assoc, name, categories, categories_note)
        return memo[key]

    def _paint(self, view_id, scene, paths, rep_of, resolve):
        """(the blocks the view shows, {block: the eye that colours it}) of
        the eye set `paths`, each block coloured on the way."""
        want = set()
        eye_colored = {}
        for path in paths:
            rep_path = rep_of[path]
            if not rep_path:
                # BlockScope: a node with no single rep leaf (a Well, a
                # folder) is ITSELF a valid SUBTREE BlockSelector — the
                # composite matches every descendant block (a folder eye =
                # one subtree selector). No index guard: the index is built
                # on the /Root hierarchy, not the /data assembly paths, and a
                # non-matching selector is simply inert.
                want.add(path)
            elif self._rep_kind(rep_path) == "Frame":
                # the folder itself renders nothing
                if path != rep_path:
                    want.add(path)
                    self._paint_channel(view_id, scene, path, rep_path, resolve, eye_colored)
            elif path == rep_path:
                # Geometry/rep eye = the ONLY dataset hide/show.
                want.add(rep_path)
            else:
                # Array eye = colorBy only — it never forces the dataset
                # visible (so the grid can be hidden while its property
                # still colours the derived BlockedWellbores).
                self._paint_property(scene, path, rep_path, resolve, eye_colored)
        return want, eye_colored

    def _paint_channel(self, view_id, scene, path, rep_path, resolve, eye_colored):
        """A LOG CHANNEL is already its OWN block of the shared PDC: the
        Frame node owns no dataset, its channel does, and the C++ side builds
        that block through a vtkTubeFilter in VaryRadiusByScalar — the tube's
        very SHAPE is the channel value. So select and colour the CHANNEL
        leaf, never the Frame folder: selecting the folder pulls every
        channel in at once and paints it a flat solid colour, so neither the
        shape nor the colour would follow the eye. Costs zero extra proxy: it
        is the same composite."""
        try:
            found = resolve(rep_path, path, "POINTS", path)
            if found is not None:
                assoc, name, categories, categories_note = found
                scene.set_color(path, name, assoc or "POINTS",
                                label=self.property_label(path),
                                categories=categories,
                                categories_note=categories_note)
                eye_colored[path] = path
        except Exception as exc:
            print(f"[fespp] log channel color ({view_id}):", exc,
                  flush=True)

    def _paint_property(self, scene, path, rep_path, resolve, eye_colored):
        """The grid `rep_path` coloured by its property `path`, and the
        subsets that mirror its arrays. MR property: the VTK arrays are
        '<name>_real_<n>' — without a realization index the resolver looks
        for the bare name, finds nothing, and the eye silently colours
        nothing (`real_idx_for`, in the memo's key)."""
        try:
            found = resolve(rep_path, path, "CELLS", rep_path)
            if found is not None:
                assoc, name, categories, categories_note = found
                formula = derived_props.is_derived(path)
                label = self.derived_array_name(path) if formula else self.property_label(path)
                scene.set_color(rep_path, name, assoc or "CELLS",
                                label=label, categories=categories,
                                categories_note=categories_note)
                eye_colored[rep_path] = path
                # the subsets that mirror the grid's arrays (its blocked
                # wellbores) do not carry a formula's yet; a subset read
                # without the array (a fault's faces) keeps its own colour,
                # white otherwise
                for subset in ([] if formula else self.derived_rep_paths(rep_path)):
                    if subset not in eye_colored and self._holds(subset, name):
                        scene.set_color(subset, name,
                                        assoc or "CELLS",
                                        label=label,
                                        categories=categories,
                                        categories_note=categories_note)
                        eye_colored[subset] = path
        except Exception:
            pass

    def _unpaint(self, view_id, scene, eye_colored):
        """SolidColor fallback: a rep whose LAST array eye just closed
        reverts to its geometry solid colour — clear the anchor this eye set
        had driven."""
        for selector in self.eye_driven_colors.get(view_id, {}):
            if selector not in eye_colored:
                try:
                    scene.set_color(selector, "")
                except Exception:
                    pass
        self.eye_driven_colors[view_id] = eye_colored

    # ---- what follows the eyes ------------------------------------------------------

    def _isolates_of(self, view_id):
        """[(grid path, isolate)] of the live isolates of `view_id`."""
        return [(path, isolate) for (isolate_view, path), isolate
                in list((getattr(self.ctx, "grid_isolates", None) or {}).items()) if isolate_view == view_id]

    def _show_blocks(self, view_id, scene, paths, want):
        """The blocks `want` shown, the others hidden, and what draws from
        them following: the isolates, the masks of codes, the extracts."""
        # the blocks' visibility FIRST: an isolate and an extract decide
        # whether they draw from it (app/scene/occupancy), and following a
        # visibility not yet applied left them to the next pass (W1)
        etp_debug.etp_debug(f"eye({view_id}): paths={list(paths or [])} want={sorted(want)} "
                            f"visible_before={sorted(scene.visible_selectors())}")
        scene.set_visible_many(want, scene.visible_selectors() - want)
        # a live isolate of this view follows the eye's colour too: its crops
        # are its own displays, the composite's ColorBy never reaches them
        for path, isolate in self._isolates_of(view_id):
            try:
                # its cell mask follows the colour: when it changed the grid
                # is settled again (a mask gone may release it)
                if self.sync_isolate_colour(isolate, path, scene):
                    self.settle_isolate(view_id, path, path, scene)
            except Exception as exc:
                print(f"[fespp] isolate recolour ({view_id}):", exc, flush=True)
        # a grid shown, or painted anew, by a property whose table puts codes
        # at opacity 0 gets the mask that takes their cells out
        try:
            self.codes_mask_sync(view_id)
        except Exception as exc:
            print(f"[fespp] codes at opacity 0 ({view_id}):", exc, flush=True)
        # and so do its selection extracts
        for extract in list(self.extracts.get(view_id, [])):
            self.extract_colour(extract)

    def _push_cards(self, view_id):
        """The Attributes card displays the eye-driven colorBy (no picker
        there) — keep its label live for the active rep. After the flip: the
        Colormap card falls back to the table holding the bar, which is only
        known once the pass is done."""
        try:
            self.push_array_label(view_id)
            self.push_colormap_state(view_id)
            self.push_timereal_state(view_id)
        except Exception:
            pass

    def _settle_isolates(self, view_id, scene):
        """An isolated grid is drawn by its isolate, which the composite's
        visibility never reaches: its displays follow the eye here, and an
        isolate nothing needs any more (the NaN mask off because the colour
        moved to a node property) hands the block back."""
        for path, _isolate in self._isolates_of(view_id):
            try:
                self.settle_isolate(view_id, path, path, scene)
            except Exception as exc:
                print(f"[fespp] isolate eye ({view_id}):", exc, flush=True)

    def _after_pass(self, view_id, scene):
        """The wellheads, the Globe's marks and the time-depth model's
        columns follow the eyes; the view is framed on its first data."""
        self.wellheads_follow(view_id)
        self.globe_refresh_marks(view_id)
        # the time-depth model's columns, shown with its grid
        self._hook("time_depth_pins_refresh", None, view_id)
        # One-shot framing HERE, once blocks are actually visible: the
        # loaded reps' check runs before the born-visible cascade lands, and
        # nothing else frames the UTM data into view. Visible is drawn: an
        # object of the other domain is not, and a view framed on nothing
        # would never frame on its switch.
        if scene.shown_selectors() and view_id not in per_view_state.FRAMED:
            try:
                if self.frame_first(view_id):
                    per_view_state.FRAMED.add(view_id)
            except Exception:
                pass

    def wellheads_follow(self, view_id):
        """Wellhead companions (Text reps, outside the composite) follow
        their trajectory in the view they decorate: shown where it is drawn —
        its eye open, its domain the view's —, never on the Earth: a head
        sits at projected coordinates (D8)."""
        scene = self._scene_of(view_id)
        drawn = scene.shown_selectors() if scene is not None else set()
        for wellhead in self.selector.wellheads():
            if getattr(wellhead, "view_id", None) != view_id:
                continue
            trajectory = self.tree.find_path(wellhead.node_id)
            wellhead.set_visible(bool(trajectory) and trajectory in drawn and self.globe_scene(view_id) is None)
