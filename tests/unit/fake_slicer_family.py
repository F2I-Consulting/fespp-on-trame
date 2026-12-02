"""The world of the shared slicer card's units over a fake core
(units/slicer_card, slicer_player, geometry_slicer, property_slicer,
time_realization): an IJK grid G with its properties PORO (continuous),
FACIES (categorical), PORV (three realizations), SOIL (a time series) and
VEC (a vector), a surface S on a 2D grid, one 3D view `view_1`, and the five
units made as app/boot makes them. Every state write, every frame and every
call to what the units are lent goes to one journal, in order; the tasks the
units start and the calls they put off run when a test says so
(`family.tasks`)."""
import asyncio
import contextlib
import copy
import sys
import types
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.views import per_view_state
from fesviz.engine.tree import Tree
from tests.unit.fake_assembly import FakeDataAssembly

VIEW = "view_1"
# the domains of G's properties, as GridIsolate.array_domain gives them
DOMAINS = {
    "PORO": {"kind": "Continuous", "data_range": [0.0, 0.4], "unique_values": None, "labels": {}},
    "FACIES": {"kind": "Categorical", "data_range": [0.0, 3.0], "unique_values": [0, 1, 2, 3],
               "labels": {"0": "shale", "1": "sand", "3": "coal"}},
    "PORV": {"kind": "Continuous", "data_range": [0.0, 1000.0], "unique_values": None, "labels": {}},
}
# G's I, J, K extent; the bounds of every object; S's I, J point extent
EXTENT = [0, 9, 0, 19, 0, 29]
BOUNDS = [0.0, 100.0, 0.0, 200.0, -50.0, 0.0]
SURFACE_EXTENT = [0, 4, 0, 6, 0, 0]
SERIES_UUID = "0a1b2c3d-0000-4000-8000-000000000001"


class Journal(list):
    """What happened, in order."""

    def of(self, kind):
        """The entries of one kind, without their kind."""
        return [entry[1:] for entry in self if entry[0] == kind]

    def state(self, key):
        """The values written to the state key `key`, in order."""
        return [value for name, value in self.of("state") if name == key]

    def since(self, mark):
        """The entries after the first `mark` ones (`mark = len(journal)`)."""
        return Journal(self[mark:])


class State:
    """A trame state: names read and written at once, as attributes or as
    items, each write journaled; `change` keeps the watchers; `with state:`
    as trame's."""

    def __init__(self, journal, **seed):
        object.__setattr__(self, "_values", dict(seed))
        object.__setattr__(self, "_journal", journal)
        object.__setattr__(self, "watchers", [])

    def __getattr__(self, name):
        try:
            return self._values[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name, value):
        self[name] = value

    def __setitem__(self, name, value):
        self._values[name] = value
        self._journal.append(("state", name, copy.deepcopy(value)))

    def __getitem__(self, name):
        return self._values.get(name)

    def setdefault(self, name, value):
        self._values.setdefault(name, value)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function))
            return function
        return bind

    def dirty(self, *keys):
        self._journal.append(("dirty", keys))

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class Controller:
    """`set(name)` binds a function; a name nothing bound is a journaled call."""

    def __init__(self, journal):
        self.__dict__.update(bound={}, journal=journal)

    def set(self, name):
        def bind(function):
            self.bound[name] = function
            return function
        return bind

    def __getattr__(self, name):
        if name in self.bound:
            return self.bound[name]

        def called(*args, **kwargs):
            self.journal.append(("controller", name, copy.deepcopy(args), kwargs))
        return called


class Scheduler:
    """The render scheduler: the views marked, a frame drawn of them on each flush."""

    def __init__(self, journal):
        self.journal, self.dirty = journal, set()

    def mark_dirty(self, view_id):
        self.dirty.add(view_id)

    def flush(self):
        dirty, self.dirty = sorted(self.dirty), set()
        self.journal.append(("frame", dirty))


class Batcher:
    """The state batcher: a callback armed per key, fired by the test."""

    def __init__(self):
        self.armed = {}

    def schedule(self, key, callback, delay=None):
        self.armed[key] = callback

    def fire(self):
        armed, self.armed = self.armed, {}
        for callback in armed.values():
            callback()


class Activation:
    """The active nodes and the card targets: what a test sets."""

    def __init__(self, journal):
        self.journal = journal
        self.pins, self.active, self.listed, self.paths = {}, {}, {}, {}

    def pin(self, view_id, tool, rep_path):
        self.journal.append(("pin", view_id, tool, rep_path))
        self.pins[(view_id, tool)] = rep_path

    def pinned(self, view_id, tool):
        return self.pins.get((view_id, tool))

    def targets(self, view_id, tool):
        return list(self.listed.get((view_id, tool), []))

    def target_of(self, view_id, tool, fallback=True, remembered=True):
        pinned = self.pins.get((view_id, tool))
        if pinned and pinned in self.listed.get((view_id, tool), []):
            return pinned
        return self.active.get((view_id, tool), "")

    def path(self, view_id):
        return self.paths.get(view_id, "")


