"""volumetrics with fluid contacts (engine/volumetrics_dispatch)
a TOOL of a 3D view, like the slicers and the thresholds: it acts on the
grid active in THAT view and draws the contacts there — one state per
view (`ui_volumetrics__<vid>`), never a session panel"""
from paraview import simple as pvsimple
from fesviz.app.views import per_view_state
from fesviz.engine import grid_cells
from fesviz.engine.state_defaults import z_scale_of


def register(core, *, _display_title, _globe_scene, _pv_view_of, _set_tool_target, _volumetrics_rep):
    """Wire the section's controllers and watchers; hands back what
    the rest of the app still calls (_push_volumetrics, _volumetrics)."""
    # the shared services (app/core/context.Core)
    state = core.state
    controller = core.controller
    ctx = core.ctx
    tree = core.tree
    active_data_source = core.active_data_source
    source_registry = core.source_registry
    scheduler = core.scheduler
    displays = core.displays
    _multi_view = core.multi_view
    # --- volumetrics with fluid contacts (engine/volumetrics_dispatch) -------
    # a TOOL of a 3D view, like the slicers and the thresholds: it acts on the
    # grid active in THAT view and draws the contacts there — one state per
    # view (`ui_volumetrics__<vid>`), never a session panel
    _volumetrics = {}

    def _vol(vid):
        return _volumetrics.setdefault(vid, {
            "params": {"grid": "", "poro": "", "ntg": "", "sw": "", "region": "",
                       "goc": None, "owc": None, "show_contacts": False,
                       # surface conditions, optional: the HCPV to STOIIP /
                       # GIIP and the recoverable part
                       "bo": None, "bg": None, "rf_oil": None, "rf_gas": None},
            "result": {},
            "planes": {},      # contact name -> the Plane proxy drawn in the view
        })

    def _volumetrics_sync_grid(vid, force=False):
        """The card follows the view's active grid: when the chosen grid is
        gone (or none was chosen, or `force`), the view's Reservoir grid
        takes its place and the terms are picked again from its kinds; a
        term the user set stays as long as its property is loaded."""
        from fesviz.engine import volumetrics_dispatch as vd
        v = _vol(vid)
        p = v["params"]
        before = p.get("grid")
        grids = {g["path"] for g in vd.grid_choices(state, tree)}
        changed = force or p.get("grid") not in grids
        if changed:
            # a grid the user picked stays; only a missing one is replaced
            if p.get("grid") not in grids:
                rep_path = _volumetrics_rep(vid)
                p["grid"] = rep_path if rep_path in grids else (sorted(grids)[0] if grids else "")
            for k in ("poro", "ntg", "sw", "region"):
                p[k] = ""
            v["result"] = {}
        props = grid_cells.property_choices(state, tree, p.get("grid") or "")
        known = {x["path"] for x in props}
        picks = grid_cells.auto_pick(props) if changed else {}
        for key in ("poro", "ntg", "sw", "region"):
            if changed:
                p[key] = picks.get(key) or ""
            elif p.get(key) and p.get(key) not in known:
                p[key] = ""
        # the contact planes belong to the grid: a grid that went (or was
        # replaced) takes them with it, as a grid picked in the card does
        if p.get("grid") != before and (v["planes"] or p.get("show_contacts")):
            _update_contact_planes(vid)
        return props

    def _push_volumetrics(vid):
        if not vid or not per_view_state.is_live(vid):
            return
        from fesviz.engine import volumetrics_dispatch as vd
        try:
            v = _vol(vid)
            props = _volumetrics_sync_grid(vid)
            out = {"grids": vd.grid_choices(state, tree), "props": props,
                   "params": dict(v["params"])}
            out.update(v["result"] or {})
            out["csv"] = vd.csv_payload(v["result"])
            # the percentile warning follows the CHOICE, not the last
            # compute: a term is flagged where it is picked, before the
            # table exists (the CSV header keeps the computed table's own)
            out["percentile_terms"] = vd.percentile_warnings(v["params"], props)
            state[f"ui_volumetrics__{vid}"] = out
            grid = v["params"].get("grid") or ""
            _set_tool_target(vid, "volumetrics",
                             _display_title(grid) if grid else "")
        except Exception as exc:
            print(f"[fespp] volumetrics error ({vid}):", exc, flush=True)

    def _update_contact_planes(vid):
        """The contacts as horizontal planes through the data in THIS view:
        orange for the GOC, blue for the OWC, at the view's Z scale."""
        v = _vol(vid)
        p = v["params"]
        mv = _multi_view()
        pv_view = mv.get_pv_view(vid) if mv is not None else None
        for name in list(v["planes"]):
            _drop_contact_plane(vid, name)
        v["planes"] = {}
        # the planes are drawn in the local CRS: none on the Earth (D8)
        if pv_view is None or _globe_scene(vid) is not None:
            return
        if not p.get("show_contacts") or not p.get("grid"):
            scheduler.mark_dirty(vid)
            scheduler.flush()
            return
        try:
            b = list(active_data_source.get_source().GetDataInformation().GetBounds())
        except Exception:
            b = None
        if not b or not all(abs(x) < 1e12 for x in b[:4]) or b[0] > b[1]:
            scheduler.mark_dirty(vid)
            scheduler.flush()
            return
        zs = z_scale_of(state, vid)
        pad = 0.05 * max(b[1] - b[0], b[3] - b[2], 1.0)
        x0, x1, y0, y1 = b[0] - pad, b[1] + pad, b[2] - pad, b[3] + pad
        for name, colour in (("goc", (1.0, 0.55, 0.1)), ("owc", (0.15, 0.45, 0.9))):
            depth = p.get(name)
            try:
                depth = float(depth) if depth not in (None, "") else None
            except (TypeError, ValueError):
                depth = None
            if depth is None:
                continue
            z = -depth
            try:
                plane = pvsimple.Plane(registrationName=f"contact_{name}__{vid}")
                plane.Origin = [x0, y0, z]
                plane.Point1 = [x1, y0, z]
                plane.Point2 = [x0, y1, z]
                disp = pvsimple.Show(plane, pv_view)
                disp.DiffuseColor = list(colour)
                disp.AmbientColor = list(colour)
                disp.Opacity = 0.35
                disp.Scale = [1.0, 1.0, zs]
                try:
                    disp.Pickable = 0
                except Exception:
                    pass
                v["planes"][name] = plane
                displays.add(vid, f"plane:{name}", "contact_plane", disp,
                             close=lambda v_=vid, n=name: _drop_contact_plane(v_, n))
            except Exception as exc:
                print(f"[fespp] contact plane {name} ({vid}):", exc, flush=True)
        scheduler.mark_dirty(vid)
        scheduler.flush()

    def _drop_contact_plane(vid, name):
        """One contact plane of a view put away."""
        displays.remove(vid, f"plane:{name}")
        plane = (_volumetrics.get(vid) or {}).get("planes", {}).pop(name, None)
        if plane is None:
            return
        try:
            pv_view = _pv_view_of(vid)
            if pv_view is not None:
                pvsimple.Hide(plane, pv_view)
            pvsimple.Delete(plane)
        except Exception as exc:
            print(f"[fespp] contact plane {name} drop ({vid}):", exc, flush=True)

    @controller.set("volumetrics_refresh")
    def volumetrics_refresh(view_id):
        """The card just opened in this view: its choices and the view's
        grid."""
        _push_volumetrics(view_id)

    @controller.set("volumetrics_set")
    def volumetrics_set(key, value, view_id):
        v = _vol(view_id)
        p = v["params"]
        if key not in p:
            return
        if key in ("goc", "owc", "bo", "bg", "rf_oil", "rf_gas"):
            try:
                value = float(value) if value not in (None, "") else None
            except (TypeError, ValueError):
                value = None
        elif key == "show_contacts":
            value = bool(value)
        else:
            value = value or ""
        if key == "grid":
            p["grid"] = value
            _volumetrics_sync_grid(view_id, force=True)
        else:
            p[key] = value
        if key in ("goc", "owc", "show_contacts", "grid"):
            _update_contact_planes(view_id)
        _push_volumetrics(view_id)

    @controller.set("volumetrics_compute")
    def volumetrics_compute(view_id):
        from fesviz.engine import volumetrics_dispatch as vd
        v = _vol(view_id)
        try:
            v["result"] = vd.compute(state, tree, source_registry, dict(v["params"]))
        except Exception as exc:
            print(f"[fespp] volumetrics compute error ({view_id}):", exc, flush=True)
            v["result"] = {"rows": [], "totals": [], "note": f"error: {exc}"}
        _push_volumetrics(view_id)
        return v["result"]

    @state.change("ui_loaded_array_paths", "ui_loaded_rep_paths")
    def _on_volumetrics_inputs(**_):
        # every live view re-reads its choices: the card is built (and asks
        # for its first refresh) BEFORE its view is wired live, so a view
        # registered only by that first refresh would otherwise never get one
        for vid in list(getattr(ctx, "blockscope_scenes", None) or {}):
            _push_volumetrics(vid)

    return _push_volumetrics, _volumetrics
