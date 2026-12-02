"""The Colormap card's server side (units/colormap) over a fake session: what
the card, the session and the assistant call keep their names; the card
shows the table of the active property — its range and the data's, its
graph's bands, its out-of-range and NaN colours, its codes, its component —
and falls back on the table holding the view's bar; a range is pinned and
carries the opacity curve; the scales and the presets; the out-of-range
opacities; the NaN opacity checking "Hide NaN cells" and the hand on that
box; a vector component chosen for every view; the graph's edits back on
the table, its own echo doing nothing; the session's tables saved and
written back with the unit's memories; a closed view forgets them."""
import copy
from types import SimpleNamespace

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.views import per_view_state
from fesviz.engine import source_resolver
from fesviz.engine import stats_dispatch
from fesviz.engine.tree import Tree
from fesviz.units import colormap
from fesviz.units.colormap import Colormap
from tests.unit.fake_assembly import FakeDataAssembly

# the arrays of the session: their association, their range per component
# (-1 the magnitude) and their number of components
ARRAYS = {"PORO": ("CELLS", {-1: (0.05, 0.35)}, 1),
          "FACIES": ("CELLS", {-1: (1.0, 4.0)}, 1),
          "VELOCITY": ("CELLS", {-1: (0.0, 10.0), 0: (-3.0, 3.0), 1: (-2.0, 8.0), 2: (1.0, 2.0)}, 3),
          "SOIL": ("CELLS", {-1: (0.0, 1.0)}, 1),
          "GR": ("POINTS", {-1: (20.0, 150.0)}, 1)}
VIEWS = ("view_1", "view_2", "globe_1")


class Journal(list):
    """What the session saw happen, in order."""

    def note(self, *entry):
        self.append(entry)


class _Property:
    """A proxy's property as the server manager gives it (vtkSMProperty)."""

    def __init__(self, proxy, name):
        self.proxy, self.name = proxy, name

    def _elements(self):
        value = self.proxy._values[self.name]
        return list(value) if isinstance(value, list) else [value]

    def _put(self, elements):
        scalar = not isinstance(self.proxy._values[self.name], list)
        self.proxy._store(self.name, (elements[0] if elements else None) if scalar else elements)

    def GetNumberOfElements(self):
        return len(self._elements())

    def GetElement(self, index):
        return self._elements()[index]

    def SetNumberOfElements(self, count):
        self._put((self._elements() + [0] * count)[:count])

    def SetElement(self, index, value):
        elements = self._elements()
        elements[index] = value
        self._put(elements)


class Proxy:
    """A ParaView proxy: its properties read and written as attributes or
    through SMProxy, every write noted in the journal under the proxy's
    label."""

    def __init__(self, journal, label, **values):
        object.__setattr__(self, "_values", values)
        object.__setattr__(self, "_journal", journal)
        object.__setattr__(self, "_label", label)
        object.__setattr__(self, "SMProxy", SimpleNamespace(
            GetProperty=lambda name: _Property(self, name) if name in self._values else None,
            UpdateVTKObjects=lambda: journal.note(label, "UpdateVTKObjects")))

    def __getattr__(self, name):
        try:
            value = self._values[name]
        except KeyError:
            raise AttributeError(name) from None
        return list(value) if isinstance(value, list) else value

    def __setattr__(self, name, value):
        self._store(name, value)

    def _store(self, name, value):
        value = list(value) if isinstance(value, (list, tuple)) else value
        self._values[name] = value
        self._journal.note(self._label, "set", name, copy.deepcopy(value))

    def UpdateVTKObjects(self):
        self._journal.note(self._label, "UpdateVTKObjects")


class Lut(Proxy):
    """A colour transfer function: three colour nodes, blue to red, over
    [low, high]."""

    def __init__(self, journal, label, low=0.0, high=1.0):
        super().__init__(
            journal, label, RGBPoints=[low, 0.0, 0.0, 1.0, (low + high) / 2, 1.0, 1.0, 1.0, high, 1.0, 0.0, 0.0],
            ColorSpace="Diverging", UseLogScale=0, AutomaticRescaleRangeMode="Grow and update on 'Apply'",
            UseBelowRangeColor=0, BelowRangeColor=[0.0, 0.0, 0.0], UseAboveRangeColor=0,
            AboveRangeColor=[1.0, 1.0, 1.0], NanColor=[1.0, 1.0, 0.0], NanOpacity=1.0, EnableOpacityMapping=0,
            VectorMode="Magnitude", VectorComponent=0, IndexedLookup=0, Annotations=[], IndexedColors=[],
            IndexedOpacities=[])

    def RescaleTransferFunction(self, low, high):
        self._journal.note(self._label, "RescaleTransferFunction", low, high)
        points = self._values["RGBPoints"]
        old_low, old_high = points[0], points[-4]
        span = (old_high - old_low) or 1.0
        for at in range(0, len(points), 4):
            points[at] = low + (points[at] - old_low) / span * (high - low)

    def ApplyPreset(self, name, rescale):
        self._journal.note(self._label, "ApplyPreset", name, rescale)
        self._values["RGBPoints"] = [0.0, 0.2, 0.0, 0.3, 0.5, 0.1, 0.6, 0.5, 1.0, 0.9, 0.9, 0.1]

    def MapControlPointsToLogSpace(self):
        self._journal.note(self._label, "MapControlPointsToLogSpace")

    def MapControlPointsToLinearSpace(self):
        self._journal.note(self._label, "MapControlPointsToLinearSpace")

    def GetGlobalIDAsString(self):
        return self._label

    def GetClientSideObject(self):
        return SimpleNamespace(GetColor=self._color_at)

    def _color_at(self, position, rgb):
        """The colour at `position`, linear between the nodes, clamped."""
        points = self._values["RGBPoints"]
        nodes = [(points[at], points[at + 1:at + 4]) for at in range(0, len(points), 4)]
        if position <= nodes[0][0]:
            rgb[:] = nodes[0][1]
            return
        for (left, left_rgb), (right, right_rgb) in zip(nodes, nodes[1:]):
            if position <= right:
                share = (position - left) / ((right - left) or 1.0)
                rgb[:] = [one + (other - one) * share for one, other in zip(left_rgb, right_rgb)]
                return
        rgb[:] = nodes[-1][1]


