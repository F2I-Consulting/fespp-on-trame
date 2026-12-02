"""One question before a tick reads a lot, and the session's selection.

ONE click in ANY tree can stand for dozens of reads (a folder stands for its
whole subtree), and in the data tree every property read pulls its
representation into the 3D view. Above `tick_confirm.MAX_TICK_LOAD` unread
properties the tick states its size and waits: `ui_tick_confirm` is what the
shared fp-scrim / fp-dialog box in the application layout renders, and the
two answers are kept here because replaying a tick is the server's memory of
what to do, not something the page holds.

The tree widget owns its interaction state and writes back path lists. A
node's path is the assembly's GetNodePath, which is what
`fespp_data_selectors` expects, so loading is almost a direct passthrough (no
id or dict round-trip). A blocked wellbore ticked pulls its trajectory in
(engine/node_facts)."""
import functools

from fesviz.app.views import per_view_state
from fesviz.engine import node_facts
from fesviz.engine import repo_query
from fesviz.engine import stats_supports
from fesviz.engine import tick_confirm
from fesviz.units.base import Unit


class TickQuestion(Unit):
    """The server side of the question box a tick asks through (the
    fp-scrim / fp-dialog of the application layout, fesviz/__main__) and of
    the checkboxes of every tree (the data tree's and the panels' trees,
    app/views/widgets): the session's selection, what a tick reads and what
    it asks first.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the multi-view, the active data
    source, the active nodes and the panels' trees. The rest is named:

    - `is_object_path(path)`: an object a server read downloads, not a folder (units/stepped_read, made next);
    - `panel_reads`: the paths a panel's tree read, born with a closed eye in the 3D views (a set of app/boot);
    - `prev_selected`: the effective selection the last one left, {"paths": [...]} (a dict of app/boot);
    - `say(text)`: the session-wide snackbar (app/features/node_helpers);
    - `set_selectors(paths, stepped, veil)`: the selection read, at once or step by step (units/stepped_read).
    """

    # the box's answer, and a read the server has already decided
    controllers = ("tick_confirm_answer", "select_paths")
    watches = (("tree_tick", "_on_tree_tick"), ("selected_paths", "_on_selected"))
    # A tick — in ANY tree — that asks before reading: {title, body, ok}
    # while it waits, {} the rest of the time; the application layout draws
    # the one box from it (engine/tick_confirm). The trees read the selection
    # again at each `tree_boxes_n`. `selected_paths` is the session's load,
    # shared by the views: the trees' checkboxes.
    owned_keys = {"ui_tick_confirm": {}, "tree_boxes_n": 0, "selected_paths": []}

    def __init__(self, core, *, is_object_path, panel_reads, prev_selected, say, set_selectors):
        self.active_data_source = core.active_data_source
        self.activation = core.activation
        self.panel_trees = core.panel_trees
        self.is_object_path = is_object_path
        self.panel_reads = panel_reads
        self.prev_selected = prev_selected
        self.say = say
        self.set_selectors = set_selectors
        # the answers of the question standing, None while none stands
        self.answers = {"yes": None, "no": None, "third": None}
        # What a server-side decision has already committed to reading, such
        # as a step of the headless harness. The question guards a click;
        # asking again about a read the server has just been told to do would
        # be a loop, so those paths go through `select_paths` and are not
        # counted.
        self.decided_paths = set()
        # frame uuid -> its nodes, as its XML says (0: it does not)
        self.frame_nodes = {}
        super().__init__(core)
        # Every tree's checkbox (the data tree and the panels' trees) sends
        # ONE event, {vid, kind, paths, t}: the whole set of boxes after the
        # click, and where it was made. `t` makes the same click after a
        # refused one a new value.
        self.state.setdefault("tree_tick", None)
        # the 3D views, for the one grammar (app/scene/panel_trees): who shows
        # an object an untick is about to unload
        self.panel_trees.add_views(self._render_users)

    def _render_users(self, paths):
        """The live 3D views whose eyes show one of `paths`."""
        multi_view = self.multi_view()
        if multi_view is None:
            return []
        return [view_id for view_id in multi_view.view_ids()
                if per_view_state.is_live(view_id)
                and set(getattr(self.state, f"visible_paths__{view_id}", None) or []) & paths]

    # ---- the question ------------------------------------------------------------

    def _log_values(self, paths):
        """(values, logs weighed): the values of the well logs among `paths`,
        each as many as its frame has nodes, the frames' XML read in one
        round trip and kept; a log whose frame says no count is left out."""
        logs = {path: node_facts.rep_path_for(self.tree, path) for path in paths
                if node_facts.is_log(self.tree, path)}
        uuid_of = {frame: frame.rsplit("/", 1)[-1].lstrip("_") for frame in set(logs.values())}
        missing = [uuid for uuid in uuid_of.values() if uuid not in self.frame_nodes]
        if missing:
            try:
                texts = repo_query.object_xml(self.active_data_source.get_source(), missing)
            except Exception as exc:
                print(f"[fespp] tick question: the frames' sizes not read ({exc!r})", flush=True)
                texts = [""] * len(missing)
            self.frame_nodes.update((uuid, tick_confirm.node_count(text)) for uuid, text in zip(missing, texts))
        weighed = [path for path, frame in logs.items() if self.frame_nodes.get(uuid_of[frame])]
        values = sum(self.frame_nodes[uuid_of[logs[path]]] for path in weighed)
        if logs:
            print(f"[fespp] journal read size: {len(logs)} log(s), {len(weighed)} weighed,"
                  f" {values} value(s); frames {[(uuid[:8], self.frame_nodes.get(uuid)) for uuid in uuid_of.values()]}",
                  flush=True)
        return values, weighed

    def ask_tick(self, count, on_yes, on_no, shown=True, remote=False, objects=False, values=0):
        """Ask, unless one question is already standing.

        There is one box and one pair of answers: a second question posed
        before the first is answered would overwrite them, and the reader's
        click would then run the wrong tick's callbacks. The standing
        question keeps the box; the newcomer steps back at once, its own
        `on_no` putting its checkboxes and its panel visibly back where they
        were, exactly as a cancel does. `shown` is where the read would land
        (the 3D view for the data tree, the panel alone for a panel's tree)
        and the box says which."""
        self.ask(tick_confirm.question(count, shown=shown, remote=remote, objects=objects, values=values),
                 on_yes, on_no)

    def ask(self, question, on_yes, on_no, on_third=None):
        """Pose `question` ({title, body, ok, cancel?, third?}) in the one
        box, unless one is already standing (see `ask_tick`); `on_third`
        answers the third button, when the question offers one."""
        if any(answer is not None for answer in self.answers.values()):
            print(f"[fespp] journal question: {question.get('title')!r} not asked,"
                  f" {(self.state.ui_tick_confirm or {}).get('title')!r} stands", flush=True)
            if on_no is not None:
                on_no()
            return
        self.answers["yes"], self.answers["no"], self.answers["third"] = on_yes, on_no, on_third
        self.state.ui_tick_confirm = question

    def drop_tick_question(self):
        """The question lost its subject (its panel closed, another file was
        read): it goes, and neither answer runs."""
        if all(answer is None for answer in self.answers.values()):
            return
        self.answers.update(yes=None, no=None, third=None)
        self.state.ui_tick_confirm = {}

    def tick_confirm_answer(self, go):
        """The answer to that question: on a yes the very same tick runs
        with no cap, on a no the boxes go back to what they were, and
        nothing is said: the reader has just decided it."""
        answer = self.answers["third"] if go == "third" else self.answers["yes"] if go else self.answers["no"]
        print(f"[fespp] journal question: {(self.state.ui_tick_confirm or {}).get('title')!r} answered {go!r}",
              flush=True)
        self.answers.update(yes=None, no=None, third=None)
        self.state.ui_tick_confirm = {}
        if answer is not None:
            answer()

    # ---- the ticks -----------------------------------------------------------------

    def set_selection(self, paths):
        """The selection made `paths` as they are, its rules not run: what a
        read that ended early left loaded (units/stepped_read)."""
        self.prev_selected["paths"] = list(paths)
        self.state.selected_paths = list(paths)

    def select_paths(self, paths):
        """Load these paths without asking, born visible, as a tick in the
        data tree would.

        The read has already been decided (a step of the headless harness,
        for instance), and the question (UI rule R7) guards a gesture, not a
        decision the server has already taken. A panel's read goes through
        `apply_selection(..., shown=False)` instead."""
        want = [path for path in (paths or ()) if path]
        self.decided_paths.update(want)
        # written as it will stand, its cascades run: a list written and then
        # replaced by its expansion is two messages to the browser, and one
        # that applies them the wrong way round keeps the first — a row
        # ticked without what it holds
        self.state.selected_paths = self._effective(want)[0]
        # trame drops a write equal to the value it has already pushed, and
        # a caller asking for a read it has already decided must still see
        # the pipeline run.
        self.state.dirty("selected_paths")

    def _restore_selection(self, paths):
        """Stepping back from the question: the boxes go visibly back to
        what they were. The write is unconditional: the widget is still
        holding the tick that asked, so an unchanged effective selection is
        not an unchanged set of checkboxes."""
        paths = list(paths or [])
        # written only when it moved: a tick from a tree (`tree_tick`) never
        # wrote it, and rewriting the same list re-ran every watcher of the
        # selection — a full pass of the load for nothing. The trees read it
        # again (`tree_boxes_n`), the click that asked included.
        if list(getattr(self.state, "selected_paths", None) or []) != paths:
            self.state.selected_paths = paths
        self._boxes_again()

    def _boxes_again(self):
        """Every tree reads the selection again: the server owns the boxes,
        and the list it publishes may be the very one it already sent (a
        refused or vetoed tick)."""
        self.state.tree_boxes_n = int(getattr(self.state, "tree_boxes_n", 0) or 0) + 1

    def _on_tree_tick(self, tree_tick=None, **_changes):
        """A checkbox of any tree clicked: its {vid, kind, paths, t}."""
        event = tree_tick if isinstance(tree_tick, dict) else None
        if not event:
            return
        self.tree_tick(str(event.get("vid") or ""), str(event.get("kind") or "render"),
                       [path for path in (event.get("paths") or []) if path])

    def tree_tick(self, view_id, kind, paths):
        """A tick in the tree of view `view_id`, of kind `kind` ("render" for
        a 3D view's data tree): the checkbox is the session's load, the same
        in every tree. What a 3D view's tick reads is born visible there;
        what a panel's tick reads goes in THAT panel — the 3D view in use
        follows the Statistics view's eyes (units/statistics_tree), no other
        panel's."""
        before = set(self.prev_selected["paths"])
        added = [path for path in paths if path not in before]
        if kind != "render":
            # taken in once the selection is written (`after`): the panel's
            # own setter then finds it read and asks for nothing
            self.apply_selection(paths, push=True, shown=False, origin=view_id,
                                 after=lambda: self.panel_trees.take(kind, view_id, added))
            return
        if added:
            self.activation.ticked(view_id, added)
        self.apply_selection(paths, push=True, origin=view_id)
        if not added:
            return
        told = functools.partial(self._told, view_id, added)
        read = self.answers["yes"]
        if read is None:
            told()
            return

        # the read waits for the box's answer: told after a yes, or the
        # domain question would find the box taken
        def read_then_told():
            read()
            told()
        self.answers["yes"] = read_then_told

    def _told(self, view_id, added):
        """What a tick in a 3D view's tree says beyond its read: an object
        ticked in the other vertical domain than the view's (units/view_domain;
        the PO, 28/10), and what it shows, the Statistics view's eyes show
        too."""
        self._hook("view_domain_tick", None, view_id, added)
        self._hook("stats_follow_eyes", None, added, ())

    def _titles_of(self, paths):
        """The titles of the topmost of `paths` (an unticked folder, not
        every leaf under it)."""
        tops = [path for path in paths
                if not any(path != other and path.startswith(other + "/") for other in paths)]
        titles = []
        for path in tops:
            node_id = self.tree.find_node_id(path)
            titles.append((self.tree.find_title(node_id) if node_id is not None else "") or path.rsplit("/", 1)[-1])
        return titles

    def _view_title(self, view_id):
        """What the reader calls the view `view_id`: a panel's title, else the 3D view's."""
        multi_view = self.multi_view()
        kind = self.panel_trees.kind_of(view_id)
        if kind is not None:
            return self.panel_trees.title(kind, view_id)
        return multi_view.title_of(view_id) if multi_view is not None else str(view_id)

    def _on_selected(self, selected_paths=None, **_changes):
        """The selection written (a tree, the harness, a session): applied."""
        self.apply_selection(list(selected_paths or []))

    def _effective(self, curr_paths):
        """(`curr_paths` as the selection stands once its rules ran, {the
        trajectory a blocked wellbore pulled back: that wellbore's title}).
        The rules, applied on node ids against the selection before: grouping
        cascade, frame-element -> trajectory pull, property -> rep,
        rep/grouping removal cascade, geometry-sibling drop (SolidColor
        layout), empty-shell GC, trajectory veto and threshold guard (each
        says so in the snackbar), strict no-op on full veto; then the
        cross-tab rule: a checked blocked wellbore checks its referenced
        trajectory, so the well tab's checkbox reflects it, not only the data
        selectors."""
        from fesviz.app.ui.selection_deps import _expand_selection_with_deps
        curr_ids = [node_id for node_id in (self.tree.find_node_id(path) for path in curr_paths)
                    if node_id is not None]
        prev_ids = [node_id for node_id in (self.tree.find_node_id(path) for path in self.prev_selected["paths"])
                    if node_id is not None]
        eff_ids = _expand_selection_with_deps(curr_ids, prev_ids, self.tree)
        return node_facts.with_trajectories(
            self.tree, [path for path in (self.tree.find_path(node_id) for node_id in eff_ids) if path])

    # ---- the selection applied -----------------------------------------------------

    def apply_selection(self, curr_paths, ask=True, on_no=None, push=False, on_go=None, shown=True,
                        origin=None, confirmed=False, after=None):
        """Apply a selection, and keep `selected_paths` saying what it is.

        `ask`: a big read asks first (`_asks_read`). `on_no` puts back what
        the caller changed when the selection is refused or answered no.
        `push` is set by a gesture made outside `selected_paths`: a tick in a
        panel's tree, which calls this directly (`_read` says why).
        `on_go` is what a panel puts the ticked object in itself with: it
        runs when the read actually goes ahead (at once under the cap, from
        the answer above it), so a panel is never filled behind a box that
        is still asking, and `on_no` has nothing to undo.

        `shown=False` is a panel's read: what this call adds to the
        selection (the properties named and the representations the cascade
        pulls in) is born with a closed eye (`panel_reads`), read into the
        panel and shown in no 3D view until an eye is clicked.

        `origin` is the view whose tree the gesture came from (`tree_tick`;
        None for a decision of the server: the harness, a restored session):
        an untick from a tree may be vetoed (`_vetoed`) or asked about
        (`_asks_unload`); `confirmed` is the yes coming back. What leaves the
        selection leaves every panel (`panel_trees.prune`). `after` runs once
        the selection is written (a panel taking in what its tick read)."""
        try:
            prev_paths = list(self.prev_selected["paths"])
            curr_paths, eff_paths = self._vetoed(list(curr_paths or []), prev_paths, origin)
            if self._store_refuses(eff_paths, prev_paths, on_no):
                return
            # the same selection again, once a question is answered yes
            again = functools.partial(self.apply_selection, curr_paths, on_no=on_no, push=push, on_go=on_go,
                                      shown=shown, origin=origin, confirmed=True, after=after)
            gone = [path for path in prev_paths if path not in set(eff_paths)]
            if gone and origin is not None and not confirmed and self._asks_unload(
                    gone, curr_paths, prev_paths, origin, functools.partial(again, ask=ask), on_no):
                return
            if ask and self._asks_read(eff_paths, prev_paths, shown, functools.partial(again, ask=False), on_no):
                return
            self._read(curr_paths, eff_paths, prev_paths, gone, push=push, on_go=on_go, shown=shown, after=after)
        except Exception as exc:
            print("[fespp] selected_paths error:", exc, flush=True)

    def _vetoed(self, curr_paths, prev_paths, origin):
        """(`curr_paths` with what a veto ticks again, the selection as it
        then stands). An untick from a tree of what a feature keeps read
        (`ctx.untick_vetoes`: [(paths before, paths after) -> (the rows to
        tick again, why)] — the velocity model the conversions read) is put
        back and says why; a decision of the server passes."""
        eff_paths, pulled = self._effective(curr_paths)
        for veto in (getattr(self.ctx, "untick_vetoes", None) or ()) if origin is not None else ():
            back, why = veto(prev_paths, eff_paths)
            if back:
                curr_paths = curr_paths + [path for path in back if path not in curr_paths]
                eff_paths, pulled = self._effective(curr_paths)
                self.say(why)
        # A trajectory the user just unchecked and the blocked well
        # pulled straight back: the checkbox re-ticks, so say why.
        for traj_path, bw_title in pulled.items():
            if traj_path in prev_paths and traj_path not in curr_paths:
                node_id = self.tree.find_node_id(traj_path)
                name = (self.tree.find_title(node_id) if node_id is not None else "") or "The trajectory"
                self.say(
                    f"{name} stays checked: blocked wellbore {bw_title}"
                    " still needs it. Uncheck the blocked wellbore"
                    " first, or close the eye on the trajectory to"
                    " hide it.")
        return curr_paths, eff_paths

    def _step_back(self, prev_paths, on_no, why=""):
        """A selection refused, or a question answered no: the boxes go back
        to `prev_paths`, `why` is said, and `on_no` puts back what its caller
        changed."""
        self._restore_selection(prev_paths)
        if why:
            self.say(why)
        if on_no is not None:
            on_no()

    def _store_refuses(self, eff_paths, prev_paths, on_no):
        """A row of the store asked for while the store is closed (the
        reader disconnected, its token ended, its session was lost): not
        read, and said — what is shown stays. True when refused."""
        added = [path for path in eff_paths if path not in set(prev_paths)]
        closed = getattr(self.ctx, "store_closed", None)
        if not (added and closed is not None and self.active_data_source.store_paths(added)):
            return False
        why = closed()
        if not why:
            return False
        self.decided_paths.difference_update(eff_paths)
        self._step_back(prev_paths, on_no, why)
        return True

    def _asks_unload(self, gone, curr_paths, prev_paths, origin, on_yes, on_no):
        """An untick from a tree that would unload what ANOTHER view is
        using — a 3D view showing it, a panel holding it — asks first and
        names those views (the PO, 18/10). True when it asks."""
        users = self.panel_trees.users(gone, exclude=origin)
        if not users:
            return False
        unticked = [path for path in prev_paths if path not in set(curr_paths)] or gone
        self.ask(tick_confirm.unload_question(self._titles_of(unticked), [self._view_title(user) for user in users]),
                 on_yes, functools.partial(self._step_back, prev_paths, on_no))
        return True

    def _asks_read(self, eff_paths, prev_paths, shown, on_yes, on_no):
        """What this gesture would read: the properties it adds that no one
        has asked for yet. Nothing is read while the question stands
        (`fespp_data_selectors` is the only channel that loads and it is not
        written) and the boxes stay as the user left them; stepping back
        writes the previous selection, so the ticks come off where they went
        on, in sight. True when it asks."""
        before = set(prev_paths)
        # From an ETP / OSDU server every object is a download: a "select
        # all" of surfaces holds no property yet reads for minutes. There the
        # objects are counted, folders aside; from a file, the properties,
        # and in a panel's tree the parts of a grid, each of which its rows
        # map onto the grid's cells. Which it is goes by the row's own
        # reader: a session reads a store and files together.
        far = self.active_data_source.store_paths(eff_paths)
        parts = [] if shown else [
            path for path in eff_paths if path not in far and stats_supports.is_support(self.tree, path)]
        fresh = [path for path in eff_paths
                 if path not in before and path not in self.decided_paths
                 and (self.is_object_path(path) if path in far
                      else node_facts.is_property(self.tree, path) or path in parts)]
        remote = any(path in far for path in fresh)
        # the logs of a file weighed by their values (their frames' nodes);
        # a log whose frame does not say counts as a property
        values, weighed = self._log_values([path for path in fresh if path not in far])
        if not tick_confirm.asks(len(fresh) - len(weighed), values):
            return False
        # a tick made in a panel: the panel itself was never filled (that is
        # `on_go`'s job, and it has not run), so stepping back only puts the
        # tree's own checkboxes back
        self.ask_tick(len(fresh), on_yes, functools.partial(self._step_back, prev_paths, on_no),
                      shown=shown, remote=remote, objects=any(path in parts for path in fresh), values=values)
        return True

    def _read(self, curr_paths, eff_paths, prev_paths, gone, *, push, on_go, shown, after):
        """The selection goes ahead: written, read, and what left it
        unloaded.

        `push`: without it the write of `selected_paths` is skipped whenever
        the expansion adds nothing, and the session's selection stays behind
        the baseline this call advances: the next tick in the data tree
        would send a list with none of those paths in it, the delta logic
        would read them as newly unticked, and unload them. The invariant
        after every call is `state.selected_paths == prev_selected["paths"]`."""
        if on_go is not None:
            on_go()
        # a read the server decided (the harness, a restored session, the
        # assistant) is waited for by its caller: it goes in one step; a
        # gesture's big read goes step by step
        decided = any(path in self.decided_paths for path in eff_paths)
        self.decided_paths.difference_update(eff_paths)
        if not shown:
            self.panel_reads.update(path for path in eff_paths if path not in set(prev_paths))
        # a path that leaves the selection leaves the set: ticked again in
        # the data tree, it is shown as any data-tree tick is
        self.panel_reads.intersection_update(eff_paths)
        self.prev_selected["paths"] = eff_paths
        if push or set(eff_paths) != set(curr_paths):
            # Reflect cascades/vetoes back into the widget's checkboxes, and
            # publish the whole selection when the gesture did not come
            # through this variable in the first place. Re-entrant but
            # convergent: the next round expands to the same effective set,
            # pushes nothing and skips this write.
            self.state.selected_paths = eff_paths
            if push:
                # the trees read the selection again (`tree_boxes_n`): a list
                # equal to the one trame already holds is not re-sent, and
                # marking it dirty re-ran every watcher of the selection for
                # nothing
                self._boxes_again()
        # a panel's read (`shown` False) and a caller with a follow-up
        # (`after`) need the read done when this returns: no veil turn
        self.set_selectors(eff_paths, stepped=not decided, veil=shown and after is None and on_go is None)
        if gone:
            # unloaded: it leaves every panel holding it (its eye there
            # closes with it), and the 3D views' active nodes
            self.panel_trees.prune(gone)
            self.activation.unloaded(gone)
        if after is not None:
            after()
