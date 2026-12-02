"""Time-depth model — the session's columns, laws side by side, and the
velocity model they make (engine/time_depth `Model`, engine/velocity_model),
edited in a view of its own (app/views/time_depth_panel), kept in the session
document, read by the domain conversion (app/features/view_domain) through
the velocity model it registers (engine/blockscope/domain_convert.CUBES), put
into the tree as a grid by app/features/time_depth_tree.

No model to start with, and nothing converts: the view holds the inputs of
one to generate (its zone, its layers, its TDLaws — one to start with, on
the starting line at the zone's centre, as soon as there is a zone), and the
3D view in use shows what they would make, no row in the tree
(app/features/time_depth_pins).
`generate` makes "Velocity model N" of them once a TDLaw converts; from then
on every edit updates it (units/time_depth/models).

State:  ``ui_time_depth_law`` = {columns: [{name ("TDLaw<n>" unless named),
        x, y, rows ([{depth, twt, velocity}], the start first), problems,
        why (what keeps it from converting in a few words, "" when it
        converts), valid}], active (the column edited), generated (a model
        is active: the edits update it), can_generate (none is, and a TDLaw
        converts), axes ([x,
        y] as the CRS names them, with their unit), cube: {extent: the one
        set [x0, x1, y0, y1] | None (a draft while typed corner by corner),
        extent_from ("data" — the files' extent, nothing typed — | "typed" | "columns" —
        a square around them, nothing set — | None), extent_used (the
        extent the velocity model covers: the one set grown to the columns placed
        outside it | None), extent_grown (the indices of those columns), nx,
        ny, nz (the layers, the reader's number), trange ([t0, t1] the two-way
        time range the layers cut, ms), summary ({nx, ny, layers, cells,
        vmin, vmax, ttop, tmax, ztop, zmax, extent} | None), edited (how
        many cells were set by hand)}, problems: [str] (what stops the model as a
        whole), valid. ``ui_cube_grid_rows``: the containers of the tree's
        lattice IJK grids, the versions of the active model aside ("Use as
        velocity model" is offered on them).
        The models (units/time_depth/models): `models`
        [{value, label}], what the view's list offers — "new" (the inputs of
        one to generate), the session's, the lattice grids of the data —,
        `model` the active one's value ("new" with none), `refused` how many
        choices were refused (the list goes back to `model`).
Gesture: ``controller.time_depth_law_edit(edit)`` — on the active column's
        law: {op: set, index, depth?, twt?, velocity?} (index: a row, 0 the
        start; a velocity sets the interval above the row, its depth
        follows and the rows below shift), {op: add, depth?, twt?} (above
        the start: the new start), {op: del, index} (not the start), {op:
        reset}; on the model: {op: add_column, x?, y?, at?} (at: "centre" =
        the centre of the extent in use, or the nearest free place inside
        it; a column placed on a velocity model starts from the velocity model's own law there,
        on its layers — else from the first column's law), {op: set_column,
        index, x?, y?} (a column without a point takes the velocity model's law once
        placed), {op: name_column, index, name}, {op: del_column, index},
        {op: active, index}, {op: cube_set, x0?, x1?, y0?, y1?, nx?, ny?, nz?, t0?, t1?},
        {op: cube_auto} (a corner emptied: the files' extent again, following
        the files read until one is typed), {op: cell, i, j, k, v}
        (one
        cell set by hand — the Values card on the model's grid: kept while
        the velocity model keeps its shape), {op: clear_cells};
        {op: prefill, what: "wells" | "sonic" | "markers"} asks (the shared
        question box) then reads the files on the query channel, nothing
        loaded (engine/time_depth_prefill): one column per VERTICAL well
        (a deviated one is left out) with a time log, with a DT or Vp log
        integrated, or with markers read on the one 2D grid in time of
        their interpretation (an interpretation with several is left
        out). The state's `prefill.ready` says a file is read, `prefill.wells` /
        `prefill.sonic` / `prefill.markers` how many wells make a TDLaw from
        their time log, sonic log, markers, `prefill.wells_out` / `sonic_out` /
        `markers_out` how many carry one and are deviated (their trajectories
        read once each while the card is open, not on a store), `prefill.time_grids` /
        `prefill.depth_grids` how many 2D grids the tree holds in each
        domain, `prefill.done` the entry whose columns the model holds
        (ticked in the menu),
        `note` what the last pre-fill did (or could not) (units/time_depth/prefills).
Gesture too: {op: model_activate, value} (a value of `models`), {op:
        generate} (the inputs become "Velocity model N", active: refused, and
        said in `problems`, while no TDLaw converts or no zone can be told);
        ``controller.time_depth_from_grid(path)``, the trees' "Use as
        velocity model".
Hooks:  ``ctx.time_depth_law()`` the Model the view edits (the active model's, or the inputs
        of a new one); ``ctx.time_depth_cube()`` the cube built from the active model (None
        while it cannot, and while inputs are entered); ``ctx.time_depth_cube_key()`` /
        ``ctx.time_depth_convert_cube()`` the key and the cube the conversions read — the
        active model's, and while the inputs of a new one are entered those of the model left
        for them, which converts until another is generated or chosen;
        ``ctx.time_depth_preview()`` (cube, key) of what
        the inputs of a model not generated yet would make, (None, "") once
        one is active or while they make none; ``ctx.time_depth_ensure_zone()`` gives the model
        a zone when it has none; ``ctx.time_depth_active()``,
        ``ctx.time_depth_columns()`` (the placed, valid columns [(name, x,
        y, law)]); ``ctx.time_depth_law_doc()`` /
        ``ctx.time_depth_law_restore(doc)`` for the session (the active model,
        plus `extent_from`, `active`, `prefilled`, `touched`, `name`, `from`,
        `uuids` (its grid's in the tree, taken again when free);
        the parked ones, of the same form, under `others`); ``ctx.time_depth_law_listeners``
        called after a change.
"""
import types

