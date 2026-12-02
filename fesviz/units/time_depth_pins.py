"""The columns of the time-depth model drawn in the 3D views that show
its grid (the Velocity model's eye open there, and drawn): each column as
the arrow of its track, in the view's domain (its points at their depth in
a depth view, at their two-way time in a time view). A model not generated
yet has no grid in the tree: what its inputs would make is drawn with them
in the 3D view in use while the model's view is open and that view is in
time — its outside, coloured by its velocity (`velocity_model.Cube.shell`) —,
converting nothing; a view in depth draws nothing of it; Generate
makes it a grid of the Seismic tree, drawn by the reader from then on.

Per view, three sources (TrivialProducers, as the Globe's marks) and the
labels: the lines — one segment per interval coloured by its interval
velocity, a cone below the last point (the last interval carried on); the
points — a sphere at every point; the halo — the active column in green;
a billboard label with each column's name above its zero. The colours are
the view's: the table painting the Velocity model's velocity there (its
scoped LUT), published as `ui_time_depth_colors__<vid>` = {lo, hi, stops,
log} for the card's tracks, so a column reads the same in the card, in the
view and on the grid; Viridis on the velocity model's range while the view paints
none, and the view's table starts on Viridis too. The columns have no colour bar of their own; a model not
generated yet has the view's one bar (engine/blockscope/bars) while no table of the scene holds it, titled and placed
as its grid's will be. Nothing is pickable (a pickable non-PDC
source resolves to the first loaded block — the Globe's lesson): the
cursor's ray meets them through `ctx.cursor_probes` instead, which reads a
column's name, depth, two-way time and interval velocity under the
pointer (and the depth on the Velocity model's grid in a time view).

Drawn again when the model changes, after every eye pass of a view
(eye_pass calls `refresh`), when the view switches domain (units/view_domain
does), when the vertical scale changes or a grid is ticked or unticked; the colours read again before every
frame (a render scheduler flush listener: the Colormap card edits them);
released with the view.

Hooks: ``ctx.time_depth_pins_refresh(vid=None)``.
"""
from paraview import simple as pvsimple

from fesviz.app.views import camera, per_view_state
from fesviz.engine import crs_reference, geo, legends, node_facts, view_routing
from fesviz.engine.blockscope import bars as view_bars
from fesviz.engine.sources import leaf_rep
from fesviz.engine.state_defaults import z_scale_of
from fesviz.engine.utils import numfmt
from fesviz.units.base import Unit

TIME = crs_reference.DOMAINS[1]
ARRAY = "velocity"
PROBE = "TDLaw"         # the columns' geometry, as the cursor's ray meets it
LUT_NAME = "fesppVelocityPins"
PRESETS = ("Viridis", "Viridis (matplotlib)")   # ParaView 6's name, then ParaView 5's
COLORS = "ui_time_depth_colors__"               # + view id
BAR_TITLE = "Average velocity (m/s)"             # the bar of a model not generated yet
F2I_GREEN = (0.56, 0.76, 0.12)
WHITE = (1.0, 1.0, 1.0)


