"""engine/bar_frame: a colour bar keeps its size on screen in the half-resolution frames of a drag, and its sizes
at rest come back on release."""
from fespp_on_trame.engine.bar_frame import BarFrames, sized_for_frame


class _Bar:
    def __init__(self, thickness=16, title=16, labels=12):
        self.ScalarBarThickness, self.TitleFontSize, self.LabelFontSize = thickness, title, labels

    def sizes(self):
        return self.ScalarBarThickness, self.TitleFontSize, self.LabelFontSize


def test_a_frame_at_half_the_resolution_halves_the_pixel_sizes():
    assert sized_for_frame({"TitleFontSize": 16, "LabelFontSize": 12}, 0.5) == {"TitleFontSize": 8, "LabelFontSize": 6}


def test_a_size_never_falls_under_one_pixel():
    assert sized_for_frame({"LabelFontSize": 1}, 0.25) == {"LabelFontSize": 1}


def test_the_drag_shrinks_the_bar_and_the_release_puts_it_back():
    bar = _Bar()
    frames = BarFrames()
    assert frames.frame({"b": bar}, 0.5) == 3
    assert bar.sizes() == (8, 8, 6)
    # the next frames of the same drag keep it so
    assert frames.frame({"b": bar}, 0.5) == 0
    frames.frame({"b": bar}, 1.0)
    assert bar.sizes() == (16, 16, 12)


def test_a_view_at_rest_leaves_its_bars_alone():
    bar = _Bar(labels=10)
    assert BarFrames().frame({"b": bar}, 1.0) == 0
    assert bar.sizes() == (16, 16, 10)


def test_a_bar_gone_during_the_drag_is_forgotten():
    frames = BarFrames()
    frames.frame({"b": _Bar()}, 0.5)
    frames.frame({}, 0.5)
    assert frames._rest == {}
