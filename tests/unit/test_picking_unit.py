"""The pick in a 3D view (units/picking) over a fake session: the hand and
the frustum tools keep their controller; a click on nothing lets the view's
selection go and says so; a click on a cell holds it as the view's pick,
makes its node active and says its cell, its I J K and its value; a
rectangle says how many cells in how many blocks and the range of their
values; a display ParaView maps nothing back on (a crop, a threshold) is
picked by rays and its cells found in the grid by where they are; through
the volume the frustum is built in each display's data coordinates and the
blocks the view does not draw are left out; a point set is picked by its
points; a pick on a selection extract or on the cut scene is the grid's own
cells; the readout's value, unit, category and nodes; the void, a line and
a box behind the eye are told without a selection render."""
import sys
import types
from types import SimpleNamespace

import numpy as np
import paraview

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.scene import selection_sources
from fesviz.app.scene.selection import Selection
from fesviz.engine import property_values
from fesviz.engine import ray_pick
from fesviz.engine.blockscope import assembly_index
from fesviz.units import picking
from fesviz.units.picking import Picking

#: what makes the unit, and the module whose ParaView names the session fakes
MAKE, MODULE = Picking, picking

# the world height of the near and of the far plane of the fake eye
NEAR, FAR = 1000.0, -1000.0

# the blocks of the shared source: the grid G, the wellbore W, the grid H
# (which view_1 does not draw) and the point set P
FLATS = {"/G": 3, "/W": 7, "/H": 9, "/P": 11}
TITLES = {"/G": "Grid G", "/W": "Well A", "/H": "Grid H", "/P": "Points P"}
LABELS = {"PORO": ("Porosity", "m3/m3"), "NTG": ("Net to gross", "Euc"), "FACIES": ("Facies", ""),
          "DEPTH": ("Depth", "m"), "VELOCITY": ("Velocity", "m/s")}


# ---- trame ------------------------------------------------------------------------------

class _Controller:
    """A trame controller as a unit uses it: `set(name)` binds a function,
    read back as an attribute."""

    def set(self, name):
        def bind(function):
            setattr(self, name, function)
            return function
        return bind


class _State(SimpleNamespace):
    """A trame state: names read and written at once, as attributes or as
    items; `change` keeps who watches which keys."""

    def __setitem__(self, key, value):
        setattr(self, key, value)

    def __getitem__(self, key):
        return getattr(self, key, None)

    def change(self, *keys):
        def bind(function):
            self.watchers.append(keys)
            return function
        return bind


# ---- VTK and ParaView ---------------------------------------------------------------------

class _Reference:
    """vtkCommonCore.reference: a number a call writes into."""

    def __init__(self, value):
        self.value = value

    def set(self, value):
        self.value = value

    def __float__(self):
        return float(self.value)

    def __int__(self):
        return int(self.value)


class _Collection:
    """A vtkCollection."""

    def __init__(self):
        self.items = []

    def GetNumberOfItems(self):
        return len(self.items)

    def GetItemAsObject(self, index):
        return self.items[index]


class _IdList:
    """A vtkIdList a dataset fills."""

    def __init__(self):
        self.ids = []

    def GetNumberOfIds(self):
        return len(self.ids)

    def GetId(self, index):
        return self.ids[index]


