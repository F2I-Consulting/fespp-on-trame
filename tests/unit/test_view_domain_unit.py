"""Depth or time per 3D view (units/view_domain) over a fake session: what the
client and the application call keep their names; the domains the data
holds offer the switch; an empty view takes the domain of the first objects
ticked; in depth an object in time is drawn converted with the active model,
without one it stays undrawn and a box offers the model's view or time; in
time an object in depth stays undrawn and a box offers depth; a row of the
Seismic tree is never converted; a row's tag keeps an object in its own
domain and back; the model gone, what it converted goes back; an object
unticked goes back; a switch frames a view once; a closed view forgets its
choice; a document's blocks kept in their own domain; the CRS of a view is its
domain's; an object read by its tick tells the tree on screen."""
from types import SimpleNamespace

import pytest

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.views import per_view_state
from fesviz.engine.tree import Tree
from fesviz.units.view_domain import ViewDomain, in_depth_question, in_time_question, no_model_question
from tests.unit.fake_assembly import FakeDataAssembly


class State:
    """A trame state: names read and written at once, as attributes or as
    items (None when never written), every write kept in `writes`; `change`
    keeps who follows which keys, in order, and `fire(**changes)` writes them
    and runs their followers with the whole state, as a flush does."""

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

    def __enter__(self):
        return self

    def __exit__(self, *_exception):
        self.flush()

    def flush(self):
        self.writes.append("<flush>")

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function))
            return function
        return bind

    def fire(self, **changes):
        self.values.update(changes)
        for keys, function in list(self.watchers):
            if set(keys) & set(changes):
                function(**self.values)


class Controller:
    """A trame controller: `set(name)` binds a function, read back as an
    attribute; the application's own calls are kept in `calls`."""

    def __init__(self):
        object.__setattr__(self, "calls", [])

    def set(self, name):
        def bind(function):
            object.__setattr__(self, name, function)
            return function
        return bind

    def bound(self):
        return sorted(name for name in vars(self) if name != "calls")

    def select_paths(self, paths):
        self.calls.append(("select_paths", list(paths)))

    def nav_reset(self, view_id):
        self.calls.append(("nav_reset", view_id))

    def open_time_depth(self):
        self.calls.append(("open_time_depth",))


class Scheduler:
    """The render scheduler: the views marked, the flushes, and the flush
    listeners run with the views marked since the last flush."""

    def __init__(self):
        self.listeners, self.marked, self.calls = [], [], []

    def add_flush_listener(self, listener):
        self.listeners.append(listener)

    def mark_dirty(self, view_id):
        self.calls.append(("mark_dirty", view_id))
        if view_id not in self.marked:
            self.marked.append(view_id)

    def flush(self):
        self.calls.append(("flush",))
        marked, self.marked = self.marked, []
        for listener in list(self.listeners):
            listener(marked)


class MultiView:
    """The 3D views open, and their render views."""

    def __init__(self, *view_ids, pv_views=None):
        self.ids, self.pv_views = list(view_ids), dict(pv_views or {})

    def view_ids(self):
        return list(self.ids)

    def get_pv_view(self, view_id):
        return self.pv_views.get(view_id)


class Assembly(FakeDataAssembly):
    """A vtkDataAssembly: `GetChildNodes(node, True)` gives every node under it."""

    def GetChildNodes(self, node_id, recursive=False):
        children = super().GetChildNodes(node_id)
        if not recursive:
            return children
        return [node for child in children for node in [child, *self.GetChildNodes(child, True)]]


class Scene:
    """A view's scene as the domain sets it, and what it draws."""

    def __init__(self, shown=()):
        self.shown, self.reconciled = list(shown), 0
        self.vdomain, self.converted, self.convert_cube = None, None, None

    def shown_selectors(self):
        return list(self.shown)

    def reconcile(self):
        self.reconciled += 1


def _tree():
    """A surface in depth (top, its property poro), one in time (twt, its
    property amp), a lattice grid in time in its container — the Seismic
    tree: box, cube and its velocity vel —, a wellbore holding a trajectory in
    depth: the tree and {name: path}."""
    assembly = Assembly()
    paths, nodes = {}, {}
    for name, parent, kind, domain in (("top", None, "Grid2d", "depth"), ("poro", "top", "ContinuousProperty", None),
                                       ("twt", None, "Grid2d", "time"), ("amp", "twt", "ContinuousProperty", None),
                                       ("box", None, "GridContainer", None), ("cube", "box", "IjkGrid", "time"),
                                       ("vel", "cube", "ContinuousProperty", None), ("well", None, "Wellbore", None),
                                       ("traj", "well", "Trajectory", "depth")):
        attributes = {"title": name, "type": kind, **({"vdomain": domain} if domain else {})}
        nodes[name] = assembly.add_node_with_attrs(f"_{name}", nodes.get(parent, 0), **attributes)
        paths[name] = assembly.GetNodePath(nodes[name])
    tree = Tree(None)
    tree.set_tree(assembly)
    tree.lattice_rows = frozenset([paths["box"]])
    return tree, paths


