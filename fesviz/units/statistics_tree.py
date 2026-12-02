"""The Statistics view's own tree card (`compare` in the code), the widget's
one `set` channel and the session door (app/session_host).

The view keeps a state per kind tab, and gives every selected item a uid from
its own counter — a restored selection takes NEW uids (an old "i3" would
collide with the next one made) and its baselines follow them.

The tree speaks synthetic paths (`compare["path_map"]`: synthetic -> real).
Its checkbox is the session's load and its eye is "in this view", as in every
panel's tree (app/scene/panel_trees); the 3D view in use follows its eyes, and
an eye of a 3D view's tree moves its rows (`ctx.stats_follow_eyes`). The eyes
of the well-log and Log <-> Grid trees are published here too.

The rest of the application calls `compare_add` ("Stats" from a data tree),
`sync_compare_eyes` and `sync_panel_tree_eyes`."""
import copy

from fesviz.app.core.state_registry import COMPARE_DIST_OPTS
from fesviz.app.views import per_view_state
from fesviz.engine import compare_dispatch
from fesviz.engine import compare_matrix
from fesviz.engine import compare_rows
from fesviz.engine import compare_tree
from fesviz.engine import crossplot_dispatch
from fesviz.engine import derived_props
from fesviz.engine import node_facts
from fesviz.engine import stats_supports
from fesviz.engine import tick_confirm
from fesviz.units.base import Unit

_FOLLOWS = "this row follows the row above it"
# why a gesture does not apply to a row that follows an item (engine/compare_rows)
_NOT_ON_FOLLOWING = {
    "baseline": "the baseline is a row of the property itself",
    "pin": _FOLLOWS, "unpin": _FOLLOWS, "pin_all": _FOLLOWS, "unpin_all": _FOLLOWS,
    "real": _FOLLOWS, "ts": _FOLLOWS,
    "remove": ("this row is the 3D view's: it goes when the view shows the whole"
               " grid again, or closes its eye"),
}


