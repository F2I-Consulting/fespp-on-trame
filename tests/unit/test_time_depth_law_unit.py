"""The T→D model view's card (units/time_depth) over a fake session: what the
card and the trees call and the state it follows keep their names; a file
read or closed moves a zone nobody typed, never a typed one; the first object
ticked gives the inputs their zone and their first TDLaw; the lattice grids of
the files are listed for the trees and offered in the card; "Use as velocity
model" makes an editable model of a grid in depth and reads a grid in time as
it is, its velocity shown in the view in use and set on its property; a grid
whose velocity is not read has it read first, is taken once the read ends and
the velocity unticked again; a property typed anew is read again; the source
of the inputs; the listeners, a failing one said; a session's models come
back with the one that converts."""
import sys
import types

import numpy as np
import pytest

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.engine.blockscope import domain_convert
from fesviz.engine.tree import Tree
from fesviz.units.time_depth import TimeDepthLaw
from tests.unit.fake_assembly import FakeDataAssembly

BOUNDS = [0.0, 1000.0, 0.0, 500.0, -3000.0, 0.0]
NEW = {"value": "new", "label": "New velocity model"}
THE_DATA_S = ("a grid of the data takes its velocity from one of its properties: choose New velocity model to fill"
              " one from the wells or by hand")


class _State:
    """A trame state: names read and written at once, as attributes or as
    items (None when never written), every write kept in `writes`; `change`
    keeps who follows which keys, in order, and `fire(*keys)` runs them as a
    flush does, each once; `flush` is kept among the writes."""

    def __init__(self, **values):
        object.__setattr__(self, "values", dict(values))
        object.__setattr__(self, "watchers", [])
        object.__setattr__(self, "writes", [])

    def __getattr__(self, key):
        return self.values.get(key)

    def __setattr__(self, key, value):
        self[key] = value

    def __setitem__(self, key, value):
        self.writes.append(key)
        self.values[key] = value

    def __getitem__(self, key):
        return self.values.get(key)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function))
            return function
        return bind

    def flush(self):
        self.writes.append("<flush>")

    def fire(self, **changes):
        """`changes` written, then their followers run."""
        for key, value in changes.items():
            self.values[key] = value
        for keys, function in list(self.watchers):
            if set(keys) & set(changes):
                function(**changes)


class _Controller:
    """A trame controller as a unit uses it: `set(name)` binds a function,
    read back as an attribute; the reads asked of the tree are kept."""

    def __init__(self):
        self.reads = []

    def set(self, name):
        def bind(function):
            setattr(self, name, function)
            return function
        return bind

    def select_paths(self, paths):
        self.reads.append(list(paths))


class _Eyes:
    """The eyes of the views: what each view shows, and what was set."""

    def __init__(self, **shown):
        self.shown, self.set_to = dict(shown), []

    def get(self, view_id):
        return list(self.shown.get(view_id, ()))

    def set(self, view_id, paths):
        self.set_to.append((view_id, list(paths)))
        self.shown[view_id] = list(paths)


class _Values:
    """A VTK array: its values, one component each."""

    def __init__(self, values):
        self.values = np.asarray(values, float)

    def GetNumberOfComponents(self):
        return 1

    def GetNumberOfTuples(self):
        return len(self.values)


class _CellData:
    def __init__(self, arrays):
        self.arrays = arrays

    def GetNumberOfArrays(self):
        return len(self.arrays)

    def GetArrayName(self, index):
        return list(self.arrays)[index]

    def GetArray(self, name):
        return self.arrays.get(name)


class _Lattice:
    """A loaded lattice IJK grid of `cells` (ni, nj, nk): its node (i, j, k)
    at `origin` + i, j and k `steps`; its cell arrays {name: values, I
    fastest, K slowest}."""

    def __init__(self, cells, origin, steps, arrays):
        cells_i, cells_j, cells_k = cells
        self.extent = (0, cells_i, 0, cells_j, 0, cells_k)
        nodes = [[origin[axis] + along_i * steps[0][axis] + along_j * steps[1][axis] + along_k * steps[2][axis]
                  for axis in range(3)]
                 for along_k in range(cells_k + 1) for along_j in range(cells_j + 1) for along_i in range(cells_i + 1)]
        self.points = _Values(nodes)
        self.cell_data = _CellData({name: _Values(values) for name, values in arrays.items()})

    def GetExtent(self):
        return self.extent

    def GetCellData(self):
        return self.cell_data

    def GetPoints(self):
        return types.SimpleNamespace(GetData=lambda: self.points)


