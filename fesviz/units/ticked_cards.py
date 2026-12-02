"""A property ticked or unticked in a tree: the cards that list a view's
arrays follow it — the Thresholds card's list, the Attributes card's columns,
the Values view (the manager, 15/10: they kept what was ticked when the node
was activated)."""
from fesviz.app.views import per_view_state
from fesviz.units.base import Unit


class TickedCards(Unit):
    """The server side of the lists of a 3D view's arrays as the trees'
    ticks move: its cards' (app/views/tools_config) and its Values view's
    (app/views/values_panel).

    `core` (app/core/context.Core) gives the shared services: the state and
    `ctx`. The rest is named:

    - `push_card_arrays(view_id, active_path)`: a view's cards list its arrays again (app/features/node_helpers);
    - `refresh_values(view_id)`: a view's Values table read again (app/features/selection_state).
    """

    watches = (("ui_loaded_array_paths", "_on_ticked_arrays"),)

    def __init__(self, core, *, push_card_arrays, refresh_values):
        self.push_card_arrays = push_card_arrays
        self.refresh_values = refresh_values
        super().__init__(core)

    def _on_ticked_arrays(self, **_changes):
        """Every live 3D view's cards list the arrays read now."""
        for view_id in list(getattr(self.ctx, "blockscope_scenes", None) or {}):
            if not per_view_state.is_live(view_id):
                continue
            try:
                self.push_card_arrays(view_id, getattr(self.state, f"active_path__{view_id}", None) or "")
                self.refresh_values(view_id)
            except Exception as exc:
                print(f"[fespp] ticked arrays ({view_id}):", exc, flush=True)
