"""The world of the load family's units over a fake core (units/tick_question,
stepped_read, load_reactions, eye_pass): a grid G with its properties PORO,
PERM and FACIES and its blocked wellbore BW, a wellbore W with its
trajectory T and two log frames F1 (GR, RHOB) and F2 (NPHI), a collection C
of two surfaces S1 and S2, and two 3D views. Every state write, every flush
and every call to what the units are lent goes to one journal, in order; the
watchers of the keys written run on a flush, as trame's do."""
import asyncio
import copy
import functools
import sys
import types
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.views import per_view_state
from fesviz.engine import progressive_load
from fesviz.engine.tree import Tree
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.fake_slicer_family import Controller, Journal, Scheduler, Tasks, _one_step

VIEWS = ("view_1", "view_2")
UUID = {name: f"{digit * 8}-{digit * 4}-4{digit * 3}-8{digit * 3}-{digit * 12}"
        for name, digit in (("G", "1"), ("T", "2"), ("BW", "3"), ("PORO", "4"), ("F1", "5"), ("F2", "6"))}


class State:
    """A trame state: names read (None when never written) and written as
    attributes or items, each write journaled; on `flush` the watchers of
    the keys whose value moved (or was marked dirty) run, in the order they
    were bound, until nothing moves — a flush within a flush does nothing
    more, as trame's; `with state:` flushes at its end."""

    def __init__(self, journal, **seed):
        object.__setattr__(self, "_values", dict(seed))
        object.__setattr__(self, "_pushed", copy.deepcopy(dict(seed)))
        object.__setattr__(self, "_pending", [])
        object.__setattr__(self, "_journal", journal)
        object.__setattr__(self, "_flushing", False)
        object.__setattr__(self, "watchers", [])

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self._values.get(name)

    def __setattr__(self, name, value):
        self[name] = value

    def __getitem__(self, name):
        return self._values.get(name)

    def __setitem__(self, name, value):
        self._values[name] = value
        self._journal.append(("state", name, copy.deepcopy(value)))
        moved = name not in self._pushed or self._pushed[name] != value
        if moved and name not in self._pending:
            self._pending.append(name)
        elif not moved and name in self._pending:
            self._pending.remove(name)

    def setdefault(self, name, value):
        if name not in self._values:
            self[name] = value
        return self._values[name]

    def dirty(self, *names):
        self._journal.append(("dirty", names))
        self._pending.extend(name for name in names if name not in self._pending)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function))
            return function
        return bind

    def flush(self):
        self._journal.append(("flush",))
        if self._flushing:
            return
        object.__setattr__(self, "_flushing", True)
        try:
            for _round in range(50):
                if not self._pending:
                    return
                moved = set(self._pending)
                self._pending.clear()
                for name in moved:
                    self._pushed[name] = copy.deepcopy(self._values.get(name))
                for keys, function in list(self.watchers):
                    if moved & set(keys):
                        function(**self._values)
            raise AssertionError("the watchers do not settle")
        finally:
            object.__setattr__(self, "_flushing", False)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.flush()
        return False


def tree():
    """The tree of the world and {name: path}."""
    assembly = FakeDataAssembly()
    paths = {}

    def add(name, parent, kind, node_name=None, **attributes):
        node = assembly.add_node_with_attrs(node_name or f"_{UUID.get(name, name)}", parent, title=name,
                                            type=kind, **attributes)
        paths[name] = assembly.GetNodePath(node)
        return node

    grid = add("G", 0, "IjkGrid")
    for name, kind in (("PORO", "ContinuousProperty"), ("PERM", "ContinuousProperty"),
                       ("FACIES", "CategoricalProperty")):
        add(name, grid, kind)
    add("BW", grid, "BlockedWellbore", trajectoryUuid=UUID["T"])
    well = add("W", 0, "Wellbore")
    add("T", well, "Trajectory")
    for frame_name, channels in (("F1", ("GR", "RHOB")), ("F2", ("NPHI",))):
        frame = add(frame_name, well, "Frame")
        for channel in channels:
            add(channel, frame, "ContinuousProperty")
    collection = add("C", 0, "Collection")
    for surface in ("S1", "S2"):
        add(surface, collection, "TriangulatedSet")
    return Tree(assembly), paths


class MultiView:
    """The views of the session: ids, kinds, titles and ParaView views."""

    def __init__(self, journal, view_ids, kinds=None):
        self.journal, self.ids = journal, list(view_ids)
        self.kinds = dict(kinds or {})
        self.pv_views = {view_id: SimpleNamespace(name=view_id, Representations=[], CameraPosition=[0.0, 0.0, 1.0])
                         for view_id in view_ids}

    def view_ids(self):
        return list(self.ids)

    def kind_of(self, view_id):
        return self.kinds.get(view_id, "render")

    def title_of(self, view_id):
        return f"3D view {view_id.rsplit('_', 1)[-1]}"

    def get_pv_view(self, view_id):
        return self.pv_views.get(view_id)