import numpy as np

from fesviz.app.features.time_depth_tree import VIEW
from fesviz.engine import crs_reference, welllog_dispatch
from fesviz.engine import time_depth_prefill as prefill
from fesviz.engine.blockscope import domain_convert
from fesviz.engine.time_depth import Model
from fesviz.engine.utils import numfmt
from fesviz.units.base import Unit
from fesviz.units.time_depth.models import BY_HAND, NEW, PROPERTY, ModelChoice, Models, blank
from fesviz.units.time_depth.prefills import Prefills

STATE = "ui_time_depth_law"
PAD = 0.02      # the Auto extent, a little wider than the data
PREFILLED = ("wells", "sonic", "markers")   # the Pre-fills that read columns
# the kind set on a property of the data read as the card's type says
READ_AS = {"average": "avg seismic velocity", "interval": "interval velocity", "rms": "rms velocity"}
START_STEPS = 12          # even steps of a column added on a velocity model, when the columns give no times
MAX_START_POINTS = 40     # beyond as many times of the columns, even steps instead
CORNERS = ("x0", "x1", "y0", "y1")      # the zone's corners, as a gesture names them
LAYOUT = ("nx", "ny", "nz")             # the velocity model's cells along x and y, its layers


class TimeDepthLaw(Unit):
    """The server side of the T→D model view's card (the widget of
    app/views/time_depth_panel): the session's velocity models, the inputs of
    one to generate and their Pre-fill; and the trees' "Use as velocity
    model".

    `core` (app/core/context.Core) gives the shared services: the state, the
    controller, `ctx`, the tree, the reader and the multi-view. The rest is
    named, each None by default:

    - `data_bounds()`: [x0, x1, y0, y1, z0, z1] of the objects ticked, or None: the zone the files cannot
      give (app/boot);
    - `ask(question, on_yes, on_no)`: the shared question box a Pre-fill asks through (app/features/tick_question);
    - `defer(name, fn, views)`: one turn later behind the bar of `views` (app/features/heavy);
    - `axes()`: the horizontal axes as the CRS names them, with their unit, "Easting (m)"... (app/boot, engine/geo);
    - `query()`: {index(), fields(uuid), xml(uuids), surface(uuid), store()}, the reader's query channel
      (engine/repo_query);
    - `channels()`: the tree's log channels [(well, uuid, title, uom)] (engine/welllog_dispatch.log_channels);
    - `markers()`: its marker frames [(well, uuid, title, [marker titles])] (engine/welllog_dispatch.marker_frames);
    - `grids()`: its 2D grids by domain {"depth": n, "time": n} (engine/crs_reference.grids_by_domain);
    - `trajectories()`: its wells' trajectories [(well, uuid)] (engine/welllog_dispatch.well_trajectories).

    The last five are made from `core` when not given. Without `ask` no
    Pre-fill is asked; without `defer` the wells' trajectories are not read
    while the card is open.
    """

    # the card's gestures; the trees' "Use as velocity model"
    controllers = ("time_depth_law_edit", "time_depth_from_grid")
    watches = (
        # a file read or closed moves a zone nobody typed
        ("assembly_rev lazy_rev", "_zone_follows_files"),
        # a file read opens the Pre-fill menu; the first object ticked gives the zone
        ("ui_has_data ui_loaded_rep_paths", "_data_read"),
        # the Pre-fill menu announces what a pick gives
        ("ui_open_view_kinds assembly_rev", "_check_prefills"),
        # the lattice grids of the tree, as the server's tree changes (an
        # ETP read lists objects first and reads them when ticked)
        ("assembly_rev lazy_rev", "lattice_rows_publish"),
        # a grid chosen in the card, its velocity being read
        ("ui_loaded_array_paths selected_paths", "_adopt_after_read"),
        ("ui_loading", "_adopt_after_loading"),
    )
    # the card's state; the rows of the tree's lattice grids, where "Use as velocity model" is offered
    owned_keys = {"ui_time_depth_law": {}, "ui_cube_grid_rows": []}

    def __init__(self, core, *, data_bounds=None, ask=None, defer=None, axes=None, query=None, channels=None,
                 markers=None, grids=None, trajectories=None):
        self.data_bounds = data_bounds
        self.ask = ask
        self.defer = defer
        self.axes = axes
        self.query = query or self._source_query
        self.channels = channels or (lambda: welllog_dispatch.log_channels(self.tree))
        self.markers = markers or (lambda: welllog_dispatch.marker_frames(self.tree))
        self.grids = grids or (lambda: crs_reference.grids_by_domain(self.tree))
        self.trajectories = trajectories or (lambda: welllog_dispatch.well_trajectories(self.tree))
        # the active model's own fields (models.OWN: swapped with a parked
        # model's as it becomes active), the cubes registered so far, the
        # files' extent as last read, the choices refused and the last one's words
        self.held = {**blank(), "rev": 0, "zone_read": None, "refused": 0, "refusal": ""}
        self.models = Models(self.held)
        # a restored session's active model of the data, to read again
        self.data_to_read = None
        super().__init__(core)
        self.prefills, self.choice = self._parts()
        self._wire_hooks()
        self._rebuild()
        self.publish()

    def _parts(self):
        """The card's Pre-fill and its list of models, both on the card's memory."""
        prefills = Prefills(self.held, changed=self._changed, publish=self.publish, ask=self.ask, query=self.query,
                            channels=self.channels, markers=self.markers, grids=self.grids,
                            trajectories=self.trajectories, defer=self.defer, card_views=self._card_views)
        choice = ModelChoice(self.core, held=self.held, models=self.models, changed=self._changed,
                             publish=self.publish, zone_follows=self._zone_follows_files, query=self.query)
        return prefills, choice

    def _wire_hooks(self):
        """What the rest of the application calls of the card, handed over
        through `ctx` (see the module)."""
        ctx, held, models = self.ctx, self.held, self.models
        ctx.time_depth_law = self.model
        ctx.time_depth_ensure_zone = self._ensure_zone
        ctx.time_depth_cube = lambda: held["cube"]
        # of the model the conversions read: its key, its cube, and its grid of
        # the data read as it is with the row of its velocity ("" when the model
        # is the session's)
        ctx.time_depth_cube_key = lambda: self._converting()[0]
        ctx.time_depth_convert_cube = lambda: self._converting()[1]
        ctx.time_depth_data_grid = lambda: self._converting()[2]
        ctx.time_depth_data_velocity = lambda: self._converting()[3]
        ctx.time_depth_preview = lambda: (held.get("preview"), held.get("preview_key") or "")
        ctx.time_depth_active = self._active_drawn
        ctx.time_depth_columns = self.columns
        ctx.time_depth_law_note = self.note
        ctx.time_depth_law_doc = self.doc
        ctx.time_depth_law_restore = self.restore
        ctx.time_depth_law_restore_data = self.restore_data
        ctx.time_depth_law_listeners = list(getattr(ctx, "time_depth_law_listeners", None) or [])
        ctx.time_depth_prefill_check = self.prefills.check
        ctx.property_kind_listeners = (list(getattr(ctx, "property_kind_listeners", None) or [])
                                       + [self.choice.kind_changed])
        ctx.time_depth_model_id = lambda: models.current
        ctx.time_depth_converting_id = models.converting
        ctx.time_depth_models = models.listing
        ctx.time_depth_model_uuids = lambda model_id: (models.entry(model_id) or {}).get("uuids")
        ctx.time_depth_cube_grid_rows = self.choice.lattice_rows
        ctx.time_depth_lattice_uuids = self.choice.lattice_uuids
        ctx.time_depth_publish_grid_rows = self.lattice_rows_publish

    def _source_query(self):
        """The reader's query channel over the active source (engine/repo_query)."""
        from fesviz.engine import repo_query
        source = self.core.active_data_source.get_source()
        tag = repo_query.tag(source)
        return types.SimpleNamespace(
            index=lambda: repo_query.object_index(source, cache_tag=tag),
            fields=lambda uuid: repo_query.object_fields(source, uuid, cache_tag=tag),
            xml=lambda uuids: repo_query.object_xml(source, list(uuids), cache_tag=tag),
            surface=lambda uuid: repo_query.object_fields(source, uuid + "|surface", cache_tag=tag),
            # what a store (ETP) holds rather than a file: each read of one is a request
            store=lambda: repo_query.store_uuids(source))

    def _card_views(self):
        """The views with the model's card open."""
        multi_view = self.multi_view()
        return list(multi_view.panel_ids_of_kind(VIEW) or ()) if multi_view is not None else []

    # ---- the model the card shows ------------------------------------------------------

    def model(self):
        """The Model the card edits: the active model's, or the inputs of a new one."""
        return self.held["model"]

    def _active(self):
        """The column edited in cube mode, clamped to what there is."""
        columns = self.model().columns
        self.held["active"] = max(0, min(self.held["active"], len(columns) - 1)) if columns else 0
        return self.held["active"]

    def _edited(self):
        """The law the point gestures act on: the active column's."""
        model = self.model()
        if not model.columns:
            raise IndexError("no TDLaw to edit")
        return model.columns[self._active()].law

    def _axis_names(self):
        """[x, y] as the CRS names them, "Easting" / "Northing" when it
        names nothing."""
        try:
            x_name, y_name = (self.axes() if self.axes is not None else ("X", "Y"))[:2]
        except Exception as exc:
            print(f"[fespp] time-depth model: the axes not named ({exc!r})", flush=True)
            x_name, y_name = "X", "Y"
        return ["Easting" if x_name == "X" else x_name, "Northing" if y_name == "Y" else y_name]

    def columns(self):
        """The usable columns the views draw: [(name, x, y, law)]; none for
        a velocity model of the data, which has no law (the PO, 12/11)."""
        if self.held.get("data"):
            return []
        return [(column_name(column, index), column.x, column.y, column.law)
                for index, column in enumerate(self.model().columns) if column.usable()]

    def _active_drawn(self):
        """The index, among the drawn columns, of the active one (None
        when it is not drawn)."""
        columns = self.model().columns
        if not columns or self.held.get("data"):
            return None
        active = self._active()
        if not columns[active].usable():
            return None
        return sum(1 for column in columns[:active] if column.usable())

    def _converting(self):
        """(key, cube, grid of the data or "", the row of its velocity there
        or "") of the model the conversions read: the active one; while the
        inputs of a new one are entered, the model left for them, until
        another is generated or chosen."""
        fields = self.held if self.models.current is not None else self.models.entry(self.models.serving)
        if not fields:
            return "", None, "", ""
        return (fields.get("key") or "", fields.get("cube"), fields.get("data") or "",
                (fields.get("velocity") or {}).get("path") or "")

    def _rebuild(self):
        """The velocity model the model makes now, registered for the stages under a
        new key (a stage is told by its key that the velocity model changed) — the
        same cube again keeps its key, so nothing is converted nor written
        again; the cells edited by hand let go, and said so, when the velocity model
        no longer has their shape. A grid of the data read as it is keeps
        its own cube (units/time_depth/models)."""
        held = self.held
        held["preview"], held["preview_key"] = None, ""
        if held.get("data"):
            return
        model = self.model()
        cube = model.cube()
        if self.models.current is None:
            # the inputs of a model not generated yet convert nothing: what
            # they would make is shown, no more (app/features/time_depth_pins)
            if cube is not None:
                held["preview"], held["preview_key"] = cube, "preview:" + cube.signature()
            cube = None
        if model.cells_stale(cube):
            count = len(model.cells)
            model.cells.clear()
            model.cells_shape = None
            held["note"] = (f"the {numfmt.plural(count, 'cell', 'cells')} set by hand no longer"
                            " apply: the velocity model's cells changed")
        if cube is None:
            held["cube"], held["key"], held["sig"] = None, "", ""
            domain_convert.register_cube(*self._converting()[:2])
            return
        signature = cube.signature()
        if held["key"] and signature == held["sig"]:
            return
        held["cube"], held["sig"] = cube, signature
        held["rev"] += 1
        held["key"] = f"tdl:{held['rev']}"
        domain_convert.register_cube(held["key"], cube)

    def publish(self):
        """The card's state, `ui_time_depth_law` (see the module), written again."""
        held, model = self.held, self.model()
        columns = column_states(model)
        problems = model.problems()
        generated = self.models.current is not None
        if generated and not held.get("data") and not model.has_law():
            problems = problems + ["no TDLaw converts: the velocity model is not updated, and nothing is"
                                   " converted, until one does"]
        cube = held["cube"]
        used = model.extent_in_use()
        self.state[STATE] = {
            "columns": columns, "active": self._active(), "generated": generated,
            "can_generate": not generated and model.has_law() and not problems,
            "axes": self._axis_names(),
            "cube": {"extent": list(model.extent) if model.extent else list(held["draft"]),
                     "extent_from": extent_from(model, held["extent_auto"]),
                     "extent_used": list(used) if used else None,
                     # the columns placed beyond the extent set, which grew it
                     "extent_grown": model.outside_extent(),
                     "nx": model.nx, "ny": model.ny, "nz": model.nz, "trange": list(model.trange),
                     "summary": cube.summary() if cube is not None else None,
                     "edited": len(model.cells)},
            # the Pre-fill entry whose columns the model holds ticked in the menu
            "prefill": {"ready": bool(getattr(self.state, "ui_has_data", False)),
                        "done": [held["prefilled"]] if held["prefilled"] else [], **self.prefills.counts()},
            "note": held["note"],
            # a grid of the data read as it is: the card shows no TDLaw,
            # its velocity's kind and where its values stand instead
            "data": bool(held.get("data")),
            # where the velocity comes from: a property, the wells
            # (a Pre-fill), TDLaws entered by hand
            "source": PROPERTY if held.get("data") else held["prefilled"] or BY_HAND,
            "velocity": held.get("velocity") or None,
            "models": self.choice.options(), "model": f"m{self.models.current}" if generated else NEW,
            "refused": held["refused"],
            # what an edit could not do comes with what keeps the model from being valid
            "problems": ([held["refusal"]] if held["refusal"] else []) + problems,
            "valid": not problems}

    def note(self, text):
        """What the card says, from another feature (`ctx.time_depth_law_note`)."""
        self.held["note"] = text
        self.publish()

    def _changed(self):
        """The model changed: its zone and its first column given when due, its
        velocity model built again, the card written, the listeners told."""
        if not self.model().columns:
            self.held["prefilled"] = ""
        self._auto_if_unset()
        self._first_column()
        self._place_lone()
        self._rebuild()
        self.publish()
        for hook in list(getattr(self.ctx, "time_depth_law_listeners", None) or []):
            try:
                hook()
            except Exception as exc:
                print(f"[fespp] time-depth law listener: {exc!r}", flush=True)

    # ---- its columns -------------------------------------------------------------------

    def _place_lone(self):
        """The model's one column, unplaced, put at the centre of the
        extent once there is one: the column a model starts with stands
        in its velocity model."""
        model = self.model()
        if len(model.columns) == 1 and not model.columns[0].placed():
            spot = model.free_spot()
            if spot is not None:
                model.columns[0].x, model.columns[0].y = spot

    def _recentre_lone(self):
        """The model's one column, left outside the zone the ticks moved:
        back at its centre (alone, its law holds everywhere; outside, it
        would only stretch the velocity model towards where the zone was)."""
        model = self.model()
        if len(model.columns) != 1 or not model.columns[0].placed() or model.extent is None:
            return
        column = model.columns[0]
        x_min, x_max, y_min, y_max = model.extent
        if not (x_min <= column.x <= x_max and y_min <= column.y <= y_max):
            spot = model.free_spot()
            if spot is not None:
                column.x, column.y = spot

    def _first_column(self):
        """The inputs of a model not generated yet start with ONE TDLaw as
        soon as they have a zone: at its centre, on the starting line, to
        edit — the 3D view previews what it makes and Generate is offered.
        Given once: removed by its reader, it does not come back."""
        held, model = self.held, self.model()
        if model.columns:
            held["seeded"] = True
        if (held.get("seeded") or self.models.current is not None or held.get("data")
                or model.extent_in_use() is None):
            return
        held["active"] = model.add_column(*(model.free_spot() or (None, None)))
        held["seeded"] = True

    def _column_times(self, cube):
        """The times a column added on `cube` gets its points at: those of
        the columns that make the velocity model, so it reads like them; with too few
        or too many of those, a dozen even steps over the velocity model's time range
        — never one point per layer, a hundred points in a track."""
        top, bottom = float(cube.t[0]), float(cube.t[-1])
        seen = sorted({round(float(twt), 3) for column in self.model().usable_columns()
                       for _depth, twt in column.law.rows() if top <= twt <= bottom})
        if 2 <= len(seen) <= MAX_START_POINTS + 1:
            return np.asarray(seen, float)
        return np.linspace(top, bottom, START_STEPS + 1)

    def _law_from_cube(self, easting, northing):
        """The velocity model's time-depth law at (x, y), at the times of
        `_column_times`: what a column added on a velocity model starts from (a
        column added on a pre-filled cube went astray when it started from
        the empty law): (start, points), None without a velocity model or a
        position."""
        cube = self.held["cube"]
        if cube is None or easting is None or northing is None or cube.layers < 1:
            return None
        times = self._column_times(cube)
        depths = np.asarray(cube.to_depth(np.full(len(times), float(easting)), np.full(len(times), float(northing)),
                                          times), float)
        start = (float(depths[0]), float(times[0]))
        points, (last_depth, last_twt) = [], start
        for depth, twt in zip(depths[1:].tolist(), times[1:].tolist()):
            if depth > last_depth and twt > last_twt:
                points.append((float(depth), float(twt)))
                last_depth, last_twt = depth, twt
        return (start, points) if points else None

    def _start_from_cube(self, column, force=False):
        """`column`'s law set to the velocity model's at its position: always when
        `force` (a column just added), else only when it has no point."""
        if not column.placed() or (column.law.points and not force):
            return
        found = self._law_from_cube(column.x, column.y)
        if found:
            column.law.start, column.law.points[:] = found

    # ---- its zone ----------------------------------------------------------------------

    def _zone_of_files(self):
        """The field's extent read from what the session holds, the model's
        own versions aside, a little wider. Of the files: their 2D and 3D
        grids, the rest only when these say nothing. Of a store, which would
        be read object by object: its lattice IJK grids alone, their extent
        is in their XML. Read again only when either changes. None without
        one."""
        try:
            query = self.query()
            own = self.ctx.time_depth_tree_grids() if getattr(self.ctx, "time_depth_tree_grids", None) else ()
            on_store = query.store()
            listed = getattr(self.ctx, "time_depth_lattice_uuids", None)
            lattices = [uuid for uuid in (listed() if on_store and listed is not None else ())
                        if uuid in on_store and uuid not in own]
            entries = [entry for entry in prefill.extent_entries(query.index())
                       if entry[0] not in own and entry[0] not in on_store]
            read_of = [entry[0] for entry in entries] + ["store", *lattices]
            if self.held["zone_read"] is not None and self.held["zone_read"][0] == read_of:
                return self.held["zone_read"][1]
            found = None
            quick = prefill.quick_entries(entries)
            for some in (quick, [entry for entry in entries if entry not in quick]):
                found = prefill.union(prefill.extent_of(query.fields(uuid)) for uuid, _kind, _title in some)
                if found is not None:
                    break
            found = prefill.union([found, *(prefill.extent_of(query.fields(uuid)) for uuid in lattices)])
            zone = prefill.padded(found) if found is not None else None
            self.held["zone_read"] = (read_of, zone)
            return zone
        except Exception as exc:
            print(f"[fespp] time-depth model: the extent of the files not read ({exc!r})", flush=True)
        return None

    def _auto_extent(self):
        """The zone with none typed: the files' extent; where they cannot say
        (a remote store), the objects ticked, a little wider."""
        zone = self._zone_of_files()
        if zone is not None:
            return zone
        bounds = self.data_bounds() if self.data_bounds is not None else None
        if not bounds or len(bounds) < 4:
            raise ValueError("nothing to take a zone from: tick an object, the extent reads what is loaded")
        x_min, x_max, y_min, y_max = (float(value) for value in bounds[:4])
        pad_x, pad_y = (x_max - x_min) * PAD, (y_max - y_min) * PAD
        return (x_min - pad_x, x_max + pad_x, y_min - pad_y, y_max + pad_y)

    def _try_auto_extent(self):
        """The extent taken from the data when there is one to read; True
        when taken (nothing loaded: nothing said, the chip reads "none yet")."""
        bounds = self.data_bounds() if self.data_bounds is not None else None
        if not bounds or len(bounds) < 4:
            return False
        self.model().extent = self._auto_extent()
        self.held["extent_auto"] = True
        return True

    def _auto_if_unset(self):
        """The loaded data's extent, taken when none is set nor being typed
        corner by corner: at every change, so a velocity model standing around its
        columns takes the data's once something is loaded."""
        if self.model().extent is None and all(value is None for value in self.held["draft"]):
            self._try_auto_extent()

    def _ensure_zone(self):
        """The model given a zone when nothing gave it one (nothing ticked,
        no TDLaw placed, none typed)."""
        model = self.model()
        if model.extent_in_use() is not None or any(value is not None for value in self.held["draft"]):
            return
        try:
            model.extent = self._auto_extent()
        except ValueError as exc:
            print(f"[fespp] time-depth model: no zone ({exc})", flush=True)
            return
        self.held["extent_auto"] = True
        self._changed()

    def _zone_follows_files(self, **_changes):
        """A file read or closed moves a zone nobody typed. True when it did."""
        if not self.held["extent_auto"]:
            return False
        zone = self._zone_of_files()
        if zone is None or tuple(zone) == tuple(self.model().extent or ()):
            return False
        self.model().extent = zone
        self._recentre_lone()
        self._changed()
        return True

    def _data_read(self, **_changes):
        """The pre-fill menu opens once a file is read; the first object
        ticked gives the model its zone, the column it starts with standing
        in it. The ticks do not move it after that: a model rewritten at
        each tick for nothing."""
        if (self.model().extent is None and all(value is None for value in self.held["draft"])
                and self._try_auto_extent()):
            self._recentre_lone()
            self._changed()
            return
        self.publish()

    # ---- the gestures --------------------------------------------------------------------

    def time_depth_law_edit(self, edit):
        """A gesture of the card (see the module): on the list of models, on
        the velocity of a grid of the data, on the inputs of the model; one
        refused changes nothing and is said in the log."""
        edit = dict(edit or {})
        operation = edit.get("op") or ""
        self.held["refusal"] = ""
        if operation == "model_activate":
            self.choice.pick(edit.get("value"))
            return
        if operation == "generate":
            self._generate()
            return
        if self.held.get("data"):
            self._edit_data_model(operation, edit)
            return
        self.held["note"] = ""
        try:
            done = self._edit_inputs(operation, edit)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            print(f"[fespp] time-depth law: gesture refused: {edit!r} ({exc})", flush=True)
            return
        if done:
            print(f"[fespp] journal time-depth law: {edit}", flush=True)
            self.held["touched"] = True
            self._changed()

    def time_depth_from_grid(self, path):
        """The trees' "Use as velocity model" on a grid or one of its
        properties (units/time_depth/models)."""
        self.choice.from_grid_row(path)

    def _refuse(self, why):
        """A gesture refused: the card says why, its list put back."""
        self.held["refusal"] = why
        self.held["refused"] += 1
        self.publish()

    def _generate(self):
        """The inputs entered become a velocity model, the active one: a
        TDLaw converts, and there is a zone to stand on."""
        model = self.model()
        if self.models.current is not None:
            return
        if not model.has_law():
            self._refuse("a velocity model needs a TDLaw: enter one by hand, or read the wells'")
            return
        if model.extent_in_use() is None:
            try:
                model.extent = self._auto_extent()
                self.held["extent_auto"] = True
            except ValueError as exc:
                print(f"[fespp] time-depth model: not generated, no zone ({exc})", flush=True)
                self._refuse("a velocity model needs a zone: enter its corners, place a TDLaw or tick an object")
                return
        if model.problems():
            self._refuse(model.problems()[0])
            return
        self.models.generate()
        self.held["touched"] = True
        print(f"[fespp] journal time-depth law: {self.models.active()['name']} generated", flush=True)
        self._changed()

    def _edit_data_model(self, operation, edit):
        """A gesture on a grid of the data read as it is: its velocity's kind
        and where its values stand, set on the property
        (app/features/property_types), or another of its properties as its
        velocity; anything else refused."""
        velocity = self.held.get("velocity") or {}
        if operation in ("velocity_kind", "velocity_at") and velocity.get("path"):
            if operation == "velocity_kind" and getattr(self.ctx, "property_type_set", None):
                kind = READ_AS.get(str(edit.get("reading") or ""), str(edit.get("kind") or ""))
                self.ctx.property_type_set(velocity["path"], kind)
            elif operation == "velocity_at" and getattr(self.ctx, "property_position_set", None):
                self.ctx.property_position_set(velocity["path"], str(edit.get("at") or ""))
            self.publish()
            return
        if operation == "velocity_property":
            self.choice.pick_property(edit.get("path"))
            return
        self._refuse("a grid of the data takes its velocity from one of its properties: choose New velocity"
                     " model to fill one from the wells or by hand")

    def _edit_inputs(self, operation, edit):
        """An edit of the inputs — the columns, their laws, the zone, the
        layers, the cells: True when done; False when it ends here (the
        source chosen, a Pre-fill asked, a gesture the card does not know)."""
        if operation == "source":
            self._choose_source(str(edit.get("value") or ""))
            return False
        if operation == "prefill":
            self.prefills.prefill(str(edit.get("what") or ""))
            return False
        edit_of = {"add_column": self._add_column, "set_column": self._set_column,
                   "name_column": self._name_column, "del_column": self._del_column,
                   "active": lambda gesture: self._activate_column(gesture["index"]), "cell": self._set_cell,
                   "clear_cells": self._clear_cells, "cube_set": self._cube_set, "cube_auto": self._cube_auto}
        if operation in edit_of:
            edit_of[operation](edit)
            return True
        if operation not in ("set", "add", "del", "reset"):
            print(f"[fespp] time-depth law: gesture refused: {edit!r}", flush=True)
            return False
        self._edit_points(operation, edit)
        return True

    def _choose_source(self, what):
        """Where the velocity comes from, chosen in the card: a Pre-fill,
        asked; TDLaws by hand; a property is none of the session's own model."""
        if what in PREFILLED:
            self.prefills.prefill(what)
            self.held["refused"] += 1        # the card shows the source again until the read ends
            self.publish()
        elif what == BY_HAND:
            self.held["prefilled"] = ""
            self.publish()
        else:
            self.held["refusal"] = ("the session's own model holds no property: its TDLaws make its"
                                    " velocity — choose a grid of the data to read one of its properties")
            self.held["refused"] += 1
            self.publish()

    def _add_column(self, edit):
        """A column added — where the gesture says, at the centre, or with no
        place —, the active one; on a velocity model it starts from the
        model's own law where it stands."""
        model = self.model()
        self._auto_if_unset()              # the centre is the data's when there is some
        easting, northing = edit.get("x"), edit.get("y")
        if edit.get("at") == "centre":
            easting, northing = model.free_spot() or (None, None)
        had = bool(model.columns)
        self.held["active"] = model.add_column(easting, northing)
        column = model.columns[self.held["active"]]
        column.name = str(edit.get("name") or "").strip()[:40] or None
        if had and not column.placed():
            # among others, it takes the velocity model's law where it is placed
            column.law.points.clear()
        self._start_from_cube(column, force=True)

    def _set_column(self, edit):
        """A column placed; one without a point takes the velocity model's
        law there."""
        model = self.model()
        column = model.columns[int(edit["index"])]
        if edit.get("at") == "free":
            # the Active row's "Place it": where "+ Column > at
            # the centre" would put a new one
            self._auto_if_unset()
            spot = model.free_spot()
            if spot is None:
                raise ValueError("no extent to place the TDLaw in")
            column.x, column.y = spot
        if edit.get("x") is not None:
            column.x = float(edit["x"])
        if edit.get("y") is not None:
            column.y = float(edit["y"])
        self._start_from_cube(column)

    def _name_column(self, edit):
        """A column named; no name, it is numbered."""
        column = self.model().columns[int(edit["index"])]
        name = str(edit.get("name") or "").strip()
        column.name = name[:40] or None

    def _del_column(self, edit):
        """A column deleted."""
        del self.model().columns[int(edit["index"])]

    def _activate_column(self, index):
        """The column `index` the one the point gestures act on."""
        index = int(index)
        if not 0 <= index < len(self.model().columns):
            raise IndexError("no such column")
        self.held["active"] = index

    def _set_cell(self, edit):
        """One cell of the velocity model set by hand (the Values card on the
        model's grid): kept while the velocity model keeps its shape."""
        cube = self.held["cube"]
        if cube is None:
            raise ValueError("no velocity model to edit")
        self.model().set_cell(edit["k"], edit["j"], edit["i"], edit["v"], cube.v.shape)

    def _clear_cells(self, _edit):
        """The cells set by hand let go."""
        model = self.model()
        model.cells.clear()
        model.cells_shape = None

    def _cube_set(self, edit):
        """The zone, the cells, the layers, the time range set; the four
        corners entered one by one are kept as a draft until all four are
        there."""
        model = self.model()
        if any(edit.get(corner) is not None for corner in CORNERS):
            extent = list(model.extent) if model.extent else list(self.held["draft"])
            for index, corner in enumerate(CORNERS):
                if edit.get(corner) is not None:
                    extent[index] = float(edit[corner])
            self.held["draft"] = extent
            model.extent = tuple(extent) if all(value is not None for value in extent) else None
            self.held["extent_auto"] = False
        for count in LAYOUT:
            if edit.get(count) is not None:
                setattr(model, count, max(1, min(200, int(edit[count]))))
        if edit.get("t0") is not None or edit.get("t1") is not None:
            top = float(edit["t0"]) if edit.get("t0") is not None else model.trange[0]
            bottom = float(edit["t1"]) if edit.get("t1") is not None else model.trange[1]
            if bottom <= top:
                raise ValueError("the time range ends later than it starts")
            model.trange = (top, bottom)

    def _cube_auto(self, _edit):
        """The zone the files' extent again (a corner emptied), following the
        files read until one is typed."""
        self.model().extent = self._auto_extent()
        self.held["extent_auto"] = True

    def _edit_points(self, operation, edit):
        """A gesture on the law of the active column — a point set, added,
        deleted, the law reset; a gesture on a track names its column, which
        becomes the active one."""
        if edit.get("column") is not None:
            self._activate_column(edit["column"])
        law = self._edited()
        if operation == "set":
            index = int(edit["index"])
            if edit.get("velocity") is not None:
                law.set_velocity(index, edit["velocity"])
            elif index == 0:
                law.set_start(depth=edit.get("depth"), twt=edit.get("twt"))
            else:
                law.set_point(index - 1, depth=edit.get("depth"), twt=edit.get("twt"))
        elif operation == "add":
            law.add_point(depth=edit.get("depth"), twt=edit.get("twt"))
        elif operation == "del":
            if int(edit["index"]) < 1:
                raise IndexError("the start is moved, not deleted")
            law.del_point(int(edit["index"]) - 1)
        else:
            law.points.clear()

    # ---- the session ---------------------------------------------------------------------

    def _doc_of(self, fields, entry):
        """A model's fields as the session keeps them; `entry` None, the
        inputs of one not generated yet (`generated` false)."""
        if fields.get("data"):
            # a grid of the data read as it is: named, a restore reads it again
            return {"name": entry["name"], "from": entry["from"], "data": fields["data"],
                    "velocity": (fields.get("velocity") or {}).get("path") or ""}
        model = fields["model"]
        uuids = getattr(self.ctx, "time_depth_tree_uuids", lambda _model_id: None)(entry["id"]) if entry else None
        return {**model.to_dict(), "extent_from": extent_from(model, fields["extent_auto"]),
                "active": fields["active"], **({} if fields["touched"] else {"touched": False}),
                **({"name": entry["name"]} if entry else {"generated": False}),
                **({"uuids": uuids} if uuids else {}),
                **({"from": entry["from"]} if entry and entry["from"] else {}),
                **({"prefilled": fields["prefilled"]} if fields["prefilled"] else {})}

    def doc(self):
        """The active model as the session keeps it — with none, the inputs
        of the one to generate —, with where its zone comes from and the
        column edited, its name; the others under `others`."""
        others = [{**self._doc_of(entry, entry), **({"converting": True} if entry["id"] == self.models.serving else {})}
                  for entry in self.models.parked()]
        return {**self._doc_of(self.held, self.models.active()), **({"others": others} if others else {})}

    def _read_doc(self, doc):
        """The active model is the one `doc` holds."""
        held = self.held
        held["model"] = model = Model.from_dict(doc)
        try:
            held["active"] = max(0, min(int(doc.get("active") or 0), len(model.columns) - 1))
        except (TypeError, ValueError) as exc:
            print(f"[fespp] time-depth model: the active column not read ({exc})", flush=True)
            held["active"] = 0
        held["extent_auto"] = doc.get("extent_from") == "data"
        held["prefilled"] = doc.get("prefilled") if doc.get("prefilled") in PREFILLED else ""
        held["touched"] = doc.get("touched", True)
        # a document's TDLaws are its own: none is added to them
        held["seeded"] = True
        self._rebuild()

    def restore(self, doc):
        """Every model of the session replaced by those of `doc`. A model of
        the data — a grid read as it is — holds nothing to put back: the
        active one is read again once the session's reads are in
        (`restore_data`), a parked one is chosen again in the card."""
        forget = getattr(self.ctx, "time_depth_tree_forget", None)
        if forget is not None:
            forget()
        self.models.reset()
        self.held.update(blank())
        self.data_to_read = None
        inputs, converting = None, None
        for one in [*(doc.get("others") or ()), doc]:
            if one.get("data"):
                if one is doc:
                    self.data_to_read = {key: one.get(key) for key in ("data", "velocity", "from")}
                continue
            if not_generated(one):
                inputs = one if one is doc else inputs
                continue
            model_id = self.models.add(str(one.get("name") or "") or None, str(one.get("from") or ""),
                                       one.get("uuids"))
            self._read_doc(one)
            converting = model_id if one.get("converting") else converting
        if inputs is not None:
            # the inputs the session was saved with, and the model that
            # converted meanwhile (the last one, in a document that names none)
            if converting is not None:
                self.models.switch(converting)
            self.models.to_draft()
            if inputs.get("touched", True):
                self._read_doc(inputs)
        self._changed()

    def restore_data(self):
        """The session's reads are in: its model of the data is read again
        (app/session_host calls this after them)."""
        saved, self.data_to_read = self.data_to_read, None
        if saved:
            self.choice.again(saved)

    # ---- what the card follows -----------------------------------------------------------

    def _check_prefills(self, **_changes):
        """A view opened or the tree changed: what the Pre-fill menu
        announces is checked again (units/time_depth/prefills)."""
        self.prefills.check()

    def lattice_rows_publish(self, **_changes):
        """The rows of the tree's lattice grids published again
        (units/time_depth/models)."""
        rows = self.choice.lattice_rows()
        if self.tree is not None:
            # what files a row under Seismic, for whatever sorts by family
            self.tree.lattice_rows = frozenset(rows)
        if rows != list(getattr(self.state, "ui_cube_grid_rows", None) or []):
            self.state.ui_cube_grid_rows = rows
            self.publish()

    def _adopt_after_read(self, **_changes):
        """A read ended: the grid chosen in the card is taken once its
        velocity is in."""
        self.choice.adopt_when_read("the read")

    def _adopt_after_loading(self, **_changes):
        """The load ended: the grid chosen in the card is taken, or the card
        says why not."""
        self.choice.adopt_when_read("ui_loading")


