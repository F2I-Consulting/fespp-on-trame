"""The session's velocity models in the tree (units/time_depth_tree) over a
fake session: what the application calls keeps its names; a model goes into
the tree at once, then a second after each change, each version a package of
its own; a new version takes what was ticked and shown of the last and the
Values card reads its maps again; the model's view shows the active model in
the view in use, and closed, closes the models' eyes; the active model's grid
and velocity stay ticked; the model the conversions read is ticked once in the
tree, the one before unticked then; what goes wrong is said once; a document
hides the rows it replaces, keeps the numbering and finds its own version
again; a file read anew forgets a version the tree lost; the rows, the owner
and the uuids of the models."""
import asyncio
import sys
import types
from types import SimpleNamespace

import numpy as np
import pytest

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.engine import resqml_epc, tree_families
from fesviz.engine.tree import Tree
from fesviz.units.time_depth_tree import TimeDepthTree
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.test_view_domain_unit import Controller, MultiView, State

HOOKS = ("time_depth_tree_rows", "time_depth_tree_unoffered", "time_depth_tree_active_rows", "time_depth_tree_uuids",
         "time_depth_tree_owner", "time_depth_tree_left", "time_depth_tree_forget", "time_depth_tree_renamed",
         "time_depth_tree_current", "time_depth_tree_grids", "time_depth_tree_start", "time_depth_card_views",
         "time_depth_show", "time_depth_tree_write")


class Loop:
    """The server's event loop: the waits asked for, run by hand."""

    def __init__(self):
        self.waits = []

    def call_later(self, delay, function):
        wait = SimpleNamespace(delay=delay, function=function, cancelled=False)
        wait.cancel = lambda: setattr(wait, "cancelled", True)
        self.waits.append(wait)
        return wait

    def run(self):
        """The waits not cancelled, run in order: their delays."""
        waits, self.waits = [wait for wait in self.waits if not wait.cancelled], []
        for wait in waits:
            wait.function()
        return [wait.delay for wait in waits]


class Card:
    """The T→D model view's card, as `ctx` hands it over: its models {id:
    (title, cube, key)}, the active one, the one the conversions read, the
    uuids a document saved; what it was told."""

    def __init__(self):
        self.models, self.active, self.converting, self.saved = {}, None, None, {}
        self.notes, self.zones, self.zone = [], [], (0.0, 1000.0, 0.0, 500.0)

    def model(self, model_id, key, signature="sig"):
        """Model `model_id` made the active and converting one, its cube
        `signature`, its key `key`."""
        cube = SimpleNamespace(x0=0.0, x1=1000.0, y0=0.0, y1=500.0, nx=2, ny=2, t=np.array([0.0, 400.0]),
                               v=np.full((1, 2, 2), 2000.0), signature=lambda: signature)
        self.models[model_id] = (f"Velocity model {model_id}", cube, key)
        self.active = self.converting = model_id

    def hooks(self):
        return dict(
            time_depth_model_id=lambda: self.active, time_depth_converting_id=lambda: self.converting,
            time_depth_models=lambda: [(model_id, *model) for model_id, model in self.models.items()],
            time_depth_model_uuids=lambda model_id: self.saved.get(model_id),
            time_depth_cube=lambda: self.models[self.active][1] if self.active in self.models else None,
            time_depth_cube_key=lambda: self.models[self.converting][2] if self.converting in self.models else "",
            time_depth_data_grid=lambda: "", time_depth_data_velocity=lambda: "",
            time_depth_law=lambda: SimpleNamespace(extent_in_use=lambda: self.zone),
            time_depth_ensure_zone=lambda: self.zones.append(True), time_depth_law_note=self.notes.append)


class Eyes:
    """The eyes of the views, kept in the state as the app keeps them."""

    def __init__(self, state):
        self.state, self.set_to = state, []

    def get(self, view_id):
        return list(self.state[f"visible_paths__{view_id}"] or [])

    def set(self, view_id, paths):
        self.set_to.append((view_id, list(paths)))
        self.state[f"visible_paths__{view_id}"] = list(paths)


class Reader(Controller):
    """The controller the unit calls: a package read puts its grid in the
    tree (in its container, its velocity under it), the selection, the
    Values card's maps."""

    def __init__(self, world, assembly, state):
        super().__init__()
        self.world, self.assembly, self.state = world, assembly, state

    def load_epc_file(self, epc):
        self.world.loaded.append(epc)
        if self.world.load_failure:
            return {"failure": self.world.load_failure}
        spec = self.world.written[-1]
        grid_uuid, prop_uuid = spec["uuids"]["grid"], spec["uuids"]["prop"]
        box = self.assembly.add_node_with_attrs(f"_gridfolder_{grid_uuid}", 0, title=spec["title"],
                                                type="GridContainer")
        if self.world.tree_holds:
            grid = self.assembly.add_node_with_attrs(f"_{grid_uuid}", box, title="SolidColor", type="IjkGrid")
            self.assembly.add_node_with_attrs(f"_{prop_uuid}", grid, title="Velocity", type="ContinuousProperty")
        return {}

    def select_paths(self, paths):
        super().select_paths(paths)
        self.state.selected_paths = list(paths)

    def node_values_map(self, request, view_id):
        self.calls.append(("node_values_map", request, view_id))


