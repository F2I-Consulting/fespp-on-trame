"""The per-view wiring of the 3D views: `wire_view` (the view manager calls
it for each view it creates), the scene made for a view (the Globe's, one
turn after its view), the toolbar of each view (units/view_wiring/toolbar),
the cards a view offers, opened and placed (`toggle_tool`, `card_geometry`),
and the node the Values view and the log view follow from a panel's tree.

trame @state.change handlers can never be unregistered — guard against a
second wire_view call for the same LIVE vid (panel rebuild / id reuse)
stacking N copies of the per-view handlers."""
import sys
from functools import partial

from fesviz.app.views import per_view_state
from fesviz.engine import geo
from fesviz.engine import node_facts
from fesviz.engine import tree_families
from fesviz.engine.state_defaults import z_scale_of
from fesviz.units.base import Unit
from fesviz.units.view_wiring.toolbar import Toolbar, families_held, lattice_rows, view_kind

# the panels whose tree the Values view follows while they are the active
# view: their kind -> the name of their tree's active node
PANEL_TREES = {"welllog": "welllog_tree_active__", "compare": "compare_tree_active__",
               "reconcile": "reconcile_tree_active__"}

# where a card may be docked; anything else floats
DOCKS = ("float", "left", "right", "bottom")


class ViewWiring(Unit):
    """The server side of the panel of a 3D view (app/views/view_panel: its
    scene, its toolbar, its card dock, its reading mouse), wired for each
    view the view manager makes, and of the node the Values view and the
    log view follow from a panel's tree.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the app's events, the multi-view, the
    active data source, the selector, the render scheduler, the active
    nodes, the open cards, the displays and the selection of the 3D views.
    The rest is named:

    - `apply_cmap_nodes(view_id, kind, nodes)`: the Colormap card's graph, edited in the browser, back on its table (units/colormap);
    - `axes_grid_titles(view_id, pv_view)`: the axes grid titled after the view's CRS (units/navigation);
    - `cursor_mode_off(view_id)`: the title bar's mouse back to the hand (units/title_bar);
    - `cursor_pos(view_id, sample)`: the readout's line of one sample of the pointer (app/features/cursor);
    - `defer(name, function, view_ids)`: a heavy work run one turn later, behind the views' wait bar (app/features/heavy);
    - `detect_crs()`: the projected CRS of the data, or None (app/features/globe);
    - `push_array_label(view_id)`: the name of what the view colours by (app/features/node_helpers);
    - `push_card_arrays(view_id, path)`: the arrays the cards list for the active node (app/features/node_helpers);
    - `push_colormap_state(view_id)`: the Colormap card projected from its table (units/colormap);
    - `push_globe_state(view_id)`: the Globe card's state (app/features/globe);
    - `push_slicer_state(view_id, isolate)`: the Geometry slicer card's state (units/slicers);
    - `push_threshold_note(view_id, path=None, rep_path=None)`: what the Property slicer card says (app/features/thresholds);
    - `push_threshold_state(view_id, isolate)`: the Property slicer card's chain (app/features/thresholds);
    - `push_volumetrics(view_id)`: the view's Volumetrics card (app/features/volumetrics);
    - `pv_view_of(view_id)`: the ParaView view of a view, or None (units/navigation);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `selection_off(view_id)`: the view's selected cells let go (app/features/selection_state);
    - `slicer_grid(view_id)`: (path, selector, scene) of the grid the slicers act on (units/slicers);
    - `threshold_isolate(view_id)`: (isolate, selector, scene) the Property slicer edits (units/slicers).
    """

    # what the view manager, the view's panel, its cards and the panels' trees call
    controllers = ("values_focus", "welllog_focus", "globe_build", "wire_bare_view", "wire_view", "card_geometry",
                   "card_visibility", "card_in_use", "close_tool", "toggle_tool")
    watches = (
        ("fespp_active_panel_id", "_follow_active_view"),
        # checking (or unchecking) a grid makes the slicers worth offering,
        # and changes what an open Thresholds card can say
        ("ui_loaded_rep_paths ui_loaded_array_paths selected_paths fespp_render_panels ui_open_tools_by_view"
         " assembly_rev ui_cube_grid_rows", "_on_loaded_reps"),
        ("ui_has_data", "_on_has_data"),
        ("ui_cube_grid_rows", "_tree_card_follows"),
    )
    # the title of each view's active node and the node its Values view
    # reads; per view: where its cards were left and how they open, the
    # Globe's flag and its wait while its scene is built, and the node the
    # log view brings to its middle
    owned_keys = {"ui_active_node_by_view": {}, "ui_values_key_by_view": {}, "ui_card_geometry__": None,
                  "ui_card_specs__": None, "ui_globe_mode__": None, "ui_globe_busy__": None, "welllog_focus__": None}

    def __init__(self, core, *, apply_cmap_nodes, axes_grid_titles, cursor_mode_off, cursor_pos, defer, detect_crs,
                 push_array_label, push_card_arrays, push_colormap_state, push_globe_state, push_slicer_state,
                 push_threshold_note, push_threshold_state, push_volumetrics, pv_view_of, rep_path_of, selection_off,
                 slicer_grid, threshold_isolate):
        self.active_data_source = core.active_data_source
        self.selector = core.selector
        self.scheduler = core.scheduler
        self.activation = core.activation
        self.cards = core.cards
        self.displays = core.displays
        self.selection = core.selection
        self.apply_cmap_nodes = apply_cmap_nodes
        self.axes_grid_titles = axes_grid_titles
        self.cursor_mode_off = cursor_mode_off
        self.cursor_pos = cursor_pos
        self.defer = defer
        self.detect_crs = detect_crs
        self.push_array_label = push_array_label
        self.push_card_arrays = push_card_arrays
        self.push_colormap_state = push_colormap_state
        self.push_globe_state = push_globe_state
        self.push_slicer_state = push_slicer_state
        self.push_threshold_note = push_threshold_note
        self.push_threshold_state = push_threshold_state
        self.push_volumetrics = push_volumetrics
        self.pv_view_of = pv_view_of
        self.rep_path_of = rep_path_of
        self.selection_off = selection_off
        self.slicer_grid = slicer_grid
        self.threshold_isolate = threshold_isolate
        self.toolbar = Toolbar(core, rep_path_of=rep_path_of, slicer_grid=slicer_grid,
                               volumetrics_rep=self.volumetrics_rep)
        # the live views wired once (see the module's docstring)
        self._wired_views = set()
        # view -> the node its Values view read last
        self._values_read = {}
        super().__init__(core)
        # a view switched to depth or time letters its axes again (app/features/view_domain)
        self.ctx.apply_axes_labels = self.apply_axes_labels

    # ---- the node the Values view and the log view follow ------------------------

    def values_focus(self, tree_kind, path):
        """A panel's tree (the log view's, the Statistics', the Log ↔ Grid
        one) made `path` its active node: the Values view reads it, until a
        3D view or its tree is used again (app/scene/activation)."""
        if path:
            self.activation.focused(str(tree_kind or ""), str(path))

    def welllog_focus(self, view_id, path):
        """The log view's tree made `path` its active node: the view brings
        its graph to its middle (engine/node_facts.log_view_focus); `n`
        counts the asks, so a node made active again is brought back."""
        key = f"welllog_focus__{view_id}"
        focus = node_facts.log_view_focus(self.tree, str(path or ""))
        asks = int((getattr(self.state, key, None) or {}).get("n") or 0) + 1
        self.state[key] = dict(focus, n=asks) if focus else None

    def _follow_active_view(self, fespp_active_panel_id=None, **_changes):
        """The Values view reads the active node of the active view's tree: a
        3D view's, or a panel's that has one; another panel made active (the
        Values view itself) changes nothing."""
        multi_view = self.multi_view()
        panel_id = str(fespp_active_panel_id or "")
        kind = multi_view.kind_of(panel_id) if multi_view is not None and panel_id else ""
        if kind == "render":
            self.activation.unfocused()
        elif kind in PANEL_TREES:
            path = getattr(self.state, PANEL_TREES[kind] + panel_id, None) or ""
            if path:
                self.activation.focused(kind, path)

    def volumetrics_rep(self, view_id):
        """The representation the Volumetrics card of this view cubes: the
        Reservoir tab's active node when it has cells with a volume (a grid,
        a cell sub-representation, a blocked wellbore), else the first loaded
        one — the slicer's rule, over a wider family."""
        return self.activation.target_of(view_id, "volumetrics")

    # ---- the scene of a view -------------------------------------------------------

    def _make_scene(self, view_id, pv_view, *, globe):
        """This view's scene.

        ``globe`` = the same data projected onto the Earth (the Globe
        view). It is KEYWORD-ONLY on purpose: a caller passing the view KIND
        positionally (the truthy string "render") would silently turn every
        view into a Globe; a positional call raises instead.

        The ActiveSource facade is passed, NOT the raw collector: the scene
        must follow the source that actually holds the data (ETP store after
        a connect) — ensure_main_rep self-heals on source flips."""
        scene = self._build_globe_scene(view_id, pv_view) if globe else self._build_plain_scene(view_id, pv_view)
        # the wellheads drawn in this view (never on the Earth, where they
        # would sit at projected coordinates), deleted with the view
        self.displays.add(
            view_id, "wellheads", "wellhead", None,
            follows_z=False,   # selector.apply_z_scale re-anchors every head
            close=lambda closed=view_id: self.selector.drop_view(closed))
        return scene

    def _build_globe_scene(self, view_id, pv_view):
        """The Globe's scene: the data projected onto the Earth, wrapped in
        the texture the session can afford, framed on the whole Earth."""
        from fesviz.engine.blockscope.globe_scene import GlobeScene
        granted, note = geo.earth_texture_affordable(self.state.ui_globe_texture)
        self.state.ui_globe_texture = granted
        self.state.ui_globe_texture_note = note
        scene = GlobeScene(view_id, pv_view, self.active_data_source, self.scheduler,
                           texture=geo.earth_texture_path(granted))
        self._keep_scene(view_id, scene)
        try:
            scene.set_zscale(z_scale_of(self.state, view_id))   # radial
            crs = self.detect_crs()
            scene.set_epsg(crs["epsg"] if crs else 0)
            scene.ensure_earth()
            scene.reconcile()
            scene.frame("earth")
            self.push_globe_state(view_id)
        except Exception as exc:
            print(f"[fespp] globe init error ({view_id}): {exc!r}", file=sys.stderr, flush=True)
        return scene

    def _build_plain_scene(self, view_id, pv_view):
        """A 3D view's scene, its main representation made at once."""
        from fesviz.engine.blockscope.pdc_scene import PdcScene
        scene = PdcScene(view_id, pv_view, self.active_data_source, self.scheduler)
        self._keep_scene(view_id, scene)
        scene.show_selection(self.selection.owner_vid in ("", view_id))
        scene._zscale = z_scale_of(self.state, view_id)
        try:
            # materialize main_rep NOW projected from the (empty) table —
            # a fresh composite rep would otherwise show ALL blocks.
            scene.reconcile()
        except Exception as exc:
            print(f"[fespp] pdc_scene init error ({view_id}):", exc, flush=True)
        return scene

    def _keep_scene(self, view_id, scene):
        """`scene` is the view's (`ctx.blockscope_scenes`), drawing the view's
        vertical domain — depth or time (app/features/view_domain) — before
        its first projection."""
        self.ctx.blockscope_scenes[view_id] = scene
        attach = getattr(self.ctx, "attach_view_domain", None)
        if attach is not None:
            attach(view_id, scene)

    def globe_build(self, view_id):
        """The Globe view's scene, now: the data projected onto the Earth,
        then the view's eyes replayed onto it; nothing once it is built.
        Its door runs it one turn after the view (`_globe_later`); a session
        restored runs it at once, before the Globe's code, framing and
        camera are put back."""
        view_id = str(view_id)
        if not per_view_state.is_live(view_id) or view_id in self.ctx.blockscope_scenes:
            return
        pv_view = self.pv_view_of(view_id)
        if pv_view is None:
            return
        self._make_scene(view_id, pv_view, globe=True)
        self.toolbar.refresh(view_id)
        self.apply_axes_labels(view_id)
        try:
            self.controller.on_eye_changed(
                view_id, list(getattr(self.state, f"visible_paths__{view_id}", None) or []))
        except Exception as exc:
            print(f"[fespp] globe eyes ({view_id}):", exc, flush=True)
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def _globe_later(self, view_id):
        """The Globe view on screen at once under its wait bar, its scene one
        turn later: the projection runs over every block and the eyes are
        replayed, seconds on a real grid (`heavy_pending` waits on it)."""
        self.state[f"ui_globe_busy__{view_id}"] = True
        self.defer(f"globe:{view_id}", partial(self._build_globe_now, view_id), [view_id])

    def _build_globe_now(self, view_id):
        """The Globe's scene built, its wait bar let go while the view lives."""
        try:
            self.globe_build(view_id)
        finally:
            if per_view_state.is_live(view_id):
                self.state[f"ui_globe_busy__{view_id}"] = False

    def apply_axes_labels(self, view_id):
        """The orientation axes of a view (bottom left) lettered after the
        data's CRS — E N Z for "Easting Northing" (`geo.axes_labels`), the
        whole names being in the pick readout; X Y Z on the Globe, whose axes
        are the Earth's, and before any CRS is known."""
        pv_view = self.pv_view_of(view_id)
        if pv_view is None:
            return
        globe = bool(getattr(self.state, f"ui_globe_mode__{view_id}", False))
        # the CRS of the view's vertical domain: T in a view switched to time
        labels = ("X", "Y", "Z") if globe else geo.axes_labels(self.ctx.view_crs(view_id))
        # the axes grid's titles follow the same CRS, shown or not
        self.axes_grid_titles(view_id, pv_view)
        changed = False
        for axis, text in zip("XYZ", labels):
            prop = f"OrientationAxes{axis}LabelText"
            try:
                if getattr(pv_view, prop) != text:
                    setattr(pv_view, prop, text)
                    changed = True
            except Exception as exc:
                print(f"[fespp] axes label ({view_id}):", exc, flush=True)
        if changed:
            self.scheduler.mark_dirty(view_id)

    # ---- what every view follows of the data -------------------------------------------

    def _scene_views(self):
        """The views with a scene, live or closing."""
        return list(getattr(self.ctx, "blockscope_scenes", None) or {})

    def _on_loaded_reps(self, **_changes):
        """What is read or drawn moved: each live view's toolbar, its
        Thresholds note and its axes follow."""
        for view_id in self._scene_views():
            if per_view_state.is_live(view_id):
                self.toolbar.refresh(view_id)
                self.push_threshold_note(view_id)
                self.apply_axes_labels(view_id)

    def _on_has_data(self, **_changes):
        """The first import populates every view's toolbar; a reset empties it."""
        from fesviz.app.views.tools_config import TOOLS, default_open_keys
        defaults = {}
        for view_id in self._scene_views():
            if not per_view_state.is_live(view_id):
                continue
            self.toolbar.refresh(view_id)
            # A view built before any import opened nothing; give it its
            # default cards now — but never override what the user arranged.
            if self.state.ui_has_data and not self.cards.keys(view_id):
                defaults[view_id] = default_open_keys(TOOLS, view_kind(self.state, view_id),
                                                      self.state.assembly_xml or "", lattice_rows(self.state))
        self.cards.set_many(defaults)

    def _tree_card_follows(self, **_changes):
        """The lattice grids are listed after the assembly: a view left with a
        Reservoir card that holds nothing shows the Seismic one, where they
        went."""
        held = families_held(self.state)
        first, seismic = tree_families.KEYS[0], tree_families.SEISMIC
        if first in held or seismic not in held:
            return
        moved = {}
        for view_id in self._scene_views():
            keys = self.cards.keys(view_id) if per_view_state.is_live(view_id) else []
            if first in keys and seismic not in keys:
                moved[view_id] = [seismic if key == first else key for key in keys]
        self.cards.set_many(moved)

    # ---- a view wired -----------------------------------------------------------------

    def wire_bare_view(self, view_id, pv_view, kind="bare"):
        """A view that draws one thing on its own — the Stratigraphy panel's
        velocity model (view_manager, `render_view: "bare"`): its state
        seeded, its axes lettered, its reading mouse wired, the velocity model drawn.
        No scene, no eyes, no tools, no colour handlers: nothing of the
        data is drawn there."""
        per_view_state.seed(self.state, view_id)
        if view_id in self._wired_views:
            return
        self._wired_views.add(view_id)
        self.apply_axes_labels(view_id)
        self._wire_cursor(view_id)

    def wire_view(self, view_id, pv_view, kind="render"):
        """A view the view manager made: its state seeded, its scene made
        (the Globe's one turn later), then once while it lives its toolbar,
        its axes, its reading mouse and what it follows of its own state."""
        per_view_state.seed(self.state, view_id)
        if kind == "globe":
            # what reads the flag (camera, navigation, picking, the title
            # bar) knows the Globe from its birth, before its scene exists
            self.state[f"ui_globe_mode__{view_id}"] = True
        # an exaggeration asked for before there was a view
        waiting_z = getattr(self.ctx, "zscale_no_view", None)
        if waiting_z:
            self.state[f"ui_scale_z__{view_id}"] = waiting_z
            self.ctx.zscale_no_view = None
        if view_id not in self.ctx.blockscope_scenes:
            if kind == "globe":
                self._globe_later(view_id)
            else:
                self._make_scene(view_id, pv_view, globe=False)
        if view_id in self._wired_views:
            return
        self._wired_views.add(view_id)
        # This view's toolbar, now that its state exists: the panel was built
        # before wiring, so its seeded list has not seen the `needs` gates yet.
        self.toolbar.refresh(view_id)
        self.apply_axes_labels(view_id)
        self._wire_cursor(view_id)
        self._follow_view_state(view_id)

    def forget_wiring(self, view_id):
        """The view `view_id` closed: a view opened again under its id is
        wired again."""
        self._wired_views.discard(str(view_id))

    def _watch(self, key, then):
        """`then(value)` each time the state key `key` changes. trame never
        unregisters it: a view's keys take theirs along when it closes
        (per_view_state.teardown)."""
        def changed(**values):
            then(values.get(key))
        self.state.change(key)(changed)

    def _wire_cursor(self, view_id):
        """The reading mouse of `view_id`: each sample of the pointer
        (`pos_ev__`, throttled client-side, written only while the mouse
        mode is on) read into the readout's line."""
        self._watch(f"pos_ev__{view_id}", partial(self._on_pointer, view_id))

    def _on_pointer(self, view_id, sample):
        if not per_view_state.is_live(view_id):
            return
        if not getattr(self.state, f"ui_cursor_mode__{view_id}", False):
            return
        self.state[f"ui_cursor_pos__{view_id}"] = self.cursor_pos(view_id, sample)

    def _follow_view_state(self, view_id):
        """What a 3D view follows of its own state: its Colormap card's graph
        edited in the browser, the rows a tick or a click make the Values
        card read, its active node, a colour asked from its tree."""
        self._watch(f"ui_cmap_colors__{view_id}", partial(self.apply_cmap_nodes, view_id, "colors"))
        self._watch(f"ui_cmap_opacities__{view_id}", partial(self.apply_cmap_nodes, view_id, "opacities"))
        # a view wired again under its id starts with no node read
        self._values_read[view_id] = ""
        self._watch(f"values_folder__{view_id}", partial(self._on_values_folder, view_id))
        self._watch(f"ui_values_node__{view_id}", partial(self._on_values_node, view_id))
        self._watch(f"active_path__{view_id}", partial(self._on_active, view_id))
        self._watch(f"colour_request__{view_id}", partial(self._on_colour_request, view_id))

    # ---- what a view's Values card and cards follow ------------------------------------

    def _values_node_moved(self, view_id):
        """The Values view is titled by the node it reads ("Values ·
        Facies"), a geometry by its object's name; the Geometry slicer
        follows the active node too."""
        path = self.activation.values_path(view_id)
        nodes = dict(self.state.ui_active_node_by_view or {})
        node_id = self.tree.find_node_id(path) if path else None
        nodes[view_id] = (self.tree.find_rep_title(node_id) or "") if node_id is not None else ""
        self.state.ui_active_node_by_view = nodes
        self.state.ui_values_key_by_view = {**(self.state.ui_values_key_by_view or {}), view_id: path or ""}
        self.toolbar.refresh(view_id)
        # another node invalidates the page shown; the same node, reached
        # another way (a folder's reading, then its row), keeps it
        if path != self._values_read[view_id]:
            self._values_read[view_id] = path
            if (self.state.ui_node_values_by_view or {}).get(view_id):
                self.controller.values_node_moved(view_id)

    def _on_values_folder(self, view_id, _folder):
        if per_view_state.is_live(view_id):
            self.activation.values_update(view_id)

    def _on_values_node(self, view_id, _node):
        if per_view_state.is_live(view_id):
            self._values_node_moved(view_id)

    def _on_active(self, view_id, path):
        """Feed THIS view's cards from the active tree node: the available
        arrays of its rep and the array it currently colours by."""
        if not per_view_state.is_live(view_id):
            return
        path = path or ""
        rep_path = self.rep_path_of(path) if path else ""
        # the cards follow it again, an object picked in their list let go
        if path:
            self.activation.unpinned(view_id)
        self.push_card_arrays(view_id, path)
        # the volumetrics card of this view follows its active grid
        self.push_volumetrics(view_id)
        # the Values card comes back to it from a folder ticked, and from
        # a panel's tree used last (activation.focus)
        folder_key = f"values_folder__{view_id}"
        if getattr(self.state, folder_key, None):
            self.state[folder_key] = []
        self.activation.unfocused()
        self.activation.values_update(view_id)
        self._values_node_moved(view_id)
        # (no XML here any more: the XML explorer is its own view, opened
        # by the XML button, the tree's and the render's right-click —
        # the manager, 15/10, found a third copy in this card confusing)
        self.push_array_label(view_id)
        self.lifecycle.emit("active_moved", vid=view_id)
        self._cards_follow(view_id, path, rep_path)

    def _cards_follow(self, view_id, path, rep_path):
        """The colour, slicer and threshold cards of the view follow its new
        active node."""
        try:
            self.push_colormap_state(view_id)
        except Exception as exc:
            print(f"[fespp] colormap projection error ({view_id}):", exc,
                  flush=True)
        # the view's one colour bar follows the table the card now
        # edits (engine/legends): drawn now, a click renders nothing else
        self.scheduler.flush()
        # Seed this view's slicer panel with the active grid's extents
        # (idle full-extent state, or the live isolate's if one exists).
        try:
            # keyed by the grid the slicers act on (the Reservoir tab's),
            # not by the displayed tab's node: a click on a wellbore must
            # not show a still-cut grid as idle
            grid_path = self.slicer_grid(view_id)[0]
            isolate = ((getattr(self.ctx, "grid_isolates", None) or {}).get((view_id, grid_path))
                       if grid_path else None)
            self.push_slicer_state(view_id, isolate)
        except Exception:
            pass
        self.push_threshold_note(view_id, path, rep_path)
        # the Thresholds card lists its (new) target's chain, not the
        # last grid's (04-verification D15)
        self.push_threshold_state(view_id, self.threshold_isolate(view_id)[0])

    def _on_colour_request(self, view_id, request):
        """The colormap icon on an array node colours that array's rep in THIS
        view ('solid' swatch -> COE). The PV view is resolved via multi_view
        at CALL time — capturing pv_view here would pin a deleted proxy for
        the life of this never-unregistered handler."""
        if not per_view_state.is_live(view_id):
            return
        request = request or {}
        # the tree's colour swatch sends 'solid' ("Edit colour"), the
        # array's colormap icon 'colormap': both open the editor on it
        if request.get("kind") not in ("colormap", "solid") or not request.get("path"):
            return
        rep_path = self.rep_path_of(request["path"])
        if not rep_path:
            return
        try:
            # the colorBy is owned by the eyes: the colormap icon
            # ACTIVATES the array node and OPENS this view's Colormap
            # editor on it (icon = open the COE)
            self.activation.activate(view_id, request["path"])
            self.cards.open(view_id, "colormap")
        except Exception as exc:
            print(f"[fespp] colour_request error ({view_id}):", exc,
                  file=sys.stderr, flush=True)

    # ---- the cards of a view ------------------------------------------------------------

    def card_geometry(self, tool_key, view_id, geometry):
        """Where a tool card of `view_id` was left — moved, resized or
        docked — kept per view so a page reload puts it back there. The
        card reports {x, y, w, h, dock}; nothing else is trusted."""
        if not tool_key or not view_id or not isinstance(geometry, dict):
            return
        key = f"ui_card_geometry__{view_id}"
        by_tool = dict(getattr(self.state, key, None) or {})
        kept = _kept_geometry(geometry)
        if by_tool.get(tool_key) == kept:
            return
        by_tool[tool_key] = kept
        self.state[key] = by_tool

    def card_visibility(self, event, view_id):
        """A card of the view's dock came on screen or went behind a tab. The
        last family tree on screen in any view is the one a Statistics view
        opens on (`ctx.last_tree_family`)."""
        event = event if isinstance(event, dict) else {}
        if event.get("id"):
            self.cards.seen(str(view_id), event["id"], bool(event.get("visible")))
            if event.get("visible") and event["id"] in tree_families.KEYS:
                self.ctx.last_tree_family = tree_families.NAMES[tree_families.KEYS.index(event["id"])]

    def card_in_use(self, card_id, view_id):
        """A card of the view's dock became the one in use. A family's tree
        brings back its own active node — the one it had last, else its
        first object read, else its first row —: the cards (slicers,
        thresholds, Values) follow a node of the tree in use, never another
        family's (the PO, 23/11)."""
        view_id = str(view_id or "")
        title = tree_families.title_of_key(str(card_id or ""))
        if not title or not per_view_state.is_live(view_id):
            return
        node = tree_families.node_brought_back(
            self.tree, title, self.activation.path(view_id), self.activation.by_tab(view_id).get(title.lower()),
            getattr(self.state, "selected_paths", None),
            getattr(self.state, f"ui_tree_layout__{view_id}", None) or "flat")
        if node:
            self.activation.activate(view_id, node, tab=title.lower())

    def close_tool(self, tool_key, view_id):
        """A card closed from its panel in the view's dock: closed as by its
        toolbar button, once (a second close asked meanwhile does nothing)."""
        if self.cards.is_open(str(view_id), tool_key):
            self.toggle_tool(tool_key, view_id)

    def toggle_tool(self, tool_key, view_id):
        """Open or close a tool's floating card in THIS view (per-view open
        set); a selection mode's button flips its mode instead."""
        from fesviz.app.views.tools_config import MODE_TOOLS
        open_keys = self.cards.keys(view_id)
        modes = {mode["key"]: mode for mode in MODE_TOOLS}
        if tool_key in modes:
            open_keys = self._toggle_mode(tool_key, view_id, open_keys, modes)
        elif self.cards.hidden(view_id, tool_key):
            # open behind another card's tab: its button brings it in
            # front, as a view's button does
            self.cards.reveal(view_id, tool_key)
            return
        else:
            open_keys = self._toggle_card(tool_key, view_id, open_keys)
        self.cards.set(view_id, open_keys)
        self._card_opened(tool_key, view_id, open_keys)

    def _toggle_mode(self, tool_key, view_id, open_keys, modes):
        """A MODE button: it flips a per-view state var, not a card. The
        open set still carries the key — that is what the toolbar
        highlights. Gives the open set."""
        spec = modes[tool_key]
        switched_on = tool_key not in open_keys
        self.state[f"{spec['var']}{view_id}"] = switched_on
        open_keys = [key for key in open_keys if key != tool_key] + ([tool_key] if switched_on else [])
        other = spec.get("excludes")
        if switched_on and other:
            open_keys = [key for key in open_keys if key != other]
            self.state[f"{modes[other]['var']}{view_id}"] = False
        if switched_on:
            # a selection takes the left button: the title bar's mouse
            # mode (show position, scene fixed) gives way to it
            self.cursor_mode_off(view_id)
        else:
            # the last selection tool off: its cells are deselected
            self.selection_off(view_id)
        return open_keys

    def _toggle_card(self, tool_key, view_id, open_keys):
        """A card opened (docked under its tree when it acts on a tree's
        node) or closed. Gives the open set."""
        from fesviz.app.views.widgets.card_dock import UNDER_TREE
        opening = tool_key not in open_keys
        open_keys = ([key for key in open_keys if key != tool_key] if tool_key in open_keys
                     else open_keys + [tool_key])
        if opening and tool_key in UNDER_TREE:
            self._place_under_tree(str(view_id), tool_key, open_keys)
        return open_keys

    def _place_under_tree(self, view_id, key, open_keys):
        """The card `key`, about to open in `view_id`, docked under the tree
        card of the view's active node (card_dock.tree_anchor): its spec says
        so, written before the open list so the dock reads both together."""
        from fesviz.app.views.widgets.card_dock import anchored_specs, tab_mate, tree_anchor
        active = self.activation.path(view_id)
        active_tree = (tree_families.key_of(self.state.assembly_xml or "", active, lattice_rows(self.state))
                       if active else "")
        specs_key = f"ui_card_specs__{view_id}"
        specs = getattr(self.state, specs_key, None) or {}
        placed = anchored_specs(specs, key, tree_anchor(key, open_keys, active_tree), tab_mate(key, open_keys))
        if placed != specs:
            self.state[specs_key] = placed

    def _card_opened(self, tool_key, view_id, open_keys):
        """What a slicer card shows as it is open."""
        # The Geometry slicer cuts with its rows only (the PO's manager,
        # 28/10: no "Enable" any more): opening the card shows them, it no
        # longer switches a Volume mode on; a row added is what cuts.
        if tool_key == "slicers" and tool_key in open_keys:
            try:
                rep_path, _selector, _scene = self.slicer_grid(view_id)
                self.push_slicer_state(view_id, self.ctx.grid_isolates.get((view_id, rep_path)) if rep_path else None)
            except Exception as exc:
                print(f"[fespp] geometry slicer at open ({view_id}):", exc, flush=True)
        # The Property slicer opens on the active property (the PO, 30/10):
        # a card with no box takes a box with it.
        if tool_key == "thresholds" and tool_key in open_keys:
            hook = getattr(self.ctx, "property_card_open", None)
            if hook is not None:
                try:
                    hook(view_id)
                except Exception as exc:
                    print(f"[fespp] property slicer at open ({view_id}):", exc, flush=True)


def _kept_geometry(geometry):
    """What is kept of where a card says it was left: x, y, w and h as
    floats (a NaN left out), its dock one of DOCKS, else "float"."""
    kept = {}
    for name in ("x", "y", "w", "h"):
        value = geometry.get(name)
        if isinstance(value, (int, float)) and value == value:
            kept[name] = float(value)
    dock = geometry.get("dock")
    kept["dock"] = dock if dock in DOCKS else "float"
    return kept
