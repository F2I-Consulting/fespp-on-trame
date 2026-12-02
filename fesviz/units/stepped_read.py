"""A big read goes step by step (engine/progressive_load).

What is ticked shows as it arrives, and Stop ends the read: the selection
reaches `fespp_data_selectors` in growing steps, each one a load of its own,
and the server loop is free between two of them, so Stop, a "clear all" or a
new tick get in (a single load holds the server for its whole length and
cannot be stopped). `ui_load_progress` is the pill at the bottom of the view
that says how far the read is and carries Stop (fesviz.__main__); a read in
one go puts the loading veil up first."""
import asyncio
import functools
import os
import sys
import time

from fesviz.app.views import per_view_state
from fesviz.engine import data_load
from fesviz.engine import node_facts
from fesviz.engine import progressive_load
from fesviz.engine import repo_query
from fesviz.engine import tick_confirm
from fesviz.units.base import Unit

# A grid of this many cells or more is announced before it is read: its
# read holds the server for a while, and the reader should know why.
BIG_CELLS = 5_000_000


def veil_text(delta):
    """What the loading veil says of a read that changes the selection by
    `delta` items: it counts what CHANGES, so unticking one item of twelve
    is not "loading 11 items"."""
    if delta > 0:
        return f"Loading {delta} checked item{'s' if delta != 1 else ''}…"
    if delta < 0:
        return f"Unloading {-delta} item{'s' if delta != -1 else ''}…"
    return "Updating the selection…"


