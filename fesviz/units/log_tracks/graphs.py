"""The graphs of the logs of a 3D view (units/log_tracks): the plugin's
filter of the graphs, the extract and the representation of each graph,
what the cursor and a pick read on them. Plain functions of the filters,
representations and datasets they are given (the view's piece:
units/log_tracks/filters).

The GRAPHS are FESPP's, as the tubes are (units/log_tracks/filters): the same
filter `EnergisticsWellSymbols`, one more of it per view, told the logs
drawn as graphs, those of codes, the scale of each and the width, builds
each one's strip, curve and stretches without a value under the log's node,
laid on the trajectory's stations between two samples read far apart (by
measured depth: the graph follows the hole, not a chord) — drawing only:
the filter says on each point the sample it stands for (``LogSample``, -1
for a station), and the cursor reads the log's own samples. Each log's
graph is drawn by a representation of its own (an ExtractBlock of the
filter: the representation's table paints its strip), flat: the colour is
the value, whatever the light.
"""
from paraview import simple as pvsimple

from fesviz.engine import categorical_palette, diverging_table, log_track, ranges
from fesviz.engine.blockscope.pdc_scene import SENTINEL_NO_BLOCKS
from fesviz.engine.utils import numfmt
from fesviz.engine.utils.color_palette import DIVERGING_PRESET
from fesviz.units.log_tracks import looks
from fesviz.units.log_tracks.menus import CURVE, GRAPH

#: what the cursor's hit on a graph is titled
PROBE = "log track"
#: the parts of a log's graph the plugin's filter makes, under the log's node; the field array of a graph facing the
#: screen; the point array saying the sample each point stands for (engine/log_track)
GRAPH_PARTS, FACES_SCREEN, LOG_SAMPLE = ("strip", "curve", "gaps", "rails", "scale"), "LogFacesScreen", log_track.LOG_SAMPLE
#: the scale of a graph (the filter's "scale" block): the value each of its points stands for
SCALE_VALUE = "ScaleValue"


def indices_at(assembly, path, ordered=False):
    """The dataset indices of the nodes at `path` in `assembly`, each node's
    in order when `ordered`."""
    for node in (assembly.SelectNodes([path]) if assembly is not None else ()):
        indices = assembly.GetDataSetIndices(node)
        yield from (sorted(indices) if ordered else indices)


# ---- the graphs ----------------------------------------------------------------------

def wanted_logs(logs, index, of_codes, rings_of):
    """{selector: (stamp of its data, array, rings, of codes)} of the logs
    among `logs` that can be drawn as a graph: the reader's samples
    (`rings_of(dataset, array)`: (stamp, rings or None)) on the first of
    their blocks (`index`) that holds some; `of_codes(selector)`: a log of
    codes."""
    out = {}
    if index is None:
        return out
    for selector, entry in logs.items():
        if not entry.color_array:
            continue
        steps = of_codes(selector)
        for dataset, _flat in index.datasets(selector):
            stamp, rings = rings_of(dataset, entry.color_array)
            if rings is not None:
                out[selector] = (stamp, entry.color_array, rings, steps)
                break
    return out


def tell_graphs(piece, settings, screen):
    """The graphs' filter of `piece` told `settings` (looks.graph_settings)
    when they moved, and laid facing the `screen` once a well plumb all
    along shows: from then on its graph follows the camera. The parts it
    made of the graphs."""
    graph_filter = piece["graph_filter"]
    if settings != piece.get("graph_settings"):
        selectors, codes, extents, width, z_scale = settings[:5]
        graph_filter.GraphSelectors = list(selectors) or [SENTINEL_NO_BLOCKS]
        graph_filter.CodeSelectors = list(codes) or [SENTINEL_NO_BLOCKS]
        graph_filter.GraphExtents = [value for selector, most in extents for value in (selector, repr(float(most)))]
        graph_filter.GraphWidth = width
        graph_filter.VerticalExaggeration = z_scale
        if screen is not None:
            graph_filter.ScreenRight = list(screen[0])
        graph_filter.UpdatePipeline()
        piece["graph_settings"] = settings
    parts = graph_parts(piece)
    faces = any(part.get("faces") for part in parts.values())
    if faces and not piece.get("faces") and screen is not None:
        face_screen(piece, screen)
        parts = graph_parts(piece)
    piece["faces"] = faces
    return parts


