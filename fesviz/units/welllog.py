"""The Well log view: what it holds (its own tree, the wells ticked in it, the
curves it draws of them) and its payload (engine/welllog_dispatch), rebuilt
when the wells, the read channels, the column or a cutoff move.

Other features add curves to it through `ctx.welllog_curve_providers`
([() -> [curve]], drawn dashed beside the measured logs) and follow it
through `ctx.welllog_listeners` ([(panel, payload) -> None])."""
from fesviz.engine import node_facts
from fesviz.engine import tree_grammar
from fesviz.engine import welllog_dispatch
from fesviz.units.base import Unit


class WellLog(Unit):
    """The server side of the Well log view (the widget `fesviz_welllog`,
    mounted by app/views/welllog_panel; its tree, app/views/widgets/welllog_tree).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the sources, the panel trees and the
    multi-view. The rest is named:

    - `defer(name, fn)`: `fn` one turn later, the views of kind `name` busy until it is done (app/features/heavy);
    - `display_title(path, fallback)`: the name a node is shown by (app/features/node_helpers);
    - `panel_tick_read(paths, on_cancel, on_go)`: a panel's tick, read into no 3D view (app/features/stepped_read);
    - `say(text)`: a word in the session's snackbar (app/features/node_helpers).
    """

    # what the log's tree, its panel and the doors to the log call; the
    # cutoffs are per view, a name no table here can spell: the panel
    # registers its own change handler and calls back through `refresh_welllog`
    controllers = ("welllog_tree_ticks", "welllog_tree_wells", "welllog_tree_action", "refresh_welllog")
    # ui_strati_columns belongs here: the column can land AFTER a well is
    # already in the panel, and without a rebuild that well keeps the empty
    # stratigraphic band it was first drawn with.
    watches = (("ui_welllog_wells selected_paths ui_loaded_rep_paths ui_strati_columns", "_on_welllog_inputs"),)
    # the wellbores sent to the log view; per log view, its payload, its
    # tree's checkboxes and the read curves its tree took out of it
    owned_keys = {"ui_welllog_wells": [], "welllog_data__": None, "welllog_tree_selected__": None,
                  "welllog_dropped__": None}

    def __init__(self, core, *, defer, display_title, panel_tick_read, say):
        self.source_registry = core.source_registry
        self.panel_trees = core.panel_trees
        self.defer = defer
        self.display_title = display_title
        self.panel_tick_read = panel_tick_read
        self.say = say
        # What the server last PUBLISHED as each log tree's checkbox set. An
        # untick is read against THIS and never against the session's selection:
        # a node the tree has never shown ticked cannot have been unticked, and
        # a panel opened on a log that already holds its wells would otherwise
        # read its own seed — the wellbores alone — as "the reader threw every
        # curve away".
        self.published_ticks = {}
        super().__init__(core)
        # the well-log in the one grammar (app/scene/panel_trees): the eye of its
        # tree is "drawn in this log" — a wellbore, or a curve under it
        self.panel_trees.add(
            "welllog", vids=self._panel_ids, held=self._welllog_ticks,
            hold=lambda view_id, paths: self.welllog_tree_wells(view_id, paths, read=False),
            title=self._panel_title)

    # ---- what the log's tree asks --------------------------------------------------

    def welllog_tree_ticks(self, view_id):
        """Publish this log tree's checkbox set — the wells the panel holds
        and, under each of them, what it draws. Called by the tree as it is
        built, so its seed is the full set rather than the wells alone."""
        view_id = str(view_id or "")
        ticks = self._welllog_ticks(view_id)
        self.published_ticks[view_id] = set(ticks)
        self.state[f"welllog_tree_selected__{view_id}"] = ticks

    def welllog_tree_wells(self, view_id, paths, read=True):
        """The log view's own tree: ticking puts the wellbore IN THE LOG.

        One grammar (`engine/tree_grammar`): a tick in a panel's tree puts
        the object in that panel and reads it — the trajectory, the frames
        and the channels the curves are drawn from, through the one channel
        that loads, so the log fills with what was ticked instead of the
        wellbore landing in the 3D scene and the panel staying empty.
        Unticking takes the well out of the log and unloads nothing.

        The wells are what the tick names: whatever node was ticked resolves
        up to its wellbore, because the log correlates wellbores and ticking
        a trajectory or a marker frame means "this well", not "this array".
        Under a well the log already held, an unticked node has left THIS
        log — it is dropped from what the panel draws and stays loaded. What
        counts as "unticked" is read against the tick set the server last
        published for this view, never against the session's selection: a
        node this tree never showed was never the reader's to untick.
        """
        view_id = str(view_id or "")
        incoming = {path for path in (paths or ()) if path}
        if view_id in self.published_ticks and incoming == self.published_ticks[view_id]:
            # the server's own rewrite coming back, not a gesture
            return
        wells_before = list(getattr(self.state, "ui_welllog_wells", None) or [])
        dropped_before = list(getattr(self.state, f"welllog_dropped__{view_id}", None) or [])
        ticked = [path for path in (paths or ()) if path]
        wells = tree_grammar.panel_wells(ticked, self._wellbores_of)
        # a tick that stands for no wellbore at all would come off again with
        # no word said — the one thing this panel may not do
        for path in ticked:
            if not self._wellbores_of(path):
                self.say(f"{self.display_title(path, 'That node')} holds no wellbore"
                         " — this log correlates wellbores.")
                break
        dropped = self._dropped_after(view_id, ticked, wells, wells_before, dropped_before)
        if not read:
            # an eye, a tick's take or an unload's prune (app/scene/
            # panel_trees): nothing to read — asking would read the wellbore
            # node, which the selection need not hold, and start a load
            self._hold(view_id, wells, dropped)
            return
        # the ticked nodes themselves: the selection cascade turns a wellbore
        # into its trajectory, its frames and its channels; a read refused
        # takes the boxes the reader ticked off again, in sight
        self.panel_tick_read(ticked, self._sync_welllog_trees, lambda: self._hold(view_id, wells, dropped))

    def welllog_tree_action(self, view_id, event):
        """The right-click menu of the log tree: in or out of this view, and
        the one act that leaves it — lighting the well up in a 3D view.

        Membership goes through the very routing the checkbox uses, so the
        menu and the tick cannot mean two different things."""
        event = event if isinstance(event, dict) else {}
        action, path = event.get("action"), event.get("path")
        if not action or not path:
            return
        # the WHOLE tick set, not just the wells: the routing reads what is
        # missing from it as "taken out of this log", and a menu that sent
        # the wells alone would drop every curve the panel is drawing
        ticks = self._welllog_ticks(str(view_id or ""))
        if action == "welllog-add":
            self.welllog_tree_wells(view_id, ticks + ([path] if path not in ticks else []))
        elif action == "welllog-remove":
            self.welllog_tree_wells(view_id, [tick for tick in ticks
                                              if tick != path and self.wellbore_of(tick) != path])
        elif action == "highlight-3d":
            self.controller.highlight_rep(path)
        elif action == "highlight-off":
            self.controller.unselect_rep(path)

    # ---- what the log holds --------------------------------------------------------

    def wellbore_of(self, path):
        """The wellbore a node belongs to — itself when it is one."""
        tree = self.tree
        node_id = tree.find_node_id(path)
        if node_id is None:
            return path
        if (tree.find_type(node_id) or "") == "Wellbore":
            return path
        wellbore_id = tree.find_parent_node_id_with_type(node_id, "Wellbore")
        return tree.find_path(wellbore_id) if wellbore_id is not None else path

    def _wellbores_of(self, path):
        """The wellbores a TICK stands for: the well the node belongs to, or
        every well under it when the tick is a folder above them — a folder
        stands for its subtree, in this tree as in every other."""
        tree = self.tree
        node_id = tree.find_node_id(path)
        # a wellbore or a node under one: its well (a path the tree does not know: itself)
        if node_id is None or tree.find_parent_node_id_with_type(node_id, "Wellbore") is not None:
            return [self.wellbore_of(path)]
        paths_below = (tree.find_path(below_id) for below_id in tree.find_all_descendant_ids(node_id)
                       if (tree.find_type(below_id) or "") == "Wellbore")
        return [path_below for path_below in paths_below if path_below]

    def _is_curve(self, path):
        """A well's log: a curve the log view draws."""
        return node_facts.is_log(self.tree, path)

    def _well_curves(self, well):
        """Every log of the wellbore `well`."""
        well_id = self.tree.find_node_id(well)
        if well_id is None:
            return []
        paths = (self.tree.find_path(below_id) for below_id in self.tree.find_all_descendant_ids(well_id))
        return [path for path in paths if path and self._is_curve(path)]

    def _welllog_channels(self, view_id):
        """What a log panel DRAWS: the read channels and markers of the wells
        it holds, less the ones its own tree has unticked. Unticking there
        means "out of this log" and never "unloaded" — a curve a 3D view is
        showing is not pulled out of the scene because a log dropped it."""
        dropped = set(getattr(self.state, f"welllog_dropped__{view_id}", None) or [])
        return [path for path in (getattr(self.state, "selected_paths", None) or []) if path not in dropped]

    def _welllog_ticks(self, view_id):
        """A log tree's checkboxes: the wells the log holds, and under each
        of them what the panel is drawing."""
        wells = list(getattr(self.state, "ui_welllog_wells", None) or [])
        if not wells:
            return []
        held_wells = set(wells)
        return wells + [path for path in self._welllog_channels(view_id)
                        if path not in held_wells and self.wellbore_of(path) in held_wells]

    def _dropped_after(self, view_id, ticked, wells, wells_before, dropped_before):
        """The read curves the log of `view_id` leaves out once its tree has
        ticked `ticked`: it holds `wells` now, it held `wells_before` and left
        out `dropped_before`."""
        # What left the log without leaving the session: a node the tree WAS
        # showing ticked, under a well that STAYS, unticked by this gesture.
        # A well that has just arrived brings everything it has — nothing
        # under it has been refused yet — and a well that leaves takes its
        # refusals with it, so adding it back brings its curves back too.
        fresh_wells = set(wells) - set(wells_before)
        held_wells, seen = set(wells), set(ticked)
        kept_wells = held_wells - fresh_wells
        published = self.published_ticks.get(view_id, seen)
        gone = [path for path in published
                if path not in seen and path not in held_wells and self.wellbore_of(path) in kept_wells]
        dropped = [path for path in dropped_before if path not in seen and self.wellbore_of(path) in kept_wells]
        dropped += [path for path in gone if path not in dropped]
        # a well brought in by some of its curves alone brings those
        dropped += [path for path in tree_grammar.curves_alone(ticked, fresh_wells, self.wellbore_of,
                                                               self._is_curve, self._well_curves)
                    if path not in dropped]
        return dropped

    def _hold(self, view_id, wells, dropped):
        """What the log holds, once the read is going ahead. Taking the
        well in BEFORE the question would show a panel holding a wellbore
        with nothing in it while the dialog is still asking."""
        dropped_key = f"welllog_dropped__{view_id}"
        moved = wells != list(getattr(self.state, "ui_welllog_wells", None) or [])
        if moved:
            self.state.ui_welllog_wells = wells
        if set(dropped) != set(getattr(self.state, dropped_key, None) or []):
            # nothing else watches this: the session's selection has not
            # moved, only what THIS log makes of it
            self.state[dropped_key] = dropped
            self.refresh_welllog()
        if not moved:
            # `_on_welllog_inputs` re-syncs the boxes whenever the wells
            # or the read move; when neither did (a curve unticked out of
            # this log) nothing else will, so it is done here. Writing
            # them in the same flush as the read instead would put a
            # stale echo — the wells alone — back through the tree's
            # watcher, against a baseline the read has already advanced,
            # and the log would drop every curve it has just been given.
            self._sync_welllog_trees()

    def _sync_welllog_trees(self):
        """Every open log tree's checkboxes ARE what the log holds: a well
        added by a right-click ticks its wellbore, a channel that arrives
        with it ticks itself."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        open_ids = set(multi_view.panel_ids_of_kind("welllog"))
        for closed_id in [view_id for view_id in self.published_ticks if view_id not in open_ids]:
            self.published_ticks.pop(closed_id, None)
        for view_id in open_ids:
            ticks_key = f"welllog_tree_selected__{view_id}"
            ticks = self._welllog_ticks(view_id)
            self.published_ticks[view_id] = set(ticks)
            if set(getattr(self.state, ticks_key, None) or []) != set(ticks):
                self.state[ticks_key] = ticks

    def _panel_ids(self):
        """The log views open."""
        multi_view = self.multi_view()
        return list(multi_view.panel_ids_of_kind("welllog")) if multi_view is not None else []

    def _panel_title(self, view_id):
        """The log view `view_id` as its tab names it."""
        multi_view = self.multi_view()
        return multi_view.title_of(view_id) if multi_view is not None else "Log view"

    # ---- its payload ---------------------------------------------------------------

    def refresh_welllog(self):
        """The log views' payloads built again, one turn later."""
        self.defer("welllog", self._refresh_welllog_now)

    def _on_welllog_inputs(self, **_changes):
        """The wells, the read or the column moved: the log is built again."""
        self.refresh_welllog()
        # the tree's ticks ARE what the log holds: the curves a tick has just
        # had read tick themselves, and unticking one afterwards drops that
        # one instead of everything the tree was not yet showing as held
        self._sync_welllog_trees()

    def _refresh_welllog_now(self):
        """Rebuild the correlation panel's payload from the CHECKED channels
        and markers of every wellbore the user sent to it.

        Reading a channel means fetching its block to the server, so this only
        runs when the panel actually exists — no panel, no cost."""
        panel_ids = self._panel_ids()
        if not panel_ids:
            return
        wells = list(getattr(self.state, "ui_welllog_wells", None) or [])
        if wells:
            # the band of the log needs the column: built now if stale
            self.controller.ensure_stratigraphy()
        added_curves = self._extra_curves()
        # the CRS the 3D views letter their Z with: a well's TVD unit when
        # its trajectory names no CRS that can be read
        try:
            depth_crs = self.controller.detect_crs("depth", True)
        except Exception as exc:
            print("[fespp] well-log depth CRS:", exc, flush=True)
            depth_crs = None
        for panel_id in panel_ids:
            # Built per panel because the tree of each one says which of the
            # read channels it holds: unticking a curve takes it out of THIS
            # log and unloads nothing, so the panel cannot read the session's
            # selection as it is. The log view is a singleton, so this loop
            # runs once.
            try:
                payload = welllog_dispatch.build_payload(
                    self.tree, self.source_registry, wells, self._welllog_channels(panel_id),
                    strati_columns=getattr(self.state, "ui_strati_columns", None),
                    synthetics=added_curves, depth_crs=depth_crs)
            except Exception as exc:
                print("[fespp] well-log payload error:", exc, flush=True)
                return
            self._publish_payload(panel_id, payload)

    def _publish_payload(self, panel_id, payload):
        """`payload` as the log view `panel_id` draws it — its own cutoffs,
        its flattening — in its state, then to what follows the log view."""
        # each panel has its own cutoffs, applied on its payload;
        # a NEW dict every time: the widget watches the reference
        cutoffs = getattr(self.state, f"welllog_cutoffs__{panel_id}", None) or []
        panel_payload = welllog_dispatch.with_cutoffs(payload, cutoffs) if cutoffs else dict(payload)
        # the datum the user flattened on survives the rebuild
        panel_payload["flattenOn"] = getattr(self.state, f"welllog_flatten__{panel_id}", None)
        # the undecimated samples fed the statistics; the client draws
        # the decimated ones and must not carry both over the websocket
        panel_payload["wells"] = [{key: value for key, value in well.items() if key != "_full"}
                                  for well in (panel_payload.get("wells") or [])]
        panel_payload["csv"] = welllog_dispatch.zones_csv_payload(panel_payload, cutoffs)
        self.state[f"welllog_data__{panel_id}"] = panel_payload
        # what follows the log view, the 3D views drawing its curves in its colours
        for listener in getattr(self.ctx, "welllog_listeners", None) or ():
            listener(panel_id, panel_payload)

    def _extra_curves(self):
        """The curves other features add to the log (`ctx.welllog_curve_providers`);
        one that fails adds none and says why."""
        curves = []
        for provider in getattr(self.ctx, "welllog_curve_providers", None) or ():
            try:
                curves += list(provider() or ())
            except Exception as exc:
                print("[fespp] well-log added curves:", exc, flush=True)
        return curves
