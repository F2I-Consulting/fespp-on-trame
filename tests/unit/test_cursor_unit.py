"""The crosshair of a 3D view's mouse (units/cursor) over a fake session: the
view's call and the clean-up keep their names; the pointer is on the nearest
block the camera ray meets, in data space; a dataset is located once until it
changes, new data forgetting every locator; a dataset several rows hold is
named by the deepest; an isolated block is read on what its isolate, its
extracts and the features drawn in its place show; a feature's own line wins
through a see-through block only; a line is met within its pixels; the
readout names the file's axes and the elevation, or the time in a time view,
the wellbore, the cell and the value; on the Globe it is the ground."""
import sys
import types
from types import SimpleNamespace

import pytest

from fesviz.app.views import camera
from fesviz.engine import geo
from fesviz.engine import ray_pick
from fesviz.units import cursor as cursor_module
from fesviz.units.cursor import Cursor
from tests.unit.fake_session import Journal, Views, core_of

GRID, WELL, LOG = "/data/_grid", "/data/_well", "/data/_well/_frame/_gr"


def make_cursor(core, **lent):
    """The unit under test as boot makes it."""
    return Cursor(core, **lent)


class Reference:
    """vtkmodules' `reference`: a value a call writes back."""

    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Dataset:
    """A dataset the ray may meet: `hit` (distance along the ray, point,
    cell) where its cells do."""

    def __init__(self, name, hit=None, cells=8):
        self.name, self.hit, self.cells, self.mtime = name, hit, cells, 1

    def IsA(self, kind):
        return kind == "vtkDataSet"

    def GetNumberOfCells(self):
        return self.cells

    def GetAddressAsString(self, _kind):
        return f"0x{self.name}"

    def GetMTime(self):
        return self.mtime


class World:
    """What the cursor reads around it: the locators built and the
    segments they were asked about, the lines met within pixels."""

    def __init__(self):
        self.built, self.segments, self.lines = [], [], {}

    def locator(self):
        world = self

        class Locator:
            def SetDataSet(self, dataset):
                self.dataset = dataset

            def BuildLocator(self):
                world.built.append(self.dataset.name)

            def IntersectWithLine(self, start, end, tolerance, along, crossing, parametric, sub_id, cell_id):
                world.segments.append((list(start), list(end)))
                if self.dataset.hit is None:
                    return 0
                distance, point, cell = self.dataset.hit
                along.set(distance)
                crossing[:] = point
                cell_id.set(cell)
                return 1
        return Locator

    def near_lines(self, dataset, start, direction, pixel, scale=None):
        return self.lines.get(dataset.name)


class Scene:
    """A 3D view's scene: the selectors it shows, those isolated, their
    drawn opacity."""

    def __init__(self, shown, isolated=(), opacity=None):
        self.shown, self.isolated = list(shown), set(isolated)
        self.block_state = {selector: SimpleNamespace(drawn_opacity=lambda at=at: at)
                            for selector, at in (opacity or {}).items()}

    def shown_selectors(self):
        return list(self.shown)