class StatisticsTree(Unit):
    """The server side of the Statistics view's tree card (the tree mounted
    by app/views/widgets/compare_tree), of the view's one `set` channel (the
    widget `fesviz_compare`, mounted by app/views/compare_view_panel), of its
    session door, and of the eyes of the well-log and Log <-> Grid trees.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the panel trees, the eyes, the app's
    events and the multi-view. The rest is named; first what the Statistics
    view lends it (app/features/compare):

    - `compare`: the view's memory: views open, the tree's path map, reads awaited, a tick's question, kind states;
    - `compare_current_kind()`: the kind tab shown;
    - `compare_index(items, ref)`: the index of the item a widget event names, by its uid or its key;
    - `compare_item_key(item)`: an item's key, its property at its realization and time step;
    - `compare_items()`: the selection, normalised;
    - `compare_loaded_paths()`: the properties whose values the session holds;
    - `compare_names(paths)`: properties as a note names them;
    - `compare_note(text, severity, next_step)`: the view's note band;
    - `compare_parts()`: the parts of a grid whose rows follow the items of their grid;
    - `compare_published`: {view: the tree's ticks the server last published};
    - `compare_request_load(paths)`: the session asked to read properties; gives those that will never come;
    - `compare_resort()`: the rows already computed, sorted again;
    - `compare_set_axis(which, uid)`: an axis of the tab's cross-plot picked;
    - `compare_tick_note(stuck)`: what a tick did not do, said;
    - `compare_uid()`: a new item's uid;
    - `kind_state(kind)`: one kind tab's own state;
    - `project_kind_state()`: the shown kind's state into the widget's keys;
    - `rebuild_compare_tree(items=None)`: the tree built again, `items` written with it;
    - `refresh_compare()`: what the view shows, computed again one turn later;
    - `refresh_compare_now()`: what the view shows, computed again now;
    - `set_compare_items(items)`: the selection written;
    - `set_compare_parts(parts)`: the parts written;
    - `sync_tree_selection()`: the tree's eyes (`compare_tree_selected__`) follow the selection;
    - `open_compare()`: the view opened, or focused;

    then the session's tick (app/features/tick_question):

    - `ask_tick(count, on_yes, on_no, shown)`: the one box a tick that would read a lot asks through;
    - `tree_tick(view_id, kind, paths)`: a checkbox of a panel's tree, the session's load.
    """

    # what the tree card, the view's widget, the session door, the assistant
    # and the well-log and Log <-> Grid trees call
    controllers = ("session_compare_state", "session_compare_restore", "compare_tree_map", "compare_tree_paths",
                   "panel_tree_eye", "panel_tree_eyes", "compare_tree_eye", "compare_tree_layout",
                   "compare_tree_action", "compare_set")
    watches = (("fespp_render_panels", "_on_render_panels"),
               ("ui_loaded_rep_paths ui_loaded_array_paths ui_loaded_marker_paths", "_on_eyeable"),
               ("selected_paths ui_compare_tree_xml", "_on_loaded_boxes"),
               ("compare_tick", "_on_compare_tick"))
    # the tree's layout (by kind, else the widget's own); the checkbox channel
    # the tree writes; per view, in the tree's synthetic paths: its boxes
    # (what the session reads), what may carry an eye, what a 3D view shows
    # and what one could show
    owned_keys = {"ui_compare_tree_layout": "kind", "compare_tick": None, "compare_tree_loaded__": None,
                  "compare_tree_eyeable__": None, "compare_tree_eye__": None, "compare_tree_shown__": None}

    def __init__(self, core, *, ask_tick, tree_tick, compare, compare_current_kind, compare_index,
                 compare_item_key, compare_items, compare_loaded_paths, compare_names, compare_note,
                 compare_parts, compare_published, compare_request_load, compare_resort, compare_set_axis,
                 compare_tick_note, compare_uid, kind_state, project_kind_state, rebuild_compare_tree,
                 refresh_compare, refresh_compare_now, set_compare_items, set_compare_parts,
                 sync_tree_selection, open_compare):
        self.panel_trees = core.panel_trees
        self.ask_tick = ask_tick
        self.tree_tick = tree_tick
        self.compare = compare
        self.compare_current_kind = compare_current_kind
        self.compare_index = compare_index
        self.compare_item_key = compare_item_key
        self.compare_items = compare_items
        self.compare_loaded_paths = compare_loaded_paths
        self.compare_names = compare_names
        self.compare_note = compare_note
        self.compare_parts = compare_parts
        self.compare_published = compare_published
        self.compare_request_load = compare_request_load
        self.compare_resort = compare_resort
        self.compare_set_axis = compare_set_axis
        self.compare_tick_note = compare_tick_note
        self.compare_uid = compare_uid
        self.kind_state = kind_state
        self.project_kind_state = project_kind_state
        self.rebuild_compare_tree = rebuild_compare_tree
        self.refresh_compare = refresh_compare
        self.refresh_compare_now = refresh_compare_now
        self.set_compare_items = set_compare_items
        self.set_compare_parts = set_compare_parts
        self.sync_tree_selection = sync_tree_selection
        self.open_compare = open_compare
        super().__init__(core)
        core.ctx.stats_follow_eyes = self.stats_follow_eyes
        # the view in the one grammar (app/scene/panel_trees): its tree speaks
        # synthetic paths, and its rows follow an object replaced by another
        # by themselves
        self.panel_trees.add(
            "compare", vids=self._view_ids, opens=self._eye_opens, moves=self._follow_moves,
            held=self._held, hold=self._hold, to_real=self._real_paths, from_real=self._leaves_of,
            title=self._view_title)

    # ---- the session door ----------------------------------------------------------

    def session_compare_state(self):
        """What a session document keeps of the view: its items, the parts
        the session reads (an extract is its view's, it comes back with it),
        its tab and each kind tab's state."""
        selected = self._selected()
        return {"items": [dict(item) for item in self.compare_items()],
                "parts": [part for part in self.compare_parts() if part in selected],
                "tab": getattr(self.state, "ui_compare_tab", "") or "",
                "kinds": copy.deepcopy(self.compare["kinds"])}

    def session_compare_restore(self, saved):
        """The view as a document saved it, its items under new uids. Returns
        {the uid an item was saved under: its uid now}."""
        saved = saved or {}
        renamed, items = {}, []
        for item in saved.get("items") or ():
            new = dict(item)
            new["uid"] = self.compare_uid()
            if item.get("uid"):
                renamed[item["uid"]] = new["uid"]
            items.append(new)
        self.state.ui_compare_items = items
        parts = list(saved.get("parts") or ())
        self.set_compare_parts(parts)
        self._restore_kinds(saved, renamed)
        if saved.get("tab"):
            self.state.ui_compare_tab = saved["tab"]
        # what it holds waits for its values, as a tick's does: the document's
        # reads may still be on their way, and what it does not read is read
        plan = self._tick_plan([item["path"] for item in items if item.get("path")], items)
        selected = self._selected()
        stuck = self._read_plan(plan, [part for part in parts if part not in selected])
        if plan["to_load"]:
            self.rebuild_compare_tree()
        self.open_compare()
        self.refresh_compare_now()
        self.compare_tick_note(stuck)
        return renamed

    def _restore_kinds(self, saved, renamed):
        """Each kind tab's state as the document `saved` says it, its baseline
        and its cross-plot's axes on the items' new uids (`renamed`)."""
        for kind, tab in (saved.get("kinds") or {}).items():
            tab = dict(tab)
            tab.pop("transposed", None)  # what an older document may hold
            for slot in ("baseline", "xplot_x", "xplot_y"):
                tab[slot] = renamed.get(tab.get(slot), tab.get(slot) or "")
            # a document saved with no parts knew no Mean (L) either: not left
            # out of its metrics by a choice
            if "parts" not in saved and "visible_metrics" in tab:
                tab["visible_metrics"] = [metric for metric in compare_matrix._METRIC_KEYS
                                          if metric in tab["visible_metrics"] or metric == "Mean (L)"]
            if "dist_opts" in tab:
                tab["dist_opts"] = dict(COMPARE_DIST_OPTS, **tab["dist_opts"])
            # a document written by hand may say part of it: the rest is the
            # kind's default
            self.compare["kinds"].pop(kind, None)
            self.kind_state(kind).update(tab)

    # ---- "Stats" and the eyes of the 3D views' trees ----------------------------------

    def compare_add(self, entries):
        """"Stats": the entries join the selection, and the view opens on the
        kind of the last one; the rows of another kind leave, as an eye
        opened in a 3D view's tree has them (`stats_follow_eyes`)."""
        entries = [entry for entry in entries or () if isinstance(entry, dict) and entry.get("path")]
        if not entries:
            return
        self._keep_kinds_of([entry["path"] for entry in entries])
        self._join_selection(entries)
        self.state.ui_compare_tab = self._kind_of(entries[-1]["path"])
        self.controller.open_compare()
        self.refresh_compare()

    def _join_selection(self, entries):
        """Each entry ({path, real, ts}) joins the selection at the realization
        / time step it reads — one already there at the same coordinates is not
        doubled, and nothing else leaves: the kind rule is the tree's tick and
        eye. What is not read is read, exactly as a tick in the tree reads it."""
        entries = [{"path": entry["path"],
                    "real": compare_dispatch._int_or_none(entry.get("real")),
                    "ts": compare_dispatch._int_or_none(entry.get("ts"))}
                   for entry in entries or () if isinstance(entry, dict) and entry.get("path")]
        if not entries:
            return
        items = self.compare_items()
        have = {(item["path"], item["real"], item["ts"]) for item in items}
        fresh = []
        for entry in entries:
            coordinates = (entry["path"], entry["real"], entry["ts"])
            if coordinates not in have:
                have.add(coordinates)
                fresh.append(entry)
        if not fresh:
            return
        known = {item["path"] for item in items}
        new_paths = list(dict.fromkeys(entry["path"] for entry in fresh if entry["path"] not in known))
        plan = self._tick_plan([item["path"] for item in items] + new_paths, items)
        stuck = self._read_plan(plan)
        # the entries of a new property carry their own coordinates: they
        # take the place of the default entry the plan added
        merged = [item for item in plan["items"] if item["path"] not in new_paths] + fresh
        # the leaf of a property being read says so, as it does on a tick —
        # unless no view is open yet to hold a tree
        self._write_items(merged, rebuild=bool(plan["to_load"]))
        self.compare_tick_note(stuck)

    def stats_follow_eyes(self, opened, closed):
        """An eye of a 3D view's tree opened or closed: the Statistics view's on
        the same objects follows — a property its row, a part its rows. What the
        one-eye-per-grid rule closes by itself stays here: this view shows
        several properties of one grid."""
        parts = set(stats_supports.assembly_parts(self.tree))
        held = self.compare_parts()
        kept = ([part for part in held if part not in closed]
                + [part for part in opened if part in parts and part not in held])
        if kept != held:
            self.set_compare_parts(kept)
        self._keep_rows(lambda item: item["path"] not in closed)
        properties = [path for path in opened if node_facts.is_property(self.tree, path)]
        self._keep_kinds_of(properties)
        self._join_selection([{"path": path} for path in properties])
        self.refresh_compare()

    def _keep_kinds_of(self, paths):
        """The properties among `paths` are the kind last asked for: the rows
        of another kind leave, as an eye of this view's own tree has them
        (`_eye_opens`)."""
        properties = [path for path in paths if node_facts.is_property(self.tree, path)]
        if not properties:
            return
        kinds = {self._kind_of(path) for path in properties}
        self._keep_rows(lambda item: self._kind_of(item["path"]) in kinds)

    def _keep_rows(self, keep):
        """The items `keep(item)` accepts stay; written only when one leaves."""
        items = self.compare_items()
        rows = [item for item in items if keep(item)]
        if len(rows) != len(items):
            self.set_compare_items(rows)

    # ---- the tree's checkboxes and what the view holds ------------------------------------

    def compare_tree_map(self):
        """The docked tree's synthetic path -> real property path (the
        harness ticks through it, as a click would)."""
        return dict(self.compare["path_map"])

    def compare_tree_paths(self, view_id, paths):
        """What the panel holds, said from outside its tree (the assistant's
        undo, a harness). The cap is a QUESTION, not a refusal: see
        `_apply_tick`."""
        self._hold_properties(view_id, paths, max_load=tick_confirm.MAX_TICK_LOAD)

    def _real_paths(self, paths):
        """The real property paths a set of ticked tree paths stands for: a
        leaf is itself, a KIND or REPRESENTATION folder is every leaf under
        it — the widget sends the folder's own path and the cascade is the
        server's, exactly as in the data tree."""
        path_map = self.compare["path_map"]
        ticked = []
        for synthetic in paths or ():
            hits = ([path_map[synthetic]] if synthetic in path_map
                    else [real for leaf, real in path_map.items() if leaf.startswith(f"{synthetic}/")])
            for real in hits:
                if real not in ticked:
                    ticked.append(real)
        return ticked

    def _hold_properties(self, view_id, paths, max_load=None):
        """The properties the panel holds, folders cascaded (a part it holds
        is no item: `_hold`)."""
        view_id = str(view_id or "")
        incoming = [path for path in (paths or ()) if path and not _is_part(path)]
        published = self.compare_published
        if view_id in published and set(incoming) == {path for path in published[view_id] if not _is_part(path)}:
            # the server's own rewrite coming back, not a gesture
            return
        self._apply_tick(view_id, self._real_paths(incoming), max_load=max_load)

    def _apply_tick(self, view_id, ticked, max_load=None):
        """One new item (default real / time) per newly ticked property,
        every item of an unticked one dropped. A property the session has
        not read is LOADED by the tick — through `selected_paths`, the very
        channel the data tree writes, so every cascade of the load pipeline
        applies — and its item waits, saying so, until the values are there.
        An untick leaves the view and nothing else: unloading here
        would pull the property out of the 3D views showing it.
        Above `max_load` unread properties the tick ASKS first and this
        returns having changed nothing."""
        items = self.compare_items()
        plan = self._tick_plan(ticked, items, max_load=max_load)
        if plan["confirm"]:
            self._ask_first(view_id, ticked, plan["confirm"])
            return
        stuck = self._read_plan(plan)
        if plan["to_load"]:
            # the leaves of the properties being read now say "loading",
            # and the rebuild writes the selection once
            self.rebuild_compare_tree(plan["items"])
        elif plan["items"] != items:
            self.set_compare_items(plan["items"])
        else:
            # nothing changed but the widget may hold a folder tick: give it
            # back the leaves it actually stands for
            self.sync_tree_selection()
        self.compare_tick_note(stuck)

    def _tick_plan(self, paths, items, max_load=None):
        """What ticking `paths` means for `items` (engine/compare_tree.tick_plan),
        over what the session holds and what it waits for."""
        return compare_tree.tick_plan(paths, items, self.compare_loaded_paths(), self.compare["pending"],
                                      max_load=max_load)

    def _read_plan(self, plan, also=()):
        """What `plan` waits for kept, its reads and `also` asked; gives what
        will never come (`compare_request_load`)."""
        self.compare["pending"] = plan["pending"]
        return self.compare_request_load(plan["to_load"] + list(also))

    def _ask_first(self, view_id, ticked, to_read):
        """One click that would read more than it can show asks first —
        through the SAME box as every other tree (`ask_tick`). The plan is
        kept here and replayed on a yes: nothing is read, nothing joins the
        view, and the boxes stay as the user left them until the
        answer (`sync_tree_selection` stands back meanwhile)."""
        self.compare["confirm"] = {"vid": str(view_id or ""), "ticked": list(ticked)}
        self.ask_tick(len(to_read), self._confirmed, self._declined, shown=False)

    def _confirmed(self):
        """A yes: the tick that asked is replayed, uncapped."""
        request = self.compare["confirm"]
        self.compare["confirm"] = None
        if request:
            self._apply_tick(request["vid"], request["ticked"])

    def _declined(self):
        """A no: nothing was read, the boxes go back to what the view holds."""
        self.compare["confirm"] = None
        self.sync_tree_selection()

    def _on_compare_tick(self, compare_tick=None, **_changes):
        """A checkbox of the Statistics tree: read or unload, as anywhere —
        the synthetic paths ticked or unticked turned into the properties
        they stand for (a folder is every property under it)."""
        event = compare_tick if isinstance(compare_tick, dict) else None
        if not event:
            return
        view_id = str(event.get("vid") or "")
        boxes = {path for path in (event.get("paths") or []) if path}
        before = set(getattr(self.state, f"compare_tree_loaded__{view_id}", None) or [])
        # a folder stands for what is under it, and a recipe is nothing to read
        added = [path for path in self._real_paths(sorted(boxes - before)) if not derived_props.is_derived(path)]
        removed = set(self._real_paths(sorted(before - boxes)))
        selection = [path for path in (getattr(self.state, "selected_paths", None) or []) if path not in removed]
        selection += [path for path in added if path not in selection]
        self.tree_tick(view_id, "compare", selection)

    def _on_loaded_boxes(self, **_changes):
        self._sync_tree_loaded()

    def _sync_tree_loaded(self):
        """The Statistics tree's checkboxes, and the eyes they offer, in the
        view when it is open. A recipe has an eye and no box."""
        boxes = self._leaves_of(self._selected())
        able = self._held_leaves()
        for view_id in list(self.compare["views"]):
            self._publish(f"compare_tree_loaded__{view_id}", boxes)
            self._publish(f"compare_tree_eyeable__{view_id}", able)

    def _held_leaves(self):
        """The synthetic paths whose object the session holds: its selection,
        and the recipes, which no selection holds. They may carry an eye."""
        selected = self._selected()
        return [leaf for leaf, real in self.compare["path_map"].items()
                if real in selected or derived_props.is_derived(real)]

    # ---- the eyes of the docked trees ----------------------------------------------------

    def compare_tree_eye(self, view_id, event):
        """An eye clicked in the docked tree: in this panel or not, as in
        every panel's tree (`_eye_opens`, `_hold`)."""
        event = event if isinstance(event, dict) else {}
        paths = _eye_paths(event)
        if not paths:
            return
        # the one grammar: the eye of the Statistics tree is "in the view"
        self.panel_trees.eye("compare", str(view_id or ""), paths, _eye_on(event))

    def panel_tree_eye(self, view_id, event, kind=None):
        """An eye clicked in the well-log or Log <-> Grid tree: "in this panel"
        (the one grammar, app/scene/panel_trees) — the well, the row taken in
        or let go; nothing is read or unloaded."""
        event = event if isinstance(event, dict) else {}
        paths = [path for path in _eye_paths(event) if path]
        if not paths:
            return
        view_id = str(view_id or "")
        kind = kind or self.panel_trees.kind_of(view_id)
        self.panel_trees.eye(kind, view_id, paths, _eye_on(event))

    def panel_tree_eyes(self, view_id, kind):
        """The eyes of ONE docked tree, published on demand: a panel that
        opens calls this from its tree, because a well-log panel is not a
        render panel and its arrival changes no list anybody else watches —
        without it the tree would come up with no eye at all until an
        unrelated click in a 3D view."""
        view_id = str(view_id or "")
        shown = list(self._visible_paths())
        able = self._panel_tree_eyeable()
        self._publish(f"{kind}_tree_eye__{view_id}", shown)
        self._publish(f"{kind}_tree_shown__{view_id}", able)

    def sync_panel_tree_eyes(self):
        """The eyes of the three docked trees: which paths a 3D view is
        SHOWING, and which ones it could show. The well-log and Log <-> Grid
        trees speak the assembly's own paths; the Statistics view's are
        synthetic and keep their own mapping."""
        self.sync_compare_eyes()
        views = self.multi_view()
        if views is None:
            return
        for kind in ("welllog", "reconcile"):
            for view_id in views.panel_ids_of_kind(kind):
                self.panel_tree_eyes(view_id, kind)

    def sync_compare_eyes(self):
        """The docked tree's eyes, in its synthetic paths: which properties
        a 3D view is SHOWING, and which ones it could show (the ones the
        session holds — an eye on a property with no values would be a door
        onto nothing)."""
        if not self.compare["views"]:
            return
        # and its boxes: a view opened on a tree the same as before (nothing
        # read since) gets them from here, no change of the tree announcing it
        self._sync_tree_loaded()
        held = set(self.compare_loaded_paths())
        eyes = self._leaves_of(self._visible_paths())
        able = self._leaves_of(held)
        for view_id in list(self.compare["views"]):
            self._publish(f"compare_tree_eye__{view_id}", eyes)
            self._publish(f"compare_tree_shown__{view_id}", able)

    def _on_render_panels(self, **_changes):
        """The 3D views changed. A view that CLOSES takes its eyes with it, and
        nothing else says so: its own eye set is nulled by the per-view
        teardown, which marks the view dead first, so `on_eye_changed`
        returns before it can tell the docked trees. This list is published
        once the view is out of the manager — the earliest moment the eyes
        can be counted without it."""
        self.sync_panel_tree_eyes()

    def _on_eyeable(self, **_changes):
        """What a 3D view COULD show has just changed, and that — nothing
        else — is what an eye is offered on."""
        self.sync_panel_tree_eyes()

    def _panel_tree_eyeable(self):
        """What a 3D view could show: the representations, the arrays and the
        wellbore markers the session holds. An eye on anything else would be
        a door onto nothing — which is the only thing that ever gates an eye.

        Markers have their own bucket (`data_load._update_marker_tracking`)
        and are exactly what the log tree is about: left out, a marker a 3D
        view is showing would sit in the tree with no eye to close it."""
        return (list(getattr(self.state, "ui_loaded_rep_paths", None) or [])
                + list(getattr(self.state, "ui_loaded_array_paths", None) or [])
                + list(getattr(self.state, "ui_loaded_marker_paths", None) or []))

    def _render_view_ids(self):
        """The 3D views open."""
        views = self.multi_view()
        if views is None:
            return []
        return [view_id for view_id in views.view_ids() if per_view_state.is_live(view_id)]

    def _visible_paths(self):
        """Every path a 3D view is showing, all views taken together."""
        seen = set()
        for view_id in self._render_view_ids():
            seen.update(getattr(self.state, f"visible_paths__{view_id}", None) or [])
        return seen

    def _publish(self, key, paths):
        """`paths` written to the state key `key` when it holds another set."""
        if set(getattr(self.state, key, None) or []) != set(paths):
            self.state[key] = paths

    # ---- the view in the one grammar (app/scene/panel_trees) -----------------------------

    def _view_ids(self):
        """The Statistics views open (one at most)."""
        return list(self.compare["views"])

    def _held(self, view_id):
        """What the view holds, in its tree's paths: the ticks last published."""
        return sorted(self.compare_published.get(view_id) or ())

    def _leaves_of(self, real_paths):
        """The tree's synthetic paths that stand for one of `real_paths`."""
        real_paths = set(real_paths)
        return [leaf for leaf, real in self.compare["path_map"].items() if real in real_paths]

    def _view_title(self, view_id):
        """The view's title, as a question about it names it."""
        views = self.multi_view()
        return views.title_of(view_id) if views is not None else "Statistics"

    def _eye_opens(self, view_id, paths):
        """An eye opened in the docked tree. On a part: it joins what the panel
        holds, all the rest staying. On properties: every property of their
        kinds the session holds, no property of another kind, the parts held
        staying. The properties asked for are kept for the 3D view in use
        (`_hold`)."""
        held = self._held(view_id)
        parts = list(dict.fromkeys(path for path in held + list(paths) if _is_part(path)))
        properties = [path for path in paths if not _is_part(path)]
        if not properties:
            return [path for path in held if not _is_part(path)] + parts
        path_map = self.compare["path_map"]
        self.compare["asked"] = [path_map[path] for path in properties if path in path_map]
        kinds = {self._kind_of(path_map.get(path)) for path in properties}
        same = [leaf for leaf in self._held_leaves()
                if not _is_part(leaf) and self._kind_of(path_map.get(leaf)) in kinds]
        return same + [path for path in properties if path not in same] + parts

    def _hold(self, view_id, paths):
        """What the panel holds, in the tree's paths: the parts have rows (an
        extract, not in those paths, is left to its own eye), the rest is the
        selection. It asks nothing: a tick's read was asked about before it
        got here, an eye reads nothing. The 3D view in use follows, the
        properties whose eye was asked for (`_eye_opens`) given last: they
        paint their grid, over those of their kind that came with them."""
        path_map = self.compare["path_map"]
        before = set(self.compare_published.get(view_id) or ())
        asked = self.compare.pop("asked", ())
        opened = [path_map[path] for path in paths if path in path_map and path not in before]
        self._eyes_follow(sorted(opened, key=lambda path: path in asked),
                          [path_map[path] for path in before if path in path_map and path not in set(paths)])
        self.set_compare_parts([path_map[path] for path in paths if _is_part(path) and path in path_map]
                               + [part for part in self.compare_parts() if stats_supports.is_extract(part)])
        self._hold_properties(view_id, paths)

    def _eyes_follow(self, opened, closed):
        """The eyes of the 3D view in use follow this panel's, on the same
        objects. Several on one grid: the pass keeps the last, a grid is painted
        by one property; one in the other domain is drawn converted, as a tick
        there does."""
        view_ids = self._render_view_ids()
        view_id = getattr(self.state, "fespp_last_render_panel_id", None)
        view_id = view_id if view_id in view_ids else (view_ids[0] if view_ids else "")
        if not view_id:
            return
        eyes = self.core.eyes
        shown = eyes.get(view_id)
        kept = [path for path in shown if path not in closed]
        fresh = [path for path in opened if path not in kept]
        if fresh or len(kept) != len(shown):
            eyes.set(view_id, kept + fresh)
            tick = getattr(self.ctx, "view_domain_tick", None)
            if tick is not None and fresh:
                tick(view_id, fresh)

    def _follow_moves(self, moved):
        """Objects replaced by a new version (`moved(path) -> path`): the rows
        on them read it, once its values are there. Whoever replaces them
        selects it next, what the session still reads of the old one; meanwhile
        it waits, as a tick's read does. A recipe stays on its grid, and says
        so when that one leaves."""
        items = self.compare_items()
        selected = self._selected()
        followed = [dict(item, path=moved(item["path"])) if item["path"] in selected else item for item in items]
        if followed != items:
            loaded = set(self.compare_loaded_paths())
            self.compare["pending"].update({now["path"]: compare_dispatch.LOADING
                                            for now, was in zip(followed, items)
                                            if now["path"] != was["path"] and now["path"] not in loaded})
            # the tree lists it from now on: what comes next holds it by its leaf
            self._write_items(followed, rebuild=True)
        self.set_compare_parts([moved(part) for part in self.compare_parts()])

    def _write_items(self, items, rebuild):
        """The selection written once: by the tree's rebuild when `rebuild`
        and a view is open to hold the tree, else as it is."""
        if rebuild and self.compare["views"]:
            self.rebuild_compare_tree(items)
        else:
            self.set_compare_items(items)

    # ---- the tree's layout and right-click menu --------------------------------------------

    def compare_tree_layout(self, mode):
        """The docked tree's layout: by kind the server builds it, else the widget
        groups the representations it is given."""
        self.state.ui_compare_tree_layout = str(mode or "") or "kind"
        self.rebuild_compare_tree()

    def compare_tree_action(self, _view_id, event):
        """The right-click menu of the docked tree: the baseline, and what the
        file knows about the object, which needs nothing read. The widget's
        `when` offers the baseline on what the panel holds."""
        event = event if isinstance(event, dict) else {}
        action = event.get("action")
        real = self.compare["path_map"].get(event.get("path"))
        if not action or not real:
            return
        if action == "compare-health":
            self.controller.health_focus(real)
        elif action == "compare-baseline":
            self._toggle_baseline(real)

    def _toggle_baseline(self, real):
        """"Set as baseline" on a property the panel holds; on the baseline
        itself, back to plain statistics."""
        hit = next((item for item in self.compare_items() if item.get("path") == real), None)
        if hit is None:
            self.compare_note(
                f"{self.compare_names([real])} is no longer in the statistics,"
                " so there is nothing to act on. Tick it again to put it"
                " back.")
            return
        # the tree names any kind: its tab shows what the gesture did
        own = self._kind_of(real)
        self.state.ui_compare_tab = own
        uid = hit.get("uid") or self.compare_item_key(hit)
        self.compare_set("baseline", "" if self.kind_state(own)["baseline"] == uid else uid)

    # ---- the widget's one `set` channel -------------------------------------------------

    def compare_set(self, key, value):
        """One entry point for the Statistics widget: the widget names the
        control, the server writes the var or edits the selection, and
        recomputes what the active tab shows (the tab, the baseline, a
        histogram option); the other gestures redraw what they change. The
        docked tree is opened by the panel's own header button, as in every
        other panel — the widget has no say in it, and no `view_id` to send."""
        if self._on_following_row(key, value):
            return
        items = self.compare_items()
        kind = self.compare_current_kind()
        if key == "tab":
            self._show_tab(value)
        elif key == "xplot_axis":
            self.compare_set_axis(*_pair(value))
            return
        elif key == "baseline":
            self._set_baseline(items, kind, value)
        elif key in ("remove", "unpin"):
            self._drop_row(items, value)
            return
        elif key == "pin":
            self._pin_row(items, value)
            return
        elif key == "pin_all":
            self._pin_all(items, *_pair(value))
            return
        elif key == "unpin_all":
            self._unpin_all(items, value)
            return
        elif key in ("real", "ts"):
            self._move_row(items, key, *_pair(value))
            return
        elif key == "visible_metrics":
            self._show_metrics(kind, value)
            return
        elif key == "sort":
            self._sort_tab(kind, *_pair(value, ("", True)))
            return
        elif key == "dist_opt":
            if not self._set_dist_opt(kind, value):
                return
        elif key == "note":
            # the reader closed the note band
            self.state.ui_compare_note = ""
            return
        else:
            return
        self.refresh_compare()

    def _show_tab(self, kind):
        """The tab of `kind`, else the first one."""
        labels = [tab["kind"] for tab in (getattr(self.state, "ui_compare_kinds", None) or [])]
        self.state.ui_compare_tab = kind if kind in labels else (labels[0] if labels else "")

    def _set_baseline(self, items, kind, ref):
        """The baseline is an ITEM (its uid): it follows the row, whatever
        realization or time step it is moved to; it is its own kind's,
        whichever tab is shown. A row that is not there: the tab's own goes."""
        index = self.compare_index(items, ref)
        if index is not None:
            own = self._kind_of(items[index]["path"])
            self.kind_state(own)["baseline"] = items[index].get("uid") or ""
        elif kind:
            self.kind_state(kind)["baseline"] = ""

    def _drop_row(self, items, ref):
        """ONE row, not every item of that property: a pinned copy and its
        source share an item key until the source moves on."""
        index = self.compare_index(items, ref)
        if index is not None:
            self.set_compare_items(items[:index] + items[index + 1:])

    def _pin_row(self, items, ref):
        """A row's pin: a copy of the row as it is read now, its realization
        and time step fixed; the source row keeps its pickers and moves on."""
        index = self.compare_index(items, ref)
        if index is None:
            return
        source = items[index]
        options = self._axis_options(source["path"])
        if not (options.get("reals") or options.get("ts")):
            self.compare_note(f"{self.compare_names([source['path']])} has neither realization"
                              " nor time step: nothing to pin a copy at.")
            return
        if (source["real"], source["ts"]) in _pinned_at(items, source["path"]):
            self.compare_note(f"{self.compare_names([source['path']])} has a pinned row at this"
                              " realization and time step already.")
            return
        self.set_compare_items(items + [_pinned_row(source["path"], source["real"], source["ts"])])

    def _pin_all(self, items, ref, axis):
        """One pinned copy per time step (or per realization) of the item's
        property, at the item's other coordinate — a row's "Pin all Time Steps"."""
        index = self.compare_index(items, ref)
        if index is None or axis not in ("ts", "real"):
            return
        source = items[index]
        options = self._axis_options(source["path"])
        values = [option.get("value") for option in (options.get("ts" if axis == "ts" else "reals") or [])]
        values = [int(value) for value in values if value is not None]
        axis_name = "time step" if axis == "ts" else "realization"
        if not values:
            self.compare_note(f"{self.compare_names([source['path']])} has no {axis_name} to pin one row per.")
            return
        have = _pinned_at(items, source["path"])
        fresh = []
        for value in values:
            real, time_step = (source["real"], value) if axis == "ts" else (value, source["ts"])
            if (real, time_step) not in have:
                fresh.append(_pinned_row(source["path"], real, time_step))
        if not fresh:
            self.compare_note(f"{self.compare_names([source['path']])}: every {axis_name} is already pinned.")
            return
        self.set_compare_items(items + fresh)

    def _unpin_all(self, items, ref):
        """Every pinned copy of the item's property goes; the sources stay."""
        index = self.compare_index(items, ref)
        if index is None:
            return
        path = items[index]["path"]
        kept = [item for item in items if not (item["path"] == path and item.get("pinned"))]
        if len(kept) == len(items):
            self.compare_note(f"{self.compare_names([path])} has no pinned row.")
            return
        self.set_compare_items(kept)

    def _move_row(self, items, axis, ref, value):
        """A row read at another realization (`axis` "real") or time step ("ts")."""
        index = self.compare_index(items, ref)
        if index is None:
            return
        items[index][axis] = int(value) if value is not None else None
        self.set_compare_items(items)

    def _show_metrics(self, kind, metrics):
        """The metrics the tab shows: a pure display key, written and no more."""
        if not kind:
            return
        wanted = set(metrics or [])
        self.kind_state(kind)["visible_metrics"] = [metric for metric in compare_matrix._METRIC_KEYS
                                                    if metric in wanted]
        self.project_kind_state()

    def _sort_tab(self, kind, sort_key, ascending):
        """The tab sorted by a column of its matrix: the rows already computed
        are reordered."""
        if not kind:
            return
        tab = self.kind_state(kind)
        tab["sort_key"] = sort_key if sort_key in compare_matrix.SORT_KEYS else ""
        tab["sort_asc"] = bool(ascending)
        self.project_kind_state()
        self.compare_resort()

    def _set_dist_opt(self, kind, option):
        """One histogram option of one kind's tab, `option` = [name, value];
        True when it changed."""
        if not kind or not isinstance(option, (list, tuple)) or len(option) != 2:
            return False
        name, value = option
        options = dict(COMPARE_DIST_OPTS, **self.kind_state(kind)["dist_opts"])
        if name == "nbins":
            try:
                options["nbins"] = max(2, min(500, int(value)))
            except (TypeError, ValueError):
                return False
        elif name in ("log_y", "cumulative"):
            options[name] = bool(value)
        elif name == "mode" and value in ("bars", "line", "curve"):
            options["mode"] = value
        elif name == "norm" and value in ("count", "density", "probability"):
            options["norm"] = value
        else:
            return False
        self.kind_state(kind)["dist_opts"] = options
        return True

    def _on_following_row(self, key, value):
        """A gesture naming a row that follows an item: `remove` closes a
        part's eye, all its rows going; the others are refused, said. False
        when the gesture is not about such a row."""
        if key not in _NOT_ON_FOLLOWING:
            return False
        ref = value[0] if isinstance(value, (list, tuple)) and value else value
        row = self._following_row(ref)
        if row is None:
            return False
        if key == "remove" and not compare_rows.is_view_row(row):
            self.set_compare_parts([part for part in self.compare_parts() if part != row["support"]])
        else:
            self.compare_note(f"{row.get('label') or ref}: {_NOT_ON_FOLLOWING[key]}.")
        return True

    def _following_row(self, ref):
        """The row of the matrix `ref` names when it follows an item, else None."""
        row = (getattr(self.state, "ui_compare_rows", None) or {}).get(str(ref or ""))
        return row if row and row.get("support") else None

    def _axis_options(self, path):
        """What a property can be read at; nothing when that cannot be said."""
        try:
            return crossplot_dispatch.axis_options(self.state, self.tree, path)
        except Exception as exc:
            print(f"[fespp] compare axes of {path!r}:", exc, flush=True)
            return {"reals": [], "ts": []}

    # ---- small readings -------------------------------------------------------------------

    def _selected(self):
        """What the session reads (`selected_paths`), as a set."""
        return set(getattr(self.state, "selected_paths", None) or [])

    def _kind_of(self, path):
        """The kind tab a property is shown under (engine/compare_dispatch)."""
        return compare_dispatch._kind_label(self.tree, path)


def _is_part(path):
    """A path of the docked tree on a part of a grid, or on a folder of them."""
    return node_facts.is_under(path, [compare_tree.PARTS_FOLDER])


def _eye_paths(event):
    """The paths an eye click names: its `paths`, else its one `path`."""
    return list(event.get("paths") or ([event["path"]] if event.get("path") else []))


def _eye_on(event):
    """Whether an eye click opens (True) or closes (False) what it names; None
    toggles."""
    return bool(event["visible"]) if "visible" in event else None


def _pair(value, default=(None, None)):
    """The first two entries of a list the widget sends, padded with
    `default`; `default` itself when it sends no list."""
    return (list(value) + list(default))[:2] if isinstance(value, (list, tuple)) else default


def _pinned_at(items, path):
    """The coordinates a property has a pinned row at."""
    return {(item["real"], item["ts"]) for item in items if item["path"] == path and item.get("pinned")}


def _pinned_row(path, real, time_step):
    """A copy of a row, kept at its realization and time step."""
    return {"path": path, "real": real, "ts": time_step, "pinned": True}