class TimeDepthPins(Unit):
    """The server side of what the T→D model draws of its own in the 3D
    views — its columns, the box of a model not generated yet, their labels
    and that box's colour bar — and of the colours the T→D model view's
    tracks take from the view in use (the widget of app/views/time_depth_panel).

    `core` (app/core/context.Core) gives the shared services: the state,
    `ctx`, the render scheduler, the app's events and the multi-view. It
    takes nothing else: it reads the velocity model through `ctx`
    (units/time_depth, units/time_depth_tree, units/view_domain), and the
    rest of the application calls it there (`_wire_hooks`)."""

    watches = (
        # the model's view paints its tracks as the 3D view in use does
        ("fespp_last_render_panel_id", "_colors_in_use"),
        # a grid ticked or unticked
        ("ui_loaded_rep_paths", "_loaded_moved"),
    )
    events = (("view_closed", "_forget_view"),)
    # the colours of the velocity, per view and as the view in use paints them
    owned_keys = {"ui_time_depth_colors__": None, "ui_time_depth_colors": {}}

    def __init__(self, core):
        self.scheduler = core.scheduler
        # view -> {"srcs": {part: (source, representation)}, "labels": {column:
        # (text, representation)}, "drawn": the stamp of what is drawn | None,
        # "cube_lut": the table of a model no view paints, "bar_title"}
        self.drawings = {}
        self.own_preset = False         # the table of a model no view paints set on Viridis
        self.presets_given = set()      # (view, array): the tables of a velocity that took their first preset
        super().__init__(core)
        self._wire_hooks()

    def _wire_hooks(self):
        """What the rest of the application calls of this unit, handed over
        through `ctx`; the colours read before each frame."""
        ctx = self.ctx
        self.scheduler.add_flush_listener(self._publish_colors)
        ctx.cursor_probes = list(getattr(ctx, "cursor_probes", None) or []) + [(self._probe_targets, self._probe_line)]
        ctx.time_depth_pins_refresh = self.refresh
        ctx.time_depth_law_listeners = list(getattr(ctx, "time_depth_law_listeners", None) or []) + [self.refresh]

    def _scene_of(self, view_id):
        """The BlockScope scene of the view, or None."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    # ---- the colours -----------------------------------------------------------------

    def _view_lut(self, view_id):
        """The table the view paints the Velocity model's velocity with,
        None while it paints it with none (not shown, a solid colour)."""
        current = self._hook("time_depth_tree_current", None)
        scene = self._scene_of(view_id)
        if not current or scene is None:
            return None
        entry = scene.block_state.get(current.get("grid") or "")
        if entry is None or not entry.color_array or (entry.assoc or "CELLS") != "CELLS":
            return None
        return scene.scoped_lut(entry.color_array)

    def _colors_in_use(self, **_changes):
        """The model's view paints its tracks as the 3D view in use does."""
        in_use = view_routing.model_view(self.state)
        colors = (getattr(self.state, COLORS + in_use, None) or {}) if in_use else {}
        if (getattr(self.state, "ui_time_depth_colors", None) or {}) != colors:
            self.state.ui_time_depth_colors = colors

    def _publish_colors(self, view_ids):
        """Before a frame: the view's colours of the velocity to the card,
        and to the columns drawn there."""
        for view_id in view_ids:
            try:
                self._start_on_viridis(view_id)
                lut = self._view_lut(view_id)
                colors = _colors_of(lut) if lut is not None else {}
                name = COLORS + str(view_id)
                if (getattr(self.state, name, None) or {}) != colors:
                    self.state[name] = colors
                self._colors_in_use()
                self._preview_bar(view_id)
                drawing = self.drawings.get(view_id)
                lines = drawing["srcs"].get("lines") if drawing is not None else None
                if lines is not None and drawing["drawn"] is not None:
                    wanted = lut if lut is not None else drawing.get("cube_lut")
                    if wanted is not None and lines[1].LookupTable != wanted:
                        lines[1].LookupTable = wanted
            except Exception as exc:
                print(f"[fespp] time-depth columns ({view_id}): colours not read ({exc!r})", flush=True)

    def _preview_bar(self, view_id):
        """The view's one colour bar on the velocity of a model not generated
        yet, while its box is drawn there and no table of the scene has the
        bar; hidden otherwise. Looked up among the view's bars: asking
        ParaView for one makes it, visible."""
        drawing = self.drawings.get(view_id)
        pv_view = self._pv_view(view_id) if drawing is not None else None
        lut = drawing.get("cube_lut") if drawing is not None else None
        if pv_view is None or lut is None:
            return
        scene = self._scene_of(view_id)
        boxed = drawing["drawn"] is not None and bool(drawing["drawn"][-1])
        if boxed and scene is not None and scene.bars.table() is None:
            bar = pvsimple.GetScalarBar(lut, pv_view)
            view_bars.dress(bar, drawing.get("bar_title") or BAR_TITLE)
            bar.Visibility = 1
            return
        for representation in pv_view.Representations:
            if (representation.GetXMLName() == "ScalarBarWidgetRepresentation"
                    and getattr(representation, "LookupTable", None) == lut
                    and int(getattr(representation, "Visibility", 0))):
                representation.Visibility = 0

    def _start_on_viridis(self, view_id):
        """The view's table of a model's velocity starts on Viridis, once, at
        the first frame painting with it: the colours the tracks fall back on
        and those of the model's preview, and no alarm in a model whose
        velocities sit at the top of their range. Each velocity has its table
        (a model made by hand, one read from the wells: two arrays). The
        Colormap card changes it from then on; a table a session wrote back
        keeps its colours."""
        lut = self._view_lut(view_id)
        if lut is None:
            return
        current = self.ctx.time_depth_tree_current()
        array = self.ctx.blockscope_scenes[view_id].block_state[current["grid"]].color_array
        if (view_id, array) in self.presets_given or (view_id, array) in self.ctx.colormap_restored:
            return
        self.presets_given.add((view_id, array))
        name = _viridis(lut)
        if name:
            self.ctx.colormap_presets[(view_id, array)] = name
            # the card's nodes still pending would write the old colours back
            self.ctx.colormap_push(view_id)

    def _lut(self, cube):
        """The colours of a model no view paints yet: Viridis on its range of
        velocities, as the table of its grid will start once generated — the
        same colours before and after Generate."""
        lut = pvsimple.GetColorTransferFunction(LUT_NAME)
        if not self.own_preset:
            _viridis(lut)
            self.own_preset = True
        summary = cube.summary()
        low, high = float(summary["vmin"]), float(summary["vmax"])
        if high <= low:
            # one velocity everywhere: in the middle of the table, as a reader's grid is
            low, high = low - 10.0, low + 10.0
        lut.RescaleTransferFunction(low, high)
        return lut

    # ---- where they are drawn --------------------------------------------------------

    def _shown_views(self):
        """The live 3D views showing the active model's grid: loaded, a row of
        one of its versions with its eye open there, and drawn (an object of
        the other domain the view does not convert is not)."""
        rows = tuple(self._hook("time_depth_tree_active_rows", ()))
        if not rows:
            return []
        if not any(node_facts.is_under(path, rows) for path in getattr(self.state, "ui_loaded_rep_paths", None) or ()):
            return []
        shown = []
        for view_id in getattr(self.ctx, "blockscope_scenes", None) or {}:
            if not per_view_state.is_live(view_id):
                continue
            undrawn = set(getattr(self.state, f"undrawn_paths__{view_id}", None) or ())
            if any(node_facts.is_under(path, rows) and path not in undrawn
                   for path in getattr(self.state, f"visible_paths__{view_id}", None) or ()):
                shown.append(view_id)
        return shown

    def _preview_views(self):
        """The live 3D views that show a model not generated yet: the one in
        use while the model's view is open, in time — a velocity model is in
        time, a view in depth draws nothing of it."""
        return [view_id for view_id in self._hook("time_depth_card_views", ())
                if per_view_state.is_live(view_id) and self._hook("view_domain_of", None, view_id) == TIME]

    def _pv_view(self, view_id):
        """The render view of `view_id`, None without one (said)."""
        multi_view = self.multi_view()
        try:
            return multi_view.get_pv_view(view_id) if multi_view is not None else None
        except Exception as exc:
            print(f"[fespp] time-depth columns ({view_id}): no render view ({exc})", flush=True)
            return None

    def _earth_code(self, view_id):
        """The EPSG code `view_id` draws round the Earth with: 0 there without
        one, None in a plain 3D view."""
        return getattr(self._scene_of(view_id), "epsg", None)

    # ---- the drawing -----------------------------------------------------------------

    def refresh(self, view_id=None):
        """The columns in `view_id` (every view when None) as the model says
        now: drawn where its grid is shown, hidden elsewhere."""
        cube = self._hook("time_depth_cube", None)
        key = self._hook("time_depth_cube_key", "")
        columns = self._hook("time_depth_columns", [])
        active = self._hook("time_depth_active", None)
        model = self._hook("time_depth_law", None)
        boxed = set()
        if cube is None and getattr(self.ctx, "time_depth_preview", None):
            # no model yet: what its inputs would make, drawn from itself
            cube, key = self.ctx.time_depth_preview()
            boxed = set(self._preview_views()) if cube is not None else set()
        # the default law over nothing is not a thing to draw
        if model is not None and model.extent_in_use() is None:
            cube = None
        drawn = set(self._shown_views()) | boxed
        targets = set(self.drawings) | drawn
        if view_id is not None:
            targets = {str(view_id)} & targets
        for target in targets:
            try:
                if target not in drawn or cube is None or not columns or self._earth_code(target) == 0:
                    self._hide(target)
                    continue
                domain = self._hook("view_domain_of", "depth", target)
                self._draw(target, cube, key, domain, columns, active, target in boxed)
            except Exception as exc:
                print(f"[fespp] time-depth columns ({target}): not drawn ({exc!r})", flush=True)
        self.scheduler.flush()

    def _hide(self, view_id):
        """What is drawn in `view_id` hidden, its bar with it."""
        drawing = self.drawings.get(view_id)
        if drawing is None or drawing["drawn"] is None:
            return
        for _source, representation in drawing["srcs"].values():
            representation.Visibility = 0
        for _text, representation in drawing["labels"].values():
            representation.Visibility = 0
        drawing["drawn"] = None
        self._preview_bar(view_id)
        self.scheduler.mark_dirty(view_id)

    def _draw(self, view_id, cube, key, domain, columns, active, box=False):
        """The `columns` of `cube` in `view_id`, in `domain`, `active` among them
        haloed — the box of the model too when `box` (one not generated yet):
        drawn again only when one of them, the vertical scale or the Earth
        has moved."""
        pv_view = self._pv_view(view_id)
        if pv_view is None:
            return
        drawing = self.drawings.setdefault(view_id, {"srcs": {}, "labels": {}, "drawn": None})
        z_scale = z_scale_of(self.state, view_id)
        epsg = self._earth_code(view_id)
        stamp = (key, domain, active, tuple(name for name, *_rest in columns), z_scale, epsg, box)
        if drawing["drawn"] == stamp:
            return
        pins = cube.pins(domain, columns, active)
        pins["box"] = cube.shell(domain) if box else None
        if epsg:
            _on_earth(pins, epsg, z_scale)
        drawn_z = 1.0 if epsg else z_scale
        self._draw_parts(drawing, view_id, pv_view, cube, pins, drawn_z)
        _labels(drawing, view_id, pv_view, pins["labels"], drawn_z)
        drawing["drawn"] = stamp
        summary = cube.summary()
        drawing["bar_title"] = BAR_TITLE + (f" — constant {numfmt.fmt(summary['vmin'])}"
                                            if summary["vmax"] <= summary["vmin"] else "")
        self.scheduler.mark_dirty(view_id)
        if box and not epsg:
            # the model alone in its view: nothing else frames it
            if view_id not in per_view_state.FRAMED and camera.reset_camera_centered(pv_view):
                per_view_state.FRAMED.add(view_id)

    def _draw_parts(self, drawing, view_id, pv_view, cube, pins, drawn_z):
        """The box, the lines, the points and the halo of `pins`, each fed to
        its source and dressed; a part with no point hidden."""
        for part, data, dress in (("box", pins["box"], self._dress_box),
                                  ("lines", pins["lines"], self._dress_lines),
                                  ("points", pins["points"], _dress_points),
                                  ("halo", pins["halo"], _dress_halo)):
            if data is None or data.GetNumberOfPoints() == 0:
                made = drawing["srcs"].get(part)
                if made is not None:
                    made[1].Visibility = 0
                continue
            representation = _source(drawing, part, view_id, pv_view, data)
            if representation is not None:
                dress(representation, cube, view_id)
                representation.Scale = [1.0, 1.0, drawn_z]
                representation.Visibility = 1

    def _dress_lines(self, representation, cube, view_id):
        """The lines coloured by their interval velocity: on the view's table,
        on the model's own while the view paints none."""
        representation.Representation = "Surface"
        representation.ColorArrayName = ["CELLS", ARRAY]
        own = self._lut(cube)
        if view_id in self.drawings:
            self.drawings[view_id]["cube_lut"] = own
        representation.LookupTable = self._view_lut(view_id) or own
        representation.RenderLinesAsTubes = 1
        representation.LineWidth = 7.0
        representation.Opacity = 1.0

    def _dress_box(self, representation, cube, view_id):
        """The box of a model not generated yet, coloured by its velocity."""
        representation.Representation = "Surface"
        representation.ColorArrayName = ["CELLS", ARRAY]
        representation.LookupTable = self._view_lut(view_id) or self._lut(cube)
        representation.Opacity = 1.0

    def _forget_view(self, vid):
        """A closed view's columns, labels and first presets released.
        (`vid`: the event's keyword, app/core/lifecycle.)"""
        self.presets_given.difference_update({key for key in self.presets_given if key[0] == str(vid)})
        drawing = self.drawings.pop(str(vid), None)
        if drawing is None:
            return
        for pair in list(drawing["srcs"].values()) + list(drawing["labels"].values()):
            _release(vid, pair)

    def _loaded_moved(self, **_changes):
        """A grid ticked or unticked: the columns drawn again where the model is shown."""
        self.refresh()

    # ---- the cursor ------------------------------------------------------------------

    def _probe_targets(self, view_id):
        """The columns drawn in `view_id`, met by the cursor's ray: their
        segments, cones and points."""
        drawing = self.drawings.get(str(view_id))
        if drawing is None or drawing["drawn"] is None:
            return []
        out = []
        for part in ("lines", "points"):
            made = drawing["srcs"].get(part)
            dataset = made[0].GetClientSideObject().GetOutputDataObject(0) if made is not None else None
            if dataset is not None and dataset.GetNumberOfPoints():
                out.append((dataset, PROBE))
        return out

    def _grid_line(self, point, path):
        """On the Velocity model's grid: the depth it gives at `point`, in a
        time view; "" off the grid."""
        rows = tuple(self._hook("time_depth_tree_active_rows", ()))
        cube = self._hook("time_depth_cube", None)
        if cube is None or not node_facts.is_under(path or "", rows):
            return ""
        depth = float(cube.to_depth([point[0]], [point[1]], [-float(point[2])])[0])
        return f"depth {numfmt.fmt_fixed(depth, 1)} m on the velocity model"

    def _column_line(self, point, in_time):
        """On a column: its name, the depth and the two-way time at `point`,
        the interval velocity there (the last interval carried on below)."""
        columns = self._hook("time_depth_columns", [])
        if not columns:
            return ""
        name, _easting, _northing, law = min(
            columns, key=lambda column: (column[1] - point[0]) ** 2 + (column[2] - point[1]) ** 2)
        vertical = -float(point[2])
        depth, twt = (law.to_depth(vertical), vertical) if in_time else (vertical, law.to_time(vertical))
        velocities = law.velocities()
        interval = min(sum(1 for _depth, time in law.rows()[1:-1] if time <= twt), len(velocities) - 1)
        return (f"{name}   depth {numfmt.fmt_fixed(depth, 1)} m   TWT {numfmt.fmt_fixed(twt, 1)} ms"
                f"   interval {numfmt.fmt_int(velocities[interval])} m/s")

    def _probe_line(self, view_id, point, hit):
        """What the cursor reads on a column; on the Velocity model's grid,
        in a time view, the depth."""
        hit = hit or {}
        in_time = self._hook("view_domain_of", "depth", view_id) == "time"
        if hit.get("title") == PROBE:
            return self._column_line(point, in_time)
        return self._grid_line(point, hit.get("path")) if in_time else ""


