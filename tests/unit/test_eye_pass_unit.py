"""The eye pass of a 3D view (units/eye_pass) over the fake world of
tests/unit/fake_load_family: its calls, its event and its hook keep their
names; a property's eye colours its grid and shows it once opened; one
colouring eye per grid, the last opened; one log per wellbore, a frame left
without a log closing; a colour eye closed gives the grid its solid colour
back; the memo spares a second read while the eye stays open; the subsets
of a grid take its colour when they hold it; a formula colours by its own
array; the codes and where a block holds its array; the isolates, the masks
and the extracts follow; a Globe view shows its wait and hides the
wellheads; a closed view forgets its eyes; a view closing or without its
scene is left alone; the time-depth columns follow and a view is framed
once."""
from types import SimpleNamespace

import pytest

from fesviz.app.views import per_view_state
from fesviz.engine import categorical_palette
from fesviz.engine import derived_props
from fesviz.engine import etp_debug
from fesviz.engine import node_facts
from fesviz.engine import source_resolver
from fesviz.units.eye_pass import EyePass
from tests.unit import fake_load_family as family
from tests.unit.fake_slicer_family import lent


def make_eye_pass(core, **lent_names):
    """The unit under test as boot makes it (what it is lent, by name)."""
    return EyePass(core, **lent_names)


class Scene:
    """A 3D view's composite: the blocks shown, the colours set, each call journaled."""

    def __init__(self, journal, view_id):
        self.journal, self.view_id, self.visible = journal, view_id, set()

    def begin_bar_gesture(self):
        self.journal.append(("bar", self.view_id, "begin"))

    def end_bar_gesture(self):
        self.journal.append(("bar", self.view_id, "end"))

    def set_color(self, selector, name, assoc=None, label=None, categories=None, categories_note=None):
        self.journal.append(("set_color", self.view_id, selector, name, assoc, label, categories, categories_note))

    def visible_selectors(self):
        return set(self.visible)

    def set_visible_many(self, show, hide):
        self.journal.append(("set_visible_many", self.view_id, sorted(show), sorted(hide)))
        self.visible = (self.visible | set(show)) - set(hide)

    def shown_selectors(self):
        return set(self.visible)


LENT = ("codes_mask_sync", "derived_gc", "extract_colour", "globe_refresh_marks", "publish_session_rows",
        "push_array_label", "push_colormap_state", "push_timereal_state", "refresh_values", "settle_isolate",
        "sync_panel_tree_eyes")


@pytest.fixture
def world(monkeypatch):
    """The world, both views with a scene, the unit made; the arrays the
    eyes resolve to are `world.arrays` ({path: (association, name)})."""
    world = family.core(monkeypatch)
    journal = world.journal
    world.ctx.blockscope_scenes = {view_id: Scene(journal, view_id) for view_id in family.VIEWS}
    world.arrays = {world.paths[name]: ("CELLS", name) for name in ("PORO", "PERM", "FACIES")}
    world.arrays.update({world.paths[name]: ("POINTS", name) for name in ("GR", "RHOB", "NPHI")})
    world.codes, world.held, world.content, world.globes, world.subsets = {}, {}, ("file", 1), {}, {}

    def resolve(registry, tree, rep_path, path, realization_idx=None):
        journal.append(("resolve", path, realization_idx))
        assoc, name = world.arrays.get(path, (None, None))
        return assoc, name, "the source"
    monkeypatch.setattr(source_resolver, "resolve_array_for_path", resolve)
    monkeypatch.setattr(categorical_palette, "held_array", lambda dataset, name, assoc: (
        (name, world.held[name]) if name in world.held else (None, assoc)))
    monkeypatch.setattr(categorical_palette, "categories_for", lambda tree, rep_path, name, source, assoc, reader=None,
                        datasets=(): world.codes.get(name, (None, "")))
    monkeypatch.setattr(etp_debug, "etp_debug", lambda text: None)
    world.eye_driven_colors = {}
    lendings = {name: lent(journal, name) for name in LENT}
    lendings.update(
        derived_array_name=lambda path: "ƒ " + derived_props.parse_path(path)[1],
        derived_rep_paths=lambda rep_path: list(world.subsets.get(rep_path, [])),
        derived_resolved=lent(journal, "derived_resolved", ("CELLS", "derived__x")),
        eye_driven_colors=world.eye_driven_colors, frame_first=lent(journal, "frame_first", True),
        globe_scene=lambda view_id: world.globes.get(view_id), loaded_content=lambda: world.content,
        property_label=lambda path: world.tree.find_title(world.tree.find_node_id(path)),
        real_idx_for=lambda view_id, path: None,
        rep_path_of=lambda path: node_facts.rep_path_for(world.tree, path),
        sync_isolate_colour=lent(journal, "sync_isolate_colour", False))
    world.unit = make_eye_pass(world, **lendings)
    journal.clear()
    return world