def _cell_coordinates(cell, extent, ijk):
    """vtkStructuredData.ComputeCellStructuredCoordsForExtent."""
    sizes = [extent[1] - extent[0], extent[3] - extent[2], extent[5] - extent[4]]
    ijk[:] = [cell % sizes[0], (cell // sizes[0]) % sizes[1], cell // (sizes[0] * sizes[1])]


class _Renderer:
    """The eye straight above the data, looking down: the display pixel
    (x, y) is the world's (x, y); the depth runs from the near plane (0) to
    the far one (1)."""

    def SetDisplayPoint(self, east, north, depth):
        self.display = (east, north, depth)

    def DisplayToWorld(self):
        east, north, depth = self.display
        self.world = (east, north, NEAR + (FAR - NEAR) * depth, 1.0)

    def GetWorldPoint(self):
        return self.world

    def SetWorldPoint(self, east, north, height, weight):
        self.world = (east, north, height, weight)

    def WorldToDisplay(self):
        east, north, height, _weight = self.world
        self.display = (east, north, (NEAR - height) / (NEAR - FAR))

    def GetDisplayPoint(self):
        return self.display


class _Property:
    """A proxy property: its elements, or its proxies."""

    def __init__(self, *elements, proxies=()):
        self.elements, self.proxies = elements, list(proxies)

    def GetElement(self, index):
        return self.elements[index]

    def GetNumberOfProxies(self):
        return len(self.proxies)

    def GetProxy(self, index):
        return self.proxies[index]


class _Rep:
    """A display of `source`, shown, pickable, drawn at `scale`."""

    def __init__(self, source, scale=(1.0, 1.0, 1.0), visible=1):
        self.properties = {"Input": _Property(proxies=[source]), "Visibility": _Property(visible),
                           "Pickable": _Property(1), "Scale": _Property(*scale),
                           "Position": _Property(0.0, 0.0, 0.0)}

    def GetProperty(self, name):
        return self.properties.get(name)

    def GetXMLName(self):
        return "GeometryRepresentation"


class _Source:
    """A pipeline proxy: its global id, the data it outputs, the selection
    it was given; its own python proxy and client-side object."""

    def __init__(self, global_id, output=None, selected=0):
        self.global_id, self.output, self.selected = global_id, output, selected
        self.selection = None
        self.SMProxy = self

    def GetGlobalIDAsString(self):
        return self.global_id

    def SetSelectionInput(self, port, source, output_port):
        self.selection = source

    def CleanSelectionInputs(self, port):
        self.selection = None

    def GetClientSideObject(self):
        return self

    def GetOutputDataObject(self, port):
        return self.output

    def GetSelectionOutput(self, port):
        information = SimpleNamespace(GetNumberOfCells=lambda: self.selected)
        return SimpleNamespace(GetDataInformation=lambda: information)


class _Selection:
    """A selection source proxy: its kind and its properties (IDs,
    Frustum, FieldType)."""

    def __init__(self, kind, **properties):
        self.kind, self.properties = kind, properties
        self.SMProxy = self

    def UpdateVTKObjects(self):
        pass


class _SurfaceView:
    """The view proxy's hardware selection: what it answers, for cells and
    for points ([(representation, ids)])."""

    def __init__(self, representations):
        self.representations = representations
        self.cells, self.points = [], []

    def GetProperty(self, name):
        return _Property(proxies=self.representations) if name == "Representations" else None

    def SelectSurfaceCells(self, region, reps, sources, *flags):
        return self._answer(self.cells, reps, sources)

    def SelectSurfacePoints(self, region, reps, sources, *flags):
        return self._answer(self.points, reps, sources)

    def _answer(self, answer, reps, sources):
        for rep, ids in answer:
            reps.items.append(rep)
            sources.items.append(_Selection("hardware", IDs=list(ids)))
        return bool(answer)


# ---- the data -----------------------------------------------------------------------------

class _Array:
    """A data array: a value, or a tuple of them, per id."""

    def __init__(self, values):
        self.values = list(values)

    def GetNumberOfTuples(self):
        return len(self.values)

    def GetNumberOfComponents(self):
        return len(self.values[0]) if self.values and isinstance(self.values[0], tuple) else 1

    def GetTuple(self, index):
        value = self.values[index]
        return value if isinstance(value, tuple) else (value,)

    def GetComponent(self, index, component):
        return self.GetTuple(index)[component]

    def GetValue(self, index):
        return self.values[index]


class _Grid:
    """A grid of `size` (ni, nj, nk) cells 1 m wide from `origin`, its
    layers 10 m thick from z = 0 down; cell i + ni (j + nj k), PORO on its
    cells and DEPTH on its nodes. Its own cell locator: a vertical ray
    meets the top of the column under it."""

    def __init__(self, size=(4, 3, 2), origin=(0, 0), kind="vtkExplicitStructuredGrid"):
        self.size, self.origin, self.kind = size, origin, kind
        cells = size[0] * size[1] * size[2]
        self.cell_arrays = {"PORO": _Array([round(0.1 + 0.01 * cell, 4) for cell in range(cells)]),
                            "FACIES": _Array([cell % 3 for cell in range(cells)]),
                            "VELOCITY": _Array([(3.0, 4.0)] * cells)}
        self.point_arrays = {"DEPTH": _Array([-point[2] for point in self._points()])}
        self.locator = self

    def _points(self):
        ni, nj, nk = self.size
        return [(self.origin[0] + index % (ni + 1), self.origin[1] + (index // (ni + 1)) % (nj + 1),
                 -10.0 * (index // ((ni + 1) * (nj + 1)))) for index in range((ni + 1) * (nj + 1) * (nk + 1))]

    def IsA(self, name):
        return name in (self.kind, "vtkDataSet")

    def GetNumberOfCells(self):
        return self.size[0] * self.size[1] * self.size[2]

    def GetNumberOfPoints(self):
        return (self.size[0] + 1) * (self.size[1] + 1) * (self.size[2] + 1)

    def GetBounds(self):
        return (self.origin[0], self.origin[0] + self.size[0], self.origin[1], self.origin[1] + self.size[1],
                -10.0 * self.size[2], 0.0)

    def GetExtent(self):
        return (0, self.size[0], 0, self.size[1], 0, self.size[2])

    def GetCellData(self):
        return SimpleNamespace(GetArray=self.cell_arrays.get)

    def GetPointData(self):
        return SimpleNamespace(GetArray=self.point_arrays.get)

    def GetPoint(self, point_id):
        return self._points()[point_id]

    def GetCellPoints(self, cell, id_list):
        ni, nj, _nk = self.size
        i, j, k = cell % ni, (cell // ni) % nj, cell // (ni * nj)
        id_list.ids = [(i + di) + (ni + 1) * ((j + dj) + (nj + 1) * (k + dk))
                       for dk in (0, 1) for dj in (0, 1) for di in (0, 1)]

    def GetCell(self, cell):
        id_list = _IdList()
        self.GetCellPoints(cell, id_list)
        corners = SimpleNamespace(values=[self.GetPoint(point_id) for point_id in id_list.ids])
        points = SimpleNamespace(GetNumberOfPoints=lambda: 8, GetData=lambda: corners)
        return SimpleNamespace(GetPoints=lambda: points)

    def IntersectWithLine(self, start, end, tolerance, along, point, parametric, sub_id, cell_id):
        i, j = int(np.floor(start[0] - self.origin[0])), int(np.floor(start[1] - self.origin[1]))
        if not (0 <= i < self.size[0] and 0 <= j < self.size[1]):
            return 0
        along.set(start[2] / (start[2] - end[2]))
        cell_id.set(i + self.size[0] * j)
        return 1

    def FindCell(self, point):
        i, j = int(np.floor(point[0] - self.origin[0])), int(np.floor(point[1] - self.origin[1]))
        k = int(np.floor(-point[2] / 10.0))
        ni, nj, nk = self.size
        return i + ni * (j + nj * k) if 0 <= i < ni and 0 <= j < nj and 0 <= k < nk else -1


class _PolyData:
    """A polydata of `verts` vertices and `lines` lines over `points`
    points within `bounds`; no ray meets it (it has no area), `near_line`
    is what passes within a few pixels of it."""

    def __init__(self, bounds, points=2, verts=0, lines=1):
        self.bounds, self.points, self.verts, self.lines = bounds, points, verts, lines
        self.near_line = None
        self.locator = SimpleNamespace(IntersectWithLine=lambda *args: 0)

    def IsA(self, name):
        return name in ("vtkPolyData", "vtkDataSet")

    def GetNumberOfCells(self):
        return self.verts + self.lines

    def GetNumberOfPoints(self):
        return self.points

    def GetNumberOfVerts(self):
        return self.verts

    def GetNumberOfLines(self):
        return self.lines

    def GetNumberOfPolys(self):
        return 0

    def GetNumberOfStrips(self):
        return 0

    def GetBounds(self):
        return self.bounds

    def GetCellData(self):
        return SimpleNamespace(GetArray=lambda name: None)

    def GetPointData(self):
        return SimpleNamespace(GetArray=lambda name: None)


class _Composite:
    """A composite dataset: its leaves by flat index."""

    def __init__(self, leaves):
        self.leaves = leaves

    def IsA(self, name):
        return name == "vtkCompositeDataSet"


class _Scene:
    """A view's BlockScope scene: the blocks it shows, the ones its
    isolates took, each block's colouring, its cut."""

    def __init__(self, shown, isolated=()):
        self.shown, self.isolated = set(shown), list(isolated)
        self.block_state = {}
        self.tips, self.crop = set(), None

    def shown_selectors(self):
        return set(self.shown)

    def crop_tip_ids(self):
        return set(self.tips)


class _AssemblyIndex:
    """The assembly index: the flats of a node, the datasets of a grid."""

    def __init__(self, datasets):
        self.by_flat = datasets

    def flat_indices(self, selector, subtree=True):
        return [FLATS[selector]] if selector in FLATS else []

    def datasets(self, rep_path, subtree=True):
        return [(self.by_flat.get(FLATS[rep_path]), FLATS[rep_path])]


class _Tree:
    """The tree: the wellbore "Well A" holds its trajectory; the grid G
    belongs to no well."""

    NODES = {"/W": (1, "Wellbore", "Well A", None), "/W/Trajectory": (2, "Trajectory", "Drilled", 1),
             "/G": (3, "IjkGrid", "Grid G", None)}

    def find_node_id(self, path):
        return self.NODES[path][0] if path in self.NODES else None

    def find_parent_node_id_with_type(self, node_id, node_type):
        parent = next(node[3] for node in self.NODES.values() if node[0] == node_id)
        while parent is not None:
            node = next(node for node in self.NODES.values() if node[0] == parent)
            if node[1] == node_type:
                return parent
            parent = node[3]
        return None

    def find_title(self, node_id):
        return next(node[2] for node in self.NODES.values() if node[0] == node_id)


# ---- the session ----------------------------------------------------------------------------

def _module(name, **attributes):
    """A module named `name` holding `attributes`."""
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


def _install_paraview(monkeypatch, session):
    """VTK and ParaView as the pick reaches them: the selection sources it
    makes kept in `session.made`, the source's selection cleared counted in
    `session.cleared`, a frustum converted by `session.frustum_holds`."""
    def maker(kind):
        def make(**properties):
            session.made.append(_Selection(kind, **properties))
            return session.made[-1]
        return make

    def convert(_kind, frustum, proxy, _port):
        ids = session.frustum_holds(frustum, proxy)
        return _Selection("converted", IDs=ids) if ids is not None else None

    kinds = ("FrustumSelectionSource", "CompositeDataIDSelectionSource", "IDSelectionSource")
    manager = _module("paraview.servermanager", _getPyProxy=lambda proxy: proxy,
                      sources=SimpleNamespace(**{kind: maker(kind) for kind in kinds}))
    simple = _module("paraview.simple", ClearSelection=session.cleared.append)
    modules = {
        "paraview.servermanager": manager, "paraview.simple": simple,
        "paraview.modules": _module("paraview.modules"),
        "paraview.modules.vtkRemotingViews": _module(
            "paraview.modules.vtkRemotingViews",
            vtkSMSelectionHelper=SimpleNamespace(ConvertSelectionSource=convert)),
        "vtkmodules": _module("vtkmodules"), "vtkmodules.util": _module("vtkmodules.util"),
        "vtkmodules.vtkCommonCore": _module("vtkmodules.vtkCommonCore", vtkCollection=_Collection,
                                            reference=_Reference, vtkIdList=_IdList),
        "vtkmodules.vtkCommonDataModel": _module(
            "vtkmodules.vtkCommonDataModel", vtkSelectionNode=SimpleNamespace(INDICES=4),
            vtkStructuredData=SimpleNamespace(ComputeCellStructuredCoordsForExtent=_cell_coordinates)),
        "vtkmodules.util.numpy_support": _module("vtkmodules.util.numpy_support",
                                                 vtk_to_numpy=lambda array: np.asarray(array.values)),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(paraview, "servermanager", manager, raising=False)
    monkeypatch.setattr(paraview, "simple", simple, raising=False)
    monkeypatch.setattr(MODULE, "servermanager", manager, raising=False)
    monkeypatch.setattr(MODULE, "pvsimple", simple)


def _install_engine(monkeypatch, session):
    """The engine the pick reads: a composite's leaves, a property's name
    and unit, the lines near a ray, a point set's selection."""
    monkeypatch.setattr(assembly_index, "leaves", lambda data, skip_empty=True: [
        (flat, leaf) for flat, leaf in data.leaves.items() if leaf is not None or not skip_empty])
    monkeypatch.setattr(property_values, "name_and_unit",
                        lambda state, tree, array_path, fallback="": LABELS.get(array_path.rsplit("/", 1)[-1],
                                                                                (fallback, "")))
    monkeypatch.setattr(ray_pick, "near_lines", lambda dataset, *args, **kwargs: getattr(dataset, "near_line", None))
    monkeypatch.setattr(selection_sources, "set_on",
                        lambda proxy, cells, points: session.calls.append(("set_on", proxy.global_id, cells, points)))


def _session(monkeypatch, *, held=True):
    """The pick of the 3D view `view_1`, its hand and frustum tools on.

    The source's composite display (drawn twice exaggerated) holds the
    grid G (block 3, coloured by PORO), the wellbore W (7), the grid H (9),
    which this view does not draw, and the point set P (11); an isolate of
    G draws its crop C (I from 1) apart. `held`: whether the view holds the
    source's selection when a pick lets it go."""
    grid, well = _Grid(), _PolyData((8.0, 8.0, 8.0, 8.0, -20.0, 0.0))
    cloud = _PolyData((2.0, 3.0, 0.5, 1.5, -1.0, 0.0), points=5, verts=1, lines=0)
    crop = _Grid(size=(3, 3, 2), origin=(1, 0), kind="vtkUnstructuredGrid")
    source = _Source("SRC", _Composite({3: grid, 7: well, 9: _Grid(origin=(20, 20)), 11: cloud}))
    crop_proxy = _Source("CROP", crop)
    composite, isolate = _Rep(source, scale=(1.0, 1.0, 2.0)), _Rep(crop_proxy, scale=(1.0, 1.0, 2.0))
    view = SimpleNamespace(SMProxy=_SurfaceView([composite, isolate]), GetRenderer=_Renderer)
    scene = _Scene(shown=("/G", "/W", "/P"))
    scene.block_state["/G"] = SimpleNamespace(color_array="PORO", label="PORO", categories=[])
    state = _State(watchers=[], ui_pick_mode__view_1=True, ui_frustum_mode__view_1=True)
    session = SimpleNamespace(grid=grid, well=well, cloud=cloud, crop=crop, source=source, crop_proxy=crop_proxy,
                              composite=composite, isolate=isolate, view=view, scene=scene, state=state,
                              calls=[], made=[], cleared=[], drawn=[], activated=[], globes=set(),
                              frustum_holds=lambda frustum, proxy: None)
    core = SimpleNamespace(
        state=state, controller=_Controller(), tree=_Tree(), lifecycle=Lifecycle(), selection=Selection(),
        multi_view=lambda: SimpleNamespace(get_pv_view={"view_1": view}.get),
        ctx=SimpleNamespace(blockscope_scenes={"view_1": scene}, grid_isolates={("view_1", "/G"): object()},
                            assembly_index=_AssemblyIndex({3: grid, 7: well, 11: cloud}), pick_twins=[]),
        active_data_source=SimpleNamespace(get_display_source=lambda: source),
        scheduler=SimpleNamespace(mark_dirty=session.drawn.append, flush=lambda: session.drawn.append("flush")),
        activation=SimpleNamespace(activate=lambda view_id, path: session.activated.append((view_id, path))))
    _install_paraview(monkeypatch, session)
    _install_engine(monkeypatch, session)

    def lent(name, answer=None):
        def function(*args):
            session.calls.append((name,) + args)
            return answer
        return function

    session.core = core
    session.unit = MAKE(
        core, unhighlight_extracts=lent("unhighlight_extracts"), clear_selection_of=lent("clear_selection_of", held),
        colormap_array_path=lambda view_id, path: f"{path}/{scene.block_state[path].color_array}",
        display_title=lambda path, fallback: TITLES.get(path, fallback),
        drop_block_highlight=lent("drop_block_highlight"),
        globe_scene=lambda view_id: scene if view_id in session.globes else None,
        leaf_dataset={3: grid, 7: well, 11: cloud}.get, locator_for=lambda dataset, what: dataset.locator,
        own_selection=lent("own_selection"),
        path_for_flat_index={flat: path for path, flat in FLATS.items()}.get,
        collection_flats=lambda collection, path: sorted(collection.leaves), pick_region=lambda ev, pv_view: ev[:4],
        publish_cell_counts=lent("publish_cell_counts"), refresh_values=lent("refresh_values"),
        rep_path_of=lambda path: path.split("/_propsfolder_")[0],
        selection_ids=lambda selection: list(selection.properties.get("IDs") or []))
    return session


def _cut_leaf(source_cells):
    """A block cut or extracted from G: three cells, each the source cell
    of `source_cells` (vtkOriginalCellIds)."""
    leaf = _Grid(size=(3, 1, 1))
    leaf.cell_arrays["vtkOriginalCellIds"] = _Array(source_cells)
    return leaf


def _pick(session, region, mode="surface"):
    """The hand (`mode` "surface") or the frustum over `region` [x0, y0,
    x1, y1] of view_1, as the client sends it."""
    session.core.controller.view_pick(list(region) + [1000, 700], "view_1", mode)


def _said(session):
    """What view_1's pick line says, and whether it offers to centre on a pick."""
    return session.state["ui_pick_info__view_1"], session.state["ui_nav_has_pick__view_1"]


def _lent_calls(session):
    """The names of the functions the unit was lent, as it called them."""
    return [call[0] for call in session.calls]


# ---- the names ------------------------------------------------------------------------------

def test_the_tools_keep_their_controller_and_nothing_is_written_as_it_is_made(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(vars(session.core.controller)) == ["view_pick"]
    assert session.state.watchers == [] and not any(session.core.lifecycle.subscribers(event) for event in EVENTS)
    assert sorted(vars(session.state)) == ["ui_frustum_mode__view_1", "ui_pick_mode__view_1", "watchers"]


def test_a_tool_off_a_globe_view_or_a_short_gesture_picks_nothing(monkeypatch):
    session = _session(monkeypatch)
    session.state.ui_pick_mode__view_1 = False
    _pick(session, (1, 1, 1, 1))
    session.state.ui_pick_mode__view_1 = True
    session.core.controller.view_pick([1, 1, 1], "view_1")
    session.core.controller.view_pick([1, 1, 1, 1, 1000, 700], "view_2")
    session.globes.add("view_1")
    _pick(session, (1, 1, 1, 1))
    assert session.calls == [] and session.drawn == [] and _said(session) == (None, None)


# ---- a click --------------------------------------------------------------------------------

def test_a_click_on_nothing_lets_the_view_s_selection_go_and_says_so(monkeypatch):
    session = _session(monkeypatch)
    session.core.selection.hold("view_1", {3: [5]}, pick=True)
    _pick(session, (30, 30, 30, 30))
    assert _said(session) == ("(no cell selected)", False)
    assert _lent_calls(session) == ["clear_selection_of", "drop_block_highlight", "unhighlight_extracts",
                                    "publish_cell_counts", "refresh_values"]
    assert session.core.selection.last_pick == {} and session.core.selection.cells == {}
    assert session.drawn == ["view_1", "flush"] and session.made == []
    # a view that does not hold the source's selection leaves the tree's highlight alone
    other = _session(monkeypatch, held=False)
    _pick(other, (30, 30, 30, 30))
    assert "drop_block_highlight" not in _lent_calls(other)


def test_a_click_on_a_cell_holds_it_and_says_its_cell_its_ijk_and_its_value(monkeypatch):
    session = _session(monkeypatch)
    session.view.SMProxy.cells = [(session.composite, [3, 0, 5])]
    _pick(session, (1, 1, 1, 1))
    assert _said(session) == ("Grid G  cell #5  I 2 J 2 K 1  Porosity = 0.15 m3/m3", True)
    selection = session.core.selection
    assert selection.cells["view_1"] == {3: [5]} and selection.last_pick["view_1"] == {3: [5]}
    assert selection.origin["view_1"] is None and selection.inputs == {}, "the source's selection has its owner"
    assert session.source.selection.kind == "hardware" and session.cleared == [session.source]
    assert session.activated == [("view_1", "/G")]
    assert _lent_calls(session) == ["drop_block_highlight", "unhighlight_extracts", "own_selection",
                                    "publish_cell_counts", "refresh_values"]
    assert session.drawn == ["view_1", "flush"]


def test_a_rectangle_says_how_many_cells_in_how_many_blocks_and_their_range(monkeypatch):
    session = _session(monkeypatch)
    session.view.SMProxy.cells = [(session.composite, [3, 0, 0, 3, 0, 1, 3, 0, 4, 7, 0, 0])]
    _pick(session, (0, 0, 2, 1))
    assert _said(session) == ("Grid G  3 cells  (4 in 2 blocks)  Porosity ∈ [0.1, 0.14] m3/m3", True)
    assert session.core.selection.cells["view_1"] == {3: [0, 1, 4], 7: [0]}


def test_a_display_paraview_maps_nothing_back_on_is_picked_by_rays_and_found_in_the_grid(monkeypatch):
    """The crop C of an isolate: the hardware selection gives nothing, the
    ray through the click meets C's cell 3 first, whose centre is G's cell 5."""
    session = _session(monkeypatch)
    session.scene.isolated = ["/G"]
    _pick(session, (1, 1, 1, 1))
    assert _said(session) == ("Grid G  cell #5  I 2 J 2 K 1  Porosity = 0.15 m3/m3", True)
    assert [(made.kind, made.properties) for made in session.made] == [
        ("IDSelectionSource", {"IDs": [0, 3], "FieldType": "CELL"})]
    assert session.crop_proxy.selection is session.made[0], "C's own cell lit"
    assert session.core.selection.cells["view_1"] == {3: [5]}
    assert session.core.selection.inputs["view_1"] == [session.crop_proxy], "the view's own proxy, let go with it"


def test_the_surface_fallback_samples_a_rectangle_and_keeps_the_cells_seen_first(monkeypatch):
    session = _session(monkeypatch)
    rep, selection, ids = session.unit.surface_fallback(session.view, [0, 0, 2, 1], "view_1")
    # G drawn by the composite is above nothing else: its top cells under the samples
    assert rep is session.composite and ids == [3, 0, 0, 3, 0, 1, 3, 0, 2, 3, 0, 4, 3, 0, 5, 3, 0, 6]
    assert selection.kind == "CompositeDataIDSelectionSource"
    assert session.unit.surface_fallback(session.view, [30, 30, 31, 31], "view_1") == (None, None, [])


# ---- through the volume ---------------------------------------------------------------------

def test_the_frustum_is_built_in_the_data_s_coordinates_and_skips_what_the_view_does_not_draw(monkeypatch):
    session = _session(monkeypatch)
    # the grid H's block is in the composite, not drawn in this view
    session.frustum_holds = lambda frustum, proxy: [3, 0, 0, 3, 0, 1, 9, 0, 4] if proxy is session.source else []
    _pick(session, (0, 0, 2, 1), "frustum")
    frustum = session.made[0]
    assert frustum.kind == "FrustumSelectionSource" and frustum.properties["FieldType"] == "CELL"
    # near and far of the lower left corner, the height drawn twice exaggerated brought back
    assert frustum.properties["Frustum"][:8] == [0.0, 0.0, 500.0, 1.0, 0.0, 0.0, -500.0, 1.0]
    lit = session.made[-1]
    assert (lit.kind, lit.properties["IDs"]) == ("CompositeDataIDSelectionSource", [3, 0, 0, 3, 0, 1])
    assert session.source.selection is lit, "the hidden block's cells are not lit"
    assert _said(session) == ("Grid G  2 cells  Porosity ∈ [0.1, 0.11] m3/m3", True)


def test_a_point_set_is_picked_by_its_points(monkeypatch):
    session = _session(monkeypatch)
    session.frustum_holds = lambda frustum, proxy: (
        ([11, 0, 2, 11, 0, 3, 11, 0, 4] if frustum.properties["FieldType"] == "POINT" else [11, 0, 0])
        if proxy is session.source else None)
    _pick(session, (2, 0, 3, 2), "frustum")
    assert ("set_on", "SRC", [], [11, 0, 2, 11, 0, 3, 11, 0, 4]) in session.calls
    assert session.core.selection.cells["view_1"] == {11: [2, 3, 4]}
    assert session.core.selection.points_of("view_1") == {11}
    assert _said(session) == ("Points P  3 points", True)


# ---- the picked ids as the source's -----------------------------------------------------------

def test_a_pick_on_a_selection_extract_is_the_grid_s_own_cells_and_names_the_extract(monkeypatch):
    session = _session(monkeypatch)
    extract = _Source("EX1", _Composite({1: _cut_leaf([5, 6, 9])}))
    session.core.selection.extracts["view_1"] = [{"id": 4, "ex": extract, "rep_path": "/G", "title": "My block"}]
    session.view.SMProxy.representations.append(_Rep(extract))
    session.view.SMProxy.cells = [(session.view.SMProxy.representations[-1], [1, 0, 0, 1, 0, 2])]
    _pick(session, (0, 0, 2, 1))
    assert session.core.selection.cells["view_1"] == {3: [5, 9]} and session.core.selection.origin["view_1"] == 4
    assert _said(session)[0] == "My block  2 cells  Porosity ∈ [0.15, 0.19] m3/m3"
    assert session.core.selection.inputs["view_1"] == [extract]
    assert {flat: cells.tolist() for flat, cells in session.unit.extract_cells(
        session.core.selection.extracts["view_1"][0]).items()} == {3: [5, 6, 9]}


def test_the_cut_scene_and_a_feature_s_twin_give_the_source_s_cells(monkeypatch):
    session = _session(monkeypatch)
    cut = _Source("CUT", _Composite({30: _cut_leaf([5, 5, 7])}))
    session.scene.tips = {"CUT"}
    session.scene.crop = SimpleNamespace(source_flat=lambda flat, index: 3 if flat == 30 else None)
    # a cell cut in two is picked once
    assert session.unit.ids_to_source("view_1", _Rep(cut), [30, 0, 0, 30, 0, 1, 30, 0, 2]) == ([3, 0, 5, 3, 0, 7], None)
    session.core.ctx.pick_twins.append(lambda view_id, global_id, ids: [3, 0, 8] if global_id == "TWIN" else None)
    assert session.unit.ids_to_source("view_1", _Rep(_Source("TWIN")), [0, 0, 1]) == ([3, 0, 8], None)
    assert session.unit.ids_to_source("view_1", session.composite, [3, 0, 2]) == ([3, 0, 2], None)
    assert session.unit.ids_to_source("view_1", None, [3, 0, 2]) == ([3, 0, 2], None)


# ---- nothing there ----------------------------------------------------------------------------

def test_the_void_a_line_and_a_box_behind_the_eye_are_told_without_a_selection_render(monkeypatch):
    session = _session(monkeypatch)
    nothing_under = session.unit.nothing_under
    assert nothing_under("view_1", session.view, [30, 30, 30, 30]), "a click beside everything"
    assert not nothing_under("view_1", session.view, [1, 1, 1, 1]), "a click on the grid"
    assert nothing_under("view_1", session.view, [20, 20, 40, 40]), "a rectangle off every box"
    assert not nothing_under("view_1", session.view, [10, 10, 40, 40]), "within reach of the well's box"
    session.well.near_line = (0.5, (8.0, 8.0, -5.0), 0)
    assert not nothing_under("view_1", session.view, [30, 30, 30, 30]), "a click passing near a line"
    session.well.near_line = None
    session.well.bounds = (8.0, 8.0, 8.0, 8.0, -20.0, 2000.0)
    assert not nothing_under("view_1", session.view, [20, 20, 40, 40]), "a box behind the eye means nothing"
    session.globes.add("view_1")
    assert not nothing_under("view_1", session.view, [30, 30, 30, 30]), "the Globe goes to the selection"


# ---- the readout ------------------------------------------------------------------------------

def test_the_readout_says_the_value_its_unit_its_category_or_its_nodes(monkeypatch):
    session = _session(monkeypatch)
    text, grid, colour = session.unit.cell_value_text, session.grid, session.scene.block_state["/G"]
    assert text("view_1", "/G", grid, [5]) == "Porosity = 0.15 m3/m3"
    colour.color_array = "NTG"
    grid.cell_arrays["NTG"] = grid.cell_arrays["PORO"]
    assert text("view_1", "/G", grid, [5]) == "Net to gross = 0.15", "a unit of no dimension is not said"
    colour.color_array, colour.categories = "FACIES", [{"code": 2, "label": "Lime"}, {"code": "?"}]
    assert text("view_1", "/G", grid, [5]) == "Facies = Lime (code 2)"
    colour.color_array, colour.categories = "VELOCITY", []
    assert text("view_1", "/G", grid, [5, 6]) == "Velocity = 5 m/s", "a vector by its magnitude"
    session.state.ui_vector_component = {"/G/VELOCITY": 0}
    assert text("view_1", "/G", grid, [5]) == "Velocity = 3 m/s"
    # a property on the nodes: the node nearest the point under the pointer
    colour.color_array = "DEPTH"
    assert text("view_1", "/G", grid, [5], near=(1.1, 1.9, -9.0)) == "Depth = 10 m"
    assert text("view_1", "/G", grid, [5]) == "Depth ∈ [0, 10] m"
    colour.color_array = ""
    assert text("view_1", "/G", grid, [5]) == "" and text("view_1", "/W", grid, [5]) == ""


def test_a_cell_s_ijk_and_a_well_s_title(monkeypatch):
    session = _session(monkeypatch)
    assert session.unit.cell_ijk(session.grid, 23) == (4, 3, 2)
    assert session.unit.cell_ijk(session.crop, 0) is None and session.unit.cell_ijk(None, 0) is None
    assert session.unit.wellbore_title("/W/Trajectory") == "Well A"
    assert session.unit.wellbore_title("/G") == "" and session.unit.wellbore_title("") == ""
