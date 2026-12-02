"""The wells drawn in the 3D views (units/log_tracks) over a fake session: the
hooks the rest of the application calls and the state it follows keep their
names; before a frame a view's logs go to the plugin's filters — the tubes
and the markers to one, the graphs to the other, each graph drawn by an
extract of its own — and leave the composite; the right-click entries draw a
log as a tube or a curve, size the markers and the graphs, write the
markers' names, offered on the rows they act on; "Hide NaN cells" draws a
graph's stretches without a value; the log view's cursor lights the nearest
sample; a pick on a graph is its log's; the cursor reads a graph's value; a
plugin without the filter is said once; a closed view, another assembly,
leave nothing behind.

Every effect on the fake ParaView objects, the scene, the state and the
scheduler is kept, in order, in one journal (`Session.journal`)."""
import itertools
import sys
import types
from types import SimpleNamespace

import numpy as np
import pytest

import fesviz.engine
from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.engine import categorical_palette, diverging_table, log_track, view_resources, wellhead
from fesviz.engine.blockscope.pdc_scene import SENTINEL_NO_BLOCKS
from fesviz.engine.sources import leaf_rep
from fesviz.engine.tree import Tree
from tests.unit.fake_assembly import FakeDataAssembly

_CLOCK = itertools.count(1)
GRAPH_PARTS = ("strip", "curve", "gaps", "rails", "scale")


def _make(core):
    """The unit over `core`, and the module whose names the tests replace
    (`in_drag`, `drag_ratio`)."""
    from fesviz.units import log_tracks
    return log_tracks.LogTracks(core), log_tracks


def _plain(value):
    """`value` as the journal keeps it: a fake object by its name."""
    if isinstance(value, (list, tuple)):
        return tuple(_plain(item) for item in value)
    return getattr(value, "name", value)


# ---- the fake ParaView objects ----------------------------------------------------------

class _Array:
    """A VTK array: its values."""

    def __init__(self, values):
        self.values = list(values)

    def GetValue(self, index):
        return self.values[index]

    def GetTuple1(self, index):
        return self.values[index]

    def GetNumberOfTuples(self):
        return len(self.values)

    def GetNumberOfValues(self):
        return len(self.values)


class _Arrays:
    """A dataset's arrays of one association."""

    def __init__(self, arrays=None):
        self.arrays = dict(arrays or {})

    def GetArray(self, name):
        return self.arrays.get(name)

    GetAbstractArray = GetArray


class _Dataset:
    """A block: its points, arrays and bounds."""

    def __init__(self, name, points=(), point_arrays=None, cell_arrays=None, field_arrays=None,
                 bounds=(0.0, 1.0, 0.0, 1.0, 0.0, 1.0)):
        self.name, self.points, self.bounds = name, [tuple(point) for point in points], tuple(bounds)
        self.point_data, self.cell_data = _Arrays(point_arrays), _Arrays(cell_arrays)
        self.field_data = _Arrays(field_arrays)

    def GetPointData(self):
        return self.point_data

    def GetCellData(self):
        return self.cell_data

    def GetFieldData(self):
        return self.field_data

    def GetNumberOfPoints(self):
        return len(self.points)

    def GetPoint(self, index):
        return self.points[index]

    def FindPoint(self, point):
        return min(range(len(self.points)),
                   key=lambda index: sum((mine - asked) ** 2 for mine, asked in zip(self.points[index], point)))

    def GetBounds(self):
        return self.bounds

    def GetAddressAsString(self, _kind):
        return self.name

    def GetMTime(self):
        return 1


class _Output:
    """A filter's output and its assembly at once: one node, one block, per path."""

    def __init__(self, blocks):
        self.paths, self.blocks, self.mtime = list(blocks), blocks, next(_CLOCK)

    def GetMTime(self):
        return self.mtime

    def GetDataAssembly(self):
        return self

    def SelectNodes(self, paths):
        return [self.paths.index(path) for path in paths if path in self.paths]

    def GetDataSetIndices(self, node):
        return [node]

    def GetNumberOfPartitions(self, index):
        return len(self.blocks[self.paths[index]])

    def GetPartition(self, index, part):
        return self.blocks[self.paths[index]][part]


class _ProxyList:
    """A proxy property holding proxies (BlockLookupTables)."""

    def __init__(self, name, journal):
        self.name, self.journal = name, journal

    def RemoveAllProxies(self):
        self.journal.append((self.name, "RemoveAllProxies"))

    def AddProxy(self, proxy):
        self.journal.append((self.name, "AddProxy", _plain(proxy)))


class _SMProxy:
    """A proxy's server-manager side: its updates and observers."""

    def __init__(self, name, journal):
        self.name, self.journal, self.observers = name, journal, {}

    def UpdateProperty(self, key, _force=1):
        self.journal.append((self.name, "UpdateProperty", key))

    def UpdateVTKObjects(self):
        self.journal.append((self.name, "UpdateVTKObjects"))

    def GetProperty(self, key):
        return _ProxyList(f"{self.name}.{key}", self.journal) if key == "BlockLookupTables" else None

    def GetGlobalIDAsString(self):
        return self.name

    def MarkModified(self, _proxy):
        self.journal.append((self.name, "MarkModified"))

    def AddObserver(self, event, callback):
        tag = len(self.observers) + 1
        self.observers[tag] = (event, callback)
        self.journal.append((self.name, "AddObserver", event))
        return tag

    def RemoveObserver(self, tag):
        self.observers.pop(tag, None)
        self.journal.append((self.name, "RemoveObserver", tag))