def column_name(column, index):
    """The name a column is shown by: its own, else "TDLaw<n>"."""
    return column.name or f"TDLaw{index + 1}"


def law_rows(law):
    """The law's rows for the view: the start first, each point with the
    velocity of the interval above it."""
    law.points.sort()          # a row's index is its depth order
    velocities = law.velocities()
    return [{"depth": depth, "twt": twt, "velocity": (velocities[index - 1] if index else None)}
            for index, (depth, twt) in enumerate(law.rows())]


def column_states(model):
    """The columns of `model` as the card shows them: their name, place,
    rows and what keeps them from converting."""
    states = []
    for index, column in enumerate(model.columns):
        why = model.why_left_out(column)
        problems = column.law.problems() + (["no position: enter its easting and northing"]
                                            if "not placed" in why else [])
        states.append({"name": column_name(column, index), "x": column.x, "y": column.y,
                       "rows": law_rows(column.law), "problems": problems, "why": why, "valid": not problems})
    return states


def extent_from(model, auto):
    """Where the extent of `model` comes from: "data" (nothing typed, `auto`),
    "typed", "columns" (a square around them: nothing set), None."""
    if model.extent is not None:
        return "data" if auto else "typed"
    return "columns" if model.extent_in_use() is not None else None


def not_generated(one):
    """Whether `one` (a model of a document) holds the inputs of a model
    not generated. A document older than `generated` names its models
    but the default one: that one is a model when somebody touched it
    and its law converts."""
    if "generated" in one:
        return not one["generated"]
    if one.get("name"):
        return False
    return one.get("touched", True) is False or not Model.from_dict(one).has_law()