def _colors_of(lut):
    """{lo, hi, stops, log} of a continuous table, sampled as the
    Legends' swatches are."""
    points = list(lut.RGBPoints or [])
    if len(points) < 8:
        return {}
    low, high = float(points[0]), float(points[-4])
    log = bool(int(getattr(lut, "UseLogScale", 0) or 0))
    function = lut.GetClientSideObject()
    stops = []
    for position in legends.sample_positions(low, high, legends.SWATCH_STOPS, log):
        rgb = [0.0, 0.0, 0.0]
        function.GetColor(position, rgb)
        stops.append("#%02x%02x%02x" % tuple(int(round(255 * max(0.0, min(1.0, channel)))) for channel in rgb))
    return {"lo": low, "hi": high, "stops": stops, "log": log}


def _viridis(lut):
    """`lut` on Viridis, its range kept: the preset's name, "" when this
    ParaView has none."""
    for name in PRESETS:
        try:
            if lut.ApplyPreset(name, True):
                return name
        except Exception as exc:
            print(f"[fespp] time-depth columns: no preset {name!r} ({exc})", flush=True)
    return ""


def _feed(source, data):
    """New geometry to the producer — the three calls, as the Globe's
    marks: the client-side swap alone leaves the ServerManager layer
    with the old bounds."""
    source.GetClientSideObject().SetOutput(data)
    source.MarkModified(source)
    source.UpdatePipeline()


