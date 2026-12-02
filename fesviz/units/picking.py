"""Picking in a 3D view (`view_pick`): the cells under a click or a
rectangle — rays on the drawn leaves, a surface fallback, the picked ids
traced back to the source grid (through an extract when the pick hit
one) — and the readout of a picked cell: its IJK, nodes, values, the
title of the well it belongs to.

The rest of the application reads the views through this unit: the
cursor's readout (`cell_ijk`, `cell_value_text`, `wellbore_title`), the
right-click and the double-click, which name what the hand would select
(`nothing_under`, `surface_fallback`, `ids_to_source`), the selection
extracts and the Values view (`extract_cells`)."""
import math
import sys
import time

import numpy as np
from paraview import servermanager
from paraview import simple as pvsimple

from fesviz.app.scene import selection_sources
from fesviz.engine import log_track
from fesviz.engine import property_values
from fesviz.engine import ray_pick
from fesviz.engine.blockscope import assembly_index
from fesviz.engine.node_kinds import is_ijk_grid
from fesviz.engine.utils import numfmt
from fesviz.units.base import Unit

# rays cast at most for one rectangle
RAYS_MAX = 10000

# picked cells located one by one at most
LOCATE_CAP = 200000

# the source's cell ids, as ExtractSelection and the scene's cut name them
ORIGINAL_IDS = "vtkOriginalCellIds"