def painted_by_code(lut, codes):
    """`lut` made a table painting by code: {code: label}, grey, opaque."""
    lut.IndexedLookup = 1
    lut.Annotations = [item for code, label in codes.items() for item in (str(code), label)]
    lut.IndexedColors = [0.5] * (3 * len(codes))
    lut.IndexedOpacities = [1.0] * len(codes)


def opacity_function(journal, label, low=0.0, high=1.0):
    """An opacity function, opaque over [low, high]."""
    return Proxy(journal, label, Points=[low, 1.0, 0.5, 0.0, high, 1.0, 0.5, 0.0])


class Scene:
    """A 3D view's composite as the cards read it: the array painting each
    block, its one bar, the tables listed in its Legends card."""

    def __init__(self, journal, view_id, painted, bar=None):
        self.journal, self.view_id = journal, view_id
        self.block_state = {selector: entry(**facts) for selector, facts in painted.items()}
        self.bar, self.bars_off = bar, set()
        self.tables, self.focus = [], ""

    def bar_table(self):
        return self.bar

    def set_bar_target(self, name):
        self.journal.note(self.view_id, "set_bar_target", name)

    def bar_visible(self, name):
        return name not in self.bars_off

    def set_bar_visible(self, name, on):
        self.journal.note(self.view_id, "set_bar_visible", name, on)
        (self.bars_off.discard if on else self.bars_off.add)(name)

    def relabel(self, name, label):
        self.journal.note(self.view_id, "relabel", name, label)

    def legend_tables(self):
        return list(self.tables), self.focus, set(self.bars_off)

    def end_bar_gesture(self):
        self.journal.note(self.view_id, "end_bar_gesture")

    def bar_length(self):
        return 0.4


class GlobeScene(Scene):
    """The Globe view's scene (named as the real one: the card reads it)."""


def entry(color_array="", assoc="CELLS", label="", categories=None, categories_note=""):
    """A block entry of a scene."""
    return SimpleNamespace(color_array=color_array, assoc=assoc, label=label, categories=categories,
                           categories_note=categories_note)


class Controller:
    """A trame controller as a unit uses it: `set(name)` binds a function,
    read back as an attribute."""

    def set(self, name):
        def bind(function):
            setattr(self, name, function)
            return function
        return bind


class State:
    """A trame state: names read and written at once, as attributes or as
    items, every write noted in the journal."""

    def __init__(self, journal, **values):
        object.__setattr__(self, "_values", values)
        object.__setattr__(self, "_journal", journal)
        object.__setattr__(self, "watched", [])

    def __getattr__(self, name):
        try:
            return self._values[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name, value):
        self[name] = value

    def __getitem__(self, name):
        return self._values.get(name)

    def __setitem__(self, name, value):
        self._values[name] = value
        self._journal.note("state", name, copy.deepcopy(value))

    def change(self, *keys):
        def bind(function):
            self.watched.append((keys, function))
            return function
        return bind


class Scheduler:
    """The render scheduler: its flush listeners run before each frame of
    the views marked (by their text, an empty id ignored), as the real
    one's do."""

    def __init__(self, journal):
        self.journal, self.listeners, self.dirty = journal, [], set()

    def add_flush_listener(self, listener):
        self.listeners.append(listener)

    def mark_dirty(self, view_id):
        self.journal.note("mark_dirty", view_id)
        if view_id:
            self.dirty.add(str(view_id))

    def flush(self):
        self.journal.note("flush")
        dirty, self.dirty = sorted(self.dirty), set()
        if dirty:
            for listener in self.listeners:
                listener(dirty)


class Resources:
    """The views' own tables (engine/view_resources), made on first use."""

    def __init__(self, journal, view_ids):
        self.journal, self.view_ids, self.luts, self.pwfs = journal, set(view_ids), {}, {}

    def get(self, view_id):
        if view_id not in self.view_ids:
            return None
        return SimpleNamespace(get_or_create_lut=lambda name: self._made(self.luts, Lut, view_id, name),
                               get_or_create_pwf=lambda name: self._made(self.pwfs, opacity_function, view_id, name))

    def _made(self, made, kind, view_id, name):
        if (view_id, name) not in made:
            low, high = ARRAYS.get(name, ("CELLS", {-1: (0.0, 1.0)}, 1))[1][-1]
            made[(view_id, name)] = kind(self.journal, f"{kind.__name__.lower()}:{view_id}:{name}", low, high)
        return made[(view_id, name)]


class ParaViewSimple:
    """paraview.simple as the card uses it: the global tables of an array,
    the session's time steps."""

    def __init__(self, journal):
        self.journal, self.luts, self.pwfs = journal, {}, {}
        self.time_steps = []

    def GetColorTransferFunction(self, name):
        return self.luts.setdefault(name, Lut(self.journal, f"global lut:{name}"))

    def GetOpacityTransferFunction(self, name):
        return self.pwfs.setdefault(name, opacity_function(self.journal, f"global pwf:{name}"))

    def GetTimeKeeper(self):
        return SimpleNamespace(TimestepValues=list(self.time_steps))


