"""The plugin's well symbols filter of the tubes and the markers of a 3D view
and what it makes (units/log_tracks): plain functions of the filters,
representations and datasets they are given; the graphs' own filter,
units/log_tracks/graphs.

The tubes are FESPP's. The reader makes a log's tube round in the data's
space, and a view's scale then stretches it that many times upwards; the
plugin's filter `EnergisticsWellSymbols` builds it again for a vertical
exaggeration, and the MARKERS too — their disks and spheres the same size
and as round whatever the exaggeration, ten times as large as the reader
makes them by default, larger or smaller on demand ("Larger markers",
"Smaller markers" in the right-click menus; one scale for the session,
``ui_marker_scale``), each painted by its NAME: one colour per marker name,
the same on every well — the 2D log view's when it shows that marker (the
reader's cell array ``MarkerNameId``, one id per name). Each view has ONE
such filter, chained on its clone (engine/view_resources), told the view's
exaggeration and what it draws, and ONE composite representation of it,
dressed block by block as the scene's composite would dress them: the same
selectors, the view's table of each property. A change of exaggeration then
costs those symbols and nothing of the rest of the scene. With a plugin that
has no such filter, tubes and markers stay in the composite, as the reader
made them.

A view's "piece" is its filters and what was read of them: {"filter",
"rep": the filter of its tubes and markers and its representation,
"selectors": the blocks it draws, "z_scale": the exaggeration it was told,
"marker_scale", "worn": what its representation was last dressed for,
"blocks_key", "blocks": its output as last read, "marker_chips": its
markers' colours by row; "graph_filter", "graph_settings": what that one was
told, "parts_key", "parts": its output as last read, "faces": whether a
graph faces the screen; "graph_reps", "graph_count", "graph_at": each
graph's extract and representation, how many were made, each graph's node
in its extract; "out_index": the filter's output's assembly index}."""
from paraview import simple as pvsimple

from fesviz.engine import categorical_palette, view_resources
from fesviz.engine.blockscope.pdc_scene import SENTINEL_NO_BLOCKS
from fesviz.units.log_tracks import graphs, looks

FILTER = "EnergisticsWellSymbols"
#: what the reader writes on a marker: the id of its name (cell array, one per name whatever the well) and the
#: table of the names by id (field array)
MARKER_ID, MARKER_NAMES = "MarkerNameId", "MarkerNames"


# ---- the filters ----------------------------------------------------------------------

def shown_where(scene, keep):
    """{selector: its entry} of the blocks the scene shows where they are
    — one of the other domain, drawn converted, stays the composite's,
    which moves it — that `keep(selector)` keeps."""
    out = {}
    for selector in scene.shown_selectors():
        entry = scene.block_state.get(selector)
        if entry is None or not keep(selector):
            continue
        if scene.vdomain and scene.domain_of is not None and scene.domain_of(selector) not in (None, scene.vdomain):
            continue
        out[selector] = entry
    return out


def clone_of(view_id):
    """The clone of the scene the view's filters are chained on
    (engine/view_resources), None before the view has one."""
    registry = view_resources.current()
    resources = registry.get(view_id) if registry is not None else None
    return resources.clone if resources is not None else None


def new_filter(make, clone, name):
    """The plugin's well symbols filter named `name` on `clone`, made by
    `make` (engine/sources/representation._create_plugin_filter_proxy),
    passing no other block and drawing none yet; None when the plugin has no
    such filter."""
    well_filter = make(proxy_class=FILTER, registration_name=name, inputs={"Input": clone})
    if well_filter is not None:
        well_filter.PassOtherBlocks = 0
        well_filter.Selectors = [SENTINEL_NO_BLOCKS]
    return well_filter


def new_piece(make, clone, view_id, pv_view):
    """The filter of the view's tubes and markers on `clone` (made by
    `make`) and its one representation, as the view's piece; None with a
    plugin that has no such filter."""
    from fesviz.engine.sources import leaf_rep
    try:
        well_filter = new_filter(make, clone, f"fesppWellSymbols_{view_id}")
        if well_filter is None:
            print(f"[fespp] log tracks ({view_id}): the plugin has no {FILTER} filter, tubes and markers stay the"
                  f" reader's", flush=True)
            return None
        rep = leaf_rep.show_composite(well_filter, pv_view)
        if rep is None:
            pvsimple.Delete(well_filter)
            return None
        return {"filter": well_filter, "rep": rep, "selectors": (), "z_scale": None, "marker_scale": None,
                "worn": None, "blocks_key": None, "blocks": {}}
    except Exception as exc:
        print(f"[fespp] log tracks ({view_id}): no {FILTER} filter ({exc!r})", flush=True)
        return None