def _source(drawing, part, view_id, pv_view, data):
    """The representation of the source `part` of the view, made on first
    use, fed `data`; None when the view gives it none (said)."""
    made = drawing["srcs"].get(part)
    if made is not None:
        _feed(made[0], data)
        return made[1]
    source = pvsimple.TrivialProducer(registrationName=f"fesppTimeDepthPins_{part}_{view_id}")
    _feed(source, data)
    representation = leaf_rep.show_composite(source, pv_view)
    if representation is None:
        print(f"[fespp] time-depth columns ({view_id}): no representation for {part}", flush=True)
        return None
    representation.Pickable = 0
    drawing["srcs"][part] = (source, representation)
    return representation


def _plain(representation, style, colour, ambient):
    """`representation` drawn as `style` in one `colour`, lit by `ambient`."""
    representation.Representation = style
    representation.ColorArrayName = ["POINTS", ""]
    representation.DiffuseColor = list(colour)
    representation.AmbientColor = list(colour)
    representation.Ambient = ambient


def _dress_points(representation, _cube, _view_id):
    """A white sphere at every point of the columns."""
    _plain(representation, "Points", WHITE, 0.3)
    representation.RenderPointsAsSpheres = 1
    representation.PointSize = 13.0


def _dress_halo(representation, _cube, _view_id):
    """The active column, in green, see-through around its line."""
    _plain(representation, "Surface", F2I_GREEN, 0.5)
    representation.RenderLinesAsTubes = 1
    representation.LineWidth = 18.0
    representation.Opacity = 0.35