@pytest.fixture
def session(monkeypatch):
    """The unit over an empty tree, the T→D card's models in `world.card`,
    the event loop in `world.loop`: (core, world)."""
    world = SimpleNamespace(card=Card(), loop=Loop(), written=[], loaded=[], load_failure="", write_error="",
                            tree_holds=True, ticked=[], cards=[], moves=[], pins=[], published=[], uuids=0)

    def write_cube(spec):
        world.written.append(spec)
        if world.write_error:
            return {"error": world.write_error}
        return {"epc": f"{spec['dir']}/{spec['stem']}.epc", "h5": f"{spec['dir']}/{spec['stem']}.h5",
                "cells": [2, 2, 1]}

    def uuid4():
        world.uuids += 1
        return f"u{world.uuids}"

    monkeypatch.setattr(resqml_epc, "write_cube", write_cube)
    monkeypatch.setattr(asyncio, "get_running_loop", lambda: world.loop)
    monkeypatch.setattr("uuid.uuid4", uuid4)
    temp_dir = types.ModuleType("fesviz.engine.io.temp_dir")
    temp_dir.temp_dir = "/session"
    monkeypatch.setitem(sys.modules, "fesviz.engine.io.temp_dir", temp_dir)
    assembly = FakeDataAssembly()
    tree = Tree(None)
    tree.set_tree(assembly)
    state = State(selected_paths=[], upload_session_id="s1", fespp_last_render_panel_id="view_1",
                  fespp_render_panels=[{"id": "view_1"}, {"id": "view_2"}])
    ctx = SimpleNamespace(**world.card.hooks(), time_depth_pins_refresh=lambda: world.pins.append(True),
                          time_depth_publish_grid_rows=lambda: world.published.append(True))
    core = SimpleNamespace(state=state, controller=Reader(world, assembly, state), ctx=ctx, tree=tree,
                           lifecycle=Lifecycle(), eyes=Eyes(state), multi_view=lambda: MultiView("view_1", "view_2"),
                           activation=SimpleNamespace(
                               ticked=lambda view_id, rows: world.ticked.append((view_id, rows))),
                           cards=SimpleNamespace(open=lambda view_id, family: world.cards.append((view_id, family))),
                           panel_trees=SimpleNamespace(move=world.moves.append))
    world.assembly = assembly
    TimeDepthTree(core)
    return core, world


def _changed(core):
    """The card's listeners told, as the card tells them after a change."""
    for listener in core.ctx.time_depth_law_listeners:
        listener()


def _version(core, world, model_id=1, key="tdl:1", **options):
    """Model `model_id` made active with `key`, the card told, the wait run:
    its version in the tree."""
    world.card.model(model_id, key, **options)
    _changed(core)
    world.loop.run()
    return core.ctx.time_depth_tree_current()


# ---- the names -----------------------------------------------------------------------

def test_what_the_application_calls_keeps_its_names(session):
    core, world = session
    assert [keys for keys, _function in core.state.watchers] == [
        ("ui_open_view_kinds", "fespp_last_render_panel_id"), ("assembly_rev",)]
    assert not any(core.lifecycle.subscribers(event) for event in EVENTS)
    assert set(HOOKS) <= set(vars(core.ctx)) and len(core.ctx.untick_vetoes) == 1
    assert [listener.__name__ for listener in core.ctx.time_depth_law_listeners] == [
        "due", "_publish_active", "_edited_moved"]
    assert core.state.writes == ["ui_hidden_tree_rows", "ui_model_tree_rows", "ui_cube_tree", "ui_active_model_row"]
    assert (core.state.ui_cube_tree, core.state.ui_active_model_row) == ({}, "")
    assert not [name for name in vars(core.controller) if name not in ("calls", "world", "assembly", "state")]
    assert world.loop.waits == [], "no model, nothing waits"


# ---- the versions --------------------------------------------------------------------

