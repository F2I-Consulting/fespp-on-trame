"""The crosshair of a 3D view's mouse: what the pointer is on, read with a
camera ray met with cell locators, never with a hardware selection.

One cell locator per dataset the crosshair may hit, keyed by the dataset's
address: (mtime, locator). Built once, reused for every sample, dropped when
the dataset changes under it."""
import time

from paraview import simple as pvsimple

from fesviz.engine.blockscope import assembly_index
from fesviz.engine.state_defaults import z_scale_of
from fesviz.engine.utils import numfmt
from fesviz.units.base import Unit


class Cursor(Unit):
    """The server side of the readout of a 3D view's mouse (the line under
    the view the title bar's mouse fills, app/views/render_panel; each
    sample read by the per-view wiring, units/view_wiring) and of the point
    under a pixel the view's right-click asks for.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the app's events, the selection of the 3D views
    and the multi-view. The rest is named:

    - `cell_ijk(dataset, cell)`: the I J K of a cell of an IJK grid, None for another dataset (units/picking);
    - `cell_value_text(view_id, selector, dataset, cells, path, near)`: the colouring property's value there (units/picking);
    - `display_title(path, fallback)`: the name a node is shown by (app/features/node_helpers);
    - `display_xy(sample, pv_view)`: the display pixel of a pointer's sample (app/features/selection_state);
    - `globe_scene(view_id)`: the Globe scene of a view, None for a plain 3D view (units/globe, made after this unit);
    - `rep_path_of(path)`: the representation a node draws in (app/features/node_helpers);
    - `wellbore_title(path)`: the name of the wellbore a node belongs to, "" for none (units/picking).
    """

    # the view's right-click asks what is under the pointer
    controllers = ("cursor_hit",)
    events = (("new_data", "_new_data_locators"),)

    def __init__(self, core, *, cell_ijk, cell_value_text, display_title, display_xy, globe_scene, rep_path_of,
                 wellbore_title):
        self.extracts = core.selection.extracts
        self.cell_ijk = cell_ijk
        self.cell_value_text = cell_value_text
        self.display_title = display_title
        self.display_xy = display_xy
        self.globe_scene = globe_scene
        self.rep_path_of = rep_path_of
        self.wellbore_title = wellbore_title
        core.ctx.cursor_locators = {}
        super().__init__(core)

    def _new_data_locators(self):
        """A locator holds its dataset: kept past a new assembly, it would
        keep the last file's grids alive (02-carte M6)."""
        self.ctx.cursor_locators.clear()

    def locator_for(self, dataset, what):
        """The cached vtkStaticCellLocator of `dataset`, built on first use.

        Built once per dataset and kept: the build takes a fraction of a
        second on a grid of about a million cells, then a query costs
        microseconds, orders of magnitude below a hardware-selection
        render. The build is logged, once, so a first hover that hesitates
        is explained."""
        if dataset is None or dataset.GetNumberOfCells() == 0:
            return None
        key = dataset.GetAddressAsString("vtkDataObject")
        mtime = dataset.GetMTime()
        held = self.ctx.cursor_locators.get(key)
        if held is not None and held[0] == mtime:
            return held[1]
        started = time.perf_counter()
        locator = _fresh_locator(dataset)
        self.ctx.cursor_locators[key] = (mtime, locator)
        print(f"[fespp] cursor: cell locator built for {what}"
              f" ({dataset.GetNumberOfCells()} cells) in"
              f" {(time.perf_counter() - started) * 1000:.0f} ms", flush=True)
        return locator

    # ---- what the view draws ---------------------------------------------------------

    def _loaded_rep_path(self, selector):
        """The loaded rep path whose selector is `selector`, or ""."""
        for path in (self.state.ui_loaded_rep_paths or []):
            if path == selector:
                return path
        return ""

    def _shown_datasets(self, view_id, pv_view, scene):
        """[(dataset, block title, selector, rep path)] for everything this
        view draws.

        The composite's visible blocks, and for an isolated block the
        proxies its isolate has visible right now (crops, volumes, threshold
        tips) and its visible selection extracts, so the crosshair reports
        what is on screen and not a cell a threshold has hidden. The rep
        path is "" for a block that is no loaded rep (a log channel, its own
        block). A dataset several shown rows hold (a wellbore, its folder,
        the log itself) is listed once, under the deepest: the row that says
        what it is."""
        rows = []
        if scene is None:
            return rows
        isolated = set(getattr(scene, "isolated", ()) or ())
        for selector in sorted(scene.shown_selectors()):
            path = self._loaded_rep_path(selector)
            short = selector.rsplit("/", 1)[-1]
            title = self.display_title(self.rep_path_of(path) or path or selector, short)
            if selector in isolated:
                rows += self._isolated_datasets(view_id, pv_view, selector, title, path)
                continue
            for dataset, _flat in self.ctx.assembly_index.datasets(selector):
                rows.append((dataset, title, selector, path))
        return _deepest(rows)

    def _isolated_datasets(self, view_id, pv_view, selector, title, path):
        """The rows of an isolated block: what its isolate shows, its
        visible selection extracts and what a feature draws in its place."""
        rows = []
        for (isolate_view, isolate_path), isolate in list((getattr(self.ctx, "grid_isolates", None) or {}).items()):
            if isolate_view != view_id or isolate_path != selector:
                continue
            for proxy in isolate.colourable_sources():
                try:
                    display = pvsimple.GetRepresentation(proxy=proxy, view=pv_view)
                    if not int(getattr(display, "Visibility", 0) or 0):
                        continue
                    for dataset in _leaf_datasets(proxy.GetClientSideObject().GetOutputDataObject(0)):
                        rows.append((dataset, title, selector, path))
                except Exception as exc:
                    print(f"[fespp] cursor: isolate display unreadable ({view_id}):", exc, flush=True)
        # a visible selection extract drawn in the grid's place: the
        # crosshair reads its cells, not the grid hidden behind (D12)
        for extract in list(self.extracts.get(view_id) or []):
            if not extract.get("visible") or extract.get("selector") != selector:
                continue
            try:
                # named by its own name, not its grid's (the PO, 21/10)
                for dataset in _leaf_datasets(extract["ex"].GetClientSideObject().GetOutputDataObject(0)):
                    rows.append((dataset, extract.get("title") or title, selector, path))
            except Exception as exc:
                print(f"[fespp] cursor: extract unreadable ({view_id}):", exc, flush=True)
        # what a feature draws in the block's place (`ctx.block_stand_ins`:
        # [(view, selector) -> [dataset]]) is met and worded as the block itself
        for stand_in in getattr(self.ctx, "block_stand_ins", None) or ():
            for dataset in stand_in(view_id, selector):
                rows.append((dataset, title, selector, path))
        return rows

    # ---- the point under a pixel -----------------------------------------------------

    def cursor_hit(self, view_id, x, y):
        """The DATA-space point under display pixel (x, y) and the block it
        is on, as ((px, py, pz), title), or (None, "") over nothing."""
        hit = self._cursor_target(view_id, x, y)
        return (hit["point"], hit["title"]) if hit else (None, "")

    def _cursor_target(self, view_id, x, y):
        """What is under display pixel (x, y): {point (DATA space), title,
        ds, cell, sel, path} of the nearest drawn block, or None.

        A camera ray met with cell locators, never a hardware selection.
        `ConvertDisplayToPointOnSurface` reads as a ray cast but runs a
        selection render, far too slow to run on every pointer move: the
        single-threaded server falls behind the client's samples and
        delivers no frame while it tries, so the crosshair stutters. The ray
        costs microseconds and touches no render.

        Data space, not world: the composite draws with Scale = [1, 1, zs],
        so the world ray is brought back by dividing its Z, and the hit is
        the data's own elevation with nothing left to divide."""
        from fesviz.app.views import camera as _camera
        multi_view = self.multi_view()
        pv_view = multi_view.get_pv_view(view_id) if multi_view is not None else None
        if pv_view is None:
            return None
        ray = _camera.view_ray(pv_view, x, y)
        if not ray:
            return None
        z_scale = z_scale_of(self.state, view_id)
        start, end = _data_segment(ray, z_scale)
        # the ray one pixel to the right: how wide a pixel is, at any depth,
        # for what has no width of its own (`_nearest`)
        pixel = _pixel_width(ray, _camera.view_ray(pv_view, x + 1, y), z_scale)
        scene = (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)
        targets = list(self._shown_datasets(view_id, pv_view, scene))
        # what a feature draws on its own (the time-depth model's columns,
        # units/time_depth_pins): its geometry meets the ray too, and its own
        # line says what it is (`ctx.cursor_probes`: [(targets(vid) ->
        # [(dataset, title)], line(vid, point, hit) -> text)])
        for probe_targets, _line in getattr(self.ctx, "cursor_probes", None) or ():
            targets += [(dataset, title, None, None) for dataset, title in probe_targets(view_id)]
        (block_at, block), (feature_at, feature) = self._nearest(targets, start, end, pixel, z_scale)
        # a feature's line behind a see-through block (the model's columns
        # inside its velocity model at a lowered opacity) is what the reader looks at
        if feature is not None and (block is None or feature_at <= block_at or _see_through(scene, block.get("sel"))):
            return feature
        return block

    def _nearest(self, targets, start, end, pixel, z_scale):
        """([distance along the ray, hit] on the blocks, the same on the
        features' own geometry), the segment `start`-`end` met with each
        target; [None, None] where nothing is met."""
        from vtkmodules.vtkCommonCore import reference
        from fesviz.engine import ray_pick
        along, sub_id, cell_id = reference(0.0), reference(0), reference(0)
        crossing, parametric = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        direction = [end[axis] - start[axis] for axis in range(3)]
        nearest = {"block": [None, None], "feature": [None, None]}
        for dataset, title, selector, path in targets:
            slot = nearest["block" if selector is not None else "feature"]
            # a feature's own geometry is made anew at each edit: located
            # afresh (a few thousand cells), never kept in the cache
            locator = self.locator_for(dataset, title) if selector is not None else _fresh_locator(dataset)
            if locator is None:
                continue
            if locator.IntersectWithLine(start, end, 1e-4, along, crossing, parametric, sub_id, cell_id):
                distance = float(along.get())
                if slot[0] is None or distance < slot[0]:
                    slot[:] = [distance, {"point": list(crossing), "title": title, "ds": dataset,
                                          "cell": int(cell_id.get()), "sel": selector, "path": path}]
            # A trajectory has no width: it is drawn as lines, and a ray from
            # a pixel never meets a line within the locator's tolerance
            # (0.1 mm). Lines and points are met within PICK_PX pixels of
            # the pointer, measured at their own depth and as drawn, the Z
            # exaggeration in (engine/ray_pick).
            if pixel is not None:
                hit = ray_pick.near_lines(dataset, start, direction, pixel, scale=(1.0, 1.0, z_scale))
                if hit is not None and (slot[0] is None or hit[0] < slot[0]):
                    slot[:] = [hit[0], {"point": hit[1], "title": title, "ds": dataset,
                                        "cell": hit[2], "sel": selector, "path": path}]
        return nearest["block"], nearest["feature"]

    # ---- the readout -----------------------------------------------------------------

    def cursor_pos(self, view_id, sample):
        """Crosshair mode: world position of the surface under the cursor,
        named with the axis names the FILE gives them, the vertical as the
        ELEVATION it is in VTK, and the block the pointer is on."""
        multi_view = self.multi_view()
        pv_view = multi_view.get_pv_view(view_id) if multi_view is not None else None
        if pv_view is None or not sample:
            return ""
        try:
            x, y = self.display_xy(sample, pv_view)
            if self.globe_scene(view_id) is not None:
                return _ground_readout(pv_view, x, y)
            return self._data_readout(view_id, x, y)
        except Exception as exc:
            print(f"[fespp] cursor position ({view_id}):", exc, flush=True)
            return ""

    def _data_readout(self, view_id, x, y):
        """The readout of a plain 3D view: a camera ray met with the drawn
        blocks' cell locators (`_cursor_target`), the point on the data and
        the block in one query of a few microseconds. The point comes back
        in data space: the Z exaggeration is undone on the ray, so the
        elevation is the data's own and is not divided again."""
        hit = self._cursor_target(view_id, x, y)
        if hit is None:
            return ""       # the pointer is over nothing
        point = hit["point"]
        where = self._where(view_id, point)
        # what a feature reads at that point, told what was hit (a column
        # of the time-depth model: its name, its depth and time there)
        extra = [line(view_id, point, hit) for _targets, line in getattr(self.ctx, "cursor_probes", None) or ()]
        return "\n".join(text for text in (where, self._what_is_hit(view_id, hit), *extra) if text)

    def _where(self, view_id, point):
        """The first line of the readout: the point's ordinates.

        They carry the names the FILE gives them (RESQML's
        ProjectedAxisOrder), the EPSG registry's second, X/Y last. The
        vertical is an ELEVATION whatever the file calls it: VTK has no
        other, so a depth was negated on the way in, and a bare "Z" would
        leave the reader to guess which way it grows. In a view switched to
        time (units/view_domain) the vertical is the time of the time CRS,
        read the way the file counts it (downwards: the plugin negated it on
        the way in)."""
        from fesviz.engine import geo
        crs = self.ctx.view_crs(view_id)
        east_name, north_name, _source = geo.axis_names_of(crs)
        if crs and crs.get("time"):
            time_value = -point[2] if crs.get("depth") else point[2]
            unit = (crs.get("time_unit") or "").strip()
            vertical = f"time {numfmt.fmt_fixed(time_value, 2)}" + (f" {unit}" if unit else "")
        else:
            vertical = f"elevation {numfmt.fmt_fixed(point[2], 2)}"
        return (f"{east_name} {numfmt.fmt_fixed(point[0], 2)}   "
                f"{north_name} {numfmt.fmt_fixed(point[1], 2)}   {vertical}")

    def _what_is_hit(self, view_id, hit):
        """The second and third lines of the readout: what the pointer is on
        and what the property colouring it says there, with its unit.

        What it is on: the block; the wellbore of a trajectory, a log or a
        marker (a block title such as "Drilled trajectory" alone does not
        say which well); the cell and its I J K on a grid."""
        if hit.get("sel") is None:
            return ""       # a feature's own geometry: its probe line says it
        node_path = hit.get("path") or hit.get("sel") or ""
        what = hit.get("title") or ""
        well = self.wellbore_title(node_path)
        if well:
            what = f"wellbore {well}" + (f"  ·  {what}" if what and what != well else "")
        dataset, cell = hit.get("ds"), hit.get("cell")
        ijk = self.cell_ijk(dataset, cell) if (dataset is not None and cell is not None) else None
        if ijk:
            what += f"   cell I {ijk[0]} J {ijk[1]} K {ijk[2]}"
        value = ""
        try:
            value = self.cell_value_text(view_id, hit.get("sel") or node_path, dataset,
                                         [cell] if cell is not None else [],
                                         path=hit.get("path") or "", near=hit.get("point"))
        except Exception as exc:
            print(f"[fespp] cursor value ({view_id}):", exc, flush=True)
        return "\n".join(text for text in (what, value) if text)