def paths(world, *names):
    return [world.paths[name] for name in names]


def eyes(world, view_id="view_1"):
    return getattr(world.state, f"visible_paths__{view_id}", None)


def colours(world):
    return [entry[2:] for entry in world.journal if entry[0] == "set_color"]


def resolved(world):
    return [entry[1] for entry in world.journal if entry[0] == "resolve"]


def called(world, name):
    return [args for lent_name, args, _kwargs in world.journal.of("lent") if lent_name == name]


def test_its_calls_its_event_and_its_hook_keep_their_names(world):
    assert EyePass.controllers == ("on_eye_changed", "on_eye_watch")
    assert EyePass.events == (("view_closed", "_forget_eyes_of"),)
    assert callable(world.ctx.wellheads_follow)
    world.controller.on_eye_changed("view_1", paths(world, "G"))
    world.controller.on_eye_watch("view_2", paths(world, "S1"))
    assert world.journal == [("eyes.apply", "view_1", paths(world, "G")),
                             ("eyes.on_watch", "view_2", paths(world, "S1"))]


def test_a_property_eye_colours_its_grid_and_shows_it_once_opened(world):
    world.unit.run("view_1", paths(world, "PORO"))
    grid = world.paths["G"]
    assert eyes(world) == paths(world, "PORO", "G"), "a property eye just opened shows its grid"
    assert colours(world) == [(grid, "PORO", "CELLS", "PORO", None, "")]
    assert ("set_visible_many", "view_1", [grid], []) in world.journal
    assert world.eye_driven_colors == {"view_1": {grid: world.paths["PORO"]}}
    assert world.journal[0] == ("bar", "view_1", "begin") and ("bar", "view_1", "end") in world.journal
    for name in ("push_array_label", "push_colormap_state", "push_timereal_state", "refresh_values",
                 "publish_session_rows"):
        assert called(world, name) == [("view_1",)], name
    assert called(world, "sync_panel_tree_eyes") == [()] and called(world, "derived_gc") == [()]
    assert ("activation.values_update", "view_1") in world.journal
    world.state["visible_paths__view_1"] = paths(world, "PORO")
    world.unit.run("view_1", paths(world, "PORO"))
    assert eyes(world) == paths(world, "PORO"), "a grid closed later stays closed"


def test_one_colouring_eye_per_grid_the_last_opened(world):
    world.unit.run("view_1", paths(world, "PORO", "G", "PERM"))
    assert eyes(world) == paths(world, "G", "PERM"), "the loser's chip closes"
    assert colours(world) == [(world.paths["G"], "PERM", "CELLS", "PERM", None, "")]


def test_one_log_per_wellbore_and_a_frame_left_without_a_log_closes(world):
    world.unit.run("view_1", paths(world, "F1", "GR", "F2", "NPHI"))
    assert eyes(world) == paths(world, "F2", "NPHI")
    assert colours(world) == [(world.paths["NPHI"], "NPHI", "POINTS", "NPHI", None, "")], "the channel is the block"
    assert ("set_visible_many", "view_1", paths(world, "NPHI"), []) in world.journal


def test_a_colour_eye_closed_gives_the_grid_its_solid_colour_back(world):
    world.unit.run("view_1", paths(world, "G", "PORO"))
    world.journal.clear()
    world.unit.run("view_1", paths(world, "G"))
    assert colours(world) == [(world.paths["G"], "", None, None, None, None)]
    assert world.eye_driven_colors == {"view_1": {}}


def test_the_memo_spares_a_second_read_while_the_eye_stays_open(world):
    world.unit.run("view_1", paths(world, "G", "PORO"))
    world.unit.run("view_1", paths(world, "G", "PORO"))
    assert resolved(world) == paths(world, "PORO")
    world.unit.run("view_1", paths(world, "G"))
    world.unit.run("view_1", paths(world, "G", "PORO"))
    assert resolved(world) == paths(world, "PORO", "PORO"), "an eye closed is resolved anew"
    world.content = ("file", 2)
    world.unit.run("view_1", paths(world, "G", "PORO"))
    assert resolved(world) == paths(world, "PORO", "PORO", "PORO"), "another file read, another memo"


def test_the_subsets_of_a_grid_take_its_colour_when_they_hold_it(world):
    world.subsets[world.paths["G"]] = paths(world, "BW")
    world.unit.run("view_1", paths(world, "G", "PORO"))
    assert colours(world)[1] == (world.paths["BW"], "PORO", "CELLS", "PORO", None, "")
    assert world.eye_driven_colors["view_1"][world.paths["BW"]] == world.paths["PORO"]
    world.journal.clear()
    faces = SimpleNamespace(GetCellData=lambda: SimpleNamespace(GetArray=lambda name: None), GetPointData=lambda: None)
    world.ctx.assembly_index.datasets = lambda selector: [(faces, 3)] if selector == world.paths["BW"] else []
    world.unit.run("view_1", paths(world, "G", "PERM"))
    assert [entry[0] for entry in colours(world)] == [world.paths["G"], world.paths["BW"]], \
        "a subset read without the array keeps its own colour"
    assert colours(world)[1] == (world.paths["BW"], "", None, None, None, None)


