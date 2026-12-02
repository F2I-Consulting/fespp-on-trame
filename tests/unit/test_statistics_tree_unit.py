"""The Statistics view's tree card on the server (units/statistics_tree) over a
fake session: what the tree, the view's widget, the session door and the
well-log trees call keep their names; a checkbox is the session's load, a
folder standing for every property under it and a recipe read by nobody; a
tick that would read a lot asks first, a yes replays it and a no leaves
nothing; the server's own rewrite coming back is no gesture; an eye brings
the properties of its kind and the 3D view in use paints the one asked for
last, a part's eye adds its rows and keeps the rest; the boxes and the eyes
are published per view, once, the well-log trees' too; "Stats" and the eyes
of a 3D view's tree move the rows; the `set` channel edits the rows and the
pins, refuses what a following row cannot take and computes the tab again
only when it shows something else; the session door gives new uids; the
right-click menu, the layout, an object replaced by a new version.

What the Statistics view lends the unit (app/features/compare) is faked over
plain data (`_Statistics`): what is pinned here is what the unit does with it."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.core.state_registry import COMPARE_DIST_OPTS
from fesviz.app.scene.panel_trees import PanelTrees
from fesviz.app.views import per_view_state
from fesviz.engine import compare_dispatch
from fesviz.engine import compare_matrix
from fesviz.engine import compare_tree
from fesviz.engine import crossplot_dispatch
from fesviz.engine import derived_props
from fesviz.engine import stats_supports
from fesviz.engine import tick_confirm
from fesviz.units.statistics_tree import StatisticsTree
from tests.unit.test_compare_rows import _tree

# the services of the Statistics view the unit takes, by their names
SERVICES = ("compare_current_kind", "compare_index", "compare_item_key", "compare_items", "compare_loaded_paths",
            "compare_names", "compare_note", "compare_parts", "compare_request_load", "compare_resort",
            "compare_set_axis", "compare_tick_note", "compare_uid", "kind_state", "project_kind_state",
            "rebuild_compare_tree", "refresh_compare", "refresh_compare_now", "set_compare_items",
            "set_compare_parts", "sync_tree_selection", "open_compare")


class _State(SimpleNamespace):
    """A trame state: names read and written at once, as attributes or as
    items (the items written are kept in `writes`); `change` keeps who
    watches which keys, in order; `setdefault` sets a name not set yet."""

    def __setitem__(self, key, value):
        self.writes.append(key)
        setattr(self, key, value)

    def __getitem__(self, key):
        return getattr(self, key, None)

    def setdefault(self, key, value):
        if not hasattr(self, key):
            setattr(self, key, value)

    def change(self, *keys):
        def bind(function):
            self.watchers.append((keys, function))
            return function
        return bind

    def written(self):
        """The names the session holds."""
        return {key: value for key, value in vars(self).items() if key not in ("watchers", "writes")}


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
        return lambda *args: self.calls.append((name,) + args)


class _Statistics:
    """What the Statistics view lends its tree's unit, over plain data: the
    selection is `ui_compare_items`, the parts `ui_compare_parts`; the notes
    said, the reads asked and the other calls are kept in order. Writing the
    selection or the parts publishes the tree's eyes, as the view does."""

    def __init__(self, state, path_map):
        self.state = state
        self.memory = {"views": ["compare_1"], "path_map": dict(path_map), "pending": {}, "confirm": None,
                       "kinds": {}}
        self.published = {}
        self.uid = 0
        self.said, self.reads, self.calls = [], [], []

    def services(self):
        """The unit's named parameters that are the view's."""
        return dict({name: getattr(self, name) for name in SERVICES},
                    compare=self.memory, compare_published=self.published)

    def compare_current_kind(self):
        return getattr(self.state, "ui_compare_tab", "") or ""

    def compare_index(self, items, ref):
        ref = str(ref or "")
        found = [index for index, item in enumerate(items) if ref and item.get("uid") == ref]
        found += [index for index, item in enumerate(items) if ref and self.compare_item_key(item) == ref]
        return found[0] if found else None

    def compare_item_key(self, item):
        return compare_dispatch.item_key(item.get("path"), item.get("real"), item.get("ts"))

    def compare_items(self):
        return [{"path": item["path"], "real": item.get("real"), "ts": item.get("ts"),
                 "uid": str(item.get("uid") or ""), "pinned": bool(item.get("pinned"))}
                for item in (getattr(self.state, "ui_compare_items", None) or [])]

    def compare_loaded_paths(self):
        return list(getattr(self.state, "ui_loaded_array_paths", None) or [])

    def compare_names(self, paths):
        return ", ".join(path.rsplit("/_", 1)[-1].upper() for path in paths)

    def compare_note(self, text, severity="warn", next_step=""):
        self.said.append(text)

    def compare_parts(self):
        return list(getattr(self.state, "ui_compare_parts", None) or [])

    def compare_request_load(self, paths):
        self.reads.append(list(paths))
        return []

    def compare_resort(self):
        self.calls.append("resort")

    def compare_set_axis(self, which, uid):
        self.calls.append(("axis", which, uid))

    def compare_tick_note(self, stuck):
        self.calls.append(("tick note", list(stuck)))

    def compare_uid(self):
        self.uid += 1
        return f"i{self.uid}"

    def kind_state(self, kind):
        return self.memory["kinds"].setdefault(kind, {"baseline": "", "sort_key": "", "sort_asc": True,
                                                     "visible_metrics": ["Mean"], "dist_opts": {}})

    def project_kind_state(self):
        self.calls.append("project")

    def rebuild_compare_tree(self, items=None):
        self.calls.append("rebuild")
        if items is not None and self.memory["views"]:
            self.set_compare_items(items)

    def refresh_compare(self):
        self.calls.append("refresh")

    def refresh_compare_now(self):
        self.calls.append("refresh now")

    def set_compare_items(self, items):
        items = [dict(item) for item in items]
        for item in items:
            item["uid"] = item.get("uid") or self.compare_uid()
        self.state.ui_compare_items = items
        self.sync_tree_selection()

    def set_compare_parts(self, parts):
        self.state.ui_compare_parts = list(dict.fromkeys(parts))
        self.sync_tree_selection()

    def sync_tree_selection(self):
        if self.memory["confirm"]:
            return
        have = {item["path"] for item in self.compare_items()} | set(self.compare_parts())
        leaves = [leaf for leaf, real in self.memory["path_map"].items() if real in have]
        for view_id in self.memory["views"]:
            self.published[view_id] = set(leaves)
            self.state[f"compare_tree_selected__{view_id}"] = leaves

    def open_compare(self):
        self.calls.append("open")