def test_a_model_goes_into_the_tree_at_once_then_a_second_after_each_change(session):
    core, world = session
    world.card.model(1, "tdl:1")
    _changed(core)
    assert [wait.delay for wait in world.loop.waits] == [0.05]
    assert core.state.ui_work_note == "Creating the velocity model…"
    world.loop.run()
    assert [spec["stem"] for spec in world.written] == ["velocity-model-1-v1"]
    assert world.written[0]["dir"].replace("\\", "/") == "/session/exports" and world.written[0]["domain"] == "time"
    row = core.ctx.time_depth_tree_current()["container"]
    cube = core.state.ui_cube_tree
    assert cube["row"] == row and cube["cells"] == [2, 2, 1] and cube["parked"] == []
    assert cube["download"] == ["api/s1/export?file=velocity-model-1-v1.epc",
                                "api/s1/export?file=velocity-model-1-v1.h5"]
    assert (core.state.ui_model_tree_rows, core.state.ui_hidden_tree_rows) == ([row], [])
    assert core.state.ui_work_note == "" and core.state.ui_active_model_row == row
    assert ("select_paths", [row]) in core.controller.calls, "the model the conversions read is ticked"
    # edited: a second later, a new version; the one before is hidden
    world.card.model(1, "tdl:2")
    _changed(core)
    assert core.state.ui_work_note == "Updating the velocity model…"
    assert world.loop.run() == [1.0]
    second = core.ctx.time_depth_tree_current()["container"]
    assert [spec["stem"] for spec in world.written] == ["velocity-model-1-v1", "velocity-model-1-v2"]
    assert core.state.ui_hidden_tree_rows == [row] and core.state.ui_model_tree_rows == [row, second]


def test_a_new_version_takes_what_was_ticked_and_shown_of_the_last(session):
    core, world = session
    first = _version(core, world)
    other = "/data/_horizon"
    core.state.selected_paths = [first["container"], first["grid"], first["prop"], other]
    core.state.visible_paths__view_1 = [first["grid"], first["prop"], other]
    core.state.active_path__view_1 = first["prop"]
    core.state.values_folder__view_1 = [first["prop"]]
    core.state.active_by_tab__view_1 = {"Seismic": first["grid"], "Well": other}
    core.state.ui_node_map_by_view = {"view_1": {"k": 3}, "view_2": None}
    world.card.model(1, "tdl:2")
    _changed(core)
    world.loop.run()
    second = core.ctx.time_depth_tree_current()
    assert core.state.selected_paths == [other, second["container"], second["grid"], second["prop"]]
    assert core.state.visible_paths__view_1 == [other, second["grid"], second["prop"]]
    assert core.state.active_path__view_1 == second["prop"] and core.state.values_folder__view_1 == [second["prop"]]
    assert core.state.active_by_tab__view_1 == {"Seismic": second["grid"], "Well": other}
    moved, = world.moves
    assert moved(first["prop"]) == second["prop"] and moved(other) == other
    assert world.loop.run() == [1.0] and core.controller.calls[-1] == ("node_values_map", {"k": 3}, "view_1")


# ---- the views -----------------------------------------------------------------------

def test_the_model_s_view_shows_the_active_model_in_the_view_in_use(session):
    core, world = session
    core.state.ui_cube_grid_rows = ["/data/_seismic"]
    core.state.fire(ui_open_view_kinds=["timedepth"])
    assert core.ctx.time_depth_card_views() == {"view_1"} and world.pins == [True]
    core.ctx.time_depth_show("view_1")
    assert world.card.zones == [True] and world.cards == [("view_1", tree_families.SEISMIC)]
    version = _version(core, world)
    assert world.ticked == [("view_1", [version["container"]])] and world.cards[-1] == ("view_1", tree_families.SEISMIC)
    assert core.state.selected_paths == [version["container"]]
    # ticked already: the next one shown opens its eyes
    core.ctx.time_depth_show("view_1")
    assert core.eyes.set_to[-1] == ("view_1", [version["grid"], version["prop"]])


def test_closing_the_model_s_view_closes_the_models_eyes_and_keeps_their_rows(session):
    core, world = session
    core.state.fire(ui_open_view_kinds=["timedepth"])
    version = _version(core, world)
    core.state.visible_paths__view_1 = [version["grid"], version["prop"], "/data/_horizon"]
    core.state.visible_paths__view_2 = [version["grid"]]
    writes = core.state.writes.count("ui_cube_tree")
    core.state.fire(ui_open_view_kinds=[])
    assert core.state.visible_paths__view_1 == ["/data/_horizon"] and core.state.visible_paths__view_2 == []
    assert core.state.selected_paths == [version["container"]], "the rows stay read"
    assert core.state.writes.count("ui_cube_tree") == writes + 1 and core.ctx.time_depth_card_views() == set()


# ---- the model the session keeps read --------------------------------------------------

def test_the_active_model_s_grid_and_velocity_stay_ticked(session):
    core, world = session
    version = _version(core, world)
    veto = core.ctx.untick_vetoes[-1]
    before = [version["container"], version["grid"], version["prop"], "/data/_horizon"]
    assert veto(before, [version["container"], version["grid"], version["prop"]]) == ([], "")
    back, why = veto(before, ["/data/_horizon"])
    assert back == [version["container"], version["grid"], version["prop"]]
    assert why.startswith("Velocity model 1 stays checked: it is the active T→D model")
    world.card.converting = None
    assert veto(before, []) == ([], "")


