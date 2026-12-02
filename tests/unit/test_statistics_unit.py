"""The Statistics view's server side (units/statistics) over a fake session:
what the view calls and follows keeps its names and its widget's keys start
empty; opening the view registers its cross-plot and builds its tree, closing
it empties what it computed; the selection takes uids and the tree's eyes
follow it, unless a tick is asking; a refresh lands on the first kind, flags
each kind's baseline and computes the tab shown, a failed one empties the
matrix and says so; a read the tree asks is born hidden, one that cannot come
fails at once; a load cycle settles what waits and says what never came; the
tree scrubs what is no longer read, or says it could not be built; an axis
picked redraws the cross-plot alone, a sort the rows already computed; the
extracts are rows of the tree named with their view; "Stats" adds a property;
a 3D view's cuts read its rows again once quiet; another file drops a
question.

The value reads of engine/compare_dispatch are faked (`_engine`): what is
pinned here is what the unit does with them."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.core.state_registry import COMPARE_DIST_OPTS, COMPARE_PAYLOAD
from fesviz.engine import compare_dispatch
from fesviz.engine import compare_matrix
from fesviz.engine import compare_rows
from fesviz.engine import compare_tree
from fesviz.engine import derived_props
from fesviz.engine import stats_supports
from fesviz.engine import vtk_log
from fesviz.units.statistics import Statistics
from tests.unit.test_compare_rows import _tree


class _State:
    """A trame state: names read and written at once, as attributes or as
    items, every write kept in `writes`; `change` keeps who watches which
    keys, in order; `is_dirty` says the names in `dirty`."""

    def __init__(self, **values):
        self.__dict__.update(values, watchers=[], writes=[], dirty=set())

    def __setattr__(self, key, value):
        self.writes.append(key)
        self.__dict__[key] = value

    def __setitem__(self, key, value):
        setattr(self, key, value)

    def __getitem__(self, key):
        return self.__dict__.get(key)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function))
            return function
        return bind

    def is_dirty(self, key):
        return key in self.dirty

    def watcher(self, *keys):
        """The function watching exactly `keys`."""
        return next(function for watched, function in self.watchers if watched == keys)


class _Controller:
    """A trame controller as a unit uses it: `set(name)` binds a function,
    read back as an attribute; a name nothing bound is a call kept in
    `calls`."""

    def __init__(self):
        self.__dict__.update(bound={}, calls=[])

    def set(self, name):
        def bind(function):
            self.bound[name] = function
            return function
        return bind

    def __getattr__(self, name):
        if name in self.bound:
            return self.bound[name]
        return lambda *args, **kwargs: self.calls.append((name,) + args)


class _Views:
    """The view manager: the 3D view view_1; the Statistics view it opens is
    compare_1."""

    def __init__(self):
        self.opened = []

    def add_view(self, kind=None):
        self.opened.append(kind)
        return f"{kind}_1"

    def title_of(self, view_id):
        return "3D view 1" if view_id == "view_1" else view_id


class _Recipes:
    """The derived store: the formulas known, a stale one inactive."""

    def __init__(self):
        self.defs = {}

    def get(self, path):
        return self.defs.get(path)

    def active_paths(self):
        return [path for path, recipe in self.defs.items() if not recipe.get("stale")]

    def title(self, path):
        return f"F {self.defs[path]['name']}" if path in self.defs else ""

    def axis_caps(self, _tree, _path):
        return {"is_mr": False, "is_ts": False, "reals": []}


def _engine(monkeypatch, fail=False):
    """The matrix, the overlay and the cross-plot's seeds over what they are
    given: {name: [the paths of their items], ...} in `asked`; `fail`: the
    matrix raises."""
    asked = {}

    def matrix(*args, **_kwargs):
        if fail:
            raise ValueError("no values")
        items, baseline = args[3], args[4]
        asked.setdefault("matrix", []).append([item["path"] for item in items])
        rows = {item["uid"]: {"path": item["path"]} for item in items}
        return [{"keys": list(rows)}], rows, {"baseline": baseline}

    def dist_figure(_state, _tree_, _sources, items, options, _pending, cache=None, loaded=None):
        asked.setdefault("dist", []).append(([item["path"] for item in items], options["nbins"]))
        return None, {"traces": len(items)}

    def xplot_seeds(_state, _tree_, items, x_uid, _pending):
        asked.setdefault("xplot", []).append(x_uid)
        ys = [{"path": item["path"], "real": "1"} for item in items if item.get("xplot")]
        return {"x": x_uid, "xreal": None, "xts": None, "ys": ys, "skipped": ["W1 elsewhere"]}

    def blocks_from_rows(items, rows, baseline, sort_key, sort_asc):
        asked.setdefault("resort", []).append((sort_key, sort_asc))
        return [{"keys": sorted(rows, reverse=not sort_asc)}], {"sorted": sort_key}

    monkeypatch.setattr(compare_dispatch, "matrix", matrix)
    monkeypatch.setattr(compare_dispatch, "dist_figure", dist_figure)
    monkeypatch.setattr(compare_dispatch, "xplot_seeds", xplot_seeds)
    monkeypatch.setattr(compare_dispatch, "blocks_from_rows", blocks_from_rows)
    monkeypatch.setattr(compare_dispatch, "deltas_from_rows", lambda items, rows, baseline: {"to": baseline})
    monkeypatch.setattr(compare_dispatch, "csv_payload", lambda items, rows, baseline, kind: {"name": kind})
    return asked


def _session(monkeypatch, opened=True, labels=None):
    """The Statistics view over the assembly of test_compare_rows, its view
    compare_1 open when `opened`; the session reads PORO, PERM, the blocked
    wellbore W1 and the sub-representation North. What the view asks of other
    features is kept in `told`, what it asks of the engine in `asked`
    (`_engine`)."""
    tree, paths = _tree()
    asked = _engine(monkeypatch)
    recipes = _Recipes()
    monkeypatch.setattr(derived_props, "get_store", lambda: recipes)
    monkeypatch.setattr(vtk_log, "time", SimpleNamespace(sleep=lambda seconds: None))
    state = _State(selected_paths=[paths["poro"], paths["perm"], paths["w1"], paths["north"]],
                   ui_loaded_array_paths=[paths["poro"], paths["perm"]],
                   ui_loaded_rep_paths=[paths["w1"], paths["north"]], ui_compare_parts=[],
                   fespp_render_panels=[{"id": "view_1", "title": "3D view 1"}])
    views = _Views()
    told = SimpleNamespace(deferred=[], selections=[], added=[], crossplots=[], scheduled=[], refused=[])

    def defer(name, function, views=None):
        told.deferred.append((name, views))
        function()

    def property_or_note(path, what):
        if path in paths.values():
            return True
        told.refused.append((path, what))
        return False

    core = SimpleNamespace(
        state=state, controller=_Controller(), ctx=SimpleNamespace(), tree=tree, lifecycle=Lifecycle(),
        multi_view=lambda: views, source_registry=None, derived_store=recipes,
        batcher=SimpleNamespace(schedule=lambda key, function, delay=None: told.scheduled.append(
            (key, function, delay))))
    unit = Statistics(
        core, apply_selection=lambda paths_, **kwargs: told.selections.append((list(paths_), kwargs)),
        compare_add=told.added.append, defer=defer,
        drop_crossplot=lambda panel_id: told.crossplots.append(("drop", panel_id)),
        drop_xplot_figures=lambda panel_id: told.crossplots.append(("figures", panel_id)),
        drop_tick_question=lambda: told.crossplots.append(("question",)),
        property_label=lambda path: (labels or {}).get(path, ""), property_or_note=property_or_note,
        refresh_crossplot=lambda panel_id: told.crossplots.append(("refresh", panel_id)),
        register_crossplot=lambda panel_id: told.crossplots.append(("register", panel_id)),
        sync_compare_eyes=lambda: told.crossplots.append(("eyes",)))
    if opened:
        unit.open_compare()
    leaf = {real: synthetic for synthetic, real in unit.compare["path_map"].items()}
    return SimpleNamespace(unit=unit, core=core, state=state, call=core.controller, paths=paths, told=told,
                           views=views, recipes=recipes, leaf=leaf, asked=asked)


def _paths(session):
    return [item["path"] for item in session.unit.compare_items()]


# ---- the names --------------------------------------------------------------------

def test_what_the_view_calls_and_follows_keeps_its_names_and_its_keys_start_empty(monkeypatch):
    session = _session(monkeypatch, opened=False)
    assert sorted(session.call.bound) == ["add_to_stats", "compare_session_eye", "open_compare"]
    assert [keys for keys, _function in session.state.watchers] == [
        ("ui_loaded_array_paths", "ui_loaded_rep_paths"), ("ui_loading",), ("assembly_rev",), ("lazy_rev",),
        ("ui_cube_grid_rows",), ("ui_compare_parts", "fespp_render_panels", "ui_compare_tree_xml"),
        ("ui_compare_parts", "fespp_render_panels", "ui_active_realization_by_array_by_view",
         "ui_loaded_array_paths", "ui_loaded_rep_paths"), ("ui_per_view_time_pulse",)]
    assert session.core.lifecycle.subscribers("session_rows") == ["_session_rows_follow"]
    assert session.core.lifecycle.subscribers("view_cuts") == ["_on_view_cuts"]
    assert {key: session.state[key] for key in (
        "ui_compare_items", "ui_compare_kinds", "ui_compare_tab", "ui_compare_xplot_axes", "ui_compare_baseline",
        "ui_compare_chips", "ui_compare_blocks", "ui_compare_rows", "ui_compare_annotations", "ui_compare_deltas",
        "ui_compare_visible_metrics", "ui_compare_sort_key", "ui_compare_sort_asc", "ui_compare_dist_opts",
        "ui_compare_dist_figure", "ui_compare_dist_meta", "ui_compare_xplot_note", "ui_compare_note",
        "ui_compare_note_severity", "ui_compare_note_next", "ui_compare_tree_xml", "ui_compare_tree_tabs",
        "ui_compare_tree_families", "ui_compare_csv", "ui_compare_session_rows")} == {
        "ui_compare_items": [], "ui_compare_kinds": [], "ui_compare_tab": "", "ui_compare_xplot_axes": {},
        "ui_compare_baseline": "", "ui_compare_chips": [], "ui_compare_blocks": [], "ui_compare_rows": {},
        "ui_compare_annotations": {}, "ui_compare_deltas": {},
        "ui_compare_visible_metrics": list(compare_matrix._METRIC_KEYS), "ui_compare_sort_key": "",
        "ui_compare_sort_asc": True, "ui_compare_dist_opts": COMPARE_DIST_OPTS,
        "ui_compare_dist_figure": {"data": [], "layout": {}}, "ui_compare_dist_meta": {},
        "ui_compare_xplot_note": "", "ui_compare_note": "", "ui_compare_note_severity": "warn",
        "ui_compare_note_next": "", "ui_compare_tree_xml": "", "ui_compare_tree_tabs": compare_tree.tree_tabs(""),
        "ui_compare_tree_families": [], "ui_compare_csv": {"name": "", "header": []},
        "ui_compare_session_rows": []}
    assert session.state.ui_compare_dist_opts is not COMPARE_DIST_OPTS, "the widget's copy, not the declaration"


# ---- the view opened, closed ---------------------------------------------------------

def test_opening_the_view_registers_its_cross_plot_builds_its_tree_and_reads_the_store(monkeypatch, capsys):
    session = _session(monkeypatch)
    paths, state = session.paths, session.state
    assert session.unit.compare["views"] == ["compare_1"] and session.views.opened == ["compare"]
    assert session.told.crossplots[:1] == [("register", "compare_1x")]
    assert {paths["poro"], paths["perm"], paths["w1"], paths["north"]} <= set(session.unit.compare["path_map"].values())
    assert "PORO" in state.ui_compare_tree_xml and state.ui_compare_tree_families == ["Reservoir"]
    assert ("lazy_read_all",) in session.call.calls
    session.unit.open_compare()
    assert session.told.crossplots.count(("register", "compare_1x")) == 1, "an open view is focused, not made again"

    def broken(kind=None):
        raise RuntimeError("no dock")
    session.views.add_view = broken
    session.unit.open_compare()
    assert "[fespp] open compare view error: no dock" in capsys.readouterr().out


def test_closing_the_view_empties_what_it_computed_and_drops_its_question(monkeypatch):
    session = _session(monkeypatch)
    unit, state = session.unit, session.state
    unit.set_compare_items([{"path": session.paths["poro"]}])
    unit.compare["confirm"] = {"vid": "compare_1", "ticked": []}
    state.writes.clear()
    unit.close_compare_view("compare_9")
    assert state.writes == [] and unit.compare["views"] == ["compare_1"]
    unit.close_compare_view("compare_1")
    assert unit.compare["views"] == [] and unit.compare["confirm"] is None
    assert unit.compare_published == {}
    assert session.told.crossplots[-2:] == [("question",), ("drop", "compare_1x")]
    assert state.writes == [f"ui_compare_{key}" for key in COMPARE_PAYLOAD]
    assert all(state[f"ui_compare_{key}"] == value for key, value in COMPARE_PAYLOAD.items())
    assert _paths(session) == [session.paths["poro"]], "the selection survives a close"


# ---- the selection --------------------------------------------------------------------

def test_the_selection_takes_uids_and_the_tree_s_eyes_follow_it_unless_a_tick_asks(monkeypatch):
    session = _session(monkeypatch)
    unit, state, paths, leaf = session.unit, session.state, session.paths, session.leaf
    session.told.deferred.clear()
    unit.set_compare_items([{"path": paths["poro"]}, {"path": paths["perm"], "uid": "i7"}])
    assert [(item["path"], item["uid"]) for item in state.ui_compare_items] == [(paths["poro"], "i1"),
                                                                                 (paths["perm"], "i7")]
    assert set(state.compare_tree_selected__compare_1) == {leaf[paths["poro"]], leaf[paths["perm"]]}
    assert unit.compare_published == {"compare_1": {leaf[paths["poro"]], leaf[paths["perm"]]}}
    assert session.told.deferred == [("compare", None)]
    state.writes.clear()
    unit.set_compare_items(state.ui_compare_items)
    assert "ui_compare_items" not in state.writes and "compare_tree_selected__compare_1" not in state.writes
    unit.compare["confirm"] = {"vid": "compare_1", "ticked": []}
    unit.set_compare_parts([paths["w1"]])
    assert state.ui_compare_parts == [paths["w1"]]
    assert leaf[paths["w1"]] not in state.compare_tree_selected__compare_1, "the boxes stay as the user left them"


def test_the_selection_is_read_back_normalised_and_a_gesture_names_its_item(monkeypatch):
    session = _session(monkeypatch, opened=False)
    unit, paths = session.unit, session.paths
    session.state.ui_compare_items = [{"path": paths["poro"], "real": "2", "ts": 1.0, "uid": 5},
                                      {"path": ""}, "no item", {"path": paths["poro"], "pinned": 1}]
    items = unit.compare_items()
    assert items == [{"path": paths["poro"], "real": 2, "ts": 1, "uid": "5", "pinned": False},
                     {"path": paths["poro"], "real": None, "ts": None, "uid": "", "pinned": True}]
    assert unit.compare_index(items, "5") == 0
    assert unit.compare_index(items, unit.compare_item_key(items[1])) == 1
    assert unit.compare_index(items, "nope") is None and unit.compare_index(items, None) is None
    assert [unit.compare_uid(), unit.compare_uid()] == ["i1", "i2"]


# ---- what the view shows ---------------------------------------------------------------

def test_a_refresh_lands_on_the_first_kind_flags_each_baseline_and_computes_the_tab_shown(monkeypatch):
    session = _session(monkeypatch)
    unit, state, paths, asked = session.unit, session.state, session.paths, session.asked
    unit.set_compare_items([{"path": paths["poro"]}, {"path": paths["perm"]}])
    asked.clear()
    unit.kind_state("porosity")["baseline"] = "i1"
    unit.kind_state("permeability")["baseline"] = "i9"
    unit.kind_state("porosity")["dist_opts"] = {"nbins": 12}
    state.ui_compare_tab = "no such kind"
    unit.refresh_compare_now()
    assert state.ui_compare_kinds == [{"kind": "porosity", "count": 1}, {"kind": "permeability", "count": 1}]
    assert state.ui_compare_tab == "porosity"
    assert [(chip["uid"], chip["baseline"]) for chip in state.ui_compare_chips] == [("i1", True), ("i2", False)]
    assert unit.kind_state("permeability")["baseline"] == "", "a baseline whose item left goes"
    assert (state.ui_compare_baseline, state.ui_compare_dist_opts) == ("i1", {"nbins": 12})
    assert asked["matrix"] == [[paths["poro"]]] and asked["dist"] == [([paths["poro"]], 12)]
    assert state.ui_compare_rows == {"i1": {"path": paths["poro"]}} and state.ui_compare_deltas == {"to": "i1"}
    assert state.ui_compare_csv == {"name": "porosity"} and state.ui_compare_dist_meta == {"traces": 1}
    assert state.ui_compare_dist_figure == {"data": [], "layout": {}}
    assert state.ui_compare_xplot_axes == {"x": "i1", "y": ""} and state.ui_compare_xplot_note == ""
    assert state.ui_crossplot_x_compare_1x == "i1" and state.ui_crossplot_ys_compare_1x == []


def test_a_failed_recompute_empties_the_matrix_and_the_charts_and_says_so(monkeypatch, capsys):
    session = _session(monkeypatch)
    _engine(monkeypatch, fail=True)
    unit, state = session.unit, session.state
    unit.set_compare_items([{"path": session.paths["poro"]}])
    assert "[fespp] compare error: no values" in capsys.readouterr().out
    assert (state.ui_compare_note, state.ui_compare_note_severity, state.ui_compare_note_next) == (
        "the last recompute failed", "error", "see the server log")
    assert state.ui_compare_dist_meta == {"kept": 0, "total": 0, "traces": 0, "note": "the last recompute failed"}
    assert state.ui_compare_xplot_note == "the last recompute failed"
    assert ("figures", "compare_1x") in session.told.crossplots
    assert (state.ui_compare_blocks, state.ui_compare_rows, state.ui_compare_annotations) == ([], {}, {})


def test_no_selection_shows_no_tab_and_no_matrix(monkeypatch):
    session = _session(monkeypatch)
    asked, state = session.asked, session.state
    asked.clear()
    state.ui_compare_rows = {"i1": {}}
    session.unit.refresh_compare_now()
    assert (state.ui_compare_kinds, state.ui_compare_tab, state.ui_compare_chips) == ([], "", [])
    assert (state.ui_compare_blocks, state.ui_compare_rows, state.ui_compare_deltas) == ([], {}, {})
    assert asked == {} and session.unit.compare["cuts"] == {}


def test_an_axis_picked_redraws_the_cross_plot_alone(monkeypatch):
    session = _session(monkeypatch)
    unit, state, paths, asked = session.unit, session.state, session.paths, session.asked
    unit.set_compare_items([{"path": paths["poro"]}, {"path": paths["poro_h"]}])
    # the first row, and the next one
    assert state.ui_compare_xplot_axes == {"x": "i1", "y": "i2"}
    assert state.ui_crossplot_ys_compare_1x == [{"path": paths["poro_h"], "real": 1, "ts": None}]
    assert state.ui_compare_xplot_note == "left out: W1 elsewhere"
    asked.clear()
    unit.compare_set_axis("swap", None)
    assert (unit.kind_state("porosity")["xplot_x"], unit.kind_state("porosity")["xplot_y"]) == ("i2", "i1")
    assert state.ui_compare_xplot_axes == {"x": "i2", "y": "i1"} and state.ui_crossplot_x_compare_1x == "i2"
    session.told.crossplots.clear()
    unit.compare_set_axis("x", "i2")
    assert session.told.crossplots == [("refresh", "compare_1x")], "an unchanged seeding still draws again"
    unit.compare_set_axis("y", "i2")
    assert state.ui_compare_xplot_axes == {"x": "i2", "y": "i1"}, "never the same row"
    unit.compare_set_axis("z", "i1")
    state.ui_compare_tab = ""
    unit.compare_set_axis("x", "i1")
    assert asked == {"xplot": ["i2", "i2", "i2"]}, "the cross-plot alone"


def test_a_sort_reorders_the_rows_already_computed(monkeypatch):
    session = _session(monkeypatch)
    unit, state, asked = session.unit, session.state, session.asked
    unit.set_compare_items([{"path": session.paths["poro"]}, {"path": session.paths["poro_h"]}])
    asked.clear()
    unit.kind_state("porosity").update(sort_key="Mean", sort_asc=False)
    unit.compare_resort()
    assert asked == {"resort": [("Mean", False)]}, "no value is read again"
    assert state.ui_compare_blocks == [{"keys": ["i2", "i1"]}] and state.ui_compare_annotations == {"sorted": "Mean"}
    state.ui_compare_rows = {}
    session.told.deferred.clear()
    unit.compare_resort()
    assert session.told.deferred == [("compare", None)] and "matrix" in asked
    unit.close_compare_view("compare_1")
    session.told.deferred.clear()
    unit.compare_resort()
    unit.refresh_compare()
    assert session.told.deferred == [], "nothing is computed for a closed view"


# ---- what the session reads for the view -------------------------------------------------

def test_a_read_the_tree_asks_is_born_hidden_and_one_that_cannot_come_fails_at_once(monkeypatch):
    session = _session(monkeypatch)
    unit, state, paths = session.unit, session.state, session.paths
    state.fespp_data_selectors = [paths["poro"]]
    assert unit.compare_request_load([]) == []
    assert unit.compare_request_load([paths["soil"], paths["poro"]]) == [paths["poro"]]
    assert session.told.selections == [(state.selected_paths + [paths["soil"]],
                                        {"ask": False, "push": True, "shown": False})]
    assert unit.compare["pending"] == {paths["poro"]: compare_dispatch.FAILED}
    unit.compare["pending"] = {}
    state.dirty.add("selected_paths")
    assert unit.compare_request_load([paths["poro"]]) == [], "a selection still being written is waited for"
    assert unit.compare["pending"] == {} and len(session.told.selections) == 1


def test_a_load_cycle_settles_what_waits_and_says_what_never_came(monkeypatch):
    session = _session(monkeypatch, labels={})
    unit, state, paths = session.unit, session.state, session.paths
    loaded = state.watcher("ui_loaded_array_paths", "ui_loaded_rep_paths")
    unit.compare["pending"] = {paths["soil"]: compare_dispatch.LOADING, paths["sgas"]: compare_dispatch.LOADING}
    state.ui_loaded_array_paths = state.ui_loaded_array_paths + [paths["soil"]]
    loaded()
    assert unit.compare["pending"] == {paths["sgas"]: compare_dispatch.LOADING}
    state.watcher("ui_loading")(ui_loading=True)
    assert unit.compare["pending"] == {paths["sgas"]: compare_dispatch.LOADING}, "the cycle is not over"
    state.watcher("ui_loading")(ui_loading=False)
    assert unit.compare["pending"] == {paths["sgas"]: compare_dispatch.FAILED}
    assert (state.ui_compare_note, state.ui_compare_note_severity) == (
        "_sgas: the read did not bring the values in.", "error")
    assert state.ui_compare_note_next == ("see Data health for what the reader said, then untick it here and tick"
                                          " it again to retry")
    state.ui_loaded_array_paths = state.ui_loaded_array_paths + [paths["sgas"]]
    loaded()
    assert state.ui_compare_note == "", "the values came: the note goes"
    unit.compare_tick_note([paths["poro"]])
    assert state.ui_compare_note == "_poro: already selected in the data tree, yet the reader never brought the" \
                                    " values in."
    unit.compare_tick_note([])
    assert state.ui_compare_note.startswith("_poro"), "a tick with nothing to add blanks nothing"


# ---- the docked tree ---------------------------------------------------------------------

def test_the_tree_scrubs_what_is_no_longer_read_and_lets_go_of_a_part_not_read(monkeypatch):
    session = _session(monkeypatch)
    unit, state, paths, recipes = session.unit, session.state, session.paths, session.recipes
    grid = compare_dispatch._rep_path(session.core.tree, paths["poro"])
    formula = derived_props.path_for(grid, "F")
    recipes.defs[formula] = {"name": "F", "rep_path": grid, "prop_kind": "ContinuousProperty", "uom": "",
                             "stale": True}
    unit.compare["pending"] = {paths["sgas"]: compare_dispatch.LOADING, "/gone": compare_dispatch.LOADING}
    state.ui_compare_parts = [paths["w1"], paths["north"], "session://view_1/x1"]
    state.selected_paths = [paths["poro"], paths["w1"]]
    session.told.crossplots.clear()
    unit.rebuild_compare_tree([{"path": paths["poro"]}, {"path": paths["soil"]}, {"path": paths["sgas"]},
                               {"path": formula}])
    assert _paths(session) == [paths["poro"], paths["sgas"], formula]
    assert unit.compare["pending"] == {paths["sgas"]: compare_dispatch.LOADING}, "what is not listed is not awaited"
    assert state.ui_compare_parts == [paths["w1"], "session://view_1/x1"]
    assert formula in unit.compare["path_map"].values(), "a formula outlives its grid"
    assert session.told.crossplots[-1] == ("eyes",)


def test_a_tree_that_cannot_be_built_says_so_and_a_closed_view_builds_none(monkeypatch, capsys):
    session = _session(monkeypatch)
    unit, state = session.unit, session.state
    path_map = dict(unit.compare["path_map"])

    def broken(*args, **kwargs):
        raise ValueError("bad assembly")
    monkeypatch.setattr(compare_tree, "kind_tree_xml", broken)
    unit.rebuild_compare_tree()
    assert "[fespp] compare tree error: bad assembly" in capsys.readouterr().out
    assert (state.ui_compare_note, state.ui_compare_note_next) == ("the selection tree could not be built",
                                                                   "see the server log")
    assert unit.compare["path_map"] == path_map
    unit.close_compare_view("compare_1")
    state.writes.clear()
    state.watcher("ui_cube_grid_rows")()
    state.watcher("lazy_rev")()
    assert state.writes == []


def test_another_file_drops_the_question_and_lists_the_tree_again(monkeypatch):
    session = _session(monkeypatch)
    unit, state = session.unit, session.state
    unit.compare["confirm"] = {"vid": "compare_1", "ticked": ["/x"]}
    state.ui_compare_tree_xml = ""
    state.watcher("assembly_rev")()
    assert unit.compare["confirm"] is None and ("question",) in session.told.crossplots
    assert state.ui_compare_tree_xml, "the tree is listed again"
    state.ui_compare_tree_xml = ""
    state.watcher("lazy_rev")()
    assert state.ui_compare_tree_xml


# ---- the rows beside the selection -------------------------------------------------------

def test_the_extracts_are_rows_of_the_tree_named_with_their_view_and_leave_with_it(monkeypatch):
    session = _session(monkeypatch)
    unit, state, paths = session.unit, session.state, session.paths
    extract = {"path": "session://view_1/x1", "title": "Kept", "vid": "view_1",
               "rep_path": compare_dispatch._rep_path(session.core.tree, paths["poro"])}
    ctx = SimpleNamespace(selection=SimpleNamespace(extracts={"view_1": [extract]}))
    monkeypatch.setattr(stats_supports, "_ctx", lambda: ctx)
    state.ui_session_rows__view_1 = [{"path": extract["path"], "title": "Kept", "kind": "extract"},
                                     {"path": "derived://x", "title": "F", "kind": "derived"}]
    session.core.lifecycle.emit("session_rows", vid="view_1")
    rows = state.ui_compare_session_rows
    assert [(row["path"], row["title"], row["visible"], row["removable"]) for row in rows] == [
        (extract["path"], "Kept — 3D view 1", False, False)]
    assert '<xReservoir type="RepFolder" title="Extract"' in state.ui_compare_tree_xml, "its folder is made"
    unit.compare_session_eye({"path": extract["path"]}, "compare_1")
    assert state.ui_compare_parts == [extract["path"]]
    unit.compare_session_eye({"path": paths["w1"]}, "compare_1")
    unit.compare_session_eye("no event", "compare_1")
    assert state.ui_compare_parts == [extract["path"]], "only an extract's eye is here"
    ctx.selection.extracts["view_1"].clear()
    state.ui_session_rows__view_1 = []
    session.core.lifecycle.emit("session_rows", vid="view_1")
    assert state.ui_compare_parts == [] and state.ui_compare_session_rows == []


def test_stats_from_a_data_tree_adds_a_property_and_refuses_the_rest(monkeypatch):
    session = _session(monkeypatch)
    paths = session.paths
    session.call.add_to_stats(paths["poro"])
    session.call.add_to_stats("/not/a/node")
    session.call.add_to_stats("")
    assert session.told.added == [[{"path": paths["poro"]}]]
    assert session.told.refused == [("/not/a/node", "a statistics row")]


def test_a_3d_view_s_cuts_read_its_rows_again_once_quiet(monkeypatch):
    session = _session(monkeypatch)
    unit, state, told = session.unit, session.state, session.told
    unit.set_compare_items([{"path": session.paths["poro"]}])
    session.core.lifecycle.emit("view_cuts", vid="view_1")
    state.watcher("ui_per_view_time_pulse")()
    assert [(key, delay) for key, _function, delay in told.scheduled] == [("compare:cuts", 0.4)] * 2
    told.deferred.clear()
    told.scheduled[-1][1]()
    assert told.deferred == [], "nothing a view draws moved"
    monkeypatch.setattr(compare_rows, "cuts_read", lambda *args: {"poro|view_1": {"cuts": {"mode": "range"}}})
    told.scheduled[-1][1]()
    assert told.deferred == [("compare-rows", ["compare_1"])]
    assert unit.compare["cuts"] == {"poro|view_1": {"cuts": {"mode": "range"}}}
    unit.close_compare_view("compare_1")
    session.core.lifecycle.emit("view_cuts", vid="view_1")
    assert len(told.scheduled) == 2, "with the view closed nothing is armed"


def test_the_inputs_of_the_rows_compute_the_view_again(monkeypatch):
    session = _session(monkeypatch)
    state, told = session.state, session.told
    inputs = state.watcher("ui_compare_parts", "fespp_render_panels", "ui_active_realization_by_array_by_view",
                           "ui_loaded_array_paths", "ui_loaded_rep_paths")
    told.deferred.clear()
    inputs()
    assert told.deferred == [("compare", None)]
    state.watcher("ui_compare_parts", "fespp_render_panels", "ui_compare_tree_xml")()
    assert state.ui_compare_session_rows == []


def test_a_note_names_the_properties_by_their_label_else_their_node(monkeypatch):
    _tree_, paths = _tree()
    session = _session(monkeypatch, opened=False, labels={paths["poro"]: "Porosity"})
    assert session.unit.compare_names([paths["poro"], paths["perm"]]) == "Porosity, _perm"
    assert session.unit.compare_names([]) == ""