def _fresh_locator(dataset):
    """A vtkStaticCellLocator of `dataset`, built now and kept by no one."""
    from vtkmodules.vtkCommonDataModel import vtkStaticCellLocator
    if dataset is None or dataset.GetNumberOfCells() == 0:
        return None
    locator = vtkStaticCellLocator()
    locator.SetDataSet(dataset)
    locator.BuildLocator()
    return locator


def _leaf_datasets(data_object):
    """Every leaf dataset of `data_object` — the object itself when it is one."""
    if data_object is None:
        return
    if data_object.IsA("vtkCompositeDataSet"):
        for _flat, dataset in assembly_index.leaves(data_object):
            yield dataset
    elif data_object.IsA("vtkDataSet"):
        yield data_object


def _deepest(rows):
    """`rows` with each dataset once, under the row of the deepest selector."""
    deepest = {}
    for row in rows:
        held = deepest.get(id(row[0]))
        if held is None or len(row[2]) > len(held[2]):
            deepest[id(row[0])] = row
    return list(deepest.values())


def _see_through(scene, selector):
    """The block `selector` is drawn below full opacity in the scene."""
    entry = scene.block_state.get(selector) if scene is not None and selector else None
    opacity = entry.drawn_opacity() if entry is not None else None
    return opacity is not None and float(opacity) < 0.999