def _depth_grid(*names):
    """The grid gd as read: 2 × 2 cells, 2 layers 500 m thick from 500 m,
    its velocity 2 000 then 3 000 m/s; the arrays `names` of it."""
    arrays = {"Velocity": [2000.0] * 4 + [3000.0] * 4, "Amplitude": [0.5] * 8}
    return _Lattice((2, 2, 2), (0.0, 0.0, -500.0), ((100.0, 0, 0), (0, 50.0, 0), (0, 0, -500.0)),
                    {name: arrays[name] for name in names})


def _time_grid(*names):
    """The grid gt as read: 3 × 2 columns, 4 layers from 100 to 500 ms, its
    velocity 2 000 m/s growing by 100 a layer; the arrays `names` of it."""
    arrays = {"Vint": [2000.0 + 100.0 * layer for layer in range(4) for _cell in range(6)], "Amplitude": [1.0] * 24}
    return _Lattice((3, 2, 4), (1000.0, 2000.0, -100.0), ((25.0, 0, 0), (0, 25.0, 0), (0, 0, -100.0)),
                    {name: arrays[name] for name in names})


def _tree():
    """Two lattice IJK grids in their containers, "Depth velocities" (uuid
    gd: Velocity, Amplitude) and "Time velocities" (uuid gt: Vint,
    Amplitude): the tree and {name: path}."""
    assembly = FakeDataAssembly()
    paths = {}
    for uuid, title, properties in (("gd", "Depth velocities", ("Velocity", "Amplitude")),
                                    ("gt", "Time velocities", ("Vint", "Amplitude"))):
        box = assembly.add_node_with_attrs(f"_gridfolder_{uuid}", 0, title=title, type="GridContainer")
        grid = assembly.add_node_with_attrs(f"_{uuid}", box, title="SolidColor", type="IjkGrid")
        paths[f"{uuid}_box"], paths[uuid] = assembly.GetNodePath(box), assembly.GetNodePath(grid)
        for name in properties:
            kind = "amplitude" if name == "Amplitude" else "interval velocity"
            node = assembly.add_node_with_attrs(f"_{name.lower()}_{uuid}", grid, title=name, type="ContinuousProperty",
                                                propertyKind=kind)
            paths[f"{uuid}_{name}"] = assembly.GetNodePath(node)
    tree = Tree(None)
    tree.set_tree(assembly)
    return tree, paths


def _query(index=(), fields=None, xml=None, store=()):
    """The reader's query channel over the objects `index`, their `fields` and `xml`, the uuids a store holds."""
    fields, xml = fields or {}, xml or {}
    return types.SimpleNamespace(index=lambda: list(index), fields=lambda uuid: fields.get(uuid, {}),
                                 xml=lambda uuids: [xml.get(uuid, "") for uuid in uuids], store=lambda: set(store))


#: the lattice grids of the files as the index and their XML say
LATTICES = ([{"uuid": "gd", "type": "IjkGridRepresentation", "title": "gd"},
             {"uuid": "gt", "type": "IjkGridRepresentation", "title": "gt"}],
            {"gd": '<g><Points xsi:type="resqml20:Point3dLatticeArray"/></g>',
             "gt": '<g><Points xsi:type="resqml20:Point3dLatticeArray"/></g>'})


@pytest.fixture
def session(monkeypatch):
    """A card over `_tree`, nothing loaded: `make(**options)` makes it and
    hands (core, paths, world): `world.bounds` what `data_bounds` gives,
    `world.query` the query channel, `world.loaded` {grid path: its
    dataset}, `world.asked` the questions asked."""
    module = types.ModuleType("vtkmodules.util.numpy_support")
    module.vtk_to_numpy = lambda array: array.values
    monkeypatch.setitem(sys.modules, "vtkmodules.util.numpy_support", module)

    def make(**options):
        tree, paths = _tree()
        world = types.SimpleNamespace(bounds=options.get("bounds"), query=options.get("query") or _query(),
                                      loaded={}, asked=[], deferred=[])
        index = types.SimpleNamespace(datasets=lambda rep_path: [(dataset, 0) for dataset in
                                                                 world.loaded.get(rep_path, ())])
        ctx = types.SimpleNamespace(assembly_index=index,
                                    domain_of_path=lambda path: "time" if "_gt" in path else "depth")
        core = types.SimpleNamespace(state=_State(selected_paths=[]), controller=_Controller(), ctx=ctx, tree=tree,
                                     lifecycle=Lifecycle(), eyes=_Eyes(), views=None)
        core.multi_view = lambda: core.views
        TimeDepthLaw(core, data_bounds=lambda: world.bounds,
                     ask=lambda question, on_yes, on_no: world.asked.append((question, on_yes)),
                     defer=lambda name, function, views=None: world.deferred.append(function),
                     query=lambda: world.query, channels=lambda: options.get("channels", []),
                     markers=lambda: [], grids=lambda: {"depth": 0, "time": 0}, trajectories=lambda: [])
        return core, paths, world

    yield make
    domain_convert.register_cube("", None)