class Isolate:
    """engine/sources/grid_isolate.GridIsolate as the cards drive it: a
    threshold chain on the domains of DOMAINS, a slicing as plain data,
    every change journaled."""

    def __init__(self, journal, view_id, rep_path, *, extent=None, bounds=None):
        self.journal, self.view_id, self.rep_path = journal, view_id, rep_path
        self.chain, self.mode, self.volumes, self.volumes_visible = [], "full", [], []
        self.positions = {axis: [] for axis in "ijk"}
        self.visible = {axis: [] for axis in "ijk"}
        self.extent, self.bounds, self.count = list(extent or []), bounds, 0

    def _note(self, *what):
        self.journal.append(("isolate", self.view_id, self.rep_path) + what)

    def get_chain(self):
        return copy.deepcopy(self.chain)

    def array_domain(self, array):
        return copy.deepcopy(DOMAINS.get(array.split("_real_")[0]))

    def _entry(self, parent, array, low, high):
        self.count += 1
        entry = {"name": f"t{self.count}", "array": array, "low": float(low), "high": float(high),
                 "visible": True, "parent_name": parent}
        self.chain.append(entry)
        return entry["name"]

    def replace_chain(self, branches):
        self._note("replace_chain", copy.deepcopy(branches))
        self.chain, names = [], []
        for branch in branches or ():
            parent, path = None, []
            for array, low, high in branch:
                parent = self._entry(parent, array, low, high)
                path.append(parent)
            names.append(path)
        return names

    def add_threshold(self, parent, array):
        self._note("add_threshold", parent, array)
        domain = self.array_domain(array) or {"data_range": [0.0, 1.0]}
        self._entry(parent, array, *domain["data_range"])

    def delete_threshold(self, name):
        self._note("delete_threshold", name)
        self.chain = [entry for entry in self.chain if entry["name"] != name]

    def set_range(self, name, low, high, update=True):
        self._note("set_range", name, low, high, update)
        for entry in self.chain:
            if entry["name"] == name:
                entry["low"], entry["high"] = low, high

    def set_visible(self, name, shown):
        self._note("set_visible", name, shown)
        for entry in self.chain:
            if entry["name"] == name:
                entry["visible"] = shown

    def snapshot(self):
        return {"mode": self.mode, "extent": list(self.extent), "bounds": self.bounds,
                "volumes": copy.deepcopy(self.volumes), "volumes_visible": list(self.volumes_visible),
                "positions": copy.deepcopy(self.positions), "visible": copy.deepcopy(self.visible)}

    def apply_mode(self, mode):
        self._note("apply_mode", mode)
        self.mode = mode

    def apply_volumes(self, volumes, visible):
        self._note("apply_volumes", copy.deepcopy(volumes), list(visible))
        self.volumes, self.volumes_visible = copy.deepcopy(volumes), list(visible)

    def set_scene_cut(self, boxes, bounds, live=False):
        self._note("set_scene_cut", copy.deepcopy(boxes), list(bounds), live)


class Scene:
    """A 3D view's composite: the blocks shown, the array painting each."""

    def __init__(self, journal, painted):
        self.journal = journal
        self.block_state = {selector: SimpleNamespace(color_array=array, assoc="CELLS")
                            for selector, array in painted.items()}

    def shown_selectors(self):
        return set(self.block_state)

    def set_crop(self, boxes, bounds, live=False):
        self.journal.append(("crop", copy.deepcopy(boxes), list(bounds), live))

    def set_zscale(self, z_scale):
        self.journal.append(("scene_zscale", z_scale))


class PvView:
    """A ParaView view: its time journaled."""

    def __init__(self, journal, view_id):
        object.__setattr__(self, "journal", journal)
        object.__setattr__(self, "view_id", view_id)

    def __setattr__(self, name, value):
        self.journal.append(("pv_view", self.view_id, name, value))
        object.__setattr__(self, name, value)


class MultiView:
    """The views of the session: their ids and their ParaView views."""

    def __init__(self, journal, view_ids):
        self.views = {view_id: PvView(journal, view_id) for view_id in view_ids}

    def view_ids(self):
        return list(self.views)

    def get_pv_view(self, view_id):
        return self.views.get(view_id)