class ScalarBar:
    """A scalar bar of a view without a scene."""

    def __init__(self, journal, lut):
        self.journal, self.LookupTable = journal, lut

    def GetXMLName(self):
        return "ScalarBarWidgetRepresentation"

    def __setattr__(self, name, value):
        if name == "Title":
            self.journal.note("scalar bar", "Title", value)
        object.__setattr__(self, name, value)


def _tree():
    """A grid G holding PORO, FACIES, VELOCITY and the time series SOIL; a
    wellbore W whose frame holds the log GR: the tree and {name: path}."""
    assembly = FakeDataAssembly()
    paths = {}
    grid = assembly.add_node_with_attrs("_G", 0, title="G", type="IjkGrid")
    paths["G"] = assembly.GetNodePath(grid)
    for name, kind in (("PORO", "ContinuousProperty"), ("FACIES", "CategoricalProperty"),
                       ("VELOCITY", "ContinuousProperty"), ("SOIL", "TimeSeries")):
        paths[name] = assembly.GetNodePath(assembly.add_node_with_attrs(f"_{name}", grid, title=name, type=kind))
    wellbore = assembly.add_node_with_attrs("_W", 0, title="W", type="Wellbore")
    frame = assembly.add_node_with_attrs("_frame", wellbore, title="LOG", type="Frame")
    paths["W"], paths["frame"] = assembly.GetNodePath(wellbore), assembly.GetNodePath(frame)
    paths["GR"] = assembly.GetNodePath(assembly.add_node_with_attrs("_GR", frame, title="GR",
                                                                    type="ContinuousProperty"))
    return Tree(assembly), paths


def _data_information():
    """The reader's data information over ARRAYS."""
    def array(name, assoc):
        facts = ARRAYS.get(name)
        if facts is None or facts[0] != assoc:
            return None
        return SimpleNamespace(GetComponentRange=lambda component: facts[1].get(component),
                               GetNumberOfComponents=lambda: facts[2])
    information = SimpleNamespace(
        GetCellDataInformation=lambda: SimpleNamespace(GetArrayInformation=lambda name: array(name, "CELLS")),
        GetPointDataInformation=lambda: SimpleNamespace(GetArrayInformation=lambda name: array(name, "POINTS")))
    return SimpleNamespace(GetDataInformation=lambda: information)


def world(monkeypatch):
    """The card of the views view_1 (G painted by PORO, the log GR its own
    block), view_2 (G painted by FACIES, by code) and the Globe view globe_1
    (G by PORO), view_9 a view with no scene nor tables of its own; the
    tree's active node of view_1 is PORO. Everything the unit takes is a
    fake that notes its calls in `journal`."""
    journal = Journal()
    tree, paths = _tree()
    properties = {paths[name]: name for name in ("PORO", "FACIES", "VELOCITY", "SOIL", "GR")}
    grid, log = paths["G"], paths["GR"]
    scenes = {"view_1": Scene(journal, "view_1", {grid: {"color_array": "PORO", "label": "PORO in G"},
                                                  log: {"color_array": "GR", "assoc": "POINTS", "label": "GR"}}),
              "view_2": Scene(journal, "view_2", {grid: {"color_array": "FACIES", "label": "FACIES",
                                                         "categories": [1.0, 2.0, 3.0, 4.0],
                                                         "categories_note": ""}}),
              "globe_1": GlobeScene(journal, "globe_1", {grid: {"color_array": "PORO", "label": "PORO"}})}
    paraview = ParaViewSimple(journal)
    monkeypatch.setattr(colormap, "pvsimple", paraview)
    monkeypatch.setattr(per_view_state, "_LIVE", set(VIEWS))
    monkeypatch.setattr(source_resolver, "resolve_array_for_path",
                        lambda registry, tree, rep_path, path, realization_idx=None: (
                            ARRAYS[properties[path]][0], properties[path], None) if path in properties
                        else ("CELLS", "", None))
    monkeypatch.setattr(stats_dispatch, "_resolve_vtk_name",
                        lambda tree, path, real_idx=None: (properties.get(path, ""), "",
                                                           properties.get(path, "")))
    state = State(journal, active_path__view_1=paths["PORO"], active_path__view_2=paths["FACIES"],
                  active_path__globe_1=paths["PORO"], ui_active_colormap_by_view={}, ui_vector_component={},
                  ui_crossplot_panels=["crossplot_1"],
                  ui_colormap_presets=["Viridis", "Cool to Warm", "Brewer Qualitative Set1", "KAAMS"])
    ctx = SimpleNamespace(blockscope_scenes=scenes, grid_isolates={}, grid_hide_nan={}, grid_nan_shown=set(),
                          object_look_publish=lambda view_id: journal.note("object_look_publish", view_id))
    pv_views = {"view_9": SimpleNamespace(Representations=[])}
    views = SimpleNamespace(view_ids=lambda: ["view_1", "view_2", "view_9"], get_pv_view=pv_views.get)
    core = SimpleNamespace(state=state, controller=Controller(), ctx=ctx, tree=tree, lifecycle=Lifecycle(),
                           multi_view=lambda: views, active_data_source=SimpleNamespace(
                               get_source=_data_information, get_display_source=_data_information),
                           source_registry="the sources", view_resources=Resources(journal, VIEWS),
                           scheduler=Scheduler(journal))
    eyed = {}

    def noted(name, result=None):
        return lambda *args, **kwargs: journal.note(name, *args, *sorted(kwargs.items())) or result

    def hide_nan_grids(view_id, array=None):
        scene = scenes.get(view_id)
        if scene is None or isinstance(scene, GlobeScene):
            return []
        return [(selector, selector, facts) for selector, facts in scene.block_state.items()
                if selector == grid and facts.assoc == "CELLS"
                and (array is None or facts.color_array == array.split("_real_")[0])]

    def hide_nan_set(view_id, rep_path, on, auto=False):
        journal.note("hide_nan_set", view_id, rep_path, on, auto)
        if on:
            ctx.grid_hide_nan[(view_id, rep_path)] = {"on": True, "auto": bool(auto)}
            ctx.grid_isolates[(view_id, rep_path)] = SimpleNamespace(hide_nan_hidden=12)
        else:
            ctx.grid_hide_nan.pop((view_id, rep_path), None)
        return True

    unit = Colormap(
        core, codes_mask_sync=noted("codes_mask_sync"), eye_driven_colors=eyed, hide_nan_grids=hide_nan_grids,
        hide_nan_set=hide_nan_set, is_property_path=lambda path: path in properties,
        property_label=lambda path: f"{properties.get(path, '')} label" if path in properties else "",
        push_array_label=noted("push_array_label"), real_idx_for=lambda view_id, path: 0,
        refresh_compare=noted("refresh_compare"), refresh_crossplot=noted("refresh_crossplot"),
        refresh_welllog=noted("refresh_welllog"),
        rep_path_of=lambda path: grid if path in properties and path != log else path,
        set_tool_target=noted("set_tool_target"))
    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=state, ctx=ctx, journal=journal,
                           scenes=scenes, paths=paths, grid=grid, log=log, eyed=eyed, paraview=paraview,
                           pv_views=pv_views, resources=core.view_resources,
                           lut=lambda view_id, name: core.view_resources.get(view_id).get_or_create_lut(name),
                           pwf=lambda view_id, name: core.view_resources.get(view_id).get_or_create_pwf(name))