def _card(core):
    return core.state["ui_time_depth_law"]


def _edit(core, **edit):
    core.controller.time_depth_law_edit(edit)


# ---- the names -----------------------------------------------------------------------

def test_what_the_card_and_the_trees_call_and_the_state_followed_keep_their_names(session):
    core, _paths, _world = session()
    assert sorted(name for name in vars(core.controller) if name != "reads") == [
        "time_depth_from_grid", "time_depth_law_edit"]
    assert [keys for keys, _function in core.state.watchers] == [
        ("assembly_rev", "lazy_rev"), ("ui_has_data", "ui_loaded_rep_paths"), ("ui_open_view_kinds", "assembly_rev"),
        ("assembly_rev", "lazy_rev"), ("ui_loaded_array_paths", "selected_paths"), ("ui_loading",)]
    assert not any(core.lifecycle.subscribers(event) for event in EVENTS)
    hooks = {"time_depth_law", "time_depth_ensure_zone", "time_depth_cube", "time_depth_cube_key",
             "time_depth_convert_cube", "time_depth_data_grid", "time_depth_data_velocity", "time_depth_preview",
             "time_depth_active", "time_depth_columns", "time_depth_law_note", "time_depth_law_doc",
             "time_depth_law_restore", "time_depth_law_restore_data", "time_depth_law_listeners",
             "time_depth_prefill_check", "property_kind_listeners", "time_depth_model_id", "time_depth_converting_id",
             "time_depth_models", "time_depth_model_uuids", "time_depth_cube_grid_rows", "time_depth_lattice_uuids",
             "time_depth_publish_grid_rows"}
    assert hooks <= set(vars(core.ctx))
    assert _card(core)["model"] == "new" and _card(core)["models"] == [NEW]


# ---- the zone ------------------------------------------------------------------------

def test_a_file_read_moves_a_zone_nobody_typed_and_never_a_typed_one(session):
    top = {"uuid": "h1", "type": "Grid2dRepresentation", "title": "Top"}
    far = {"uuid": "h2", "type": "Grid2dRepresentation", "title": "Far"}
    extents = {"h1": {"extent_xy": "0;1000;0;500"}, "h2": {"extent_xy": "2000;3000;0;500"}}
    core, _paths, world = session(query=_query([top], extents))
    core.ctx.time_depth_ensure_zone()       # the card opened: the zone is the files'
    card = _card(core)
    assert card["cube"]["extent"] == [-20.0, 1020.0, -10.0, 510.0] and card["cube"]["extent_from"] == "data"
    assert [(column["x"], column["y"]) for column in card["columns"]] == [(500.0, 250.0)]
    # a second file read: the zone takes it in, the TDLaw in it stays where it is
    world.query = _query([top, far], extents)
    core.state.fire(assembly_rev=1)
    card = _card(core)
    assert card["cube"]["extent"] == [-60.0, 3060.0, -10.0, 510.0]
    assert [(column["x"], column["y"]) for column in card["columns"]] == [(500.0, 250.0)]
    # the first one closed: the zone follows, the lone TDLaw outside it is moved
    world.query = _query([far], extents)
    core.state.fire(lazy_rev=1)
    card = _card(core)
    assert card["cube"]["extent"] == [1980.0, 3020.0, -10.0, 510.0]
    assert len(card["columns"]) == 1 and card["columns"][0]["x"] != 500.0
    # a corner typed: the zone is the reader's from then on
    _edit(core, op="cube_set", x0=1500)
    world.query = _query([top], extents)
    core.state.fire(assembly_rev=2)
    card = _card(core)
    assert card["cube"]["extent"] == [1500.0, 3020.0, -10.0, 510.0] and card["cube"]["extent_from"] == "typed"


