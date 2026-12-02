"""The time-depth model's columns in the 3D views (units/time_depth_pins) over
a fake session: what the application calls keeps its names; the columns are
drawn where the model's grid is shown, on the view's table, at the view's
vertical scale, a label each; nothing is drawn again when nothing moved, and
they hide where the grid is not shown; a model not generated yet is
previewed — its box too, framed once — in the view in use in time, never in
depth, under the view's one bar while no table holds it; the view's colours
go to the card before each frame, the view's table starting on Viridis once;
the cursor reads a column, and the depth on the grid in a time view; a closed
view releases what it drew; round the Earth without a code nothing is drawn."""
from types import SimpleNamespace

import pytest

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.views import camera, per_view_state
from fesviz.engine.sources import leaf_rep
from fesviz.engine.utils import numfmt
from fesviz.units import time_depth_pins as module
from fesviz.units.time_depth_pins import TimeDepthPins
from tests.unit.test_view_domain_unit import Controller, MultiView, Scheduler, State

GRID, BOX = "/data/_model/_grid", "/data/_model"


class Proxy:
    """A ParaView proxy: each property set kept in the journal, in order."""

    def __init__(self, name, journal, **properties):
        self.__dict__.update({"name": name, "journal": journal, "output": None, "xml": "Representation", **properties})

    def __setattr__(self, key, value):
        self.journal.append((self.name, key, value))
        self.__dict__[key] = value

    def GetXMLName(self):
        return self.xml

    def GetClientSideObject(self):
        def set_output(data):
            self.journal.append((self.name, "SetOutput", data))
            self.__dict__["output"] = data
        return SimpleNamespace(SetOutput=set_output, GetOutputDataObject=lambda _port: self.output)

    def MarkModified(self, _proxy):
        self.journal.append((self.name, "MarkModified"))

    def UpdatePipeline(self):
        self.journal.append((self.name, "UpdatePipeline"))


class Lut(Proxy):
    """A colour table from blue to red over [low, high]."""

    def __init__(self, name, journal, low=1800.0, high=3200.0):
        super().__init__(name, journal, RGBPoints=[low, 0.0, 0.0, 1.0, high, 1.0, 0.0, 0.0], UseLogScale=0)

    def ApplyPreset(self, preset, rescale):
        self.journal.append((self.name, "ApplyPreset", preset, rescale))
        return preset == "Viridis"

    def RescaleTransferFunction(self, low, high):
        self.journal.append((self.name, "Rescale", low, high))

    def GetClientSideObject(self):
        def color(position, rgb):
            low, high = self.RGBPoints[0], self.RGBPoints[-4]
            share = (position - low) / (high - low)
            rgb[:] = [share, 0.0, 1.0 - share]
        return SimpleNamespace(GetColor=color)


class Pvsimple:
    """paraview.simple as the unit uses it: what it makes, finds and deletes."""

    def __init__(self, journal):
        self.journal, self.luts = journal, {}

    def TrivialProducer(self, registrationName):
        self.journal.append(("pvsimple", "TrivialProducer", registrationName))
        return Proxy(registrationName, self.journal)

    def Text(self, Text):
        self.journal.append(("pvsimple", "Text", Text))
        return Proxy(f"text {Text}", self.journal)

    def GetColorTransferFunction(self, name):
        return self.luts.setdefault(name, Lut(name, self.journal))

    def GetScalarBar(self, lut, pv_view):
        for representation in pv_view.Representations:
            if representation.xml == "ScalarBarWidgetRepresentation" and representation.LookupTable is lut:
                return representation
        bar = Proxy(f"bar of {lut.name}", self.journal, xml="ScalarBarWidgetRepresentation", LookupTable=lut,
                    Visibility=1)
        pv_view.Representations.append(bar)
        return bar

    def Delete(self, proxy):
        self.journal.append(("pvsimple", "Delete", proxy.name))


class Data:
    """A dataset of `count` points."""

    def __init__(self, count):
        self.count = count

    def GetNumberOfPoints(self):
        return self.count


