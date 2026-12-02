"""The Pre-fill of the time-depth model: TDLaws read from the files on the query
channel, nothing loaded in the views: the question first (the shared box), the
reads on a yes (engine/time_depth_prefill). What it reads replaces the columns
of the active model, whose memory is the card's (units/time_depth `held`).
"""
from fesviz.engine import time_depth_prefill as prefill
from fesviz.engine.utils import numfmt

#: what a pick of the markers says when no surface's elevations could be read
NO_SURFACE_READ = ("the surfaces' elevations could not be read on the query channel"
                   " (a server whose plugin predates them reads none)")


class Prefills:
    """The Pre-fill entries of the T→D model view's card: what each would
    give (`counts`), the wells' trajectories read while the card is open
    (`check`), a pick (`prefill`).

    - `held`: the card's memory of the model it shows (units/time_depth);
    - `changed()`: the model changed; `publish()`: the card written again (units/time_depth);
    - `ask(question, on_yes, on_no)`: the shared question box (app/features/tick_question), None without one;
    - `query()`: the reader's query channel (engine/repo_query);
    - `channels()`, `markers()`, `grids()`: the tree's log channels, marker frames and 2D grids by domain;
    - `trajectories()`: its wells' trajectories [(well, uuid)];
    - `defer(name, fn, views)`: one turn later behind the bar of `views` (app/features/heavy), None without one;
    - `card_views()`: the views with the model's card open.
    """

    def __init__(self, held, *, changed, publish, ask, query, channels, markers, grids, trajectories=None,
                 defer=None, card_views=None):
        self.held = held
        self.changed = changed
        self.publish = publish
        self.ask = ask
        self.query = query
        self.channels = channels
        self.markers = markers
        self.grids = grids
        self.trajectories = trajectories
        self.defer = defer
        self.card_views = card_views
        # a well -> it stands on one vertical. Read once each.
        self.is_vertical = {}

    # ---- what the menu announces -------------------------------------------------------

    def counts(self):
        """What each Pre-fill entry gives, for the menu (0 greys the entry):
        the vertical wells with a time log, a sonic log, markers, the deviated
        ones left out, and the 2D grids in time and in depth — the tree walked
        at every publish, milliseconds, nothing read (`check` reads what it does
        not know yet)."""
        counted = {"wells": 0, "wells_out": 0, "sonic": 0, "sonic_out": 0, "markers": 0, "markers_out": 0,
                   "time_grids": 0, "depth_grids": 0}
        try:
            channels = self.channels()
            grids = self.grids()
            wells, wells_out = self._kept([log[0] for log in prefill.pick_time_logs(channels)])
            sonic, sonic_out = self._kept([log[0] for log in prefill.pick_sonic_logs(channels)])
            markers, markers_out = self._kept(sorted({well for well, *_rest in self.markers()}))
            counted.update(wells=wells, wells_out=wells_out, sonic=sonic, sonic_out=sonic_out,
                           markers=markers, markers_out=markers_out,
                           time_grids=int(grids.get("time", 0)), depth_grids=int(grids.get("depth", 0)))
        except Exception as exc:
            print(f"[fespp] time-depth pre-fill: the tree could not be counted ({exc!r})", flush=True)
        return counted

    def check(self):
        """While the card is open, what the menu announces is what a pick
        gives, for the wells at hand (`_unread`)."""
        views = self.card_views() if self.card_views is not None else []
        if not views or self.defer is None:
            return
        try:
            if not self._unread():
                return
        except Exception as exc:
            print(f"[fespp] time-depth pre-fill: the wells could not be listed ({exc!r})", flush=True)
            return
        self.defer("time-depth wells", self._read_wells, views=views)

    def _kept(self, wells):
        """(how many of `wells` are vertical, how many are not): a well not read
        yet counts as vertical."""
        deviated = sum(1 for well in wells if self.is_vertical.get(well) is False)
        return len(wells) - deviated, deviated

    def _on_vertical(self, items):
        """The `items` (a well first) of the wells not known to be deviated."""
        return [item for item in items if self.is_vertical.get(item[0]) is not False]

    def _unread(self):
        """The wells not read yet whose trajectory is at hand, a file's: a
        store's is a request, and there a pick says what it found."""
        on_store = getattr(self.query(), "store", lambda: ())()
        return [(well, uuid) for well, uuid in (self.trajectories() if self.trajectories is not None else ())
                if well not in self.is_vertical and uuid not in on_store]

    def _read_wells(self):
        """Each well not read yet: its trajectory's extent, on the query channel."""
        try:
            query = self.query()
            for well, uuid in self._unread():
                self.is_vertical[well] = prefill.extent_vertical(query.fields(uuid))
        except Exception as exc:
            print(f"[fespp] time-depth pre-fill: the wells could not be read ({exc!r})", flush=True)
        self.publish()

    # ---- a pick ------------------------------------------------------------------------

    def prefill(self, what):
        """A pre-fill from the files, on the query channel, nothing loaded
        in the views: the question first (the shared box), the reads on a
        yes (engine/time_depth_prefill)."""
        if self.ask is None:
            raise ValueError("no question box to ask through")
        pick = {"wells": self._prefill_wells, "sonic": self._prefill_sonic,
                "markers": self._prefill_markers}.get(what)
        if pick is None:
            raise ValueError("unknown pre-fill")
        pick()

    def _say(self, note):
        """What a pre-fill could not do: a band in the card, until the next edit."""
        self.held["note"] = note
        self.held["refusal"] = note
        self.publish()

    def _set_columns(self, columns, note, kind):
        """The model's columns replaced by `columns` [(name, (x, y),
        points, source)], read by the Pre-fill `kind`."""
        model = self.held["model"]
        model.columns = []
        for name, (easting, northing), points, source in columns:
            column = model.columns[model.add_column(easting, northing)]
            column.name = prefill.column_name(name)
            column.source = source
            column.law.points[:] = [(float(depth), float(twt)) for depth, twt in points]
        self.held["active"] = 0
        self.held["note"] = note
        self.held["prefilled"] = kind
        self.held["touched"] = True
        self.changed()

    def _replaced(self):
        """What a pre-fill of columns says of the current ones."""
        count = len(self.held["model"].columns)
        return f" The {count} current TDLaw{'s are' if count > 1 else ' is'} replaced." if count else ""

    def _vertical(self, read):
        """The reads of vertical wells, and what says the deviated ones
        left out: a TDLaw stands for ONE place, a well not wholly vertical makes
        none, even where its log is."""
        kept, gone = prefill.vertical_only([one for one in read if self.is_vertical.get(one[0]) is not False])
        gone += [one[0] for one in read if self.is_vertical.get(one[0]) is False]
        self.is_vertical.update((well, False) for well in gone)
        return kept, (f" · {numfmt.plural(len(gone), 'deviated well', 'deviated wells')} left out"
                      if gone else "")

    def _prefill_wells(self):
        """The time logs of the vertical wells, a TDLaw each, on a yes."""
        every = prefill.pick_time_logs(self.channels())
        logs = self._on_vertical(every)
        if not logs:
            self._say("the wells with a time log are all deviated" if every
                      else "no well carries a time log (a channel in s or ms)")
            return
        query = self.query()
        wells_said = numfmt.plural(len(logs), "well", "wells")
        names = logs_named(logs)

        def read_logs():
            read, deviated = self._vertical([(well, title, prefill.log_samples(query.fields(uuid)))
                                             for well, uuid, title, _uom in logs])
            columns, step = prefill.wells_columns(read)
            if not columns:
                self._say(f"the time logs of {wells_said}: none of a vertical well holds two usable samples"
                          + deviated)
                return
            self._set_columns(columns, f"{len(columns)} TDLaws from the wells' time logs, every {step:g} m"
                              + left_out(read, columns, "two usable samples") + deviated, "wells")

        self.ask({"title": f"Read the time logs of {wells_said}?",
                  "body": (not_vertical_said(every, logs, "a time log")
                           + f"{names}: their samples are read on the query channel, nothing is loaded in the views."
                           " One TDLaw per vertical well (a deviated one is left out), named after it, placed"
                           f" where the log is, its points on a depth step shared by all (about"
                           f" {prefill.LAYERS_WANTED} layers)." + self._replaced()),
                  "ok": "Read"}, read_logs, None)

    def _top_twt(self, easting, northing, depth):
        """The two-way time at a sonic log's top: the current model's there
        when it converts, else from the zero at REPLACEMENT_V."""
        cube = self.held["cube"]
        if cube is not None:
            try:
                return float(cube.to_time([easting], [northing], [depth])[0])
            except (IndexError, ValueError, ZeroDivisionError) as exc:
                print(f"[fespp] time-depth pre-fill: the model gave no time at a log's top ({exc!r})", flush=True)
        return 2000.0 * depth / prefill.REPLACEMENT_V

    def _prefill_sonic(self):
        """The sonic logs of the vertical wells integrated, a TDLaw each, on a yes."""
        every = prefill.pick_sonic_logs(self.channels())
        logs = self._on_vertical(every)
        if not logs:
            self._say("the wells with a sonic log are all deviated" if every
                      else "no well carries a sonic log (DT in us/ft or us/m, Vp in m/s or ft/s)")
            return
        query = self.query()
        wells_said = numfmt.plural(len(logs), "well", "wells")
        above = ("the current model's time there" if self.held["cube"] is not None
                 else f"{prefill.REPLACEMENT_V:g} m/s from the zero")
        lowest, highest = prefill.VP_RANGE

        def read_logs():
            read, deviated = self._vertical([(well, title, prefill.sonic_samples(query.fields(uuid), self._top_twt))
                                             for well, uuid, title, _uom in logs])
            columns, step = prefill.wells_columns(
                read, describe=lambda title, samples: f"{title} integrated from {samples[0][2]:.0f} m")
            if not columns:
                self._say(f"the sonic logs of {wells_said}: none of a vertical well holds two usable values"
                          + deviated)
                return
            self._set_columns(columns, f"{len(columns)} TDLaws from the wells' sonic logs, every {step:g} m"
                              + left_out(read, columns, "two usable values") + deviated, "sonic")

        self.ask({"title": f"Integrate the sonic logs of {wells_said}?",
                  "body": (not_vertical_said(every, logs, "a sonic log")
                           + f"{logs_named(logs)}: their values are read on the query channel, nothing is loaded in"
                           f" the views. Each log is integrated down from its top (two-way time = 2 Σ dz / v,"
                           f" a velocity outside {lowest:g}–{highest:g} m/s dropped as a spike); above its top,"
                           f" {above}. One TDLaw per vertical well (a deviated one is left out), named after it,"
                           " placed where the log is, its points on a depth step shared by all." + self._replaced()),
                  "ok": "Read"}, read_logs, None)

    def _prefill_markers(self):
        """The markers of the vertical wells read on the surface in time of
        their interpretation, a TDLaw each, on a yes."""
        every = self.markers()
        frames = self._on_vertical(every)
        if not frames:
            self._say("the wells with markers are all deviated" if every else "no well carries markers")
            return
        query = self.query()
        in_time = [surface for surface in surfaces_of(query) if surface["time"]]
        if not in_time:
            self._say("no surface in time to read the markers on")
            return
        # a marker reads the grid in time of ITS interpretation, by uuid,
        # never by name, and only when the interpretation has one: with
        # several, which one would it be?
        by_interp = {}
        for surface in in_time:
            if surface["interp"]:
                by_interp.setdefault(surface["interp"], []).append(surface)
        single = {interp: surfaces[0] for interp, surfaces in by_interp.items() if len(surfaces) == 1}
        wells_said = numfmt.plural(len({well for well, *_rest in frames}), "well", "wells")
        self.ask({"title": f"Read the markers of {wells_said} on the time horizons?",
                  "body": (not_vertical_said(every, frames, "markers")
                           + markers_said(len(single), len(by_interp) - len(single)) + self._replaced()),
                  "ok": "Read"}, lambda: self._read_markers(query, frames, single, wells_said), None)

    def _read_markers(self, query, frames, single, wells_said):
        """The markers of `frames` read, each on the surface in time of its
        interpretation (`single`: {interpretation uuid: its one surface in
        time}), a TDLaw per vertical well."""
        xml = xml_of(query, [uuid for _well, uuid, _title, _titles in frames])
        by_well = {}
        for well, uuid, _title, _titles in frames:
            interps = prefill.marker_interpretations(xml.get(uuid))
            by_well.setdefault(well, []).extend(prefill.marker_points(query.fields(uuid), interps))
        surface_at = {}     # interpretation uuid -> (at, extent) | None
        for interp in sorted({marker[0] for markers in by_well.values() for marker in markers} & set(single)):
            surface_at[interp] = surface_times(query, single[interp])
        if not any(found is not None for found in surface_at.values()):
            self._say(NO_SURFACE_READ if surface_at else "no marker's interpretation has one surface in time")
            return

        def time_of(interp, _title, easting, northing):
            found = surface_at.get(interp)
            return found[0](easting, northing) if found is not None else None

        read, deviated = self._vertical([(well, "markers", prefill.marker_samples(markers, time_of))
                                         for well, markers in by_well.items()])
        columns, step = prefill.wells_columns(
            read, least=1, describe=lambda _title, samples: f"{len(samples)} markers on the time horizons")
        if not columns:
            self._say(f"the markers of {wells_said}: none of a vertical well stands on the surface in time"
                      " of its interpretation" + deviated)
            return
        used = sum(1 for found in surface_at.values() if found is not None)
        self._set_columns(columns, f"{len(columns)} TDLaws from the markers on {used}"
                                   f" time horizons, every {step:g} m" + left_out(read, columns, "a marker on one")
                          + deviated, "markers")