def _notes(session, name):
    """The journal's entries of `name`, without the name."""
    return [entry[1:] for entry in session.journal if entry[0] == name]


def lut_ends(lut):
    """The ends of a table's range, rounded."""
    return round(lut.RGBPoints[0], 9), round(lut.RGBPoints[-4], 9)


def _writes(session, key):
    """What the state was given under `key`, in order."""
    return [entry[2] for entry in session.journal if entry[:2] == ("state", key)]


# ---- the names -------------------------------------------------------------------------

def test_what_the_card_the_session_and_the_assistant_call_keep_their_names(monkeypatch):
    session = world(monkeypatch)
    assert sorted(name for name in vars(session.call)) == sorted([
        "set_vector_component", "cmap_component", "cmap_category_color", "cmap_category_opacity", "cmap_preset",
        "cmap_range", "cmap_scale", "cmap_below", "cmap_above", "cmap_nan", "cmap_hide_nan", "cmap_bar",
        "session_view_tables", "session_restore_view_tables", "session_hide_nan"])
    assert {event: session.core.lifecycle.subscribers(event) for event in EVENTS
            if session.core.lifecycle.subscribers(event)} == {"view_closed": ["_forget_colormaps_of"]}
    # its keys are per view: nothing was written as it was made
    assert session.journal == []
    # what other features read and write of the tables
    assert session.ctx.colormap_presets is session.unit.presets
    assert session.ctx.colormap_restored is session.unit.restored
    session.ctx.colormap_push("view_1")
    assert session.state.ui_colormap__view_1["array"] == "PORO"


# ---- what the card shows ------------------------------------------------------------------

def test_the_card_shows_the_table_of_the_active_property(monkeypatch):
    session = world(monkeypatch)
    session.unit.push_colormap_state("view_1", note="said once")
    card = session.state.ui_colormap__view_1
    assert list(card) == [
        "array", "label", "preset", "categorical", "categories", "categories_note", "min", "max", "data_min",
        "data_max", "graph_min", "graph_max", "log", "scale", "below", "below_alpha", "above", "above_alpha", "nan",
        "nan_opacity", "hide_nan", "hide_nan_auto", "hide_nan_ok", "hide_nan_why", "hide_nan_hidden", "bar",
        "is_ts", "is_mr", "components", "component", "note"]
    assert (card["array"], card["label"], card["preset"], card["categorical"]) == ("PORO", "PORO label", "", False)
    assert (card["min"], card["max"], card["data_min"], card["data_max"]) == (0.05, 0.35, 0.05, 0.35)
    # the effective out-of-range colours are the table's ends; NaN its own
    assert (card["below"], card["above"], card["nan"], card["nan_opacity"]) == ("#0000ff", "#ff0000", "#ffff00", 1.0)
    assert (card["scale"], card["log"], card["bar"], card["is_ts"], card["is_mr"]) == ("linear", False, True,
                                                                                     False, False)
    assert (card["components"], card["component"], card["note"]) == (1, "magnitude", "said once")
    # no grid hides its NaN cells yet, one could
    assert (card["hide_nan"], card["hide_nan_ok"], card["hide_nan_why"]) == (False, True, "")
    assert _notes(session, "set_tool_target")[-1] == ("view_1", "colormap", "PORO label")
    assert ("view_1", "set_bar_target", "PORO") in session.journal
    assert session.state.ui_cmap_colors__view_1 == [[0.05, [0.0, 0.0, 1.0]], [(0.05 + 0.35) / 2, [1.0, 1.0, 1.0]],
                                                     [0.35, [1.0, 0.0, 0.0]]]
    assert session.state.ui_cmap_opacities__view_1 == [[0.05, 1.0], [0.35, 1.0]]
    assert session.state.ui_active_colormap_by_view == {"view_1": ""}
    assert session.unit.pushed == {"view_1": "PORO"}


