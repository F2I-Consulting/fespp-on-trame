"""Volumetrics with fluid contacts (engine/volumetrics_dispatch): a TOOL of a
3D view, like the slicers and the thresholds. It acts on the grid active in
THAT view and draws the contacts there — one state per view
(`ui_volumetrics__<vid>`), never a session panel."""
from paraview import simple as pvsimple

from fesviz.app.views import per_view_state
from fesviz.engine import grid_cells
from fesviz.engine.state_defaults import z_scale_of
from fesviz.units.base import Unit

# the terms of the computation picked from the grid's properties
TERMS = ("poro", "ntg", "sw", "region")
# what the card sets as numbers: the contacts' depths, the surface
# conditions and the recovery factors
NUMBERS = ("goc", "owc", "bo", "bg", "rf_oil", "rf_gas")
# each contact as a plane: its colour, orange for the GOC, blue for the OWC
CONTACTS = (("goc", (1.0, 0.55, 0.1)), ("owc", (0.15, 0.45, 0.9)))


class Volumetrics(Unit):
    """The server side of the Volumetrics card of a 3D view (the widget
    `fesviz_volumetrics`, mounted by app/views/tools_config) and of the
    contact planes it draws in its view.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the sources, the render scheduler, the
    displays and the multi-view. The rest is named:

    - `display_title(path)`: the name a node is shown by (app/features/node_helpers);
    - `globe_scene(view_id)`: the Globe scene of a view, None for a plain 3D view (units/globe);
    - `pv_view_of(view_id)`: the ParaView view of a 3D view (units/navigation, made after this unit);
    - `set_tool_target(view_id, tool, title)`: the object a card acts on, said in its title (app/features/node_helpers);
    - `volumetrics_rep(view_id)`: the grid the view's card follows (units/view_wiring).
    """

    controllers = ("volumetrics_refresh", "volumetrics_set", "volumetrics_compute")
    watches = (("ui_loaded_array_paths ui_loaded_rep_paths", "_on_inputs"),)
    # per view: the card's choices, parameters and result
    owned_keys = {"ui_volumetrics__": None}

    def __init__(self, core, *, display_title, globe_scene, pv_view_of, set_tool_target, volumetrics_rep):
        self.active_data_source = core.active_data_source
        self.source_registry = core.source_registry
        self.scheduler = core.scheduler
        self.displays = core.displays
        self.display_title = display_title
        self.globe_scene = globe_scene
        self.pv_view_of = pv_view_of
        self.set_tool_target = set_tool_target
        self.volumetrics_rep = volumetrics_rep
        # {view: its card's parameters, result and contact planes}; a closed
        # view's goes with it (units/panels)
        self.by_view = {}
        super().__init__(core)

    def _card(self, view_id):
        """What the card of `view_id` holds, made on first use."""
        return self.by_view.setdefault(view_id, {
            "params": {"grid": "", "poro": "", "ntg": "", "sw": "", "region": "",
                       "goc": None, "owc": None, "show_contacts": False,
                       # surface conditions, optional: the HCPV to STOIIP /
                       # GIIP and the recoverable part
                       "bo": None, "bg": None, "rf_oil": None, "rf_gas": None},
            "result": {},
            "planes": {},      # contact name -> the Plane proxy drawn in the view
        })

    def _follow_grid(self, view_id, force=False):
        """The card follows the view's active grid: when the chosen grid is
        gone (or none was chosen, or `force`), the view's Reservoir grid
        takes its place and the terms are picked again from its kinds; a
        term the user set stays as long as its property is loaded. Gives
        the grid's properties."""
        from fesviz.engine import volumetrics_dispatch
        card = self._card(view_id)
        params = card["params"]
        before = params.get("grid")
        grids = {grid["path"] for grid in volumetrics_dispatch.grid_choices(self.state, self.tree)}
        changed = force or params.get("grid") not in grids
        if changed:
            # a grid the user picked stays; only a missing one is replaced
            if params.get("grid") not in grids:
                rep_path = self.volumetrics_rep(view_id)
                params["grid"] = rep_path if rep_path in grids else (sorted(grids)[0] if grids else "")
            for term in TERMS:
                params[term] = ""
            card["result"] = {}
        props = grid_cells.property_choices(self.state, self.tree, params.get("grid") or "")
        known = {prop["path"] for prop in props}
        picks = grid_cells.auto_pick(props) if changed else {}
        for term in TERMS:
            if changed:
                params[term] = picks.get(term) or ""
            elif params.get(term) and params.get(term) not in known:
                params[term] = ""
        # the contact planes belong to the grid: a grid that went (or was
        # replaced) takes them with it, as a grid picked in the card does
        if params.get("grid") != before and (card["planes"] or params.get("show_contacts")):
            self._draw_contacts(view_id)
        return props

    def push_volumetrics(self, view_id):
        """The card of `view_id` shows its choices, its parameters and its
        result; its title names its grid."""
        if not view_id or not per_view_state.is_live(view_id):
            return
        from fesviz.engine import volumetrics_dispatch
        try:
            card = self._card(view_id)
            props = self._follow_grid(view_id)
            shown = {"grids": volumetrics_dispatch.grid_choices(self.state, self.tree), "props": props,
                     "params": dict(card["params"])}
            shown.update(card["result"] or {})
            shown["csv"] = volumetrics_dispatch.csv_payload(card["result"])
            # the percentile warning follows the CHOICE, not the last
            # compute: a term is flagged where it is picked, before the
            # table exists (the CSV header keeps the computed table's own)
            shown["percentile_terms"] = volumetrics_dispatch.percentile_warnings(card["params"], props)
            self.state[f"ui_volumetrics__{view_id}"] = shown
            grid = card["params"].get("grid") or ""
            self.set_tool_target(view_id, "volumetrics", self.display_title(grid) if grid else "")
        except Exception as exc:
            print(f"[fespp] volumetrics error ({view_id}):", exc, flush=True)

    # ---- the contact planes -----------------------------------------------------------

    def _draw_contacts(self, view_id):
        """The contacts as horizontal planes through the data in THIS view:
        orange for the GOC, blue for the OWC, at the view's Z scale."""
        card = self._card(view_id)
        params = card["params"]
        multi_view = self.multi_view()
        pv_view = multi_view.get_pv_view(view_id) if multi_view is not None else None
        for name in list(card["planes"]):
            self._drop_contact(view_id, name)
        card["planes"] = {}
        # the planes are drawn in the local CRS: none on the Earth (D8)
        if pv_view is None or self.globe_scene(view_id) is not None:
            return
        corners = self._plane_corners() if params.get("show_contacts") and params.get("grid") else None
        if corners is not None:
            z_scale = z_scale_of(self.state, view_id)
            for name, colour in CONTACTS:
                depth = _number(params.get(name))
                if depth is not None:
                    self._show_contact(view_id, pv_view, name, colour, corners, -depth, z_scale)
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def _plane_corners(self):
        """(x0, x1, y0, y1): the data's extent and a margin, where the planes
        are drawn; None without usable bounds."""
        try:
            bounds = list(self.active_data_source.get_source().GetDataInformation().GetBounds())
        except Exception:
            bounds = None
        if not bounds or not all(abs(value) < 1e12 for value in bounds[:4]) or bounds[0] > bounds[1]:
            return None
        pad = 0.05 * max(bounds[1] - bounds[0], bounds[3] - bounds[2], 1.0)
        return bounds[0] - pad, bounds[1] + pad, bounds[2] - pad, bounds[3] + pad

    def _show_contact(self, view_id, pv_view, name, colour, corners, elevation, z_scale):
        """The contact `name` drawn as a plane at `elevation` in the view."""
        x0, x1, y0, y1 = corners
        try:
            plane = pvsimple.Plane(registrationName=f"contact_{name}__{view_id}")
            plane.Origin = [x0, y0, elevation]
            plane.Point1 = [x1, y0, elevation]
            plane.Point2 = [x0, y1, elevation]
            display = pvsimple.Show(plane, pv_view)
            display.DiffuseColor = list(colour)
            display.AmbientColor = list(colour)
            display.Opacity = 0.35
            display.Scale = [1.0, 1.0, z_scale]
            try:
                display.Pickable = 0
            except Exception:
                pass
            self._card(view_id)["planes"][name] = plane
            self.displays.add(view_id, f"plane:{name}", "contact_plane", display,
                              close=lambda closed=view_id, contact=name: self._drop_contact(closed, contact))
        except Exception as exc:
            print(f"[fespp] contact plane {name} ({view_id}):", exc, flush=True)

    def _drop_contact(self, view_id, name):
        """One contact plane of a view put away."""
        self.displays.remove(view_id, f"plane:{name}")
        plane = (self.by_view.get(view_id) or {}).get("planes", {}).pop(name, None)
        if plane is None:
            return
        try:
            pv_view = self.pv_view_of(view_id)
            if pv_view is not None:
                pvsimple.Hide(plane, pv_view)
            pvsimple.Delete(plane)
        except Exception as exc:
            print(f"[fespp] contact plane {name} drop ({view_id}):", exc, flush=True)

    # ---- the card's gestures ------------------------------------------------------------

    def volumetrics_refresh(self, view_id):
        """The card just opened in this view: its choices and the view's
        grid."""
        self.push_volumetrics(view_id)

    def volumetrics_set(self, key, value, view_id):
        """One parameter of the card set: a grid picked, a term, a contact,
        a surface condition."""
        params = self._card(view_id)["params"]
        if key not in params:
            return
        if key in NUMBERS:
            value = _number(value)
        elif key == "show_contacts":
            value = bool(value)
        else:
            value = value or ""
        if key == "grid":
            params["grid"] = value
            self._follow_grid(view_id, force=True)
        else:
            params[key] = value
        if key in ("goc", "owc", "show_contacts", "grid"):
            self._draw_contacts(view_id)
        self.push_volumetrics(view_id)

    def volumetrics_compute(self, view_id):
        """The volumes of the card's grid, by region and in total."""
        from fesviz.engine import volumetrics_dispatch
        card = self._card(view_id)
        try:
            card["result"] = volumetrics_dispatch.compute(self.state, self.tree, self.source_registry,
                                                          dict(card["params"]))
        except Exception as exc:
            print(f"[fespp] volumetrics compute error ({view_id}):", exc, flush=True)
            card["result"] = {"rows": [], "totals": [], "note": f"error: {exc}"}
        self.push_volumetrics(view_id)
        return card["result"]

    def _on_inputs(self, **_changes):
        """Every live view re-reads its choices: the card is built (and asks
        for its first refresh) BEFORE its view is wired live, so a view
        registered only by that first refresh would otherwise never get one."""
        for view_id in list(getattr(self.ctx, "blockscope_scenes", None) or {}):
            self.push_volumetrics(view_id)


def _number(value):
    """A number the card sets, None for none or for what is not one."""
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