def face_screen(piece, screen):
    """The graphs of `piece` facing the screen (the camera's (right,
    direction)) are laid again for it."""
    piece["graph_filter"].ScreenRight = list(screen[0])
    piece["graph_filter"].UpdatePipeline()
    if piece.get("graph_settings"):
        piece["graph_settings"] = piece["graph_settings"][:-1] + (screen,)


def graph_parts(piece):
    """{selector: {"strip", "curve", "gaps", "rails", "scale": the blocks the
    graphs' filter of `piece` made of the log's graph, "faces": whether it
    faces the screen (a well plumb all along)}}."""
    selectors = ((piece or {}).get("graph_settings") or ((),))[0]
    if not piece or not selectors or piece.get("graph_filter") is None:
        return {}
    output = piece["graph_filter"].GetClientSideObject().GetOutputDataObject(0)
    if output is None:
        return {}
    key = (output.GetMTime(), selectors)
    if piece.get("parts_key") == key:
        return piece["parts"]
    assembly = output.GetDataAssembly()
    parts = {}
    for selector in selectors:
        mine = {}
        for name in GRAPH_PARTS:
            found = [index for index in indices_at(assembly, f"{selector}/{name}") if output.GetNumberOfPartitions(index)]
            mine[name] = output.GetPartition(found[0], 0) if found else None
        strip = mine.get("strip")
        mine["faces"] = bool(strip is not None and strip.GetFieldData().GetArray(FACES_SCREEN) is not None)
        parts[selector] = mine
    piece["parts_key"], piece["parts"] = key, parts
    return parts


def in_extract(extract, selector):
    """`selector` as the extract's output names it: its assembly has a root of
    its own in place of the filter's — a selector of the filter's names
    none of its blocks, and its representation draws nothing."""
    extract.UpdatePipeline()
    data = extract.GetClientSideObject().GetOutputDataObject(0)
    assembly = data.GetDataAssembly() if data is not None and hasattr(data, "GetDataAssembly") else None
    root = assembly.GetRootNodeName() if assembly is not None else ""
    if not root or selector.count("/") < 2:
        return selector
    return "/" + root + "/" + selector.split("/", 2)[2]


def graph_rep(piece, view_id, pv_view, selector):
    """(extract, representation) the graph of the log `selector` is drawn
    by: its blocks of the graphs' filter of `piece`, drawn flat — the colour
    is the value, whatever the light —; made on first use, None when it
    cannot be. One per log: the representation's own table paints its strip
    (a table per block of one shared representation crashed the render)."""
    reps = piece.setdefault("graph_reps", {})
    if selector not in reps:
        from fesviz.engine.sources import leaf_rep
        number = piece.get("graph_count", 0)
        piece["graph_count"] = number + 1
        extract = pvsimple.ExtractBlock(registrationName=f"fesppLogGraphs_{view_id}_{number}",
                                        Input=piece["graph_filter"])
        extract.Assembly = "Assembly"
        extract.Selectors = [selector]
        rep = leaf_rep.show_composite(extract, pv_view)
        if rep is None:
            pvsimple.Delete(extract)
            return None
        rep.Representation = "Surface"
        rep.Ambient, rep.Diffuse = 1.0, 0.0
        if rep.GetProperty("Assembly") is not None:
            rep.Assembly = "Assembly"
        reps[selector] = (extract, rep)
        piece.setdefault("graph_at", {})[selector] = in_extract(extract, selector)
    return reps[selector]


def graph_reps_gone(piece, keep=()):
    """The extracts and representations of the graphs of `piece` not in
    `keep` released."""
    reps = piece.get("graph_reps") or {}
    for selector in [drawn for drawn in reps if drawn not in keep]:
        extract, rep = reps.pop(selector)
        piece.get("graph_at", {}).pop(selector, None)
        for proxy in (rep, extract):
            try:
                pvsimple.Delete(proxy)
            except Exception as exc:
                print(f"[fespp] log tracks: a graph not released ({exc})", flush=True)


def dress_graph(rep, entry, lut, blocks, z_scale):
    """The representation of a log's graph (`entry`) shows the `blocks`
    (looks.graph_blocks: (shown, their colours)), painted by the log's table
    `lut`, its line wider for a curve, `z_scale` times as tall."""
    shown, quads = blocks
    rep.BlockSelectors = shown
    rep.SMProxy.UpdateProperty("BlockSelectors", 1)
    rep.ColorArrayName = ["CELLS" if entry["steps"] else "POINTS", entry["array"]]
    rep.LookupTable = lut
    if rep.GetProperty("BlockColors") is not None:
        rep.BlockColors = quads
    rep.LineWidth = 3.0 if entry["mode"] == CURVE else 2.0
    rep.Scale = [1.0, 1.0, z_scale]
    rep.Visibility = 1
    rep.SMProxy.UpdateVTKObjects()


