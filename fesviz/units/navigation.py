"""3D navigation: where the camera of a 3D view looks and what it turns
around.

The Navigation card of a view frames the object active in its tree, centres
or zooms on the cells picked last, presets the axes (both signs), shows the
rotation centre and the graduated axes grid; the title bar, the trees' and
the view's right-click menus and the assistant ask for the same moves through
the same controllers. A framing travels to its target instead of jumping
(`_fly`).

The rest of the application reads the views through this unit:
`pv_view_of`, `nav_blocked`, `nav_note`, `rep_bounds`, `ticked_bounds`,
`axes_grid_scale`, `axes_grid_titles`."""
import asyncio
import math
import os
import time

from fesviz.engine import geo
from fesviz.engine import node_facts
from fesviz.engine import view_routing
from fesviz.engine.state_defaults import z_scale_of
from fesviz.units.base import Unit

# A frustum pick can carry hundreds of thousands of cells; walking each
# one through GetCell() to build a box is pointless past a few thousand
# (the extra cells cannot widen the box much, and each GetCell allocates).
BOUNDS_CELL_CAP = 4000

# A "Centre view here" / "Zoom here" / framing of the active object
# TRAVELS, like a camera move in a film, instead of jumping: the reader
# keeps sight of where the view goes (the PO, 15/10). CAMERA_FLIGHT_FPS
# frames a second for FESPP_CAMERA_FLIGHT_S seconds (0.6 by default, 0 to
# jump as before), eased in and out, each frame rendered and pushed. A
# click or a wheel notch in a view STOPS it where it is (the PO, 15/10);
# a newer flight in the same view takes over from where this one is.
CAMERA_FLIGHT_FPS = 25

# the axis presets, both signs (ParaView only ships +X/+Y/+Z buttons): where
# the eye stands seen from the focal point, and the way up the screen
AXIS_LOOKS = {"+x": ((1, 0, 0), (0, 0, 1)), "-x": ((-1, 0, 0), (0, 0, 1)),
              "+y": ((0, 1, 0), (0, 0, 1)), "-y": ((0, -1, 0), (0, 0, 1)),
              "+z": ((0, 0, 1), (0, 1, 0)), "-z": ((0, 0, -1), (0, 1, 0))}

PICK_FIRST = "Pick a cell first (hand or frustum tool)"


