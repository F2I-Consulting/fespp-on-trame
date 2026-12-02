"""app/views/camera: a burst of wheel notches draws as a drag (the decimated copy past the LOD threshold) from its
first notch to the end of the interaction, then the view is at rest again (engine/wheel_burst)."""
import pytest

from fespp_on_trame.app.views import camera, frames


class FakeObservable:
    def __init__(self):
        self.observers = {}

    def AddObserver(self, name, fn, priority=0.0):
        self.observers.setdefault(name, []).append(fn)

    def fire(self, name):
        for fn in self.observers.get(name, ()):
            fn(self, name)


class FakeView:
    def __init__(self):
        self.UseInteractiveRenderingForScreenshots = 0
        self.interactor = FakeObservable()

    def GetClientSideObject(self):
        return self

    def GetInteractor(self):
        return self.interactor


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


@pytest.fixture
def app(monkeypatch):
    web_app = FakeObservable()
    monkeypatch.setattr(frames, "web_application", lambda: web_app)
    monkeypatch.setattr(camera, "WHEEL_BURSTS", camera.WheelBursts())
    monkeypatch.setattr(camera, "_BURST_VIEWS", {})
    monkeypatch.setattr(camera, "_BURST_END", [])
    monkeypatch.setattr(camera, "ACTIVITY", camera.CameraActivity(clock=Clock()))
    return web_app


def test_a_wheel_burst_draws_as_a_drag_until_the_interaction_ends(app):
    view = FakeView()
    kept = camera.install_wheel_drag("v1", view)
    assert kept is not None
    view.interactor.fire("MouseWheelForwardEvent")
    assert view.UseInteractiveRenderingForScreenshots == 1
    view.interactor.fire("MouseWheelBackwardEvent")
    assert view.UseInteractiveRenderingForScreenshots == 1
    app.fire("EndInteractionEvent")
    assert view.UseInteractiveRenderingForScreenshots == 0


def test_the_end_of_the_interaction_is_watched_once_for_every_view(app):
    one, two = FakeView(), FakeView()
    camera.install_wheel_drag("v1", one)
    camera.install_wheel_drag("v2", two)
    one.interactor.fire("MouseWheelForwardEvent")
    two.interactor.fire("MouseWheelForwardEvent")
    assert len(app.observers["EndInteractionEvent"]) == 1
    app.fire("EndInteractionEvent")
    assert one.UseInteractiveRenderingForScreenshots == two.UseInteractiveRenderingForScreenshots == 0


def test_an_end_while_a_button_is_held_leaves_the_drag_to_its_release(app):
    view = FakeView()
    camera.install_wheel_drag("v1", view)
    view.interactor.fire("MouseWheelForwardEvent")
    camera.ACTIVITY.press()
    app.fire("EndInteractionEvent")
    assert view.UseInteractiveRenderingForScreenshots == 1
    camera.ACTIVITY.release()
    app.fire("EndInteractionEvent")
    assert view.UseInteractiveRenderingForScreenshots == 0


def test_no_protocol_yet_the_burst_draws_whole(app, monkeypatch):
    monkeypatch.setattr(frames, "web_application", lambda: None)
    view = FakeView()
    camera.install_wheel_drag("v1", view)
    view.interactor.fire("MouseWheelForwardEvent")
    assert view.UseInteractiveRenderingForScreenshots == 0
    assert not camera.WHEEL_BURSTS.moving("v1")


def test_a_closed_view_is_left_alone(app):
    view = FakeView()
    camera.install_wheel_drag("v1", view)
    view.interactor.fire("MouseWheelForwardEvent")
    camera.forget_wheel_drag("v1")
    view.UseInteractiveRenderingForScreenshots = 1
    app.fire("EndInteractionEvent")
    assert view.UseInteractiveRenderingForScreenshots == 1


def test_held_reads_a_button_down_and_forgets_a_stale_one():
    clock = Clock()
    activity = camera.CameraActivity(clock=clock)
    assert not activity.held
    activity.press()
    assert activity.held
    clock.t = camera.CameraActivity.STALE + 1
    assert not activity.held
    activity.release()
    assert not activity.held
