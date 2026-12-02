"""The 3D views' navigation (units/navigation) over a fake session: what the
card, the title bar and the menus call keep their names; framing the active
object or a tree's node aims at its loaded blocks at the height the view
draws, and an object not read says so; centring on a pick boxes the picked
cells — across a big pick, not its head — or aims at the point clicked; the
rotation centre goes where clicked and the camera stays; the Globe refuses
the framings and not the zoom step, whose step into its data is refused and
said; an axis preset keeps the distance; the axes grid reads the file's
depths; a flight lands on its target, a wheel notch stops it where it is and
a view closed takes the camera from it."""
import asyncio
import math
import time
from types import SimpleNamespace

import pytest

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.scene.selection import Selection
from fesviz.app.views import camera
from fesviz.engine import geo
from fesviz.units.navigation import Navigation

# the middle of the grid G's blocks read, its height drawn twice exaggerated
CENTRE = [20.0, 50.0, -200.0]
PICK_FIRST = "Pick a cell first (hand or frustum tool)"


class _Controller:
    """A trame controller as a unit uses it: `set(name)` binds a function,
    read back as an attribute; the views whose linked cameras were asked to
    follow are kept in `calls`."""

    def __init__(self):
        self.calls = []

    def set(self, name):
        def bind(function):
            setattr(self, name, function)
            return function
        return bind

    def camera_link_sync(self, view_id):
        self.calls.append(view_id)


class _State(SimpleNamespace):
    """A trame state: names read and written at once, as attributes or as
    items; `change` keeps who watches which keys."""

    def __setitem__(self, key, value):
        setattr(self, key, value)

    def __getitem__(self, key):
        return getattr(self, key, None)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function.__name__))
            return function
        return bind


class _Camera:
    """The VTK camera of a `_View`: where its proxy puts it."""

    def __init__(self, view):
        self.view = view

    def GetFocalPoint(self):
        return tuple(self.view.CameraFocalPoint)

    def GetPosition(self):
        return tuple(self.view.CameraPosition)

    def GetParallelScale(self):
        return self.view.CameraParallelScale

    def GetViewUp(self):
        return tuple(self.view.CameraViewUp)

    def GetParallelProjection(self):
        return self.view.CameraParallelProjection


class _View:
    """A render view proxy, its camera 100 m south of the origin looking
    north at it, Z up."""

    def __init__(self, parallel=0):
        self.CameraFocalPoint = [0.0, 0.0, 0.0]
        self.CameraPosition = [0.0, -100.0, 0.0]
        self.CameraViewUp = [0.0, 0.0, 1.0]
        self.CameraViewAngle = 30.0
        self.CameraParallelScale = 40.0
        self.CameraParallelProjection = parallel
        self.CenterOfRotation = [0.0, 0.0, 0.0]
        self.CenterAxesVisibility = 0
        self.AxesGrid = SimpleNamespace(Visibility=0, DataScale=[1.0, 1.0, 1.0],
                                        XTitle="X Axis", YTitle="Y Axis", ZTitle="Z Axis")

    def GetActiveCamera(self):
        return _Camera(self)


class _Views:
    """The multi-view: its 3D views by id, and the ones made active."""

    def __init__(self, **views):
        self.views, self.activated = views, []

    def get_pv_view(self, view_id):
        return self.views.get(view_id)

    def _set_active(self, view_id):
        self.activated.append(view_id)


class _Block:
    """A dataset: its bounds and points; its `cells` cells side by side
    along X (cell i from x = i to i + 1, y 0 to 1, z -20 to -10)."""

    def __init__(self, bounds=(0.0,) * 6, points=8, cells=0):
        self.bounds, self.points, self.cells = bounds, points, cells
        self.cells_read = 0

    def GetBounds(self):
        return self.bounds

    def GetNumberOfPoints(self):
        return self.points

    def GetNumberOfCells(self):
        return self.cells

    def GetCell(self, cell):
        self.cells_read += 1
        return SimpleNamespace(GetBounds=lambda: (float(cell), cell + 1.0, 0.0, 1.0, -20.0, -10.0))


class _PointSet:
    """A point set's dataset."""

    def __init__(self, points):
        self.points = points

    def GetNumberOfPoints(self):
        return len(self.points)

    def GetPoint(self, index):
        return self.points[index]