@pytest.fixture
def session(monkeypatch):
    """The domains of view_1 (drawing `top`, its scene) and view_2 (no
    scene), the active model's key in `world.key`: `make(ask=True)` makes the
    unit and hands (core, paths, world); `world.asked` the boxes asked."""
    monkeypatch.setattr(per_view_state, "FRAMED", set())

    def make(ask=True, shown=("top",)):
        tree, paths = _tree()
        world = SimpleNamespace(key="tdl:1", asked=[], crs=[], lazy=[], settled=[], card_views=set(),
                                scene=Scene([paths[name] for name in shown]))
        state = State(selected_paths=[paths[name] for name in shown], assembly_xml="",
                      visible_paths__view_1=[paths[name] for name in shown])
        ctx = SimpleNamespace(time_depth_cube_key=lambda: world.key, blockscope_scenes={"view_1": world.scene},
                              time_depth_card_views=lambda: world.card_views)
        core = SimpleNamespace(state=state, controller=Controller(), ctx=ctx, tree=tree, lifecycle=Lifecycle(),
                               scheduler=Scheduler(), multi_view=lambda: MultiView("view_1", "view_2"))
        ViewDomain(core, detect_crs=lambda domain, codeless: world.crs.append((domain, codeless)) or f"crs {domain}",
                   publish_lazy_read=lambda: world.lazy.append(True),
                   occupancy=SimpleNamespace(settle=lambda view_id, rep: world.settled.append((view_id, rep))),
                   ask=(lambda question, *answers: world.asked.append((question, answers))) if ask else None)
        return core, paths, world

    return make


def _tick(core, view_id, *paths):
    """`paths` ticked in the data tree of `view_id`, as tick_question tells it."""
    core.state.fire(selected_paths=list(core.state.selected_paths or []) + list(paths))
    core.ctx.view_domain_tick(view_id, list(paths))


# ---- the names -----------------------------------------------------------------------

def test_what_the_client_and_the_application_call_keep_their_names(session):
    core, _paths, _world = session()
    assert core.controller.bound() == ["view_domain", "view_domain_object"]
    assert [keys for keys, _function in core.state.watchers] == [("selected_paths",), ("assembly_rev", "lazy_rev")]
    assert [len(core.lifecycle.subscribers(event)) for event in EVENTS] == [1, 0, 0, 0, 0]
    hooks = {"attach_view_domain", "view_crs", "domain_crs", "view_domain_tick", "view_domain_own",
             "view_domain_keep_own", "view_domain_of", "view_domain_set", "domain_of_path"}
    assert hooks <= set(vars(core.ctx)) and len(core.ctx.time_depth_law_listeners) == 1
    assert core.state.ui_vdomains == [] and core.state.writes == ["ui_vdomains"]


def test_the_domains_the_data_holds_offer_the_switch(session):
    core, _paths, _world = session()
    core.state.fire(assembly_rev=1)
    assert core.state.ui_vdomains == ["depth", "time"]
    writes = len(core.state.writes)
    core.state.fire(lazy_rev=1)
    assert len(core.state.writes) == writes, "the same domains again write nothing"


# ---- a tick --------------------------------------------------------------------------

def test_an_empty_view_takes_the_domain_of_the_first_objects_ticked(session):
    core, paths, world = session(shown=())
    _tick(core, "view_1", paths["amp"])
    assert core.state.ui_vdomain__view_1 == "time" and core.ctx.view_domain_of("view_1") == "time"
    assert world.asked == [] and world.scene.vdomain == "time"
    assert ("nav_reset", "view_1") not in core.controller.calls, "it draws nothing yet: nothing to frame"


def test_the_model_s_view_working_in_an_empty_view_keeps_its_domain(session):
    core, paths, world = session(shown=())
    world.card_views = {"view_1"}
    _tick(core, "view_1", paths["amp"])
    assert core.ctx.view_domain_of("view_1") == "depth"
    assert core.state.converted_paths__view_1 == [paths["twt"]]


def test_in_depth_an_object_in_time_is_drawn_converted_with_the_active_model(session):
    core, paths, world = session()
    _tick(core, "view_1", paths["amp"])
    assert core.state.converted_paths__view_1 == [paths["twt"]]
    assert world.scene.converted == {paths["twt"]} and world.scene.convert_cube == "tdl:1"
    assert world.scene.vdomain == "depth" and world.asked == []
    assert ("mark_dirty", "view_1") in core.scheduler.calls and core.scheduler.calls[-1] == ("flush",)
    # the other view converts it too, for the day its eye opens on it
    other = Scene()
    core.ctx.attach_view_domain("view_2", other)
    assert other.converted == {paths["twt"]} and other.vdomain == "depth"


def test_without_a_model_it_stays_undrawn_and_the_box_offers_the_model_s_view_or_time(session):
    core, paths, world = session()
    world.key = ""
    _tick(core, "view_1", paths["amp"])
    assert core.state.undrawn_paths__view_1 == sorted([paths["amp"], paths["twt"]])
    assert not core.state.converted_paths__view_1
    (question, (open_view, cancel, to_time)), = world.asked
    assert question == no_model_question(1) and cancel is None
    open_view()
    assert core.controller.calls[-1] == ("open_time_depth",)
    to_time()
    assert core.ctx.view_domain_of("view_1") == "time" and core.state.ui_vdomain__view_1 == "time"