def test_the_graph_spans_the_data_with_bands_out_of_a_narrower_table(monkeypatch):
    session = world(monkeypatch)
    session.call.cmap_range([0.1, 0.2], "view_1")
    session.call.cmap_below(["#00ff00", 0.5], "view_1")
    card = session.state.ui_colormap__view_1
    assert (card["min"], card["max"], card["graph_min"], card["graph_max"]) == (0.1, 0.2, 0.05, 0.35)
    tiny = 0.3 * 1e-4
    colors = session.state.ui_cmap_colors__view_1
    assert colors[0] == [0.05, [0.0, 1.0, 0.0]] and colors[1] == [0.1 - tiny, [0.0, 1.0, 0.0]]
    assert colors[-2:] == [[0.2 + tiny, [1.0, 0.0, 0.0]], [0.35, [1.0, 0.0, 0.0]]]
    opacities = session.state.ui_cmap_opacities__view_1
    assert opacities[:2] == [[0.05, 0.5], [0.1 - tiny, 0.5]] and opacities[-1] == [0.35, 1.0]
    assert (card["below"], card["below_alpha"], card["above_alpha"]) == ("#00ff00", 0.5, 1.0)


def test_with_no_active_property_the_card_edits_the_table_of_the_view_s_bar(monkeypatch):
    session = world(monkeypatch)
    session.state.active_path__view_1 = session.paths["W"]
    scene = session.scenes["view_1"]
    scene.bar = {"selectors": [session.log], "arrays": ["GR"], "key": "GR", "title": "GR"}
    assert session.unit.target("view_1") == ("GR", "POINTS", session.log, scene)
    session.eyed["view_1"] = {session.log: "eyed GR"}
    assert session.unit.target("view_1")[2] == "eyed GR"
    # a formula is no array of its grid: the bar's table again
    session.state.active_path__view_1 = "derived://G/twice"
    assert session.unit.target("view_1")[0] == "GR"
    scene.bar = None
    assert session.unit.target("view_1") is None and session.unit.target("view_3") is None


def test_nothing_colouring_the_view_empties_the_card_and_a_geometry_names_it(monkeypatch):
    session = world(monkeypatch)
    session.unit.push_colormap_state("view_1")
    session.state.active_path__view_1 = ""
    session.state.ui_object_look__view_1 = {"node": "geometry", "label": "G"}
    session.unit.push_colormap_state("view_1")
    assert session.state.ui_colormap__view_1 == {} and session.unit.pushed["view_1"] == ""
    assert session.state.ui_tool_title__view_1 == {"colormap": "Color"}
    assert _notes(session, "set_tool_target")[-1] == ("view_1", "colormap", "G")
    assert _notes(session, "object_look_publish") == [("view_1",), ("view_1",)]
    # an empty card is not written again
    session.unit.push_colormap_state("view_1")
    assert _writes(session, "ui_colormap__view_1") == [_writes(session, "ui_colormap__view_1")[0], {}]
    assert _writes(session, "ui_tool_title__view_1") == [{"colormap": "Color"}]


# ---- the range, the scale, the presets ---------------------------------------------------

def test_a_range_is_pinned_and_carries_the_opacity_curve(monkeypatch, capsys):
    session = world(monkeypatch)
    pwf = session.pwf("view_1", "PORO")
    pwf.Points = [0.05, 1.0, 0.5, 0.0, 0.2, 0.25, 0.5, 0.0, 0.35, 1.0, 0.5, 0.0]
    session.call.cmap_range(["0.1", 0.4], "view_1")
    lut = session.lut("view_1", "PORO")
    assert lut.AutomaticRescaleRangeMode == "Never"
    assert ("lut:view_1:PORO", "RescaleTransferFunction", 0.1, 0.4) in session.journal
    assert [round(value, 9) for value in pwf.Points] == [0.1, 1.0, 0.5, 0.0, 0.25, 0.25, 0.5, 0.0, 0.4, 1.0, 0.5,
                                                         0.0]
    assert lut.EnableOpacityMapping == 1, "a translucent curve maps the opacity"
    assert session.journal[-2:] == [("mark_dirty", "view_1"), ("flush",)]
    session.call.cmap_range(["low", 1], "view_1")
    assert session.state.ui_colormap__view_1["note"] == "range not applied: ['low', 1] is not two numbers"
    # an empty range opens by a hair; a log scale starts above 0
    session.unit.apply_range("view_1", 0.3, 0.3, pin=False)
    assert (lut_ends(lut), lut.AutomaticRescaleRangeMode) == ((0.3, 0.300001), "Grow and update on 'Apply'")
    lut.UseLogScale = 1
    session.unit.apply_range("view_1", -1.0, 2.0)
    assert lut_ends(lut) == (2e-4, 2.0)
    assert capsys.readouterr().out == ""