def _data_segment(ray, z_scale):
    """The camera ray `ray` (near point, direction; world space) as two
    points of data space: its Z divided by the view's exaggeration."""
    near, direction = ray
    start = [near[0], near[1], near[2] / z_scale]
    end = [near[0] + direction[0], near[1] + direction[1], (near[2] + direction[2]) / z_scale]
    return start, end


def _pixel_width(ray, ray_right, z_scale):
    """How wide a pixel is: the ray one pixel to the right `ray_right` less
    `ray` (their near points, their directions), in data space; None
    without that ray."""
    if not ray_right:
        return None
    (near, direction), (near_right, direction_right) = ray, ray_right
    return ([near_right[0] - near[0], near_right[1] - near[1], (near_right[2] - near[2]) / z_scale],
            [direction_right[0] - direction[0], direction_right[1] - direction[1],
             (direction_right[2] - direction[2]) / z_scale])


def _ground_readout(pv_view, x, y):
    """The readout of a Globe view: the point on the WGS84 ellipsoid under
    display pixel (x, y), "" off the limb.

    On the Earth, a ray and a closed form, never a pick.
    `ConvertDisplayToPointOnSurface` reads as a ray cast, but in ParaView it
    runs a hardware surface selection, and on a Globe scene that call never
    returns (on the GPU and in software alike): the crosshair would freeze
    the whole session, with no readout, no frames, no state. The depth
    buffer is no way out either: at these ranges it reads back crushed
    against the far plane, and outside a render it is not even the current
    frame.

    So the pixel is unprojected into a world ray from the camera alone, and
    met with the WGS84 ellipsoid in closed form. It cannot hang and it costs
    a square root. What it answers is the point on the ground under the
    pointer, not the point on the data drawn above or below it, and it says
    so rather than print a height it did not measure."""
    from fesviz.app.views import camera as _camera
    from fesviz.engine import geo
    ray = _camera.view_ray(pv_view, x, y)
    point = geo.ellipsoid_hit(*ray) if ray else None
    if point is None:      # off the limb: the pointer is on no Earth
        return ""
    lon, lat, _height = geo.geodetic_of(*point)
    return (f"lat {numfmt.fmt_fixed(lat, 5)}°   lon {numfmt.fmt_fixed(lon, 5)}°"
            f"   on the WGS84 ellipsoid (ground, not the data)")
