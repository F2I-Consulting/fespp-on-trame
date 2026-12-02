"""The Values view's Map (units/values_map) over a fake session: its names
and its key; a layer is read last J first, each cell its value and its
colour in the view's table, the layer asked kept within the grid; a property
painting nothing is dressed as its eye would, by code or on its range; a part
blanks the cells out of it; the map says why it cannot show a layer; a cell
of the velocity model is edited and the map read again, nowhere else; the
map is editable on the velocity model's grid only."""
import sys
from types import SimpleNamespace

import numpy as np

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine import categorical_palette
from fesviz.engine import source_resolver
from fesviz.engine import stats_supports
from fesviz.units.values_map import ValuesMap
from tests.unit.test_colormap_unit import Journal, State
from tests.unit.test_view_doors_unit import Controller

CONTAINER = "/data/_gridfolder_1"
GRID = CONTAINER + "/_grid_1"
PORO = CONTAINER + "/_propsfolder_2/_poro_3"
VELOCITY = CONTAINER + "/_propsfolder_2/_velocity_4"
# a grid of 3 x 2 cells, 2 layers: the value of cell (i, j, k) is k * 10 + j * 3 + i
VALUES = np.array([k * 10 + j * 3 + i for k in range(2) for j in range(2) for i in range(3)], dtype=float)


class _Array:
    def __init__(self, values):
        self.values = np.asarray(values, dtype=float)

    def GetNumberOfTuples(self):
        return len(self.values)


class _Grid:
    """The grid's IJK block: its extent and its cell arrays."""

    def __init__(self, arrays, extent=(0, 3, 0, 2, 0, 2)):
        self.arrays, self.extent = arrays, extent

    def GetExtent(self):
        return self.extent

    def GetCellData(self):
        return SimpleNamespace(GetArray=lambda name: self.arrays.get(name))


class _Lut:
    """A colour table: a value's red is the value itself."""

    def __init__(self, journal, name):
        self.journal, self.name = journal, name

    def GetClientSideObject(self):
        return SimpleNamespace(MapScalars=lambda values, mode, component: np.array(
            [[int(value) % 256, 0, 255, 255] for value in values], dtype=np.uint8))

    def RescaleTransferFunction(self, low, high):
        self.journal.note("rescale", self.name, low, high)


def _session(monkeypatch, **values):
    """The Map of a session whose view_1 reads PORO on the grid, coloured in
    its scene by PORO."""
    values.setdefault("ui_node_values_by_view", {})
    journal = Journal()
    monkeypatch.setitem(sys.modules, "vtkmodules.util.numpy_support", SimpleNamespace(
        vtk_to_numpy=lambda data: data.values if isinstance(data, _Array) else data,
        numpy_to_vtk=lambda values, deep: values))
    monkeypatch.setattr(source_resolver, "resolve_array_for_path",
                        lambda registry, tree, rep_path, path: ("CELLS", "name", f"source of {path}"))
    monkeypatch.setattr(categorical_palette, "categories_for", lambda tree, rep_path, name, source, assoc, reader=None: (
        ([(1, "sand")], "") if name == "FACIES" else (None, "no codes")))
    monkeypatch.setattr(categorical_palette, "apply", lambda lut, codes: journal.note("apply", lut.name, codes))
    monkeypatch.setattr(categorical_palette, "tame", lambda lut: journal.note("tame", lut.name))
    luts = {name: _Lut(journal, name) for name in ("PORO", "FACIES", "velocity", "NTG")}
    entry = SimpleNamespace(label="Porosity", color_array="PORO", assoc="CELLS")
    pinned = set()
    scene = SimpleNamespace(block_state={GRID: entry}, scoped_lut=luts.get, range_pinned=lambda lut: lut.name in pinned)
    arrays = {"PORO": _Array(VALUES / 100.0 + 0.001), "FACIES": _Array(VALUES % 3),
              "velocity": _Array(VALUES * 100.0), "NTG": _Array(VALUES), "SHORT": _Array([1.0])}
    datasets = {GRID: [(_Grid(arrays), 4), ("no extent", 5)]}
    ctx = SimpleNamespace(blockscope_scenes={"view_1": scene},
                          assembly_index=SimpleNamespace(datasets=lambda rep_path: datasets.get(rep_path)))
    paths = {"view_1": PORO}
    nodes = {"view_1": (None, "CELLS", ["PORO"], "")}
    core = SimpleNamespace(
        state=State(journal, **values), controller=Controller(journal), ctx=ctx, tree="tree", lifecycle=Lifecycle(),
        multi_view=lambda: None, source_registry=SimpleNamespace(shared_source=lambda: "reader"),
        activation=SimpleNamespace(values_path=lambda view_id: paths.get(view_id, "")))
    blocks = SimpleNamespace(rep_path_of=lambda path: GRID if path.startswith(CONTAINER) else None,
                             of_view_node=lambda view_id: nodes.get(view_id, (None, "CELLS", [], "Block not loaded.")))
    unit = ValuesMap(core, blocks=blocks)
    return SimpleNamespace(unit=unit, call=core.controller, state=core.state, journal=journal, ctx=ctx, paths=paths,
                           nodes=nodes, entry=entry, pinned=pinned, arrays=arrays, datasets=datasets, scene=scene)


