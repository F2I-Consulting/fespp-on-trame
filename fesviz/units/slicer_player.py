"""The player of a slicer row — one row of a view's card stepped through its
values (value mode) or its kept range slid as one (range mode), for the three
cards of the shared slicer card (units/slicer_card): the Property slicer's
rows (a threshold chain entry), the Geometry slicer's (an I/J/K row) and the
Time & Realizations card's. The PO, 27/10: "a player that shows only the
current value and hides everything else", "the movement must be fluid"; the
manager, 28/10: a player on every row, and the range mode stepping the whole
range.

The player owns no filter: each step is handed to the card (`play_step`),
which moves what the row cuts (`GridIsolate.set_range` for a threshold, the
boxes for an I/J/K row); the steps come from `engine/value_sweep`.

Fluid, measured on drogon with the GPU (spec 35-value-sweep, 27/10):
- a step asked while the previous one is still drawing is not queued: the
  last one asked wins (`step` yields once to the event loop, so the
  messages a fast drag piled up only update the wish, and one frame is
  drawn for all of them). A drag shows every value, ~11 images a second;
- the player leaves the server IDLE_S after each step. A frame is ~100 ms
  of render and read-back here, and its JPEG is encoded in the background
  (trame-vtk's image delivery): steps chained with no gap starve the
  encoder, and one image a second reached the browser at x20. With the gap
  the pace asked is a ceiling: the player goes as fast as the machine
  draws, every step on screen. Tried and dropped: ParaView Web's animation
  mode (its loop renders back to back and left the player 2.5 steps a
  second at x20) and a shorter stale-frame delay (each retry renders again).

Published, per card and view: ``<key><vid>`` (PLAYER_KEYS) = {speed, loop,
rates} or {entry, kind, index, count, label, low, high, moves, playing,
speed, loop, width, widths, rates} — `entry` the row played. The pace and
the loop are the view's, kept from one row to the next; with the loop off
(the manager, 29/10) the player stops on the last step, and a play from
there starts again at the first."""
import time

from fesviz.app.views import per_view_state
from fesviz.engine import value_sweep
from fesviz.units.base import Unit

# the time the player leaves the server after each step, for the frame to
# be encoded and sent
IDLE_S = 0.05
# how long after a play or a pause its state is said once more: two states
# sent a moment apart may reach the browser in the other order (a step's,
# then the pause's), and the button would stay on "playing"
SAID_AGAIN_S = 0.4
# each card's player: the tool its card is in a view's toolbar -> the state
# key it is published under, per view
PLAYER_KEYS = {"slicers": "ui_geometry_player__", "thresholds": "ui_property_player__",
               "timereal": "ui_timereal_player__"}


class Coalescer:
    """The last wins: a burst of live edits — a slider dragged, the player
    stepped by hand — runs once per turn of the event loop, the latest only.
    The messages a fast drag piled up only update the wish, and one frame is
    drawn for all of them: what makes the player fluid, and the hand on a
    slider as fluid as the player (the PO's manager, 28/10). Like the
    player, it leaves the server IDLE_S after each draw before the next one:
    a drag drawn back to back starved the frame encoder, the picture lagging
    the hand (the PO, 28/10: "the range of the Geometry slicer is slow")."""

    def __init__(self, state):
        self._state = state
        self._wish = {}
        self._pending = set()

    def request(self, key, function):
        """Run `function` as soon as the event loop is free, unless another
        request for `key` comes first (that one runs instead)."""
        self._wish[key] = function
        if key in self._pending:
            return
        self._pending.add(key)
        from trame.app import asynchronous
        asynchronous.create_task(self._run(key))

    async def _run(self, key):
        """The wishes for `key`, the latest each time, until none is left."""
        import asyncio
        try:
            await asyncio.sleep(0)
            while True:
                wished = self._wish.pop(key, None)
                if wished is None:
                    break
                with self._state:
                    wished()
                # the frame's turn to be encoded and sent; a wish made
                # meanwhile is drawn after it, the latest only
                await asyncio.sleep(IDLE_S)
        except Exception as exc:
            print(f"[fespp] live edit error ({key}):", exc, flush=True)
        finally:
            self._pending.discard(key)


