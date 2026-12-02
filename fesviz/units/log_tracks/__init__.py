"""How the wells are drawn in a 3D view.

Every log — continuous, discrete, categorical — is drawn one of three ways,
chosen in the right-click menu of its row in a tree or of the log itself in
a 3D view ("Show as filled graph", "Show as curve", "Show as tube"; one
choice per log for the session, ``ui_log_modes``, every view follows it):
a FILLED GRAPH standing on its hole by default (built by the plugin's
filter, units/log_tracks/graphs: the trajectory is its zero, a positive
value stands off it on one side, a negative one on the other, the fill
between the hole and the curve in the value's colour, a log of codes
coloured interval by interval), its curve in the colour the 2D log view
gives that log (its chip on the log's row in the trees,
``ui_tree_extra_chips``); a CURVE alone, in that colour; a TUBE. Where a log
holds no value its hole is drawn in the table's NaN colour. Every log wears
the same diverging map (engine/diverging_table): blue negative, white zero,
red positive, over the log's TRUE range — a log of positive values is drawn
in reds only, its bar from its least value to its largest; a log of codes
is painted by code, each code the colour of its value, its bar listing its
codes. The Colormap card changes it from then on, and a table a session
wrote back keeps its colours. The logs of one property kind a view shows are
drawn to ONE scale, as the tracks of the 2D log view are: the largest value
in size among them stands the graph's width off the hole, and their tables
share their range. A log drawn as a curve has no colour bar: its colour is
its name's.

A log frame shows one log at a time, as anywhere else in the app.

The tubes and the markers are drawn by the plugin's filter
(units/log_tracks/filters), the graphs by another one (units/log_tracks/
graphs); the labels, the wellheads' pictograms and the highlighted samples
over them, units/log_tracks/overlays; the right-click entries,
units/log_tracks/menus; colours, ranges and words, units/log_tracks/looks.

What is drawn here leaves the scene's composite (`scene.isolated`, as a grid
drawn by its isolate does: its table and its bar stay). The cursor meets a
filter's block as the block it stands for (`ctx.block_stand_ins`) and reads
the log's value on a graph (`ctx.cursor_probes`, the nearest sample); a
click on either selects the block (`ctx.pick_twins`: the filter keeps the
reader's blocks at their places, cell for cell; a graph stands for its log).

A filled graph wears the view's table of its property, so the Colormap card
and the bar act on it as on the tube. What is drawn here is settled before
each frame the app asks for (the scheduler's flush): an eye, a Z
exaggeration, a domain switch, a tube asked for are all followed there.

A graph's width is the scene's, one for the session (``ui_log_width``, as
drawn), the first one taken from the holes the first graphs stand on, wider
or narrower on demand ("Larger graphs", "Smaller graphs" in the right-click
menus). It stands in the well's curtain, the vertical surface between the
hole and its trace at Z = 0, fixed in the scene; the graph of a well plumb
all along faces the screen instead, as a wellhead's pictogram and name do:
before every render at rest of a view whose camera turned, the filter of the
view's graphs (`fesppWellGraphs_<view>`, apart from the one of its tubes and
markers, which a turn leaves as they are) is told the screen's right again
(the view proxy's StartEvent comes before its pipeline update, so the frame
drawn shows it). The frames of a drag keep the graphs as laid
(`frames.in_drag`, a button down, at any resolution), and the frame at release
lays them; so do the frames of a camera flight ("Center / Zoom the 3D view
on", `camera.FLIGHTS`), laid at the landing.
"""
from fesviz.app.views.camera import FLIGHTS
from fesviz.app.views.frames import drag_ratio, in_drag
from fesviz.engine import log_track, wellhead
from fesviz.engine.state_defaults import z_scale_of
from fesviz.engine.utils import numfmt
from fesviz.units.base import Unit
from fesviz.units.log_tracks import filters, graphs, looks, menus, overlays
from fesviz.units.log_tracks.filters import FILTER
from fesviz.units.log_tracks.graphs import PROBE
from fesviz.units.log_tracks.menus import (AS, CURVE, GRAPH, GRAPHS_LARGER, GRAPHS_SMALLER, LARGER, MARKER_KINDS,
                                           MARKER_ROWS, NAME_OFF, NAME_ON, NAMES_OFF, NAMES_ON, SMALLER, TUBE)

#: how each log is drawn, for the session: {its row's path: TUBE | CURVE}, a filled graph when absent
MODES = "ui_log_modes"
#: the entries this unit adds to the trees' right-click menu, and the colour chips to their rows
#: (app/views/widgets/data_tree)
TREE_EXTRAS, TREE_CHIPS = "ui_tree_extra_actions", "ui_tree_extra_chips"
#: how many times as large as the reader makes them the markers are drawn, for the session; its first value; how
#: much larger or smaller each step makes them, and how far
MARKER_SCALE, MARKER_SCALE_FIRST, MARKER_STEP, MARKER_RANGE = "ui_marker_scale", 2.5, 2.0, (0.5, 500.0)
#: the graphs' width as drawn, for the session, and how much wider or narrower each step makes them
LOG_WIDTH, WIDTH_STEP = "ui_log_width", 1.5
#: the markers whose name is written beside them, for the session (their rows' paths)
MARKER_LABELS = "ui_marker_labels"
#: the samples highlighted on the graphs and tubes, each kind apart: {kind: (where `ctx` holds them, by view; their
#: colour; their source's name)}. Those held (a row of the Values view, a click in the log view) in the 3D
#: selection's colour; the one under the log view's pointer in blue, as its row in the Values view (engine/log_lit)
SAMPLE_MARKS = {"lit": ("log_samples_lit", (1.0, 0.0, 1.0), "fesppLogLit"),
                "cursor": ("log_cursor_lit", (0.082, 0.396, 0.753), "fesppLogCursor")}