class Cube:
    """A velocity model from 2000 to 3000 m/s: its columns' pins, its box, a
    depth twice the time."""

    def pins(self, _domain, columns, active):
        return {"lines": Data(4 * len(columns)), "points": Data(3 * len(columns)),
                "halo": Data(2) if active is not None else None,
                "labels": [(name, easting, northing, 50.0) for name, easting, northing, _law in columns]}

    def shell(self, _domain):
        return Data(8)

    def summary(self):
        return {"vmin": 2000.0, "vmax": 3000.0}

    def to_depth(self, _eastings, _northings, times):
        return [2.0 * time for time in times]


class Law:
    """A column's law: two intervals, 2000 then 3000 m/s."""

    def rows(self):
        return [(0.0, 0.0), (1000.0, 1000.0), (2500.0, 2000.0)]

    def velocities(self):
        return [2000.0, 3000.0]

    def to_depth(self, time):
        return 1.5 * time

    def to_time(self, depth):
        return depth / 1.5


class Scene:
    """A view's scene: what paints the model's grid, its tables, its bar."""

    def __init__(self, journal):
        self.journal, self.epsg, self.bar_table, self.luts = journal, None, None, {}
        self.block_state = {GRID: SimpleNamespace(color_array="Velocity", assoc="CELLS")}
        self.bars = SimpleNamespace(table=lambda: self.bar_table)

    def scoped_lut(self, array):
        return self.luts.setdefault(array, Lut(f"{array} of the view", self.journal))


@pytest.fixture
def session(monkeypatch):
    """The model's grid shown in view_1 (its scene, its render view), two
    columns C1 and C2, the first active: (core, world)."""
    journal = []
    pv_view = SimpleNamespace(Representations=[])
    world = SimpleNamespace(journal=journal, pv_view=pv_view, cube=Cube(), preview=None, card_views=set(),
                            domain="depth", pushed=[], framed=[], scene=Scene(journal), zone=(0.0, 1.0, 0.0, 1.0),
                            columns=[("C1", 100.0, 200.0, Law()), ("C2", 900.0, 400.0, Law())])

    def show(source, view):
        representation = Proxy(f"rep of {source.name}", journal, Input=source)
        view.Representations.append(representation)
        return representation

    monkeypatch.setattr(module, "pvsimple", Pvsimple(journal))
    monkeypatch.setattr(leaf_rep, "show_composite", show)
    monkeypatch.setattr(camera, "reset_camera_centered", lambda view: world.framed.append(view) or True)
    monkeypatch.setattr(per_view_state, "_LIVE", {"view_1", "view_2"})
    monkeypatch.setattr(per_view_state, "FRAMED", set())
    state = State(ui_loaded_rep_paths=[GRID], visible_paths__view_1=[GRID], fespp_last_render_panel_id="view_1",
                  fespp_render_panels=[{"id": "view_1"}], ui_scale_z__view_1=2.0)
    ctx = SimpleNamespace(
        blockscope_scenes={"view_1": world.scene}, colormap_presets={}, colormap_restored={},
        colormap_push=world.pushed.append, time_depth_tree_current=lambda: {"grid": GRID, "container": BOX},
        time_depth_tree_active_rows=lambda: [BOX], time_depth_cube=lambda: world.cube,
        time_depth_cube_key=lambda: "tdl:1", time_depth_columns=lambda: world.columns, time_depth_active=lambda: 0,
        time_depth_law=lambda: SimpleNamespace(extent_in_use=lambda: world.zone),
        time_depth_preview=lambda: (world.preview, "preview:1" if world.preview else ""),
        time_depth_card_views=lambda: world.card_views, view_domain_of=lambda view_id: world.domain)
    core = SimpleNamespace(state=state, controller=Controller(), ctx=ctx, tree=None, lifecycle=Lifecycle(),
                           scheduler=Scheduler(), multi_view=lambda: MultiView("view_1", pv_views={"view_1": pv_view}))
    TimeDepthPins(core)
    return core, world


def _made(world):
    """The names of the sources and texts made, in order."""
    return [entry[2] for entry in world.journal if entry[0] == "pvsimple" and entry[1] in ("TrivialProducer", "Text")]


def _set(world, name, key):
    """The values `key` of the proxy `name` was set to, in order."""
    return [entry[2] for entry in world.journal if entry[:2] == (name, key)]