def test_the_exponential_scale_respaces_the_nodes_and_linear_puts_them_back(monkeypatch):
    session = world(monkeypatch)
    lut = session.lut("view_1", "PORO")
    positions = lut.RGBPoints[0::4]
    session.call.cmap_scale("exp", "view_1")
    middle = lut.RGBPoints[4]
    assert positions[1] < middle < 0.35 and session.unit.exp_spacing[("view_1", "PORO")] == positions
    assert session.state.ui_colormap__view_1["scale"] == "exp"
    session.call.cmap_scale("exp", "view_1")
    assert lut.RGBPoints[4] == middle, "spaced once"
    session.call.cmap_scale("log", "view_1")
    assert lut.RGBPoints[0::4] == positions and lut.UseLogScale == 1
    assert ("lut:view_1:PORO", "MapControlPointsToLogSpace") in session.journal
    assert session.state.ui_colormap__view_1["scale"] == "log"
    session.call.cmap_scale("linear", "view_1")
    assert lut.UseLogScale == 0 and ("lut:view_1:PORO", "MapControlPointsToLinearSpace") in session.journal


def test_a_preset_is_known_by_its_paraview_name_and_remembered_per_view(monkeypatch):
    session = world(monkeypatch)
    lut = session.lut("view_1", "PORO")
    session.unit.exp_spacing[("view_1", "PORO")] = [0.05, 0.2, 0.35]
    session.call.cmap_preset("viridis (matplotlib)", "view_1")
    assert ("lut:view_1:PORO", "ApplyPreset", "Viridis", True) in session.journal
    assert lut_ends(lut) == (0.05, 0.35), "the range is kept"
    assert session.unit.presets == {("view_1", "PORO"): "Viridis"} and session.unit.exp_spacing == {}
    assert session.state.ui_colormap__view_1["preset"] == "Viridis"
    assert session.state.ui_active_colormap_by_view == {"view_1": "Viridis"}
    session.call.cmap_preset("No Such Table", "view_1")
    assert session.state.ui_colormap__view_1["note"] == "no color table named 'No Such Table' in this ParaView"
    # painted by code: the codes take the preset's colours, their names stay
    painted_by_code(session.lut("view_2", "FACIES"), {1.0: "sand", 2.0: "shale", 3.0: "silt", 4.0: "coal"})
    session.call.cmap_preset("KAAMS", "view_2")
    card = session.state.ui_colormap__view_2
    assert session.unit.presets[("view_2", "FACIES")] == "KAAMS" and card["categorical"] is True
    assert [code["label"] for code in card["categories"]] == ["sand", "shale", "silt", "coal"]
    assert card["note"] == "KAAMS is not a preset of this ParaView: colors generated"


# ---- codes, out-of-range and NaN colours ------------------------------------------------------

def test_a_code_takes_its_colour_and_opacity_from_the_card(monkeypatch, capsys):
    session = world(monkeypatch)
    lut = session.lut("view_2", "FACIES")
    painted_by_code(lut, {1.0: "sand", 2.0: "shale", 3.0: "silt", 4.0: "coal"})
    session.call.cmap_category_color([2, "#ff0000"], "view_2")
    assert lut.IndexedColors[3:6] == [1.0, 0.0, 0.0]
    session.call.cmap_category_opacity([3, 0], "view_2")
    assert lut.IndexedOpacities == [1.0, 1.0, 0.0, 1.0] and lut.EnableOpacityMapping == 1
    assert _notes(session, "codes_mask_sync") == [("view_2", "FACIES")]
    session.call.cmap_category_opacity([None, 0.5], "view_2")
    assert lut.IndexedOpacities == [0.5] * 4
    session.call.cmap_category_color([9, "#00ff00"], "view_2")
    assert session.state.ui_colormap__view_2["note"] == "code 9 is not painted here"
    session.call.cmap_category_opacity(["x", 1], "view_2")
    assert "[fespp] code opacity (view_2): unreadable ['x', 1]" in capsys.readouterr().out
    # a table painting by value has no code
    session.call.cmap_category_opacity([1, 0.2], "view_1")
    assert session.state.ui_colormap__view_1["note"] == "code 1 is not painted here"


def test_the_out_of_range_colours_and_their_opacity(monkeypatch):
    session = world(monkeypatch)
    lut, pwf = session.lut("view_1", "PORO"), session.pwf("view_1", "PORO")
    session.call.cmap_above(["#00ff00", 0.25], "view_1")
    assert (lut.AboveRangeColor, lut.UseAboveRangeColor) == ([0.0, 1.0, 0.0], 1)
    assert session.unit.edges[("view_1", "PORO")] == {"below": 1.0, "above": 0.25}
    assert [round(value, 9) for value in pwf.Points[-4:]] == [round(0.35 + 0.3 * 0.001, 9), 0.25, 0.5, 0.0]
    assert lut.EnableOpacityMapping == 1
    session.call.cmap_above(["", 3], "view_1")
    assert session.unit.edges[("view_1", "PORO")]["above"] == 1.0 and lut.EnableOpacityMapping == 0
    assert len(pwf.Points) == 8, "an opaque edge has no boundary point"
    frames = len(_notes(session, "flush"))
    session.call.cmap_below("no colour", "view_1")
    session.call.cmap_below(["#000000", "half"], "view_1")
    assert len(_notes(session, "flush")) == frames, "an unreadable colour changes nothing"