def xml_of(query, uuids):
    """{uuid: its XML} of the distinct, non-empty `uuids`, in one
    round trip on the query channel `query`."""
    wanted = sorted({uuid for uuid in uuids if uuid})
    reader = getattr(query, "xml", None)
    if not wanted or reader is None:
        return {}
    return dict(zip(wanted, reader(wanted)))


def surfaces_of(query):
    """The 2D grids of the files and what pairs them, read on the query
    channel (their XML, their interpretation's, their feature's, their
    CRS): [{uuid, title, interp, feature, time, factor}] — `title` the
    feature's name, `interp` the interpretation's uuid, `time` a time
    CRS, `factor` its unit to the ms."""
    entries = [(entry["uuid"], entry.get("title") or "") for entry in query.index() or ()
               if entry.get("type") == "Grid2dRepresentation"]
    representations = xml_of(query, [uuid for uuid, _title in entries])
    refs = {uuid: prefill.xml_refs(representations.get(uuid), "RepresentedInterpretation", "LocalCrs")
            for uuid, _title in entries}
    interpretations = xml_of(query, [ref[0] for ref in refs.values()])
    features = {interp: prefill.xml_refs(text, "InterpretedFeature") for interp, text in interpretations.items()}
    names = xml_of(query, [feature[0] for feature in features.values()])
    surfaces = []
    for uuid, title in entries:
        interp, crs, _own = refs[uuid]
        feature, interp_title = features.get(interp, ("", ""))
        feature_title = prefill.xml_refs(names.get(feature))[-1]
        name = next((text for text in (feature_title, interp_title, title) if text and text != "|UNNAMED|"), title)
        crs_fields = query.fields(crs) if crs else {}
        in_time = str(crs_fields.get("time_crs", "")).lower() == "true"
        factor = (prefill.time_factor(crs_fields.get("time_unit")) or 1.0) if in_time else 1.0
        surfaces.append({"uuid": uuid, "title": name, "interp": (interp or "").lower(), "feature": feature,
                         "time": in_time, "factor": factor})
    return surfaces