class _Views:
    """The view manager: the 3D view view_1, the Statistics view compare_1
    and the well-log panel welllog_1."""

    def view_ids(self):
        return ["view_1"]

    def panel_ids_of_kind(self, kind):
        return ["welllog_1"] if kind == "welllog" else []

    def title_of(self, view_id):
        return "Statistics 1" if view_id == "compare_1" else view_id


class _Eyes:
    """What each 3D view shows, in order."""

    def __init__(self):
        self.shown = {}

    def get(self, view_id):
        return list(self.shown.get(view_id, []))

    def set(self, view_id, paths):
        self.shown[view_id] = list(paths)


def _session(monkeypatch):
    """The Statistics view compare_1 open over the assembly of
    test_compare_rows, its tree listing every property of the file, a
    formula of the grid and the parts of the grids; the session reads PORO,
    PERM and the blocked wellbore W1; the live 3D view view_1 shows PORO."""
    tree, paths = _tree()
    _xml, path_map = compare_tree.kind_tree_xml(
        tree, compare_tree.assembly_property_paths(tree), loaded=set(), pending={},
        parts=stats_supports.assembly_parts(tree), by_kind=True)
    paths["formula"] = derived_props.path_for(paths["poro"].rsplit("/", 2)[0], "F1")
    path_map["/compare/k0/r0/f0"] = paths["formula"]
    monkeypatch.setattr(per_view_state, "_LIVE", {"view_1"})
    state = _State(watchers=[], writes=[], selected_paths=[paths["poro"], paths["perm"], paths["w1"]],
                   ui_loaded_array_paths=[paths["poro"], paths["perm"]], ui_loaded_rep_paths=[paths["w1"]],
                   ui_compare_items=[], ui_compare_parts=[], ui_compare_tab="",
                   visible_paths__view_1=[paths["poro"]])
    seeded = set(state.written())
    statistics = _Statistics(state, path_map)
    told = SimpleNamespace(ticks=[], asked=[], domain=[])
    ctx = SimpleNamespace(view_domain_tick=lambda view_id, fresh: told.domain.append((view_id, list(fresh))))
    core = SimpleNamespace(state=state, controller=_Controller(), ctx=ctx, tree=tree, lifecycle=Lifecycle(),
                           panel_trees=PanelTrees(), eyes=_Eyes(), multi_view=_Views)

    def ask_tick(count, on_yes, on_no, shown=True):
        told.asked.append(SimpleNamespace(count=count, shown=shown, yes=on_yes, no=on_no))

    unit = StatisticsTree(core, ask_tick=ask_tick,
                          tree_tick=lambda view_id, kind, selection: told.ticks.append((view_id, kind, selection)),
                          **statistics.services())

    def watcher(*keys):
        return next(function for watched, function in state.watchers if watched == keys)

    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=state, statistics=statistics,
                           told=told, paths=paths, leaf={real: leaf for leaf, real in path_map.items()},
                           seeded=seeded, watcher=watcher)


