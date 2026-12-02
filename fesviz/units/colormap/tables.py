"""What the Colormap card reads and writes on a colour table: ParaView's
colour transfer function of an array (`lut`) and its opacity function
(`pwf`), as plain functions of the proxies they are given."""
import math

# the out-of-range opacities (the alpha byte of the below / above colours)
# are emulated as boundary points of the opacity function, this fraction of
# the table's span outside its range
EDGE = 0.001

# what the session file keeps of a colour table, written back raw
SESSION_LUT_PROPS = (
    "RGBPoints", "ColorSpace", "UseLogScale", "AutomaticRescaleRangeMode",
    "UseBelowRangeColor", "BelowRangeColor", "UseAboveRangeColor",
    "AboveRangeColor", "NanColor", "NanOpacity", "EnableOpacityMapping",
    "VectorMode", "VectorComponent", "IndexedLookup", "Annotations",
    "IndexedColors", "IndexedOpacities")


def hex_of(rgb):
    """'#rrggbb' of [r, g, b] in 0..1; black for what is no colour."""
    try:
        return "#%02x%02x%02x" % tuple(
            min(255, max(0, round(float(channel) * 255))) for channel in list(rgb)[:3])
    except Exception:
        return "#000000"


def rgb_of(hex_text):
    """[r, g, b] in 0..1 of '#rrggbb'; black for a shorter text."""
    digits = (hex_text or "").lstrip("#")
    if len(digits) < 6:
        return [0.0, 0.0, 0.0]
    return [int(digits[start:start + 2], 16) / 255.0 for start in (0, 2, 4)]


def lut_range(lut):
    """(low, high) of a colour table: its first and last colour nodes; (0, 1)
    with fewer than two."""
    points = list(lut.RGBPoints or [])
    if len(points) >= 8:
        return float(points[0]), float(points[-4])
    return 0.0, 1.0


def color_nodes(points):
    """[[x, [r, g, b]], ...] of a table's flat RGBPoints."""
    return [[float(points[at]), [float(points[at + 1]), float(points[at + 2]), float(points[at + 3])]]
            for at in range(0, len(points) - 3, 4)]


def out_of_range_rgb(lut, colors):
    """(below, above): the EFFECTIVE out-of-range colours (the card's
    swatches) — the table's explicit below / above colour when set, else its
    first / last stop (what VTK's clamp renders); `colors` its colour nodes
    ([[x, [r, g, b]], ...])."""
    below = (list(lut.BelowRangeColor) if int(getattr(lut, "UseBelowRangeColor", 0) or 0)
             else (colors[0][1] if colors else [0, 0, 0]))
    above = (list(lut.AboveRangeColor) if int(getattr(lut, "UseAboveRangeColor", 0) or 0)
             else (colors[-1][1] if colors else [1, 1, 1]))
    return below, above


def node_positions(lut):
    """The positions of the table's colour nodes, in order."""
    points = list(lut.RGBPoints or [])
    return [float(points[at]) for at in range(0, len(points) - 3, 4)]


def set_node_positions(lut, positions):
    """The table's colour nodes moved to `positions`, in order; a node
    `positions` does not reach stays."""
    points = list(lut.RGBPoints or [])
    for index, at in enumerate(range(0, len(points) - 3, 4)):
        if index < len(positions):
            points[at] = float(positions[index])
    lut.RGBPoints = points


def exp_remap(lut, steepness=3.0):
    """'Exponential' scale: re-space the colour nodes so the colour
    variation crowds toward the MAX — the mirror of the native log scale,
    which crowds it toward the min. Returns the original positions
    (restored when leaving the mode)."""
    positions = node_positions(lut)
    if len(positions) < 2:
        return positions
    low, high = positions[0], positions[-1]
    span = (high - low) or 1.0
    denominator = math.exp(steepness) - 1.0
    set_node_positions(lut, [high - span * (math.exp(steepness * (1.0 - (at - low) / span)) - 1.0) / denominator
                             for at in positions])
    return positions