@pytest.fixture
def session(monkeypatch):
    journal, world = Journal(), World()
    common = types.ModuleType("vtkmodules.vtkCommonCore")
    common.reference = Reference
    model = types.ModuleType("vtkmodules.vtkCommonDataModel")
    model.vtkStaticCellLocator = world.locator()
    monkeypatch.setitem(sys.modules, "vtkmodules", types.ModuleType("vtkmodules"))
    monkeypatch.setitem(sys.modules, "vtkmodules.vtkCommonCore", common)
    monkeypatch.setitem(sys.modules, "vtkmodules.vtkCommonDataModel", model)
    # the camera ray of pixel (x, y): from 100 above the data straight down
    monkeypatch.setattr(camera, "view_ray", lambda pv_view, x, y: ([float(x), float(y), 100.0], [0.0, 0.0, -200.0]))
    monkeypatch.setattr(ray_pick, "near_lines", world.near_lines)
    views = Views(journal, view_1="render", globe_1="globe")
    views.views = {"view_1": "pv view_1", "globe_1": "pv globe_1"}
    core = core_of(journal, views, selection=SimpleNamespace(extracts={}))
    core.state.ui_loaded_rep_paths = [GRID, WELL]
    datasets = {GRID: [Dataset("grid", hit=(0.6, [1.0, 2.0, -20.0], 7))], WELL: [Dataset("well")]}
    core.ctx.assembly_index = SimpleNamespace(datasets=lambda selector: [(d, 3) for d in datasets.get(selector, [])])
    core.ctx.blockscope_scenes = {"view_1": Scene([GRID, WELL])}
    core.ctx.view_crs = lambda view_id: {"axis_order": "Easting Northing"}
    titles = {GRID: "Grid G", WELL: "Well W-1"}
    globes = {"globe_1"}
    unit = make_cursor(core,
                cell_ijk=lambda dataset, cell: (cell, 2, 3) if dataset.name == "grid" else None,
                cell_value_text=lambda view_id, selector, dataset, cells, path="", near=None: (
                    f"PORO 0.25 at {cells}" if dataset.name == "grid" else ""),
                display_title=lambda path, fallback="": titles.get(path, fallback),
                display_xy=lambda sample, pv_view: (sample["x"], sample["y"]),
                globe_scene=lambda view_id: "the Earth" if view_id in globes else None,
                rep_path_of=lambda path: path,
                wellbore_title=lambda path: "W-1" if path.startswith(WELL) else "")
    journal.clear()
    return SimpleNamespace(core=core, call=core.controller, ctx=core.ctx, world=world, datasets=datasets,
                           journal=journal, unit=unit)


def _hit(session, x=10, y=20):
    return session.call.cursor_hit("view_1", x, y)


def test_the_view_s_call_and_the_clean_up_keep_their_names(session):
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == ["cursor_hit"]
    assert session.core.lifecycle.subscribers("new_data") == ["_new_data_locators"]
    assert session.ctx.cursor_locators == {} and session.journal == []


def test_over_nothing_the_pointer_is_on_nothing(session):
    assert session.call.cursor_hit("view_9", 10, 20) == (None, "")
    session.datasets[GRID][0].hit = None
    assert _hit(session) == (None, "")
    session.ctx.blockscope_scenes = {}
    assert _hit(session) == (None, "")


def test_the_pointer_is_on_the_nearest_block_the_ray_meets(session):
    assert _hit(session) == ([1.0, 2.0, -20.0], "Grid G")
    session.datasets[WELL][0].hit = (0.2, [1.0, 2.0, 60.0], 0)
    assert _hit(session) == ([1.0, 2.0, 60.0], "Well W-1")


def test_the_ray_is_brought_back_to_data_space(session):
    session.core.state.ui_scale_z__view_1 = 4.0
    _hit(session, 10, 20)
    assert session.world.segments[0] == ([10.0, 20.0, 25.0], [10.0, 20.0, -25.0])


def test_a_dataset_is_located_once_until_it_changes_and_new_data_forgets_them(session):
    _hit(session)
    _hit(session)
    assert session.world.built == ["grid", "well"]
    session.datasets[GRID][0].mtime = 2
    _hit(session)
    assert session.world.built == ["grid", "well", "grid"]
    session.core.lifecycle.emit("new_data")
    assert session.ctx.cursor_locators == {}
    _hit(session)
    assert session.world.built[-2:] == ["grid", "well"]


def test_a_dataset_several_rows_hold_is_named_by_the_deepest(session):
    log = Dataset("log", hit=(0.1, [0.0, 0.0, 5.0], 4))
    session.datasets[WELL] = [log]
    session.datasets[LOG] = [log]
    session.ctx.blockscope_scenes["view_1"].shown.append(LOG)
    assert _hit(session) == ([0.0, 0.0, 5.0], "_gr")
    assert session.world.built.count("log") == 1