def _on_earth(pins, epsg, z_scale):
    """The columns round the Earth as the Globe draws the rest: in ECEF,
    the vertical scale inside it."""
    from vtkmodules.util import numpy_support
    for part in ("lines", "points", "halo", "box"):
        data = pins.get(part)
        if data is not None:
            xyz = numpy_support.vtk_to_numpy(data.GetPoints().GetData())
            data.GetPoints().SetData(numpy_support.numpy_to_vtk(geo.project_points(xyz, epsg, z_scale), deep=True))
    pins["labels"] = [(name, *geo.project_points([(anchor_x, anchor_y, anchor_z)], epsg, z_scale)[0])
                      for name, anchor_x, anchor_y, anchor_z in pins["labels"]]


def _labels(drawing, view_id, pv_view, labels, z_scale):
    """One billboard per column at its zero (the Globe marks' pattern); those
    of the columns gone released."""
    keep = set()
    for name, anchor_x, anchor_y, anchor_z in labels:
        keep.add(name)
        made = drawing["labels"].get(name)
        if made is None:
            made = drawing["labels"][name] = _label(name, pv_view)
        made[1].BillboardPosition = [float(anchor_x), float(anchor_y), float(anchor_z) * z_scale]
        made[1].Visibility = 1
    for name in [name for name in drawing["labels"] if name not in keep]:
        _release(view_id, drawing["labels"].pop(name))


def _label(name, pv_view):
    """(text, representation) of the billboard `name` in the view."""
    text = pvsimple.Text(Text=name)
    representation = leaf_rep.show_composite(text, pv_view)
    representation.TextPropMode = "Billboard 3D Text"
    representation.Justification = "Left"
    representation.DisplayOffset = [12, 8]
    representation.Color = list(WHITE)
    representation.Bold = 1
    representation.FontSize = 14
    return text, representation


def _release(view_id, pair):
    """The proxies of `pair` deleted, the last made first."""
    for proxy in reversed(pair):
        try:
            pvsimple.Delete(proxy)
        except Exception as exc:
            print(f"[fespp] time-depth columns ({view_id}): not released ({exc})", flush=True)