# ---- the names -----------------------------------------------------------------------

def test_what_the_application_calls_keeps_its_names(session):
    core, world = session
    assert [keys for keys, _function in core.state.watchers] == [("fespp_last_render_panel_id",),
                                                                  ("ui_loaded_rep_paths",)]
    assert [len(core.lifecycle.subscribers(event)) for event in EVENTS] == [1, 0, 0, 0, 0]
    assert len(core.scheduler.listeners) == 1 and len(core.ctx.cursor_probes) == 1
    assert core.ctx.time_depth_law_listeners == [core.ctx.time_depth_pins_refresh]
    assert (core.state.ui_time_depth_colors or {}) == {} and world.journal == []


# ---- the columns ---------------------------------------------------------------------

def test_the_columns_are_drawn_where_the_grid_is_shown_on_the_view_s_table(session):
    core, world = session
    core.ctx.time_depth_pins_refresh()
    assert _made(world) == ["fesppTimeDepthPins_lines_view_1", "fesppTimeDepthPins_points_view_1",
                            "fesppTimeDepthPins_halo_view_1", "C1", "C2"]
    lines = "rep of fesppTimeDepthPins_lines_view_1"
    assert _set(world, lines, "LookupTable") == [world.scene.luts["Velocity"]]
    assert _set(world, lines, "Scale") == [[1.0, 1.0, 2.0]] and _set(world, lines, "Pickable") == [0]
    assert _set(world, "rep of text C2", "BillboardPosition") == [[900.0, 400.0, 100.0]]
    assert _set(world, "rep of fesppTimeDepthPins_halo_view_1", "DiffuseColor") == [list(module.F2I_GREEN)]
    assert ("mark_dirty", "view_1") in core.scheduler.calls and core.scheduler.calls[-1] == ("flush",)
    assert world.framed == [], "a model's grid frames its view itself"


def test_nothing_is_drawn_again_when_nothing_moved_and_hidden_where_the_grid_is_not_shown(session):
    core, world = session
    core.ctx.time_depth_pins_refresh()
    fed = len(_set(world, "fesppTimeDepthPins_lines_view_1", "SetOutput"))
    core.ctx.time_depth_pins_refresh("view_1")
    assert len(_set(world, "fesppTimeDepthPins_lines_view_1", "SetOutput")) == fed
    core.state.fire(ui_loaded_rep_paths=[])
    assert _set(world, "rep of fesppTimeDepthPins_lines_view_1", "Visibility")[-1] == 0
    assert _set(world, "rep of text C1", "Visibility")[-1] == 0
    core.state.fire(ui_loaded_rep_paths=[GRID])
    assert _set(world, "rep of fesppTimeDepthPins_lines_view_1", "Visibility")[-1] == 1


def test_a_model_not_generated_yet_is_previewed_in_the_view_in_use_in_time_only(session):
    core, world = session
    world.cube, world.preview, world.card_views = None, Cube(), {"view_1"}
    core.ctx.time_depth_tree_current = lambda: None
    core.state.visible_paths__view_1 = []
    core.ctx.time_depth_pins_refresh()
    assert _made(world) == [], "a view in depth draws nothing of it"
    world.domain = "time"
    core.ctx.time_depth_pins_refresh()
    assert _made(world)[:2] == ["fesppTimeDepthPins_box_view_1", "fesppTimeDepthPins_lines_view_1"]
    own = module.pvsimple.luts[module.LUT_NAME]
    assert ("fesppVelocityPins", "ApplyPreset", "Viridis", True) in world.journal
    assert ("fesppVelocityPins", "Rescale", 2000.0, 3000.0) in world.journal
    assert _set(world, "rep of fesppTimeDepthPins_box_view_1", "LookupTable") == [own]
    assert world.framed == [world.pv_view] and per_view_state.FRAMED == {"view_1"}
    world.columns = world.columns[:1]
    core.ctx.time_depth_pins_refresh()
    assert world.framed == [world.pv_view], "framed once"
    assert ("pvsimple", "Delete", "text C2") in world.journal