def surface_times(query, surface):
    """(at, extent) of `surface` counted downward — a time in ms, a
    depth in m — None when its elevations cannot be read."""
    reader = getattr(query, "surface", None)
    fields = reader(surface["uuid"]) if reader is not None else {}
    found = prefill.surface_reader(fields)
    if found is None:
        return None
    return prefill.oriented(found[0], fields, surface["factor"]), found[1]


def logs_named(logs):
    """"W1 (DT), W2 (DT_EDIT), …" — the logs a question names, each well
    by its column's name."""
    return (", ".join(f"{prefill.column_name(well) or well} ({title})" for well, _uuid, title, _uom in logs[:8])
            + (", …" if len(logs) > 8 else ""))


def left_out(read, columns, why):
    """" · 2 without <why>", or "" when every read made a column."""
    left = len(read) - len(columns)
    return f" · {left} without {why}" if left > 0 else ""


def not_vertical_said(every, kept, what):
    """What a question says first of the wells with `what` that are not
    vertical: they make no TDLaw."""
    gone = sorted({item[0] for item in every} - {item[0] for item in kept})
    if not gone:
        return ""
    names = ", ".join(gone[:6]) + (f" and {len(gone) - 6} more" if len(gone) > 6 else "")
    return (f"{numfmt.plural(len(gone), 'well', 'wells')} with {what} {'is' if len(gone) == 1 else 'are'}"
            f" not vertical and {'is' if len(gone) == 1 else 'are'} NOT taken into account: {names}. ")


def markers_said(single, several):
    """What the question of the markers says of the surfaces in time: `single`
    interpretations have one, `several` more than one."""
    return (f"{numfmt.plural(single, 'interpretation has', 'interpretations have')} one surface"
            " in time" + (f", {several} more than one: their markers point at no single time horizon"
                          " and are NOT taken into account" if several else "")
            + ". Each marker is read on the surface in time of its own interpretation (by its uuid):"
            " its depth against the surface's two-way time. On the query channel, nothing is loaded"
            " in the views. One TDLaw per vertical well (a deviated one is left out), its points"
            " on a depth step shared by all.")