class Dataset:
    """The display source's output: arrays by name, their components."""

    def __init__(self, components):
        arrays = {name: SimpleNamespace(GetNumberOfComponents=lambda count=count: count)
                  for name, count in components.items()}
        self.attributes = SimpleNamespace(GetAbstractArray=arrays.get)

    def IsA(self, _class_name):
        return False

    def GetCellData(self):
        return self.attributes

    def GetPointData(self):
        return SimpleNamespace(GetAbstractArray=lambda name: None)


class Surface:
    """A surface's block drawn on its 2D grid: a structured grid."""

    def IsA(self, class_name):
        return class_name == "vtkStructuredGrid"

    def GetNumberOfPoints(self):
        return 35

    def GetExtent(self):
        return list(SURFACE_EXTENT)


class FakeTask:
    """An asyncio task run by hand: one step at a time; a cancel is thrown
    in at its next step."""

    def __init__(self, coroutine):
        self.coroutine, self.cancelled, self.finished = coroutine, False, False

    def cancel(self):
        self.cancelled = True

    def done(self):
        return self.finished


class Tasks(list):
    """trame's `asynchronous.create_task` and asyncio's `sleep`,
    `current_task` and `get_running_loop`, driven by the test: a task runs
    one step at a time (`run`, a sleep of any length being one step), a call
    put off waits for `fire_later`."""

    def __init__(self, monkeypatch):
        super().__init__()
        self.current, self.later = None, []
        asynchronous = types.ModuleType("trame.app.asynchronous")
        asynchronous.create_task = self.create_task
        monkeypatch.setitem(sys.modules, "trame.app.asynchronous", asynchronous)
        monkeypatch.setattr(asyncio, "sleep", _one_step)
        monkeypatch.setattr(asyncio, "current_task", lambda loop=None: self.current)
        monkeypatch.setattr(asyncio, "get_running_loop", lambda: SimpleNamespace(call_later=self._put_off))

    def create_task(self, coroutine):
        self.append(FakeTask(coroutine))
        return self[-1]

    def _put_off(self, _delay, callback, *args):
        self.later.append((callback, args))

    def live(self):
        """The tasks not finished, in the order they were made."""
        return [task for task in self if not task.finished]

    def run(self, rounds=1):
        """Each task not finished runs one step, `rounds` times over."""
        for _round in range(rounds):
            for task in self.live():
                self._step(task)

    def _step(self, task):
        self.current = task
        try:
            if task.cancelled:
                task.coroutine.throw(asyncio.CancelledError())
            else:
                task.coroutine.send(None)
        except (StopIteration, asyncio.CancelledError):
            task.finished = True
        finally:
            self.current = None

    def fire_later(self):
        """The calls put off, in order."""
        later, self.later = self.later, []
        for callback, args in later:
            callback(*args)

    def close(self):
        """The tasks left unfinished are closed (their `finally` runs)."""
        for task in self.live():
            self.current = task
            with contextlib.suppress(Exception):
                task.coroutine.close()
            task.finished, self.current = True, None


@types.coroutine
def _one_step(_delay=0, result=None):
    """asyncio.sleep run by hand: one step, whatever its length."""
    yield
    return result


def tree():
    """G (an IJK grid) with PORO, FACIES, PORV, SOIL and VEC, S (a 2D grid
    surface) and W (a wellbore): the tree and {name: path}."""
    assembly = FakeDataAssembly()
    paths = {}
    grid = assembly.add_node_with_attrs("_G", 0, title="G", type="IjkGrid")
    paths["G"] = assembly.GetNodePath(grid)
    properties = (("PORO", "PORO", "ContinuousProperty", {}),
                  ("FACIES", "FACIES", "CategoricalProperty", {}),
                  ("PORV", "PORV", "MultiRealization", {"propTitle": "PORV", "realization_indices": "0,1,2"}),
                  ("SOIL", f"{SERIES_UUID}TimeSeries_SOIL", "TimeSeries", {}),
                  ("VEC", "VEC", "ContinuousProperty", {}))
    for name, node_name, kind, attributes in properties:
        node = assembly.add_node_with_attrs(f"_{node_name}", grid, title=name, type=kind, **attributes)
        paths[name] = assembly.GetNodePath(node)
    for name, kind in (("S", "Grid2d"), ("W", "Wellbore")):
        paths[name] = assembly.GetNodePath(assembly.add_node_with_attrs(f"_{name}", 0, title=name, type=kind))
    return Tree(assembly), paths


