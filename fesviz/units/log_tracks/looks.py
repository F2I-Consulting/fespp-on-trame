"""How the wells look and are said in a 3D view: colours, ranges and scales,
the camera's screen, sizes on screen, the journal's and the cursor's words.
Pure functions of what they are given."""
import math

import numpy as np

from fesviz.engine.utils import numfmt
from fesviz.engine.utils.color_palette import color_for_index
from fesviz.units.log_tracks.menus import CURVE

#: the rails' colour: the track's edges, as the 2D log view's tracks have
RAIL_COLOUR = (0.75, 0.75, 0.75)


def rgb(colour):
    """[r, g, b] in 0..1 of "#rrggbb"."""
    return [int(colour[start:start + 2], 16) / 255.0 for start in (1, 3, 5)]


def named_colours(items):
    """{name: "#rrggbb"} of the `items` ({name, color}) that have both, the
    first of each name kept."""
    out = {}
    for item in items:
        if item.get("name") and item.get("color"):
            out.setdefault(item["name"], str(item["color"])[:7])
    return out


def ranked_colours(known, names):
    """`known` ({name: colour}) and, for each of `names` it lacks, the colour
    of its rank after them."""
    out = dict(known)
    rank = len(out)
    for name in names:
        if name not in out:
            out[name] = color_for_index(rank)[:7]
            rank += 1
    return out


def worn_of(drawn, selectors):
    """What the blocks `selectors` of `drawn` ({selector: its entry}) are
    dressed in: their array, its association, their codes, their colour and
    their opacity."""
    return tuple((selector, drawn[selector].color_array, drawn[selector].assoc, repr(drawn[selector].categories),
                  drawn[selector].solid_rgb, drawn[selector].drawn_opacity()) for selector in selectors)


def spans_by_kind(wanted, kind_of):
    """({selector: its property kind}, {kind: (least, largest value)}) of the
    logs `wanted` ({selector: (stamp, array, rings, of codes)}): one scale
    and one range for the logs of one kind (`kind_of(selector)`)."""
    kinds, spans = {}, {}
    for selector, (_stamp, _array, rings, _steps) in wanted.items():
        kind = kinds[selector] = kind_of(selector)
        values, gap = rings[1], rings[2]
        if (~gap).any():
            low, high = float(values[~gap].min()), float(values[~gap].max())
            had = spans.get(kind)
            spans[kind] = (low, high) if had is None else (min(had[0], low), max(had[1], high))
    return kinds, spans


def graph_settings(wanted, kinds, spans, width, z_scale, screen):
    """What the graphs' filter is told of the logs `wanted`: (their
    selectors, those of codes, how far each kind stands off the hole at
    most, the width, the exaggeration, their data's stamps, the `screen`
    they face — None while no graph faces it)."""
    selectors = tuple(sorted(wanted))
    extents = tuple((selector, max(abs(value) for value in spans.get(kinds[selector], (0.0, 0.0))))
                    for selector in selectors)
    return (selectors, tuple(selector for selector in selectors if wanted[selector][3]), extents, width, z_scale,
            tuple(wanted[selector][0] for selector in selectors), screen)


def graph_blocks(at, entry, curve_rgb, gaps_rgb):
    """(the blocks shown, their colours as BlockColors) of the graph of a log
    (`entry`) at `at`, its node in the graph's extract: its strip unless it
    is a curve or holds no value, its curve in `curve_rgb`, its rails and
    its scale in grey unless it holds no value, and the stretches of hole
    without a value in `gaps_rgb` when they are drawn (None: they are not)."""
    shown = ([f"{at}/strip"] if entry["mode"] != CURVE and not entry["void"] else []) + [f"{at}/curve"]
    quads = [f"{at}/curve", *(str(channel) for channel in curve_rgb)]
    if not entry["void"]:
        shown += [f"{at}/rails", f"{at}/scale"]
        quads += [f"{at}/rails", *(str(channel) for channel in RAIL_COLOUR),
                  f"{at}/scale", *(str(channel) for channel in RAIL_COLOUR)]
    if gaps_rgb is not None:
        shown.append(f"{at}/gaps")
        quads += [f"{at}/gaps", *(str(channel) for channel in gaps_rgb)]
    return shown, quads


