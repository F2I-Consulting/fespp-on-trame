"""app/views/frames.push_rate: trame's image push may climb to 60 images a second while a view moves (its own
ceiling is 30), FESPP_MAX_FPS forcing another."""
import pytest

from fespp_on_trame.app.views import frames


class Delivery:
    """trame's image delivery: the protocol carrying the push's frame rates."""

    def __init__(self):
        self.max_frame_rate = 30.0
        self.target_frame_rate = 30.0


class Mouse:
    """A protocol without a frame rate."""


@pytest.fixture
def links(monkeypatch):
    found = [Mouse(), Delivery()]
    monkeypatch.setattr(frames, "_links", lambda: iter(found))
    monkeypatch.delenv("FESPP_MAX_FPS", raising=False)
    return found


def test_the_push_climbs_to_sixty(links):
    assert frames.push_rate() == 60
    assert links[1].max_frame_rate == links[1].target_frame_rate == 60


def test_fespp_max_fps_forces_another_ceiling(links, monkeypatch):
    monkeypatch.setenv("FESPP_MAX_FPS", "30")
    assert frames.push_rate() == 30
    assert links[1].max_frame_rate == 30


def test_a_ceiling_out_of_range_is_ignored(links, monkeypatch):
    monkeypatch.setenv("FESPP_MAX_FPS", "500")
    assert frames.push_rate() == 60


def test_no_protocol_no_rate(monkeypatch):
    monkeypatch.setattr(frames, "_links", lambda: iter([Mouse()]))
    assert frames.push_rate() is None