def hold_graphs(mine, wanted, parts, modes, width, view_id, title_of):
    """The graphs the view `view_id` keeps (`mine`: {selector: {"stamp",
    "array", "title", "mode", "steps", "rings", "void"}}) made what `wanted`
    and `modes` say, each one drawn anew said in the journal (`title_of`:
    how it names a log); those no longer wanted let go."""
    for selector in sorted(wanted):
        stamp, array, rings, steps = wanted[selector]
        values, gap = rings[1], rings[2]
        entry = mine.get(selector)
        mode = CURVE if modes.get(selector) == CURVE else GRAPH
        if entry is None or entry.get("stamp") != stamp or entry.get("mode") != mode:
            inserted = stations_between((parts.get(selector) or {}).get("strip"))
            print(f"[fespp] journal log tracks ({view_id}): {title_of(selector)} drawn on its hole by the plugin"
                  f" ({mode}, {looks.range_told(values, gap, steps)}; {inserted} station(s) of its trajectory"
                  f" between its samples, drawing only; the largest in size of its kind {numfmt.fmt(width)} off"
                  f" the hole)", flush=True)
        mine[selector] = {"stamp": stamp, "array": array, "title": title_of(selector), "mode": mode,
                          "steps": steps, "rings": rings, "void": not (~gap).any()}
    for selector in [held for held in mine if held not in wanted]:
        mine.pop(selector)