class _Proxy:
    """A ParaView proxy: each property set kept in the journal, in order;
    `has`, the properties it has."""

    def __init__(self, name, journal, has=()):
        self.__dict__.update(name=name, journal=journal, has=set(has), SMProxy=_SMProxy(name, journal), output=None)

    def __setattr__(self, key, value):
        self.journal.append((self.name, key, _plain(value)))
        self.__dict__[key] = value

    def GetProperty(self, key):
        return key if key in self.has else None

    def UpdatePipeline(self):
        self.journal.append((self.name, "UpdatePipeline"))

    def GetClientSideObject(self):
        def set_output(data):
            self.journal.append((self.name, "SetOutput", _plain(data)))
            self.__dict__["output"] = data
        return SimpleNamespace(GetOutputDataObject=lambda _port: self.output, SetOutput=set_output)

    def ApplyPreset(self, preset, rescale):
        self.journal.append((self.name, "ApplyPreset", preset, rescale))


REP_PROPERTIES = ("Assembly", "BlockColorArrayNames", "BlockColors", "BlockOpacities", "RenderPointsAsSpheres")


class _WellFilter(_Proxy):
    """The plugin's EnergisticsWellSymbols: on UpdatePipeline it makes a tube
    of each block of `Selectors`, and the parts of the graph of each log of
    `GraphSelectors` — a strip facing the screen for a well of `plumb`."""

    def __init__(self, name, journal, graphs=True, plumb=()):
        super().__init__(name, journal, has={"MarkerScale"} | ({"GraphSelectors"} if graphs else set()))
        self.__dict__["plumb"] = set(plumb)

    def UpdatePipeline(self):
        super().UpdatePipeline()
        drawn = [path for path in self.__dict__.get("Selectors") or () if path != SENTINEL_NO_BLOCKS]
        blocks = {path: [_Dataset(f"tube of {path}")] for path in drawn}
        for path in self.__dict__.get("GraphSelectors") or ():
            if path != SENTINEL_NO_BLOCKS:
                blocks.update({f"{path}/{part}": [_graph_part(path, part, path in self.plumb)] for part in GRAPH_PARTS})
        self.__dict__["output"] = _Output(blocks)


def _graph_part(path, part, plumb):
    """A block of a log's graph as the plugin makes it: the strip's 6 points
    on the hole then 6 on the curve, the second one a station of the
    trajectory (LogSample -1); the scale's two ends."""
    if part == "strip":
        points = [(0.0, 0.0, -1000.0 - 20.0 * step) for step in range(6)] + [
            (5.0, 0.0, -1000.0 - 20.0 * step) for step in range(6)]
        return _Dataset(f"{part} of {path}", points, point_arrays={"LogSample": _Array([0, -1, 1, 2, 3, 4] * 2)},
                        field_arrays={"LogFacesScreen": _Array([1])} if plumb else None)
    if part == "scale":
        return _Dataset(f"{part} of {path}", [(0.0, 0.0, -1000.0), (5.0, 0.0, -1000.0)],
                        point_arrays={"ScaleValue": _Array([0.0, 90.0])})
    return _Dataset(f"{part} of {path}")


class _Lut(_Proxy):
    """A view's colour table of one array."""

    def __init__(self, name, journal):
        super().__init__(name, journal)
        self.__dict__.update(RGBPoints=[0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0.0], UseLogScale=0,
                             NanColor=[1.0, 1.0, 0.0])


class _Camera:
    """A camera looking north, Z up, from 5 km south of the wells."""

    def GetDirectionOfProjection(self):
        return (0.0, 1.0, 0.0)

    def GetViewUp(self):
        return (0.0, 0.0, 1.0)

    def GetPosition(self):
        return (0.0, -5000.0, -1000.0)

    def GetParallelProjection(self):
        return 0

    def GetParallelScale(self):
        return 1.0

    def GetViewAngle(self):
        return 30.0


class _PvView:
    """A render view proxy: its camera, its size, the observers of its
    renders and of its size."""

    def __init__(self, name, journal):
        self.name, self.ViewSize, self.UseInteractiveRenderingForScreenshots = name, [800, 600], 0
        self.camera, self.SMProxy = _Camera(), _SMProxy(f"{name} renders", journal)
        self.size = SimpleNamespace(SMProperty=_SMProxy(f"{name} size", journal))

    def GetActiveCamera(self):
        return self.camera

    def GetProperty(self, key):
        return self.size if key == "ViewSize" else None


