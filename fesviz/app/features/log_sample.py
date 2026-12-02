"""The well log's "From grid" curves: a grid property sampled along a
trajectory (engine/trajectory_sampling), drawn dashed beside the measured
logs, added to the log view through `ctx.welllog_curve_providers`."""
from fesviz.engine import stats_dispatch
from fesviz.engine import welllog_dispatch


def register(core, *, _refresh_welllog):
    """Wire the sampling's watchers and its curves into the log view."""
    state = core.state
    ctx = core.ctx
    tree = core.tree
    source_registry = core.source_registry

    def _curves():
        """The curves the session's requests (`ui_welllog_synth`) ask for; none
        while the sampling is not offered, so a session's requests draw nothing
        the panel could not take back out."""
        from fesviz.app.core import previews
        requests = (getattr(state, "ui_welllog_synth", None) or []
                    if previews.offered("log_sample") else [])
        from fesviz.engine import trajectory_sampling
        return trajectory_sampling.curves_for(state, tree, source_registry, requests)

    ctx.welllog_curve_providers = list(getattr(ctx, "welllog_curve_providers", None) or []) + [_curves]

    @state.change("ui_welllog_synth")
    def _on_requests(**_):
        _refresh_welllog()

    @state.change("ui_welllog_wells", "ui_loaded_array_paths")
    def _on_welllog_synth_choices(**_):
        """What the panel's "from grid" editor can offer: the wellbores in
        the panel, and the loaded properties that live on a grid — a channel
        cannot be sampled along a trajectory, it IS one."""
        wells = []
        for p in list(getattr(state, "ui_welllog_wells", None) or []):
            nid = tree.find_node_id(p)
            wells.append({"title": (tree.find_title(nid) if nid is not None
                                    else None) or p, "value": p})
        props = []
        for p in list(getattr(state, "ui_loaded_array_paths", None) or []):
            rep_path = stats_dispatch._rep_path_for_array_path(tree, p)
            rid = tree.find_node_id(rep_path) if rep_path else None
            if rid is None or (tree.find_type(rid) or "") not in (
                    "IjkGrid", "UnstructuredGrid"):
                continue
            nid = tree.find_node_id(p)
            props.append({
                "title": stats_dispatch._title_and_kind(tree, p)[0] or p,
                "value": p,
                "unit": welllog_dispatch._attr(tree, nid, "uom"),
                "kind": welllog_dispatch._attr(tree, nid, "propertyKind"),
            })
        state.welllog_synth_choices = {"wells": wells, "props": props}
