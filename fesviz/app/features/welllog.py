"""The well log view: what it holds (its own tree, the wells ticked in it, the
curves it draws of them) and its payload (engine/welllog_dispatch), rebuilt
when the wells, the read channels, the column or a cutoff move.

Other features add curves to it through `ctx.welllog_curve_providers`
([() -> [curve]], drawn dashed beside the measured logs) and follow it
through `ctx.welllog_listeners` ([(panel, payload) -> None])."""
from fesviz.engine import welllog_dispatch
from fesviz.engine import node_facts
from fesviz.engine import tree_grammar


def register(core, *, _defer, _display_title, _panel_tick_read, _say):
    """Wire the log view's controllers and watchers; hands back what the rest
    of the app calls (_refresh_welllog, _wellbore_of)."""
    state = core.state
    controller = core.controller
    ctx = core.ctx
    tree = core.tree
    source_registry = core.source_registry
    _multi_view = core.multi_view

    def _wellbore_of(path):
        """The wellbore a node belongs to — itself when it is one."""
        nid = tree.find_node_id(path)
        if nid is None:
            return path
        if (tree.find_type(nid) or "") == "Wellbore":
            return path
        wid = tree.find_parent_node_id_with_type(nid, "Wellbore")
        return tree.find_path(wid) if wid is not None else path

    def _wellbores_of(path):
        """The wellbores a TICK stands for: the well the node belongs to, or
        every well under it when the tick is a folder above them — a folder
        stands for its subtree, in this tree as in every other."""
        nid = tree.find_node_id(path)
        if nid is None:
            return [path]
        if (tree.find_type(nid) or "") == "Wellbore":
            return [path]
        wid = tree.find_parent_node_id_with_type(nid, "Wellbore")
        if wid is not None:
            return [tree.find_path(wid)]
        out = []
        for did in tree.find_all_descendant_ids(nid):
            if (tree.find_type(did) or "") == "Wellbore":
                path_below = tree.find_path(did)
                if path_below:
                    out.append(path_below)
        return out

    def _is_curve(path):
        """A well's log: a curve the log view draws."""
        return node_facts.is_log(tree, path)

    def _well_curves(well):
        """Every log of the wellbore `well`."""
        wid = tree.find_node_id(well)
        if wid is None:
            return []
        paths = (tree.find_path(did) for did in tree.find_all_descendant_ids(wid))
        return [p for p in paths if p and node_facts.is_log(tree, p)]

    def _welllog_channels(vid):
        """What a log panel DRAWS: the read channels and markers of the wells
        it holds, less the ones its own tree has unticked. Unticking there
        means "out of this log" and never "unloaded" — a curve a 3D view is
        showing is not pulled out of the scene because a log dropped it."""
        out = set(getattr(state, f"welllog_dropped__{vid}", None) or [])
        return [p for p in (getattr(state, "selected_paths", None) or [])
                if p not in out]

    def _welllog_ticks(vid):
        """A log tree's checkboxes: the wells the log holds, and under each
        of them what the panel is drawing."""
        wells = list(getattr(state, "ui_welllog_wells", None) or [])
        if not wells:
            return []
        held = set(wells)
        return wells + [p for p in _welllog_channels(vid)
                        if p not in held and _wellbore_of(p) in held]

    # What the server last PUBLISHED as each log tree's checkbox set. An
    # untick is read against THIS and never against the session's selection:
    # a node the tree has never shown ticked cannot have been unticked, and
    # a panel opened on a log that already holds its wells would otherwise
    # read its own seed — the wellbores alone — as "the reader threw every
    # curve away".
    _welllog_published = {}

    @controller.set("welllog_tree_ticks")
    def welllog_tree_ticks(view_id):
        """Publish this log tree's checkbox set — the wells the panel holds
        and, under each of them, what it draws. Called by the tree as it is
        built, so its seed is the full set rather than the wells alone."""
        vid = str(view_id or "")
        ticks = _welllog_ticks(vid)
        _welllog_published[vid] = set(ticks)
        state[f"welllog_tree_selected__{vid}"] = ticks

    def _sync_welllog_trees():
        """Every open log tree's checkboxes ARE what the log holds: a well
        added by a right-click ticks its wellbore, a channel that arrives
        with it ticks itself."""
        mv = _multi_view()
        if mv is None:
            return
        live = set(mv.panel_ids_of_kind("welllog"))
        for dead in [v for v in _welllog_published if v not in live]:
            _welllog_published.pop(dead, None)
        for vid in live:
            var = f"welllog_tree_selected__{vid}"
            ticks = _welllog_ticks(vid)
            _welllog_published[vid] = set(ticks)
            if set(getattr(state, var, None) or []) != set(ticks):
                state[var] = ticks

    @controller.set("welllog_tree_wells")
    def welllog_tree_wells(view_id, paths, read=True):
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
        vid = str(view_id or "")
        incoming = {p for p in (paths or ()) if p}
        if vid in _welllog_published and incoming == _welllog_published[vid]:
            # the server's own rewrite coming back, not a gesture
            return
        before = list(getattr(state, "ui_welllog_wells", None) or [])
        dropped_var = f"welllog_dropped__{vid}"
        dropped_before = list(getattr(state, dropped_var, None) or [])
        ticked = [p for p in (paths or ()) if p]
        wells = tree_grammar.panel_wells(ticked, _wellbores_of)
        # a tick that stands for no wellbore at all would come off again with
        # no word said — the one thing this panel may not do
        for path in ticked:
            if not _wellbores_of(path):
                _say(f"{_display_title(path, 'That node')} holds no wellbore"
                     " — this log correlates wellbores.")
                break
        # What left the log without leaving the session: a node the tree WAS
        # showing ticked, under a well that STAYS, unticked by this gesture.
        # A well that has just arrived brings everything it has — nothing
        # under it has been refused yet — and a well that leaves takes its
        # refusals with it, so adding it back brings its curves back too.
        fresh = set(wells) - set(before)
        held, seen = set(wells), set(ticked)
        kept = held - fresh
        published = _welllog_published.get(vid, seen)
        gone = [p for p in published
                if p not in seen and p not in held and _wellbore_of(p) in kept]
        dropped = [p for p in dropped_before
                   if p not in seen and _wellbore_of(p) in kept]
        dropped += [p for p in gone if p not in dropped]
        # a well brought in by some of its curves alone brings those
        dropped += [p for p in tree_grammar.curves_alone(ticked, fresh, _wellbore_of, _is_curve, _well_curves)
                    if p not in dropped]

        def _hold():
            """What the log holds, once the read is going ahead. Taking the
            well in BEFORE the question would show a panel holding a wellbore
            with nothing in it while the dialog is still asking."""
            moved = wells != list(getattr(state, "ui_welllog_wells", None) or [])
            if moved:
                state.ui_welllog_wells = wells
            if set(dropped) != set(getattr(state, dropped_var, None) or []):
                # nothing else watches this: the session's selection has not
                # moved, only what THIS log makes of it
                state[dropped_var] = dropped
                _refresh_welllog()
            if not moved:
                # `_on_welllog_inputs` re-syncs the boxes whenever the wells
                # or the read move; when neither did (a curve unticked out of
                # this log) nothing else will, so it is done here. Writing
                # them in the same flush as the read instead would put a
                # stale echo — the wells alone — back through the tree's
                # watcher, against a baseline the read has already advanced,
                # and the log would drop every curve it has just been given.
                _sync_welllog_trees()

        def _cancel():
            # the boxes the reader ticked come off again, in sight
            _sync_welllog_trees()

        if not read:
            # an eye, a tick's take or an unload's prune (app/scene/
            # panel_trees): nothing to read — asking would read the wellbore
            # node, which the selection need not hold, and start a load
            _hold()
            return
        # the ticked nodes themselves: the selection cascade turns a wellbore
        # into its trajectory, its frames and its channels
        _panel_tick_read(ticked, _cancel, _hold)

    # the well-log in the one grammar (app/scene/panel_trees): the eye of its
    # tree is "drawn in this log" — a wellbore, or a curve under it
    def _welllog_vids():
        mv = _multi_view()
        return list(mv.panel_ids_of_kind("welllog")) if mv is not None else []

    core.panel_trees.add(
        "welllog", vids=_welllog_vids,
        held=lambda vid: list(_welllog_ticks(vid)),
        hold=lambda vid, paths: welllog_tree_wells(vid, paths, read=False),
        title=lambda vid: _multi_view().title_of(vid) if _multi_view() is not None else "Log view")

    @controller.set("welllog_tree_action")
    def welllog_tree_action(view_id, ev):
        """The right-click menu of the log tree: in or out of this view, and
        the one act that leaves it — lighting the well up in a 3D view.

        Membership goes through the very routing the checkbox uses, so the
        menu and the tick cannot mean two different things."""
        ev = ev if isinstance(ev, dict) else {}
        action, path = ev.get("action"), ev.get("path")
        if not action or not path:
            return
        # the WHOLE tick set, not just the wells: the routing reads what is
        # missing from it as "taken out of this log", and a menu that sent
        # the wells alone would drop every curve the panel is drawing
        ticks = _welllog_ticks(str(view_id or ""))
        if action == "welllog-add":
            welllog_tree_wells(view_id,
                               ticks + ([path] if path not in ticks else []))
        elif action == "welllog-remove":
            welllog_tree_wells(view_id, [p for p in ticks if p != path
                                         and _wellbore_of(p) != path])
        elif action == "highlight-3d":
            controller.highlight_rep(path)
        elif action == "highlight-off":
            controller.unselect_rep(path)

    def _refresh_welllog():
        _defer("welllog", _refresh_welllog_now)

    def _extra_curves():
        """The curves other features add to the log (`ctx.welllog_curve_providers`);
        one that fails adds none and says why."""
        out = []
        for provide in getattr(ctx, "welllog_curve_providers", None) or ():
            try:
                out += list(provide() or ())
            except Exception as exc:
                print("[fespp] well-log added curves:", exc, flush=True)
        return out

    def _refresh_welllog_now():
        """Rebuild the correlation panel's payload from the CHECKED channels
        and markers of every wellbore the user sent to it.

        Reading a channel means fetching its block to the server, so this only
        runs when the panel actually exists — no panel, no cost."""
        mv = _multi_view()
        if mv is None:
            return
        panels = mv.panel_ids_of_kind("welllog")
        if not panels:
            return
        wells = list(getattr(state, "ui_welllog_wells", None) or [])
        if wells:
            # the band of the log needs the column: built now if stale
            controller.ensure_stratigraphy()
        extra = _extra_curves()
        # the CRS the 3D views letter their Z with: a well's TVD unit when
        # its trajectory names no CRS that can be read
        try:
            depth_crs = controller.detect_crs("depth", True)
        except Exception as exc:
            print("[fespp] well-log depth CRS:", exc, flush=True)
            depth_crs = None
        for pid in panels:
            # Built per panel because the tree of each one says which of the
            # read channels it holds: unticking a curve takes it out of THIS
            # log and unloads nothing, so the panel cannot read the session's
            # selection as it is. The log view is a singleton, so this loop
            # runs once.
            try:
                payload = welllog_dispatch.build_payload(
                    tree, source_registry, wells, _welllog_channels(pid),
                    strati_columns=getattr(state, "ui_strati_columns", None),
                    synthetics=extra, depth_crs=depth_crs)
            except Exception as exc:
                print("[fespp] well-log payload error:", exc, flush=True)
                return
            # each panel has its own cutoffs, applied on its payload;
            # a NEW dict every time: the widget watches the reference
            rules = getattr(state, f"welllog_cutoffs__{pid}", None) or []
            own = (welllog_dispatch.with_cutoffs(payload, rules) if rules
                   else dict(payload))
            # the datum the user flattened on survives the rebuild
            own["flattenOn"] = getattr(state, f"welllog_flatten__{pid}", None)
            # the undecimated samples fed the statistics; the client draws
            # the decimated ones and must not carry both over the websocket
            own["wells"] = [{k: v for k, v in w.items() if k != "_full"}
                            for w in (own.get("wells") or [])]
            own["csv"] = welllog_dispatch.zones_csv_payload(own, rules)
            state[f"welllog_data__{pid}"] = own
            # what follows the log view, the 3D views drawing its curves in its colours
            for listen in getattr(ctx, "welllog_listeners", None) or ():
                listen(pid, own)

    # ui_strati_columns belongs here: the column can land AFTER a well is
    # already in the panel, and without a rebuild that well keeps the empty
    # stratigraphic band it was first drawn with.
    @state.change("ui_welllog_wells", "selected_paths", "ui_loaded_rep_paths",
                  "ui_strati_columns")
    def _on_welllog_inputs(**_):
        _refresh_welllog()
        # the tree's ticks ARE what the log holds: the curves a tick has just
        # had read tick themselves, and unticking one afterwards drops that
        # one instead of everything the tree was not yet showing as held
        _sync_welllog_trees()

    # the cutoffs are per view, a name no decorator here can spell: the panel
    # registers its own change handler and calls back through this
    @controller.set("refresh_welllog")
    def refresh_welllog():
        _refresh_welllog()

    return _refresh_welllog, _wellbore_of