class _Pvsimple:
    """paraview.simple as the unit uses it: what it makes and deletes."""

    def __init__(self, journal):
        self.journal = journal

    def _made(self, kind, name, proxy):
        self.journal.append(("pvsimple", kind, name))
        return proxy

    def Text(self, registrationName):
        return self._made("Text", registrationName, _Proxy(registrationName, self.journal))

    def ExtractBlock(self, registrationName, Input):
        return self._made("ExtractBlock", registrationName, _Proxy(registrationName, self.journal))

    def TrivialProducer(self, registrationName):
        return self._made("TrivialProducer", registrationName, _Proxy(registrationName, self.journal))

    def Delete(self, proxy):
        self.journal.append(("pvsimple", "Delete", _plain(proxy)))


# ---- the session ---------------------------------------------------------------------

class _State:
    """A trame state: names read and written at once, as attributes or as
    items, each write kept in the journal; `change` keeps who watches which
    keys."""

    def __init__(self, journal, **values):
        self.__dict__.update(values=dict(values), journal=journal, watchers=[])

    def __getattr__(self, key):
        try:
            return self.__dict__["values"][key]
        except KeyError:
            raise AttributeError(key) from None

    def __setattr__(self, key, value):
        self.journal.append(("state", key, _plain(value) if not isinstance(value, dict) else dict(value)))
        self.values[key] = value

    __setitem__ = __setattr__

    def __getitem__(self, key):
        return self.values.get(key)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function))
            return function
        return bind


class _Scene:
    """A 3D view's composite: the blocks it shows, each one's paint, its
    tables, its bars, the blocks it gave up."""

    def __init__(self, journal, shown, entries):
        self.journal, self.shown, self.block_state = journal, list(shown), dict(entries)
        self.isolated, self.luts, self.bars = set(), {}, {}
        self.vdomain = self.domain_of = self.main_rep = self.epsg = self.bar_target = None

    def shown_selectors(self):
        return list(self.shown)

    def scoped_lut(self, array):
        if array not in self.luts:
            self.journal.append(("scene", "lut", array))
            self.luts[array] = _Lut(f"lut of {array}", self.journal)
        return self.luts[array]

    def stepped_table(self, array, _lut):
        self.journal.append(("scene", "stepped", array))
        return self.scoped_lut(f"{array} by steps")

    def reconcile(self):
        self.journal.append(("scene", "reconcile", tuple(sorted(self.isolated))))

    def bar_visible(self, array):
        return self.bars.get(array, True)

    def set_bar_visible(self, array, on):
        self.journal.append(("scene", "bar", array, on))
        self.bars[array] = on

    def set_bar_target(self, array):
        self.journal.append(("scene", "bar target", array))
        self.bar_target = array


class _Scheduler:
    """The render scheduler: its flush listeners run on the views marked."""

    def __init__(self, journal, view_ids):
        self.journal, self.view_ids, self.listeners, self.dirty = journal, view_ids, [], set()

    def add_flush_listener(self, listener):
        self.listeners.append(listener)

    def mark_dirty(self, view_id):
        self.journal.append(("scheduler", "mark_dirty", view_id))
        self.dirty.add(str(view_id))

    def mark_all_dirty(self):
        self.journal.append(("scheduler", "mark_all_dirty"))
        self.dirty.update(self.view_ids())

    def flush(self):
        self.journal.append(("scheduler", "flush"))
        dirty, self.dirty = sorted(self.dirty), set()
        if dirty:
            for listener in self.listeners:
                listener(dirty)


class _Index:
    """The assembly index: a node's blocks and flat indices."""

    def __init__(self, datasets, flats):
        self.by_path, self.flats = datasets, flats

    def datasets(self, path):
        return [(dataset, flat) for flat, dataset in enumerate(self.by_path.get(path, ()))]

    def flat_indices(self, path):
        return list(self.flats.get(path, ()))


class _Head:
    """A wellhead's flag in a view: the sizes it was given."""

    def __init__(self, view_id, node_id):
        self.view_id, self.node_id, self.node_position, self.sizes = view_id, node_id, (0.0, 0.0, 0.0), []

    def set_size(self, size, ratio):
        self.sizes.append((size, ratio))


def _tree():
    """A wellbore W1 — its trajectory, its frame LOG of the logs GR, RHOB and
    FACIES (codes), its marker set Tops of the markers Top A and Top B — and
    a grid G of a property PORO: the tree and {name: path}."""
    assembly = FakeDataAssembly()
    add = assembly.add_node_with_attrs
    paths = {}

    def node(name, parent, kind, **attrs):
        node_id = add(f"_{name.replace(' ', '')}", parent, title=name, type=kind, **attrs)
        paths[name] = assembly.GetNodePath(node_id)
        return node_id

    well = node("W1", 0, "Wellbore")
    node("W1 trajectory", well, "Trajectory")
    frame = node("LOG", well, "Frame")
    node("GR", frame, "ContinuousProperty", propertyKind="gamma ray", uom="gAPI")
    node("RHOB", frame, "ContinuousProperty", propertyKind="density", uom="g/cm3")
    node("FACIES", frame, "DiscreteProperty", propertyKind="facies")
    tops = node("Tops", well, "MarkerFrame")
    node("Top A", tops, "WellboreMarker")
    node("Top B", tops, "WellboreMarker")
    grid = node("G", 0, "IjkGrid")
    node("PORO", grid, "ContinuousProperty")
    return Tree(assembly), paths


