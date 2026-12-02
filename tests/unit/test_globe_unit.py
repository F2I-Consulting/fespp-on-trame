"""The Globe's server side (units/globe) over a fake session: the card's calls
keep their names and the Globe is offered until proven otherwise; the CRS of
the data is the depth one, kept by what the reader holds, a time view's the
time one, a codeless one only when asked; a CRS taken for want of the domain
asked is asked again once the reader moves; the top bar offers the Globe on a
projected code and hides it with the data's reason, keeping it once something
projected; the card says the CRS, the extent in metres and in degrees, where
the data lands and what looks wrong; a typed code projects the view and flies
back; the framings, the marks, the imagery, the Earth's opacity and the eyes
of a view split for the Globe."""
from pathlib import Path
from types import SimpleNamespace

import fesviz
from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.views import per_view_state
from fesviz.app.views.camera import FROM_THE_SOUTH
from fesviz.engine import geo, repo_query
from fesviz.units import globe as globe_unit
from fesviz.units.globe import Globe
from tests.unit.test_colormap_unit import Controller, Journal, Scheduler, State as _State

TEXTURES = [{"value": "2k", "label": "Low", "title": "Low"}, {"value": "4k", "label": "Medium", "title": "Medium"}]
# the data's CRS objects, as the reader's query channel gives their fields
DEPTH = {"epsg": "23031", "title": "ED50 / UTM zone 31N", "time_crs": "false", "axis_order": "Easting Northing"}
TIME = {"epsg": "23031", "title": "ED50 / UTM zone 31N (time)", "time_crs": "true"}
CODELESS = {"title": "local", "projected_reason": "unknown: the file names no code"}
GEOGRAPHIC = {"epsg": "4230", "title": "ED50", "time_crs": "false"}
PATHS = {"W": "/data/_W", "T": "/data/_W/_T", "F": "/data/_W/_F", "G": "/data/_gf/_G", "S": "/data/_S"}
NODES = {PATHS["W"]: ("Wellbore", "Well 1"), PATHS["T"]: ("WellboreTrajectory", "trajectory"),
         PATHS["F"]: ("Frame", "logs"), PATHS["G"]: ("IjkGrid", "SolidColor"), "/data/_gf": ("GridContainer", "Grid"),
         PATHS["S"]: ("Horizon", "Top")}


class State(_State):
    """A trame state, `setdefault` included."""

    def setdefault(self, name, value):
        if name not in self._values:
            self[name] = value


class Tree:
    """The data tree as the Globe reads it: {path: (kind, title)}, a node's
    parent the path above it."""

    def __init__(self, nodes):
        self.paths = list(nodes)
        self.nodes = nodes

    def find_node_id(self, path):
        return self.paths.index(path) + 1 if path in self.nodes else None

    def find_path(self, node_id):
        return self.paths[node_id - 1]

    def find_type(self, node_id):
        return self.nodes[self.find_path(node_id)][0]

    def find_title(self, node_id):
        return self.nodes[self.find_path(node_id)][1]

    def find_parent_node_id_with_type(self, node_id, kind):
        path = self.find_path(node_id)
        while "/" in path.strip("/"):
            path = path.rsplit("/", 1)[0]
            if self.nodes.get(path, ("",))[0] == kind:
                return self.find_node_id(path)
        return None


class Reader:
    """The reader as the Globe asks it (engine/repo_query patched to read
    it): its assembly tag, its CRS objects, the files given to the collector;
    `channel` False for a plugin build without the query channel."""

    def __init__(self, journal, crs=(), files=1):
        self.journal, self.files, self.assembly_tag, self.channel = journal, files, 1, True
        self.crs = {f"crs-{index}": dict(fields) for index, fields in enumerate(crs)}

    def GetProperty(self, name):
        return SimpleNamespace(GetNumberOfElements=lambda: self.files) if name == "Files" else None


def _tag(source):
    source.journal.note("tag")
    if not source.channel:
        raise repo_query.ChannelMissing("no query channel")
    return source.assembly_tag