def test_the_nan_opacity_crossing_zero_checks_hide_nan_and_back_above_unchecks_it(monkeypatch):
    session = world(monkeypatch)
    grid = session.grid
    session.call.cmap_nan(["#ff00ff", 0], "view_1")
    lut = session.lut("view_1", "PORO")
    assert (lut.NanColor, lut.NanOpacity) == ([1.0, 0.0, 1.0], 0.0)
    assert _notes(session, "hide_nan_set") == [("view_1", grid, True, True)]
    card = session.state.ui_colormap__view_1
    assert (card["hide_nan"], card["hide_nan_auto"], card["hide_nan_hidden"]) == (True, True, 12)
    # a colour change at 0 crosses nothing
    session.call.cmap_nan(["#00ff00", 0], "view_1")
    assert len(_notes(session, "hide_nan_set")) == 1
    session.call.cmap_nan(["#00ff00", 0.5], "view_1")
    assert _notes(session, "hide_nan_set")[-1] == ("view_1", grid, False, False)
    assert session.state.ui_colormap__view_1["hide_nan"] is False
    # checked by hand: the opacity coming back leaves it
    session.call.cmap_nan(["#00ff00", 0], "view_1")
    session.call.cmap_hide_nan(True, "view_1")
    session.call.cmap_nan(["#00ff00", 1], "view_1")
    assert session.ctx.grid_hide_nan == {("view_1", grid): {"on": True, "auto": False}}


def test_hide_nan_by_hand_wins_over_the_default_and_says_where_it_cannot(monkeypatch, capsys):
    session = world(monkeypatch)
    grid = session.grid
    session.call.cmap_hide_nan(True, "view_1")
    assert session.ctx.grid_nan_shown == set() and _notes(session, "hide_nan_set") == [("view_1", grid, True, False)]
    session.call.cmap_hide_nan(False, "view_1")
    assert session.ctx.grid_nan_shown == {("view_1", grid)} and session.ctx.grid_hide_nan == {}
    # the Globe hosts no mask; a property on the nodes hides no cell
    session.unit.push_colormap_state("globe_1")
    assert session.state.ui_colormap__globe_1["hide_nan_why"] == "Not available in a Globe view"
    session.state.active_path__view_1 = session.log
    session.unit.push_colormap_state("view_1")
    card = session.state.ui_colormap__view_1
    assert (card["array"], card["hide_nan_ok"]) == ("GR", False)
    assert card["hide_nan_why"] == "Only a cell property can hide cells: this one is on the nodes"
    # a log drawn as a graph: its own stretches without a value
    hidden = set()
    session.ctx.log_nan = (lambda view_id, name: name == "GR", lambda view_id, name: name in hidden,
                           lambda view_id, name, on: (hidden.add if on else hidden.discard)(name))
    session.call.cmap_hide_nan(True, "view_1")
    assert hidden == {"GR"} and session.state.ui_colormap__view_1["hide_nan"] is True
    session.state.active_path__view_1 = session.paths["SOIL"]
    session.call.cmap_hide_nan(True, "view_1")
    assert "[fespp] hide NaN cells (view_1): no visible grid is painted by 'SOIL' as a cell property" \
        in capsys.readouterr().out


# ---- the vector component ---------------------------------------------------------------------

def test_a_vector_component_is_one_choice_for_every_view(monkeypatch):
    session = world(monkeypatch)
    velocity, grid = session.paths["VELOCITY"], session.grid
    session.scenes["view_1"].block_state[grid].color_array = "VELOCITY"
    session.state.active_path__view_1 = velocity
    session.pv_views["view_9"].Representations.append(ScalarBar(session.journal,
                                                                session.paraview.GetColorTransferFunction("VELOCITY")))
    session.call.cmap_component("1", "view_1")
    assert session.state.ui_vector_component == {velocity: 1}
    assert session.state.ui_vector_component_count == {velocity: 3}
    for lut in (session.lut("view_1", "VELOCITY"), session.lut("view_2", "VELOCITY"),
                session.paraview.GetColorTransferFunction("VELOCITY")):
        assert (lut.VectorMode, lut.VectorComponent, lut_ends(lut)) == ("Component", 1, (-2.0, 8.0))
    assert ("view_1", "relabel", "VELOCITY", "VELOCITY label") in session.journal
    assert ("scalar bar", "Title", "VELOCITY label") in session.journal
    assert _notes(session, "push_array_label") == [("view_1",), ("view_2",)]
    assert session.state.ui_colormap__view_1["component"] == 1
    assert _notes(session, "refresh_crossplot") == [("crossplot_1",)]
    assert _notes(session, "refresh_compare") == _notes(session, "refresh_welllog") == [()]
    # the magnitude again, by the session's own call; a pinned range stays
    session.lut("view_2", "VELOCITY").AutomaticRescaleRangeMode = "Never"
    session.call.set_vector_component(velocity, "magnitude")
    assert session.state.ui_vector_component == {} and session.lut("view_1", "VELOCITY").VectorMode == "Magnitude"
    assert lut_ends(session.lut("view_1", "VELOCITY")) == (0.0, 10.0)
    assert lut_ends(session.lut("view_2", "VELOCITY")) == (-2.0, 8.0)


# ---- the graph ---------------------------------------------------------------------------------

def test_the_graph_s_edits_reach_the_table_and_its_own_echo_does_nothing(monkeypatch):
    session = world(monkeypatch)
    session.unit.push_colormap_state("view_1")
    frames = len(_notes(session, "flush"))
    session.unit.apply_cmap_nodes("view_1", "colors", session.state.ui_cmap_colors__view_1)
    session.unit.apply_cmap_nodes("view_1", "opacities", session.state.ui_cmap_opacities__view_1)
    assert len(_notes(session, "flush")) == frames, "the projection's own lists change nothing"
    lut, pwf = session.lut("view_1", "PORO"), session.pwf("view_1", "PORO")
    # a band node outside the table is a decoration: dropped
    session.unit.apply_cmap_nodes("view_1", "colors", [[0.0, [0, 1, 0]], [0.05, [0, 0, 0]], [0.35, [1, 1, 1]]])
    assert lut.RGBPoints == [0.05, 0.0, 0.0, 0.0, 0.35, 1.0, 1.0, 1.0]
    session.unit.apply_cmap_nodes("view_1", "opacities", [[0.05, 0.0], [0.35, 1.0]])
    assert pwf.Points == [0.05, 0.0, 0.5, 0.0, 0.35, 1.0, 0.5, 0.0] and lut.EnableOpacityMapping == 1
    assert len(_notes(session, "flush")) == frames + 2
    # one node left, a view closed: nothing
    session.unit.apply_cmap_nodes("view_1", "colors", [[0.1, [0, 0, 0]]])
    monkeypatch.setattr(per_view_state, "_LIVE", set())
    session.unit.apply_cmap_nodes("view_1", "colors", [[0.05, [0, 0, 0]], [0.35, [0, 0, 0]]])
    assert len(_notes(session, "flush")) == frames + 2


