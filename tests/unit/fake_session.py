"""A trame session as a unit sees it, for the units' tests: a state whose
watchers run when the test says a key moved, a controller, the views open,
a journal of what was written and asked."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from tests.unit.test_colormap_unit import Journal
from tests.unit.test_osdu_etp_unit import Controller
from tests.unit.test_osdu_etp_unit import State as _State

__all__ = ["Controller", "Journal", "State", "Views", "core_of"]


class State(_State):
    """A trame state (names read and written at once, a name never written
    reading None, every write and flush noted) whose watchers run on
    `moved`, as trame's flush runs them: each watcher of the keys once,
    with the state's values."""

    def moved(self, *keys):
        """The keys `keys` changed: their watchers run, in the order they
        were registered."""
        for watched, function in list(self.watched):
            if any(key in watched for key in keys):
                function(**dict(self._values))

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.flush()


class Views:
    """The multi-view: the views open, by kind; `add_view` opens one (a
    singleton kind focused again), `active_panel` brings one to the front."""

    def __init__(self, journal, **kinds):
        self.journal = journal
        self.kinds = dict(kinds)       # view id -> its kind
        self.views = {}                # view id -> its ParaView view

    def panel_ids_of_kind(self, kind):
        return [view_id for view_id, its_kind in self.kinds.items() if its_kind == kind]

    def view_ids(self):
        return list(self.kinds)

    def kind_of(self, view_id):
        return self.kinds.get(view_id, "")

    def title_of(self, view_id):
        return f"{self.kinds.get(view_id, '')} {view_id}"

    def get_pv_view(self, view_id):
        return self.views.get(view_id)

    def add_view(self, kind="render", **_where):
        self.journal.note("add_view", kind)
        opened = self.panel_ids_of_kind(kind)
        if opened:
            return opened[0]
        view_id = f"{kind}_{len(self.kinds) + 1}"
        self.kinds[view_id] = kind
        return view_id

    def active_panel(self, view_id):
        self.journal.note("active_panel", view_id)


def core_of(journal, views=None, **services):
    """The core a unit takes: the state, the controller, `ctx`, the app's
    events and the multi-view, and `services` (tree, sources...)."""
    state = services.pop("state", None) or State(journal)
    return SimpleNamespace(state=state, controller=Controller(journal), ctx=SimpleNamespace(),
                           lifecycle=Lifecycle(), multi_view=lambda: views, **{"tree": None, **services})