def core_opacity_nodes(pwf, low, high):
    """The user's opacity curve WITHOUT the boundary points: only the
    opacity function's points inside the table's range [low, high]."""
    try:
        points = list(pwf.Points or []) if pwf is not None else []
    except Exception:
        points = []
    margin = ((high - low) or 1.0) * EDGE * 0.5
    curve = [[float(points[at]), float(points[at + 1])] for at in range(0, len(points) - 3, 4)
             if low - margin <= float(points[at]) <= high + margin]
    if not curve:
        return [[low, 1.0], [high, 1.0]]
    # the curve spans the whole table: a curve stopping short of an end
    # (one node left, the opacity function on another range than the
    # table) would draw the graph in the table's first colour alone
    if curve[0][0] > low + margin:
        curve.insert(0, [low, curve[0][1]])
    if curve[-1][0] < high - margin:
        curve.append([high, curve[-1][1]])
    return curve


def opacity_points(table_range, edges, curve):
    """The opacity function's flat points: the below boundary, the user's
    `curve` ([[x, opacity], ...]), the above boundary — an out-of-range
    opacity (`edges` {"below", "above"}) at full opacity has no point."""
    low, high = table_range
    span = (high - low) or 1.0
    points = []
    if edges["below"] < 0.999:
        points += [low - span * EDGE, edges["below"], 0.5, 0.0]
    for position, opacity in curve:
        points += [float(position), float(opacity), 0.5, 0.0]
    if edges["above"] < 0.999:
        points += [high + span * EDGE, edges["above"], 0.5, 0.0]
    return points


def points_equal(first, second):
    """Whether two flat lists hold the same numbers, to a relative 1e-9."""
    if len(first) != len(second):
        return False
    return all(abs(float(one) - float(other)) <= 1e-9 * (1.0 + abs(float(one)))
               for one, other in zip(first, second))


def find_scalar_bar(lut, pv_view):
    """The view's scalar bar bound to `lut`, WITHOUT creating one
    (pvsimple.GetScalarBar creates a visible representation as a side
    effect); None when it has none."""
    if pv_view is None or lut is None:
        return None
    try:
        for shown in pv_view.Representations:
            if (shown.GetXMLName() == "ScalarBarWidgetRepresentation"
                    and getattr(shown, "LookupTable", None) is not None
                    and shown.LookupTable.GetGlobalIDAsString() == lut.GetGlobalIDAsString()):
                return shown
    except Exception:
        pass
    return None


def proxy_props(proxy, names):
    """{name: [its elements]} of the properties `names` the proxy has."""
    values = {}
    for name in names:
        prop = proxy.SMProxy.GetProperty(name) if proxy is not None else None
        if prop is not None:
            values[name] = [prop.GetElement(index) for index in range(prop.GetNumberOfElements())]
    return values


def write_proxy_props(proxy, values):
    """The properties `values` ({name: [elements]}) written back on the
    proxy, a property it lacks left out, then the proxy updated."""
    for name, elements in (values or {}).items():
        prop = proxy.SMProxy.GetProperty(name)
        if prop is None:
            continue
        try:
            prop.SetNumberOfElements(len(elements))
            for index, element in enumerate(elements):
                prop.SetElement(index, element)
        except Exception as exc:
            print(f"[fespp] session color table {name}:", exc, flush=True)
    proxy.UpdateVTKObjects()


def preset_name(preset, known):
    """The name ParaView knows `preset` by among `known` (the session's
    preset names): as given, else without its parenthesised origin
    ("Viridis (matplotlib)" is "Viridis" in ParaView 6, and the assistant's
    words still say the former), else the same name in another case; ""
    when ParaView has no such table. Unjudged (as given) while `known` is
    empty: the session's preset list is not read yet."""
    if not known or preset in known:
        return preset
    by_lower = {name.lower(): name for name in known}
    short = preset.split(" (")[0].strip()
    for candidate in (short, preset):
        if candidate in known:
            return candidate
        if candidate.lower() in by_lower:
            return by_lower[candidate.lower()]
    return ""
