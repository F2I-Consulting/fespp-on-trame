"""What the Colormap card shows, computed from what it is given: plain
functions, no state, no session."""
import re


def component_of(value):
    """The component a choice names (an integer), None for the magnitude —
    the default: "", None, "magnitude" or what is no integer."""
    try:
        if value not in (None, "", "magnitude"):
            return int(value)
    except (TypeError, ValueError):
        return None
    return None


def graph_nodes(colors, opacities, table_range, data_range, below, above):
    """The graph's colour and opacity nodes over the DATA range, its axis:
    the table's own `colors` and `opacities` over its range (`table_range`),
    and flat BANDS (colour + opacity, `below` and `above` as (rgb, alpha))
    out to the data's ends. The band nodes are decorations: stripped on the
    way back (units/colormap, `apply_cmap_nodes`), they never reach the
    table. Returns (colors, opacities, graph_low, graph_high)."""
    low, high = table_range
    graph_low, graph_high = min(data_range[0], low), max(data_range[1], high)
    # The band's inner node sits 1e-4 of the axis outside the core —
    # sub-pixel on the graph, but clearly beyond the 1e-5 strip
    # tolerance of `apply_cmap_nodes` (a node inside that tolerance
    # would be written to the table and re-decorated: endless loop).
    tiny = ((graph_high - graph_low) or 1.0) * 1e-4
    colors, opacities = list(colors), list(opacities)
    if graph_low < low - tiny:
        colors = [[graph_low, below[0]], [low - tiny, below[0]]] + colors
        opacities = [[graph_low, below[1]], [low - tiny, below[1]]] + opacities
    if graph_high > high + tiny:
        colors = colors + [[high + tiny, above[0]], [graph_high, above[0]]]
        opacities = opacities + [[high + tiny, above[1]], [graph_high, above[1]]]
    return colors, opacities, graph_low, graph_high


def series_flags(kind, name, steps):
    """(is_ts, is_mr) of the array `name` of a node of kind `kind`, the
    session holding `steps` time steps: a time series by its kind, or any
    array but a plain property's while there are time steps; a
    multi-realization property by its kind or its name's `_real_<n>`."""
    is_mr = (kind in ("MultiRealization", "MultiRealizationTimeSeries")
             or bool(re.search(r"_real_\d+$", name)))
    is_ts = (kind in ("TimeSeries", "MultiRealizationTimeSeries")
             or (kind not in ("ContinuousProperty", "DiscreteProperty") and steps > 1))
    return is_ts, is_mr


def hide_nan_box(on=False, ok=False, why=""):
    """What "Hide NaN cells" shows with no grid's mask to count: checked
    (`on`), possible (`ok`), else `why` not."""
    return {"hide_nan": on, "hide_nan_auto": False, "hide_nan_hidden": None, "hide_nan_ok": ok, "hide_nan_why": why}


def coded_entry(scene, name):
    """The block entry of the scene painted by code with `name`, else None:
    the card then edits its categories, not a ramp."""
    if scene is None:
        return None
    for entry in scene.block_state.values():
        if entry.color_array == name and entry.categories:
            return entry
    return None