class Picking(Unit):
    """The server side of the pick in a 3D view: the hand and the frustum
    tools of its toolbar call `view_pick`; the pick line under the view
    (`ui_pick_info__<vid>`, app/views/view_panel) and the Navigation card's
    "a pick to centre on" (`ui_nav_has_pick__<vid>`, app/views/tools_config)
    say what it took.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the active source, the render
    scheduler, the active nodes, the selection of the 3D views and the
    multi-view. The rest is named:

    - `unhighlight_extracts(view_id)`: the highlights of the view's selection extracts cleared (app/features/selection_state);
    - `clear_selection_of(view_id)`: the source's selection cleared when the view holds it, True if it did (app/features/selection_state);
    - `colormap_array_path(view_id, path)`: the array the Colormap card edits for a node (app/features/colormap_card);
    - `display_title(path, fallback)`: the name a node is shown by (app/features/node_helpers);
    - `drop_block_highlight()`: the tree's block highlight dropped, the pick taking the one selection channel (app/features/rep_highlight);
    - `globe_scene(view_id)`: the scene of a Globe view, None for any other view (app/features/globe);
    - `leaf_dataset(flat)`: the reader's dataset of one block, or None (app/features/selection_state);
    - `locator_for(dataset, what)`: the cached cell locator of a dataset, None for no cells (app/features/cursor);
    - `own_selection(view_id)`: the source's selection made the view's, drawn there only (app/features/selection_state);
    - `path_for_flat_index(flat)`: the assembly node a block belongs to (app/features/selection_state);
    - `collection_flats(collection, path)`: the flats a node owns in a partitioned collection (app/features/session_rows);
    - `pick_region(ev, pv_view)`: the client's press and release as a display rectangle (app/features/selection_state);
    - `publish_cell_counts(view_id)`: the highlighted cells counted per tree row, published (app/features/session_rows);
    - `refresh_values(view_id)`: the view's Values page asked again as it stands (app/features/selection_state);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `selection_ids(source)`: the [flat, proc, id, …] of a selection source (app/features/selection_state).
    """

    # the hand and the frustum tools of a 3D view
    controllers = ("view_pick",)
    # per view: what the pick line says, and whether there is a pick to centre on
    owned_keys = {"ui_pick_info__": None, "ui_nav_has_pick__": None}

    def __init__(self, core, *, unhighlight_extracts, clear_selection_of, colormap_array_path, display_title,
                 drop_block_highlight, globe_scene, leaf_dataset, locator_for, own_selection,
                 path_for_flat_index, collection_flats, pick_region, publish_cell_counts, refresh_values,
                 rep_path_of, selection_ids):
        self.active_data_source = core.active_data_source
        self.scheduler = core.scheduler
        self.activation = core.activation
        self.selection = core.selection
        self.unhighlight_extracts = unhighlight_extracts
        self.clear_selection_of = clear_selection_of
        self.colormap_array_path = colormap_array_path
        self.display_title = display_title
        self.drop_block_highlight = drop_block_highlight
        self.globe_scene = globe_scene
        self.leaf_dataset = leaf_dataset
        self.locator_for = locator_for
        self.own_selection = own_selection
        self.path_for_flat_index = path_for_flat_index
        self.collection_flats = collection_flats
        self.pick_region = pick_region
        self.publish_cell_counts = publish_cell_counts
        self.refresh_values = refresh_values
        self.rep_path_of = rep_path_of
        self.selection_ids = selection_ids
        super().__init__(core)

    # ---- the gesture -----------------------------------------------------------------

    def view_pick(self, ev, view_id, mode="surface"):
        """Hand / frustum modes: select the cells under a click or a rubber
        band — ON the visible surface (hand) or THROUGH the volume (frustum,
        hidden cells included) — keep them highlighted (selection on the
        source) and ACTIVATE the node holding most of them in this view's
        tree (Attributes / Colormap follow). Feedback text: node, cell id
        or count, value or range of the array colouring that node."""
        view_id = str(view_id)
        flag = "ui_frustum_mode__" if mode == "frustum" else "ui_pick_mode__"
        if not getattr(self.state, f"{flag}{view_id}", False) or self.globe_scene(view_id) is not None:
            return
        multi_view = self.multi_view()
        pv_view = multi_view.get_pv_view(view_id) if multi_view is not None else None
        if pv_view is None or not ev or len(ev) < 6:
            return
        try:
            region = self.pick_region(ev, pv_view)
            # every representation the gesture hits: a rectangle can span a
            # grid's extract and the wellbore the composite draws; a point
            # set is picked by its points, not as its one cell
            hits = self._with_points(pv_view, region, mode, view_id,
                                     self._hits_of(pv_view, region, mode, view_id))
            print(f"[fespp] pick view={view_id} mode={mode} region={region} hit={bool(hits)}",
                  file=sys.stderr, flush=True)
            if not hits:
                self._pick_nothing(view_id)
                return
            self._hold_pick(view_id, hits)
        except Exception as exc:
            print(f"[fespp] pick error ({view_id}): {exc!r}", file=sys.stderr, flush=True)
            return
        self._draw(view_id)

    def _hits_of(self, pv_view, region, mode, view_id):
        """[(representation, selection source, [flat, proc, cell, …])] of
        what the gesture over `region` hits: THROUGH the volume (`mode`
        "frustum") or on the surface; [] when nothing is drawn there."""
        started = time.perf_counter()
        if self.nothing_under(view_id, pv_view, region):
            # nothing drawn there: said at once, without the selection
            # render or the walk through every cell that would find it out
            print(f"[fespp] pick view={view_id}: nothing under the pointer"
                  f" ({(time.perf_counter() - started) * 1000:.0f} ms)",
                  file=sys.stderr, flush=True)
            return []
        if mode == "frustum":
            return self._frustum_pick(pv_view, region, view_id)
        hits = self._hardware_pick(pv_view, region)
        if not hits:
            # ParaView's hardware selection maps nothing back on the
            # displays an isolate draws (the slicer's crops, a
            # threshold, the NaN mask): picked through the volume,
            # then only the cells the eye SEES are kept (the PO,
            # 15/10: picking must work on thresholds, slices…)
            rep, source, ids = self.surface_fallback(pv_view, region, view_id)
            if source is not None:
                hits = [(rep, source, ids)]
        return hits

    def _hardware_pick(self, pv_view, region, field="CELL"):
        """[(representation, selection source, ids)] of ParaView's hardware
        selection ON the surface under `region`: its cells, or with `field`
        "POINT" its points; [] for none."""
        from vtkmodules.vtkCommonCore import vtkCollection
        reps, sources = vtkCollection(), vtkCollection()
        select = pv_view.SMProxy.SelectSurfacePoints if field == "POINT" else pv_view.SMProxy.SelectSurfaceCells
        if not select(region, reps, sources, False, 0, False):
            return []
        hits = []
        for index in range(min(reps.GetNumberOfItems(), sources.GetNumberOfItems())):
            source = sources.GetItemAsObject(index)
            hits.append((reps.GetItemAsObject(index), source, self.selection_ids(source)))
        return hits

    def _with_points(self, pv_view, region, mode, view_id, hits):
        """`hits` as (representation, selection, cell ids, point ids). A hit
        on a point set gives its POINTS under the gesture, not its one
        poly-vertex cell (app/scene/selection_sources; the PO, 20/10: a
        rectangle on part of a point set took all of it): the gesture is
        asked again of ParaView for points — on the surface, or through the
        volume — and each hit's point-set blocks take those, its other
        blocks keep their cells. A hit left with neither goes."""
        clouds = self._point_clouds(hits, view_id)
        if not clouds:
            return [(rep, source, ids, []) for rep, source, ids in hits]
        if mode == "frustum":
            point_hits = self._frustum_pick(pv_view, region, view_id, field="POINT", flats=clouds)
        else:
            point_hits = self._hardware_pick(pv_view, region, field="POINT")
        points_of = {}
        for rep, _source, ids in point_hits:
            points_of.setdefault(_input_of(rep).GetGlobalIDAsString(), []).extend(_only_flats(ids, clouds))
        out = []
        for rep, source, ids in hits:
            cells = _only_flats(ids, clouds, keep=False)
            points = points_of.pop(_input_of(rep).GetGlobalIDAsString(), [])
            if cells or points:
                out.append((rep, source, cells, points))
        print(f"[fespp] pick ({view_id}): {len(clouds)} point set(s) picked by their points",
              file=sys.stderr, flush=True)
        return out

    def _point_clouds(self, hits, view_id):
        """The flats of `hits` that are point sets."""
        flats = set()
        for _rep, _source, ids in hits:
            if ids:
                flats.update(np.unique(np.asarray(ids[0::3], dtype=np.int64)).tolist())
        clouds = set()
        for flat in flats:
            try:
                if selection_sources.is_point_cloud(self.leaf_dataset(flat)):
                    clouds.add(flat)
            except Exception as exc:
                print(f"[fespp] pick: block {flat} ({view_id}): {exc!r}", file=sys.stderr, flush=True)
        return clouds

    # ---- what the gesture took -------------------------------------------------------

    def _pick_nothing(self, view_id):
        """Nothing hit: this view's selection goes, another view's stays."""
        if self.clear_selection_of(view_id):
            self.drop_block_highlight()
        # the navigation card must not keep offering "centre on the
        # pick" when the pick just became nothing
        self.selection.drop(view_id)
        self.selection.drop_inputs(view_id)
        self.unhighlight_extracts(view_id)
        self.publish_cell_counts(view_id)
        self.state[f"ui_nav_has_pick__{view_id}"] = False
        self.state[f"ui_pick_info__{view_id}"] = "(no cell selected)"
        self.refresh_values(view_id)
        self._draw(view_id)

    def _hold_pick(self, view_id, hits):
        """The cells of `hits` ([(representation, selection source, cell
        ids, point ids)]) highlighted, held as the view's selection and its
        pick, the node holding most of them made active and said on the
        pick line."""
        by_flat, point_flats, origins, picked_on = self._highlight_hits(view_id, hits)
        # the selection is this view's now, drawn here only
        self.own_selection(view_id)
        by_flat = {flat: sorted(cells) for flat, cells in by_flat.items()}
        # remember it: the navigation card centres / frames on THIS
        self.selection.hold(view_id, by_flat, pick=True,
                            origin=max(origins)[1] if origins else None, points=point_flats)
        self.publish_cell_counts(view_id)
        self.state[f"ui_nav_has_pick__{view_id}"] = bool(by_flat)
        rep = hits[0][0]
        if by_flat:
            info = self._pick_readout(view_id, by_flat, point_flats, picked_on)
        else:
            # no ids to attribute: count the extracted cells
            count = _input_of(rep).GetSelectionOutput(0).GetDataInformation().GetNumberOfCells()
            info = f"{numfmt.fmt_int(count)} cells selected"
        self.state[f"ui_pick_info__{view_id}"] = info
        print(f"[fespp] pick result ({view_id}): {info or '(no id)'} —"
              f" {sum(len(cells) for cells in by_flat.values())} grid cell(s)"
              f"{' via ' + rep.GetXMLName() if rep is not None else ''}",
              file=sys.stderr, flush=True)
        # the Attributes card marks the selected rows, or keeps only them
        self.refresh_values(view_id)

    def _highlight_hits(self, view_id, hits):
        """Each hit's selection source becomes its input's selection (a
        previous one on the source or an extract goes). Returns ({flat: set
        of ids}, the flats whose ids are points, [(cells, extract id)] of
        the extracts picked on, {rep path: the name of the extract picked
        on})."""
        self.drop_block_highlight()   # the pick owns the ONE selection channel
        self.unhighlight_extracts(view_id)
        self.selection.drop_inputs(view_id)
        source = self.active_data_source.get_display_source()
        source_id = source.GetGlobalIDAsString()
        try:
            pvsimple.ClearSelection(servermanager._getPyProxy(source))
        except Exception as exc:
            print(f"[fespp] pick: clear the source's selection ({view_id}):", exc, flush=True)
        by_flat, point_flats, origins, picked_on = {}, set(), [], {}
        for rep, selection_source, ids, points in hits:
            input_proxy = _input_of(rep)
            if points:
                # cells and a point set's points: ParaView's appended
                # selection (app/scene/selection_sources)
                selection_sources.set_on(input_proxy, ids, points)
                _add_triplets(by_flat, points, point_flats)
            else:
                input_proxy.SetSelectionInput(0, selection_source, 0)
            # the view's own proxies only (an isolate's, an extract): the
            # shared source's selection has its owner (own_selection)
            if input_proxy.GetGlobalIDAsString() != source_id:
                self.selection.add_input(view_id, input_proxy)
            # picked on a selection extract: the grid's own cells, and
            # the extract remembered (its Keep / Remove then works FROM it)
            ids, extract = self.ids_to_source(view_id, rep, ids)
            if extract is not None:
                origins.append((len(ids), extract["id"]))
                picked_on[extract.get("rep_path")] = extract.get("title")
            _add_triplets(by_flat, ids)
        return by_flat, point_flats, origins, picked_on

    def _pick_readout(self, view_id, by_flat, point_flats, picked_on):
        """What the pick line says of `by_flat` ({flat: sorted ids}; the
        flats in `point_flats` hold point ids): the node holding most of
        them, made active in the view's tree, its cell and I J K or its
        count, the value there; "" when no node holds them. `picked_on`:
        {rep path: the name of the extract picked on}."""
        flat = max(by_flat, key=lambda each: len(by_flat[each]))
        cells = by_flat[flat]
        path = self.path_for_flat_index(flat)
        if not path:
            return ""
        # tree activation = the rep node (properties are children)
        rep_path = self.rep_path_of(path) or path
        self.activation.activate(view_id, rep_path)
        # picked on an extract: the extract's name (the PO, 21/10)
        title = picked_on.get(rep_path) or self.display_title(
            rep_path, rep_path.split("/_propsfolder_", 1)[0].rsplit("/", 1)[-1])
        # the readout follows the UI charter: the property by its
        # display name (title, component, unit: the colour
        # bar's own text, never the VTK array name), the cell by
        # its index and, on an IJK grid, its I J K
        try:
            dataset = self.leaf_dataset(flat)
        except Exception:
            dataset = None
        # a point set's ids are its points
        word = "point" if flat in point_flats else "cell"
        info = title + self._count_said(by_flat, cells, word, dataset)
        try:
            value = self.cell_value_text(view_id, rep_path, dataset, cells, path=path, points=word == "point")
            if value:
                info += f"  {value}"
        except Exception as exc:
            print(f"[fespp] pick value ({view_id}):", exc, flush=True)
        return info

    def _count_said(self, by_flat, cells, word, dataset):
        """What follows the node's title on the pick line: its one `word`
        ("cell" or "point") by its index and, a cell of an IJK grid, its
        I J K; else how many of `cells`, and in how many blocks when
        `by_flat` holds more than one."""
        total = sum(len(each) for each in by_flat.values())
        if total == 1:
            ijk = self.cell_ijk(dataset, cells[0]) if word == "cell" else None
            return f"  {word} #{cells[0]}" + (f"  I {ijk[0]} J {ijk[1]} K {ijk[2]}" if ijk else "")
        blocks = f"  ({total} in {len(by_flat)} blocks)" if len(by_flat) > 1 else ""
        return f"  {len(cells)} {word}s" + blocks

    def _draw(self, view_id):
        """One frame of the view, drawn now."""
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    # ---- through the volume ----------------------------------------------------------

    def _frustum_pick(self, pv_view, region, view_id="", field="CELL", flats=None):
        """[(representation, selection source, [flat, proc, cell, ...]), ...]
        of a pick THROUGH the volume: every representation it hits, [] for
        none; `field` "POINT" asks for the points instead (a point set's),
        `flats` keeps only those blocks' ids.

        Not ParaView's SelectFrustumCells: it builds the frustum in WORLD
        coordinates and tests it against each representation's DATA bounds,
        and the vertical exaggeration (the displays' Scale) sets the two
        apart — under Z x5 a grid lying far from the origin was never hit,
        "(no cell selected)" (the PO, 15/10). The frustum is built here in
        each representation's DATA coordinates (the world's divided by its
        Scale, less its Position), and every visible pickable
        representation is asked for the cells it holds; EACH that holds
        some is a hit — a grid's extract and the wellbore the composite
        still draws are picked together (the PO, 16/10: after a Keep on the
        grid, the volume selection could not reach the wellbore any more,
        the extract holding more cells won alone)."""
        from paraview.modules.vtkRemotingViews import vtkSMSelectionHelper
        from vtkmodules.vtkCommonDataModel import vtkSelectionNode
        world = _frustum_corners(pv_view.GetRenderer(), region)
        # the composite's cells count only in the blocks this view draws
        source_id, allowed, crop_tips = self._drawn_blocks(view_id, "frustum")
        sources = {}    # (scale, position) -> the frustum source in those data coordinates
        done = set()    # inputs already asked, under one transform
        hits = []
        for rep, input_proxy in _pickable_reps(pv_view):
            scale, position = (tuple(vector) for vector in _placement(rep, "frustum"))
            key = (input_proxy.GetGlobalIDAsString(), scale, position)
            if key in done:
                continue
            done.add(key)
            frustum = _frustum_source(sources, world, scale, position, field)
            converted = vtkSMSelectionHelper.ConvertSelectionSource(
                vtkSelectionNode.INDICES, frustum.SMProxy, input_proxy, 0)
            ids = self.selection_ids(converted) if converted is not None else []
            if flats is not None:
                ids = _only_flats(ids, flats)
            selection_proxy = frustum.SMProxy
            if source_id is not None and _from_source(input_proxy, source_id, crop_tips):
                ids, selection_proxy = _drawn_only(ids, allowed, field, selection_proxy)
            if ids and selection_proxy is not None:
                hits.append((rep, selection_proxy, ids))
        return hits

    # ---- what the view draws ---------------------------------------------------------

    def _drawn_leaves(self, pv_view, view_id):
        """[{rep, composite, scale, pos, leaves: [(flat, dataset)]}] of every
        display this view draws and lets a pick land on — of the shared
        source only the blocks the view draws (`_visible_flats`). Scale and
        Position are the display's, to bring a world ray back to the
        data."""
        source_id, allowed, crop_tips = self._drawn_blocks(view_id, "surface pick")
        out = []
        for rep, input_proxy in _pickable_reps(pv_view):
            data = _output_of(input_proxy, f"surface pick: display data ({view_id})")
            if data is None:
                continue
            composite = data.IsA("vtkCompositeDataSet")
            leaves = []
            if composite:
                # a cut scene keeps the source's blocks, the hidden ones too
                # (engine/blockscope/scene_crop)
                is_source = _from_source(input_proxy, source_id, crop_tips)
                # the source's hidden blocks are not seen
                leaves = [(flat, dataset) for flat, dataset in assembly_index.leaves(data)
                          if (not is_source or flat in allowed)
                          and dataset.IsA("vtkDataSet") and dataset.GetNumberOfCells()]
            elif data.IsA("vtkDataSet") and data.GetNumberOfCells():
                leaves.append((None, data))
            if not leaves:
                continue
            scale, position = _placement(rep, "surface pick")
            out.append({"rep": rep, "composite": composite, "scale": scale, "pos": position, "leaves": leaves})
        return out

    def _drawn_blocks(self, view_id, what):
        """(the shared source's global id, the flats of it the view draws,
        the global ids of the view's cut scene); (None, ∅, ∅) when they
        cannot be read, said (`what`: the gesture)."""
        try:
            source_id = self.active_data_source.get_display_source().GetGlobalIDAsString()
            return source_id, self._visible_flats(view_id), self._crop_tips(view_id)
        except Exception as exc:
            print(f"[fespp] {what}: visible blocks ({view_id}):", exc, flush=True)
            return None, set(), set()

    def _scene_of(self, view_id):
        """The BlockScope scene of the view, or None."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    def _visible_flats(self, view_id):
        """The source's flat indices of the blocks this view DRAWS from the
        composite: visible, and not given up to an isolate or an extract."""
        scene = self._scene_of(view_id)
        if scene is None:
            return set()
        out = set()
        for selector in scene.shown_selectors() - set(scene.isolated):
            out.update(self.ctx.assembly_index.flat_indices(selector))
        return out

    def _crop_tips(self, view_id):
        """The global ids of what a cut scene draws in the view (the Geometry
        slicer on the scene, engine/blockscope/scene_crop): the source's
        blocks, cut — a pick there is a pick on the source."""
        scene = self._scene_of(view_id)
        try:
            return scene.crop_tip_ids() if scene is not None else set()
        except Exception as exc:
            print(f"[fespp] pick: the scene's cut ({view_id}):", exc, flush=True)
            return set()

    # ---- nothing there -----------------------------------------------------------------

    def nothing_under(self, view_id, pv_view, region):
        """True when the click or the rectangle `region` (display pixels)
        covers nothing this view draws — known without a selection render or
        a walk through every cell of a grid (the manager, 16/10: a click in
        the void beside a big grid took 10 to 15 s, where the cursor's
        readout says at once that nothing is there). A click: the eye's ray
        through the pixel meets no cell (the cursor's cached locators) and
        passes no line or point within PICK_PX pixels. A rectangle: no drawn
        dataset's box reaches into it on screen. False whenever it cannot
        tell, so a doubt always goes to the real selection."""
        if self.globe_scene(view_id) is not None:
            return False
        try:
            drawn = self._drawn_leaves(pv_view, view_id)
            renderer = pv_view.GetRenderer()
        except Exception as exc:
            print(f"[fespp] pick pre-check ({view_id}):", exc, flush=True)
            return False
        if _is_click(region):
            return self._ray_meets_nothing(renderer, drawn, region)
        return _boxes_miss_region(renderer, drawn, region)

    def _ray_meets_nothing(self, renderer, drawn, region):
        """True when the eye's ray through the clicked pixel of `region`
        meets no cell of the `drawn` displays and passes no line or point of
        them within ray_pick.PICK_PX pixels."""
        left, bottom = region[0], region[1]
        # the ray through the pixel, and the one through the next pixel:
        # how wide a pixel is, at any depth, for a line or a point
        rays = [_ray(renderer, pixel_x, bottom + 0.5) for pixel_x in (left + 0.5, left + 1.5)]
        line_hit = _line_hitter()
        for display in drawn:
            scale, position = display["scale"], display["pos"]
            start, end, next_start, next_end = (_to_data(point, scale, position)
                                                for point in (rays[0][0], rays[0][1], rays[1][0], rays[1][1]))
            along = [end[axis] - start[axis] for axis in range(3)]
            pixel = ([next_start[axis] - start[axis] for axis in range(3)],
                     [(next_end[axis] - next_start[axis]) - along[axis] for axis in range(3)])
            for _flat, dataset in display["leaves"]:
                if ray_pick.near_lines(dataset, start, along, pixel, scale=scale) is not None:
                    return False
                locator = self.locator_for(dataset, display["rep"].GetXMLName())
                if locator is None or line_hit(locator, start, end, 1e-4) is not None:
                    return False
        return True

    # ---- on the surface, when ParaView maps nothing back -------------------------------

    def surface_fallback(self, pv_view, region, view_id):
        """(representation, selection source, ids) of a pick ON the visible
        surface, when the hardware selection gives nothing (the displays an
        isolate draws: the slicer's crops, a threshold, the NaN mask): rays
        are cast from the eye through the click, or through a grid of
        points over the rectangle (at most RAYS_MAX), and each keeps the
        FIRST cell it meets among the displays the view draws — the cell
        the eye sees there (the cursor's cached cell locators, in each
        display's data coordinates: its Scale and Position undone)."""
        targets = self._fallback_targets(pv_view, view_id)
        if not targets:
            return None, None, []
        samples = _sample_points(region)
        _first_cells(pv_view.GetRenderer(), targets, samples)
        target = max(targets, key=lambda each: len(each["hits"]))
        if not target["hits"]:
            return None, None, []
        return _hits_source(target)

    def _fallback_targets(self, pv_view, view_id):
        """The displays the view draws, each with the cell locators of its
        datasets and the cells the rays have met on it so far."""
        targets = []
        for display in self._drawn_leaves(pv_view, view_id):
            rep = display["rep"]
            locators = [(flat, self.locator_for(dataset, rep.GetXMLName())) for flat, dataset in display["leaves"]]
            targets.append({"rep": rep, "composite": display["composite"], "scale": display["scale"],
                            "pos": display["pos"],
                            "locs": [(flat, locator) for flat, locator in locators if locator is not None],
                            "hits": set()})
        return targets

    # ---- the picked ids as the source's ---------------------------------------------------

    def ids_to_source(self, view_id, rep_proxy, ids):
        """[flat, proc, cell, …] picked on a display's input, as the SOURCE's:
        a selection extract's cells are the grid's cells (vtkOriginalCellIds),
        so a pick on it selects, counts and offers "+" on the grid itself.
        Ids picked on the source itself come back as they are. Returns
        (ids, the extract they were picked on or None)."""
        input_proxy = _input_of(rep_proxy) if rep_proxy is not None else None
        if input_proxy is None or not ids:
            return ids, None
        global_id = input_proxy.GetGlobalIDAsString()
        try:
            if global_id == self.active_data_source.get_display_source().GetGlobalIDAsString():
                return ids, None
        except Exception as exc:
            print(f"[fespp] pick: source id ({view_id}):", exc, flush=True)
        if global_id in self._crop_tips(view_id):
            return self._crop_to_source(view_id, input_proxy, ids), None
        # what a feature draws in the place of the source's blocks says which
        # of the source's cells its own stand for (`ctx.pick_twins`: [(view,
        # the proxy's global id, ids) -> ids as the source's, None when the
        # proxy is not its])
        for as_source in getattr(self.ctx, "pick_twins", None) or ():
            mine = as_source(view_id, global_id, ids)
            if mine is not None:
                return mine, None
        extract = self._extract_of(global_id)
        if extract is not None:
            return self._extract_to_source(extract, ids), extract
        # a display of a grid's isolate (the slicer's crops, a threshold —
        # the assistant's "keep only these cells" —, the NaN mask): its
        # cells are renumbered, so each is found in the grid by where it is
        # (the PO, 15/10: after "keep only", picking selected nothing)
        return self._ids_by_location(view_id, input_proxy, ids), None

    def _crop_to_source(self, view_id, input_proxy, ids):
        """[flat, proc, cell, …] picked on the cut scene, as the source's:
        each cut cell carries its source cell (vtkOriginalCellIds), the
        blocks keep the source's flat indices (SceneCrop.source_flat)."""
        crop = getattr(self._scene_of(view_id), "crop", None)
        data = _output_of(input_proxy, "pick on the cut scene")
        if data is None or not data.IsA("vtkCompositeDataSet"):
            return ids

        def source_flat(flat):
            """The source's flat index of the cut block `flat`, or None."""
            return crop.source_flat(flat, self.ctx.assembly_index) if crop is not None else None
        # a cell cut into pieces is picked once
        return _once_each(_as_source_cells(ids, dict(assembly_index.leaves(data)), source_flat))

    def _ids_by_location(self, view_id, input_proxy, ids):
        """[flat, proc, cell, …] of the source grid for cells picked on a
        display derived from it (crop, threshold, mask): each picked cell's
        centre is looked up in the grids isolated in this view (the
        cursor's cached cell locators). Ids found nowhere are dropped."""
        isolated = [rep_path for (isolate_view, rep_path) in list(getattr(self.ctx, "grid_isolates", None) or {})
                    if isolate_view == view_id]
        if not isolated or not ids:
            return ids
        data = _output_of(input_proxy, f"pick on a derived display ({view_id})")
        if data is None:
            return ids
        picked = _picked_cells(data, ids)
        if len(picked) > LOCATE_CAP:
            print(f"[fespp] pick: {len(picked)} cells, only the first {LOCATE_CAP} located", flush=True)
            picked = picked[:LOCATE_CAP]
        centres = _cell_centres(picked)
        for rep_path in isolated:
            located = self._located_in(rep_path, centres)
            if located:
                return located
        return []

    def _located_in(self, rep_path, centres):
        """[flat, 0, cell, …] of the cells of the grid `rep_path` that hold
        `centres`, each found in the first of the grid's blocks holding it;
        a centre found nowhere adds nothing."""
        grids = [(flat, dataset) for dataset, flat in self.ctx.assembly_index.datasets(rep_path, subtree=False)]
        grids = [(flat, self.locator_for(dataset, rep_path)) for flat, dataset in grids if dataset is not None]
        out = []
        for centre in centres:
            for flat, locator in grids:
                cell = locator.FindCell(centre) if locator is not None else -1
                if cell >= 0:
                    out += [flat, 0, int(cell)]
                    break
        return out

    # ---- the selection extracts ---------------------------------------------------------

    def _extract_of(self, global_id):
        """The selection extract whose proxy has `global_id`, or None."""
        return next((extract for extracts in self.selection.extracts.values() for extract in extracts
                     if extract.get("ex") is not None
                     and extract["ex"].SMProxy.GetGlobalIDAsString() == global_id), None)

    def _extract_leaves(self, extract):
        """({extract flat: leaf}, {extract flat: source flat}) of an extract."""
        output = extract["ex"].GetClientSideObject().GetOutputDataObject(0)
        extract_flats = self.collection_flats(output, extract["rep_path"])
        source_flats = self.ctx.assembly_index.flat_indices(extract["rep_path"], subtree=False)
        to_source = dict(zip(extract_flats, source_flats)) if len(extract_flats) == len(source_flats) else {}
        return dict(assembly_index.leaves(output, skip_empty=False)), to_source

    def extract_cells(self, extract):
        """{source flat: numpy array of the grid's cell ids} an extract
        holds — numpy, an extract can hold most of a large grid."""
        from vtkmodules.util.numpy_support import vtk_to_numpy
        leaves, to_source = self._extract_leaves(extract)
        out = {}
        for flat, leaf in leaves.items():
            original = _original_ids(leaf)
            source_flat = to_source.get(flat)
            if original is not None and source_flat is not None:
                out[source_flat] = vtk_to_numpy(original).astype("int64")
        return out

    def _extract_to_source(self, extract, ids):
        """An extract's [flat, proc, cell, …] as the source grid's."""
        leaves, to_source = self._extract_leaves(extract)
        return _as_source_cells(ids, leaves, to_source.get)

    # ---- the readout of a cell ------------------------------------------------------------

    def cell_ijk(self, dataset, cell):
        """(i, j, k), 1-based as a reservoir engineer counts them, of a cell
        of a structured grid — FESPP maps an IjkGrid to a
        vtkExplicitStructuredGrid, a lattice one to a vtkStructuredGrid, whose
        extent says the counts; None on any other dataset (a wellbore, a
        surface: no IJK to speak of)."""
        try:
            if not is_ijk_grid(dataset):
                return None
            from vtkmodules.vtkCommonDataModel import vtkStructuredData
            extent = list(dataset.GetExtent())
            ijk = [0, 0, 0]
            vtkStructuredData.ComputeCellStructuredCoordsForExtent(int(cell), extent, ijk)
            return tuple(int(index) + 1 for index in ijk)
        except Exception:
            return None

    def cell_value_text(self, view_id, selector, dataset, cells, path="", near=None, points=False):
        """What the property colouring block `selector` in this view says on
        `cells` of `dataset`: "Total Porosity = 0.231 m3/m3" for one cell, "… ∈
        [a, b] m3/m3" for several, the category's name for a categorical
        property; "" when the block is drawn in one colour.

        The property goes by the colour bar's own name, and the unit comes
        once, after the number it qualifies (never "Total Porosity (m3/m3)
        = 0.23 m3/m3"). A number without its unit is not a measurement: 0.23
        of what, 2150 in metres or in feet? The plugin sets `uom` on every
        non-partial property node, so it is one attribute away. A property
        on the NODES (a log along its frame, a surface's) is read at the
        node of the cell nearest `near`, or over every node of the cells.
        `points`: the ids are a point set's points, read as they are."""
        scene = self._scene_of(view_id)
        entry = scene.block_state.get(selector) if scene is not None else None
        name = entry.color_array if entry is not None else ""
        if dataset is None or not name:
            return ""
        array, ids = _array_at(dataset, name, cells, near, points)
        if array is None or not ids:
            return ""
        array_path = self.colormap_array_path(view_id, path or selector)
        label, uom = (property_values.name_and_unit(self.state, self.tree, array_path, fallback=name)
                      if array_path else ("", ""))
        label = label or entry.label or name
        unit = f" {uom}" if uom and uom != "Euc" else ""
        values = _component_values(array, ids, self._component(array, array_path))
        return _values_said(label, unit, values, _category_names(entry))

    def _component(self, array, array_path):
        """The component of `array` the view reads, as the colour bar does:
        0 for an array of one, -1 for the magnitude."""
        if array.GetNumberOfComponents() <= 1:
            return 0
        choice = property_values.component_choice(self.state, array_path)
        return int(choice) if isinstance(choice, int) and choice >= 0 else -1

    def wellbore_title(self, path):
        """The wellbore a trajectory, a log or a marker belongs to — its
        title in the tree — or "" for anything that is not a well's."""
        node_id = self.tree.find_node_id(path) if path else None
        if node_id is None:
            return ""
        wellbore_id = self.tree.find_parent_node_id_with_type(node_id, "Wellbore")
        return (self.tree.find_title(wellbore_id) or "") if wellbore_id is not None else ""


# ---- display, world and data coordinates ------------------------------------------------------

def _to_world(renderer, pixel_x, pixel_y, depth):
    """The world point under the display pixel (`pixel_x`, `pixel_y`) at
    `depth` (0 the near plane, 1 the far one)."""
    renderer.SetDisplayPoint(pixel_x, pixel_y, depth)
    renderer.DisplayToWorld()
    world = list(renderer.GetWorldPoint())
    weight = world[3] or 1.0
    return [world[0] / weight, world[1] / weight, world[2] / weight]


def _ray(renderer, pixel_x, pixel_y):
    """The eye's ray through a display pixel: its near and its far end."""
    return [_to_world(renderer, pixel_x, pixel_y, 0.0), _to_world(renderer, pixel_x, pixel_y, 1.0)]


def _to_data(point, scale, position):
    """A world `point` in the data coordinates of a display drawn at
    `scale` and `position`."""
    return [(point[axis] - position[axis]) / scale[axis] for axis in range(3)]


def _is_click(region):
    """Whether the display rectangle `region` is a click: under two pixels
    each way."""
    left, bottom, right, top = region
    return right - left < 2 and top - bottom < 2


def _frustum_corners(renderer, region):
    """The world corners of the frustum through the display rectangle
    `region` (a click widened to a pixel), in the order vtkFrustumSelector
    reads them: near / far of lower left, upper left, lower right, upper
    right."""
    left, bottom, right, top = region
    right = right if right > left else left + 1
    top = top if top > bottom else bottom + 1
    return [end for pixel_x, pixel_y in ((left, bottom), (left, top), (right, bottom), (right, top))
            for end in _ray(renderer, pixel_x, pixel_y)]


def _frustum_source(sources, world, scale, position, field):
    """The frustum selection source of the `world` corners in the data
    coordinates of a display drawn at `scale` and `position`: made once per
    placement, kept in `sources`."""
    if (scale, position) not in sources:
        corners = []
        for point in world:
            corners += _to_data(point, scale, position) + [1.0]
        frustum = servermanager.sources.FrustumSelectionSource(Frustum=corners, FieldType=field)
        frustum.UpdateVTKObjects()
        sources[(scale, position)] = frustum
    return sources[(scale, position)]


# ---- the displays of a view -----------------------------------------------------------------

def _pickable_reps(pv_view):
    """(representation, its input proxy) of each display of `pv_view` a
    pick can land on: visible, pickable and fed."""
    reps = pv_view.SMProxy.GetProperty("Representations")
    for index in range(reps.GetNumberOfProxies()):
        rep = reps.GetProxy(index)
        visible, pickable, fed = (rep.GetProperty("Visibility"), rep.GetProperty("Pickable"),
                                  rep.GetProperty("Input"))
        if fed is None or fed.GetNumberOfProxies() == 0 or visible is None or not visible.GetElement(0):
            continue
        if pickable is not None and not pickable.GetElement(0):
            continue
        yield rep, fed.GetProxy(0)


def _placement(rep, what):
    """(scale, position) a display draws its data at, a zero scale read as
    1; a property that cannot be read gives its default, said (`what`: the
    gesture)."""
    scale = [value or 1.0 for value in _rep_vector(rep, "Scale", [1.0, 1.0, 1.0], what)]
    return scale, _rep_vector(rep, "Position", [0.0, 0.0, 0.0], what)


def _rep_vector(rep, name, default, what):
    """The three values of the display property `name`, or `default`."""
    prop = rep.GetProperty(name)
    try:
        return [float(prop.GetElement(index)) for index in range(3)] if prop is not None else default
    except Exception as exc:
        print(f"[fespp] {what} {name}:", exc, flush=True)
        return default


def _from_source(input_proxy, source_id, crop_tips):
    """Whether a display's input is the shared source, or what the view's
    cut scene draws of it."""
    global_id = input_proxy.GetGlobalIDAsString()
    return global_id == source_id or global_id in crop_tips


def _drawn_only(ids, allowed, field, selection_proxy):
    """`ids` ([flat, proc, id, …] on the shared source) less the blocks the
    view does not draw (`allowed`: those it does), and what lights them:
    `selection_proxy` when none went, else a new id source (None when
    nothing is left)."""
    # the composite holds EVERY block, the hidden ones too: only
    # the cells of the blocks this view draws are picked (the PO,
    # 15/10: through an extract, the whole grid behind it was)
    kept = [value for index in range(0, len(ids) - 2, 3) if ids[index] in allowed
            for value in ids[index:index + 3]]
    if len(kept) == len(ids):
        return ids, selection_proxy
    # the highlight too: the frustum would light the hidden blocks' cells
    return kept, (servermanager.sources.CompositeDataIDSelectionSource(
        IDs=kept, FieldType=field).SMProxy if kept else None)


def _output_of(proxy, what):
    """The data object a proxy outputs, or None — when it cannot be read,
    said (`what`)."""
    try:
        return servermanager._getPyProxy(proxy).GetClientSideObject().GetOutputDataObject(0)
    except Exception as exc:
        print(f"[fespp] {what}:", exc, flush=True)
        return None


def _input_of(rep):
    """The proxy a representation draws."""
    return rep.GetProperty("Input").GetProxy(0)


# ---- picked ids --------------------------------------------------------------------------

def _only_flats(ids, flats, keep=True):
    """The [flat, proc, id, …] triplets of `ids` whose flat is in
    `flats` (or, `keep` False, is not) — numpy: a frustum through a
    grid holds millions of them."""
    if not ids:
        return []
    triplets = np.asarray(ids, dtype=np.int64).reshape(-1, 3)
    kept = np.isin(triplets[:, 0], np.fromiter(flats, dtype=np.int64, count=len(flats)))
    return triplets[kept if keep else ~kept].ravel().tolist()


def _add_triplets(by_flat, ids, flats=None):
    """The ids of the [flat, proc, id, …] triplets `ids` added to `by_flat`
    ({flat: set of ids}), and their flats to the set `flats` when given."""
    for index in range(0, len(ids) - 2, 3):
        by_flat.setdefault(ids[index], set()).add(ids[index + 2])
        if flats is not None:
            flats.add(ids[index])


def _line_hitter():
    """A function (locator, start, end, tolerance) -> (where along the
    segment, cell id) of the first cell of the locator's dataset the
    segment meets, or None; its scratch values made once for every ray."""
    from vtkmodules.vtkCommonCore import reference
    along, sub_id, cell_id = reference(0.0), reference(0), reference(-1)
    point, parametric = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]

    def line_hit(locator, start, end, tolerance):
        if not locator.IntersectWithLine(start, end, tolerance, along, point, parametric, sub_id, cell_id):
            return None
        return float(along), int(cell_id)
    return line_hit


def _boxes_miss_region(renderer, drawn, region):
    """True when no box of the `drawn` datasets reaches, on screen, within
    ray_pick.PICK_PX pixels of the rectangle `region`."""
    left, bottom, right, top = region
    margin = ray_pick.PICK_PX
    for display in drawn:
        for _flat, dataset in display["leaves"]:
            on_screen = _box_on_screen(renderer, dataset.GetBounds(), display["scale"], display["pos"])
            if on_screen is None:
                # a corner outside the depth range (behind the eye): its
                # box on screen means nothing
                return False
            across, up = on_screen
            if (min(across) - margin <= right and max(across) + margin >= left
                    and min(up) - margin <= top and max(up) + margin >= bottom):
                return False
    return True


def _box_on_screen(renderer, bounds, scale, position):
    """(x, y) on screen of the corners of `bounds` drawn at `scale` and
    `position`, as two lists; None as soon as a corner falls outside the
    depth range."""
    across, up = [], []
    for x_side in (0, 1):
        for y_side in (2, 3):
            for z_side in (4, 5):
                renderer.SetWorldPoint(bounds[x_side] * scale[0] + position[0],
                                       bounds[y_side] * scale[1] + position[1],
                                       bounds[z_side] * scale[2] + position[2], 1.0)
                renderer.WorldToDisplay()
                screen_x, screen_y, depth = renderer.GetDisplayPoint()
                if not 0.0 <= depth <= 1.0:
                    return None
                across.append(screen_x)
                up.append(screen_y)
    return across, up


def _sample_points(region):
    """The display points the surface fallback casts its rays through: the
    clicked pixel's centre, or a grid over the rectangle `region` of at
    most RAYS_MAX points."""
    left, bottom, right, top = region
    if _is_click(region):
        return [(left + 0.5, bottom + 0.5)]
    step = max(1.0, math.sqrt(max(1, (right - left) * (top - bottom)) / RAYS_MAX))
    across = [left + 0.5 + index * step for index in range(int((right - left) / step) + 1)]
    up = [bottom + 0.5 + index * step for index in range(int((top - bottom) / step) + 1)]
    return [(pixel_x, pixel_y) for pixel_x in across for pixel_y in up]


def _first_cells(renderer, targets, samples):
    """The cell the eye sees first along the ray through each of `samples`,
    among every target's datasets, added to that target's `hits`."""
    line_hit = _line_hitter()
    for pixel_x, pixel_y in samples:
        near, far = _ray(renderer, pixel_x, pixel_y)
        best = None
        for target in targets:
            start = _to_data(near, target["scale"], target["pos"])
            end = _to_data(far, target["scale"], target["pos"])
            for flat, locator in target["locs"]:
                hit = line_hit(locator, start, end, 0.0)
                # the distance runs along the same eye ray for every display
                if hit is not None and hit[1] >= 0 and (best is None or hit[0] < best[0]):
                    best = (hit[0], target, flat, hit[1])
        if best is not None:
            best[1]["hits"].add((best[2], best[3]))


def _hits_source(target):
    """(representation, selection source, ids) of the cells the rays met on
    the display `target`, in block and cell order."""
    kept = []
    for flat, cell in sorted(target["hits"], key=lambda hit: (hit[0] or 0, hit[1])):
        kept += [flat, 0, cell] if target["composite"] else [0, cell]
    sources = servermanager.sources
    source = (sources.CompositeDataIDSelectionSource(IDs=kept, FieldType="CELL") if target["composite"]
              else sources.IDSelectionSource(IDs=kept, FieldType="CELL"))
    return target["rep"], source.SMProxy, kept


# ---- cells of a cut or an extract as the source's ------------------------------------------

def _original_ids(leaf):
    """The source cell of each cell of a cut or extracted leaf, or None."""
    return leaf.GetCellData().GetArray(ORIGINAL_IDS) if leaf is not None else None


def _as_source_cells(ids, leaves, source_flat):
    """[flat, proc, cell, …] picked on cut or extracted `leaves` ({flat:
    leaf}) as the source's: each cell by its source cell, each flat by
    `source_flat(flat)` (None: its cells go)."""
    out = []
    for index in range(0, len(ids) - 2, 3):
        flat, cell = ids[index], ids[index + 2]
        original = _original_ids(leaves.get(flat))
        flat_there = source_flat(flat)
        if original is None or flat_there is None or not (0 <= cell < original.GetNumberOfTuples()):
            continue
        out += [flat_there, 0, int(original.GetValue(cell))]
    return out


def _once_each(ids):
    """The [flat, proc, cell, …] triplets of `ids`, each (flat, cell) once."""
    seen, unique = set(), []
    for index in range(0, len(ids), 3):
        key = (ids[index], ids[index + 2])
        if key not in seen:
            seen.add(key)
            unique += ids[index:index + 3]
    return unique


def _picked_cells(data, ids):
    """[(dataset, cell)] of the ids picked on `data`: [flat, proc, cell, …]
    on a composite, [proc, cell, …] pairs on a plain dataset."""
    if data.IsA("vtkCompositeDataSet"):
        leaves = dict(assembly_index.leaves(data, skip_empty=False))
        picked = [(leaves.get(ids[index]), ids[index + 2]) for index in range(0, len(ids) - 2, 3)]
        return [(dataset, cell) for dataset, cell in picked if dataset is not None]
    # a plain dataset's ids come as [process, cell] pairs
    return [(data, ids[index + 1]) for index in range(0, len(ids) - 1, 2)]


def _cell_centres(picked):
    """The centre of each (dataset, cell) of `picked` with points; a cell
    out of its dataset or without points is left out."""
    from vtkmodules.util.numpy_support import vtk_to_numpy
    centres = []
    for dataset, cell in picked:
        if not (0 <= cell < dataset.GetNumberOfCells()):
            continue
        points = dataset.GetCell(int(cell)).GetPoints()
        if points is None or points.GetNumberOfPoints() == 0:
            continue
        centres.append(vtk_to_numpy(points.GetData()).astype(float).mean(axis=0).tolist())
    return centres


# ---- a value said ----------------------------------------------------------------------------

def _array_at(dataset, name, cells, near, points):
    """(the array `name` of `dataset`, the ids it is read at for `cells`):
    the cells, or for a property on the nodes their nodes (the one nearest
    `near` for one cell); with `points` the ids are a point set's points,
    read as they are. (None, []) when the dataset has no such array."""
    count = dataset.GetNumberOfPoints() if points else dataset.GetNumberOfCells()
    ids = [cell for cell in cells if 0 <= cell < count]
    array = None if points else dataset.GetCellData().GetArray(name)
    if array is None:
        array = dataset.GetPointData().GetArray(name)
        if array is None:
            return None, []
        if not points:
            ids = _cell_nodes(dataset, ids, near)
        # a log drawn by the plugin's filter: a station of its trajectory is drawing only, its nearest sample is read
        ids = [log_track.real_point(dataset, index) for index in ids]
    tuples = array.GetNumberOfTuples()
    return array, [index for index in ids if 0 <= index < tuples]


def _cell_nodes(dataset, cells, near=None):
    """The nodes a NODE property is read at for `cells` of `dataset`: the
    one nearest `near` (the point under the pointer, data space) when there
    is one cell and a point, every node of the cells otherwise."""
    from vtkmodules.vtkCommonCore import vtkIdList
    nodes = []
    node_ids = vtkIdList()
    for cell in cells:
        dataset.GetCellPoints(cell, node_ids)
        nodes.extend(node_ids.GetId(index) for index in range(node_ids.GetNumberOfIds()))
    if near is not None and len(cells) == 1 and nodes:
        def distance(node):
            point = dataset.GetPoint(node)
            return sum((point[axis] - near[axis]) ** 2 for axis in range(3))
        return [min(nodes, key=distance)]
    return sorted(set(nodes))


def _component_values(array, ids, component):
    """The values of `array` at `ids`: its `component`, or for -1 the
    magnitude of each tuple."""
    if component < 0:
        return [float(sum(value * value for value in array.GetTuple(index))) ** 0.5 for index in ids]
    return [array.GetComponent(index, component) for index in ids]


def _category_names(entry):
    """{code: name} of a categorical property, as its legend names them."""
    names = {}
    for category in (entry.categories or []):
        try:
            names[float(category.get("code"))] = str(category.get("label") or "")
        except (TypeError, ValueError, AttributeError):
            continue
    return names


def _values_said(label, unit, values, names):
    """`values` said: "label = value unit" for one value, the category's
    name for a categorical one (`names`), "label ∈ [low, high] unit" for
    several."""
    if len(values) == 1 or min(values) == max(values):
        value = values[0]
        word = names.get(float(value))
        if word and word != numfmt.fmt_int(value):
            return f"{label} = {word} (code {numfmt.fmt_int(value)})"
        return f"{label} = {numfmt.fmt(value)}{unit}"
    return f"{label} ∈ [{numfmt.fmt(min(values))}, {numfmt.fmt(max(values))}]{unit}"