class SlicerPlayer(Unit):
    """The server side of the player bar under each row of the slicer cards
    (the widgets `fesviz_slicers`, `fesviz_thresholds` and `fesviz_timereal`,
    mounted by app/views/tools_config): at most one row played per view and
    card. Its gestures reach it through the card (units/slicer_card), each
    card named by the tool it is in a view's toolbar ("slicers",
    "thresholds", "timereal").

    `core` (app/core/context.Core) gives the shared services: the state and
    the render scheduler. The rest is named:

    - `steps_of(tool, view_id, row, width)`: (steps, kind, low now) of a card's row, None when gone (units/slicer_card);
    - `play_step(tool, view_id, row, low, high)`: one step shown on a card's row, False when gone (units/slicer_card).
    """

    # per view, each card's player: the row played, its step, its pace and
    # its loop
    owned_keys = {"ui_geometry_player__": None, "ui_property_player__": None, "ui_timereal_player__": None}

    def __init__(self, core, *, steps_of, play_step):
        self.scheduler = core.scheduler
        self.steps_of = steps_of
        self.play_step = play_step
        # (tool, view) -> {entry, kind, steps, index, width, moves}
        self.runs = {}
        # (tool, view) -> the asyncio task playing it
        self.tasks = {}
        # (tool, view) -> {speed, loop}: the view's, from row to row
        self.prefs = {}
        # a step asked by hand, the last wins: one per card
        self.live = {tool: Coalescer(core.state) for tool in PLAYER_KEYS}
        super().__init__(core)

    # ---- what the bar shows --------------------------------------------------------

    def row(self, tool, view_id):
        """The row played on the card `tool` of the view, or None."""
        run = self.runs.get((tool, view_id))
        return run["entry"] if run is not None else None

    def publish(self, tool, view_id):
        """The player of the card `tool` of the view as the bar shows it:
        with no row played, its pace and its loop alone."""
        run = self.runs.get((tool, view_id))
        pref = self._pref(tool, view_id)
        if run is None:
            self.state[self._key(tool, view_id)] = {"speed": pref["speed"], "loop": pref["loop"],
                                                    "rates": list(value_sweep.RATES)}
            return
        index = run["index"]
        low, high, label = run["steps"][index] if run["steps"] else (None, None, "")
        self.state[self._key(tool, view_id)] = {
            "entry": run["entry"], "kind": run["kind"], "index": index,
            "count": len(run["steps"]), "label": label, "low": low, "high": high,
            # the steps shown so far: a pace a probe can read
            "moves": run.get("moves", 0),
            "playing": (tool, view_id) in self.tasks, "speed": pref["speed"], "loop": pref["loop"],
            "width": run["width"],
            "widths": list(value_sweep.WIDTHS), "rates": list(value_sweep.RATES),
        }

    def _key(self, tool, view_id):
        """The state key of the player of the card `tool` of the view."""
        return f"{PLAYER_KEYS[tool]}{view_id}"

    def _pref(self, tool, view_id):
        """The pace and the loop of the card `tool` of the view, kept from row to row."""
        return self.prefs.setdefault((tool, view_id), {"speed": value_sweep.DEFAULT_RATE, "loop": True})

    # ---- a row played ----------------------------------------------------------------

    def start(self, tool, view_id, row):
        """Play `row` of the card `tool` from the step at its current low
        end; a row played before in this view is let go where it stands.
        False when the row has nothing to step through."""
        old = self.runs.get((tool, view_id)) or {}
        width = old.get("width", value_sweep.DEFAULT_WIDTH)
        found = self.steps_of(tool, view_id, row, width)
        if not found or not found[0]:
            print(f"[fespp] slicer player ({view_id}): row {row!r} has nothing to step through",
                  flush=True)
            return False
        steps, kind, low = found
        if old and old.get("entry") != row:
            self._stop_task(tool, view_id)
        self.runs[(tool, view_id)] = {"entry": row, "kind": kind or "Continuous", "steps": steps,
                                      "index": 0, "width": width}
        self._apply(tool, view_id, value_sweep.nearest_index(steps, low))
        return True

    def _apply(self, tool, view_id, index):
        """Show step `index` of the row played; False when the player cannot
        go on."""
        run = self.runs.get((tool, view_id))
        if run is None or not run["steps"]:
            return False
        index = max(0, min(len(run["steps"]) - 1, int(index)))
        low, high, _label = run["steps"][index]
        if not self.play_step(tool, view_id, run["entry"], low, high):
            self.drop(tool, view_id, "its row is gone")
            return False
        run["index"] = index
        run["moves"] = run.get("moves", 0) + 1
        self.publish(tool, view_id)
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()
        return True

    def stop(self, tool, view_id):
        """End the player: the row keeps the step it shows."""
        self._stop_task(tool, view_id)
        self.runs.pop((tool, view_id), None)
        self.publish(tool, view_id)

    def drop(self, tool, view_id, why=""):
        """Forget the player of the card `tool` of the view (its row is
        gone, its view closed)."""
        self._stop_task(tool, view_id)
        if not per_view_state.is_live(view_id):
            self.prefs.pop((tool, view_id), None)
        if self.runs.pop((tool, view_id), None) is not None and why:
            print(f"[fespp] slicer player ({view_id}) stopped: {why}", flush=True)
        if per_view_state.is_live(view_id):
            self.publish(tool, view_id)

    def refresh(self, tool, view_id):
        """The row played changed under the player (its mode, its range
        typed in): its steps are made again from where it stands."""
        run = self.runs.get((tool, view_id))
        if run is None:
            return
        found = self.steps_of(tool, view_id, run["entry"], run["width"])
        if not found or not found[0]:
            self.drop(tool, view_id, "nothing left to step through")
            return
        run["steps"], run["kind"], low = found[0], found[1] or run["kind"], found[2]
        run["index"] = value_sweep.nearest_index(run["steps"], low)
        self.publish(tool, view_id)

    def step(self, tool, view_id, index):
        """Step `index` as soon as the event loop is free; the last asked wins."""
        self._stop_task(tool, view_id)
        if (tool, view_id) in self.runs:
            self.live[tool].request(("step", view_id), lambda: self._apply(tool, view_id, index))

    # ---- play, pace, loop -------------------------------------------------------------

    def play_row(self, tool, view_id, row, on):
        """The player bar of `row` (always under its slider; the PO's
        manager, 28/10): play starts it on that row, from where the row
        stands, pause keeps it there."""
        if on and self.row(tool, view_id) != row and not self.start(tool, view_id, row):
            return
        self.play(tool, view_id, bool(on))

    def play(self, tool, view_id, on):
        """Play the row played (`on`), or pause it where it stands."""
        self._stop_task(tool, view_id)
        self._said_again(tool, view_id)
        run = self.runs.get((tool, view_id))
        if not on or run is None:
            self.publish(tool, view_id)
            return
        if len(run["steps"]) < 2:
            # one step: nothing would change, the bar stays on play
            self.publish(tool, view_id)
            return
        if not self._pref(tool, view_id)["loop"] and run["steps"] and run["index"] >= len(run["steps"]) - 1:
            # played to the end once: a play starts again from the first step
            self._apply(tool, view_id, 0)
        from trame.app import asynchronous
        self.tasks[(tool, view_id)] = asynchronous.create_task(self._playing(tool, view_id))
        self.publish(tool, view_id)

    async def _playing(self, tool, view_id):
        """The steps of the row played one after the other, at the pace
        asked, until a pause, the last step with the loop off, or the row or
        the view gone."""
        import asyncio
        due = time.monotonic()
        try:
            while True:
                run = self.runs.get((tool, view_id))
                if run is None or not per_view_state.is_live(view_id):
                    break
                await asyncio.sleep(max(0.0, due - time.monotonic()))
                run = self.runs.get((tool, view_id))
                if run is None or len(run["steps"]) < 2:
                    break     # one step left: nothing would change
                pref = self._pref(tool, view_id)
                following = run["index"] + 1
                if following >= len(run["steps"]):
                    if not pref["loop"]:
                        break     # once: it stays on the last step
                    following = 0
                with self.state:
                    if not self._apply(tool, view_id, following):
                        break
                # the pace asked, never sooner than IDLE_S after the
                # step was drawn: the frame's turn to be encoded and sent
                due = max(due + 1.0 / max(0.1, float(pref["speed"])), time.monotonic() + IDLE_S)
        # a stop cancels the task: CancelledError (a BaseException) goes
        # through, the `finally` below still runs
        except Exception as exc:
            print(f"[fespp] slicer player play error ({view_id}):", exc, flush=True)
        finally:
            if self.tasks.get((tool, view_id)) is asyncio.current_task():
                # ended by itself (its row gone, its view closed)
                self.tasks.pop((tool, view_id), None)
                if per_view_state.is_live(view_id):
                    self.publish(tool, view_id)

    def speed(self, tool, view_id, value):
        """The pace of the view's player, in steps a second."""
        self._pref(tool, view_id)["speed"] = max(0.1, float(value))
        self.publish(tool, view_id)

    def loop(self, tool, view_id, on):
        """Loop at the end, or stop on the last step (the manager, 29/10)."""
        self._pref(tool, view_id)["loop"] = bool(on)
        self.publish(tool, view_id)

    def _said_again(self, tool, view_id):
        """The player's state sent once more a moment from now, the last."""
        import asyncio
        state = self.state

        def _again():
            if per_view_state.is_live(view_id):
                with state:
                    self.publish(tool, view_id)
                    state.dirty(self._key(tool, view_id))
        try:
            asyncio.get_running_loop().call_later(SAID_AGAIN_S, _again)
        except RuntimeError as exc:
            print(f"[fespp] slicer player ({view_id}): its state not said again ({exc})", flush=True)

    def _stop_task(self, tool, view_id):
        """The play of the row played stopped, if it plays."""
        task = self.tasks.pop((tool, view_id), None)
        if task is not None:
            task.cancel()