def _object_uuids(source, type_name, cache_tag=None):
    source.journal.note("object_uuids", type_name, cache_tag)
    return list(source.crs)


def _object_fields(source, uuid, cache_tag=None):
    source.journal.note("object_fields", uuid, cache_tag)
    return source.crs[uuid]


class GlobeScene:
    """A Globe view's scene (named as the real one) as the Globe reads it."""

    def __init__(self, journal, view_id, epsg=0, bounds=None, center=None, shown=(), blocks=()):
        self.journal, self.view_id = journal, view_id
        self.epsg, self.mode, self.earth_opacity, self._framed = epsg, "earth", 1.0, None
        self.bounds, self.center, self.points = bounds, center, 0
        self.shown, self.isolated = list(shown), set()
        self.block_state = {selector: None for selector in blocks}
        self.geo = SimpleNamespace(get_source=lambda: SimpleNamespace(
            GetDataInformation=lambda: SimpleNamespace(GetNumberOfPoints=lambda: self.points)))
        self.marks_fail = False

    def projected_bounds(self):
        return self.bounds

    def geographic_center(self):
        return self.center

    def visible_selectors(self):
        return list(self.shown)

    def shown_selectors(self):
        return list(self.shown)

    def frame(self, mode, selector=None):
        self.journal.note(self.view_id, "frame", mode, selector)
        self.mode, self._framed = mode, selector

    def set_epsg(self, epsg):
        self.journal.note(self.view_id, "set_epsg", epsg)
        self.epsg = epsg

    def set_earth_opacity(self, value):
        self.journal.note(self.view_id, "set_earth_opacity", value)
        self.earth_opacity = value

    def set_texture(self, path):
        self.journal.note(self.view_id, "set_texture", path)

    def set_marks(self, labels, shown):
        if self.marks_fail:
            raise RuntimeError("no locator")
        self.journal.note(self.view_id, "set_marks", dict(labels), set(shown))


class Batcher:
    """The state batcher: what is scheduled runs when the slider rests (`fire`)."""

    def __init__(self, journal):
        self.journal, self.armed = journal, {}

    def schedule(self, key, callback, delay=None):
        self.journal.note("schedule", key)
        self.armed[key] = callback

    def fire(self):
        armed, self.armed = self.armed, {}
        for callback in armed.values():
            callback()


def _session(monkeypatch, crs=(DEPTH,), scenes=None, package_imagery=False):
    """The Globe of a session whose reader holds the CRS objects `crs`; the
    views `scenes` ({view: scene}) live, globe_1 a Globe view of the data's
    code unless given; the Earth imagery the package's own with
    `package_imagery` (the machine's memory unread), else two fakes."""
    journal = Journal()
    reader = Reader(journal, crs)
    monkeypatch.setattr(repo_query, "tag", _tag)
    monkeypatch.setattr(repo_query, "object_uuids", _object_uuids)
    monkeypatch.setattr(repo_query, "object_fields", _object_fields)
    monkeypatch.setattr(geo, "epsg_problem",
                        lambda epsg: None if int(epsg) in (23031, 32631) else f"EPSG:{epsg} is a geographic CRS")
    monkeypatch.setattr(geo, "axis_names", lambda epsg: None)
    monkeypatch.setattr(geo, "geographic_of", lambda epsg, xs, ys: ([2.0 + x / 1e5 for x in xs],
                                                                      [56.0 + y / 1e7 for y in ys]))
    if package_imagery:
        monkeypatch.setattr(geo, "memory_available_mb", lambda: None)
    else:
        monkeypatch.setattr(geo, "earth_textures_available", lambda: [dict(texture) for texture in TEXTURES])
        monkeypatch.setattr(geo, "earth_texture_affordable",
                            lambda quality: ("4k", "16k imagery needs ~1066 MB") if quality == "16k" else (quality, ""))
        monkeypatch.setattr(geo, "earth_texture_path", lambda quality: f"/assets/earth-{quality}.jpg")
    monkeypatch.setattr(globe_unit, "GlobeScene", GlobeScene)
    monkeypatch.setattr(globe_unit, "reset_camera_centered",
                        lambda pv_view, look=None: journal.note("reset_camera_centered", pv_view, look) or True)
    if scenes is None:
        scenes = {"globe_1": GlobeScene(journal, "globe_1", epsg=23031)}
    monkeypatch.setattr(per_view_state, "_LIVE", set(scenes) | {"view_1"})
    state = State(journal, ui_loaded_files=[{"name": "a.epc"}], ui_etp_loaded_dataspaces=[])
    pv_views = {"view_1": "the 3D view's proxy"}
    eyes = SimpleNamespace(inherit=lambda view_id, ref: journal.note("inherit", view_id, ref))
    core = SimpleNamespace(state=state, controller=Controller(), ctx=SimpleNamespace(blockscope_scenes=scenes),
                           tree=Tree(NODES), lifecycle=Lifecycle(),
                           multi_view=lambda: SimpleNamespace(get_pv_view=pv_views.get),
                           etp_connector=SimpleNamespace(is_connected=False),
                           active_data_source=SimpleNamespace(get_source=lambda: reader),
                           scheduler=Scheduler(journal), batcher=Batcher(journal), eyes=eyes)
    unit = Globe(core)
    journal.clear()
    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=state, journal=journal, reader=reader,
                           scenes=scenes)


