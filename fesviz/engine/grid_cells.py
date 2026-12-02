"""The cells that have a volume, and what is read off them: the
representations made of such cells (an IJK grid, an unstructured grid, a
cell sub-representation, a blocked wellbore), their properties picked by
kind (porosity, net-to-gross, water saturation, a region), each cell's
volume and centre depth, and the block those cells are read from. The
Statistics view weighs its means with them (engine/cell_weights)."""
from fesviz.engine import pwls_kinds, stats_dispatch, welllog_dispatch
from fesviz.engine.blockscope import assembly_index

# what has cells with a volume: the grids, a cell sub-representation, the
# blocked wellbore (its cells are the grid's, mirrored with the properties)
GRIDS = ("IjkGrid", "UnstructuredGrid", "Sub", "BlockedWellbore")
KIND_LABEL = {"IjkGrid": "IJK grid", "UnstructuredGrid": "unstructured grid",
              "Sub": "sub-representation", "BlockedWellbore": "blocked wellbore"}
INTEGER_TYPES = ("DiscreteProperty", "CategoricalProperty")

# what to look for, by kind (PWLS ancestry) then by word in the kind or title
TARGETS = {
    "poro": ("porosity", ("poro", "phi")),
    "ntg": ("net to gross ratio", ("ntg", "net to gross", "net_to_gross", "netgross", "net/gross")),
    "sw": ("water saturation", ("swat", "sw", "water sat")),
}
REGION_WORDS = ("zone", "region", "fault", "block", "segment", "facies", "unit", "layer", "fluid")


def _numpy():
    import numpy as np
    return np


def fraction_factor(unit):
    """A property declared in a percentage unit (%, p.u.) is read as a
    fraction — node_kinds holds the vocabulary."""
    from fesviz.engine import node_kinds
    return node_kinds.percent_factor(unit)


def property_choices(state, tree, rep_path):
    """``[{path, title, kind, unit, type}]`` — the loaded properties of the
    grid, and the derived ones defined on it (a pay flag from the cutoffs
    is a net-to-gross)."""
    out = []
    for p in list(getattr(state, "ui_loaded_array_paths", None) or []):
        if stats_dispatch._rep_path_for_array_path(tree, p) != rep_path:
            continue
        nid = tree.find_node_id(p)
        if nid is None:
            continue
        out.append({
            "path": p,
            "title": stats_dispatch._title_and_kind(tree, p)[0] or p,
            "kind": welllog_dispatch._attr(tree, nid, "propertyKind"),
            "unit": welllog_dispatch._attr(tree, nid, "uom"),
            # the value type: the plugin's propType on synthetic nodes, the
            # node's own class (DiscreteProperty…) on a plain property
            "type": tree.find_prop_type(nid) or tree.find_type(nid) or "",
        })
    try:
        from fesviz.engine import derived_props
        store = derived_props.get_store()
        for d in (store._defs.values() if store is not None else []):
            if d.get("rep_path") != rep_path or d.get("stale"):
                continue
            out.append({
                "path": derived_props.path_for(d["rep_path"], d["name"]),
                "title": f"{d['name']} (derived)", "kind": "",
                "unit": d.get("uom") or "", "type": d.get("prop_kind") or "",
                # what the recipe IS: a per-cell percentile across the
                # realizations cannot be cubed into a percentile of the
                # volume, and the card has to say so
                "derived_type": d.get("type", "expr"),
                "quantile": d.get("quantile"),
            })
    except Exception:
        pass
    return out


def _matches(prop, target_kind, words):
    kind = prop.get("kind") or ""
    if kind:
        rel = pwls_kinds.relation(kind, target_kind)
        if rel is not None and rel[1] in ("same", "a under b"):
            return True
    hay = f"{kind} {prop.get('title') or ''}".lower()
    return any(w in hay for w in words)


def auto_pick(props):
    """``{poro, ntg, sw, region}`` — a path or None each, from the kinds
    first (a total porosity IS a porosity), the titles second."""
    picks = {}
    for key, (target_kind, words) in TARGETS.items():
        picks[key] = next((p["path"] for p in props if _matches(p, target_kind, words)), None)
    picks["region"] = next(
        (p["path"] for p in props
         if (p.get("type") or "") in INTEGER_TYPES
         and any(w in (p.get("title") or "").lower() for w in REGION_WORDS)), None)
    return picks