#: the logs coloured interval by interval: their codes are no measure between two samples
CODE_KINDS = ("DiscreteProperty", "CategoricalProperty")


class LogTracks(Unit):
    """The server side of the wells drawn in the 3D views — the logs as
    filled graphs, curves or tubes on their hole, the markers, the wellheads'
    pictograms, the graphs' rails and scales, drawn by the plugin's filter
    `EnergisticsWellSymbols` — and of the trees' and the 3D view's
    right-click entries that choose how (the data tree's widget,
    app/views/widgets/data_tree, shows them).

    `core` (app/core/context.Core) gives the shared services: the state,
    `ctx`, the tree, the render scheduler, the wellheads (the selector), the
    app's events and the multi-view. It takes nothing else: what the rest
    of the application calls of it goes through `ctx` (`_wire_hooks`)."""

    # nothing the client calls by name: the menus' entries run through `ctx.context_actions_extra`
    controllers = ()
    # the trees' menus and chips follow what is read and the session's choices
    watches = (("ui_loaded_array_paths ui_loaded_rep_paths ui_log_modes ui_marker_labels", "_tree_entries"),)
    events = (("view_closed", "_forget_view"), ("new_data", "_forget_data"))
    # the entries this unit adds to the trees' right-click menu, the colour chips it adds to their rows
    owned_keys = {"ui_tree_extra_actions": [], "ui_tree_extra_chips": {}}

    def __init__(self, core):
        self.scheduler = core.scheduler
        self.selector = core.selector
        # view -> its filters and what was read of them (units/log_tracks/filters); None with a plugin that has
        # no such filter
        self.pieces = {}
        # view -> {selector: {"stamp": its data's, "array", "title", "mode", "steps", "rings": the reader's samples
        # (what the cursor reads), "void"}} of the logs the view's filter draws as graphs
        self.graphs = {}
        self.taken_off = {}     # view -> the blocks this unit took off the scene's composite
        # (dataset's address, its mtime, array) -> its rings, None when the block is no log's tube
        self.rings_read = {}
        # (view, array) -> what this unit last wrote in the table: {"points", "codes", "colours", "range"}; a table
        # that still holds it is this unit's to paint again
        self.painted = {}
        self.bars_off = {}      # view -> the arrays whose bar this unit switched off (logs drawn as curves)
        # view -> [(the object observed, its observer's tag, the callable VTK keeps no reference to)]: the view
        # proxy's renders, its size's changes
        self.observers = {}
        self.laid_for = {}      # view -> the camera (looks.screen_of) its graphs were last laid for
        self.name_labels = {}   # view -> {marker path: (text source, its representation, its position unscaled)}
        self.shown_as = {}      # view -> {selector: TUBE | CURVE | GRAPH}: how the view last drew each log it shows
        # view -> the arrays whose stretches without a value a graph draws, in the NaN colour; hidden by default: the
        # hole there is the trajectory's own ("Hide NaN cells" in the Colormap card, unticked)
        self.nan_shown = {}
        self.said_arrays = {}   # view -> the arrays of the logs it draws, as the Colormap card was last told
        # view -> {(selector, point): (text source, its representation, its position unscaled, its text)}
        self.scale_labels = {}
        # (view, kind of SAMPLE_MARKS) -> (the samples' source, its representation, {"lines", "rings"} drawn)
        self.lit_marks = {}
        # (selector, its block's address, its mtime) -> the measured depth of each of its samples
        self.depths = {}
        self.no_graph_said = False      # said once: a plugin whose filter draws no graph
        super().__init__(core)
        self._wire_hooks()

    def _wire_hooks(self):
        """What the rest of the application calls of this unit, handed over
        through `ctx`; what is drawn here, settled before each frame."""
        ctx = self.ctx
        wellhead.PICTOGRAM = (overlays.WELLHEAD_FONT, overlays.PLATFORM, overlays.PICTOGRAM_SIZE)
        self.scheduler.add_flush_listener(self._settle)
        # the log view's cursor, the Values view's row under the pointer (units/values)
        ctx.welllog_cursor_lit = self._cursor_lit
        ctx.welllog_listeners = list(getattr(ctx, "welllog_listeners", None) or []) + [self._logs_coloured]
        # the trees' and the 3D view's menus (app/features/panels, view_context_menu)
        ctx.context_actions_extra = {**(getattr(ctx, "context_actions_extra", None) or {}), **self._menu_actions()}
        ctx.view_menu_extras = list(getattr(ctx, "view_menu_extras", None) or []) + [self._view_entries]
        # the Colormap card's "Hide NaN cells" on a log drawn as a graph (app/features/colormap_card, colormap_edits)
        ctx.log_nan = (self._nan_drawn, self._nan_hidden, self._nan_hide)
        # the blocks of the graphs the view's filter made, for the benches
        ctx.log_graph_parts = self._graph_parts
        # a pick and the cursor on what is drawn here (app/features/picking, cursor)
        ctx.pick_twins = list(getattr(ctx, "pick_twins", None) or []) + [self._as_source]
        ctx.block_stand_ins = list(getattr(ctx, "block_stand_ins", None) or []) + [self._stand_in]
        ctx.cursor_probes = list(getattr(ctx, "cursor_probes", None) or []) + [(self._probe_targets, self._probe_line)]

    def _menu_actions(self):
        """{entry: what it does} of the menus' entries: called with the row's
        path, and the view after it from a 3D view's menu."""
        actions = {key: (lambda path, *_rest, mode=mode: self._draw_as(path, mode)) for mode, key in AS.items()}
        actions.update({LARGER: lambda *_rest: self._markers_sized(MARKER_STEP),
                        SMALLER: lambda *_rest: self._markers_sized(1.0 / MARKER_STEP),
                        GRAPHS_LARGER: lambda *_rest: self._widened(WIDTH_STEP),
                        GRAPHS_SMALLER: lambda *_rest: self._widened(1.0 / WIDTH_STEP),
                        NAME_ON: lambda path, *_rest: self._names_shown(path, True),
                        NAME_OFF: lambda path, *_rest: self._names_shown(path, False),
                        NAMES_ON: lambda path, *_rest: self._names_shown(path, True),
                        NAMES_OFF: lambda path, *_rest: self._names_shown(path, False)})
        return actions

    # ---- before each frame -----------------------------------------------------------

    def _settle(self, view_ids):
        """Before a frame of the views `view_ids`: what each draws of the
        wells settled; then the trees' menus and chips."""
        for view_id in view_ids:
            try:
                self._settle_view(str(view_id))
            except Exception as exc:
                print(f"[fespp] log tracks ({view_id}): not settled ({exc!r})", flush=True)
        self._tree_entries()

    def _settle_view(self, view_id):
        """The logs the view shows drawn as tubes, graphs or curves, its
        markers and their names, its highlighted samples, out of its
        composite; the Colormap card told what it draws."""
        scene = self._scene(view_id)
        pv_view = self._pv_view(view_id)
        # none of this round the Earth: a Globe scene draws in its own space
        on = scene is not None and pv_view is not None and not getattr(scene, "epsg", None)
        logs = filters.shown_where(scene, self._is_channel) if on else {}
        modes = self.shown_as[view_id] = menus.drawn_as(logs, self._modes())
        markers = filters.shown_where(scene, self._is_marker) if on else {}
        z_scale = z_scale_of(self.state, view_id)
        tubes = {selector: entry for selector, entry in logs.items() if modes.get(selector) == TUBE}
        drawn = self._settle_symbols(view_id, scene, pv_view, {**tubes, **markers}, z_scale)
        graphed = self._settle_graphs(view_id, scene, pv_view, {selector: entry for selector, entry in logs.items()
                                                                if modes.get(selector) != TUBE}, modes, z_scale)
        if scene is not None:
            self._isolate(view_id, scene, drawn | graphed)
        if pv_view is not None:
            self._labels_settle(view_id, pv_view, markers, z_scale)
            self._watched(view_id, pv_view)
            self._sized(view_id, pv_view)
            for kind in SAMPLE_MARKS:
                self._marks_settle(view_id, pv_view, z_scale, kind)
        # the Colormap card says "Hide NaN cells" usable on a log drawn here: told again when they change
        arrays = tuple(sorted({entry.get("array") or "" for entry in (self.graphs.get(view_id) or {}).values()}))
        if arrays != self.said_arrays.get(view_id):
            self.said_arrays[view_id] = arrays
            self._colormap_push(view_id)

    def _isolate(self, view_id, scene, mine):
        """What this unit draws leaves the scene's composite; what it draws
        no more comes back."""
        was = self.taken_off.get(view_id, set())
        come, gone = mine - was, was - mine
        self.taken_off[view_id] = set(mine)
        if not (come or gone):
            return
        scene.isolated.update(come)
        scene.isolated.difference_update(gone)
        scene.reconcile()
        print(f"[fespp] journal log tracks ({view_id}): {len(mine)} block(s) drawn here, off the composite"
              f" ({len(come)} left it, {len(gone)} back)", flush=True)

    # ---- the tubes and the markers -----------------------------------------------------

    def _piece(self, view_id, pv_view):
        """The view's filter of its tubes and markers and its representation,
        made on first use; None with a plugin that has no such filter."""
        if view_id in self.pieces:
            return self.pieces[view_id]
        from fesviz.engine.sources.representation import _create_plugin_filter_proxy
        clone = filters.clone_of(view_id)
        if clone is None:
            return None
        self.pieces[view_id] = filters.new_piece(_create_plugin_filter_proxy, clone, view_id, pv_view)
        return self.pieces[view_id]

    def _settle_symbols(self, view_id, scene, pv_view, drawn, z_scale):
        """The view's filter is told the blocks it draws — the logs shown as
        tubes, the markers — and the view's exaggeration; the blocks it
        draws, none without a filter."""
        piece = self._piece(view_id, pv_view) if drawn else self.pieces.get(view_id)
        if piece is None:
            return set()
        selectors = tuple(sorted(drawn))
        filters.tell_symbols(piece, selectors, z_scale, self._marker_scale())
        self._dress(scene, piece, drawn, z_scale)
        return set(selectors)

    def _dress(self, scene, piece, drawn, z_scale):
        """The representation of the view's filter wears, block by block,
        what the scene's composite would: its blocks, each painted by its
        property with the view's table of it, the markers by their name, the
        composite's style, the view's scale."""
        selectors = sorted(drawn)
        style = filters.composite_style(scene)
        marks = [selector for selector in selectors
                 if (self.tree.find_type(self.tree.find_node_id(selector)) or "") in MARKER_KINDS]
        marker_lut, by_name, piece["marker_chips"] = (
            filters.marker_table(scene, marks, self._marker_rows, getattr(self.ctx, "assembly_index", None),
                                 self._marker_colours) if marks else (None, (), {}))
        worn = (z_scale, style, by_name, looks.worn_of(drawn, selectors))
        if worn == piece["worn"]:
            return
        piece["worn"] = worn
        named = set(marks) if marker_lut is not None else set()
        filters.dress_colours(piece["rep"], scene, drawn, selectors, named, marker_lut)
        filters.dress_look(piece["rep"], drawn, selectors, named, style, z_scale)

    def _marker_colours(self, names):
        """{marker name: "#rrggbb"}: the colour the 2D log view gives each
        marker it shows, else the colour of the name's rank among `names`
        (in the order of their ids) after those."""
        return looks.ranked_colours(
            looks.named_colours(mark for payload in self._log_payloads() for mark in payload.get("markers") or ()),
            names)

    def _curve_colours(self):
        """{log title: "#rrggbb"}: the colour the 2D log view gives each
        log's curve — read on its panel when one is open, else given by its
        rule (engine/welllog_dispatch: the colour of the log's rank among the
        logs ticked, in the tree's order) —, so that a 3D view draws a log's
        curve as the 2D view does."""
        known = looks.named_colours(curve for payload in self._log_payloads()
                                    for well in payload.get("wells") or ()
                                    for track in well.get("tracks") or ()
                                    for curve in track.get("curves") or ())
        ticked = [path for path in (getattr(self.state, "ui_loaded_array_paths", None) or ()) if self._is_channel(path)]
        titles = [self.tree.find_title(self.tree.find_node_id(path)) or ""
                  for path in sorted(ticked, key=lambda path: self.tree.find_node_id(path) or 0)]
        return looks.ranked_colours(known, [title for title in titles if title])

    def _log_payloads(self):
        """The payloads of the log views open (units/welllog), {} for one
        not built yet."""
        multi_view = self.multi_view()
        return [getattr(self.state, f"welllog_data__{panel_id}", None) or {}
                for panel_id in (multi_view.panel_ids_of_kind("welllog") if multi_view is not None else ())]

    # ---- the graphs --------------------------------------------------------------------

    def _settle_graphs(self, view_id, scene, pv_view, logs, modes, z_scale):
        """The logs among `logs` drawn as filled graphs or as curves
        (`modes`) by the view's filter (FESPP's well symbols filter: a graph
        in the well's curtain, laid on the trajectory's stations between two
        samples — drawing only); the selectors drawn."""
        mine = self.graphs.setdefault(view_id, {})
        piece = self._piece(view_id, pv_view) if logs else self.pieces.get(view_id)
        if piece is None or piece["filter"].GetProperty("GraphSelectors") is None:
            if logs and not self.no_graph_said:
                self.no_graph_said = True
                print(f"[fespp] log tracks ({view_id}): the plugin's {FILTER} draws no graph — the logs stay tubes",
                      flush=True)
            mine.clear()
            return set()
        wanted = graphs.wanted_logs(logs, getattr(self.ctx, "assembly_index", None), self._of_codes, self._rings)
        width = self._graph_width(wanted)
        colours = self._curve_colours() if wanted else {}
        # one scale and one range for the logs of one property kind: their least and largest values
        kinds, spans = looks.spans_by_kind(wanted, self._property_kind)
        # a frame of a move (a drag, a camera flight) keeps the lay: laid again when it ends
        screen = log_track.lay_screen(looks.screen_of(pv_view) if pv_view is not None and wanted else None,
                                      self.laid_for.get(view_id),
                                      pv_view is not None and (in_drag(pv_view) or FLIGHTS.flying(view_id)))
        self.laid_for[view_id] = screen
        if self._graph_filter(view_id, piece) is None:
            mine.clear()
            return set()
        settings = looks.graph_settings(wanted, kinds, spans, width, z_scale, screen if piece.get("faces") else None)
        selectors = settings[0]
        parts = graphs.tell_graphs(piece, settings, screen)
        graphs.hold_graphs(mine, wanted, parts, modes, width, view_id, self._title)
        for selector in selectors:
            if not mine[selector]["void"]:
                low, high = spans.get(kinds[selector], (0.0, 0.0))
                self._telling_table(view_id, scene, mine[selector]["array"], low, high)
        graphs.graph_reps_gone(piece, keep=selectors)
        self._draw_graphs(view_id, scene, pv_view, piece, colours, z_scale)
        self._curves_unbarred(view_id, scene, logs, modes)
        self._scale_settle(view_id, pv_view, [selector for selector in selectors if not mine[selector]["void"]],
                           z_scale)
        return set(selectors)

    def _graph_filter(self, view_id, piece):
        """The filter the view's graphs are made by: the plugin's well symbols
        filter again, on the same input, drawing the graphs alone and shown
        by no representation of its own (each graph's extract draws it). Apart
        from the one of the tubes and the markers: a camera turned lays the
        graphs facing the screen again, which re-made every block of a shared
        filter and drew them all again (some 2 s with every log of Drogon).
        None when it cannot be made."""
        if piece.get("graph_filter") is not None:
            return piece["graph_filter"]
        from fesviz.engine.sources.representation import _create_plugin_filter_proxy
        clone = filters.clone_of(view_id)
        if clone is None:
            return None
        try:
            graph_filter = filters.new_filter(_create_plugin_filter_proxy, clone, f"fesppWellGraphs_{view_id}")
        except Exception as exc:
            print(f"[fespp] log tracks ({view_id}): no filter for the graphs ({exc!r})", flush=True)
            return None
        if graph_filter is not None:
            piece["graph_filter"] = graph_filter
        return graph_filter

    def _draw_graphs(self, view_id, scene, pv_view, piece, colours, z_scale):
        """Each graph the view keeps drawn by its representation: its strip,
        its curve in the colour the 2D log view gives the log (`colours`),
        its rails and scale, the stretches of its hole without a value when
        they are drawn."""
        for selector, entry in sorted(self.graphs[view_id].items()):
            made = graphs.graph_rep(piece, view_id, pv_view, selector)
            if made is None:
                continue
            _extract, rep = made
            lut = scene.scoped_lut(entry["array"])
            # where the log holds no value: its hole in the table's NaN colour
            gaps = ((getattr(lut, "NanColor", None) or (1.0, 1.0, 0.0))
                    if entry["array"] in self.nan_shown.get(view_id, ()) else None)
            blocks = looks.graph_blocks(piece["graph_at"][selector], entry,
                                        looks.rgb(colours.get(self._log_title(selector)) or "#ffffff"), gaps)
            graphs.dress_graph(rep, entry, lut, blocks, z_scale)

    def _of_codes(self, selector):
        """Whether the log `selector` is one of codes, coloured interval by
        interval."""
        node_id = self.tree.find_node_id(selector)
        return (self.tree.find_type(node_id) or "") in CODE_KINDS if node_id is not None else False

    def _rings(self, dataset, array):
        """(the stamp of the samples of `array` on `dataset`, those samples
        as engine/log_track.rings reads them), read once per stamp."""
        stamp = (dataset.GetAddressAsString("vtkDataObject"), dataset.GetMTime(), array)
        if stamp not in self.rings_read:
            self.rings_read[stamp] = log_track.rings(dataset, array)
        return stamp, self.rings_read[stamp]

    def _property_kind(self, selector):
        """The property kind the log `selector` is scaled with (one scale per
        kind): `ctx.property_kind_of`'s, else its node's, else itself."""
        kind_of = getattr(self.ctx, "property_kind_of", None)
        node_id = self.tree.find_node_id(selector)
        return ((kind_of(node_id) if kind_of is not None else self.tree.find_attribute_value(node_id, "propertyKind"))
                if node_id is not None else "") or selector

    def _graph_width(self, wanted):
        """The graphs' width as drawn, for the session; the first one from
        the holes the first graphs stand on (engine/log_track.first_width)."""
        held_width = getattr(self.state, LOG_WIDTH, None)
        if isinstance(held_width, (int, float)) and held_width > 0:
            return float(held_width)
        if not wanted:
            return 1.0
        width = log_track.first_width([rings[0] for _stamp, _array, rings, _steps in wanted.values()])
        self.state[LOG_WIDTH] = width
        print(f"[fespp] journal log tracks: the graphs {numfmt.fmt(width)} wide, from the holes they stand on",
              flush=True)
        return width

    def _graph_parts(self, view_id):
        """{selector: {"strip", "curve", "gaps", "rails", "scale", "faces"}}
        of the graphs the view's filter made (graphs.graph_parts)."""
        return graphs.graph_parts(self.pieces.get(str(view_id)))

    def _telling_table(self, view_id, scene, array, low, high):
        """The view's table of a log on the diverging map over the TRUE range
        [`low`, `high`] of the logs of its kind (engine/diverging_table):
        blue negative, white zero, red positive, the bar from the least value
        to the largest; a log of codes painted by code, each code the colour
        of its value. Painted again when that range or those codes change, as
        long as the table still holds what this unit wrote: the Colormap
        card's edits stay, and a table a session wrote back keeps its."""
        lut = scene.scoped_lut(array)
        if lut is None or int(getattr(lut, "UseLogScale", 0) or 0):
            return
        key = (view_id, array)
        mine = self.painted.get(key)
        if mine is None and key in getattr(self.ctx, "colormap_restored", {}):
            return
        due = graphs.table_due(lut, low, high, mine)
        if due is None:
            return
        try:
            self.painted[key] = graphs.paint_table(lut, due, mine is None,
                                                   getattr(self.ctx, "colormap_presets", None), key)
            self._colormap_push(view_id)
        except Exception as exc:
            print(f"[fespp] log tracks ({view_id}): the table of {array} not set ({exc!r})", flush=True)

    def _curves_unbarred(self, view_id, scene, logs, modes):
        """The colour bar of a property whose logs this view shows are all
        curves goes, back when one of them is drawn by value again
        (overlays.bars_for_curves)."""
        if scene is None:
            return
        curves, valued = looks.curve_arrays(logs, modes)
        overlays.bars_for_curves(scene, curves, valued, self.bars_off.setdefault(view_id, set()))

    def _scale_settle(self, view_id, pv_view, selectors, z_scale):
        """The labels of the scales of the graphs of `selectors` (the filter's
        "scale" block, at the two ends of each log): "0" at the hole, the
        value a rail stands for with its unit at the rail, facing the screen
        in the rails' grey."""
        labels = self.scale_labels.setdefault(view_id, {})
        wanted = overlays.scale_texts(self._graph_parts(view_id) if selectors else {}, selectors, self._unit_of)
        overlays.settle_scale_labels(labels, wanted, view_id, pv_view, z_scale,
                                     drag_ratio(pv_view) if pv_view is not None else 1.0)

    def _unit_of(self, selector):
        """The unit of the values of the log `selector`, "" without one."""
        node_id = self.tree.find_node_id(selector)
        return (self.tree.find_attribute_value(node_id, "uom") or "") if node_id is not None else ""

    # ---- the camera, the size on screen ------------------------------------------------

    def _turn(self, view_id):
        """Before a render of the view: the graphs of its wells plumb all
        along laid again facing the screen when the camera turned (the
        filter's ScreenRight); its wellheads' pictograms sized for how large
        it draws their wells."""
        pv_view = self._pv_view(view_id)
        if pv_view is None:
            return
        try:
            screen = looks.screen_of(pv_view)
            piece = self.pieces.get(view_id)
            if (piece and piece.get("graph_filter") is not None
                    and log_track.faces_again(piece.get("faces"), self.laid_for.get(view_id), screen,
                                              in_drag(pv_view) or FLIGHTS.flying(view_id))):
                self.laid_for[view_id] = screen
                graphs.face_screen(piece, screen)
                # the scale's labels where the bars now stand
                self._scale_settle(view_id, pv_view, sorted({key[0] for key in self.scale_labels.get(view_id) or {}}),
                                   z_scale_of(self.state, view_id))
            self._sized(view_id, pv_view)
        except Exception as exc:
            print(f"[fespp] log tracks ({view_id}): not turned with the camera ({exc!r})", flush=True)

    def _resized(self, view_id):
        """The view about to draw at another size (trame shrinks it for the
        frames of a drag, grows it back on release): what it writes a fixed
        size on screen follows before that frame — a font changed once the
        render has begun only shows in the next one."""
        pv_view = self._pv_view(view_id)
        if pv_view is None:
            return
        try:
            self._sized(view_id, pv_view)
        except Exception as exc:
            print(f"[fespp] log tracks ({view_id}): names not sized for the frame ({exc!r})", flush=True)

    def _watched(self, view_id, pv_view):
        """The view's renders and size followed, from its first graph or
        wellhead on."""
        if view_id in self.observers or pv_view is None:
            return
        turn = lambda *_args, view_id=view_id: self._turn(view_id)        # noqa: E731
        size = lambda *_args, view_id=view_id: self._resized(view_id)     # noqa: E731
        size_property = pv_view.GetProperty("ViewSize").SMProperty
        self.observers[view_id] = [(pv_view.SMProxy, pv_view.SMProxy.AddObserver("StartEvent", turn), turn),
                                   (size_property, size_property.AddObserver("ModifiedEvent", size), size)]

    def _sized(self, view_id, pv_view):
        """The wellheads' pictograms and names, the markers' names and the
        scales' labels of the view drawn their size on screen, whatever the
        share of the screen's resolution its frame has (`drag_ratio`)."""
        ratio = drag_ratio(pv_view)
        heads = [head for head in self.selector.wellheads() if getattr(head, "view_id", None) == view_id]
        index = getattr(self.ctx, "assembly_index", None)
        if heads and index is not None:
            overlays.heads_sized(heads, index, self.tree.find_path, pv_view, ratio, z_scale_of(self.state, view_id))
        overlays.texts_sized([rep for _source, rep, _at in (self.name_labels.get(view_id) or {}).values()],
                             overlays.MARKER_NAME_FONT, overlays.MARKER_NAME_BESIDE, ratio)
        overlays.texts_sized([rep for _source, rep, _at, _text in (self.scale_labels.get(view_id) or {}).values()],
                             overlays.SCALE_FONT, overlays.SCALE_BESIDE, ratio)

    # ---- the samples highlighted -------------------------------------------------------

    def _marks_settle(self, view_id, pv_view, z_scale, kind):
        """The samples highlighted of `kind` (SAMPLE_MARKS: {log: [samples]})
        of the logs the view draws, as ONE geometry in its colour: on a graph
        a line from the hole to the curve and a dot on the curve, on a tube
        the sample's ring a little wider (engine/log_lit)."""
        from fesviz.engine import log_lit
        held_in, colour, name = SAMPLE_MARKS[kind]
        lit = (getattr(self.ctx, held_in, None) or {}).get(view_id) or {}
        drawn = self.graphs.get(view_id) or {}
        parts = self._graph_parts(view_id) if lit and drawn else {}
        strips = {selector: (parts.get(selector) or {}).get("strip") for selector in lit if selector in drawn}
        data, counted = log_lit.geometry(lit, strips, self._made(view_id) if lit else {}, z_scale)
        overlays.settle_marks(self.lit_marks, (view_id, kind), data, counted, f"{name}_{view_id}", pv_view, colour)

    def _cursor_lit(self, well, names, measured_depth):
        """The log view's cursor on the logs `names` of the wellbore `well` at
        `measured_depth`: the sample nearest it lit on their graph or tube in
        every 3D view drawing them — the Values view open or not —, beside
        what the selection lights, which it leaves as it is."""
        lit_all = getattr(self.ctx, "log_cursor_lit", None)
        if lit_all is None:
            lit_all = self.ctx.log_cursor_lit = {}
        names = set(names or ())
        changed = []
        index = getattr(self.ctx, "assembly_index", None)
        for view_id, modes in list(self.shown_as.items()):
            scene = self._scene(view_id)
            mine = looks.nearest_samples(self.tree, modes, well, names, measured_depth,
                                         lambda selector, scene=scene: graphs.depths_of(scene, selector, index,
                                                                                        self.depths))
            if mine != (lit_all.get(view_id) or {}):
                if mine:
                    lit_all[view_id] = mine
                else:
                    lit_all.pop(view_id, None)
                changed.append(view_id)
        for view_id in changed:
            self.scheduler.mark_dirty(view_id)
        if changed:
            self.scheduler.flush()

    def _logs_coloured(self, _panel_id, _payload):
        """The log view's payload changed: the curves the 3D views draw take
        its colours again."""
        if any(self.graphs.values()):
            self._redraw_all()

    # ---- the markers' names ----------------------------------------------------------------

    def _labels_settle(self, view_id, pv_view, markers, z_scale):
        """The names of the markers asked for (``ui_marker_labels``) written
        beside them where the view draws them (`markers`), facing the
        screen, in their colour; the others taken off."""
        labels = self.name_labels.setdefault(view_id, {})
        wanted = overlays.names_where(self._named(), markers, getattr(self.ctx, "assembly_index", None))
        colours = self._marker_colours([self._log_title(path) for path in wanted]) if wanted else {}
        overlays.settle_name_labels(labels, wanted, view_id, pv_view, z_scale, colours, self._log_title)

    def _names_shown(self, path, on):
        """The names of the markers `path` stands for written (`on`) or not,
        in every view."""
        rows = self._marker_rows(path)
        named = self._named()
        now = ([kept for kept in named if kept not in rows] + rows) if on else [kept for kept in named
                                                                                if kept not in rows]
        if now == named:
            return
        self.state[MARKER_LABELS] = now
        print(f"[fespp] journal log tracks: {len(rows)} marker name(s) {'shown' if on else 'hidden'}"
              f" ({len(now)} named)", flush=True)
        self._redraw_all()

    def _named(self):
        """The markers whose name is written, for the session."""
        held_names = getattr(self.state, MARKER_LABELS, None)
        return list(held_names) if isinstance(held_names, (list, tuple)) else []

    def _marker_rows(self, path):
        """The marker rows `path` stands for: itself, a marker; the markers of
        a marker set."""
        node_id = self.tree.find_node_id(path) if path else None
        kind = (self.tree.find_type(node_id) or "") if node_id is not None else ""
        if kind in MARKER_ROWS:
            return [path]
        if kind == "MarkerFrame":
            return [self.tree.find_path(below) for below in self.tree.find_all_descendant_ids(node_id)
                    if (self.tree.find_type(below) or "") in MARKER_ROWS]
        return []

    # ---- the right-click menus: filled graph, curve or tube, sizes, names -------------------

    def _draw_as(self, path, mode):
        """The log `path` drawn as `mode`, in every view: the session's
        choice."""
        modes = self._modes()
        if (self._mode_now(path) == mode and modes.get(path) == mode) or not self._is_channel(path):
            return
        modes[path] = mode
        self.state[MODES] = modes
        print(f"[fespp] journal log tracks: {self._title(path)} drawn as a"
              f" {'filled graph' if mode == GRAPH else mode} ({sum(held == TUBE for held in modes.values())} tube(s),"
              f" {sum(held == CURVE for held in modes.values())} curve(s))", flush=True)
        self._redraw_all()

    def _markers_sized(self, step):
        """The markers `step` times as large, in every view."""
        low, high = MARKER_RANGE
        scale = min(high, max(low, self._marker_scale() * step))
        if scale == self._marker_scale():
            return
        self.state[MARKER_SCALE] = scale
        print(f"[fespp] journal log tracks: the markers drawn {numfmt.fmt(scale)} times as large as the reader makes"
              f" them", flush=True)
        self._redraw_all()

    def _widened(self, step):
        """The graphs `step` times as wide, in every view."""
        width = getattr(self.state, LOG_WIDTH, None)
        if not isinstance(width, (int, float)) or width <= 0:
            return
        self.state[LOG_WIDTH] = float(width) * step
        print(f"[fespp] journal log tracks: the graphs {numfmt.fmt(self.state[LOG_WIDTH])} wide", flush=True)
        self._redraw_all()

    def _redraw_all(self):
        """Every view drawn again, now."""
        self.scheduler.mark_all_dirty()
        self.scheduler.flush()

    def _tree_entries(self, **_changes):
        """The trees' menu offers, on a log read, the two other ways to draw
        it, the graphs wider or narrower, the markers larger or smaller, and
        their names; then the rows' chips."""
        channels = [path for path in (getattr(self.state, "ui_loaded_array_paths", None) or ()) if self._is_channel(path)]
        read = (list(getattr(self.state, "ui_loaded_rep_paths", None) or ())
                + list(getattr(self.state, "ui_loaded_array_paths", None) or ()))
        rows_of = {row: rows for row, rows in ((row, self._marker_rows(row)) for row in read) if rows}
        entries = (menus.mode_entries(channels, {path: self._mode_now(path) for path in channels})
                   + menus.name_entries(rows_of, set(self._named())))
        if entries != getattr(self.state, TREE_EXTRAS, None):
            self.state[TREE_EXTRAS] = entries
        self._chips()

    def _chips(self):
        """A log a view draws as a graph or a curve wears, on its row in the
        trees, the chip of its curve's colour: the 2D log view's; a marker
        drawn, the chip of its colour."""
        drawn = {selector for mine in self.graphs.values() for selector in mine}
        colours = self._curve_colours() if drawn else {}
        chips = log_track.marker_chips(self.pieces)
        chips.update({path: colours[self._log_title(path)] for path in drawn if colours.get(self._log_title(path))})
        if chips != getattr(self.state, TREE_CHIPS, None):
            self.state[TREE_CHIPS] = chips

    def _view_entries(self, view_id, path):
        """The 3D view's menu on a log: the two other ways to draw it, the
        graphs wider or narrower; on a marker: larger, smaller, its names."""
        node_id = self.tree.find_node_id(path) if path else None
        if node_id is not None and (self.tree.find_type(node_id) or "") in MARKER_KINDS:
            return menus.marker_entries(path, self._marker_rows(path), set(self._named()))
        if not path or not self._is_channel(path):
            return []
        return menus.log_entries(self._mode_now(path, view_id))

    def _mode_now(self, path, view_id=None):
        """How the log `path` is drawn now: in the view `view_id`, else in the
        first view showing it, else as the session chose (a filled graph
        when it did not)."""
        for shown_in in ([view_id] if view_id is not None else list(self.shown_as)):
            if path in self.shown_as.get(shown_in, {}):
                return self.shown_as[shown_in][path]
        return self._modes().get(path, GRAPH)

    def _modes(self):
        """{log: TUBE | CURVE | GRAPH}: how the session chose to draw its logs."""
        held_modes = getattr(self.state, MODES, None)
        return dict(held_modes) if isinstance(held_modes, dict) else {}

    def _marker_scale(self):
        """How many times as large as the reader makes them the markers are drawn."""
        held_scale = getattr(self.state, MARKER_SCALE, None)
        return float(held_scale) if isinstance(held_scale, (int, float)) and held_scale > 0 else MARKER_SCALE_FIRST

    # ---- "Hide NaN cells" on a graph: the Colormap card ------------------------------------

    def _nan_drawn(self, view_id, array):
        """Whether the view draws a log of `array` as a graph or a curve: its
        stretches without a value are the Colormap card's "Hide NaN cells"."""
        return any(entry.get("array") == array for entry in (self.graphs.get(str(view_id)) or {}).values())

    def _nan_hidden(self, view_id, array):
        """Whether the stretches without a value of the logs of `array` are
        hidden in the view."""
        return array not in self.nan_shown.get(str(view_id), ())

    def _nan_hide(self, view_id, array, on):
        """The stretches without a value of the logs of `array` drawn in the
        view hidden (`on`: the trajectory's own colour there) or drawn in the
        NaN colour."""
        mine = self.nan_shown.setdefault(str(view_id), set())
        if bool(on) == (array not in mine):
            return
        (mine.discard if on else mine.add)(array)
        print(f"[fespp] journal log tracks ({view_id}): the stretches of {array} without a value"
              f" {'hidden' if on else 'drawn in the NaN colour'}", flush=True)
        self.scheduler.mark_dirty(str(view_id))
        self.scheduler.flush()

    # ---- a pick, the cursor: what is drawn here as the source's blocks ------------------------

    def _as_source(self, view_id, global_id, ids):
        """[flat, proc, cell, …] picked on what this unit draws, as the
        source's (graphs.as_source); None when `global_id` is none of its."""
        return graphs.as_source(self.pieces.get(str(view_id)), global_id, ids,
                                getattr(self.ctx, "assembly_index", None))

    def _stand_in(self, view_id, selector):
        """The blocks the view's filter draws in the place of the block
        `selector`."""
        return self._made(str(view_id)).get(selector) or []

    def _made(self, view_id):
        """{selector: the blocks the view's filter last made of it}."""
        return filters.made_blocks(self.pieces.get(view_id))

    def _probe_targets(self, view_id):
        """What the cursor meets of the view's graphs (graphs.probe_targets)."""
        return graphs.probe_targets(self._graph_parts(view_id), self.graphs.get(str(view_id)) or {},
                                    self.nan_shown.get(str(view_id), ()))

    def _probe_line(self, view_id, point, hit):
        """What the cursor reads on a graph of the view (graphs.probe_line),
        "" on anything else."""
        if (hit or {}).get("title") != PROBE:
            return ""
        scene = self._scene(str(view_id))
        drawn = self.graphs.get(str(view_id)) or {}
        return graphs.probe_line(self._graph_parts(view_id), drawn, hit.get("ds"), point, scene)

    # ---- what a closed view, another assembly leave behind -----------------------------------

    def _forget_view(self, vid):
        """A closed view's filters, graphs, labels and highlights released.
        (`vid`: the event's keyword, app/core/lifecycle.)"""
        view_id = str(vid)
        self.graphs.pop(view_id, None)
        piece = self.pieces.pop(view_id, None)
        if piece:
            filters.release(piece, view_id)
        for kept in (self.taken_off, self.bars_off, self.shown_as, self.laid_for, self.nan_shown):
            kept.pop(view_id, None)
        for key in [key for key in self.painted if key[0] == view_id]:
            self.painted.pop(key, None)
        overlays.name_labels_gone(self.name_labels.pop(view_id, None) or {})
        overlays.scale_labels_gone(self.scale_labels.pop(view_id, None) or {}, view_id)
        overlays.marks_gone(self.lit_marks, view_id, SAMPLE_MARKS)
        for watched, tag, _callback in self.observers.pop(view_id, None) or ():
            try:
                watched.RemoveObserver(tag)
            except Exception as exc:
                print(f"[fespp] log tracks ({view_id}): renders still followed ({exc})", flush=True)

    def _forget_data(self):
        """Another assembly: the graphs of the last one go with its blocks,
        and the filters draw none of it until the views show logs again."""
        self.rings_read.clear()
        self.graphs.clear()
        self.taken_off.clear()
        for view_id in list(self.name_labels):
            overlays.name_labels_gone(self.name_labels.pop(view_id))
        for view_id in list(self.scale_labels):
            overlays.scale_labels_gone(self.scale_labels.pop(view_id, None) or {}, view_id)
        for piece in self.pieces.values():
            if piece:
                filters.blank(piece)
        # the logs and markers still shown are drawn again at the next frame of every view
        self.scheduler.mark_all_dirty()

    # ---- what a row is -----------------------------------------------------------------------

    def _scene(self, view_id):
        """The composite scene of the view, or None."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    def _pv_view(self, view_id):
        """The view's render view proxy, or None."""
        multi_view = self.multi_view()
        try:
            return multi_view.get_pv_view(view_id) if multi_view is not None else None
        except Exception as exc:
            print(f"[fespp] log tracks ({view_id}): no render view ({exc})", flush=True)
            return None

    def _colormap_push(self, view_id):
        """The Colormap card of the view told again what it shows."""
        push = getattr(self.ctx, "colormap_push", None)
        if push is not None:
            push(view_id)

    def _is_channel(self, selector):
        """A log channel: a property leaf under a wellbore frame."""
        node_id = self.tree.find_node_id(selector) if selector else None
        rep_id = self.tree.find_representation_node(node_id) if node_id is not None else None
        return rep_id is not None and rep_id != node_id and (self.tree.find_type(rep_id) or "") == "Frame"

    def _is_marker(self, selector):
        """A marker set or a marker."""
        node_id = self.tree.find_node_id(selector)
        return node_id is not None and (self.tree.find_type(node_id) or "") in MARKER_KINDS

    def _title(self, selector):
        """A log as the journal names it: its wellbore's title, its own."""
        node_id = self.tree.find_node_id(selector)
        well = self.tree.find_parent_node_id_with_type(node_id, "Wellbore") if node_id is not None else None
        name = (self.tree.find_title(node_id) if node_id is not None else "") or selector.rsplit("/", 1)[-1]
        return (f"wellbore {self.tree.find_title(well)}  ·  " if well is not None else "") + name

    def _log_title(self, selector):
        """A node's title, "" without one."""
        node_id = self.tree.find_node_id(selector)
        return (self.tree.find_title(node_id) if node_id is not None else "") or ""