def test_the_model_read_is_ticked_once_in_the_tree_and_the_one_before_unticked_then(session):
    core, world = session
    first = _version(core, world)
    assert core.state.selected_paths == [first["container"]]
    world.card.model(2, "tdl:9")
    core.ctx.time_depth_tree_left(1)
    assert core.state.selected_paths == [first["container"]], "it goes on converting until the new one is in"
    _changed(core)
    world.loop.run()
    second = core.ctx.time_depth_tree_current()
    assert core.state.selected_paths == [second["container"]]
    assert core.state.ui_active_model_row == second["container"]
    assert core.state.ui_cube_tree["parked"] == [{"row": first["container"], "download": [
        "api/s1/export?file=velocity-model-1-v1.epc", "api/s1/export?file=velocity-model-1-v1.h5"]}]


def test_what_goes_wrong_is_said_once_in_the_model_s_note(session):
    core, world = session
    world.write_error = "no fesapi"
    _version(core, world)
    _changed(core)
    world.loop.run()
    assert world.card.notes == ["velocity model not put in the tree: no fesapi"]
    world.write_error, world.tree_holds = "", False
    _changed(core)
    world.loop.run()
    assert world.card.notes[-1] == ("velocity model not put in the tree: the reader read the package but the tree"
                                    " does not hold it")
    world.load_failure = "unreadable"
    _changed(core)
    world.loop.run()
    assert world.card.notes[-1] == "velocity model not put in the tree: unreadable"
    assert core.ctx.time_depth_tree_current() is None and core.state.ui_cube_tree == {"parked": []}


# ---- a document ------------------------------------------------------------------------

def test_a_document_hides_the_rows_it_replaces_keeps_the_numbering_and_finds_its_own_version(session):
    core, world = session
    first = _version(core, world)
    parked = _version(core, world, model_id=2, key="tdl:5")
    world.card.active = world.card.converting = 1
    core.ctx.time_depth_tree_forget()
    assert parked["container"] not in core.state.selected_paths, "the parked model unticked"
    # restored over the session that saved it: its version is the model, nothing written
    world.card.models = {1: world.card.models[1]}
    world.card.saved = {1: dict(first["ids"])}
    core.ctx.time_depth_tree_write()
    assert len(world.written) == 2 and core.ctx.time_depth_tree_current()["container"] == first["container"]
    assert core.state.ui_hidden_tree_rows == [parked["container"]]
    # another document, its model changed since: written under new uuids, numbered on
    core.ctx.time_depth_tree_forget()
    world.card.model(1, "tdl:7", signature="other")
    core.ctx.time_depth_tree_write()
    assert world.written[-1]["stem"] == "velocity-model-1-v2"
    now = core.ctx.time_depth_tree_uuids(1)
    assert core.ctx.time_depth_tree_renamed() == {first["ids"]["grid"]: now["grid"], first["ids"]["prop"]: now["prop"]}


def test_a_file_read_anew_forgets_a_version_the_tree_lost(session):
    core, world = session
    version = _version(core, world)
    core.state.fire(assembly_rev=1)
    assert core.ctx.time_depth_tree_current() is not None, "the tree still holds it"
    world.assembly.RemoveNode(world.assembly.FindFirstNodeWithName(version["container"].rsplit("/", 1)[-1]))
    core.state.fire(assembly_rev=2)
    assert core.ctx.time_depth_tree_current() is None and core.state.ui_cube_tree == {"parked": []}
    assert [wait.delay for wait in world.loop.waits] == [0.05], "put back at once"


def test_the_rows_the_owner_and_the_uuids_of_the_models(session):
    core, world = session
    first = _version(core, world)
    world.card.model(1, "tdl:2")
    _changed(core)
    world.loop.run()
    second = core.ctx.time_depth_tree_current()
    assert core.ctx.time_depth_tree_active_rows() == [first["container"], second["container"]]
    assert core.ctx.time_depth_tree_rows() == [first["container"], second["container"]]
    assert core.ctx.time_depth_tree_unoffered() == [first["container"]]
    assert core.ctx.time_depth_tree_owner(second["prop"]) == 1 and core.ctx.time_depth_tree_owner(first["prop"]) is None
    assert core.ctx.time_depth_tree_uuids(1) == second["ids"] and core.ctx.time_depth_tree_uuids(3) is None
    assert {first["ids"]["grid"], second["ids"]["grid"]} <= set(core.ctx.time_depth_tree_grids())
    assert world.published, "the lattice rows published again with the models'"