def tell_symbols(piece, selectors, z_scale, scale):
    """The filter of `piece` told the blocks it draws, the view's
    exaggeration and how large the markers are drawn; made again when one of
    them moved."""
    well_filter = piece["filter"]
    if selectors != piece["selectors"]:
        well_filter.Selectors = list(selectors) or [SENTINEL_NO_BLOCKS]
    if z_scale != piece["z_scale"]:
        well_filter.VerticalExaggeration = z_scale
    if scale != piece["marker_scale"] and well_filter.GetProperty("MarkerScale") is not None:
        well_filter.MarkerScale = scale
    if (selectors, z_scale, scale) != (piece["selectors"], piece["z_scale"], piece["marker_scale"]):
        # made now: what reads its blocks before the next frame (the cursor) finds those of this selection
        well_filter.UpdatePipeline()
    piece["selectors"], piece["z_scale"], piece["marker_scale"] = selectors, z_scale, scale


def blank(piece):
    """`piece` drawing nothing until it is told again: the blocks of another
    assembly are none of the last one's."""
    piece["filter"].Selectors = [SENTINEL_NO_BLOCKS]
    if piece.get("graph_filter") is not None:
        piece["graph_filter"].GraphSelectors = [SENTINEL_NO_BLOCKS]
    piece["rep"].Visibility = 0
    graphs.graph_reps_gone(piece)
    piece.update(selectors=(), worn=None, blocks_key=None, blocks={}, graph_settings=None, parts_key=None,
                 faces=False)


def release(piece, view_id):
    """The filters, the representation and the graphs' extracts of the
    view's `piece` released."""
    graphs.graph_reps_gone(piece)
    for proxy in (piece["rep"], piece["filter"], piece.get("graph_filter")):
        if proxy is None:
            continue
        try:
            pvsimple.Delete(proxy)
        except Exception as exc:
            print(f"[fespp] log tracks ({view_id}): the filter not released ({exc})", flush=True)



def made_blocks(piece):
    """{selector: the blocks the filter of `piece` last made of it} — a
    log's tube, the markers of a marker frame —, read again when its output
    changed."""
    if not piece or not piece["selectors"]:
        return {}
    output = piece["filter"].GetClientSideObject().GetOutputDataObject(0)
    if output is None:
        return {}
    key = (output.GetMTime(), piece["selectors"])
    if piece["blocks_key"] != key:
        assembly = output.GetDataAssembly()
        piece["blocks_key"] = key
        piece["blocks"] = {selector: [output.GetPartition(index, 0)
                                      for index in graphs.indices_at(assembly, selector, ordered=True)
                                      if output.GetNumberOfPartitions(index) and output.GetPartition(index, 0) is not None]
                           for selector in piece["selectors"]}
    return piece["blocks"]


# ---- the representation of the tubes and the markers ------------------------------------

def composite_style(scene):
    """The style the scene's composite draws in, "Surface" when it says
    none."""
    main = scene.main_rep if scene is not None else None
    held_style = main.SMProxy.GetProperty("Representation") if main is not None else None
    return (held_style.GetElement(0) if held_style is not None and held_style.GetNumberOfElements() else "") or "Surface"


def dress_colours(rep, scene, drawn, selectors, named, marker_lut):
    """`rep` draws the blocks `selectors`, each painted by its property with
    the view's table of it — a property of codes by the representation's
    own road, which alone applies an indexed table, a second one by its
    table of steps —, the markers `named` by their name, `marker_lut`."""
    if rep.GetProperty("Assembly") is not None:
        rep.Assembly = "Assembly"
    rep.BlockSelectors = selectors or [SENTINEL_NO_BLOCKS]
    rep.SMProxy.UpdateProperty("BlockSelectors", 1)
    coloured = [(selector, drawn[selector]) for selector in selectors
                if drawn[selector].color_array and selector not in named]
    anchor = next((entry for _selector, entry in coloured if entry.categories), coloured[0][1] if coloured else None)
    # the markers' table is painted by code: it anchors the representation unless a log of codes does
    markers_anchor = bool(named) and (anchor is None or not anchor.categories)
    triplets, tables = [], []
    for selector, entry in coloured:
        lut = scene.scoped_lut(entry.color_array)
        if entry.categories and (markers_anchor or (entry.assoc, entry.color_array) != (anchor.assoc,
                                                                                          anchor.color_array)):
            lut = scene.stepped_table(entry.color_array, lut)
        triplets += [selector, "1" if entry.assoc == "CELLS" else "0", entry.color_array]
        tables.append(lut)
    for selector in sorted(named):
        triplets += [selector, "1", MARKER_ID]
        tables.append(marker_lut if markers_anchor else scene.stepped_table(MARKER_ID, marker_lut))
    if rep.GetProperty("BlockColorArrayNames") is not None:
        rep.BlockColorArrayNames = triplets
        rep.SMProxy.UpdateProperty("BlockColorArrayNames", 1)
    block_tables = rep.SMProxy.GetProperty("BlockLookupTables")
    if block_tables is not None:
        block_tables.RemoveAllProxies()
        for lut in tables:
            block_tables.AddProxy(lut.SMProxy)
        rep.SMProxy.UpdateProperty("BlockLookupTables", 1)
    if markers_anchor:
        rep.ColorArrayName = ["CELLS", MARKER_ID]
        rep.LookupTable = marker_lut
    elif coloured:
        rep.ColorArrayName = [anchor.assoc, anchor.color_array]
        rep.LookupTable = scene.scoped_lut(anchor.color_array)
    else:
        rep.ColorArrayName = ["POINTS", ""]