def test_the_preview_has_the_view_s_one_bar_while_no_table_holds_it(session):
    core, world = session
    world.cube, world.preview, world.card_views, world.domain = None, Cube(), {"view_1"}, "time"
    world.scene.block_state = {}
    core.ctx.time_depth_pins_refresh()      # drawn, then the frame
    bar = "bar of fesppVelocityPins"
    assert _set(world, bar, "Title") == [module.BAR_TITLE] and _set(world, bar, "Visibility") == [1]
    world.scene.bar_table = "the scene's"
    core.scheduler.mark_dirty("view_1")
    core.scheduler.flush()
    assert _set(world, bar, "Visibility") == [1, 0]


def test_round_the_earth_without_a_code_nothing_is_drawn(session):
    core, world = session
    world.scene.epsg = 0
    core.ctx.time_depth_pins_refresh()
    assert _made(world) == []


# ---- the colours ---------------------------------------------------------------------

def test_the_view_s_colours_go_to_the_card_before_each_frame_its_table_on_viridis_once(session):
    core, world = session
    core.scheduler.mark_dirty("view_1")
    core.scheduler.flush()
    colors = core.state.ui_time_depth_colors__view_1
    assert (colors["lo"], colors["hi"], colors["log"], len(colors["stops"])) == (1800.0, 3200.0, False, 16)
    assert colors["stops"][0] == "#0000ff" and colors["stops"][-1] == "#ff0000"
    assert core.state.ui_time_depth_colors == colors, "the model's view paints as the view in use"
    assert core.ctx.colormap_presets == {("view_1", "Velocity"): "Viridis"} and world.pushed == ["view_1"]
    writes = len(core.state.writes)
    core.scheduler.mark_dirty("view_1")
    core.scheduler.flush()
    assert len(core.state.writes) == writes and world.pushed == ["view_1"]
    assert [entry for entry in world.journal if entry[1] == "ApplyPreset"] == [
        ("Velocity of the view", "ApplyPreset", "Viridis", True)]


def test_a_table_a_session_wrote_back_keeps_its_colours(session):
    core, world = session
    core.ctx.colormap_restored[("view_1", "Velocity")] = True
    core.scheduler.mark_dirty("view_1")
    core.scheduler.flush()
    assert world.pushed == [] and not [entry for entry in world.journal if entry[1] == "ApplyPreset"]


# ---- the cursor, a view closed ---------------------------------------------------------

def test_the_cursor_reads_a_column_and_the_depth_on_the_grid_in_a_time_view(session):
    core, world = session
    core.ctx.time_depth_pins_refresh()
    targets, line = core.ctx.cursor_probes[0]
    assert [title for _dataset, title in targets("view_1")] == ["TDLaw", "TDLaw"] and targets("view_2") == []
    world.domain = "time"
    assert line("view_1", (120.0, 190.0, -1500.0), {"title": "TDLaw"}) == (
        f"C1   depth {numfmt.fmt_fixed(2250.0, 1)} m   TWT {numfmt.fmt_fixed(1500.0, 1)} ms"
        f"   interval {numfmt.fmt_int(3000.0)} m/s")
    assert line("view_1", (0.0, 0.0, -100.0), {"path": GRID}) == (
        f"depth {numfmt.fmt_fixed(200.0, 1)} m on the velocity model")
    world.domain = "depth"
    assert line("view_1", (0.0, 0.0, -100.0), {"path": GRID}) == ""


def test_a_closed_view_releases_what_it_drew(session):
    core, world = session
    core.ctx.time_depth_pins_refresh()
    core.lifecycle.emit("view_closed", vid="view_1")
    deleted = [entry[2] for entry in world.journal if entry[:2] == ("pvsimple", "Delete")]
    assert deleted == ["rep of fesppTimeDepthPins_lines_view_1", "fesppTimeDepthPins_lines_view_1",
                       "rep of fesppTimeDepthPins_points_view_1", "fesppTimeDepthPins_points_view_1",
                       "rep of fesppTimeDepthPins_halo_view_1", "fesppTimeDepthPins_halo_view_1",
                       "rep of text C1", "text C1", "rep of text C2", "text C2"]
    assert core.ctx.cursor_probes[0][0]("view_1") == []