class _Blocks:
    """engine/blocks.Blocks as the navigation reads it: the grid G (its
    property PORO under it) read in two blocks, an empty one and one gone;
    the surface S not read; asking for B's blocks fails."""

    def __init__(self):
        self.reps = {"/G": [(_Block((10.0, 20.0, 40.0, 60.0, -110.0, -100.0)), 0),
                            (_Block((15.0, 30.0, 45.0, 50.0, -100.0, -90.0)), 1),
                            (_Block((-1e9, 1e9, -1e9, 1e9, -1e9, 1e9), points=0), 2),
                            (None, 5)],
                     "/S": []}

    def rep_path_of(self, path):
        return "/G" if path.startswith("/G/") else None

    def of_rep(self, rep_path):
        if rep_path == "/B":
            raise RuntimeError("no reader")
        return self.reps.get(rep_path, [])


def _session(monkeypatch, *, flight=0, globe=False, parallel=0):
    """The navigation of the 3D view `view_1`, drawn twice exaggerated;
    camera flights of `flight` seconds (0: the camera jumps). The picks are
    read from block 3 (10 000 cells) and block 4 (two points)."""
    monkeypatch.setenv("FESPP_CAMERA_FLIGHT_S", str(flight))
    view = _View(parallel)
    views = _Views(view_1=view)
    state = _State(watchers=[], ui_scale_z__view_1=2.0, ui_globe_mode__view_1=globe)
    notes, drawn = [], []
    core = SimpleNamespace(
        state=state, controller=_Controller(), tree=None, lifecycle=Lifecycle(), multi_view=lambda: views,
        ctx=SimpleNamespace(view_crs=lambda view_id: {"view": view_id}),
        scheduler=SimpleNamespace(mark_dirty=drawn.append, flush=lambda: None),
        notifier=SimpleNamespace(note=lambda view_id, text: notes.append((view_id, text))),
        selection=Selection())
    datasets = {3: _Block(cells=10000), 4: _PointSet([(1.0, 2.0, -3.0), (5.0, 6.0, -7.0)])}
    unit = Navigation(core, blocks=_Blocks(), leaf_dataset=datasets.get)
    return SimpleNamespace(unit=unit, core=core, state=state, view=view, views=views, notes=notes,
                           drawn=drawn, links=core.controller.calls, datasets=datasets)


def _camera(view):
    """(focal point, eye, parallel scale) of `view`."""
    return list(view.CameraFocalPoint), list(view.CameraPosition), view.CameraParallelScale


def _unit_vector(point, origin):
    """The direction from `origin` to `point`."""
    length = math.dist(point, origin)
    return [(value - base) / length for value, base in zip(point, origin)]


def _in_flight(session, gesture=None):
    """`nav_frame_node` zooming on G, the event loop run until its flight
    is over; `gesture()` runs once it has taken off."""
    async def watch():
        session.unit.nav_frame_node("/G/PORO", "view_1", True)
        flights = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        await asyncio.sleep(0)
        if gesture is not None:
            gesture()
        await asyncio.wait_for(asyncio.gather(*flights), 3.0)
    asyncio.run(watch())


# ---- the names ---------------------------------------------------------------------

def test_what_the_card_and_the_doors_call_keep_their_names(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.core.controller) if name != "calls") == sorted([
        "nav_set_pivot", "nav_pivot_toggle", "nav_axes_grid", "nav_center_on_pick", "nav_zoom_active",
        "nav_frame_node", "nav_axis", "view_activate", "nav_reset", "nav_zoom_step"])
    assert session.state.watchers == []
    assert [event for event in EVENTS if session.core.lifecycle.subscribers(event)] == ["view_closed"]
    assert session.core.lifecycle.subscribers("view_closed") == ["_forget_flight_of"]
    # its keys are per view: nothing is written as it is made
    assert sorted(vars(session.state)) == ["ui_globe_mode__view_1", "ui_scale_z__view_1", "watchers"]
    session.unit.view_activate("view_1")
    session.unit.view_activate("")
    assert session.views.activated == ["view_1"]


# ---- framing an object ---------------------------------------------------------------

def test_the_bounds_of_what_is_ticked_leave_the_velocity_model_out(monkeypatch):
    """What the time-depth law's zone starts from: the blocks of the objects
    ticked, together; an object not read, or failing, adds nothing; the
    velocity model's own grid (the rows of its tree) never counts."""
    session = _session(monkeypatch)
    session.unit.blocks.reps["/H"] = [(_Block((0.0, 5.0, 0.0, 5.0, -300.0, -200.0)), 7)]
    session.state.ui_loaded_rep_paths = ["/G", "/S", "/B"]
    assert session.unit.ticked_bounds() == [10.0, 30.0, 40.0, 60.0, -110.0, -90.0]
    session.state.ui_loaded_rep_paths = ["/G", "/H"]
    assert session.unit.ticked_bounds() == [0.0, 30.0, 0.0, 60.0, -300.0, -90.0]
    session.core.ctx.time_depth_tree_rows = lambda: ["/H"]
    assert session.unit.ticked_bounds() == [10.0, 30.0, 40.0, 60.0, -110.0, -90.0]
    session.state.ui_loaded_rep_paths = ["/H", "/S"]
    assert session.unit.ticked_bounds() is None


