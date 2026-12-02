"""The heavy recomputes run one turn later, behind the bar of their view.

The matrix of the Statistics view reads every cell of a grid: seconds on a
million cells. Computed inside a state handler it blocks the event loop, and
a busy flag written just before never reaches the browser: the frames wait
for the loop that is busy computing. So each heavy publisher runs the bar of
its views (`ctx.view_busy`, the one wait of a view, drawn by
app/views/widgets/view_wait), flushes, yields the loop ONE turn (the flag
goes out), then computes; requests arriving in the same turn coalesce into
one compute, which reads the state as it is when it runs.
`controller.heavy_pending` tells the headless runner when a step's figures
are all out."""
import asyncio

from fesviz.units.base import Unit


class Heavy(Unit):
    """The server side of a view's wait bar (app/views/widgets/view_wait,
    mounted by app/views/view_manager) and of the recomputes run behind it:
    `defer` for one turn later, `view_busy` (`ctx.view_busy`) for a longer
    work.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the app's events and the multi-view. It takes
    nothing else."""

    # the headless runner asks whether a recompute still runs
    controllers = ("heavy_pending",)
    events = (("view_closed", "_forget_heavy_of"),)
    # per view: its bar runs
    owned_keys = {"ui_view_busy__": None}

    def __init__(self, core):
        # {work: whether its recompute is on its way} ("globe:<view>",
        # "crossplot:<panel>" ...): what `heavy_pending` reads
        self.busy_flags = {}
        # view id -> the works keeping its bar on
        self.held = {}
        super().__init__(core)
        self.ctx.view_busy = self.view_busy

    def _forget_heavy_of(self, vid):
        """A closed panel's busy flags ("globe:<vid>", "crossplot:<pid>")
        and its bar. (`vid`: the event's keyword, app/core/lifecycle.)"""
        for work in [work for work in self.busy_flags if str(work).endswith(f":{vid}")]:
            self.busy_flags.pop(work, None)
        self.held.pop(str(vid), None)

    def view_busy(self, name, views, on):
        """The bar of `views` held by the work `name`, or let go by it
        wherever it held one: a bar runs until the last work holding it lets
        go."""
        if on:
            for view_id in views:
                self.held.setdefault(str(view_id), set()).add(name)
                self.state[f"ui_view_busy__{view_id}"] = True
            return
        for view_id, works in self.held.items():
            if name in works:
                works.discard(name)
                if not works:
                    self.state[f"ui_view_busy__{view_id}"] = False

    def defer(self, name, work, views=None):
        """`work` one turn later, the bar of `views` running until it is
        done — the views of kind `name` when None. Outside the server's loop
        (a unit test): at once."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            print(f"[fespp] {name}: no event loop, computed at once", flush=True)
            work()
            return
        if views is None:
            multi_view = self.multi_view()
            views = multi_view.panel_ids_of_kind(name) if multi_view is not None else ()
        self.view_busy(name, views, True)
        if not self.busy_flags.get(name):
            self.busy_flags[name] = True
            from trame.app import asynchronous
            asynchronous.create_task(self._run_later(name, work))
        self.state.flush()

    async def _run_later(self, name, work):
        """`work` after the loop has breathed once, the bar of `name` let go
        when it is done, failed or not."""
        await asyncio.sleep(0.02)
        try:
            with self.state:
                work()
        except Exception as exc:
            print(f"[fespp] {name}: the recompute failed ({exc!r})", flush=True)
        finally:
            self.busy_flags[name] = False
            with self.state:
                self.view_busy(name, (), False)

    def heavy_pending(self):
        """Whether a recompute is still on its way."""
        return any(self.busy_flags.values())