def _map(session, view_id="view_1"):
    return session.state.ui_node_map_by_view[view_id]


def test_the_map_s_names_and_its_key(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == [
        "node_map_cell", "node_values_map"]
    assert session.journal == [("state", "ui_node_map_by_view", {})] and session.state.watched == []


def test_a_layer_is_read_last_j_first_with_its_colours(monkeypatch):
    session = _session(monkeypatch)
    session.call.node_values_map({"k": 1}, "view_1")
    shown = _map(session)
    assert (shown["array"], shown["k"], shown["nk"], shown["ni"], shown["nj"], shown["editable"]) == (
        "Porosity", 1, 2, 3, 2, False)
    assert shown["rows"] == [[0.131, 0.141, 0.151], [0.101, 0.111, 0.121]]
    assert shown["colors"] == [["#0000ff"] * 3, ["#0000ff"] * 3], "the values are under 1: red 0"
    session.entry.label = ""
    session.call.node_values_map({"k": 7}, 1)
    assert _map(session, "1") == {"error": "No grid for this node."}
    session.call.node_values_map({"k": 7}, "view_1")
    assert (_map(session)["k"], _map(session)["array"]) == (1, "PORO"), "the layer asked kept in the grid"
    session.call.node_values_map(None, "view_1")
    assert _map(session)["k"] == 0 and _map(session)["rows"][1] == [0.001, 0.011, 0.021]


def test_a_property_painting_nothing_is_dressed_as_its_eye_would(monkeypatch):
    session = _session(monkeypatch)
    session.nodes["view_1"] = (None, "CELLS", ["NTG"], "")
    session.paths["view_1"] = CONTAINER + "/_propsfolder_2/_ntg_5"
    session.call.node_values_map({"k": 1}, "view_1")
    assert session.journal[1:3] == [("tame", "NTG"), ("rescale", "NTG", 0.0, 15.0)]
    assert _map(session)["array"] == "NTG" and _map(session)["colors"][0] == ["#0d00ff", "#0e00ff", "#0f00ff"]
    session.pinned.add("NTG")
    session.journal.clear()
    session.call.node_values_map({"k": 0}, "view_1")
    assert session.journal[0] == ("tame", "NTG") and session.journal[1][0] == "state", "a pinned range stays"
    session.nodes["view_1"] = (None, "CELLS", ["FACIES"], "")
    session.journal.clear()
    session.call.node_values_map({"k": 0}, "view_1")
    assert session.journal[0] == ("apply", "FACIES", [(1, "sand")]), "a property of codes painted by code"
    session.entry.color_array = "NTG"
    session.nodes["view_1"] = (None, "CELLS", ["NTG"], "")
    session.journal.clear()
    session.call.node_values_map({"k": 0}, "view_1")
    assert session.journal[0][0] == "state", "a table that paints another object is taken as it is"


def test_a_part_blanks_the_cells_out_of_it(monkeypatch):
    session = _session(monkeypatch, ui_node_values_by_view={"view_1": {"part": "/part"}})
    monkeypatch.setattr(stats_supports, "cell_map", lambda registry, part, rep_path, tree: (
        np.array([0, 4, 7, 99, -1]) if (part, rep_path, tree) == ("/part", GRID, "tree") else None, None))
    session.call.node_values_map({"k": 0}, "view_1")
    assert _map(session)["rows"] == [[None, 0.041, None], [0.001, None, None]]
    assert _map(session)["colors"] == [[None, "#0000ff", None], ["#0000ff", None, None]]
    session.call.node_values_map({"k": 1, "part": ""}, "view_1")
    assert None not in _map(session)["rows"][0], "the whole grid asked"
    session.call.node_values_map({"k": 1}, "view_1")
    assert _map(session)["rows"] == [[None, None, None], [None, 0.111, None]]


def test_the_map_says_why_it_cannot_show_a_layer(monkeypatch, capsys):
    session = _session(monkeypatch)
    said = []
    for change in (lambda: session.nodes.update(view_1=(None, "CELLS", [], "Array not read.")),
                   lambda: session.entry.__setattr__("color_array", ""),
                   lambda: session.nodes.update(view_1=(None, "CELLS", [], "")),
                   lambda: session.nodes.update(view_1=(None, "CELLS", ["SHORT"], "")),
                   lambda: session.datasets.update({GRID: [(_Grid(session.arrays, (0, 300, 0, 200, 0, 1)), 4)]}),
                   lambda: session.datasets.update({GRID: [("no extent", 5)]}),
                   lambda: session.datasets.update({GRID: None})):
        change()
        session.call.node_values_map({"k": 0}, "view_1")
        said.append(_map(session).get("error"))
    assert said == [
        None, "Array not read.", "The map reads a cell property: click one in the tree, or open its eye.",
        "SHORT is not one value per cell of the grid.", "A layer of 300 × 200 cells is too wide for the map (40000 at most).",
        "The map reads an IJK grid: this node has none loaded.", "The map reads an IJK grid: this node has none loaded."]
    session.call.node_values_map({"k": "deep"}, "view_1")
    assert _map(session) == {"error": "Map unavailable: invalid literal for int() with base 10: 'deep'"}
    assert "[fespp] values map error (view_1):" in capsys.readouterr().out


def test_a_cell_of_the_velocity_model_is_edited_and_the_map_read_again(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.call.node_map_cell({"i": 1, "j": 0, "k": 1, "v": 2500.0}, "view_1")
    assert "a cell edited off the velocity model refused" in capsys.readouterr().out
    assert [entry for entry in session.journal if entry[0] == "time_depth_law_edit"] == []
    session.ctx.time_depth_tree_current = lambda: {"grid": GRID, "container": CONTAINER}
    session.journal.clear()
    session.call.node_map_cell({"i": 1, "j": 0, "k": 1, "v": 2500.0, "extra": True}, "view_1")
    assert session.journal[0] == ("time_depth_law_edit", {"op": "cell", "i": 1, "j": 0, "k": 1, "v": 2500.0})
    assert _map(session)["k"] == 1


def test_the_map_is_editable_on_the_velocity_model_s_grid_only(monkeypatch):
    session = _session(monkeypatch)
    session.paths["view_1"] = VELOCITY
    session.nodes["view_1"] = (None, "CELLS", ["velocity"], "")
    session.call.node_values_map({"k": 0}, "view_1")
    assert _map(session)["editable"] is False
    session.ctx.time_depth_tree_current = lambda: {"grid": "/other", "container": CONTAINER}
    session.call.node_values_map({"k": 0}, "view_1")
    assert _map(session)["editable"] is False, "the grid is not the model's: its container is"
    session.ctx.time_depth_tree_current = lambda: {"grid": GRID, "container": CONTAINER}
    session.call.node_values_map({"k": 0}, "view_1")
    assert _map(session)["editable"] is True
    session.nodes["view_1"] = (None, "CELLS", ["NTG"], "")
    session.call.node_values_map({"k": 0}, "view_1")
    assert _map(session)["editable"] is False, "a property other than the velocity"
    session.ctx.time_depth_tree_current = lambda: None
    session.call.node_map_cell({"k": 0}, "view_1")
    assert _map(session)["k"] == 0 and not [entry for entry in session.journal if entry[0] == "time_depth_law_edit"]


def test_a_vector_is_mapped_by_its_magnitude(monkeypatch):
    session = _session(monkeypatch)
    session.arrays["VEC"] = _Array(np.column_stack([VALUES * 3.0, VALUES * 4.0, np.zeros(12)]))
    session.arrays["VEC"].values[2] = np.nan
    session.nodes["view_1"] = (None, "CELLS", ["VEC"], "")
    session.call.node_values_map({"k": 0}, "view_1")
    assert _map(session)["rows"] == [[15.0, 20.0, 25.0], [0.0, 5.0, None]], "NaN is no value"
    assert _map(session)["array"] == "VEC" and _map(session)["colors"] is None, "no table of it in the view"
    assert [entry[0] for entry in session.journal] == ["state", "state"], "nothing dressed"