def test_framing_the_active_object_zooms_on_its_blocks_at_the_height_drawn(monkeypatch):
    session = _session(monkeypatch)
    session.state.active_path__view_1 = "/G/PORO"
    start = list(session.view.CameraPosition)
    session.unit.nav_zoom_active("view_1")
    focal, eye, scale = _camera(session.view)
    assert focal == CENTRE, "its blocks read, the empty one left out, at the exaggerated height"
    diagonal = math.sqrt(20.0 ** 2 + 20.0 ** 2 + 40.0 ** 2)
    assert math.dist(eye, CENTRE) == pytest.approx(diagonal / 2 / math.tan(math.radians(15.0)) * 1.4), "framed"
    assert _unit_vector(eye, CENTRE) == pytest.approx(_unit_vector(start, CENTRE)), "on the line it saw it on"
    assert scale == pytest.approx(diagonal / 2 * 1.2)
    assert session.view.CenterOfRotation == CENTRE, "a zoom turns around what it zoomed on"
    assert session.links == ["view_1"] and session.drawn == ["view_1"]


def test_a_tree_s_centre_turns_the_camera_to_the_node_and_keeps_the_rotation_centre(monkeypatch):
    session = _session(monkeypatch)
    # the Statistics view in front: the 3D view used last turns
    session.state.fespp_active_panel_id = "compare_1"
    session.state.fespp_render_panels = [{"id": "view_1"}]
    session.state.fespp_last_render_panel_id = "view_1"
    session.unit.nav_frame_node("/G/PORO")
    assert _camera(session.view) == (CENTRE, [0.0, -100.0, 0.0], 40.0), "the eye stays, the camera turns"
    assert session.view.CenterOfRotation == [0.0, 0.0, 0.0]
    assert session.links == ["view_1"] and session.drawn == ["view_1"]


def test_no_object_active_or_an_object_not_read_is_said_and_the_camera_stays(monkeypatch):
    session = _session(monkeypatch)
    before = _camera(session.view)
    session.unit.nav_zoom_active("view_1")
    session.state.active_path__view_1 = "/S"
    session.unit.nav_zoom_active("view_1")
    session.unit.nav_frame_node("/S", "view_1", True)
    assert session.unit.rep_bounds("/B") is None, "a reader that fails frames nothing"
    assert session.notes == [("view_1", "Activate an object in the tree first"),
                             ("view_1", "That object has no loaded geometry"),
                             ("view_1", "That object is not loaded: tick it in the tree first")]
    assert _camera(session.view) == before and session.drawn == []


# ---- the picked cells -------------------------------------------------------------------

def test_centring_on_a_big_pick_boxes_cells_across_it_not_its_head(monkeypatch):
    session = _session(monkeypatch)
    session.core.selection.hold("view_1", {3: list(range(10000))}, pick=True)
    session.unit.nav_center_on_pick("view_1")
    # x from the first cell to the last, z drawn twice as deep: centred, not zoomed
    assert _camera(session.view) == ([5000.0, 0.5, -30.0], [0.0, -100.0, 0.0], 40.0)
    assert session.datasets[3].cells_read == 3334, "one cell in three, the last one with them"
    assert session.view.CenterOfRotation == [0.0, 0.0, 0.0]


class _ShiftedBlock(_Block):
    """A block whose cells stand 20 000 further along X."""

    def GetCell(self, cell):
        self.cells_read += 1
        return SimpleNamespace(GetBounds=lambda: (cell + 20000.0, cell + 20001.0, 0.0, 1.0, -20.0, -10.0))


def test_centring_on_two_big_objects_picked_boxes_both(monkeypatch):
    session = _session(monkeypatch)
    session.datasets[5] = _ShiftedBlock(cells=10000)
    session.core.selection.hold("view_1", {3: list(range(10000)), 5: list(range(10000))}, pick=True)
    session.unit.nav_center_on_pick("view_1")
    # each object reads its share of the cap, and the box goes from the first to the second
    assert session.datasets[3].cells_read == 2000 and session.datasets[5].cells_read == 2000
    # (sampled: the last cell read stands a few cells before the end)
    assert _camera(session.view)[0][0] == pytest.approx(15000.0, abs=5)