#: each log's samples as engine/log_track.rings reads them: (hole, values, without a value)
RINGS = {"GR": [50.0, 60.0, np.nan, 80.0, 90.0], "RHOB": [2.1, 2.2, 2.3, 2.4, 2.5], "FACIES": [1.0, 2.0, 2.0, 3.0, 1.0]}


def _rings(_dataset, array):
    values = np.array(RINGS[array]) if array in RINGS else None
    if values is None:
        return None
    hole = np.array([[0.0, 0.0, -1000.0 - 25.0 * step] for step in range(len(values))])
    return hole, values, np.isnan(values)


def _samples(_dataset, array):
    values = np.array(RINGS[array])
    return None, values, 1000.0 + 25.0 * np.arange(len(values))


class Session(SimpleNamespace):
    """The unit over a fake session: `core`, the tree's `paths`, the
    `journal`, the view `view_1` (`pv_view`, `scene`), the unit's module."""

    def frame(self, *view_ids):
        """A frame of the views (the scheduler's flush)."""
        for view_id in view_ids or ("view_1",):
            self.core.scheduler.mark_dirty(view_id)
        self.core.scheduler.flush()

    def watcher(self):
        """What the state calls when what is read or chosen moves."""
        return self.core.state.watchers[0][1]

    def said(self, start=0):
        """The journal's entries from `start` on."""
        return self.journal[start:]