def core(monkeypatch, journal=None):
    """A fake core over the tree of `tree()`, the view `view_1` live and its
    composite painting G by PORO; `core.views` the session's views (None:
    none), what `multi_view()` gives."""
    journal = journal if journal is not None else Journal()
    the_tree, paths = tree()
    monkeypatch.setattr(per_view_state, "_LIVE", {VIEW})
    state = State(journal, ui_per_view_time_pulse=0, ui_loaded_rep_paths=[paths["G"]],
                  ui_active_realization_by_array_by_view={})
    scenes = {VIEW: Scene(journal, {paths["G"]: "PORO"})}
    display = SimpleNamespace(GetClientSideObject=lambda: SimpleNamespace(
        GetOutputDataObject=lambda port: Dataset({"VEC": 3, "PORO": 1})))
    ctx = SimpleNamespace(blockscope_scenes=scenes, grid_isolates={},
                          active_data_source=SimpleNamespace(get_display_source=lambda: display))
    lifecycle = Lifecycle(log=lambda text: journal.append(("log", text)))
    lifecycle.on("view_cuts", lambda vid: journal.append(("view_cuts", vid)), name="probe")
    opened = set()
    world = SimpleNamespace(
        journal=journal, paths=paths, state=state, controller=Controller(journal), ctx=ctx, tree=the_tree,
        lifecycle=lifecycle, views=None, scheduler=Scheduler(journal), batcher=Batcher(),
        activation=Activation(journal),
        # the open cards: (view, tool) a test opens
        cards=SimpleNamespace(opened=opened, is_open=lambda view_id, tool: (view_id, tool) in opened),
        notifier=SimpleNamespace(say=lambda text: journal.append(("say", text)),
                                 note=lambda view_id, text: journal.append(("note", view_id, text))),
        selector=SimpleNamespace(apply_z_scale=lambda z_scale, view_id: journal.append(
            ("wellheads", z_scale, view_id))),
        displays=SimpleNamespace(set_zscale=lambda z_scale, view_id: journal.append(
            ("displays", z_scale, view_id))),
        source_registry=SimpleNamespace(get_ijk_grid=lambda rep_path: SimpleNamespace(
            snapshot=lambda: {"extent": list(EXTENT)}) if rep_path == paths["G"] else None),
        # the reader: no repository, a time series' steps are not read
        active_data_source=None)
    world.multi_view = lambda: world.views
    return world


def lent(journal, name, answer=None):
    """A function a unit is lent: each call journaled, `answer` (a value, or
    a function of the call's arguments) given back."""
    def call(*args, **kwargs):
        journal.append(("lent", name, _plain(args), kwargs))
        return answer(*args, **kwargs) if callable(answer) else answer
    return call