def dress_look(rep, drawn, selectors, named, style, z_scale):
    """`rep`'s blocks of no property in their solid colour, the translucent
    ones at their opacity, all in the composite's `style`, drawn `z_scale`
    times as tall."""
    if rep.GetProperty("BlockColors") is not None:
        quads = []
        for selector in selectors:
            if drawn[selector].solid_rgb and not drawn[selector].color_array and selector not in named:
                quads += [selector, *(str(channel) for channel in drawn[selector].solid_rgb)]
        rep.BlockColors = quads
    if rep.GetProperty("BlockOpacities") is not None:
        pairs = []
        for selector in selectors:
            opacity = drawn[selector].drawn_opacity()
            if opacity is not None and opacity < 0.999:
                pairs += [selector, str(float(opacity))]
        rep.BlockOpacities = pairs
    rep.Representation = style
    rep.Scale = [1.0, 1.0, z_scale]
    rep.Visibility = 1 if selectors else 0
    rep.SMProxy.UpdateVTKObjects()


def marker_code(dataset):
    """(id, name) of the marker name `dataset` carries (the reader's
    MarkerNameId and MarkerNames), None when it carries none."""
    ids = dataset.GetCellData().GetArray(MARKER_ID) if dataset.GetCellData() is not None else None
    table = dataset.GetFieldData().GetAbstractArray(MARKER_NAMES) if dataset.GetFieldData() is not None else None
    if ids is None or table is None or not ids.GetNumberOfTuples():
        return None
    code = int(ids.GetTuple1(0))
    return (code, str(table.GetValue(code))) if 0 <= code < table.GetNumberOfValues() else None


def marker_names(marks, rows_of, index):
    """({id: marker name}, {marker row: its id}) of the markers `marks`
    stand for (`rows_of(mark)`: its marker rows), read on their blocks
    (`index`, engine/blockscope/assembly_index): marker by marker, each row
    its colour; a set whose markers are no rows, as one."""
    datasets = (lambda path: index.datasets(path)) if index is not None else (lambda _path: ())
    names, code_of = {}, {}
    for mark in marks:
        blocks = ([(row, dataset) for row in rows_of(mark) for dataset, _flat in datasets(row)]
                  or [(None, dataset) for dataset, _flat in datasets(mark)])
        for row, dataset in blocks:
            said = marker_code(dataset)
            if said is None:
                continue
            names[said[0]] = said[1]
            if row is not None:
                code_of[row] = said[0]
    return names, code_of


def marker_table(scene, marks, rows_of, index, colours_of):
    """The view's table painting the markers of `marks` by name (marker_names:
    `rows_of`, `index`), each name its colour (`colours_of(names)`: {name:
    "#rrggbb"}); (table, what it holds, {marker row: its colour}) — (None,
    (), {}) when they carry no name."""
    names, code_of = marker_names(marks, rows_of, index)
    if not names:
        return None, (), {}
    codes = sorted(names)
    colours = colours_of([names[code] for code in codes])
    chips = {row: colours[names[code]] for row, code in code_of.items()}
    lut = scene.scoped_lut(MARKER_ID)
    if lut is None:
        return None, (), {}
    categorical_palette.apply(lut, [{"code": code, "label": names[code]} for code in codes])
    wanted = [channel for code in codes for channel in looks.rgb(colours[names[code]])]
    if categorical_palette.code_colours(lut)[:len(wanted)] != wanted:
        categorical_palette.set_code_colours(lut, wanted)
        lut.SMProxy.UpdateVTKObjects()
    return lut, tuple((code, names[code], colours[names[code]]) for code in codes), chips
