"""The hand and the mouse of a 3D view's title bar.

HAND: the scene moves — drag to rotate, wheel to zoom, right or middle drag
to pan. MOUSE: show position — the scene is FIXED (the view panel stops every
press and every wheel notch before vtk.js sees them) and the pointer reads
what is under it: position, block, wellbore, cell, property value with its
unit, on the readout's line under the view (each sample read by the
per-view wiring, app/features/view_wiring and cursor). Back to the hand to
move the scene again."""
from fesviz.units.base import Unit


class TitleBar(Unit):
    """The server side of the hand and the mouse of a 3D view's title bar
    (the widget `fesviz_title3dview`, mounted by app/views/render_panel).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller and the cards of the views. The rest is named:

    - `selection_off(view_id)`: the view's selection let go when no selection tool is left on (app/features/selection_state).
    """

    controllers = ("view_cursor_mode",)
    # per view: the mouse on (the title bar's switch, the crosshair over the
    # view), and the readout's line it fills (each sample written by the
    # per-view wiring, app/features/view_wiring)
    owned_keys = {"ui_cursor_mode__": None, "ui_cursor_pos__": None}

    def __init__(self, core, *, selection_off):
        self.cards = core.cards
        self.selection_off = selection_off
        super().__init__(core)

    def view_cursor_mode(self, view_id, on):
        """True: the mouse (show position, scene fixed); False: the hand."""
        view_id = str(view_id or "")
        if not on:
            self.cursor_mode_off(view_id)
            return
        self.state[f"ui_cursor_mode__{view_id}"] = True
        # a selection mode wants the same left button: one at a time. The
        # cards' registry is read here: it imports the cards' widgets.
        from fesviz.app.views.tools_config import MODE_TOOLS
        modes = {tool["key"] for tool in MODE_TOOLS}
        open_cards = self.cards.keys(view_id)
        if any(key in modes for key in open_cards):
            self.cards.set(view_id, [key for key in open_cards if key not in modes])
            self.cards.sync_modes(view_id)
            # the selection tool went off: so do its cells
            self.selection_off(view_id)

    def cursor_mode_off(self, view_id):
        """Back to the hand: the mouse off and its readout emptied."""
        view_id = str(view_id or "")
        if getattr(self.state, f"ui_cursor_mode__{view_id}", False):
            self.state[f"ui_cursor_mode__{view_id}"] = False
            self.state[f"ui_cursor_pos__{view_id}"] = ""