def test_a_formula_colours_its_grid_by_its_own_array(world):
    world.subsets[world.paths["G"]] = paths(world, "BW")
    formula = derived_props.path_for(world.paths["G"], "x")
    world.unit.run("view_1", [world.paths["G"], formula])
    assert colours(world) == [(world.paths["G"], "derived__x", "CELLS", "ƒ x", None, "")]
    assert called(world, "derived_resolved") == [("view_1", formula, True)]
    world.unit.run("view_1", [world.paths["G"], formula])
    assert called(world, "derived_resolved")[-1] == ("view_1", formula, False), "no longer just opened"
    assert resolved(world) == []


def test_the_codes_and_where_a_block_holds_its_array(world):
    world.codes["FACIES"] = ({"codes": [0, 1]}, "")
    world.held["FACIES"] = "POINTS"
    dataset = SimpleNamespace(name="a dataset")
    world.ctx.assembly_index.datasets = lambda selector: [(dataset, 0)]
    world.unit.run("view_1", paths(world, "G", "FACIES"))
    assert colours(world) == [(world.paths["G"], "FACIES", "POINTS", "FACIES", {"codes": [0, 1]}, "")]


def test_the_isolates_the_masks_and_the_extracts_follow(world):
    isolate, other = SimpleNamespace(name="isolate"), SimpleNamespace(name="other view's")
    world.ctx.grid_isolates = {("view_1", world.paths["G"]): isolate, ("view_2", world.paths["G"]): other}
    world.selection.extracts["view_1"] = ["extract 1"]
    world.unit.run("view_1", paths(world, "G", "PORO"))
    scene = world.ctx.blockscope_scenes["view_1"]
    assert called(world, "sync_isolate_colour") == [(isolate, world.paths["G"], scene)]
    assert called(world, "settle_isolate") == [("view_1", world.paths["G"], world.paths["G"], scene)]
    assert called(world, "codes_mask_sync") == [("view_1",)]
    assert called(world, "extract_colour") == [("extract 1",)]


def test_a_globe_view_shows_its_wait_and_hides_the_wellheads(world):
    heads = [SimpleNamespace(view_id="view_1", node_id=world.tree.find_node_id(world.paths["T"]),
                             set_visible=lambda shown: world.journal.append(("head", shown)))]
    world.selector.wellheads = lambda: heads
    world.unit.run("view_1", paths(world, "T"))
    assert ("head", True) in world.journal, "drawn in a plain view"
    world.globes["view_1"] = "the Earth"
    world.journal.clear()
    world.unit.run("view_1", paths(world, "T"))
    assert world.journal[:2] == [("view_busy", "eye:view_1", ["view_1"], True), ("flush",)]
    assert world.journal[-2:] == [("view_busy", "eye:view_1", [], False), ("flush",)]
    assert ("head", False) in world.journal, "never on the Earth"


def test_a_closed_view_forgets_its_eyes(world):
    world.unit.run("view_2", paths(world, "G", "PORO"))
    world.lifecycle.emit("view_closed", vid="view_2")
    assert "view_2" not in world.eye_driven_colors and ("eyes.forget", "view_2") in world.journal
    world.journal.clear()
    world.unit.run("view_2", paths(world, "PORO"))
    assert eyes(world, "view_2") == paths(world, "PORO", "G"), "its next eyes are new ones"


def test_a_view_closing_or_without_its_scene_is_left_alone(world):
    per_view_state._LIVE.discard("view_2")
    world.unit.run("view_2", paths(world, "G"))
    assert world.journal == []
    del world.ctx.blockscope_scenes["view_1"]
    world.unit.run("view_1", paths(world, "G", "PORO"))
    assert world.journal.of("frame") == [([],)] and colours(world) == []
    assert called(world, "refresh_values") == [("view_1",)], "the cards follow all the same"


def test_the_time_depth_columns_follow_and_a_view_is_framed_once(world):
    pins = []
    world.ctx.time_depth_pins_refresh = pins.append
    world.unit.run("view_1", paths(world, "G"))
    world.unit.run("view_1", paths(world, "G", "PORO"))
    assert pins == ["view_1", "view_1"] and called(world, "globe_refresh_marks") == [("view_1",), ("view_1",)]
    assert called(world, "frame_first") == [("view_1",)] and per_view_state.FRAMED == {"view_1"}