def stations_between(strip):
    """How many stations of its trajectory a graph's `strip` lays between
    its samples, drawing only (LogSample -1 on the hole's points)."""
    if strip is None or strip.GetPointData().GetArray(LOG_SAMPLE) is None:
        return 0
    from vtkmodules.util.numpy_support import vtk_to_numpy
    said = vtk_to_numpy(strip.GetPointData().GetArray(LOG_SAMPLE))
    return int((said[: len(said) // 2] < 0).sum())


def table_due(lut, low, high, mine):
    """(low, high, painted by code, its codes) a log's table `lut` is to be
    painted with over [`low`, `high`] — a constant log's one value inside
    the bar —; None when it holds what was painted last (`mine`) already, or
    when its ramp was changed by hand since."""
    if high <= low:
        # a constant log: its one value inside the bar
        low, high = ranges.widen_for_bar(low, high)
    indexed = categorical_palette.is_indexed(lut)
    codes = list(categorical_palette.annotations_of(lut)) if indexed else []
    if mine is not None:
        if list(lut.RGBPoints or ()) != mine["points"]:
            return None      # its ramp changed by hand
        if mine["range"] == (low, high) and mine["codes"] == codes:
            return None
    return low, high, indexed, codes


def paint_table(lut, due, first, presets, key):
    """`lut` painted as `due` (table_due) says, on the diverging map, pinned;
    the `first` time the map's preset too, noted in `presets` (the Colormap
    card's, under `key`) when there are. What was written: {"points",
    "codes", "colours", "range"}."""
    low, high, indexed, codes = due
    if first:
        # the map's NaN colour and the card's preset name, once; the
        # preset turns a table painted by code back to values
        lut.ApplyPreset(DIVERGING_PRESET, True)
        if indexed:
            categorical_palette.set_indexed(lut, True)
        if presets is not None:
            presets[key] = DIVERGING_PRESET
    _points, colours = diverging_table.paint(lut, low, high)
    # pinned: the scene's own rescale to the data's range would undo it
    lut.AutomaticRescaleRangeMode = "Never"
    return {"points": list(lut.RGBPoints or ()), "codes": codes, "colours": colours, "range": (low, high)}


def depths_of(scene, selector, index, read):
    """The measured depth of each sample of the log `selector` (the reader's
    block on the `scene`, the plugin's "MD" field array), or None; `read`
    keeps them by (selector, its block's address, its mtime)."""
    entry = scene.block_state.get(selector) if scene is not None else None
    if entry is None or not entry.color_array or index is None:
        return None
    for dataset, _flat in index.datasets(selector):
        key = (selector, dataset.GetAddressAsString(""), dataset.GetMTime())
        if key not in read:
            samples = log_track.samples(dataset, entry.color_array)
            read[key] = samples[2] if samples is not None else None
        if read[key] is not None:
            return read[key]
    return None


# ---- a pick, the cursor -------------------------------------------------------------------

def as_source(piece, global_id, ids, index):
    """[flat, proc, cell, …] picked on the view's filters (`piece`), as the
    source's: the filter keeps the reader's places and cells; a graph stands
    for its log, one cell of it — ParaView hands a pick on a graph's extract
    back as the filter's, at the graph's block. None when `global_id` is
    none of theirs."""
    if piece and piece["filter"].SMProxy.GetGlobalIDAsString() == global_id:
        return _as_logs(piece, list(ids), index)
    for selector, (extract, _rep) in ((piece or {}).get("graph_reps") or {}).items():
        if extract.SMProxy.GetGlobalIDAsString() == global_id:
            flats = index.flat_indices(selector) if index is not None else []
            return [flats[0], ids[1] if len(ids) > 1 else 0, 0] if flats else []
    return None


def _as_logs(piece, ids, index):
    """`ids` of the view's filter, a graph's block as its log's: the
    blocks the filter adds under a log are none of the reader's."""
    out_index = piece.get("out_index")
    if out_index is None:
        from fesviz.engine.blockscope.assembly_index import AssemblyIndex
        well_filter = piece["filter"]
        out_index = piece["out_index"] = AssemblyIndex(
            lambda: well_filter.GetClientSideObject().GetOutputDataObject(0))
    out = []
    for start in range(0, len(ids) - 2, 3):
        flat, proc, cell = ids[start:start + 3]
        node = out_index.selector_for_flat(flat) or ""
        log, _sep, part = node.rpartition("/")
        if part in GRAPH_PARTS:
            flats = index.flat_indices(log) if index is not None else []
            if not flats:
                continue
            flat, cell = flats[0], 0
        if [flat, proc, cell] not in [out[kept:kept + 3] for kept in range(0, len(out), 3)]:
            out += [flat, proc, cell]
    return out


def probe_targets(parts, drawn, nan_arrays):
    """[(dataset, PROBE)] the cursor meets on the graphs `drawn` ({selector:
    entry}) made as `parts`: a filled graph on its strip, a curve on its
    line, the stretches of hole without a value on themselves where they are
    drawn (the arrays whose stretches are: `nan_arrays`)."""
    out = []
    for selector, made in parts.items():
        entry = drawn.get(selector) or {}
        part = made.get("curve") if entry.get("mode") == CURVE else (None if entry.get("void") else made.get("strip"))
        if part is not None:
            out.append((part, PROBE))
        if made.get("gaps") is not None and entry.get("array") in nan_arrays:
            out.append((made["gaps"], PROBE))
    return out


def probe_line(parts, drawn, dataset, point, scene):
    """What the cursor reads on the block `dataset` of a graph of `drawn`
    ({selector: entry}) made as `parts`, at `point`: the log, its value
    there — a code by its name (the `scene`'s categories) —, read on the
    log's own samples (a station of the trajectory, drawing only, says the
    nearest sample's); "" off the graphs."""
    for selector, made in parts.items():
        if not any(made.get(name) is dataset for name in GRAPH_PARTS) or selector not in drawn:
            continue
        entry = drawn[selector]
        if made.get("gaps") is dataset:
            return entry["title"] + "   no value"
        sample = sample_at(dataset, dataset.FindPoint(list(point)))
        values, gap = entry["rings"][1], entry["rings"][2]
        if sample is None or sample >= len(values) or gap[sample]:
            return entry["title"] + "   no value"
        block = scene.block_state.get(selector) if scene is not None else None
        return entry["title"] + looks.value_told(float(values[sample]), getattr(block, "categories", None))
    return ""


def sample_at(dataset, point_id):
    """The sample of the log a point of a graph stands for (a station of
    the trajectory: the nearest sample's); None when the graph says none."""
    said = dataset.GetPointData().GetArray(LOG_SAMPLE) if dataset is not None else None
    point = log_track.real_point(dataset, point_id) if said is not None and point_id is not None else None
    value = said.GetValue(point) if point is not None and 0 <= point < said.GetNumberOfTuples() else -1
    return int(value) if value >= 0 else None
