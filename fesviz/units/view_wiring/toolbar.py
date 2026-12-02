"""The toolbar of a 3D view: every tool its kind serves, those whose card
cannot act greyed with the reason, the slicer cards left with nothing to act
on closed — and what the data holds that a tool needs."""
from functools import partial

from fesviz.engine import node_facts
from fesviz.engine import tree_families
from fesviz.engine.node_kinds import ISOLATABLE_KINDS

# the cards closed by the toolbar when their tool can no longer act
CLOSED_WHEN_IDLE = ("slicers", "thresholds")


def view_kind(state, view_id):
    """"globe" for the Globe view, "render" for a 3D view."""
    return "globe" if getattr(state, f"ui_globe_mode__{view_id}", False) else "render"


def lattice_rows(state):
    """The rows of the lattice grids, listed after the assembly."""
    return getattr(state, "ui_cube_grid_rows", None) or ()


def families_held(state):
    """The tree families (engine/tree_families) the data holds."""
    return tree_families.present(state.assembly_xml or "", lattice_rows(state))


class Toolbar:
    """The toolbar of each 3D view, written as `view_tools_<view>`.

    `core` (app/core/context.Core) gives the state, `ctx`, the tree and the
    open cards. The rest is named:

    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `slicer_grid(view_id)`: (path, selector, scene) of the grid the slicers act on (units/slicers);
    - `volumetrics_rep(view_id)`: the representation the view's Volumetrics card cubes (units/view_wiring).
    """

    # a tool's `needs` -> the method saying whether it can act in a view (a
    # tool that cannot is greyed with its reason, tools_config.NEEDS_WHY); a
    # tree card's need is its family, held by the data or not
    NEEDS = {"grid": "_has_grid", "thresholdable": "_has_thresholdable", "volume": "_has_volume",
             "loaded": "_has_loaded", "property": "_has_property", "series": "_has_series",
             "views": "_has_other_view"}

    def __init__(self, core, *, rep_path_of, slicer_grid, volumetrics_rep):
        self.state = core.state
        self.ctx = core.ctx
        self.tree = core.tree
        self.cards = core.cards
        self.rep_path_of = rep_path_of
        self.slicer_grid = slicer_grid
        self.volumetrics_rep = volumetrics_rep
        # whether each card of CLOSED_WHEN_IDLE could act at the last look: (view, key) -> bool
        self._able = {}

    def refresh(self, view_id):
        """The toolbar of THIS view: every tool its KIND serves (a 3D view, the
        Globe), those whose ``needs`` precondition is not met greyed with the
        reason as their title (tools_config.toolbar). Recomputed server-side
        on every change that can flip an answer — a view is built long
        before any data exists, so a list frozen at build time is always
        wrong."""
        from fesviz.app.views.tools_config import TOOLS, MODE_TOOLS, toolbar
        kind = view_kind(self.state, view_id)
        entries = [tool for tool in TOOLS if kind in tool.get("kinds", ("render", "globe"))]
        if kind == "render":
            entries += MODE_TOOLS
        has_data = bool(self.state.ui_has_data)
        self._close_idle_cards(view_id, entries, has_data)
        # a card open stays closable: its button is not greyed under it
        open_keys = set(self.cards.keys(view_id) or ())
        self.state[f"view_tools_{view_id}"] = toolbar(entries, partial(self._why_greyed, view_id, has_data, open_keys))

    def _close_idle_cards(self, view_id, entries, has_data):
        """A slicer card left with nothing to act on — its object unticked,
        nothing drawn any more — closes, and its button greys (the PO,
        03/11: "si plus rien dans la 3D view le slicer est inutile"). On
        the change only: a card opened before its object is drawn (a
        session put back) is not closed under the reader."""
        for tool in entries:
            if tool["key"] not in CLOSED_WHEN_IDLE:
                continue
            try:
                able = has_data and bool(self.can_act(tool["needs"], view_id))
            except Exception as exc:
                print(f"[fespp] toolbar gate {tool['needs']!r} ({view_id}):", exc, flush=True)
                able = True
            was_able = self._able.get((view_id, tool["key"]))
            self._able[(view_id, tool["key"])] = able
            if was_able and not able and self.cards.is_open(view_id, tool["key"]):
                self.cards.close(view_id, tool["key"])

    def _why_greyed(self, view_id, has_data, open_keys, tool):
        """"" when `tool` can act in the view, else why not: its button is
        greyed with it."""
        from fesviz.app.views.tools_config import NEEDS_WHY, NO_DATA_WHY
        # nothing imported (no EPC, no ETP dataspace): every one of these
        # tools acts on data
        if not has_data:
            return NO_DATA_WHY
        need = tool.get("needs")
        if not need or tool["key"] in open_keys:
            return ""
        try:
            if self.can_act(need, view_id):
                return ""
        except Exception as exc:
            # never grey a tool because a probe threw
            print(f"[fespp] toolbar gate {need!r} ({view_id}):", exc, flush=True)
            return ""
        return NEEDS_WHY.get(need, "nothing to act on yet")

    # ---- what a tool needs to act ----------------------------------------------------

    def can_act(self, need, view_id):
        """Whether a tool that needs `need` can act in `view_id`; a need no
        tool knows raises KeyError."""
        if need in tree_families.KEYS:
            return need in families_held(self.state)
        return getattr(self, self.NEEDS[need])(view_id)

    def _has_grid(self, view_id):
        """Offer the slicers exactly when they can act: same resolver the
        panel and the isolate use, so the button never promises an empty
        panel. Since 29/10 the card cuts the whole scene when no object is
        picked or active: offered as soon as the view draws something."""
        pick = getattr(self.ctx, "geometry_target", None)
        if pick is not None:
            return bool(pick(view_id))
        path, _selector, _scene = self.slicer_grid(view_id)
        return bool(path)

    def _has_volume(self, view_id):
        return bool(self.volumetrics_rep(view_id))

    def _has_thresholdable(self, _view_id):
        """The Thresholds card can act as soon as a property is read on a
        representation a threshold can isolate — a grid, a
        sub-representation, a surface, a polyline or point set (the PO,
        27/10: "dès qu'il y a 1 propriété de cochée, ijkgrid ou autre, même
        surface"). WIDER THAN THE SLICERS, on purpose: a crop needs a
        structured grid, a threshold only values."""
        return self._any_read_of(ISOLATABLE_KINDS, of_rep=True)

    def _has_series(self, _view_id):
        """A time series or a multi-realization property is read: the
        TS/MR card has something to step through."""
        return self._any_read_of(node_facts.SERIES_KINDS, of_rep=False)

    def _any_read_of(self, kinds, *, of_rep):
        """Whether a property read is of one of `kinds` — its representation,
        with `of_rep`."""
        for array_path in self.state.ui_loaded_array_paths or ():
            path = self.rep_path_of(array_path) if of_rep else array_path
            node_id = self.tree.find_node_id(path) if path else None
            if node_id is not None and (self.tree.find_type(node_id) or "") in kinds:
                return True
        return False

    def _has_loaded(self, _view_id):
        return bool(self.state.ui_loaded_rep_paths)

    def _has_property(self, _view_id):
        return bool(self.state.ui_loaded_array_paths)

    def _has_other_view(self, view_id):
        """Another plain 3D view to link this one's camera to (a Globe
        view's camera lives on the Earth: it links to nothing)."""
        others = [panel for panel in (self.state.fespp_render_panels or [])
                  if panel.get("id") != view_id and not panel.get("globe")]
        return bool(others)
