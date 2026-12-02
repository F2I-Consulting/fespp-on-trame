"""Well ↔ model reconciliation by kind (engine/reconcile_dispatch): the Log ↔
Grid table, where the model contradicts the logs, zone by zone.

A view that chooses its own content (the principle the Statistics and
well-log panels follow): its tree holds LOG CHANNELS (Well tab) and GRID
PROPERTIES (Reservoir tab). A tick puts the object in this table and reads
it, born hidden (`panel_tick_read`); an untick takes it out of the table and
unloads nothing. The log view's wells also feed it ("Add to Well Log view"):
the two doors merge."""
from functools import partial

from fesviz.engine import data_facts
from fesviz.engine import tree_grammar
from fesviz.engine.utils import csv_export
from fesviz.units.base import Unit


class Reconcile(Unit):
    """The server side of the Log ↔ Grid view (the widget
    `fesviz_reconcile`, mounted by app/views/reconcile_panel) and of its own
    tree (app/views/widgets/reconcile_tree).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, the tree, the sources, the panel trees and the
    multi-view. The rest is named:

    - `defer(name, fn)`: `fn` one turn later, the views of kind `name` busy until it is done (units/heavy);
    - `display_title(path, fallback)`: the name a node is shown by (app/features/node_helpers);
    - `is_property_path(path)`: whether a node is a property (app/features/stepped_read);
    - `panel_tick_read(paths, on_cancel, on_go)`: a panel's tick, read into no 3D view (app/features/stepped_read);
    - `say(text)`: a word in the session's snackbar (app/features/node_helpers);
    - `wellbore_of(path)`: the wellbore a node belongs to (units/welllog, made after this unit).
    """

    # the top bar's door and the table's gestures; its tree's
    controllers = ("open_reconcile", "reconcile_compute", "reconcile_auto_pairs", "reconcile_set_pairs",
                   "reconcile_tree_ticks", "reconcile_tree_paths", "reconcile_tree_action")
    watches = (("ui_welllog_wells selected_paths ui_loaded_array_paths ui_strati_columns ui_reconcile_logs"
                " ui_reconcile_dropped ui_loaded_rep_paths", "_on_reconcile_inputs"),)
    # the table; the panel's OWN logs (channels ticked in its tree) and what
    # its tree took out of the table (channels, grid properties): out of
    # the table, still loaded; per view, its tree's checkboxes
    owned_keys = {"ui_reconcile": {}, "ui_reconcile_logs": [], "ui_reconcile_dropped": [],
                  "reconcile_tree_selected__": None}

    def __init__(self, core, *, defer, display_title, is_property_path, panel_tick_read, say, wellbore_of):
        self.source_registry = core.source_registry
        self.panel_trees = core.panel_trees
        self.defer = defer
        self.display_title = display_title
        self.is_property_path = is_property_path
        self.panel_tick_read = panel_tick_read
        self.say = say
        self.wellbore_of = wellbore_of
        # None = automatic pairing (by kind, else by name); a list = the
        # user's own, kept until they ask for the automatic ones again
        self.pairs = None
        # the sampling step along the wells
        self.step = 1.0
        # the tick set last PUBLISHED per view: an untick is read against it,
        # never against the session's selection (the well-log tree's rule, for
        # the same reason — the server's own rewrite coming back is no gesture)
        self.published = {}
        super().__init__(core)
        # Log <-> Grid in the one grammar (app/scene/panel_trees): the eye of its
        # tree is "in this table"
        self.panel_trees.add(
            "reconcile", vids=self._panel_ids, held=self._held,
            hold=lambda view_id, paths: self.reconcile_tree_paths(view_id, paths, read=False),
            title=self._panel_title)

    # ---- the table ------------------------------------------------------------------

    def _table_inputs(self):
        """(wells, selected) the table reads, merged from its two doors:
        the log view's wells and the panel's own tree
        (`reconcile_dispatch.session_inputs`)."""
        from fesviz.engine import reconcile_dispatch
        return reconcile_dispatch.session_inputs(
            getattr(self.state, "ui_welllog_wells", None) or [],
            getattr(self.state, "ui_reconcile_logs", None) or [],
            getattr(self.state, "ui_reconcile_dropped", None) or [],
            getattr(self.state, "selected_paths", None) or [],
            self.wellbore_of,
            lambda wellbore: reconcile_dispatch.channel_paths(self.tree, wellbore))

    def _refresh_table(self):
        """The table made again one turn later, behind its view's bar."""
        self.defer("reconcile", self._table_now)

    def _table_now(self):
        """The table made again, while its view is open."""
        multi_view = self.multi_view()
        if multi_view is None or not multi_view.panel_ids_of_kind("reconcile"):
            return
        from fesviz.engine import reconcile_dispatch
        try:
            wells, selected = self._table_inputs()
            table = reconcile_dispatch.compute(
                self.state, self.tree, self.source_registry,
                pairs=self.pairs, step=self.step,
                wells=wells, selected=selected,
                dropped=getattr(self.state, "ui_reconcile_dropped", None) or [])
            table["csv"] = reconcile_dispatch.csv_payload(table)
            self.state.ui_reconcile = table
        except Exception as exc:
            print("[fespp] reconcile error:", exc, flush=True)
            self.state.ui_reconcile = {"rows": [], "pairs": [], "logs": [],
                                       "props": [], "note": f"error: {exc}",
                                       "csv": dict(csv_export.EMPTY_PAYLOAD)}

    def open_reconcile(self):
        """Open (or focus) the Log ↔ Grid table — session-level like the log
        view it reads from."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        try:
            multi_view.add_view(kind="reconcile")   # singleton -> opens or focuses
        except Exception as exc:
            print("[fespp] open reconcile view error:", exc, flush=True)
        self._refresh_table()

    def reconcile_compute(self, step=None):
        """The table made again, at the sampling step `step` when one is given."""
        try:
            if step is not None:
                self.step = max(0.05, float(step))
        except (TypeError, ValueError):
            print(f"[fespp] reconcile step kept at {self.step!r}:"
                  f" {step!r} is not a number", flush=True)
        self._refresh_table()

    def reconcile_auto_pairs(self, *_args):
        """The automatic pairs again."""
        self.pairs = None
        self._refresh_table()

    def reconcile_set_pairs(self, pairs):
        """The reader's own pairs, a log and a property each."""
        self.pairs = [
            {"log": pair.get("log"), "prop": pair.get("prop"),
             "basis": pair.get("basis") or "manual"}
            for pair in (pairs or []) if pair.get("log") and pair.get("prop")]
        self._refresh_table()

    # ---- its own tree ---------------------------------------------------------------

    def _is_channel_path(self, path):
        """A log channel: a property under a wellbore."""
        if not self.is_property_path(path):
            return False
        node_id = self.tree.find_node_id(path)
        return (node_id is not None
                and self.tree.find_parent_node_id_with_type(node_id, "Wellbore") is not None)

    def _is_grid_prop_path(self, path):
        """A property the table can sample along a well: on an IJK or an
        unstructured grid (`reconcile_dispatch.grid_properties`' test)."""
        if not self.is_property_path(path) or self._is_channel_path(path):
            return False
        return data_facts.on_grid(self.tree, path)

    def _reconcile_leaf(self, path):
        """A node the table reads itself: a channel or a grid property."""
        return self._is_channel_path(path) or self._is_grid_prop_path(path)

    def _reconcile_leaves(self, paths):
        """What a tick set stands for in this table: a channel or a grid
        property is itself; a wellbore, a frame, a grid, a folder every
        channel and grid property under it (the cascade is the server's, in
        every tree)."""
        return tree_grammar.expand(paths, self._reconcile_leaf, self._leaves_under)

    def _leaves_under(self, path):
        """The channels and grid properties under the node `path`."""
        node_id = self.tree.find_node_id(path)
        if node_id is None:
            return []
        return [leaf for leaf in (self.tree.find_path(descendant)
                                  for descendant in self.tree.find_all_descendant_ids(node_id))
                if leaf and self._reconcile_leaf(leaf)]

    def _reconcile_ticks(self):
        """The panel tree's checkboxes ARE what the table holds: the channels
        it reads and the grid properties it can set them against."""
        wells, selected = self._table_inputs()
        held_wells = set(wells)
        channels = [path for path in selected
                    if self._is_channel_path(path) and self.wellbore_of(path) in held_wells]
        out = set(getattr(self.state, "ui_reconcile_dropped", None) or [])
        props = [path for path in (getattr(self.state, "ui_loaded_array_paths", None) or [])
                 if path not in out and self._is_grid_prop_path(path)]
        return channels + props

    def reconcile_tree_ticks(self, view_id):
        """Publish this tree's checkbox set, as the tree is built."""
        view_id = str(view_id or "")
        ticks = self._reconcile_ticks()
        self.published[view_id] = set(ticks)
        self.state[f"reconcile_tree_selected__{view_id}"] = ticks

    def _sync_trees(self):
        """Every open Log ↔ Grid tree shows what its table holds."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        live = set(multi_view.panel_ids_of_kind("reconcile"))
        for dead in [view_id for view_id in self.published if view_id not in live]:
            self.published.pop(dead, None)
        if not live:
            return
        ticks = self._reconcile_ticks()
        for view_id in live:
            name = f"reconcile_tree_selected__{view_id}"
            self.published[view_id] = set(ticks)
            if set(getattr(self.state, name, None) or []) != set(ticks):
                self.state[name] = ticks

    def reconcile_tree_paths(self, view_id, paths, read=True):
        """The Log ↔ Grid panel's own tree: a tick puts the channel or the
        grid property IN THIS TABLE and reads it, hidden; an untick takes it
        out of the table and unloads nothing. A wellbore, a frame, a grid or
        a folder stands for every channel or grid property under it."""
        view_id = str(view_id or "")
        incoming = {path for path in (paths or ()) if path}
        if view_id in self.published and incoming == self.published[view_id]:
            return   # the server's own rewrite coming back, not a gesture
        published = self.published.get(view_id, set())
        leaves = set(self._reconcile_leaves(sorted(incoming)))
        gained = [path for path in sorted(leaves) if path not in published]
        lost = [path for path in published if path not in leaves]
        self._say_if_empty(incoming - published)
        own, dropped = self._held_after(gained, lost)
        # what to read: the leaves just ticked, and a ticked wellbore itself,
        # whose cascade also brings its trajectory and its markers — the
        # zones the table is cut into
        wellbores = [path for path in sorted(incoming - published)
                     if (self.tree.find_type(self.tree.find_node_id(path)) or "") == "Wellbore"]
        selected = set(getattr(self.state, "selected_paths", None) or [])
        # an eye, a tick's take or an unload's prune (app/scene/panel_trees)
        # reads nothing
        reading = [path for path in gained + wellbores if path not in selected] if read else []
        take_in = partial(self._take_in, own, dropped, reading)
        if not read:
            take_in()
            return
        self.panel_tick_read(gained + wellbores, self._sync_trees, take_in)

    def _say_if_empty(self, ticked):
        """A tick that stands for nothing this table reads would come off
        again with no word said: the first such one of `ticked` says why."""
        for path in sorted(ticked):
            if not self._reconcile_leaves([path]):
                self.say(f"{self.display_title(path, 'That node')} holds no log channel"
                         " and no grid property — this table sets logs against"
                         " grid properties.")
                break

    def _held_after(self, gained, lost):
        """(own logs, dropped) once `gained` is in the table and `lost` out."""
        own = list(getattr(self.state, "ui_reconcile_logs", None) or [])
        dropped = list(getattr(self.state, "ui_reconcile_dropped", None) or [])
        new_own = [path for path in own if path not in lost]
        new_own += [path for path in gained if self._is_channel_path(path) and path not in new_own]
        new_dropped = [path for path in dropped if path not in gained]
        new_dropped += [path for path in lost if path not in new_dropped]
        return new_own, new_dropped

    def _take_in(self, own, dropped, reading):
        """The table holds `own` logs and leaves `dropped` out, as the tick
        goes ahead (`reading`: what it reads)."""
        moved = False
        if own != list(getattr(self.state, "ui_reconcile_logs", None) or []):
            self.state.ui_reconcile_logs = own
            moved = True
        if set(dropped) != set(getattr(self.state, "ui_reconcile_dropped", None) or []):
            self.state.ui_reconcile_dropped = dropped
            moved = True
        if not moved and not reading:
            # `_on_reconcile_inputs` re-syncs the boxes whenever what the
            # table holds or the read moves; when neither did, nothing
            # else will. Syncing HERE while a read goes ahead would run
            # before `_apply_selection` writes `selected_paths`: the boxes
            # would be published without the channel just ticked, then
            # with it, and the browser's echo of the first write would
            # come back as an untick, landing the log in
            # `ui_reconcile_dropped`.
            self._sync_trees()

    def reconcile_tree_action(self, view_id, event):
        """The panel tree's right-click menu: in or out of this table, and
        lighting the object up in a 3D view — through the routing the
        checkbox uses, so the menu and the tick cannot mean two things."""
        event = event if isinstance(event, dict) else {}
        action, path = event.get("action"), event.get("path")
        if not action or not path:
            return
        ticks = self._reconcile_ticks()
        if action == "reconcile-add":
            self.reconcile_tree_paths(view_id, ticks + ([path] if path not in ticks else []))
        elif action == "reconcile-remove":
            under = set(self._reconcile_leaves([path]))
            self.reconcile_tree_paths(view_id, [tick for tick in ticks if tick not in under])

    # ---- the panel in the one grammar -------------------------------------------------

    def _panel_ids(self):
        """The open Log ↔ Grid views."""
        multi_view = self.multi_view()
        return list(multi_view.panel_ids_of_kind("reconcile")) if multi_view is not None else []

    def _held(self, view_id):
        """What a Log ↔ Grid view holds: its tree's checkboxes."""
        return list(self._reconcile_ticks())

    def _panel_title(self, view_id):
        """The name of a Log ↔ Grid view."""
        return self.multi_view().title_of(view_id) if self.multi_view() is not None else "Log ↔ Grid"

    def _on_reconcile_inputs(self, **_changes):
        """What the table reads moved: the table and its trees follow."""
        self._refresh_table()
        self._sync_trees()
