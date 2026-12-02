"""The selection of the Statistics view and its kind tabs, read off what they
are given: an item's key, the selection normalised, the item a gesture names,
a kind tab's first state, the tabs the chips make and the items of one, the X
and the Y of a tab's cross-plot and the axes its panel is seeded with."""
from fesviz.app.core.state_registry import COMPARE_DIST_OPTS
from fesviz.engine import compare_dispatch
from fesviz.engine import compare_matrix
from fesviz.engine import crossplot_dispatch


def item_key(item):
    """An item's key: its property at its realization and time step."""
    return compare_dispatch.item_key(item.get("path"), item.get("real"), item.get("ts"))


def normalised(raw_items):
    """The selection `raw_items` (`ui_compare_items`), normalised: a
    client-edited real / ts may arrive as a float or a string. `pinned` marks
    a copy the reader pinned beside its source (its realization / time step
    are fixed)."""
    items = []
    for item in raw_items:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        real, time_step = item.get("real"), item.get("ts")
        items.append({"path": item["path"],
                      "real": int(real) if real is not None else None,
                      "ts": int(time_step) if time_step is not None else None,
                      "uid": str(item.get("uid") or ""),
                      "pinned": bool(item.get("pinned"))})
    return items


def index_of(items, ref):
    """The index of the item a widget event names: its uid, else the FIRST
    item carrying that item key (a client that sends no uid, such as the test
    harness, names an item by its key); None when none is."""
    ref = str(ref or "")
    if not ref:
        return None
    for index, item in enumerate(items):
        if item.get("uid") and item["uid"] == ref:
            return index
    for index, item in enumerate(items):
        if item_key(item) == ref:
            return index
    return None


def new_kind_state():
    """A kind tab's state as it starts: no baseline, the selection's order,
    every metric, no cross-plot axis picked, the histogram's default options."""
    return {"baseline": "", "sort_key": "", "sort_asc": True,
            "visible_metrics": list(compare_matrix._METRIC_KEYS),
            "xplot_x": "", "xplot_y": "",
            "dist_opts": dict(COMPARE_DIST_OPTS)}


def chip_kind(chip):
    """The kind tab a chip is shown under."""
    return chip.get("kind") or compare_dispatch.NO_KIND


def kind_tabs(chips):
    """[{kind, count}] in first-appearance order — the tabs."""
    kinds = []
    for chip in chips:
        kind = chip_kind(chip)
        hit = next((tab for tab in kinds if tab["kind"] == kind), None)
        if hit is None:
            kinds.append({"kind": kind, "count": 1})
        else:
            hit["count"] += 1
    return kinds


def kind_items(items, chips, kind):
    """The items of one kind, with their chips matched by position, by
    key should the two lists ever disagree in length."""
    if len(chips) == len(items):
        pairs = list(zip(items, chips))
    else:
        by_key = {chip.get("key"): chip for chip in chips}
        pairs = [(item, by_key.get(item_key(item)) or {}) for item in items]
    return [item for item, chip in pairs if chip_kind(chip) == kind]


def xplot_pair(tab, uids):
    """The uids of the X and the Y of a tab's cross-plot among the rows
    `uids`, never the same row: the ones the tab (its state) picked, else its
    baseline, or the first row, and the next one; "" for none."""
    x_uid = next((uid for uid in (tab.get("xplot_x"), tab["baseline"]) if uid in uids), uids[0] if uids else "")
    y_uid = tab.get("xplot_y")
    if y_uid not in uids or y_uid == x_uid:
        y_uid = next((uid for uid in uids if uid != x_uid), "")
    return x_uid, y_uid


def xplot_axes(seeds):
    """The axes of a cross-plot panel, {x, xreal, xts, ys}, as `seeds` give
    them (engine/compare_dispatch.xplot_seeds)."""
    return {"x": seeds.get("x") or None,
            "xreal": seeds.get("xreal"), "xts": seeds.get("xts"),
            "ys": [crossplot_dispatch.y_entry(entry) for entry in (seeds.get("ys") or [])]}
