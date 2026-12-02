"""An object's own look (units/object_look) over a fake session: the card's
calls and the hooks the Colormap card and a session call keep their names; a
geometry node shows its object's colour and its opacity in that colour, a
property node the opacity under the property, a log frame the channel its eye
shows, nothing loaded nothing — written only when it moved; a colour set paints
every view, keeps its alpha and is kept for the session, a bad one refused;
an opacity goes to the solid colour or under the property, clamped, refused
where nothing is drawn; a session keeps the see-through objects of a view."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.units.object_look import ObjectLook
from tests.unit.test_colormap_unit import Controller, Journal, Scheduler, State
from tests.unit.test_globe_unit import Tree

GRID, PORO = "/data/_gf/_G", "/data/_gf/_G/_PORO"
WELL, FRAME, GR, DT = "/data/_W", "/data/_W/_F", "/data/_W/_F/_GR", "/data/_W/_F/_DT"
NODES = {GRID: ("IjkGrid", "Grid"), PORO: ("ContinuousProperty", "PORO"), WELL: ("Wellbore", "Well 1"),
         FRAME: ("Frame", "Logs"), GR: ("ContinuousProperty", "GR"), DT: ("ContinuousProperty", "DT")}


class LookTree(Tree):
    """The data tree, a representation titled as the tree shows it."""

    def find_rep_title(self, node_id):
        return f"{self.find_title(node_id)} (rep)"


def entry(color_array="", opacity=None, solid_opacity=None, visible=True):
    """A block entry of a scene: what paints it, its two opacities."""
    return SimpleNamespace(color_array=color_array, opacity=opacity, solid_opacity=solid_opacity, visible=visible,
                           solid_rgb=None)


class Scene:
    """A 3D view's composite as the look reads and sets it."""

    def __init__(self, journal, view_id, blocks):
        self.journal, self.view_id, self.block_state = journal, view_id, blocks

    def ensure_entry(self, rep):
        return self.block_state.setdefault(rep, entry())

    def reconcile(self):
        self.journal.note(self.view_id, "reconcile")


def _session(active=GRID):
    """The look of view_1 (G drawn at half opacity in its colour, PORO
    painting it at 0.8; the log GR shown, DT hidden) and view_2 (G alone);
    the active node of view_1 is `active`."""
    journal = Journal()
    scenes = {"view_1": Scene(journal, "view_1", {GRID: entry(solid_opacity=0.5),
                                                  GR: entry("GR"), DT: entry("DT", visible=False)}),
              "view_2": Scene(journal, "view_2", {GRID: entry()}), "view_3": None}
    state = State(journal, active_path__view_1=active, ui_loaded_rep_paths=[GRID, FRAME],
                  solid_color_by_rep={GRID: "#aabbcc80", FRAME: "#102030ff"})
    core = SimpleNamespace(state=state, controller=Controller(), ctx=SimpleNamespace(blockscope_scenes=scenes),
                           tree=LookTree(NODES), lifecycle=Lifecycle(), multi_view=lambda: None,
                           scheduler=Scheduler(journal))
    unit = ObjectLook(core, rep_path_of=lambda path: FRAME if path.startswith(FRAME) else GRID)
    journal.clear()
    return SimpleNamespace(unit=unit, core=core, call=core.controller, ctx=core.ctx, state=state, journal=journal,
                           scenes=scenes)


def _looks(session):
    """The looks written, in order."""
    return [entry[2] for entry in session.journal if entry[:2] == ("state", "ui_object_look__view_1")]


def test_the_card_s_calls_and_the_hooks_keep_their_names():
    session = _session()
    assert sorted(vars(session.call)) == ["object_color", "object_opacity"]
    assert not any(session.core.lifecycle.subscribers(event) for event in EVENTS) and session.state.watched == []
    assert session.state.ui_object_colors == {}
    assert all(callable(getattr(session.ctx, hook)) for hook in ("object_look_publish", "object_set_color",
                                                                 "object_set_opacity", "object_opacities"))


def test_a_geometry_node_shows_its_colour_and_its_opacity_in_that_colour():
    session = _session()
    session.ctx.object_look_publish("view_1")
    assert _looks(session) == [{"path": GRID, "label": "Grid (rep)", "node": "geometry", "color": "#aabbcc",
                                "painted": False, "opacity": 0.5}]
    assert list(_looks(session)[0]) == ["path", "label", "node", "color", "painted", "opacity"]


