"""The Legends card of a 3D view: every table colouring the view, listed as
the view's one colour bar sees them (engine/legends) — a swatch read from
the table itself, the family and the objects it paints — before each frame
the view draws."""
from functools import partial

from fesviz.app.views import per_view_state
from fesviz.engine import categorical_palette
from fesviz.engine import legends
from fesviz.engine import tree_families
from fesviz.engine.utils import numfmt
from fesviz.units.base import Unit
from fesviz.units.colormap.tables import hex_of, lut_range


class Legends(Unit):
    """The server side of the Legends card of a 3D view (drawn by
    app/views/view_panel beside the view's colour bar).

    `core` (app/core/context.Core) gives the shared services: the state,
    `ctx`, the tree, the render scheduler and the selection of the 3D views.
    The rest is named:

    - `eye_driven_colors`: {view: {selector: eyed property path}}, what the eyes coloured (a dict of app/boot);
    - `push_if_moved(view_id)`: the Colormap card projected again when its table moved (units/colormap).
    """

    # per view: the tables listed, and the length of the view's bar
    owned_keys = {"ui_legends__": None}

    def __init__(self, core, *, eye_driven_colors, push_if_moved):
        self.scheduler = core.scheduler
        self.extracts = core.selection.extracts
        self.eye_driven_colors = eye_driven_colors
        self.push_if_moved = push_if_moved
        super().__init__(core)
        self.scheduler.add_flush_listener(self._publish_legends)

    def _publish_legends(self, view_ids):
        """Before a view is drawn (the render scheduler's flush): its
        Legends card lists every table colouring it, and its Colormap card
        is projected again when the table it falls back to has moved (a
        load pruned the old one, an eye opened without a click) — the
        card, the bar and the list read the scene the frame is drawn from."""
        scenes = getattr(self.ctx, "blockscope_scenes", None) or {}
        for view_id in view_ids:
            scene = scenes.get(view_id)
            if scene is None or not per_view_state.is_live(view_id):
                continue
            try:
                # an eye pass an exception cut short must not leave the bar
                # frozen: nothing draws in the middle of one
                scene.end_bar_gesture()
                self.push_if_moved(view_id)
                tables, focus, hidden = scene.legend_tables()
                rows = legends.legend_rows(tables, focus, hidden, partial(self._row_of, view_id))
                said = {"tables": rows, "bar": scene.bar_length()}
                if (getattr(self.state, f"ui_legends__{view_id}", None) or {}) != said:
                    self.state[f"ui_legends__{view_id}"] = said
            except Exception as exc:
                print(f"[fespp] legends error ({view_id}):", exc, flush=True)

    def _row_of(self, view_id, table):
        """What the legend row of `table` draws: its swatch, its family and
        its objects."""
        return {**_swatch(table["lut"]), **self._painted(view_id, table)}

    def _painted(self, view_id, table):
        """`family` and `owners` of a legend row: the tree family of the
        properties the table paints (Reservoir, Well, Surface, Seismic — as
        the tree's cards sort, engine/tree_families.of_path) and the objects
        they belong to, by name: a grid's property names its grid (the
        blocked wellbores it also paints are its own), a log names its
        wellbore, two wells' GR both wells."""
        eyed = self.eye_driven_colors.get(view_id) or {}
        family, owners = "", []
        for selector in table.get("selectors") or ():
            path = eyed.get(selector) or selector
            # an extract drawn in the grid's place: the table paints it, by
            # its own name (the PO, 21/10)
            shown = [extract.get("title") for extract in (self.extracts.get(view_id) or [])
                     if extract.get("visible") and extract.get("selector") == selector and extract.get("title")]
            tab, node_id = tree_families.of_path(self.tree, path)
            if tab:
                family = family or legends.family_of_tab(tab)
                for name in (shown or [self.tree.find_title(node_id) or ""]):
                    if name and name not in owners:
                        owners.append(name)
        return {"family": family or "other", "owners": owners}


def _swatch(lut):
    """A legend row's swatch: the codes of a table painting by code, else
    its range, its scale and its colours."""
    if categorical_palette.is_indexed(lut):
        return {"codes": categorical_palette.read(lut)}
    low, high = lut_range(lut)
    log = bool(int(getattr(lut, "UseLogScale", 0) or 0))
    return {"lo": numfmt.fmt(low), "hi": numfmt.fmt(high), "log": log, "stops": _stops(lut, low, high, log)}


def _stops(lut, low, high, log):
    """A continuous table's colours sampled left to right, as the bar
    paints them: read from the table itself (its colour space, its log
    scale), not re-interpolated from its nodes in the browser."""
    function = lut.GetClientSideObject()
    stops = []
    for position in legends.sample_positions(low, high, legends.SWATCH_STOPS, log):
        rgb = [0.0, 0.0, 0.0]
        function.GetColor(position, rgb)
        stops.append(hex_of(rgb))
    return stops