def test_the_first_object_ticked_gives_the_inputs_their_zone_and_their_first_tdlaw(session):
    core, _paths, world = session()
    core.state.fire(ui_has_data=True)
    card = _card(core)
    assert card["prefill"]["ready"] is True and card["columns"] == [] and card["cube"]["extent_from"] is None
    world.bounds = BOUNDS
    core.state.fire(ui_loaded_rep_paths=["/data/_g"])
    card = _card(core)
    assert card["cube"]["extent"] == [-20.0, 1020.0, -10.0, 510.0] and card["cube"]["extent_from"] == "data"
    assert [(column["name"], column["x"], column["y"]) for column in card["columns"]] == [("TDLaw1", 500.0, 250.0)]
    assert card["generated"] is False and card["can_generate"] is True
    # the ticks after that leave it where it is
    world.bounds = [5000.0, 6000.0, 0.0, 10.0, 0.0, 1.0]
    core.state.fire(ui_loaded_rep_paths=["/data/_g", "/data/_h"])
    assert _card(core)["cube"]["extent"] == [-20.0, 1020.0, -10.0, 510.0]


# ---- the lattice grids of the files ---------------------------------------------------------

def test_the_lattice_grids_of_the_files_are_listed_for_the_trees_and_offered_in_the_card(session):
    index, xml = LATTICES
    core, paths, world = session(query=_query(index + [{"uuid": "h1", "type": "Grid2dRepresentation"}], xml=xml))
    core.state.fire(assembly_rev=1)
    assert core.state.ui_cube_grid_rows == [paths["gd_box"], paths["gt_box"]]
    assert core.tree.lattice_rows == frozenset([paths["gd_box"], paths["gt_box"]])
    assert core.ctx.time_depth_lattice_uuids() == ["gd", "gt"]
    assert _card(core)["models"] == [NEW, {"value": paths["gd_box"], "label": "Depth velocities"},
                                     {"value": paths["gt_box"], "label": "Time velocities"}]
    # what is no use to offer is left out; the same rows again write nothing
    core.ctx.time_depth_tree_unoffered = lambda: [paths["gt_box"]]
    assert core.ctx.time_depth_cube_grid_rows() == [paths["gd_box"]]
    core.ctx.time_depth_tree_unoffered = lambda: []
    writes = len(core.state.writes)
    core.state.fire(lazy_rev=1)
    assert len(core.state.writes) == writes
    # no channel: no lattice, said in the log, not raised
    world.query = types.SimpleNamespace(index=lambda: (_ for _ in ()).throw(RuntimeError("no channel")))
    assert core.ctx.time_depth_cube_grid_rows() == []


# ---- a grid of the tree as the velocity model -----------------------------------------------

def test_use_as_velocity_model_makes_an_editable_model_of_a_grid_in_depth(session, capsys):
    core, paths, world = session()
    world.loaded[paths["gd"]] = [_depth_grid("Velocity", "Amplitude")]
    core.controller.time_depth_from_grid(paths["gd_box"])
    card = _card(core)
    assert card["generated"] is True and card["data"] is False and card["model"] == "m1"
    assert card["models"] == [NEW, {"value": "m1", "label": "Depth velocities"}]
    assert (card["cube"]["nx"], card["cube"]["ny"], card["cube"]["nz"], card["cube"]["edited"]) == (2, 2, 2, 8)
    assert card["cube"]["extent"] == [0.0, 200.0, 0.0, 100.0] and card["cube"]["extent_from"] == "typed"
    assert [(column["x"], column["y"]) for column in card["columns"]] == [(100.0, 50.0)]
    assert card["note"].startswith(
        "the velocity model of Depth velocities: 2 × 2 × 2 cells, Velocity as the velocity,")
    assert card["note"].endswith(" — in depth in the file, read in two-way time")
    # read in two-way time on two even layers: 2 000 m/s down to 667 ms, then 2 500 m/s on average to 1 500 m
    assert card["cube"]["summary"]["vmin"] == 2000.0 and card["cube"]["summary"]["vmax"] == pytest.approx(2500.0)
    key = core.ctx.time_depth_cube_key()
    assert key == "tdl:1" and domain_convert.CUBES[key] is core.ctx.time_depth_cube()
    assert core.ctx.time_depth_law_doc()["from"] == "_gd:Velocity"
    assert "the velocity model taken from Depth velocities (Velocity)" in capsys.readouterr().out
    # the same velocity again: the model taken from it, nothing new
    writes = len(core.state.writes)
    core.controller.time_depth_from_grid(paths["gd_Velocity"])
    assert len(core.state.writes) == writes and [offered["label"] for offered in _card(core)["models"]] == [
        "New velocity model", "Depth velocities"]
    # a row the tree knows as a model of the session: that model made active
    _edit(core, op="model_activate", value="new")
    core.ctx.time_depth_tree_owner = lambda row: 1 if row == "/data/_model1" else None
    core.controller.time_depth_from_grid("/data/_model1")
    assert _card(core)["model"] == "m1"


