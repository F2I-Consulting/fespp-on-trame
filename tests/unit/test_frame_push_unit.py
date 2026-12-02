"""The frames the views push (units/frame_push): a view's frame through its
html view, every view's for the engine's generic `view_update`, a view
whose push fails skipped, nothing before the multi-view exists."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.units.frame_push import FramePush


class _Controller:
    """A trame controller: what `set(name)` binds and what is assigned to it, by name."""

    def __init__(self):
        object.__setattr__(self, "bound", {})

    def set(self, name):
        def bind(function):
            self.bound[name] = function
            return function
        return bind

    def __setattr__(self, name, function):
        self.bound[name] = function


class _HtmlView:
    def __init__(self, pushed, name):
        self.pushed, self.name = pushed, name

    def update(self):
        self.pushed.append(self.name)
        if self.name == "closing":
            raise RuntimeError("its widget is gone")


def _frames(view_ids=None):
    """The unit over the html views `view_ids` (None: no multi-view yet), and the views pushed."""
    pushed = []
    html_views = {view_id: _HtmlView(pushed, view_id) for view_id in view_ids or ()}
    multi_view = None if view_ids is None else SimpleNamespace(get_html_view=html_views.get,
                                                               html_views=lambda: list(html_views.values()))
    core = SimpleNamespace(state=SimpleNamespace(), controller=_Controller(), ctx=SimpleNamespace(), tree=None,
                           lifecycle=Lifecycle(), multi_view=lambda: multi_view)
    return FramePush(core), core.controller, pushed


def test_the_views_and_the_engine_call_it_by_its_names():
    unit, controller, _pushed = _frames(["view_1"])
    assert controller.bound == {"view_update_for": unit.view_update_for, "view_update_all": unit.view_update_all,
                                "view_update": unit.view_update_all}


def test_a_frame_goes_through_its_view_and_a_failing_push_is_skipped():
    unit, _controller, pushed = _frames(["view_1", "closing", "view_2"])
    unit.view_update_for("view_2")
    unit.view_update_for("closing")
    unit.view_update_for("nowhere")
    assert pushed == ["view_2", "closing"]
    pushed.clear()
    unit.view_update_all("what the engine hands", key="ignored")
    assert pushed == ["view_1", "closing", "view_2"]


def test_nothing_is_pushed_before_the_multi_view_exists():
    unit, _controller, pushed = _frames(None)
    unit.view_update_for("view_1")
    unit.view_update_all()
    assert pushed == []