def test_a_property_node_shows_the_opacity_under_its_property():
    session = _session(active=PORO)
    session.scenes["view_1"].block_state[GRID] = entry("PORO", opacity=0.8, solid_opacity=0.5)
    session.unit.publish_look("view_1")
    assert _looks(session) == [{"path": GRID, "label": "Grid (rep)", "node": "property", "color": "#aabbcc",
                                "painted": True, "opacity": 0.8}]


def test_a_log_frame_shows_the_channel_its_eye_shows():
    session = _session(active=FRAME)
    session.unit.publish_look("view_1")
    assert _looks(session)[0]["path"] == GR and _looks(session)[0]["node"] == "property"
    session.state.active_path__view_1 = DT
    session.unit.publish_look("view_1")
    assert _looks(session)[-1]["path"] == DT and _looks(session)[-1]["opacity"] == 1.0
    assert _looks(session)[-1]["color"] == "#cccccc", "a channel has no colour of its own"


def test_nothing_loaded_shows_nothing_and_an_unchanged_look_is_not_written_again():
    session = _session()
    session.unit.publish_look("view_1")
    session.unit.publish_look("view_1")
    assert len(_looks(session)) == 1
    session.state.ui_loaded_rep_paths = []
    session.unit.publish_look("view_1")
    assert _looks(session)[-1] == {}
    session.unit.publish_look("view_9")
    assert session.state["ui_object_look__view_9"] is None, "{} over nothing is no change"


def test_a_colour_set_paints_every_view_keeps_its_alpha_and_is_kept_for_the_session(capsys):
    session = _session()
    session.call.object_color("#112233", "view_1")
    assert session.state.solid_color_by_rep == {GRID: "#11223380", FRAME: "#102030ff"}
    assert session.state.ui_object_colors == {GRID: "#112233"}
    rgb = (0x11 / 255.0, 0x22 / 255.0, 0x33 / 255.0)
    assert [scene.block_state[GRID].solid_rgb for scene in (session.scenes["view_1"], session.scenes["view_2"])] == [
        rgb, rgb]
    assert [entry for entry in session.journal if entry[0] != "state"] == [
        ("view_1", "reconcile"), ("mark_dirty", "view_1"), ("view_2", "reconcile"), ("mark_dirty", "view_2"),
        ("flush",)]
    assert _looks(session)[-1]["color"] == "#112233"
    assert "[fespp] journal object colour: /data/_gf/_G #112233" in capsys.readouterr().out
    assert session.ctx.object_set_color("/data/_new", "#445566ee") is True
    assert session.state.solid_color_by_rep["/data/_new"] == "#445566ff", "the object's alpha, opaque with none"


def test_a_bad_colour_is_refused_and_said(capsys):
    session = _session()
    session.call.object_color("red", "view_1")
    session.call.object_color(None, "view_1")
    assert session.unit.set_color("", "#112233") is False
    assert session.journal == []
    assert capsys.readouterr().out.count("[fespp] object colour: refused") == 3


def test_an_opacity_goes_to_the_solid_colour_on_a_geometry_and_under_the_property_on_a_property(capsys):
    session = _session()
    session.call.object_opacity(1.7, "view_1")
    grid = session.scenes["view_1"].block_state[GRID]
    assert (grid.solid_opacity, grid.opacity) == (1.0, None) and _looks(session)[-1]["opacity"] == 1.0
    session.state.active_path__view_1 = PORO
    session.call.object_opacity("0.25", "view_1")
    assert (grid.solid_opacity, grid.opacity) == (1.0, 0.25)
    session.call.object_opacity("half", "view_1")
    assert session.unit.set_opacity("view_3", GRID, 0.5) is False
    assert session.ctx.object_set_opacity("view_2", GRID, -2, True) is True
    assert session.scenes["view_2"].block_state[GRID].solid_opacity == 0.0
    out = capsys.readouterr().out
    assert "[fespp] object opacity (view_1): refused 'half'" in out
    assert "[fespp] object opacity (view_3): no object drawn to set it on" in out


def test_a_session_keeps_the_see_through_objects_of_a_view():
    session = _session()
    session.scenes["view_1"].block_state[GR].opacity = 0.3
    assert session.ctx.object_opacities("view_1") == {GR: 0.3}
    assert session.unit.opacities("view_1", True) == {GRID: 0.5}
    assert session.unit.opacities("view_3") == {} and session.unit.opacities("view_9", True) == {}
