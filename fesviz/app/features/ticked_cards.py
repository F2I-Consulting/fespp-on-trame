"""A property ticked or unticked in a tree: the cards that list a view's
arrays follow it — the Thresholds card's list, the Attributes card's columns,
the Values view (the manager, 15/10: they kept what was ticked when the node
was activated)."""
from fesviz.app.views import per_view_state


def register(core, *, _push_card_arrays, _refresh_values):
    """Wire the watcher."""
    state = core.state
    ctx = core.ctx

    @state.change("ui_loaded_array_paths")
    def _on_ticked_arrays(**_):
        for vid in list(getattr(ctx, "blockscope_scenes", None) or {}):
            if not per_view_state.is_live(vid):
                continue
            try:
                _push_card_arrays(vid, getattr(state, f"active_path__{vid}", None) or "")
                _refresh_values(vid)
            except Exception as exc:
                print(f"[fespp] ticked arrays ({vid}):", exc, flush=True)