def test_centring_on_the_point_clicked_takes_in_the_pick_s_extent_around_it(monkeypatch):
    session = _session(monkeypatch)
    session.core.selection.hold("view_1", {4: [0, 1]}, pick=True, points=(4,))
    session.unit.nav_center_on_pick("view_1", True, at=(100.0, 200.0, -50.0))
    assert session.view.CameraFocalPoint == [100.0, 200.0, -100.0]
    assert session.view.CenterOfRotation == [100.0, 200.0, -100.0]


def test_no_pick_or_a_pick_no_longer_read_is_said(monkeypatch):
    session = _session(monkeypatch)
    session.unit.nav_center_on_pick("view_1")
    session.unit.nav_set_pivot("view_1")
    session.core.selection.hold("view_1", {9: [0]}, pick=True)
    session.unit.nav_center_on_pick("view_1")
    session.unit.nav_set_pivot("view_1")
    gone = "The picked cells are no longer loaded"
    assert [text for _view_id, text in session.notes] == [PICK_FIRST, PICK_FIRST, gone, gone]
    assert session.drawn == []


def test_the_rotation_centre_goes_where_clicked_and_the_camera_stays(monkeypatch):
    session = _session(monkeypatch)
    before = _camera(session.view)
    session.unit.nav_set_pivot("view_1", at=[1.0, 2.0, -3.0])
    assert session.view.CenterOfRotation == [1.0, 2.0, -6.0], "at the height drawn"
    assert session.view.CenterAxesVisibility == 1 and session.state.ui_nav_pivot_shown__view_1 is True
    assert _camera(session.view) == before and session.links == [] and session.drawn == ["view_1"]
    session.unit.nav_pivot_toggle(False, "view_1")
    assert session.view.CenterAxesVisibility == 0 and session.state.ui_nav_pivot_shown__view_1 is False


# ---- the Globe ----------------------------------------------------------------------

def test_the_globe_refuses_the_framings_and_not_the_zoom_step(monkeypatch):
    session = _session(monkeypatch, globe=True)
    session.state.active_path__view_1 = "/G/PORO"
    session.core.selection.hold("view_1", {3: [0]}, pick=True)
    before = _camera(session.view)
    session.unit.nav_zoom_active("view_1")
    session.unit.nav_frame_node("/G/PORO", "view_1", True)
    session.unit.nav_center_on_pick("view_1", True)
    session.unit.nav_axis("view_1", "+z")
    session.unit.nav_reset("view_1")
    session.unit.nav_set_pivot("view_1", at=[1.0, 2.0, 3.0])
    assert _camera(session.view) == before and session.drawn == [] and session.notes == []
    session.unit.nav_zoom_step("view_1", 2.0)
    assert session.view.CameraPosition == [0.0, -200.0, 0.0] and session.drawn == ["view_1"]


def test_a_zoom_step_into_the_globe_s_data_is_refused_and_said(monkeypatch):
    session = _session(monkeypatch, globe=True)
    monkeypatch.setattr(camera, "visible_box", lambda view, data_only=False: ((-10.0,) * 3, (10.0,) * 3))
    session.unit.nav_zoom_step("view_1", 0.05)
    assert session.view.CameraPosition == [0.0, -100.0, 0.0], "the eye stays out of the data"
    assert session.state.ui_zoom_note__view_1 == camera.WALL_NOTE and session.drawn == []
    session.unit.nav_zoom_step("view_1", 0.5)
    assert session.view.CameraPosition == [0.0, -50.0, 0.0] and session.state.ui_zoom_note__view_1 == ""


# ---- the camera's steps and presets --------------------------------------------------

def test_a_zoom_step_slides_the_eye_or_the_parallel_scale(monkeypatch):
    session = _session(monkeypatch)
    session.unit.nav_zoom_step("view_1", 0.5)
    assert session.view.CameraPosition == [0.0, -50.0, 0.0] and session.state.ui_zoom_note__view_1 == ""
    for refused in ("closer", 0, -1.0):
        session.unit.nav_zoom_step("view_1", refused)
    assert session.links == ["view_1"] and session.drawn == ["view_1"]
    parallel = _session(monkeypatch, parallel=1)
    parallel.unit.nav_zoom_step("view_1", 0.5)
    assert parallel.view.CameraParallelScale == 20.0 and parallel.view.CameraPosition == [0.0, -100.0, 0.0]