def curve_arrays(logs, modes):
    """(the arrays of the logs drawn as curves, those of the logs drawn by
    value) among `logs`, drawn as `modes` says."""
    curves, valued = set(), set()
    for selector, entry in logs.items():
        if entry.color_array:
            (curves if modes.get(selector) == CURVE else valued).add(entry.color_array)
    return curves, valued


def nearest_samples(tree, logs, well, names, measured_depth, depths_of):
    """{log: [its sample nearest `measured_depth`]} of the logs among `logs`
    titled one of `names` under the wellbore titled `well` (`depths_of(log)`:
    the measured depth of each of its samples, or None)."""
    nearest = {}
    for selector in logs:
        node_id = tree.find_node_id(selector)
        if node_id is None or (tree.find_title(node_id) or "") not in names:
            continue
        wellbore_id = tree.find_parent_node_id_with_type(node_id, "Wellbore")
        if wellbore_id is None or (tree.find_title(wellbore_id) or "") != well:
            continue
        depth = depths_of(selector)
        if depth is not None and len(depth) and not np.isnan(depth).all():
            nearest[selector] = [int(np.nanargmin(np.abs(depth - float(measured_depth))))]
    return nearest


def range_told(values, gap, steps):
    """A log's range as the journal says it: its least and largest values,
    whether it is coloured interval by interval (`steps`), its samples
    without a value (`gap`)."""
    if not (~gap).any():
        return "no value: its hole in the NaN colour"
    least, most = float(values[~gap].min()), float(values[~gap].max())
    return (f"{numfmt.fmt(least)} to {numfmt.fmt(most)}, {'coloured interval by interval, ' if steps else ''}"
            f"{int(gap.sum())} sample(s) without a value")


def scale_text(value, unit):
    """A label of a graph's scale: "0" at the hole, the value a rail stands
    for with its `unit`."""
    return "0" if value == 0.0 else numfmt.fmt(value) + (f" {unit}" if unit else "")


def value_told(value, categories):
    """What the cursor says of a log's `value`: a code by its name
    (`categories`, [{code, label}]), else the number."""
    names = {float(category.get("code")): category.get("label") for category in (categories or ())
             if isinstance(category, dict) and category.get("code") is not None}
    word = names.get(value)
    return f"   {word} (code {numfmt.fmt_int(value)})" if word else f"   {numfmt.fmt(value)}"


def screen_of(pv_view):
    """The camera's (right, direction), as drawn, rounded so that a turn
    of less than half a degree or so lays nothing again; None when the
    camera has no frame."""
    camera = pv_view.GetActiveCamera()
    toward = np.asarray(camera.GetDirectionOfProjection(), float)
    right = np.cross(toward, np.asarray(camera.GetViewUp(), float))
    size = float(np.linalg.norm(right))
    if size < 1e-9:
        return None
    return (tuple(round(float(value), 2) for value in right / size),
            tuple(round(float(value), 2) for value in toward / max(float(np.linalg.norm(toward)), 1e-12)))


def box_diagonal(boxes, z_scale):
    """The diagonal of the box around `boxes` (bounds), drawn `z_scale`
    times as tall."""
    low = np.min([[box[0], box[2], box[4] * z_scale] for box in boxes], axis=0)
    high = np.max([[box[1], box[3], box[5] * z_scale] for box in boxes], axis=0)
    return float(np.linalg.norm(high - low))


def pixel_at(camera, eye, sight, point, height):
    """How long one pixel of a view `height` pixels high is in the data's
    space at `point`, seen by `camera` standing at `eye` and looking along
    `sight`."""
    if camera.GetParallelProjection():
        return 2.0 * float(camera.GetParallelScale()) / height
    ahead = max(float((point - eye) @ sight), 1e-6)
    return 2.0 * math.tan(math.radians(float(camera.GetViewAngle())) / 2.0) * ahead / height