def test_a_grid_in_time_is_read_as_it_is_its_velocity_shown_and_set_on_its_property(session):
    core, paths, world = session()
    core.state.values.update(fespp_last_render_panel_id="view_1", fespp_render_panels=[{"id": "view_1"}])
    core.eyes.shown["view_1"] = [paths["gt_Amplitude"]]
    world.loaded[paths["gt"]] = [_time_grid("Vint", "Amplitude")]
    typed = []
    core.ctx.property_type_set = lambda path, kind: typed.append((path, kind))
    core.ctx.property_position_set = lambda path, at: typed.append((path, at))
    core.controller.time_depth_from_grid(paths["gt_box"])
    card = _card(core)
    assert card["data"] is True and card["source"] == "property" and card["model"] == "m1"
    assert card["velocity"] == {"path": paths["gt_Vint"], "name": "Vint", "kind": "interval velocity", "at": "top",
                                "reading": "interval",
                                "properties": [{"value": paths["gt_Vint"], "label": "Vint"},
                                               {"value": paths["gt_Amplitude"], "label": "Amplitude"}]}
    assert card["note"] == ("Time velocities read as it is: 3 × 2 columns (I, J), 4 layers along K, 100 to 500 ms;"
                            " velocity: Vint (kind: interval velocity, its values at the top of their cells),"
                            " read as an interval velocity; above 100 ms its first velocity carries on up to time 0")
    assert core.ctx.time_depth_data_grid() == paths["gt"] and core.ctx.time_depth_data_velocity() == paths["gt_Vint"]
    assert core.ctx.time_depth_cube_key() == "tdl:1" and core.ctx.time_depth_columns() == []
    # the pill while it is built; the velocity, not the amplitude, shown in the view in use
    assert [key for key in core.state.writes if key in ("ui_work_note", "<flush>")] == [
        "ui_work_note", "<flush>", "ui_work_note", "<flush>"]
    assert core.eyes.set_to == [("view_1", [paths["gt_Vint"]])]
    # its velocity's kind and where its values stand are set on the property; a TDLaw is refused
    _edit(core, op="velocity_kind", reading="rms")
    _edit(core, op="velocity_at", at="centre")
    assert typed == [(paths["gt_Vint"], "rms velocity"), (paths["gt_Vint"], "centre")]
    _edit(core, op="add_column")
    assert _card(core)["problems"] == [THE_DATA_S] and _card(core)["refused"] == 1
    assert core.ctx.time_depth_law_doc() == {"name": "Time velocities", "from": "_gt:Vint", "data": paths["gt"],
                                             "velocity": paths["gt_Vint"]}


def test_a_velocity_not_read_is_read_first_then_taken_and_unticked_again(session):
    core, paths, world = session()
    world.loaded[paths["gd"]] = [_depth_grid("Amplitude")]
    before = [paths["gd_box"], paths["gd"], paths["gd_Amplitude"]]
    core.state.values["selected_paths"] = list(before)
    _edit(core, op="model_activate", value=paths["gd_box"])
    assert core.controller.reads == [before + [paths["gd_Velocity"]]]
    assert core.state.ui_work_note == "Reading Velocity for the velocity model…"
    assert _card(core)["model"] == "new"
    # the read ends: the grid is the model, its velocity unticked again
    world.loaded[paths["gd"]] = [_depth_grid("Velocity", "Amplitude")]
    core.state.fire(selected_paths=before + [paths["gd_Velocity"]])
    assert core.controller.reads[-1] == before
    assert core.state.ui_work_note == "" and _card(core)["models"][-1] == {"value": "m1", "label": "Depth velocities"}