class PanelTrees:
    """The panels' trees (app/scene/panel_trees): who uses what, as a test
    sets it; what is taken in and let go journaled."""

    def __init__(self, journal):
        self.journal, self.used_by, self.views_users = journal, {}, []

    def add_views(self, users):
        self.views_users.append(users)

    def users(self, paths, exclude=None):
        found = []
        for users in self.views_users:
            found += [view_id for view_id in users(set(paths)) if view_id != exclude]
        found += [view_id for view_id, used in self.used_by.items() if view_id != exclude and set(used) & set(paths)]
        return found

    def kind_of(self, view_id):
        return "compare" if str(view_id).startswith("compare") else None

    def title(self, kind, view_id):
        return f"Statistics ({kind})"

    def take(self, kind, view_id, paths):
        self.journal.append(("take", kind, view_id, list(paths)))

    def prune(self, paths):
        self.journal.append(("prune", list(paths)))


class Eyes:
    """The eye service (app/scene/eyes): what it is asked, journaled."""

    def __init__(self, journal):
        self.journal = journal

    def apply(self, view_id, paths=None):
        self.journal.append(("eyes.apply", view_id, list(paths or [])))

    def on_watch(self, view_id, paths=None):
        self.journal.append(("eyes.on_watch", view_id, list(paths or [])))

    def invalidate(self):
        self.journal.append(("eyes.invalidate",))

    def forget(self, view_id):
        self.journal.append(("eyes.forget", view_id))


class Activation:
    """The active nodes (app/scene/activation): what it is told, journaled."""

    def __init__(self, journal):
        self.journal = journal

    def ticked(self, view_id, paths):
        self.journal.append(("activation.ticked", view_id, list(paths)))

    def unloaded(self, paths):
        self.journal.append(("activation.unloaded", list(paths)))

    def values_update(self, view_id):
        self.journal.append(("activation.values_update", view_id))


class Source:
    """The active data source: the rows a store holds (`store`), the reader's
    collection."""

    def __init__(self, journal):
        self.journal, self.store = journal, set()
        self.collection = SimpleNamespace(name="the collection")

    def store_paths(self, paths):
        return {path for path in paths if path in self.store}

    def get_source(self):
        return SimpleNamespace(name="the reader", GetClientSideObject=lambda: SimpleNamespace(
            GetOutputDataObject=lambda port: self.collection))


def core(monkeypatch, journal=None, **seed):
    """A fake core over the world's tree, the two views live and framed on
    nothing yet; `seed` seeds the state."""
    journal = journal if journal is not None else Journal()
    monkeypatch.setattr(per_view_state, "_LIVE", set(VIEWS))
    monkeypatch.setattr(per_view_state, "FRAMED", set())
    the_tree, paths = tree()
    state = State(journal, fespp_render_panels=[{"id": view_id} for view_id in VIEWS],
                  fespp_active_panel_id=VIEWS[0], **seed)
    ctx = SimpleNamespace(blockscope_scenes={}, grid_isolates={}, grid_hide_nan={}, load_generation=0,
                          assembly_index=SimpleNamespace(refresh=lambda: journal.append(("index.refresh",)),
                                                         datasets=lambda selector: []),
                          view_busy=lambda key, views, busy: journal.append(("view_busy", key, list(views), busy)))
    multi_view = MultiView(journal, VIEWS)
    world = SimpleNamespace(
        journal=journal, paths=paths, state=state, controller=Controller(journal), ctx=ctx, tree=the_tree,
        lifecycle=Lifecycle(log=lambda text: journal.append(("log", text))), views=multi_view,
        server=SimpleNamespace(context=ctx), collector="the collector", etp_connector="the ETP connector",
        active_data_source=Source(journal), source_registry=SimpleNamespace(shared_source=lambda: "the reader"),
        view_resources=SimpleNamespace(rebind_clone_inputs=lambda: journal.append(("rebind_clone_inputs",))),
        selector=SimpleNamespace(sync_wellheads=lambda ids, view=None, view_id="": journal.append(
            ("sync_wellheads", list(ids), getattr(view, "name", view), view_id)), wellheads=lambda: []),
        scheduler=Scheduler(journal), eyes=Eyes(journal), activation=Activation(journal),
        selection=SimpleNamespace(forget_picks=lambda: journal.append(("forget_picks",)), extracts={}),
        panel_trees=PanelTrees(journal))
    world.multi_view = lambda: world.views
    return world


def run_steps_by_hand(monkeypatch):
    """engine/progressive_load.run_steps with no clock and its pauses one
    step of a task run by hand (`Tasks`)."""
    monkeypatch.setattr(progressive_load, "run_steps", functools.partial(
        _RUN_STEPS, clock=lambda: 0.0, pause=_one_step))


_RUN_STEPS = progressive_load.run_steps


def tasks(monkeypatch):
    """The tasks the units start, run by hand (`Tasks`): asyncio's
    `ensure_future` and `sleep` with them."""
    started = Tasks(monkeypatch)
    monkeypatch.setattr(asyncio, "ensure_future", started.create_task)
    return started


def temp_dir(monkeypatch, folder):
    """engine/io/temp_dir without its side effect: the session's temp folder `folder`."""
    module = types.ModuleType("fesviz.engine.io.temp_dir")
    module.temp_dir = str(folder)
    monkeypatch.setitem(sys.modules, "fesviz.engine.io.temp_dir", module)