def _plain(value):
    """A copy of the plain data in `value` (lists, tuples, dicts), the
    objects it holds (an isolate, a scene) kept as they are."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_plain(item) for item in value)
    return value


def isolate_maker(world):
    """`ensure_isolate(view_id, target=None)`: the isolate of the target's
    object (G when none), made and kept in `ctx.grid_isolates` (units/slicers)."""
    def ensure_isolate(view_id, target=None):
        rep_path = target[0] if target is not None else world.paths["G"]
        if not rep_path:
            return None, None, None
        key = (view_id, rep_path)
        if key not in world.ctx.grid_isolates:
            world.journal.append(("made isolate", view_id, rep_path))
            extent = EXTENT if rep_path == world.paths["G"] else None
            world.ctx.grid_isolates[key] = Isolate(world.journal, view_id, rep_path, extent=extent,
                                                   bounds=list(BOUNDS))
        scene = world.ctx.blockscope_scenes.get(view_id)
        return world.ctx.grid_isolates[key], rep_path, scene
    return ensure_isolate


def lendings(world):
    """What app/boot lends the five units, journaled where a test reads it:
    {name: function or value}."""
    journal, paths = world.journal, world.paths
    arrays = {paths["G"]: [{"name": "PORO", "assoc": "CELLS", "path": paths["PORO"]},
                           {"name": "FACIES", "assoc": "CELLS", "path": paths["FACIES"]}]}
    # an object's bounds, BOUNDS unless a test says otherwise
    bounds = {}

    def threshold_target(view_id):
        rep_path = world.activation.target_of(view_id, "thresholds")
        return rep_path, rep_path, world.ctx.blockscope_scenes.get(view_id)

    def threshold_isolate(view_id):
        rep_path, selector, scene = threshold_target(view_id)
        return world.ctx.grid_isolates.get((view_id, rep_path)) if rep_path else None, selector, scene

    return {
        "arrays": arrays, "colors": {}, "bounds": bounds,
        "rep_path_of": lambda path: _rep_path_of(paths, path),
        "rep_card_arrays": lambda rep_path: copy.deepcopy(arrays.get(rep_path, [])),
        "blocks_for_rep": lent(journal, "blocks_for_rep",
                               lambda rep_path: [(Surface(), 3)] if rep_path == paths["S"] else []),
        "ensure_isolate": isolate_maker(world),
        "push_slicer_state": lent(journal, "push_slicer_state"),
        "rep_bounds": lambda rep_path: list(bounds.get(rep_path, BOUNDS)) if rep_path else None,
        "settle_isolate": lent(journal, "settle_isolate"),
        "axes_grid_scale": lent(journal, "axes_grid_scale"),
        "display_title": lambda path, fallback="": path.rsplit("/", 1)[-1] if path else fallback,
        "nav_blocked": lambda view_id: False,
        "occupancy": SimpleNamespace(settle=lent(journal, "settle")),
        "push_grid_targets": lent(journal, "push_grid_targets"),
        "pv_view_of": lambda view_id: f"pv {view_id}",
        "threshold_isolate": threshold_isolate,
        "threshold_target": threshold_target,
        "on_eye_changed": lent(journal, "on_eye_changed"),
        "push_colormap_state": lent(journal, "push_colormap_state"),
    }


def paraview(monkeypatch, modules, journal):
    """`paraview(time_steps=(), active_view=None)`: the session's time steps
    and its active view, as `paraview.simple` gives them to `modules` (each
    patched under its own name `pvsimple`)."""
    def install(time_steps=(), active_view=None):
        simple = SimpleNamespace(
            GetTimeKeeper=lambda: SimpleNamespace(TimestepValues=list(time_steps)),
            GetActiveView=lambda: active_view,
            Render=lambda view=None: journal.append(("render", view)))
        for module in modules:
            monkeypatch.setattr(module, "pvsimple", simple)
    return install


def family(monkeypatch, journal=None):
    """The five units made as app/boot makes them over a fake core, with
    what they are lent: the core, the units, the journal, the tasks."""
    from fesviz.units import property_slicer as property_module
    from fesviz.units import time_realization as time_module
    from fesviz.units.geometry_slicer import GeometrySlicer
    from fesviz.units.property_slicer import PropertySlicer
    from fesviz.units.slicer_card import SlicerCard
    from fesviz.units.slicer_player import SlicerPlayer
    from fesviz.units.time_realization import TimeRealization
    world = core(monkeypatch, journal)
    tasks = Tasks(monkeypatch)
    given = lendings(world)
    player = SlicerPlayer(world, steps_of=lambda *a, **k: card.steps_of(*a, **k),
                          play_step=lambda *a, **k: card.play_step(*a, **k))
    card = SlicerCard(world, player=player, rep_path_of=given["rep_path_of"],
                      rep_card_arrays=given["rep_card_arrays"])
    geometry = GeometrySlicer(
        world, card=card, blocks_for_rep=given["blocks_for_rep"], ensure_isolate=given["ensure_isolate"],
        push_slicer_state=given["push_slicer_state"], rep_bounds=given["rep_bounds"],
        settle_isolate=given["settle_isolate"])
    properties = PropertySlicer(
        world, card=card, axes_grid_scale=given["axes_grid_scale"], display_title=given["display_title"],
        ensure_isolate=given["ensure_isolate"], nav_blocked=given["nav_blocked"], occupancy=given["occupancy"],
        push_grid_targets=given["push_grid_targets"], pv_view_of=given["pv_view_of"],
        rep_card_arrays=given["rep_card_arrays"], rep_path_of=given["rep_path_of"],
        settle_isolate=given["settle_isolate"], threshold_isolate=given["threshold_isolate"],
        threshold_target=given["threshold_target"])
    times = TimeRealization(
        world, card=card, drop_player=player.drop, refresh_player=player.refresh,
        eye_driven_colors=given["colors"], on_eye_changed=given["on_eye_changed"],
        push_colormap_state=given["push_colormap_state"])
    session = paraview(monkeypatch, (time_module, property_module), world.journal)
    session()
    return SimpleNamespace(
        core=world, journal=world.journal, paths=world.paths, state=world.state, ctx=world.ctx,
        call=world.controller.bound, tasks=tasks, arrays=given["arrays"], colors=given["colors"],
        bounds=given["bounds"],
        player=player, card=card, geometry=geometry, properties=properties, times=times, paraview=session)


def _rep_path_of(paths, path):
    """The representation a node belongs to: G for its properties."""
    if path in (paths["PORO"], paths["FACIES"], paths["PORV"], paths["SOIL"], paths["VEC"]):
        return paths["G"]
    return path if path in paths.values() else None