def _install(monkeypatch, journal, graphs=True, plumb=(), with_filter=True):
    """The fake plugin filter, representations, VTK reads and paraview.simple."""
    # the unit's modules' own name for paraview.simple: patching the shared
    # stub instead would delete its names at the undo (pytest 9 on a MagicMock)
    from fesviz.units.log_tracks import filters, graphs, overlays
    fake = _Pvsimple(journal)
    for module in (filters, graphs, overlays):
        monkeypatch.setattr(module, "pvsimple", fake)

    def make_filter(proxy_class, registration_name, inputs):
        journal.append(("plugin", proxy_class, registration_name, _plain(inputs["Input"])))
        return _WellFilter(registration_name, journal, graphs=graphs, plumb=plumb) if with_filter else None

    representation = types.ModuleType("fesviz.engine.sources.representation")
    representation._create_plugin_filter_proxy = make_filter
    monkeypatch.setitem(sys.modules, representation.__name__, representation)
    monkeypatch.setattr(leaf_rep, "show_composite",
                        lambda proxy, view: _Proxy(f"rep of {proxy.name}", journal, has=REP_PROPERTIES))

    def geometry(lit, strips, tubes, z_scale):
        count = sum(len(samples) for samples in lit.values())
        data = SimpleNamespace(name=f"lit {sorted(lit.items())}",
                               GetPoints=lambda: SimpleNamespace(GetNumberOfPoints=lambda: count))
        return data, {"lines": sum(1 for path in lit if strips.get(path) is not None),
                      "rings": sum(1 for path in lit if path in tubes)}

    lit_module = types.ModuleType("fesviz.engine.log_lit")
    lit_module.geometry = geometry
    monkeypatch.setitem(sys.modules, lit_module.__name__, lit_module)
    monkeypatch.setattr(fesviz.engine, "log_lit", lit_module, raising=False)
    numpy_support = types.ModuleType("vtkmodules.util.numpy_support")
    numpy_support.vtk_to_numpy = lambda array: np.asarray(array.values)
    for name, module in (("vtkmodules", types.ModuleType("vtkmodules")),
                         ("vtkmodules.util", types.ModuleType("vtkmodules.util")),
                         ("vtkmodules.util.numpy_support", numpy_support)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(log_track, "rings", _rings)
    monkeypatch.setattr(log_track, "samples", _samples)
    monkeypatch.setattr(log_track, "real_point", lambda dataset, point_id: point_id)
    for name, function in (("is_indexed", lambda lut: False), ("annotations_of", lambda lut: {}),
                           ("code_colours", lambda lut: [])):
        monkeypatch.setattr(categorical_palette, name, function)
    for name in ("apply", "set_code_colours", "set_indexed"):
        monkeypatch.setattr(categorical_palette, name,
                            lambda lut, value, name=name: journal.append(("palette", name, _plain(lut), _plain(value))))

    def paint(lut, low, high):
        lut.RGBPoints = [low, 0.23, 0.30, 0.75, high, 0.71, 0.02, 0.15]
        return lut.RGBPoints, []

    monkeypatch.setattr(diverging_table, "paint", paint)


def _session(monkeypatch, make=None, graphs=True, plumb=(), with_filter=True, log_views=(), **state):
    """The unit over the view `view_1`, whose composite shows the logs GR
    and RHOB and the marker set Tops (`state` adds to the session's state).
    `make(core)` makes the unit (`_make` by default)."""
    journal = []
    _install(monkeypatch, journal, graphs=graphs, plumb=plumb, with_filter=with_filter)
    monkeypatch.setattr(wellhead, "PICTOGRAM", wellhead.PICTOGRAM)
    tree, paths = _tree()
    entries = {paths["GR"]: SimpleNamespace(color_array="GR", assoc="POINTS", categories=None, solid_rgb=None,
                                            drawn_opacity=lambda: 1.0),
               paths["RHOB"]: SimpleNamespace(color_array="RHOB", assoc="POINTS", categories=None, solid_rgb=None,
                                              drawn_opacity=lambda: 1.0),
               paths["Tops"]: SimpleNamespace(color_array=None, assoc="CELLS", categories=None,
                                              solid_rgb=(0.2, 0.2, 0.2), drawn_opacity=lambda: 1.0)}
    scene = _Scene(journal, [paths["GR"], paths["RHOB"], paths["Tops"]], entries)
    blocks = {paths[name]: [_Dataset(f"block of {name}", bounds=(0.0, 10.0, 0.0, 10.0, -1100.0, -1000.0))]
              for name in ("GR", "RHOB", "FACIES", "W1")}
    for code, name in enumerate(("Top A", "Top B")):
        blocks[paths[name]] = [_Dataset(f"block of {name}", cell_arrays={"MarkerNameId": _Array([code])},
                                        field_arrays={"MarkerNames": _Array(["Top A", "Top B"])},
                                        bounds=(0.0, 0.0, 0.0, 0.0, -1040.0 - code, -1040.0 - code))]
    index = _Index(blocks, {paths["GR"]: [12], paths["RHOB"]: [13]})
    pv_view = _PvView("view_1", journal)
    views = SimpleNamespace(get_pv_view={"view_1": pv_view}.get, view_ids=lambda: ["view_1"],
                            panel_ids_of_kind=lambda kind: list(log_views) if kind == "welllog" else [])
    clones = {"view_1": SimpleNamespace(clone=SimpleNamespace(name="clone of view_1"))}
    monkeypatch.setattr(view_resources, "current", lambda: SimpleNamespace(get=clones.get))
    ctx = SimpleNamespace(blockscope_scenes={"view_1": scene}, assembly_index=index, colormap_presets={},
                          colormap_restored={}, colormap_push=lambda view_id: journal.append(("colormap_push", view_id)),
                          log_samples_lit={})
    heads = [_Head("view_1", tree.find_node_id(paths["W1"]))]
    core = SimpleNamespace(state=_State(journal, ui_loaded_array_paths=[paths["GR"], paths["RHOB"], paths["PORO"]],
                                        ui_loaded_rep_paths=[paths["Tops"], paths["G"]], **state),
                           controller=SimpleNamespace(set=lambda name: lambda function: function), ctx=ctx, tree=tree,
                           scheduler=_Scheduler(journal, views.view_ids), lifecycle=Lifecycle(),
                           multi_view=lambda: views, selector=SimpleNamespace(wellheads=lambda: heads))
    unit, module = (make or _make)(core)
    monkeypatch.setattr(module, "in_drag", lambda view: False)
    monkeypatch.setattr(module, "drag_ratio", lambda view: 1.0)
    return Session(core=core, paths=paths, journal=journal, pv_view=pv_view, scene=scene, heads=heads, unit=unit,
                   module=module)


def _named(journal, proxy):
    """{property: its last value} set on the fake `proxy`, by its name."""
    return {entry[1]: entry[2] for entry in journal if entry[0] == proxy and len(entry) == 3}


# ---- the names ---------------------------------------------------------------------

def test_the_hooks_and_the_state_followed_keep_their_names(monkeypatch):
    session = _session(monkeypatch)
    ctx = session.core.ctx
    assert session.core.state.watchers[0][0] == ("ui_loaded_array_paths", "ui_loaded_rep_paths", "ui_log_modes",
                                                 "ui_marker_labels")
    assert [event for event in EVENTS if session.core.lifecycle.subscribers(event)] == ["view_closed", "new_data"]
    assert len(session.core.scheduler.listeners) == 1
    assert sorted(ctx.context_actions_extra) == sorted([
        "log-as-graph", "log-as-curve", "log-as-tube", "markers-larger", "markers-smaller", "graphs-larger",
        "graphs-smaller", "marker-name-on", "marker-name-off", "marker-names-on", "marker-names-off"])
    for hooks in (ctx.welllog_listeners, ctx.view_menu_extras, ctx.pick_twins, ctx.block_stand_ins, ctx.cursor_probes):
        assert len(hooks) == 1
    assert len(ctx.log_nan) == 3 and callable(ctx.welllog_cursor_lit) and callable(ctx.log_graph_parts)
    assert wellhead.PICTOGRAM[0].endswith("wellhead.ttf") and wellhead.PICTOGRAM[1:] == ("", 20)


def test_the_unit_s_tables_and_its_keys_first_values(monkeypatch):
    session = _session(monkeypatch)
    assert session.unit.controllers == ()
    assert session.core.state.ui_tree_extra_actions == [] and session.core.state.ui_tree_extra_chips == {}
    assert session.core.lifecycle.subscribers("view_closed") == ["_forget_view"]
    assert session.core.lifecycle.subscribers("new_data") == ["_forget_data"]


# ---- a frame -------------------------------------------------------------------------

def test_a_frame_draws_the_tubes_and_markers_by_one_filter_and_the_graphs_by_the_other(monkeypatch):
    session = _session(monkeypatch, ui_log_modes={})
    paths = session.paths
    session.core.state.ui_log_modes = {paths["RHOB"]: "tube"}
    session.frame()
    journal = session.journal
    assert ("plugin", "EnergisticsWellSymbols", "fesppWellSymbols_view_1", "clone of view_1") in journal
    symbols = _named(journal, "fesppWellSymbols_view_1")
    assert symbols["Selectors"] == tuple(sorted([paths["RHOB"], paths["Tops"]]))
    assert symbols["MarkerScale"] == 2.5 and symbols["VerticalExaggeration"] == 1.0
    graphs = _named(journal, "fesppWellGraphs_view_1")
    assert graphs["GraphSelectors"] == (paths["GR"],) and graphs["CodeSelectors"] == (SENTINEL_NO_BLOCKS,)
    assert graphs["GraphExtents"] == (paths["GR"], "90.0") and graphs["ScreenRight"] == (1.0, 0.0, 0.0)
    # each graph drawn by an extract of its own: its strip, its curve, its rails and its scale
    extract = _named(journal, "rep of fesppLogGraphs_view_1_0")
    assert extract["BlockSelectors"] == tuple(f"{paths['GR']}/{part}" for part in ("strip", "curve", "rails", "scale"))
    assert extract["ColorArrayName"] == ("POINTS", "GR") and extract["LineWidth"] == 2.0
    # the markers painted by their name: the representation's table is theirs
    assert _named(journal, "rep of fesppWellSymbols_view_1")["ColorArrayName"] == ("CELLS", "MarkerNameId")
    # what is drawn here leaves the composite
    assert session.scene.isolated == {paths["GR"], paths["RHOB"], paths["Tops"]}
    state = session.core.state
    assert state.ui_log_width > 0 and state.ui_tree_extra_chips[paths["GR"]] == "#d82020"
    assert set(state.ui_tree_extra_chips) == {paths["GR"], paths["Top A"], paths["Top B"]}
    # the GR log's table on the diverging map over its true range, said to the Colormap card
    assert ("lut of GR", "ApplyPreset", "Cool to Warm", True) in journal
    assert session.core.ctx.colormap_presets == {("view_1", "GR"): "Cool to Warm"}
    # the scale's labels, the wellhead sized for how large the view draws its well
    assert ("fesppLogScale_view_1_1_1", "Text", "90 gAPI") in journal
    assert session.heads[0].sizes == [(8, 1.0)]
    assert [entry[2] for entry in journal if entry[1] == "AddObserver"] == ["StartEvent", "ModifiedEvent"]


def test_the_next_frame_tells_the_filters_nothing_they_were_told(monkeypatch):
    session = _session(monkeypatch)
    session.frame()
    start = len(session.journal)
    session.frame()
    told = [entry for entry in session.said(start) if entry[0] in ("fesppWellSymbols_view_1", "fesppWellGraphs_view_1")]
    assert told == []
    assert not [entry for entry in session.said(start) if entry[:2] == ("pvsimple", "ExtractBlock")]


def test_a_plugin_without_the_filter_leaves_the_logs_in_the_composite_said_once(monkeypatch, capsys):
    session = _session(monkeypatch, with_filter=False)
    session.frame()
    session.frame()
    assert session.scene.isolated == set()
    assert capsys.readouterr().out.count("the plugin has no EnergisticsWellSymbols filter") == 1


def test_a_globe_view_draws_none_of_it(monkeypatch):
    session = _session(monkeypatch)
    session.scene.epsg = 4326
    session.frame()
    assert session.scene.isolated == set() and not [entry for entry in session.journal if entry[0] == "plugin"]


# ---- the right-click menus -----------------------------------------------------------

def test_a_log_drawn_as_a_tube_from_a_menu_is_the_session_s_choice(monkeypatch):
    session = _session(monkeypatch)
    paths, state, actions = session.paths, session.core.state, session.core.ctx.context_actions_extra
    actions["log-as-tube"](paths["GR"], "view_1")
    assert state.ui_log_modes == {paths["GR"]: "tube"}
    assert _named(session.journal, "fesppWellSymbols_view_1")["Selectors"] == tuple(sorted([paths["GR"],
                                                                                            paths["Tops"]]))
    start = len(session.journal)
    actions["log-as-tube"](paths["GR"])
    actions["log-as-curve"](paths["PORO"])
    assert session.said(start) == [], "the same choice again, or a grid's property: nothing"
    actions["log-as-curve"](paths["GR"])
    # RHOB's graph was the view's first; GR's curve is drawn by an extract of its own, its strip hidden
    extract = _named(session.journal, "rep of fesppLogGraphs_view_1_1")
    assert extract["BlockSelectors"] == tuple(f"{paths['GR']}/{part}" for part in ("curve", "rails", "scale"))
    assert extract["LineWidth"] == 3.0
    # a property whose logs are all curves has no colour bar
    assert ("scene", "bar", "GR", False) in session.journal


def test_the_markers_and_the_graphs_are_sized_within_bounds(monkeypatch):
    session = _session(monkeypatch)
    state, actions = session.core.state, session.core.ctx.context_actions_extra
    actions["graphs-larger"]()
    assert getattr(state, "ui_log_width", None) is None, "no width before a graph is drawn"
    actions["markers-larger"]()
    assert state.ui_marker_scale == 5.0 and state.ui_log_width > 0
    width = state.ui_log_width
    actions["graphs-larger"]()
    assert state.ui_log_width == width * 1.5
    for _step in range(6):
        actions["markers-smaller"]()
    assert state.ui_marker_scale == 0.5
    assert _named(session.journal, "fesppWellSymbols_view_1")["MarkerScale"] == 0.5


def test_marker_names_are_written_for_a_set_and_taken_off_one_by_one(monkeypatch):
    session = _session(monkeypatch)
    paths, state, actions = session.paths, session.core.state, session.core.ctx.context_actions_extra
    actions["marker-names-on"](paths["Tops"])
    assert state.ui_marker_labels == [paths["Top A"], paths["Top B"]]
    assert ("fesppMarkerName_view_1_0", "Text", "Top A") in session.journal
    assert _named(session.journal, "rep of fesppMarkerName_view_1_0")["BillboardPosition"] == (0.0, 0.0, -1040.0)
    actions["marker-name-off"](paths["Top A"], "view_1")
    assert state.ui_marker_labels == [paths["Top B"]]
    assert ("pvsimple", "Delete", "fesppMarkerName_view_1_0") in session.journal


def test_the_trees_menu_offers_each_entry_on_the_rows_it_acts_on(monkeypatch):
    session = _session(monkeypatch)
    paths, state = session.paths, session.core.state
    state.ui_marker_labels = [paths["Top A"]]
    session.watcher()()
    entries = {entry["key"]: entry for entry in state.ui_tree_extra_actions}
    assert [entry["key"] for entry in state.ui_tree_extra_actions] == [
        "log-as-graph", "log-as-curve", "log-as-tube", "graphs-larger", "graphs-smaller", "markers-larger",
        "markers-smaller", "marker-name-on", "marker-name-off", "marker-names-on", "marker-names-off"]
    assert entries["log-as-graph"]["rows"] == [] and entries["log-as-tube"]["rows"] == [paths["GR"], paths["RHOB"]]
    assert entries["markers-larger"]["when"] == "loaded" and "rows" not in entries["markers-larger"]
    assert entries["marker-name-on"]["rows"] == [paths["Top B"]] and entries["marker-name-off"]["rows"] == [paths["Top A"]]
    assert entries["marker-names-on"]["rows"] == [paths["Tops"]] == entries["marker-names-off"]["rows"]
    assert state.ui_tree_extra_chips == {}


def test_the_3d_view_s_menu_offers_the_other_ways_and_the_sizes(monkeypatch):
    session = _session(monkeypatch)
    paths, menu = session.paths, session.core.ctx.view_menu_extras[0]
    assert [key for key, _label in menu("view_1", paths["GR"])] == ["log-as-curve", "log-as-tube", "graphs-larger",
                                                                     "graphs-smaller"]
    session.core.ctx.context_actions_extra["log-as-tube"](paths["GR"])
    assert menu("view_1", paths["GR"]) == [("log-as-graph", "Show as filled graph"), ("log-as-curve", "Show as curve")]
    assert menu("view_1", paths["Top A"]) == [("markers-larger", "Larger markers"), ("markers-smaller", "Smaller markers"),
                                              ("marker-name-on", "Show name")]
    assert [key for key, _label in menu("view_1", paths["Tops"])][2:] == ["marker-names-on"]
    assert menu("view_1", paths["PORO"]) == [] and menu("view_1", "") == []


# ---- "Hide NaN cells", the cursor, a pick ----------------------------------------------

def test_hide_nan_cells_draws_a_graph_s_stretches_without_a_value(monkeypatch):
    session = _session(monkeypatch)
    drawn, hidden, hide = session.core.ctx.log_nan
    assert not drawn("view_1", "GR")
    session.frame()
    assert drawn("view_1", "GR") and hidden("view_1", "GR")
    start = len(session.journal)
    hide("view_1", "GR", False)
    assert not hidden("view_1", "GR")
    assert ("scheduler", "mark_dirty", "view_1") in session.said(start)
    gaps = f"{session.paths['GR']}/gaps"
    assert gaps in _named(session.journal, "rep of fesppLogGraphs_view_1_0")["BlockSelectors"]
    start = len(session.journal)
    hide("view_1", "GR", False)
    assert session.said(start) == []


def test_the_log_view_s_cursor_lights_the_nearest_sample_in_every_view(monkeypatch):
    session = _session(monkeypatch)
    session.frame()
    lit = session.core.ctx.welllog_cursor_lit
    lit("W1", ["GR"], 1049.0)
    assert session.core.ctx.log_cursor_lit == {"view_1": {session.paths["GR"]: [2]}}
    assert ("pvsimple", "TrivialProducer", "fesppLogCursor_view_1") in session.journal
    start = len(session.journal)
    lit("W1", ["GR"], 1051.0)
    assert session.said(start) == [], "the same sample: nothing drawn again"
    lit("W2", ["GR"], 1049.0)
    assert session.core.ctx.log_cursor_lit == {}
    assert _named(session.journal, "rep of fesppLogCursor_view_1")["Visibility"] == 0


def test_the_cursor_reads_a_graph_s_value_and_a_pick_is_its_log_s(monkeypatch):
    session = _session(monkeypatch)
    session.frame()
    targets, line = session.core.ctx.cursor_probes[0]
    strips = {dataset.name: dataset for dataset, title in targets("view_1") if title == "log track"}
    assert sorted(strips) == [f"strip of {session.paths['GR']}", f"strip of {session.paths['RHOB']}"]
    strip = strips[f"strip of {session.paths['GR']}"]
    assert line("view_1", strip.GetPoint(5), {"title": "log track", "ds": strip}) == "wellbore W1  ·  GR   90"
    assert line("view_1", strip.GetPoint(3), {"title": "log track", "ds": strip}) == "wellbore W1  ·  GR   no value"
    assert line("view_1", (0.0, 0.0, 0.0), {"title": "another"}) == ""
    as_source = session.core.ctx.pick_twins[0]
    assert as_source("view_1", "fesppLogGraphs_view_1_0", [3, 1, 40]) == [12, 1, 0]
    assert as_source("view_1", "someone else's", [3, 1, 40]) is None
    assert [block.name for block in session.core.ctx.block_stand_ins[0]("view_1", session.paths["Tops"])] == [
        f"tube of {session.paths['Tops']}"]


def test_the_log_view_s_colours_reach_the_curves_and_the_chips(monkeypatch):
    payload = {"wells": [{"tracks": [{"curves": [{"name": "GR", "color": "#123456ff"}]}]}],
               "markers": [{"name": "Top B", "color": "#abcdefff"}]}
    session = _session(monkeypatch, log_views=("welllog_1",), welllog_data__welllog_1=payload)
    session.frame()
    state = session.core.state
    assert state.ui_tree_extra_chips[session.paths["GR"]] == "#123456"
    assert state.ui_tree_extra_chips[session.paths["Top B"]] == "#abcdef"
    quads = _named(session.journal, "rep of fesppLogGraphs_view_1_0")["BlockColors"]
    assert quads[:4] == (f"{session.paths['GR']}/curve", str(0x12 / 255.0), str(0x34 / 255.0), str(0x56 / 255.0))
    start = len(session.journal)
    session.core.ctx.welllog_listeners[0]("welllog_1", payload)
    assert session.said(start)[:2] == [("scheduler", "mark_all_dirty"), ("scheduler", "flush")]


# ---- a closed view, another assembly -------------------------------------------------------

def test_a_closed_view_leaves_nothing_behind(monkeypatch):
    session = _session(monkeypatch)
    session.frame()
    start = len(session.journal)
    session.core.lifecycle.emit("view_closed", vid="view_1")
    deleted = {entry[2] for entry in session.said(start) if entry[:2] == ("pvsimple", "Delete")}
    assert {"rep of fesppLogGraphs_view_1_0", "fesppLogGraphs_view_1_0", "rep of fesppWellSymbols_view_1",
            "fesppWellSymbols_view_1", "fesppWellGraphs_view_1", "fesppLogScale_view_1_0_0"} <= deleted
    assert [entry[1] for entry in session.said(start) if len(entry) > 1 and entry[1] == "RemoveObserver"] == [
        "RemoveObserver", "RemoveObserver"]
    session.frame()
    assert ("plugin", "EnergisticsWellSymbols", "fesppWellSymbols_view_1", "clone of view_1") in session.said(start)


def test_another_assembly_blanks_the_filters_until_the_next_frame(monkeypatch):
    session = _session(monkeypatch)
    session.frame()
    start = len(session.journal)
    session.core.lifecycle.emit("new_data")
    said = session.said(start)
    assert ("fesppWellSymbols_view_1", "Selectors", (SENTINEL_NO_BLOCKS,)) in said
    assert ("fesppWellGraphs_view_1", "GraphSelectors", (SENTINEL_NO_BLOCKS,)) in said
    assert ("rep of fesppWellSymbols_view_1", "Visibility", 0) in said
    assert ("pvsimple", "Delete", "fesppLogGraphs_view_1_0") in said
    assert said[-1] == ("scheduler", "mark_all_dirty")
    session.frame()
    assert _named(session.journal, "fesppWellGraphs_view_1")["GraphSelectors"] == (session.paths["GR"],
                                                                                   session.paths["RHOB"])


@pytest.mark.parametrize("plumb", [False, True])
def test_a_plumb_well_s_graph_faces_the_camera_and_follows_it(monkeypatch, plumb):
    paths = _tree()[1]
    session = _session(monkeypatch, plumb=(paths["GR"],) if plumb else ())
    session.frame()
    start = len(session.journal)
    session.pv_view.camera.GetDirectionOfProjection = lambda: (1.0, 0.0, 0.0)
    event, turn = session.pv_view.SMProxy.observers[1]
    turn(None, event)
    laid = [entry for entry in session.said(start) if entry[:2] == ("fesppWellGraphs_view_1", "ScreenRight")]
    assert laid == ([("fesppWellGraphs_view_1", "ScreenRight", (0.0, -1.0, 0.0))] if plumb else [])
