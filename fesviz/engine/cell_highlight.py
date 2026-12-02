"""What lights cells in a view, pure numpy (units/values_highlights): the
matches of a condition on a property ("light the cells where PHIT > 0.2"),
the points along a well path looked up in the grid, and global indices as
the composite ID selection ParaView takes."""
import numpy as np

# `highlight_where` (the assistant's "light the cells where PHIT > 0.2")
# selects the matches one ParaView id each. A selection of several hundred
# thousand ids holds the single-threaded server for seconds and keeps
# hundreds of MB, and the cost grows with the count. The cap keeps a broad
# threshold on a grid of about a million cells (a third of its cells) in
# reach. Above it nothing is selected: the previous highlight is put out, so
# the reply that says so stays true, and the count is given instead.
HIGHLIGHT_MAX_IDS = 500_000


def highlight_plan(values, ghost, lo, hi, limit=None):
    """What `highlight_where` lights, from the property's values over the
    node's blocks (global index order): {idx, count, total, valid,
    too_many}. A cell matches when its value is within [lo, hi] (None = an
    open bound); NaN never does, nor a cell its ghost array flags (an
    inactive cell's 0.0 fill). `valid` = the cells that carry a value. Past
    `limit` matches (HIGHLIGHT_MAX_IDS when None), `idx` is None and
    `too_many` the limit. No Python loop over the cells."""
    limit = HIGHLIGHT_MAX_IDS if limit is None else limit
    cell_values = np.asarray(values, dtype=float)
    valid = ~np.isnan(cell_values)
    if ghost is not None:
        ghost_flags = np.asarray(ghost)
        valid &= ((np.nan_to_num(ghost_flags, nan=0.0) == 0) if ghost_flags.dtype.kind == "f"
                  else (ghost_flags == 0))
    matches = valid.copy()
    if lo is not None:
        matches &= cell_values >= lo
    if hi is not None:
        matches &= cell_values <= hi
    count = int(np.count_nonzero(matches))
    out = {"count": count, "total": int(cell_values.shape[0]), "valid": int(np.count_nonzero(valid)),
           "too_many": 0, "idx": None}
    if count > limit:
        out["too_many"] = int(limit)
    else:
        out["idx"] = np.flatnonzero(matches)
    return out


def well_path_samples(points, step=1.0, cap=20000):
    """Points `step` apart along the polyline `points` ((n, 3)), the last
    one included — where a trajectory is looked up in the grid, cell by
    cell (well_cells_where). At most `cap` of them: the step grows on a
    long path."""
    path_points = np.asarray(points, dtype=float).reshape(-1, 3)
    if len(path_points) < 2:
        return path_points
    segments = np.linalg.norm(np.diff(path_points, axis=0), axis=1)
    along = np.concatenate([[0.0], np.cumsum(segments)])
    length = float(along[-1])
    if length <= 0.0:
        return path_points[:1]
    step = max(float(step), length / float(cap))
    sampled_at = np.append(np.arange(0.0, length, step), length)
    return np.column_stack([np.interp(sampled_at, along, path_points[:, axis]) for axis in range(3)])


def composite_id_triplets(sizes, flats, indices):
    """GLOBAL indices (cumulative over blocks of `sizes` elements, the Values
    table's index column) as the flat [flat_index, 0, local_id, ...] list a
    composite ID selection takes; a block without a flat index (-1) is
    skipped. One searchsorted per block — `_select_ids` walks every id of
    every block in Python, fine for a page of the Values table."""
    sorted_ids = np.unique(np.asarray(indices, dtype=np.int64))
    parts, start = [], 0
    for size, flat in zip(sizes, flats):
        end = start + int(size)
        if flat >= 0:
            first, last = np.searchsorted(sorted_ids, [start, end])
            if last > first:
                triplets = np.zeros((last - first, 3), dtype=np.int64)
                triplets[:, 0] = flat
                triplets[:, 2] = sorted_ids[first:last] - start
                parts.append(triplets.ravel())
        start = end
    return np.concatenate(parts) if parts else np.zeros(0, dtype=np.int64)