def _notes(session, name):
    return [entry[1:] for entry in session.journal if entry[0] == name]


def _card(session, view_id="globe_1"):
    return session.state[f"ui_globe__{view_id}"]


def test_the_card_s_calls_keep_their_names_and_the_globe_is_offered_until_proven_otherwise(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(vars(session.call)) == ["detect_crs", "globe_epsg", "globe_frame", "globe_opacity",
                                          "globe_texture", "inherit_eyes"]
    assert not any(session.core.lifecycle.subscribers(event) for event in EVENTS) and session.state.watched == []
    state = session.state
    assert (state.ui_globe_ok, state.ui_globe_why) == (True, "")
    assert (state.ui_globe_textures, state.ui_globe_texture, state.ui_globe_texture_note) == (TEXTURES, "4k", "")


def test_the_crs_of_the_data_is_the_depth_one_kept_by_what_the_reader_holds(monkeypatch):
    session = _session(monkeypatch, crs=(TIME, DEPTH))
    crs = session.call.detect_crs()
    assert (crs["epsg"], crs["title"], crs["time"]) == (23031, "ED50 / UTM zone 31N", False)
    assert len(_notes(session, "object_uuids")) == 1
    assert session.unit.detect_crs() == crs and len(_notes(session, "object_uuids")) == 1, "kept"
    session.reader.assembly_tag = 2
    assert session.unit.detect_crs() == crs and len(_notes(session, "object_uuids")) == 1, "a step read moves nothing"
    session.state.ui_loaded_files = [{"name": "a.epc"}, {"name": "b.epc"}]
    session.unit.detect_crs()
    assert len(_notes(session, "object_uuids")) == 2, "another file is another content"


def test_a_time_view_takes_the_time_crs_and_a_codeless_one_answers_only_when_asked(monkeypatch):
    session = _session(monkeypatch, crs=(DEPTH, TIME))
    assert session.unit.detect_crs("time")["title"] == "ED50 / UTM zone 31N (time)"
    session = _session(monkeypatch, crs=(CODELESS,))
    assert session.unit.detect_crs() is None
    named = session.unit.detect_crs("depth", codeless=True)
    assert (named["epsg"], named["title"], named["reason"]) == (None, "local", "unknown: the file names no code")


def test_a_crs_taken_for_want_of_the_domain_asked_is_asked_again_once_the_reader_moves(monkeypatch):
    session = _session(monkeypatch, crs=(TIME,))
    assert session.unit.detect_crs()["time"] is True, "a time CRS rather than none"
    session.unit.detect_crs()
    assert len(_notes(session, "object_uuids")) == 1
    session.reader.assembly_tag = 7
    session.unit.detect_crs()
    assert len(_notes(session, "object_uuids")) == 2


def test_a_reader_without_the_query_channel_has_no_crs_and_says_why(monkeypatch):
    session = _session(monkeypatch, crs=(DEPTH,))
    session.reader.channel = False
    assert session.unit.detect_crs() is None
    assert session.unit.any_usable_crs() == (False, None, 0, globe_unit.CRS_NO_CHANNEL)
    session.unit.publish_availability()
    assert (session.state.ui_globe_ok, session.state.ui_globe_why) == (True, ""), "nothing local to judge"
    session.state.ui_globe__globe_1 = None
    session.scenes["globe_1"].epsg = 0
    session.unit.push_state("globe_1")
    assert _card(session)["crs"] == ("CRS: unknown — enter the projected EPSG code (the CRS could not be read:"
                                     " this FESPP build has no object query channel — rebuild the plugin)")


def test_the_globe_is_hidden_with_the_data_s_reason_until_something_projects(monkeypatch):
    session = _session(monkeypatch, crs=(CODELESS,))
    session.unit.publish_availability()
    assert session.state.ui_globe_ok is False
    assert session.state.ui_globe_why == ("no projected EPSG code in the loaded data"
                                          " (the data's CRS says: unknown: the file names no code)")
    session.reader.crs = {"g": dict(GEOGRAPHIC)}
    session.unit.publish_availability()
    assert (session.state.ui_globe_ok, session.state.ui_globe_why) == (False, "EPSG:4230 is a geographic CRS")
    session.core.etp_connector.is_connected = lambda: True
    session.unit.publish_availability()
    assert session.state.ui_globe_ok is True, "a store's CRS may be a stub: the card asks for the code"
    session.core.etp_connector.is_connected = False
    session.reader.crs = {"d": dict(DEPTH)}
    session.unit.publish_availability()
    session.reader.crs = {"g": dict(GEOGRAPHIC)}
    session.unit.publish_availability()
    assert (session.state.ui_globe_ok, session.state.ui_globe_why) == (True, ""), "something loaded projects"


def test_the_card_says_the_crs_the_extent_and_where_the_data_lands(monkeypatch):
    session = _session(monkeypatch)
    scene = session.scenes["globe_1"]
    scene.bounds = (400000.0, 450000.0, 6500000.0, 6550000.0, -3000.0, -1000.0)
    scene.center = (2.25, 56.65, -1500.0)
    session.unit.push_state("globe_1")
    # the figures thin-space grouped (engine/utils/numfmt)
    assert _card(session) == {
        "epsg": 23031, "mode": "earth", "opacity": 1.0,
        "where": "data at lat 56.650°, lon 2.250° — -1 500 m above the WGS84 ellipsoid",
        "from_data": True, "crs": "CRS: EPSG:23031 — ED50 / UTM zone 31N (from the data)",
        "axes": "Easting / Northing — named by the file",
        "extent": ("Easting 400 000 to 450 000 m\nNorthing 6 500 000 to 6 550 000 m"
                   "\nElevation -3 000 to -1 000 m"),
        "geo_extent": "lon 6.000 to 6.500°   lat 56.650 to 56.655°", "hint": ""}
    assert list(_card(session)) == ["epsg", "mode", "opacity", "where", "from_data", "crs", "axes", "extent",
                                     "geo_extent", "hint"], "in the order the card has always had"


def test_the_card_warns_of_a_typed_code_local_coordinates_and_a_height_off_the_earth(monkeypatch, capsys):
    session = _session(monkeypatch, crs=(TIME,))
    scene = session.scenes["globe_1"]
    scene.epsg, scene.bounds, scene.center = 32631, (0.0, 900.0, 0.0, 800.0, -10.0, 0.0), (0.0, 0.0, 40000.0)

    def no_degrees(epsg, xs, ys):
        raise ValueError("outside the zone")
    monkeypatch.setattr(geo, "geographic_of", no_degrees)
    session.unit.push_state("globe_1")
    card = _card(session)
    assert (card["crs"], card["from_data"], card["axes"]) == ("CRS: EPSG:32631 (typed)", False, "")
    assert "geo_extent" not in card and card["extent"].startswith("X 0 to 900 m\nY 0 to 800 m")
    assert card["hint"] == ("the corners do not convert to lon/lat (outside the zone)"
                            " · X/Y look LOCAL (not projected): the local CRS offsets are not applied or are zero"
                            " · the height above the ellipsoid exceeds 20 km: the vertical is not in meters,"
                            " or its unit / direction is off")
    scene.epsg, scene.bounds, scene.center, scene.shown = 4230, None, None, ["/data/_S"]
    session.unit.push_state("globe_1")
    assert _card(session)["hint"] == ("EPSG:4230 is a geographic CRS — nothing is placed on the Earth until a"
                                      " projected code is entered")
    scene.epsg = 23031
    session.unit.push_state("globe_1")
    assert _card(session)["hint"] == "time CRS: the vertical axis is time, not depth"
    assert "[fespp] globe globe_1: no data bounds (points=0 epsg=23031 visible=1)" in capsys.readouterr().err


def test_a_typed_code_projects_the_view_flies_back_and_moves_the_pins(monkeypatch):
    session = _session(monkeypatch)
    scene = session.scenes["globe_1"]
    scene.epsg, scene.mode, scene._framed = 0, "block", "/data/_gf/_G"
    session.core.ctx.time_depth_pins_refresh = lambda view_id: session.journal.note("pins", view_id)
    session.call.globe_epsg(" epsg:23031 ", "globe_1")
    assert [entry for entry in session.journal if entry[0] in ("globe_1", "pins", "flush")] == [
        ("globe_1", "set_epsg", 23031), ("globe_1", "frame", "block", "/data/_gf/_G"), ("pins", "globe_1"),
        ("flush",)]
    assert _card(session)["crs"].endswith("(from the data)")
    session.journal.clear()
    session.call.globe_epsg("23031", "globe_1")
    assert ("globe_1", "set_epsg", 23031) not in session.journal and ("flush",) in session.journal
    session.call.globe_epsg("not a code", "globe_1")
    assert ("globe_1", "set_epsg", 0) in session.journal and not _notes(session, "frame")
    session.journal.clear()
    session.call.globe_epsg("23031", "view_1")
    assert session.journal == [], "no Globe there"


def test_the_earth_a_block_and_a_first_framing(monkeypatch):
    scenes = {"globe_1": None, "view_1": SimpleNamespace(shown_selectors=lambda: [PATHS["T"], PATHS["F"]])}
    session = _session(monkeypatch, scenes=scenes)
    scenes["globe_1"] = GlobeScene(session.journal, "globe_1", epsg=23031)
    session.call.globe_frame("earth", "globe_1", "/data/_gf/_G")
    session.call.globe_frame("block", "globe_1", "/data/_gf/_G")
    assert _notes(session, "globe_1") == [("frame", "earth", "/data/_gf/_G"), ("frame", "block", "/data/_gf/_G")]
    assert session.unit.frame_first("globe_1") is True and _notes(session, "globe_1")[-1] == ("frame", "earth", None)
    assert session.unit.frame_first("view_1") is True
    assert _notes(session, "reset_camera_centered") == [("the 3D view's proxy", FROM_THE_SOUTH)], "wells alone"
    scenes["view_1"] = SimpleNamespace(shown_selectors=lambda: [PATHS["T"], PATHS["S"]])
    session.unit.frame_first("view_1")
    scenes["view_1"] = SimpleNamespace(shown_selectors=lambda: [])
    session.unit.frame_first("view_1")
    assert _notes(session, "reset_camera_centered")[1:] == [("the 3D view's proxy", None)] * 2
    assert session.unit.scene_of("view_1") is None and session.unit.scene_of("globe_1") is scenes["globe_1"]


def test_the_marks_name_the_well_heads_and_the_grids_the_isolated_left_out(monkeypatch, capsys):
    session = _session(monkeypatch)
    scene = session.scenes["globe_1"]
    scene.shown, scene.block_state = [PATHS["T"], PATHS["G"], PATHS["S"]], {"/data/_gf/_propsfolder_G": None}
    scene.isolated = {PATHS["S"]}
    session.unit.refresh_marks("globe_1")
    labels, shown = _notes(session, "globe_1")[0][1:]
    assert labels == {PATHS["T"]: ("Well 1", False), PATHS["G"]: ("SolidColor", True)}
    assert shown == {PATHS["T"], PATHS["G"]}
    scene.marks_fail = True
    session.unit.refresh_marks("globe_1")
    session.unit.refresh_marks("view_1")
    assert "[fespp] globe marks error (globe_1): RuntimeError('no locator')" in capsys.readouterr().err


def test_the_imagery_is_the_session_s_and_the_earth_s_opacity_waits_for_the_slider(monkeypatch):
    scenes = {}
    session = _session(monkeypatch, scenes=scenes)
    scenes.update({"globe_1": GlobeScene(session.journal, "globe_1", epsg=23031),
                   "view_1": SimpleNamespace(shown_selectors=lambda: [])})
    session.call.globe_texture("16k")
    assert (session.state.ui_globe_texture, session.state.ui_globe_texture_note) == ("4k",
                                                                                     "16k imagery needs ~1066 MB")
    assert _notes(session, "globe_1") == [("set_texture", "/assets/earth-4k.jpg")]
    session.call.globe_opacity(0.4, "globe_1")
    assert _notes(session, "schedule") == [("globe_opacity_globe_1",)] and len(_notes(session, "globe_1")) == 1
    session.core.batcher.fire()
    assert _notes(session, "globe_1")[-1] == ("set_earth_opacity", 0.4) and _card(session)["opacity"] == 0.4
    assert session.journal[-1] == ("flush",)


def test_a_view_split_for_the_globe_starts_with_the_eyes_of_its_reference(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.call.inherit_eyes("globe_1", "view_1")
    session.call.inherit_eyes("globe_9", "view_1")
    assert _notes(session, "inherit") == [("globe_1", "view_1")]

    def refused(view_id, ref):
        raise KeyError(ref)
    session.core.eyes.inherit = refused
    session.call.inherit_eyes("globe_1", "view_1")
    assert "[fespp] inherit eyes error (globe_1): KeyError('view_1')" in capsys.readouterr().err


def test_what_the_reader_holds_is_its_files_and_dataspaces(monkeypatch):
    session = _session(monkeypatch)
    assert session.unit.loaded_content() == (False, 1, ("a.epc",), ())
    session.state.ui_etp_loaded_dataspaces = ["eml:///dataspace('demo')"]
    session.core.etp_connector.is_connected = True
    assert session.unit.loaded_content() == (True, 1, ("a.epc",), ("eml:///dataspace('demo')",))
    assert session.unit.etp_on() is True
    session.core.etp_connector.is_connected = lambda: 1 / 0
    assert session.unit.etp_on() is False



def test_the_imagery_is_the_package_s_own_wherever_it_is_installed(monkeypatch):
    scenes = {}
    session = _session(monkeypatch, scenes=scenes, package_imagery=True)
    scenes["globe_1"] = GlobeScene(session.journal, "globe_1")
    assert [texture["value"] for texture in session.state.ui_globe_textures] == ["2k", "4k", "8k", "16k"]
    session.call.globe_texture("2k")
    texture = Path(_notes(session, "globe_1")[0][1])
    assert texture.parent == Path(fesviz.__file__).resolve().parent / "assets" and texture.name == "earth-2k.jpg"