def test_an_axis_preset_keeps_the_distance_and_turns_the_way_up(monkeypatch):
    session = _session(monkeypatch)
    session.unit.nav_axis("view_1", "-Z")
    assert session.view.CameraPosition == [0.0, 0.0, -100.0] and session.view.CameraViewUp == [0, 1, 0]
    session.unit.nav_axis("view_1", "sideways")
    assert session.view.CameraPosition == [0.0, 0.0, -100.0]
    assert session.links == ["view_1"] and session.drawn == ["view_1"]


def test_reset_frames_everything_and_the_linked_views_follow(monkeypatch):
    session = _session(monkeypatch)
    reset = []
    monkeypatch.setattr(camera, "reset_camera_centered", reset.append)
    session.unit.nav_reset("view_1")
    assert reset == [session.view] and session.links == ["view_1"] and session.drawn == ["view_1"]


def test_the_axes_grid_reads_the_file_s_depths_and_its_titles_the_data_s_crs(monkeypatch):
    session = _session(monkeypatch)
    monkeypatch.setattr(geo, "axes_grid_titles",
                        lambda crs: ("Easting (m)", "Northing (m)", f"Elevation ({crs['view']})"))
    session.unit.nav_axes_grid(True, "view_1")
    grid = session.view.AxesGrid
    assert grid.Visibility == 1 and grid.DataScale == [1.0, 1.0, 2.0]
    assert (grid.XTitle, grid.YTitle, grid.ZTitle) == ("Easting (m)", "Northing (m)", "Elevation (view_1)")
    assert session.state.ui_nav_axes_grid__view_1 is True and session.drawn == ["view_1"]
    # on the Globe the axes are the Earth's
    session.state.ui_globe_mode__view_1 = True
    session.unit.axes_grid_titles("view_1", session.view)
    assert (grid.XTitle, grid.YTitle, grid.ZTitle) == ("X", "Y", "Z")
    # a view with no grid says so, and is not said to show one
    session.views.views["view_2"] = SimpleNamespace()
    session.unit.nav_axes_grid(True, "view_2")
    assert session.notes[-1][1].startswith("Axes grid not available")
    assert getattr(session.state, "ui_nav_axes_grid__view_2", None) is None


# ---- a flight -------------------------------------------------------------------------

def test_a_flight_lands_on_its_target_and_turns_around_it(monkeypatch):
    session = _session(monkeypatch, flight=0.2)
    monkeypatch.setattr(camera, "FLIGHTS", camera.CameraFlights())
    monkeypatch.setattr(camera, "ACTIVITY", camera.CameraActivity())
    flying = []
    _in_flight(session, lambda: flying.append(camera.FLIGHTS.flying("view_1")))
    assert flying == [True], "in the air, its frames are a move's"
    assert session.view.CameraFocalPoint == pytest.approx(CENTRE) and session.view.CenterOfRotation == CENTRE
    assert not camera.FLIGHTS.flying("view_1")
    # each frame drawn on the way, the linked views following once landed
    assert len(session.drawn) >= 2 and set(session.drawn) == {"view_1"} and session.links == ["view_1"]


def test_a_wheel_notch_stops_a_flight_where_it_is(monkeypatch):
    session = _session(monkeypatch, flight=0.5)
    monkeypatch.setattr(camera, "FLIGHTS", camera.CameraFlights())
    # its clock ahead of the flight's: the notch comes after the take-off
    activity = camera.CameraActivity(clock=lambda: time.monotonic() + 1.0)
    monkeypatch.setattr(camera, "ACTIVITY", activity)
    _in_flight(session, activity.touch)
    assert session.notes == [("view_1", "Camera move stopped")]
    assert session.view.CameraFocalPoint != pytest.approx(CENTRE), "stopped on the way"
    assert session.view.CenterOfRotation == session.view.CameraFocalPoint, "it turns around what it looks at"
    assert not camera.FLIGHTS.flying("view_1")


def test_a_view_closed_takes_the_camera_from_its_flight(monkeypatch):
    session = _session(monkeypatch, flight=0.5)
    monkeypatch.setattr(camera, "FLIGHTS", camera.CameraFlights())
    monkeypatch.setattr(camera, "ACTIVITY", camera.CameraActivity())
    _in_flight(session, lambda: session.core.lifecycle.emit("view_closed", vid="view_1"))
    assert session.view.CameraFocalPoint != pytest.approx(CENTRE) and session.links == []
    assert session.view.CenterOfRotation == [0.0, 0.0, 0.0]