def test_a_read_that_brings_no_velocity_is_said_and_new_drops_the_wait(session):
    core, paths, world = session()
    world.loaded[paths["gd"]] = [_depth_grid("Amplitude")]
    _edit(core, op="model_activate", value=paths["gd_box"])
    core.state.fire(ui_loading=False)
    card = _card(core)
    assert card["note"] == "not taken as the velocity model: its velocity was not read"
    assert card["problems"] == [card["note"]] and card["refused"] == 1 and card["model"] == "new"
    # chosen again, then "New velocity model": the read on its way no longer makes the model
    _edit(core, op="model_activate", value=paths["gd_box"])
    _edit(core, op="model_activate", value="new")
    assert core.state.ui_work_note == ""
    world.loaded[paths["gd"]] = [_depth_grid("Velocity", "Amplitude")]
    core.state.fire(selected_paths=[paths["gd_Velocity"]])
    assert _card(core)["models"] == [NEW] and _card(core)["model"] == "new" and len(core.controller.reads) == 2


def test_a_property_typed_anew_reads_the_grid_as_it_is_again(session):
    core, paths, world = session()
    world.loaded[paths["gt"]] = [_time_grid("Vint")]
    core.controller.time_depth_from_grid(paths["gt_Vint"])
    assert core.ctx.time_depth_cube_key() == "tdl:1"
    core.ctx.property_kind_of = lambda path: "rms velocity"
    listener = core.ctx.property_kind_listeners[-1]
    listener(paths["gd_Velocity"])          # a property of another grid: nothing
    assert core.ctx.time_depth_cube_key() == "tdl:1"
    listener(paths["gt_Vint"])
    card = _card(core)
    assert core.ctx.time_depth_cube_key() == "tdl:2" and card["velocity"]["reading"] == "rms"
    assert "read as an RMS velocity, made interval velocities by Dix's formula, not smoothed" in card["note"]
    assert [offered["label"] for offered in card["models"]] == ["New velocity model", "Time velocities"]


# ---- the inputs ----------------------------------------------------------------------

def test_the_source_of_the_inputs_is_chosen_in_the_card(session):
    core, _paths, world = session(bounds=BOUNDS, channels=[("W1", "log1", "TWT", "s")])
    _edit(core, op="source", value="property")
    card = _card(core)
    assert card["refused"] == 1 and card["problems"][0].startswith("the session's own model holds no property")
    _edit(core, op="source", value="wells")
    assert [question["title"] for question, _on_yes in world.asked] == ["Read the time logs of 1 well?"]
    assert _card(core)["refused"] == 2 and _card(core)["problems"] == []
    _edit(core, op="source", value="hand")
    assert _card(core)["source"] == "hand" and _card(core)["refused"] == 2
    assert core.ctx.time_depth_law_doc()["touched"] is False, "choosing a source touches no TDLaw"


def test_the_listeners_hear_each_change_and_a_failing_one_is_said(session, capsys):
    core, _paths, _world = session(bounds=BOUNDS)
    heard = []

    def failing():
        raise RuntimeError("deaf")

    core.ctx.time_depth_law_listeners += [failing, lambda: heard.append(_card(core)["columns"][0]["name"])]
    _edit(core, op="add_column", name="A-12")
    assert heard == ["A-12"] and "time-depth law listener: RuntimeError('deaf')" in capsys.readouterr().out
    core.ctx.time_depth_law_note("said by another card")
    assert _card(core)["note"] == "said by another card" and heard == ["A-12"]


def test_a_session_s_models_come_back_with_the_one_that_converts(session):
    core, _paths, _world = session(bounds=BOUNDS)
    _edit(core, op="add_column")
    _edit(core, op="generate")
    _edit(core, op="model_activate", value="new")
    _edit(core, op="set", index=1, velocity=2500)
    _edit(core, op="generate")
    _edit(core, op="model_activate", value="m1")
    _edit(core, op="model_activate", value="new")
    saved = core.ctx.time_depth_law_doc()
    assert [other.get("converting") for other in saved["others"]] == [True, None]
    other, _paths, _world = session(bounds=BOUNDS)
    forgotten = []
    other.ctx.time_depth_tree_forget = lambda: forgotten.append(True)
    other.ctx.time_depth_law_restore(saved)
    assert forgotten == [True] and other.ctx.time_depth_law_doc() == saved
    assert other.ctx.time_depth_converting_id() == core.ctx.time_depth_converting_id() == 1
    assert [row[1] for row in other.ctx.time_depth_models()] == ["Velocity model 1", "Velocity model 2"]
    assert _card(other)["model"] == "new" and _card(other)["models"] == _card(core)["models"]