class Navigation(Unit):
    """The server side of the Navigation card of a 3D view (the widget
    `fesviz_navigation`, mounted by app/views/tools_config) and of the camera
    moves the title bar, the trees' and the view's right-click menus and the
    assistant ask for.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the render scheduler, the notifier, the selection
    of the 3D views, the app's events and the multi-view. The rest is named:

    - `blocks`: a node's representation and the blocks it is read in (engine/blocks.Blocks, made in app/boot);
    - `leaf_dataset(flat_index)`: the reader's dataset of one block, or None (units/selection_state).
    """

    # what the card, the title bar, the menus and the assistant call
    controllers = ("nav_set_pivot", "nav_pivot_toggle", "nav_axes_grid", "nav_center_on_pick",
                   "nav_zoom_active", "nav_frame_node", "nav_axis", "view_activate", "nav_reset",
                   "nav_zoom_step")
    events = (("view_closed", "_forget_flight_of"),)
    # per view: the rotation centre's cross shown, the axes grid shown, and
    # a zoom step stopped at the data of a Globe view, said under the view
    # (the zoom note, ui_zoom_note__, is the 3D view's readout: written here and by the wheel's wall)
    owned_keys = {"ui_nav_pivot_shown__": None, "ui_nav_axes_grid__": None}

    def __init__(self, core, *, blocks, leaf_dataset):
        self.scheduler = core.scheduler
        self.notifier = core.notifier
        self.selection = core.selection
        self.blocks = blocks
        self.leaf_dataset = leaf_dataset
        # view -> the generation of its camera flight: a newer flight, or the
        # view closing, takes the camera from the one in the air
        self._flights = {}
        super().__init__(core)

    # ---- the rotation centre, the axes grid ----------------------------------------

    def nav_set_pivot(self, view_id, at=None):
        """Drop the rotation centre WITHOUT moving the camera: on `at`, the
        point of the data the reader clicked (data space: the right-click
        menu's "Set rotation center here"), else on the last picked cells —
        the middle of a long cell (a log's tube runs the length of the
        hole) can be far off what was clicked. Rotation then turns around
        that point, and ParaView's own centre-of-rotation axes (the little
        cross) mark it — shown here so the choice is visible. A second pick
        moves the cross."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        picked = self.selection.last_pick.get(view_id)
        if pv_view is None or self.nav_blocked(view_id) or not (picked or at):
            if pv_view is not None and not picked:
                self.nav_note(view_id, PICK_FIRST)
            return
        if at is not None:
            centre = [float(at[0]), float(at[1]), float(at[2]) * z_scale_of(self.state, view_id)]
        else:
            bounds = self._picked_bounds(view_id, picked)
            if bounds is None:
                return
            centre = _centre(self._scaled_z(bounds, view_id))
        try:
            pv_view.CenterOfRotation = centre
            pv_view.CenterAxesVisibility = 1     # the cross marking the pivot
        except Exception as exc:
            print(f"[fespp] nav pivot ({view_id}):", exc, flush=True)
            return
        # the cross says it: no note
        self.state[f"ui_nav_pivot_shown__{view_id}"] = True
        self._draw(view_id)

    def nav_pivot_toggle(self, on, view_id):
        """The navigation card's "Show rotation centre" checkbox. Turning it
        ON puts the cross at the CURRENT centre of rotation (wherever the
        last pivot / reset left it); OFF hides it."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        if pv_view is None:
            return
        try:
            pv_view.CenterAxesVisibility = 1 if on else 0
        except Exception:
            pass
        self.state[f"ui_nav_pivot_shown__{view_id}"] = bool(on)
        self._draw(view_id)

    def nav_axes_grid(self, on, view_id):
        """The navigation card's "Axes grid" checkbox: ParaView's data axes
        grid around everything shown in THIS view, graduated in the units
        of the file — the scale and the orientation of the scene."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        if pv_view is None:
            return
        try:
            pv_view.AxesGrid.Visibility = 1 if on else 0
            if on:
                self.axes_grid_scale(pv_view, view_id)
                self.axes_grid_titles(view_id, pv_view)
        except Exception as exc:
            print(f"[fespp] axes grid error ({view_id}):", exc, flush=True)
            self.nav_note(view_id, f"Axes grid not available: {exc}")
            return
        self.state[f"ui_nav_axes_grid__{view_id}"] = bool(on)
        self._draw(view_id)

    # ---- framing, centring -----------------------------------------------------------

    def nav_center_on_pick(self, view_id, zoom=False, at=None):
        """Put the pivot (and optionally the framing) on the LAST picked
        cells of this view. Needs one pick first — the hand / frustum tool.
        `at`: the point of the data clicked (data space; the right-click
        menu, the double-click) — the view aims there, the picked cells only
        giving how much to take in: a cell of a well runs the length of the
        hole, and its middle can be far off what was clicked."""
        view_id = str(view_id or "")
        picked = self.selection.last_pick.get(view_id)
        if not picked:
            self.nav_note(view_id, PICK_FIRST)
            return
        bounds = self._picked_bounds(view_id, picked)
        if bounds is None:
            return
        if at is not None:
            half = [(bounds[1] - bounds[0]) / 2.0, (bounds[3] - bounds[2]) / 2.0, (bounds[5] - bounds[4]) / 2.0]
            bounds = [float(at[side // 2]) + (half[side // 2] if side % 2 else -half[side // 2])
                      for side in range(6)]
        # the camera's move says it: no note
        self._aim_at(view_id, bounds, bool(zoom))

    def nav_zoom_active(self, view_id):
        """Frame the object activated in THIS view's tree."""
        view_id = str(view_id or "")
        rep_path = self._framed_rep(getattr(self.state, f"active_path__{view_id}", None))
        if not rep_path:
            self.nav_note(view_id, "Activate an object in the tree first")
            return
        bounds = self.rep_bounds(rep_path)
        if bounds is None:
            self.nav_note(view_id, "That object has no loaded geometry")
            return
        self._aim_at(view_id, bounds, True)

    def nav_frame_node(self, path, view_id=None, zoom=False):
        """The tree's right-click "Centre / Zoom the 3D view on <object>":
        the active 3D view (or `view_id`) turns to the object — `zoom`
        brings it closer too — whatever is active (the PO, 20/10: a surface
        shown among many others could not be found). A folder takes in what
        it holds (a wellbore, its trajectory, logs and markers)."""
        view_id = str(view_id or view_routing.resolve_active_render_panel(self.state) or "")
        rep_path = self._framed_rep(path)
        if not view_id or not rep_path:
            return
        bounds = self.rep_bounds(rep_path)
        if bounds is None:
            self.nav_note(view_id, "That object is not loaded: tick it in the tree first")
            return
        # the camera's move says it: no note
        self._aim_at(view_id, bounds, bool(zoom))

    def _framed_rep(self, path):
        """What framing the node `path` takes in: its representation, or
        the node itself (a folder); "" for no node."""
        return (self.blocks.rep_path_of(path) or path) if path else ""

    # ---- the camera's presets and steps ------------------------------------------------

    def nav_axis(self, view_id, axis):
        """Axis preset, NEGATIVE ones included (ParaView only ships +X/+Y/+Z
        buttons). Keeps the current focal point as the pivot."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        if pv_view is None or self.nav_blocked(view_id):
            return
        look = AXIS_LOOKS.get(str(axis or "").lower())
        if look is None:
            return
        try:
            # where the camera IS (a drag in the browser leaves the proxy stale)
            camera = _camera_of(pv_view)
            focal = camera["foc"]
            distance = sum(value ** 2 for value in _offset(camera["pos"], focal)) ** 0.5 or 1.0
            pv_view.CameraFocalPoint = list(focal)
            pv_view.CameraPosition = _along(focal, look[0], distance)
            pv_view.CameraViewUp = list(look[1])
        except Exception as exc:
            print(f"[fespp] nav axis ({view_id}):", exc, flush=True)
            return
        self._link_and_draw(view_id)

    def view_activate(self, view_id):
        """Make THIS view the active one. The title-bar chrome stops the
        click that dockview would have used for it (or the tab would start
        dragging), so a control up there says it itself before acting — ptc's
        camera group drives the ACTIVE view, not the one it sits on."""
        view_id = str(view_id or "")
        multi_view = self.multi_view()
        if multi_view is None or not view_id:
            return
        try:
            multi_view._set_active(view_id)
        except Exception as exc:
            print(f"[fespp] view activate ({view_id}):", exc, flush=True)

    def nav_reset(self, view_id):
        """Fit everything, pivot re-centred (camera.reset_camera_centered)."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        if pv_view is None or self.nav_blocked(view_id):
            return
        from fesviz.app.views.camera import reset_camera_centered
        try:
            reset_camera_centered(pv_view)
        except Exception as exc:
            print(f"[fespp] nav reset ({view_id}):", exc, flush=True)
        self._link_and_draw(view_id)

    def nav_zoom_step(self, view_id, factor):
        """Zoom in / out by a fixed step (the title-bar buttons). Dollies
        along the view direction in perspective; in PARALLEL projection the
        camera distance changes nothing on screen, so the parallel scale is
        what has to move.

        Offered on the Earth too, unlike its neighbours: `nav_blocked`
        guards the framings, which aim at LOCAL-CRS bounds and in ECEF would
        point at the other side of the planet — this one reads no bounds at
        all, it slides the eye along the direction it already looks, which is
        exactly what the wheel does there."""
        view_id = str(view_id or "")
        pv_view = self.pv_view_of(view_id)
        if pv_view is None:
            return
        try:
            factor = float(factor)
        except (TypeError, ValueError):
            return
        if factor <= 0:
            return
        try:
            # where the camera IS (a drag in the browser leaves the proxy stale)
            camera = _camera_of(pv_view)
            if _parallel(pv_view):
                pv_view.CameraParallelScale = max(camera["ps"] * factor, 1e-9)
            elif not self._dolly(view_id, pv_view, camera, factor):
                return
        except Exception as exc:
            print(f"[fespp] nav zoom ({view_id}):", exc, flush=True)
            return
        self._link_and_draw(view_id)

    def _dolly(self, view_id, pv_view, camera, factor):
        """The eye of the perspective `camera` slid along the direction it
        looks, `factor` times as far from the focal point. False when it
        stays: at the focal point, or stopped at the data of a Globe view
        (said under the view)."""
        from fesviz.app.views.camera import WALL_NOTE, eye_is_inside, point_is_inside, visible_box
        focal = camera["foc"]
        pv_view.CameraFocalPoint = list(focal)
        to_eye = _offset(camera["pos"], focal)
        # never let the eye reach the focal point: the direction
        # would be lost and the camera could not be pulled back out
        if _length(to_eye) < 1e-12:
            return False
        eye = _along(focal, to_eye, factor)
        # the SAME wall the wheel stops at (camera.WheelWall): two
        # controls for one gesture must not disagree about where the
        # data begins. Only a step INWARDS is judged, and only from
        # outside — a camera already inside is left its way out.
        if factor < 1.0 and self.nav_blocked(view_id):
            # Globe views only: a plain 3D view may enter the data.
            # The DATA's box, as the wheel's wall reads it: the
            # Earth's cube always holds the camera
            box = visible_box(pv_view, data_only=True)
            if point_is_inside(box, eye) and not eye_is_inside(pv_view, box):
                self.state[f"ui_zoom_note__{view_id}"] = WALL_NOTE
                return False
        self.state[f"ui_zoom_note__{view_id}"] = ""
        pv_view.CameraPosition = eye
        return True

    # ---- what the rest of the application calls ---------------------------------------

    def pv_view_of(self, view_id):
        """The ParaView view of `view_id`, or None."""
        multi_view = self.multi_view()
        return multi_view.get_pv_view(view_id) if multi_view is not None else None

    def nav_blocked(self, view_id):
        """The Globe view draws in ECEF; every bound below is local-CRS, so
        aiming at one would throw the camera to the other side of the
        planet. The card is not built there; the title bar's gestures reach
        these controllers all the same."""
        return bool(getattr(self.state, f"ui_globe_mode__{view_id}", False))

    def nav_note(self, view_id, text):
        """`text` said under the view `view_id` (app/core/notifier)."""
        self.notifier.note(view_id, text)

    def rep_bounds(self, rep_path):
        """World bounds of every block of `rep_path`, or None. Resolves
        blocks through `blocks.of_rep` — the SAME walk the Attributes
        highlight and the cross-plot lasso use, so "frame this object" can
        never disagree with "highlight this object" about what it is."""
        try:
            rep_blocks = self.blocks.of_rep(rep_path)
        except Exception:
            return None
        bounds = [math.inf, -math.inf] * 3
        found = False
        for dataset, _flat_index in rep_blocks or ():
            if dataset is None or dataset.GetNumberOfPoints() == 0:
                continue
            _widen(bounds, dataset.GetBounds())
            found = True
        return bounds if found else None

    def ticked_bounds(self):
        """The bounds of the objects ticked, both domains, or None: the
        velocity model's own grid left out (the rows of its tree,
        units/time_depth_tree), its extent being the zone the time-depth
        law fills on its own (units/time_depth)."""
        bounds, found = [math.inf, -math.inf] * 3, False
        model_rows = tuple(self._hook("time_depth_tree_rows", ()))
        for rep_path in list(self.state.ui_loaded_rep_paths or []):
            if node_facts.is_under(rep_path, model_rows):
                continue
            rep_bounds = self.rep_bounds(rep_path)
            if not rep_bounds:
                continue
            found = True
            _widen(bounds, rep_bounds)
        return bounds if found else None

    def axes_grid_scale(self, pv_view, view_id):
        """The grid's labels read the file's depths whatever the vertical
        exaggeration: ParaView's DataScale divides the graduations by the
        scale the reps are drawn with."""
        try:
            pv_view.AxesGrid.DataScale = [1.0, 1.0, z_scale_of(self.state, view_id)]
        except Exception as exc:
            print("[fespp] axes grid scale error:", exc, flush=True)

    def axes_grid_titles(self, view_id, pv_view):
        """The axes grid's three titles after the data's CRS — "Easting (m)",
        "Northing (m)", "Elevation (m)" (`geo.axes_grid_titles`) — instead of
        ParaView's "X Axis" (the manager, 16/10); X Y Z on the Globe, whose
        axes are the Earth's."""
        globe = self.nav_blocked(view_id)
        titles = ("X", "Y", "Z") if globe else geo.axes_grid_titles(self.ctx.view_crs(view_id))
        try:
            grid = pv_view.AxesGrid
            for name, text in zip(("XTitle", "YTitle", "ZTitle"), titles):
                if getattr(grid, name) != text:
                    setattr(grid, name, text)
        except Exception as exc:
            print(f"[fespp] axes grid titles ({view_id}):", exc, flush=True)

    # ---- aiming ----------------------------------------------------------------------

    def _aim_at(self, view_id, bounds, zoom):
        """Point THIS view at `bounds`, travelling there (see `_fly`).
        `zoom=False` turns the camera, from where it stands, to put the
        target in the middle, and leaves the rotation centre where it is:
        centring is not choosing what to turn around, "Set rotation centre
        here" does that (the manager, 16/10, as in ParaView); `zoom=True`
        also brings the camera CLOSER to it — framed when that is closer than
        the camera already is, else half way in, a zoom never goes back out
        (the PO, 15/10) — and turns around it from then on."""
        pv_view = self.pv_view_of(view_id)
        if pv_view is None or not bounds or self.nav_blocked(view_id):
            return False
        scaled = self._scaled_z(bounds, view_id)
        centre = _centre(scaled)
        pivot = centre if zoom else None
        try:
            start = _camera_of(pv_view)
        except Exception as exc:
            print(f"[fespp] nav aim ({view_id}):", exc, flush=True)
            return False
        end = self._aim_end(view_id, pv_view, start, centre, scaled, zoom)
        return self._move_to(view_id, pv_view, start, end, pivot)

    def _aim_end(self, view_id, pv_view, start, centre, scaled, zoom):
        """Where the camera standing at `start` ends aimed at `centre`, the
        middle of the bounds `scaled` (their height as the view draws it):
        turned to it, or with `zoom` brought closer."""
        focal, position = start["foc"], start["pos"]
        # The camera as a cameraman holds it (the manager, 15/10: the pan
        # slid the eye sideways, through whatever stood beside it, and could
        # end with the target hidden behind something). The eye never walks
        # anywhere but straight at the target: "Centre" leaves it where it is
        # and TURNS it to the target, "Zoom" moves it along the line it
        # already sees the target on. A picked cell is on a surface the eye
        # sees, so the eye still sees it, and the move crosses nothing.
        to_eye = _offset(position, centre)
        current = _length(to_eye)
        if current < 1e-9:
            to_eye = _offset(position, focal)
            current = _length(to_eye) or 1.0
        direction = [value / current for value in to_eye]
        try:
            view_up = [float(value) for value in pv_view.GetActiveCamera().GetViewUp()]
        except Exception:
            view_up = [float(value) for value in pv_view.CameraViewUp]
        # a target straight above or below the eye would leave no "up" to
        # roll the image by: that one case keeps the former pan, and a zoom
        # the former viewing direction. In 2D the direction never changes:
        # the view slides and zooms, it does not turn.
        flat = str(getattr(self.state, f"ui_interaction_mode__{view_id}", "") or "").upper() == "2D"
        turnable = not flat and abs(sum(first * second for first, second in zip(direction, view_up))) < 0.995
        if not turnable:
            to_focal = _offset(position, focal)
            length = _length(to_focal) or 1.0
            direction = [value / length for value in to_focal]
        if zoom:
            return _zoom_end(pv_view, start, centre, scaled, direction, current)
        if turnable:
            # the eye stays, the camera turns: the target in the middle
            return {"foc": list(centre), "pos": list(position), "ps": start["ps"]}
        shift = _offset(centre, focal)
        return {"foc": list(centre), "pos": [first + second for first, second in zip(position, shift)],
                "ps": start["ps"]}

    def _move_to(self, view_id, pv_view, start, end, pivot):
        """The camera from `start` to `end`: flown, or put there at once
        when flights are off or it does not move; there, it turns around
        `pivot` (None: the rotation centre stays). False when the camera
        could not be moved."""
        seconds = _flight_seconds()
        before = start["foc"] + start["pos"] + [start["ps"]]
        after = end["foc"] + end["pos"] + [end["ps"]]
        moved = any(abs(was - will) > 1e-9 for was, will in zip(before, after))
        try:
            if seconds <= 0.0 or not moved:
                _put_camera(pv_view, end)
                self._settled(view_id, pv_view, pivot)
                return True
            # the flight starts where the camera IS: the proxy is put in step
            # with it first, nothing being drawn in between
            _put_camera(pv_view, start)
        except Exception as exc:
            print(f"[fespp] nav aim ({view_id}):", exc, flush=True)
            return False
        asyncio.ensure_future(self._fly(view_id, pv_view, start, end, pivot, seconds))
        return True

    async def _fly(self, view_id, pv_view, start, end, centre, seconds):
        """The camera travels from `start` to `end` in `seconds`, eased in
        and out, each frame drawn, and lands turning around `centre` (None:
        the rotation centre stays)."""
        from fesviz.app.views.camera import ACTIVITY, FLIGHTS, flight_frame
        generation = self._flights.get(view_id, 0) + 1
        self._flights[view_id] = generation
        frames = max(2, int(round(seconds * CAMERA_FLIGHT_FPS)))
        took_off = time.monotonic()
        # its frames are a move's: the log graphs keep their lay until it lands
        FLIGHTS.take_off(view_id)
        frame = 0
        try:
            while frame < frames:
                if self._flights.get(view_id) != generation:
                    return      # a newer flight took the camera
                if ACTIVITY.touched_since(took_off):
                    # a click or a wheel notch: stop HERE, and turn around
                    # what the view looks at now
                    self._flights.pop(view_id, None)
                    FLIGHTS.land(view_id)
                    self._settled(view_id, pv_view, _camera_of(pv_view)["foc"] if centre is not None else None)
                    self.nav_note(view_id, "Camera move stopped")
                    return
                # paced on the clock: a slow frame skips the ones it overran,
                # the flight lands on time
                frame = flight_frame(frame, frames, time.monotonic() - took_off, seconds)
                progress = frame / frames
                eased = progress * progress * (3.0 - 2.0 * progress)    # smoothstep: eased in and out
                _put_camera(pv_view, _between(start, end, eased))
                if frame == frames:
                    FLIGHTS.land(view_id)
                    self._settled(view_id, pv_view, centre)
                    return
                self._draw(view_id)
                await asyncio.sleep(max(0.0, took_off + seconds * (frame + 1) / frames - time.monotonic()))
        except Exception as exc:
            print(f"[fespp] camera flight ({view_id}):", exc, flush=True)
            try:
                FLIGHTS.land(view_id)
                _put_camera(pv_view, end)
                self._settled(view_id, pv_view, centre)
            except Exception as landing_exc:
                print(f"[fespp] camera landing ({view_id}):", landing_exc, flush=True)
        finally:
            if self._flights.get(view_id) == generation:
                self._flights.pop(view_id, None)
                FLIGHTS.land(view_id)

    def _forget_flight_of(self, vid):
        """A closed view's camera flight stops: it checks its generation.
        (`vid`: the event's keyword, app/core/lifecycle.)"""
        self._flights.pop(vid, None)

    # ---- the camera settled, drawn ------------------------------------------------------

    def _settled(self, view_id, pv_view, centre):
        """The camera is where it stays: the pivot on `centre` (None leaves
        it where it is), the linked views following, one frame."""
        if centre is not None:
            pv_view.CenterOfRotation = list(centre)
        # a nav move is a camera move: linked views must follow it exactly
        # as they follow a mouse drag (EndAnimation only fires on the mouse)
        try:
            self.controller.camera_link_sync(view_id)
        except Exception as exc:
            print(f"[fespp] nav link sync ({view_id}):", exc, flush=True)
        self._draw(view_id)

    def _link_and_draw(self, view_id):
        """The views linked to this one take its camera, one frame drawn."""
        try:
            self.controller.camera_link_sync(view_id)
        except Exception:
            pass
        self._draw(view_id)

    def _draw(self, view_id):
        """One frame of the view, drawn now."""
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    # ---- the bounds aimed at ---------------------------------------------------------

    def _picked_bounds(self, view_id, picked):
        """The world bounds of the cells `picked` last in the view, or None,
        said under it."""
        bounds = self._cells_bounds(picked, self.selection.points_of(view_id, pick=True))
        if bounds is None:
            self.nav_note(view_id, "The picked cells are no longer loaded")
        return bounds

    def _cells_bounds(self, flat_cells, points=()):
        """World bounds of a {flat_index: [cell ids]} map, or None; the
        ids of the flats in `points` are a point set's points."""
        bounds = [math.inf, -math.inf] * 3
        found = False
        # every object picked gets its share of the cap, so that the last
        # ones count in the box as much as the first
        picked_objects = sum(1 for cells in (flat_cells or {}).values() if cells)
        share = max(1, BOUNDS_CELL_CAP // max(1, picked_objects))
        for flat_index, cells in (flat_cells or {}).items():
            dataset = self.leaf_dataset(flat_index)
            if dataset is None:
                continue
            as_points = flat_index in points
            count = dataset.GetNumberOfPoints() if as_points else dataset.GetNumberOfCells()
            if len(cells) > share:
                # sample ACROSS the set, not its head: a prefix would box the
                # first corner only; the step rounded up reads at most `share`
                step = -(-len(cells) // share)
                cells = cells[::step]
            for cell in cells:
                if not (0 <= cell < count):
                    continue
                if as_points:
                    easting, northing, elevation = dataset.GetPoint(cell)
                    cell_bounds = (easting, easting, northing, northing, elevation, elevation)
                else:
                    cell_bounds = dataset.GetCell(cell).GetBounds()
                _widen(bounds, cell_bounds)
                found = True
        return bounds if found else None

    def _scaled_z(self, bounds, view_id):
        """Bounds carry RAW Z; the view draws Z exaggerated, so the camera
        must aim at the SCALED height or it frames empty space."""
        z_scale = z_scale_of(self.state, view_id)
        scaled = list(bounds)
        scaled[4] *= z_scale
        scaled[5] *= z_scale
        return scaled


# ---- the camera of a view ---------------------------------------------------------------

def _camera_of(pv_view):
    """Where the camera IS: the VTK camera, not the proxy's properties,
    which a mouse drag or a wheel notch in the browser leaves stale (a
    flight from them started from an old, farther view: "Zoom here"
    zoomed out, the PO 15/10; see camera.follow_z_scale)."""
    camera = pv_view.GetActiveCamera()
    if camera is not None:
        return {"foc": [float(value) for value in camera.GetFocalPoint()],
                "pos": [float(value) for value in camera.GetPosition()],
                "ps": float(camera.GetParallelScale())}
    return {"foc": [float(value) for value in pv_view.CameraFocalPoint],
            "pos": [float(value) for value in pv_view.CameraPosition],
            "ps": float(pv_view.CameraParallelScale)}


def _parallel(pv_view):
    """The camera's own projection: in 2D ParaView makes it parallel
    without telling the view's property."""
    try:
        return bool(pv_view.GetActiveCamera().GetParallelProjection())
    except Exception as exc:
        print("[fespp] camera projection, read on the view instead:", exc, flush=True)
        return bool(int(getattr(pv_view, "CameraParallelProjection", 0) or 0))


def _put_camera(pv_view, camera):
    """The view's camera set to `camera` ({foc, pos, ps})."""
    pv_view.CameraFocalPoint = list(camera["foc"])
    pv_view.CameraPosition = list(camera["pos"])
    pv_view.CameraParallelScale = camera["ps"]


def _zoom_end(pv_view, start, centre, scaled, direction, current):
    """Where a zoom on `centre` brings the camera standing at `start`,
    `current` away from it, eye along `direction`: the bounds `scaled`
    framed when that is closer, else half way in."""
    # straight at the target, from where the eye is
    diagonal = max(((scaled[1] - scaled[0]) ** 2 + (scaled[3] - scaled[2]) ** 2
                    + (scaled[5] - scaled[4]) ** 2) ** 0.5, 1e-6)
    try:
        view_angle = float(pv_view.CameraViewAngle) or 30.0
    except (TypeError, ValueError):
        view_angle = 30.0
    framed = (diagonal / 2.0) / max(math.tan(math.radians(view_angle / 2.0)), 1e-6) * 1.4
    distance = framed if framed < current else current * 0.5
    if _parallel(pv_view):
        # the scale zooms; an eye brought closer would only end
        # inside the data, cutting away what is behind it
        distance = current
    framed_scale = diagonal / 2.0 * 1.2
    scale = framed_scale if framed_scale < start["ps"] else start["ps"] * 0.5
    return {"foc": list(centre), "pos": _along(centre, direction, distance), "ps": scale}


def _between(start, end, eased):
    """The camera `eased` (0 to 1) of the way from `start` to `end`."""
    return {"foc": [first + (last - first) * eased for first, last in zip(start["foc"], end["foc"])],
            "pos": [first + (last - first) * eased for first, last in zip(start["pos"], end["pos"])],
            "ps": start["ps"] + (end["ps"] - start["ps"]) * eased}


def _flight_seconds():
    """How long a camera flight lasts: FESPP_CAMERA_FLIGHT_S, 0 to 3 s."""
    raw = os.environ.get("FESPP_CAMERA_FLIGHT_S", "0.6")
    try:
        return max(0.0, min(3.0, float(raw)))
    except ValueError:
        print(f"[fespp] FESPP_CAMERA_FLIGHT_S={raw!r} is not a number: 0.6 s", flush=True)
        return 0.6


# ---- points and bounds --------------------------------------------------------------------

def _offset(point, origin):
    """The vector from `origin` to `point`."""
    return [value - base for value, base in zip(point, origin)]


def _length(vector):
    """The length of `vector`."""
    return sum(value * value for value in vector) ** 0.5


def _along(origin, direction, distance):
    """The point `distance` times `direction` away from `origin`."""
    return [start + step * distance for start, step in zip(origin, direction)]


def _centre(bounds):
    """The middle of [xmin, xmax, ymin, ymax, zmin, zmax]."""
    return [(bounds[0] + bounds[1]) / 2.0, (bounds[2] + bounds[3]) / 2.0, (bounds[4] + bounds[5]) / 2.0]


def _widen(bounds, other):
    """`bounds` grown, in place, to take `other` in."""
    for low in (0, 2, 4):
        bounds[low] = min(bounds[low], other[low])
        bounds[low + 1] = max(bounds[low + 1], other[low + 1])