def _paths(statistics):
    return [item["path"] for item in statistics.compare_items()]


# ---- the names -----------------------------------------------------------------------

def test_what_the_tree_the_view_and_the_session_call_keep_their_names(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(session.call.bound) == sorted([
        "session_compare_state", "session_compare_restore", "compare_tree_map", "compare_tree_paths",
        "panel_tree_eye", "panel_tree_eyes", "compare_tree_eye", "compare_tree_layout", "compare_tree_action",
        "compare_set"])
    assert [keys for keys, _watcher in session.state.watchers] == [
        ("fespp_render_panels",), ("ui_loaded_rep_paths", "ui_loaded_array_paths", "ui_loaded_marker_paths"),
        ("selected_paths", "ui_compare_tree_xml"), ("compare_tick",)]
    assert not any(session.core.lifecycle.subscribers(event) for event in EVENTS)
    # an eye of a 3D view's tree reaches it, and the view is in the one grammar
    assert session.core.ctx.stats_follow_eyes == session.unit.stats_follow_eyes
    assert session.core.panel_trees.kinds() == ["compare"]
    assert session.core.panel_trees.title("compare", "compare_1") == "Statistics 1"
    # the tree laid out by kind, its checkbox channel empty; its per-view keys wait for the view
    new = {key: value for key, value in session.state.written().items() if key not in session.seeded}
    assert new == {"ui_compare_tree_layout": "kind", "compare_tick": None}
    assert session.call.compare_tree_map() == session.statistics.memory["path_map"]


# ---- the checkbox: the session's load -------------------------------------------------

def test_a_checkbox_is_the_session_s_load_a_folder_standing_for_what_is_under_it(monkeypatch):
    session = _session(monkeypatch)
    paths, leaf, state = session.paths, session.leaf, session.state
    session.watcher("selected_paths", "ui_compare_tree_xml")(**state.written())
    boxes = state.compare_tree_loaded__compare_1
    assert set(boxes) == {leaf[paths["poro"]], leaf[paths["perm"]], leaf[paths["w1"]]}
    tick = session.watcher("compare_tick")
    # the porosity folder: every porosity property is read, the formula under it is nobody's to read
    tick(**dict(state.written(), compare_tick={"vid": "compare_1", "paths": boxes + ["/compare/k0"], "t": 1}))
    assert session.told.ticks == [("compare_1", "compare", [
        paths["poro"], paths["perm"], paths["w1"], paths["poro_mr"], paths["poro_h"]])]
    # an untick unloads what the leaf stands for, and nothing else
    tick(**dict(state.written(), compare_tick={"vid": "compare_1", "paths": [leaf[paths["poro"]], ""]}))
    assert session.told.ticks[-1] == ("compare_1", "compare", [paths["poro"]])
    tick(**dict(state.written(), compare_tick=None))
    tick(**dict(state.written(), compare_tick="no event"))
    assert len(session.told.ticks) == 2


def test_a_tick_said_from_outside_asks_before_reading_a_lot_a_yes_replays_it(monkeypatch):
    session = _session(monkeypatch)
    paths, statistics, told = session.paths, session.statistics, session.told
    monkeypatch.setattr(tick_confirm, "MAX_TICK_LOAD", 1)
    session.call.compare_tree_paths("compare_1", ["/compare/k0"])
    # two porosity properties are not read (a formula is nobody's to read): the
    # same box as every tree asks, and nothing moves meanwhile
    porosity = [paths["poro"], paths["poro_mr"], paths["poro_h"], paths["formula"]]
    assert [(question.count, question.shown) for question in told.asked] == [(2, False)]
    assert statistics.memory["confirm"] == {"vid": "compare_1", "ticked": porosity}
    assert _paths(statistics) == [] and statistics.reads == []
    told.asked[0].yes()
    assert statistics.memory["confirm"] is None
    assert statistics.reads == [[paths["poro_mr"], paths["poro_h"]]]
    assert statistics.memory["pending"] == {paths["poro_mr"]: compare_dispatch.LOADING,
                                            paths["poro_h"]: compare_dispatch.LOADING}
    assert _paths(statistics) == porosity
    assert statistics.calls[-2:] == ["rebuild", ("tick note", [])]
    # a no: nothing read, the boxes go back to what the view holds
    session.call.compare_tree_paths("compare_1", [session.leaf[paths["perm"]], "/compare/k3"])
    assert told.asked[-1].count == 2
    told.asked[-1].no()
    assert statistics.memory["confirm"] is None and len(statistics.reads) == 1
    assert _paths(statistics) == porosity


def test_the_server_s_own_rewrite_coming_back_is_no_gesture(monkeypatch):
    session = _session(monkeypatch)
    paths, leaf, statistics = session.paths, session.leaf, session.statistics
    session.call.compare_tree_paths("compare_1", [leaf[paths["poro"]]])
    assert _paths(statistics) == [paths["poro"]] and statistics.reads == [[]]
    calls = list(statistics.calls)
    session.call.compare_tree_paths("compare_1", sorted(statistics.published["compare_1"]))
    # a part the panel holds is no item either
    session.call.compare_tree_paths("compare_1", [leaf[paths["poro"]], leaf[paths["w1"]]])
    assert statistics.calls == calls and statistics.reads == [[]]
    # nothing changed but the widget sent a folder: it gets the leaves back
    session.state.writes.clear()
    session.call.compare_tree_paths("compare_1", [leaf[paths["poro"]], "/compare/k9"])
    assert session.state.writes == ["compare_tree_selected__compare_1"]
    assert statistics.calls[len(calls):] == [("tick note", [])] and _paths(statistics) == [paths["poro"]]


# ---- the eye: in this view ----------------------------------------------------------------

def test_an_eye_on_a_property_brings_its_kind_and_the_3d_view_in_use_paints_it_last(monkeypatch):
    session = _session(monkeypatch)
    paths, leaf, state = session.paths, session.leaf, session.state
    state.selected_paths = state.selected_paths + [paths["poro_h"]]
    state.ui_loaded_array_paths = state.ui_loaded_array_paths + [paths["poro_h"]]
    session.core.eyes.shown["view_1"] = [paths["perm"]]
    session.call.compare_tree_eye("compare_1", {"path": leaf[paths["poro"]]})
    # every porosity property the session holds, no permeability
    assert _paths(session.statistics) == [paths["poro"], paths["poro_h"]]
    assert session.core.eyes.shown["view_1"] == [paths["perm"], paths["poro_h"], paths["poro"]]
    assert session.told.domain == [("view_1", [paths["poro_h"], paths["poro"]])]
    assert "asked" not in session.statistics.memory
    # its eye again: it closes, the 3D view's on it too
    session.call.compare_tree_eye("compare_1", {"path": leaf[paths["poro"]]})
    assert paths["poro"] not in _paths(session.statistics)
    assert paths["poro"] not in session.core.eyes.shown["view_1"]
    session.call.compare_tree_eye("compare_1", "no event")
    session.call.compare_tree_eye("compare_1", {"paths": []})


def test_an_eye_on_a_part_adds_its_rows_and_keeps_all_the_rest(monkeypatch):
    session = _session(monkeypatch)
    paths, leaf, statistics = session.paths, session.leaf, session.statistics
    statistics.set_compare_items([{"path": paths["poro"]}])
    statistics.set_compare_parts(["session://extract/1"])
    session.call.compare_tree_eye("compare_1", {"paths": [leaf[paths["w1"]]], "visible": True})
    assert statistics.compare_parts() == [paths["w1"], "session://extract/1"]
    assert _paths(statistics) == [paths["poro"]]
    session.call.compare_tree_eye("compare_1", {"path": leaf[paths["w1"]], "visible": False})
    assert statistics.compare_parts() == ["session://extract/1"] and _paths(statistics) == [paths["poro"]]


def test_the_boxes_and_the_eyes_are_published_per_view_once(monkeypatch):
    session = _session(monkeypatch)
    paths, leaf, state = session.paths, session.leaf, session.state
    session.watcher("fespp_render_panels")(**state.written())
    holds = {leaf[paths["poro"]], leaf[paths["perm"]], leaf[paths["w1"]]}
    assert set(state.compare_tree_loaded__compare_1) == holds
    assert set(state.compare_tree_eyeable__compare_1) == holds | {leaf[paths["formula"]]}, "a formula has no box"
    assert state.compare_tree_eye__compare_1 == [leaf[paths["poro"]]]
    assert set(state.compare_tree_shown__compare_1) == {leaf[paths["poro"]], leaf[paths["perm"]]}
    # the well-log panel's tree speaks the assembly's own paths
    assert state.welllog_tree_eye__welllog_1 == [paths["poro"]]
    assert state.welllog_tree_shown__welllog_1 == [paths["w1"], paths["poro"], paths["perm"]]
    state.writes.clear()
    session.watcher("ui_loaded_rep_paths", "ui_loaded_array_paths", "ui_loaded_marker_paths")(**state.written())
    assert state.writes == [], "the same sets are not written again"
    state.ui_loaded_marker_paths = ["/marker"]
    session.call.panel_tree_eyes("reconcile_1", "reconcile")
    assert state.reconcile_tree_shown__reconcile_1 == [paths["w1"], paths["poro"], paths["perm"], "/marker"]
    # no Statistics view open: its tree is left alone, the well log's follows
    session.statistics.memory["views"] = []
    state.visible_paths__view_1 = []
    state.writes.clear()
    session.unit.sync_panel_tree_eyes()
    assert state.writes == ["welllog_tree_eye__welllog_1", "welllog_tree_shown__welllog_1"]


# ---- what moves the rows from outside the tree -----------------------------------------

def test_stats_from_a_data_tree_keeps_the_kind_last_asked_for_and_opens_the_view(monkeypatch):
    session = _session(monkeypatch)
    paths, statistics = session.paths, session.statistics
    statistics.set_compare_items([{"path": paths["perm"]}])
    session.unit.compare_add([{"path": paths["poro"], "real": "2"}, "no entry", {"path": ""}])
    assert [(item["path"], item["real"]) for item in statistics.compare_items()] == [(paths["poro"], 2)]
    assert session.state.ui_compare_tab == "porosity"
    assert session.call.calls == [("open_compare",)] and statistics.calls[-1] == "refresh"
    # one already there at the same coordinates is not doubled
    session.unit.compare_add([{"path": paths["poro"], "real": 2}])
    assert len(statistics.compare_items()) == 1
    session.unit.compare_add([])
    assert session.call.calls == [("open_compare",)] * 2


def test_an_eye_of_a_3d_view_s_tree_moves_the_rows_and_the_parts(monkeypatch):
    session = _session(monkeypatch)
    paths, statistics = session.paths, session.statistics
    session.core.ctx.stats_follow_eyes([paths["perm"], paths["w1"], paths["north"]], [])
    assert statistics.compare_parts() == [paths["w1"], paths["north"]] and _paths(statistics) == [paths["perm"]]
    # several properties of one grid stay: the one-eye-per-grid rule is the 3D view's
    session.core.ctx.stats_follow_eyes([paths["poro"]], [paths["perm"], paths["north"]])
    assert statistics.compare_parts() == [paths["w1"]] and _paths(statistics) == [paths["poro"]]
    assert statistics.reads[-1] == [] and statistics.calls[-1] == "refresh"


# ---- the widget's one `set` channel ------------------------------------------------------

def test_the_set_channel_edits_the_rows_and_the_pins_and_says_what_it_cannot(monkeypatch):
    session = _session(monkeypatch)
    paths, statistics, call = session.paths, session.statistics, session.call
    steps = [{"value": 0}, {"value": 1}, {"value": None}]
    monkeypatch.setattr(crossplot_dispatch, "axis_options", lambda state, tree, path: (
        {"reals": [], "ts": steps} if path == paths["poro"] else {"reals": [], "ts": []}))
    statistics.set_compare_items([{"path": paths["poro"]}, {"path": paths["perm"]}])
    poro, perm = [item["uid"] for item in statistics.compare_items()]
    call.compare_set("ts", [poro, "1"])
    call.compare_set("pin", poro)
    call.compare_set("pin", poro)
    call.compare_set("pin", perm)
    assert [(item["path"], item["ts"], item["pinned"]) for item in statistics.compare_items()] == [
        (paths["poro"], 1, False), (paths["perm"], None, False), (paths["poro"], 1, True)]
    call.compare_set("pin_all", [poro, "ts"])
    call.compare_set("pin_all", [poro, "ts"])
    call.compare_set("pin_all", [perm, "real"])
    call.compare_set("pin_all", [poro, "depth"])
    assert [item["ts"] for item in statistics.compare_items() if item["pinned"]] == [1, 0]
    call.compare_set("unpin_all", poro)
    call.compare_set("unpin_all", poro)
    call.compare_set("remove", perm)
    call.compare_set("remove", "no such row")
    assert _paths(statistics) == [paths["poro"]]
    assert statistics.said == [
        "PORO has a pinned row at this realization and time step already.",
        "PERM has neither realization nor time step: nothing to pin a copy at.",
        "PORO: every time step is already pinned.",
        "PERM has no realization to pin one row per.",
        "PORO has no pinned row."]
    assert "refresh" not in statistics.calls, "what a row gesture changed redraws itself"


def test_the_set_channel_computes_the_tab_again_only_when_it_shows_something_else(monkeypatch):
    session = _session(monkeypatch)
    paths, statistics, call, state = session.paths, session.statistics, session.call, session.state
    statistics.set_compare_items([{"path": paths["poro"]}, {"path": paths["perm"]}])
    poro, _perm = [item["uid"] for item in statistics.compare_items()]
    state.ui_compare_kinds = [{"kind": "porosity"}, {"kind": "permeability"}]
    call.compare_set("tab", "permeability")
    call.compare_set("tab", "no such kind")
    assert state.ui_compare_tab == "porosity" and statistics.calls.count("refresh") == 2
    call.compare_set("baseline", poro)
    assert statistics.kind_state("porosity")["baseline"] == poro
    call.compare_set("baseline", "no such row")
    assert statistics.kind_state("porosity")["baseline"] == "" and statistics.calls.count("refresh") == 4
    call.compare_set("dist_opt", ["nbins", 900])
    call.compare_set("dist_opt", ["nbins", "many"])
    call.compare_set("dist_opt", ["mode", "pie"])
    call.compare_set("dist_opt", ["log_y", 1])
    assert statistics.kind_state("porosity")["dist_opts"] == dict(COMPARE_DIST_OPTS, nbins=500, log_y=True)
    assert statistics.calls.count("refresh") == 6
    call.compare_set("xplot_axis", ["x", poro])
    call.compare_set("visible_metrics", ["Mean", "Sum", "no metric"])
    call.compare_set("sort", ["Mean"])
    call.compare_set("sort", ["no column", 0])
    call.compare_set("spin", 1)
    state.ui_compare_note = "said"
    call.compare_set("note", None)
    assert statistics.calls.count("refresh") == 6 and state.ui_compare_note == ""
    porosity = statistics.kind_state("porosity")
    assert porosity["visible_metrics"] == [metric for metric in compare_matrix._METRIC_KEYS
                                           if metric in ("Mean", "Sum")]
    assert (porosity["sort_key"], porosity["sort_asc"]) == ("", False)
    assert ("axis", "x", poro) in statistics.calls and statistics.calls.count("resort") == 2


def test_a_gesture_on_a_row_that_follows_an_item_is_refused_or_closes_its_part(monkeypatch):
    session = _session(monkeypatch)
    paths, statistics, call, state = session.paths, session.statistics, session.call, session.state
    statistics.set_compare_items([{"path": paths["poro"]}])
    statistics.set_compare_parts([paths["w1"], paths["north"]])
    state.ui_compare_rows = {"i1@w1": {"support": paths["w1"], "label": "PORO on W1"},
                             "i1@view": {"support": "view:view_1"}}
    call.compare_set("pin", "i1@w1")
    call.compare_set("baseline", "i1@w1")
    call.compare_set("remove", "i1@view")
    assert statistics.said == ["PORO on W1: this row follows the row above it.",
                               "PORO on W1: the baseline is a row of the property itself.",
                               "i1@view: this row is the 3D view's: it goes when the view shows the whole grid"
                               " again, or closes its eye."]
    call.compare_set("remove", ["i1@w1"])
    assert statistics.compare_parts() == [paths["north"]] and _paths(statistics) == [paths["poro"]]


# ---- the session door, the menu, the layout, a new version -------------------------------

def test_the_session_door_restores_under_new_uids_and_reads_what_it_holds(monkeypatch):
    session = _session(monkeypatch)
    paths, statistics, call = session.paths, session.statistics, session.call
    statistics.set_compare_items([{"path": paths["poro"]}])
    statistics.set_compare_parts([paths["w1"], paths["north"]])
    statistics.kind_state("porosity")["baseline"] = "i1"
    session.state.ui_compare_tab = "porosity"
    saved = call.session_compare_state()
    assert saved == {"items": [{"path": paths["poro"], "real": None, "ts": None, "uid": "i1", "pinned": False}],
                     "parts": [paths["w1"]], "tab": "porosity",
                     "kinds": {"porosity": statistics.kind_state("porosity")}}
    assert saved["kinds"]["porosity"] is not statistics.kind_state("porosity")
    statistics.calls.clear()
    renamed = call.session_compare_restore({
        "items": [{"path": paths["poro"], "uid": "i1"}, {"path": paths["poro_mr"], "uid": "i7"}],
        "parts": [paths["north"]], "tab": "porosity",
        "kinds": {"porosity": {"baseline": "i7", "xplot_x": "i1", "transposed": True,
                               "visible_metrics": ["Mean"], "dist_opts": {"nbins": 12}}}})
    assert renamed == {"i1": "i2", "i7": "i3"}
    assert [(item["path"], item["uid"]) for item in statistics.compare_items()] == [
        (paths["poro"], "i2"), (paths["poro_mr"], "i3")]
    porosity = statistics.kind_state("porosity")
    assert (porosity["baseline"], porosity["xplot_x"], porosity["xplot_y"]) == ("i3", "i2", "")
    assert "transposed" not in porosity and porosity["visible_metrics"] == ["Mean"]
    assert porosity["dist_opts"] == dict(COMPARE_DIST_OPTS, nbins=12)
    # what it holds and the session does not read is read, and waits
    assert statistics.reads[-1] == [paths["poro_mr"], paths["north"]]
    assert statistics.memory["pending"] == {paths["poro_mr"]: compare_dispatch.LOADING}
    assert statistics.calls[-4:] == ["rebuild", "open", "refresh now", ("tick note", [])]
    # a document saved before the parts knew no Mean (L): it is not left out by a choice
    call.session_compare_restore({"kinds": {"porosity": {"visible_metrics": ["Mean"]}}})
    assert statistics.kind_state("porosity")["visible_metrics"] == ["Mean", "Mean (L)"]
    assert call.session_compare_restore(None) == {}


def test_the_right_click_menu_and_the_layout(monkeypatch):
    session = _session(monkeypatch)
    paths, leaf, statistics, call = session.paths, session.leaf, session.statistics, session.call
    statistics.set_compare_items([{"path": paths["poro"]}])
    call.compare_tree_action("compare_1", {"action": "compare-health", "path": leaf[paths["perm"]]})
    assert session.call.calls == [("health_focus", paths["perm"])]
    call.compare_tree_action("compare_1", {"action": "compare-baseline", "path": leaf[paths["perm"]]})
    assert statistics.said == ["PERM is no longer in the statistics, so there is nothing to act on."
                               " Tick it again to put it back."]
    call.compare_tree_action("compare_1", {"action": "compare-baseline", "path": leaf[paths["poro"]]})
    assert session.state.ui_compare_tab == "porosity" and statistics.kind_state("porosity")["baseline"] == "i1"
    call.compare_tree_action("compare_1", {"action": "compare-baseline", "path": leaf[paths["poro"]]})
    assert statistics.kind_state("porosity")["baseline"] == ""
    for nothing in ({"action": "compare-health"}, {"path": leaf[paths["poro"]]}, "no event"):
        call.compare_tree_action("compare_1", nothing)
    assert len(session.call.calls) == 1
    call.compare_tree_layout("flat")
    assert session.state.ui_compare_tree_layout == "flat" and statistics.calls[-1] == "rebuild"
    call.compare_tree_layout(None)
    assert session.state.ui_compare_tree_layout == "kind"


def test_an_object_replaced_by_a_new_version_moves_its_rows_which_wait_for_it(monkeypatch):
    session = _session(monkeypatch)
    paths, statistics = session.paths, session.statistics
    statistics.set_compare_items([{"path": paths["poro"]}, {"path": paths["poro_h"]}])
    statistics.set_compare_parts([paths["w1"]])
    session.core.panel_trees.move(lambda path: f"{path}_v2" if path in (paths["poro"], paths["poro_h"],
                                                                         paths["w1"]) else path)
    # a row on what the session does not read stays where it is
    assert _paths(statistics) == [f"{paths['poro']}_v2", paths["poro_h"]]
    assert statistics.memory["pending"] == {f"{paths['poro']}_v2": compare_dispatch.LOADING}
    assert statistics.compare_parts() == [f"{paths['w1']}_v2"] and "rebuild" in statistics.calls


def test_an_eye_of_the_well_log_tree_is_held_by_its_panel(monkeypatch):
    session = _session(monkeypatch)
    held = {"welllog_1": []}
    session.core.panel_trees.add("welllog", vids=lambda: ["welllog_1"], held=lambda view_id: held[view_id],
                                 hold=lambda view_id, paths: held.__setitem__(view_id, list(paths)))
    session.call.panel_tree_eye("welllog_1", {"paths": ["", "/data/W1"], "visible": 1})
    assert held["welllog_1"] == ["/data/W1"]
    session.call.panel_tree_eye("welllog_1", {"path": "/data/W1"}, "welllog")
    assert held["welllog_1"] == []
    session.call.panel_tree_eye("welllog_1", {"paths": [""]})
    session.call.panel_tree_eye("welllog_1", None)
    assert held["welllog_1"] == []
