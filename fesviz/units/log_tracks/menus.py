"""The right-click entries on the wells, in the trees and in a 3D view: how a
log is drawn ("Show as filled graph", "Show as curve", "Show as tube"), the
graphs wider or narrower, the markers larger or smaller, their names written
or taken off. What each entry offers is read from what it is given."""
from fesviz.engine.node_kinds import PROPERTY_KINDS

#: how a log is drawn: a filled graph standing on its hole (the default), its curve alone, a tube
GRAPH, CURVE, TUBE = "graph", "curve", "tube"
#: the entry drawing a log each way
AS = {GRAPH: "log-as-graph", CURVE: "log-as-curve", TUBE: "log-as-tube"}
LARGER, SMALLER = "markers-larger", "markers-smaller"
GRAPHS_LARGER, GRAPHS_SMALLER = "graphs-larger", "graphs-smaller"
NAME_ON, NAME_OFF, NAMES_ON, NAMES_OFF = "marker-name-on", "marker-name-off", "marker-names-on", "marker-names-off"
LABELS = {AS[GRAPH]: "Show as filled graph", AS[CURVE]: "Show as curve", AS[TUBE]: "Show as tube",
          LARGER: "Larger markers", SMALLER: "Smaller markers", GRAPHS_LARGER: "Larger graphs",
          GRAPHS_SMALLER: "Smaller graphs", NAME_ON: "Show name", NAME_OFF: "Hide name", NAMES_ON: "Show names",
          NAMES_OFF: "Hide names"}
#: the rows of markers: a marker set, a marker
MARKER_KINDS = ("MarkerFrame", "Marker", "WellboreMarker")
#: a single marker's row
MARKER_ROWS = ("Marker", "WellboreMarker")


def drawn_as(logs, chosen):
    """{selector: TUBE | CURVE | GRAPH}: how each log of `logs` is drawn —
    the session's choice (`chosen`), a filled graph when there is none."""
    return {selector: chosen.get(selector) if chosen.get(selector) in (TUBE, CURVE, GRAPH) else GRAPH
            for selector in logs}


def mode_entries(channels, drawn_now):
    """The trees' entries on the logs read `channels`, each drawn as
    `drawn_now` says ({path: mode}): the two other ways to draw it, the
    graphs wider or narrower; and the markers larger or smaller."""
    entries = [{"key": key, "label": LABELS[key], "types": list(PROPERTY_KINDS),
                "rows": [path for path in channels if drawn_now[path] != mode]} for mode, key in AS.items()]
    graphs = [path for path in channels if drawn_now[path] != TUBE]
    entries += [{"key": key, "label": LABELS[key], "types": list(PROPERTY_KINDS), "rows": graphs}
                for key in (GRAPHS_LARGER, GRAPHS_SMALLER)]
    entries += [{"key": key, "label": LABELS[key], "types": list(MARKER_KINDS), "when": "loaded"}
                for key in (LARGER, SMALLER)]
    return entries


def name_entries(rows_of, named):
    """The trees' entries writing or taking off the names of a marker, of
    the markers of a set — offered on the rows read: `rows_of` is {row read:
    the markers it stands for}, `named` the markers whose name is written."""
    marks = {row for row, rows in rows_of.items() if rows == [row]}
    sets = {row: rows for row, rows in rows_of.items() if rows != [row]}
    marks.update(mark for rows in sets.values() for mark in rows)
    return [
        {"key": NAME_ON, "label": LABELS[NAME_ON], "types": list(MARKER_ROWS),
         "rows": sorted(path for path in marks if path not in named)},
        {"key": NAME_OFF, "label": LABELS[NAME_OFF], "types": list(MARKER_ROWS),
         "rows": sorted(path for path in marks if path in named)},
        {"key": NAMES_ON, "label": LABELS[NAMES_ON], "types": ["MarkerFrame"],
         "rows": sorted(path for path, rows in sets.items() if any(mark not in named for mark in rows))},
        {"key": NAMES_OFF, "label": LABELS[NAMES_OFF], "types": ["MarkerFrame"],
         "rows": sorted(path for path, rows in sets.items() if any(mark in named for mark in rows))},
    ]


def marker_entries(path, rows, named):
    """The 3D view's menu on the marker or marker set `path` (the markers it
    stands for: `rows`; `named`, those whose name is written): larger,
    smaller, and its names written or taken off."""
    if rows == [path]:
        key = NAME_OFF if path in named else NAME_ON
        names = [(key, LABELS[key])]
    else:
        names = ([(NAMES_ON, LABELS[NAMES_ON])] * any(mark not in named for mark in rows)
                 + [(NAMES_OFF, LABELS[NAMES_OFF])] * any(mark in named for mark in rows))
    return [(LARGER, LABELS[LARGER]), (SMALLER, LABELS[SMALLER])] + names


def log_entries(drawn_now):
    """The 3D view's menu on a log drawn as `drawn_now`: the two other ways
    to draw it, and the graphs wider or narrower unless it is a tube."""
    wide = [(key, LABELS[key]) for key in (GRAPHS_LARGER, GRAPHS_SMALLER)] if drawn_now != TUBE else []
    return [(key, LABELS[key]) for mode, key in AS.items() if mode != drawn_now] + wide