def test_the_graph_on_a_table_painted_by_code_sets_each_code_s_opacity(monkeypatch):
    session = world(monkeypatch)
    lut = session.lut("view_2", "FACIES")
    painted_by_code(lut, {1.0: "sand", 2.0: "shale", 3.0: "silt", 4.0: "coal"})
    session.unit.apply_cmap_nodes("view_2", "opacities", [[1.0, 1.0], [2.0, 1.0], [2.5, 0.0], [4.0, 0.0]])
    assert lut.IndexedOpacities == [1.0, 1.0, 0.0, 0.0] and lut.EnableOpacityMapping == 1
    assert _notes(session, "codes_mask_sync") == [("view_2", "FACIES")]


# ---- the session's tables -------------------------------------------------------------------------

def test_the_session_keeps_every_table_with_the_unit_s_memories_and_writes_them_back(monkeypatch):
    session = world(monkeypatch)
    scene = session.scenes["view_1"]
    scene.tables = [{"key": "GR", "arrays": ["GR"]}, {"key": "PORO", "arrays": ["PORO", "GR"]}]
    session.call.cmap_scale("exp", "view_1")
    session.call.cmap_above(["#00ff00", 0.25], "view_1")
    session.call.cmap_preset("Cool to Warm", "view_1")
    saved = session.call.session_view_tables("view_1")
    assert [table["array"] for table in saved] == ["GR", "PORO"]
    poro = saved[1]
    assert (poro["edges"], poro["exp"], poro["preset"]) == ({"below": 1.0, "above": 0.25}, None, "Cool to Warm")
    assert poro["lut"]["AutomaticRescaleRangeMode"] == ["Grow and update on 'Apply'"]
    assert poro["lut"]["UseAboveRangeColor"] == [1] and poro["pwf"]["Points"][-3] == 0.25
    assert saved[0]["edges"] == {} and saved[0]["preset"] is None
    # written back into another session, a table the file had no preset for loses the one set since
    other = world(monkeypatch)
    other.unit.presets[("view_1", "GR")] = "Viridis"
    other.unit.exp_spacing[("view_1", "PORO")] = [0.0]
    saved[0]["cat_preset"] = None
    other.call.session_restore_view_tables("view_1", saved + [{"array": None}])
    lut = other.lut("view_1", "PORO")
    assert (lut.UseAboveRangeColor, lut.AboveRangeColor) == (1, [0.0, 1.0, 0.0])
    assert other.unit.edges[("view_1", "PORO")] == {"below": 1.0, "above": 0.25}
    assert other.unit.presets == {("view_1", "PORO"): "Cool to Warm"} and other.unit.exp_spacing == {}
    assert other.unit.restored == {("view_1", "GR"): True, ("view_1", "PORO"): True}
    assert _notes(other, "codes_mask_sync") == [("view_1",)]
    assert other.state.ui_colormap__view_1["above_alpha"] == 0.25 and other.journal[-1] == ("flush",)


def test_the_bar_box_and_a_saved_nan_mask(monkeypatch):
    session = world(monkeypatch)
    session.call.cmap_bar(False, "view_1")
    assert session.state.ui_colormap__view_1["bar"] is False
    assert ("view_1", "set_bar_visible", "PORO", False) in session.journal
    session.call.session_hide_nan(1, session.grid, auto=1)
    assert _notes(session, "hide_nan_set")[-1] == ("1", session.grid, True, True)
    assert session.journal[-1] == ("flush",)


def test_a_closed_view_forgets_its_colour_memories(monkeypatch):
    session = world(monkeypatch)
    unit = session.unit
    session.call.cmap_scale("exp", "view_1")
    session.call.cmap_preset("Viridis", "view_2")
    unit.restored[("view_1", "PORO")] = True
    session.core.lifecycle.emit("view_closed", vid="view_1")
    assert (unit.edges, unit.exp_spacing, unit.restored) == ({("view_2", "FACIES"): {"below": 1.0, "above": 1.0}},
                                                             {}, {})
    assert unit.presets == {("view_2", "FACIES"): "Viridis"} and unit.pushed == {"view_2": "FACIES"}


def test_the_card_is_projected_again_only_when_its_table_moved(monkeypatch):
    session = world(monkeypatch)
    session.unit.push_if_moved("view_1")
    pushes = len(_writes(session, "ui_colormap__view_1"))
    session.unit.push_if_moved("view_1")
    assert pushes == 1 and len(_writes(session, "ui_colormap__view_1")) == 1
    session.state.active_path__view_1 = session.paths["W"]
    session.unit.push_if_moved("view_1")
    assert _writes(session, "ui_colormap__view_1")[-1] == {} and session.unit.pushed["view_1"] == ""