def test_in_time_an_object_in_depth_stays_undrawn_and_the_box_offers_depth(session):
    core, paths, world = session(shown=("twt",))
    core.controller.view_domain("view_1", "time")
    world.asked.clear()
    _tick(core, "view_1", paths["poro"], paths["top"])
    (question, (to_depth, cancel)), = world.asked
    assert question == in_time_question(1) and cancel is None, "counted by object"
    assert paths["poro"] in core.state.fixed_paths__view_1, "nothing in depth is converted to time"
    to_depth()
    assert core.ctx.view_domain_of("view_1") == "depth"


def test_a_row_of_the_seismic_tree_is_never_converted(session):
    core, paths, world = session()
    _tick(core, "view_1", paths["vel"])
    assert not core.state.converted_paths__view_1
    assert set(core.state.fixed_paths__view_1) == {paths["vel"], paths["cube"], paths["box"]}
    (question, (to_time, cancel)), = world.asked
    assert question == in_depth_question(1) and cancel is None
    core.controller.view_domain_object(paths["vel"], "view_1")
    assert not core.state.converted_paths__view_1, "its tag is no button"
    to_time()
    # in time it is drawn, and the surface in depth is not
    assert core.ctx.view_domain_of("view_1") == "time" and core.state.fixed_paths__view_1 == [paths["top"]]


def test_a_tag_keeps_an_object_in_its_own_domain_and_brings_it_back(session):
    core, paths, _world = session()
    _tick(core, "view_1", paths["amp"])
    core.controller.view_domain_object(paths["amp"], "view_1")
    assert core.state.converted_paths__view_1 == [] and core.ctx.view_domain_own("view_1") == [paths["twt"]]
    assert paths["amp"] in core.state.undrawn_paths__view_1
    core.controller.view_domain_object(paths["amp"], "view_1")
    assert core.state.converted_paths__view_1 == [paths["twt"]] and core.ctx.view_domain_own("view_1") == []


def test_the_model_gone_what_it_converted_goes_back_and_comes_with_the_next(session):
    core, paths, world = session()
    _tick(core, "view_1", paths["amp"])
    world.key = ""
    core.ctx.time_depth_law_listeners[0]()
    assert core.state.converted_paths__view_1 == [] and world.scene.convert_cube == ""
    world.key = "tdl:2"
    core.ctx.time_depth_law_listeners[0]()
    assert core.state.converted_paths__view_1 == [paths["twt"]] and world.scene.convert_cube == "tdl:2"


def test_an_object_unticked_goes_back_to_its_own_domain(session):
    core, paths, _world = session()
    _tick(core, "view_1", paths["amp"])
    core.state.fire(selected_paths=[paths["top"]], visible_paths__view_1=[paths["top"]])
    assert core.state.converted_paths__view_1 == [] and not core.state.undrawn_paths__view_1


def test_a_switch_keeps_the_camera_and_frames_a_view_once(session):
    core, _paths, world = session()
    core.controller.view_domain("view_1", "time")
    assert core.controller.calls.count(("nav_reset", "view_1")) == 1
    assert per_view_state.FRAMED == {"view_1"} and world.scene.reconciled == 1
    core.controller.view_domain("view_1", "depth")
    core.controller.view_domain("view_1", "sideways")
    assert core.controller.calls.count(("nav_reset", "view_1")) == 1 and world.scene.vdomain == "depth"


def test_a_closed_view_forgets_its_choice_and_a_document_keeps_its_own(session):
    core, paths, _world = session()
    core.ctx.view_domain_set("view_2", "time")
    core.state.ui_vdomain__view_2 = "depth"
    assert core.ctx.view_domain_of("view_2") == "time", "its own choice first"
    core.lifecycle.emit("view_closed", vid="view_2")
    assert core.ctx.view_domain_of("view_2") == "depth"
    _tick(core, "view_1", paths["amp"])
    core.ctx.view_domain_keep_own("view_1", [paths["twt"]])
    assert core.ctx.view_domain_own("view_1") == [paths["twt"]] and core.state.converted_paths__view_1 == []


def test_the_crs_of_a_view_is_its_domain_s(session):
    core, paths, world = session()
    core.ctx.view_domain_set("view_1", "time")
    assert core.ctx.view_crs("view_1") == "crs time" and core.ctx.domain_crs("depth") == "crs depth"
    assert world.crs == [("time", True), ("depth", True)]
    assert core.ctx.domain_of_path(paths["poro"]) == "depth" and core.ctx.domain_of_path("") is None


def test_an_object_read_by_its_tick_tells_the_tree_on_screen(session):
    core, paths, world = session()
    core.state.assembly_xml = '<data><_top vdomain="depth"/><_twt/></data>'
    _tick(core, "view_1", paths["poro"])
    assert world.lazy == []
    _tick(core, "view_1", paths["amp"])
    assert world.lazy == [True]