def test_an_isolated_block_is_read_on_what_its_isolate_extracts_and_stand_ins_show(session, monkeypatch):
    crop, hidden = Dataset("crop", hit=(0.5, [0.0, 0.0, 0.0], 1)), Dataset("hidden", hit=(0.05, [0.0, 0.0, 0.0], 1))
    proxies = {name: SimpleNamespace(name=name, GetClientSideObject=lambda name=name: SimpleNamespace(
        GetOutputDataObject=lambda port: {"crop": crop, "hidden": hidden}[name])) for name in ("crop", "hidden")}
    shown = SimpleNamespace(GetRepresentation=lambda proxy, view: SimpleNamespace(
        Visibility=1 if proxy.name == "crop" else 0))
    monkeypatch.setattr(cursor_module, "pvsimple", shown)
    session.ctx.blockscope_scenes["view_1"].isolated = {GRID}
    session.ctx.grid_isolates = {("view_1", GRID): SimpleNamespace(colourable_sources=lambda: list(proxies.values())),
                                 ("view_2", GRID): None}
    assert _hit(session) == ([0.0, 0.0, 0.0], "Grid G")
    extract = Dataset("extract", hit=(0.2, [3.0, 3.0, 3.0], 2))
    session.core.selection.extracts["view_1"] = [
        {"visible": True, "selector": GRID, "title": "Selection 1",
         "ex": SimpleNamespace(GetClientSideObject=lambda: SimpleNamespace(GetOutputDataObject=lambda port: extract))}]
    assert _hit(session) == ([3.0, 3.0, 3.0], "Selection 1")
    stand_in = Dataset("graph", hit=(0.1, [4.0, 4.0, 4.0], 0))
    session.ctx.block_stand_ins = [lambda view_id, selector: [stand_in] if selector == GRID else []]
    assert _hit(session) == ([4.0, 4.0, 4.0], "Grid G")
    assert "hidden" not in session.world.built


def test_a_feature_s_line_is_read_through_a_see_through_block_only(session):
    column = Dataset("column", hit=(0.8, [9.0, 9.0, 9.0], 0))
    session.ctx.cursor_probes = [(lambda view_id: [(column, "Column C1")],
                                  lambda view_id, point, hit: f"column at {point[2]}")]
    assert _hit(session) == ([1.0, 2.0, -20.0], "Grid G")
    session.ctx.blockscope_scenes["view_1"] = Scene([GRID, WELL], opacity={GRID: 0.4})
    assert _hit(session) == ([9.0, 9.0, 9.0], "Column C1")
    # a feature's geometry is located afresh at each sample, never kept
    _hit(session)
    assert session.world.built.count("column") == 3 and "0xcolumn" not in session.ctx.cursor_locators


def test_a_line_is_met_within_its_pixels(session):
    session.world.lines["well"] = (0.3, [5.0, 5.0, 5.0], 11)
    assert _hit(session) == ([5.0, 5.0, 5.0], "Well W-1")


def test_the_readout_names_the_file_s_axes_the_elevation_and_what_is_hit(session):
    assert _readout(session).splitlines() == ["Easting 1.00   Northing 2.00   elevation -20.00",
                                              "Grid G   cell I 7 J 2 K 3", "PORO 0.25 at [7]"]
    session.ctx.view_crs = lambda view_id: {"time": True, "depth": True, "time_unit": "ms"}
    assert _readout(session).splitlines()[0] == "X 1.00   Y 2.00   time 20.00 ms"


def test_the_readout_names_the_wellbore_and_the_features_lines(session):
    session.datasets[WELL][0].hit = (0.2, [1.0, 2.0, 60.0], 0)
    session.ctx.cursor_probes = [(lambda view_id: [], lambda view_id, point, hit: f"probe at {point[2]}")]
    assert _readout(session).splitlines() == ["Easting 1.00   Northing 2.00   elevation 60.00",
                                              "wellbore W-1  ·  Well W-1", "probe at 60.0"]


def test_on_the_globe_the_readout_is_the_ground_under_the_pointer(session, monkeypatch):
    monkeypatch.setattr(geo, "ellipsoid_hit", lambda near, direction: (1.0, 2.0, 3.0) if near[0] < 100 else None)
    monkeypatch.setattr(geo, "geodetic_of", lambda x, y, z: (5.25, 60.5, 0.0))
    assert _readout(session, "globe_1") == ("lat 60.50000°   lon 5.25000°"
                                            "   on the WGS84 ellipsoid (ground, not the data)")
    assert _readout(session, "globe_1", x=500) == ""


def test_a_failure_leaves_the_readout_empty_and_is_said(session, capsys):
    session.ctx.view_crs = None
    assert _readout(session) == ""
    assert "[fespp] cursor position (view_1):" in capsys.readouterr().out
    assert _readout(session, sample={}) == ""


def _readout(session, view_id="view_1", x=10, sample=None):
    """What the per-view wiring writes on the readout's line for a sample
    of the pointer at (x, 20)."""
    return session.unit.cursor_pos(view_id, {"x": x, "y": 20} if sample is None else sample)