def geometry(dataset):
    """``(volumes, centre_z)`` of EVERY cell of the dataset, index-aligned
    with its property arrays — VTK's cell size filter for the volumes (a
    hexahedron's, with the cell's own orientation), the mean of each cell's
    points for the centre. Not `vtkCellCenters`: it drops the blanked cells,
    so its centres would not line up with the property arrays. A hidden
    cell (ghost bit 32) gets a NaN volume: it is no rock."""
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkFiltersVerdict import vtkCellSizeFilter
    np = _numpy()
    n = dataset.GetNumberOfCells()
    f = vtkCellSizeFilter()
    f.SetInputData(dataset)
    f.ComputeVolumeOn()
    f.ComputeAreaOff()
    f.ComputeLengthOff()
    f.ComputeVertexCountOff()
    f.Update()
    vol = np.array(vtk_to_numpy(f.GetOutput().GetCellData().GetArray("Volume")), float)
    if len(vol) != n:
        vol = np.full(n, np.nan)
    ghost = dataset.GetCellData().GetArray("vtkGhostType")
    if ghost is not None and ghost.GetNumberOfTuples() == n:
        hidden = (np.array(vtk_to_numpy(ghost)).astype(int) & 32) != 0
        vol = np.where(hidden, np.nan, vol)
    zc = np.full(n, np.nan)
    if dataset.IsA("vtkStructuredGrid"):
        # a lattice: a cell's centre is the mean of its eight corners, read
        # in the grid's own order (i fastest)
        e = dataset.GetExtent()
        ni, nj, nk = e[1] - e[0], e[3] - e[2], e[5] - e[4]
        z = np.array(vtk_to_numpy(dataset.GetPoints().GetData()), float)[:, 2]
        if ni > 0 and nj > 0 and nk > 0 and len(z) == (ni + 1) * (nj + 1) * (nk + 1):
            z = z.reshape(nk + 1, nj + 1, ni + 1)
            zc = sum(z[a:a + nk, b:b + nj, c:c + ni]
                     for a in (0, 1) for b in (0, 1) for c in (0, 1)).ravel() / 8.0
        return vol, zc
    try:
        cells = dataset.GetCells()
        conn = np.array(vtk_to_numpy(cells.GetConnectivityArray()), dtype=np.int64)
        offs = np.array(vtk_to_numpy(cells.GetOffsetsArray()), dtype=np.int64)
        zpts = np.array(vtk_to_numpy(dataset.GetPoints().GetData()), float)[:, 2]
        sizes = np.diff(offs)
        if len(sizes) == n and len(conn):
            sums = np.add.reduceat(zpts[conn], np.minimum(offs[:-1], len(conn) - 1))
            with np.errstate(invalid="ignore", divide="ignore"):
                zc = np.where(sizes > 0, sums / np.maximum(sizes, 1), np.nan)
    except Exception:
        pass
    return vol, zc


def largest_block(shared_source, selector):
    """The biggest leaf (most cells) under `selector` on the reader's
    output. `welllog_dispatch._fetch_block` hands back the FIRST leaf with
    points, which under a grid's selector can be the few cells of a blocked
    wellbore rather than the grid's."""
    from paraview import servermanager as sm
    from paraview import simple as pvsimple
    eb, best = None, None
    try:
        eb = pvsimple.ExtractBlock(Input=shared_source)
        try:
            eb.Assembly = "Assembly"
        except Exception:
            pass
        eb.Selectors = [selector]
        eb.UpdatePipeline()
        data = sm.Fetch(eb)
        if data is None:
            return None
        it = data.NewIterator() if hasattr(data, "NewIterator") else None
        if it is None:
            return data if data.GetNumberOfCells() else None
        it.InitTraversal()
        while not it.IsDoneWithTraversal():
            leaf = it.GetCurrentDataObject()
            n = getattr(leaf, "GetNumberOfCells", lambda: 0)() if leaf is not None else 0
            if n and (best is None or n > best.GetNumberOfCells()):
                best = leaf
            it.GoToNextItem()
        return best
    except Exception:
        return None
    finally:
        if eb is not None:
            try:
                pvsimple.Delete(eb)
            except Exception:
                pass


def block_of(state, tree, source_registry, rep_path, anchor):
    """The representation's cells: its own block on the reader's output (a
    grid, a sub-representation, a blocked wellbore — no property needed,
    GRV alone then), else the dataset one of its properties indexes. The
    block first: a property a blocked wellbore mirrors resolves, through
    the property route, to the wellbore's cells, not the grid's."""
    try:
        shared = source_registry.shared_source()
    except Exception:
        shared = None
    ds = largest_block(shared, rep_path) if shared is not None else None
    if ds is not None and ds.GetNumberOfCells():
        return ds
    if anchor is None:
        return None
    return dataset_of(state, source_registry, tree, anchor, rep_path)


def dataset_of(state, source_registry, tree, array_path, rep_path):
    """The rep's inner dataset — the one the property's values index."""
    title = stats_dispatch._title_and_kind(tree, array_path)[0] or ""
    source, _name = stats_dispatch._original_source_and_name(
        state, source_registry, tree, array_path, rep_path, "", title)
    if source is None:
        return None
    try:
        source.UpdatePipeline()
        client = source.GetClientSideObject()
        out = client.GetOutputDataObject(0) if client else None
        return assembly_index.inner(out)
    except Exception:
        return None
