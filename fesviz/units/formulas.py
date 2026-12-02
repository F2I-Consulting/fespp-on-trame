"""A formula of the calculator seen in 3D (the PO, 15/10: "l'oeil n'est pas
possible"). Its eye is an eye like any property's: its derived:// path sits
in the view's eye set (app/scene/eyes), the one-colouring-eye-per-grid rule
covers it, and the eye pass colours the grid's block by the array the
derived-arrays filter attaches (engine/derived_arrays, decision Q12) — the
grid's isolate and extracts follow the block. Its values are computed when
an eye first needs them and kept while one shows them: a snapshot, computed
again when the recipes change."""
import numpy as np

from fesviz.app.views import per_view_state
from fesviz.engine import derived_props
from fesviz.engine import property_values
from fesviz.engine.utils.naming import make_valid_vtk_name
from fesviz.units.base import Unit


class Formulas(Unit):
    """The server side of a formula's eye in the 3D views: its values on its
    grid and the array the eye pass (app/features/eye_pass) colours the
    grid's block by.

    `core` (app/core/context.Core) gives the shared services: `ctx`, the
    tree, the sources, the eyes and the app's events. The rest is named:

    - `blocks_for_rep(rep_path)`: [(dataset, flat index)] of a representation's blocks (app/features/node_helpers);
    - `nav_note(view_id, text)`: a line said under a 3D view (units/navigation, made after this unit).
    """

    events = (("new_data", "_new_data_formulas"),)

    def __init__(self, core, *, blocks_for_rep, nav_note):
        self.active_data_source = core.active_data_source
        self.source_registry = core.source_registry
        self.eyes = core.eyes
        self.blocks_for_rep = blocks_for_rep
        self.nav_note = nav_note
        # {formula path: (values, association, array name)}: the formulas an
        # eye shows, read by the Values view and the session's rows too
        self.derived_values = {}
        super().__init__(core)

    def derived_array_name(self, path):
        """What a formula is called on screen ("ƒ name")."""
        _rep_path, name = derived_props.parse_path(path)
        return "ƒ " + (name or "derived")

    def live_view_ids(self):
        """The ids of the 3D views alive."""
        return [view_id for view_id in list(getattr(self.ctx, "blockscope_scenes", None) or {})
                if per_view_state.is_live(view_id)]

    def derived_forget(self, path):
        """The formula's values are dropped and its array leaves the grid's
        blocks."""
        if self.derived_values.pop(path, None) is not None:
            rep_path, _name = derived_props.parse_path(path)
            self.active_data_source.derived.drop(_vtk_name(path), rep_path)

    def derived_gc(self, closing=""):
        """Every formula no view's eye shows any more is forgotten, the view
        `closing` counted as gone."""
        shown = set()
        for view_id in self.live_view_ids():
            if view_id != closing:
                shown.update(path for path in self.eyes.get(view_id) if derived_props.is_derived(path))
        for path in [path for path in self.derived_values if path not in shown]:
            self.derived_forget(path)

    def derived_resolved(self, view_id, path, just_opened=False):
        """(association, array name) of the formula on its grid's blocks,
        computed and attached on first need; None when it cannot be drawn."""
        hit = self.derived_values.get(path)
        if hit is None:
            hit = self._computed(view_id, path)
            if hit is None:
                return None
            self.derived_values[path] = hit
            rep_path, _name = derived_props.parse_path(path)
            self.active_data_source.derived.put(hit[2], rep_path, hit[0], hit[1])
        if just_opened:
            self.nav_note(view_id, f"{self.derived_array_name(path)} colors its grid"
                                   " (computed in this session)")
        return hit[1], hit[2]

    def _computed(self, view_id, path):
        """(values, association, array name) of the formula on its grid, or
        None — the reason in the view's note."""
        rep_path, _name = derived_props.parse_path(path)
        if not rep_path:
            return None
        values = property_values.values_for(self.state, self.tree, self.source_registry, path, rep_path)
        blocks = self.blocks_for_rep(rep_path) or []
        if values is None or not blocks:
            why = property_values.last_error()
            self.nav_note(view_id, f"{self.derived_array_name(path)} cannot be computed now"
                                   + (f": {why}" if why else ""))
            return None
        values = np.asarray(values, dtype=float).ravel()
        cell_count = sum(dataset.GetNumberOfCells() for dataset, _flat in blocks)
        point_count = sum(dataset.GetNumberOfPoints() for dataset, _flat in blocks)
        association = "CELLS" if values.size == cell_count else ("POINTS" if values.size == point_count else "")
        if not association:
            self.nav_note(view_id, f"{self.derived_array_name(path)}: {values.size} values for"
                                   f" {cell_count} cells — not drawn")
            return None
        return values, association, _vtk_name(path)

    def _new_data_formulas(self):
        """A formula's values belong to the cells they were computed on."""
        for path in list(self.derived_values):
            self.derived_forget(path)


def _vtk_name(path):
    """A formula's array name on the grid's blocks: ASCII — ParaView does not
    colour by a name carrying "ƒ"."""
    _rep_path, name = derived_props.parse_path(path)
    return "derived__" + make_valid_vtk_name(name or "value")
