"""The base of every unit: the shared services under their names, and the
wiring of what the unit's widget calls and of what the unit follows, declared
in tables at the top of the class."""
import copy


class Unit:
    """The server side of one widget.

    A unit declares, as class tables:

    - `controllers`: the names the widget calls, each the method of the
      same name;
    - `watches`: ((state keys, space separated, method name), ...): the
      method runs when one of the keys changes, in the order of the table;
    - `events`: ((app event of app/core/lifecycle, method name), ...);
    - `owned_keys`: {state key of its widget: its initial value}: this unit
      sets them as it is made and is the only module that writes them
      (tests/unit/test_unit_ownership.py). A key ending in "__" stands for
      its per-view family ("welllog_data__" covers "welllog_data__view_1")
      and has no initial value.

    `core` (app/core/context.Core) gives the shared services; the ones every
    unit reads are named here. What a unit takes besides them is named by its
    own constructor, which stores it and then calls this one."""

    controllers = ()
    watches = ()
    events = ()
    owned_keys = {}

    def __init__(self, core):
        self.core = core
        self.state = core.state
        self.controller = core.controller
        self.ctx = core.ctx
        self.tree = core.tree
        self.lifecycle = core.lifecycle
        self.multi_view = core.multi_view
        for key, initial in self.owned_keys.items():
            if not key.endswith("__"):
                setattr(self.state, key, copy.deepcopy(initial))
        self._wire()

    def _wire(self):
        """Hand the tables to trame and to the app's events."""
        for name in self.controllers:
            self.controller.set(name)(getattr(self, name))
        for keys, method in self.watches:
            self.state.change(*keys.split())(getattr(self, method))
        for event, method in self.events:
            self.lifecycle.on(event, getattr(self, method))

    def _hook(self, name, default, *args):
        """What `ctx.<name>(*args)` gives — a hook another part of the
        application hands over through `ctx` —, `default` while none is."""
        hook = getattr(self.ctx, name, None)
        return hook(*args) if hook else default