class SteppedRead(Unit):
    """The server side of the page's wait while the selection is read (the
    pill at the bottom of the views and its Stop, the loading veil,
    fesviz/__main__): the selection read at once or step by step, a restored
    session's reads, a panel's tick read into no 3D view.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, the tree, the active data source and the render
    scheduler. The rest is named:

    - `apply_selection(paths, ask, on_no, push, on_go, shown)`: the selection set and read (units/tick_question);
    - `frame_first(view_id)`: a view framed on its data, True when it was (units/globe, made after this unit);
    - `osdu_etp`: the OSDU tab's connection: its credentials, its token's end, its session lost (units/osdu_etp);
    - `progressive`: the stepped read's state (a dict of app/boot; the dataspace explorer reads it too);
    - `say(text)`: the session-wide snackbar (app/features/node_helpers);
    - `set_selection(paths)`: the selection made what is loaded, its rules not run (units/tick_question).

    In `progressive`, `gen` numbers the selections: a newer one supersedes a
    stepped read still running. `per_object`: the seconds one object took on
    the last stepped read, by source ("file", or the server's URL): what
    sizes the first step of the next one (engine/progressive_load.first_batch).
    """

    # the pill's Stop, and a restored session's reads (app/session_host)
    controllers = ("load_stop", "session_select")
    # the pill: how far a read in steps is ({running, done, total, where,
    # note, stopping}); the veil of a read in one go and its sentence
    owned_keys = {"ui_load_progress": {}, "ui_loading": False, "view_loading_message": "Loading... Please wait."}

    def __init__(self, core, *, apply_selection, frame_first, osdu_etp, progressive, say, set_selection):
        self.active_data_source = core.active_data_source
        self.scheduler = core.scheduler
        self.apply_selection = apply_selection
        self.frame_first = frame_first
        self.osdu_etp = osdu_etp
        self.progressive = progressive
        self.say = say
        self.set_selection = set_selection
        super().__init__(core)

    def progress(self, **fields):
        """The pill's state written, pushed at once."""
        self.state.ui_load_progress = dict(fields)
        self.state.flush()

    # ---- the nodes of a read ------------------------------------------------------

    def _big_grids(self, paths):
        """"velocity_dataset: 94.7 M cells" for each IJK grid among `paths`
        whose XML counts BIG_CELLS cells or more, in one round trip; a grid
        whose XML is not at hand is not announced."""
        grids = {uuid: self.tree.find_title(self.tree.find_node_id(path)) or "a grid"
                 for uuid, path in self.tree.ijk_grids_of(paths).items()}
        if not grids:
            return []
        try:
            texts = repo_query.object_xml(self.active_data_source.get_source(), list(grids))
        except Exception as exc:
            print("[fespp] load: the grids' sizes not read:", exc, flush=True)
            return []
        announced = []
        for (_uuid, title), text in zip(grids.items(), texts):
            cells = tick_confirm.ijk_cells(text)
            if cells >= BIG_CELLS:
                announced.append(f"{title}: {cells / 1e6:.1f} M cells")
        return announced

    def _holds_back(self, path):
        """A node whose tick selects its whole subtree in the reader (a
        folder): kept for the last step of a stepped read, or it would load
        its subtree at once."""
        node_id = self.tree.find_node_id(path)
        if node_id is None:
            return False
        from fesviz.engine import element_type
        try:
            return element_type.for_kind(self.tree.find_type(node_id)).propagates_selection()
        except Exception as exc:
            print(f"[fespp] holds_back {path}: {exc}", file=sys.stderr, flush=True)
            return False

    def _owner_of(self, path):
        """The lot a leaf belongs to in a stepped read: its wellbore (a
        trajectory, its frames, their channels and markers arrive together),
        else its grid (the properties of one grid), else itself."""
        node_id = self.tree.find_node_id(path)
        if node_id is None:
            return path
        for kind in ("Wellbore", "GridContainer", "IjkGrid", "UnstructuredGrid"):
            owner = self.tree.find_parent_node_id_with_type(node_id, kind)
            if owner is not None and owner != node_id:
                return self.tree.find_path(owner) or path
        return path

    def is_object_path(self, path):
        """An object the reader reads — a representation, a property, a
        well — and not a folder: what a server read downloads one by one."""
        return self.tree.find_node_id(path) is not None and not self._holds_back(path)

    def is_property_path(self, path):
        """A property leaf or a derived recipe — the only paths that carry
        values (engine/node_facts, the one answer)."""
        return node_facts.is_property(self.tree, path)

    # ---- the selection read --------------------------------------------------------

    def set_selectors(self, paths, stepped=True, veil=True):
        """Load `paths`: at once, or step by step when the read is big.
        `veil` False keeps a gesture's one-go read synchronous: a panel's
        read fills the panel right after it, from what was read."""
        progressive = self.progressive
        progressive["gen"] += 1
        progressive.update(stop=False, expired=False, lost=False, disconnected=False)
        current = list(self.state.fespp_data_selectors or [])
        had = set(current)
        if had == set(paths) and not (self.state.ui_load_progress or {}).get("running"):
            # the same set (another order at most): nothing to read or drop —
            # writing it again would run the whole load for nothing; a veil
            # a superseded gesture put up goes with it
            if self.state.ui_loading and not progressive["stepping"]:
                self.state.ui_loading = False
            return
        leaves, _held = progressive_load.plan([path for path in paths if path not in had], self._holds_back)
        # a server's objects among them: each is a download
        remote = bool(self.active_data_source.store_paths(leaves))
        if not stepped or not progressive_load.worth_stepping(leaves, remote):
            if (self.state.ui_load_progress or {}).get("running"):
                self.progress(running=False)
            if stepped and veil:
                # a gesture read in one go: the veil goes out FIRST
                self._veil_then(paths, progressive["gen"], len(current))
                return
            self.state.fespp_data_selectors = paths
            return
        keep = set(paths)
        base = [path for path in current if path in keep]
        # the steps take LOTS, things that belong together: a wellbore with
        # its frames, channels and markers; the properties of one grid
        asyncio.ensure_future(self._load_in_steps(
            progressive["gen"], base, progressive_load.lots(leaves, self._owner_of), list(paths), remote))

    def _veil_then(self, paths, gen, n_now):
        """A tick or an untick read in one go: the loading veil is pushed,
        and the load runs one loop turn later. The load holds the loop for
        its whole length, and wslink sends on the NEXT turn: a veil written
        in the same handler reached the browser only once it was over, so
        the reader saw a frozen view and no veil (the PO, 20/10). A newer
        selection made in between supersedes this one (`gen`)."""
        delta = len(paths) - n_now
        read = set(self.state.fespp_data_selectors or [])
        big = self._big_grids([path for path in paths if path not in read]) if delta > 0 else []
        self.state.view_loading_message = f"Loading {', '.join(big)} — a long read…" if big else veil_text(delta)
        self.state.ui_loading = True
        self.state.flush()
        asyncio.ensure_future(self._load_after_veil(paths, gen))

    async def _load_after_veil(self, paths, gen):
        """The load the veil announced, one loop turn later, unless a newer
        selection superseded it."""
        await asyncio.sleep(0.03)
        if self.progressive["gen"] != gen:
            return
        try:
            with self.state:
                self.state.fespp_data_selectors = paths
        finally:
            # the selectors handler clears it when its load ends; a write
            # equal to the current selection runs no handler at all
            if self.state.ui_loading and self.progressive["gen"] == gen:
                with self.state:
                    self.state.ui_loading = False

    # ---- a read in steps -----------------------------------------------------------

    async def _load_in_steps(self, gen, base, lots, final, remote):
        """The `lots` read in growing steps from `base` to `final`
        (engine/progressive_load.run_steps), the pill saying how far; what
        was not read comes off when the read ends early."""
        started = time.monotonic()
        where = "from the server" if remote else "from the file"
        leaves = [path for lot in lots for path in lot]
        note = ", ".join(self._big_grids(leaves))
        pace_key = (self.osdu_etp.credentials.get("url") or "server") if remote else "file"
        # the views framed DURING this read were framed on its first objects
        # alone: they are framed again on everything once it has arrived
        framed_before = set(per_view_state.FRAMED)
        try:
            outcome, loaded = await progressive_load.run_steps(
                base, lots, final, functools.partial(self._apply_step, final=final),
                functools.partial(self._report, where, note), functools.partial(self._should_stop, remote),
                lambda: self.progressive["gen"] == gen,
                # the pace measured on this source, else, on a server, the
                # guess that keeps a first step short (a hosted store reads
                # an object in about a second: a first lot of sixteen would
                # be a blank quarter of a minute)
                per_object=self.progressive["per_object"].get(pace_key)
                or (progressive_load.REMOTE_PACE_GUESS if remote else None),
                learned=lambda seconds: self.progressive["per_object"].__setitem__(pace_key, seconds))
        except Exception as exc:
            print(f"[fespp] stepped load error: {exc}", file=sys.stderr, flush=True)
            outcome, loaded = "error", list(self.state.fespp_data_selectors or [])
        print(f"[fespp] load: stepped read {outcome}, {len(leaves)} objects {where}, "
              f"{time.monotonic() - started:.1f} s", file=sys.stderr, flush=True)
        if self.progressive["gen"] != gen:
            return          # the newer selection owns the reader and the pill
        self.progress(running=False)
        self._frame_again(framed_before)
        if outcome != "done":
            self._untick_unread(outcome, leaves, loaded)

    def _apply_step(self, selectors, final):
        """One step: the selectors handler loads it and renders it, without
        the veil — the pill says it, the view stays in sight. Gives the part
        of it that was the redraw (all of it but the reader's own pass): the
        next step is sized from it."""
        self.progressive["stepping"] = True
        started = time.monotonic()
        before = len(self.state.fespp_data_selectors or [])
        # FESPP_STEP_PROFILE=1: the step's whole handler chain profiled, the
        # app's own functions by cumulative time (the bench
        # tests/visual/scenarios/step_cost reads it in the log)
        profile = None
        if os.environ.get("FESPP_STEP_PROFILE") == "1":
            import cProfile
            profile = cProfile.Profile()
            profile.enable()
        # a step with another to come pushes one image (data_load.run); the
        # last one, the whole selection, pushes its two as a load does
        data_load.INTERMEDIATE_STEP = set(selectors) != set(final)
        try:
            self.state.fespp_data_selectors = selectors
            self.state.flush()
        finally:
            self.progressive["stepping"] = False
            data_load.INTERMEDIATE_STEP = False
            if profile is not None:
                profile.disable()
        spent = time.monotonic() - started
        if profile is not None:
            _print_profile(profile)
        redraw = max(0.0, spent - data_load.LAST_READ_SECONDS)
        # one line per step, the measure of what a step costs beyond its own
        # objects: the redraw of everything loaded (TODO "rendre chaque
        # étape de lecture moins chère")
        costly = [phase for phase in data_load.LAST_PHASES if phase[1] >= 0.1]
        in_run = sum(seconds for _label, seconds in data_load.LAST_PHASES)
        print(f"[fespp] load: step of {max(0, len(selectors) - before)} object(s), {len(selectors)} selected:"
              f" read {data_load.LAST_READ_SECONDS:.2f} s, redraw {redraw:.2f} s"
              + (" (" + ", ".join(f"{label} {seconds:.2f}" for label, seconds in costly) + ")" if costly else "")
              + f", outside data_load.run {max(0.0, spent - in_run):.2f} s",
              file=sys.stderr, flush=True)
        return redraw

    def _report(self, where, note, done, total):
        """The pill: `done` of `total` objects read, `where` from, `note` the
        long reads among them."""
        self.progress(running=True, done=done, total=total, where=where, note=note,
                      stopping=bool(self.progressive["stop"]))

    def _should_stop(self, remote):
        """Whether the read stops before its next step: Stop, or past the
        token's end, or once the session is gone — every object would fail
        or wait out its own delay: the read stops by itself, and says why."""
        if self.progressive["disconnected"]:
            return True          # the user disconnected: said as such
        if remote and self.osdu_etp.token_expired():
            self.progressive["expired"] = True
            return True
        if remote and self.osdu_etp.session_lost():
            self.progressive["lost"] = True
            return True
        return self.progressive["stop"]

    def _frame_again(self, framed_before):
        """A view framed on the first step's objects is framed again on the
        whole: a stepped read must end as a one-shot load looks."""
        for view_id in sorted(per_view_state.FRAMED - framed_before):
            try:
                self.frame_first(view_id)
                self.scheduler.mark_dirty(view_id)
            except Exception as exc:
                print(f"[fespp] load: framing {view_id} after the stepped read:", exc, flush=True)
        if per_view_state.FRAMED - framed_before:
            try:
                self.scheduler.flush()
            except Exception as exc:
                print("[fespp] load: flush after the stepped read:", exc, flush=True)

    def _untick_unread(self, outcome, leaves, loaded):
        """What was not read comes off, in sight: the boxes say what is
        loaded, and the snackbar why the read ended there."""
        read = sum(1 for path in leaves if path in set(loaded))
        self.set_selection(loaded)
        self.state.flush()
        self.say(self._why_it_ended(outcome, read, len(leaves)))
        # a task, not a trame callback: nothing pushes the state for it
        self.state.flush()

    def _why_it_ended(self, outcome, read, total):
        """The sentence of a stepped read that ended after `read` of its
        `total` objects."""
        if self.progressive["disconnected"]:
            return f"Disconnected: the download stopped after {read} of {total} objects; the others are unticked."
        if self.progressive["expired"]:
            return (f"The OSDU token has expired: the download stopped after {read} of "
                    f"{total} objects. Connect again with a fresh token to read the rest.")
        if self.progressive["lost"]:
            self.osdu_etp.connection["lost_said"] = True        # said here, the watcher need not
            return (f"The connection to the OSDU server was lost: the download stopped after"
                    f" {read} of {total} objects. " + self.osdu_etp.next_after_loss())
        if outcome == "stopped":
            return f"Stopped: {read} of {total} objects read, the others are unticked."
        return f"The read failed after {read} of {total} objects; the others are unticked."

    def load_stop(self):
        """Stop: the read ends after the object being read, what has
        arrived stays."""
        if not (self.state.ui_load_progress or {}).get("running"):
            return
        self.progressive["stop"] = True
        self.progress(**dict(self.state.ui_load_progress, stopping=True))

    # ---- reads asked from elsewhere --------------------------------------------------

    def session_select(self, paths, replace=False):
        """A restored session's reads (app/session_host): what the session
        held, read without the large-read question — the reader asked for
        the whole session by opening it — and born hidden: each view's eyes,
        restored next, say where it shows. `replace`: the list IS the
        session's reads (a document's `selected_paths`), what it leaves
        out is unloaded."""
        selected = list(getattr(self.state, "selected_paths", None) or [])
        want = [path for path in (paths or ()) if path]
        if replace:
            if sorted(want) != sorted(selected):
                self.apply_selection(want, ask=False, push=True, shown=False)
            return
        fresh = [path for path in want if path not in selected]
        if fresh:
            self.apply_selection(selected + fresh, ask=False, push=True, shown=False)

    def panel_tick_read(self, want, on_cancel=None, on_go=None):
        """A tick made in a PANEL's tree reads what it names — into the
        panel, and into no 3D view.

        Same channel, same question, same cap as a tick in the data tree —
        `selected_paths` is the one thing that loads — so a folder standing
        for more unread properties than one click can show asks first. But
        the read is born hidden (`shown=False`): the object goes in the
        panel whose tree was ticked, the scene does not change, and the eye
        of that tree is the door to it.
        `on_go` is how the panel takes the object in: it runs when the read
        goes ahead, so a question that is refused leaves the panel exactly as
        it was rather than needing `on_cancel` to undo what it had shown.
        `on_cancel` stays for what a caller had already changed."""
        selected = list(getattr(self.state, "selected_paths", None) or [])
        fresh = [path for path in (want or ()) if path and path not in selected]
        if not fresh:
            # nothing to read: the panel takes it in straight away
            if on_go is not None:
                on_go()
            return
        # `push`: the tick came from a panel's tree and not from
        # `selected_paths`, so nothing has written it — see units/tick_question
        self.apply_selection(selected + fresh, on_no=on_cancel, push=True, on_go=on_go, shown=False)


def _print_profile(profile):
    """The app's own functions of a profiled step, by cumulative time, in the log."""
    import io
    import pstats
    text = io.StringIO()
    pstats.Stats(profile, stream=text).sort_stats("cumulative").print_stats("fesviz", 16)
    print(text.getvalue(), file=sys.stderr, flush=True)
