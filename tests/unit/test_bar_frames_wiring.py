"""app/views/frames.keep_bars_sized: a view's colour bars sized before each frame of a drag, put back on release;
the other representations of the view left alone."""
from fespp_on_trame.app.views import frames


class _Rep:
    def __init__(self, xml, gid, thickness=16, title=16, labels=16):
        self._xml, self._gid = xml, gid
        self.ScalarBarThickness, self.TitleFontSize, self.LabelFontSize = thickness, title, labels

    def GetXMLName(self):
        return self._xml

    def GetGlobalIDAsString(self):
        return self._gid


class _Prop:
    def __init__(self):
        self.observers = []

    def AddObserver(self, event, callback):
        self.observers.append((event, callback))
        return len(self.observers)


class _View:
    def __init__(self, reps):
        self.Representations = reps
        self.prop = _Prop()

    def GetProperty(self, name):
        assert name == "ViewSize"
        return type("P", (), {"SMProperty": self.prop})()


def test_a_bar_follows_the_frames_of_a_drag(monkeypatch):
    bar = _Rep("ScalarBarWidgetRepresentation", "1")
    other = _Rep("GeometryRepresentation", "2")
    view = _View([bar, other])
    kept = frames.keep_bars_sized(view)
    assert kept is not None
    (event, sized), = view.prop.observers
    assert event == "ModifiedEvent"
    monkeypatch.setattr(frames, "drag_ratio", lambda v: 0.5)
    sized()
    assert (bar.ScalarBarThickness, bar.TitleFontSize, bar.LabelFontSize) == (8, 8, 8)
    assert other.TitleFontSize == 16
    monkeypatch.setattr(frames, "drag_ratio", lambda v: 1.0)
    sized()
    assert (bar.ScalarBarThickness, bar.TitleFontSize, bar.LabelFontSize) == (16, 16, 16)


def test_a_view_whose_size_cannot_be_followed_says_so(capsys):
    class _Blind:
        Representations = []

        def GetProperty(self, name):
            raise RuntimeError("no such property")
    assert frames.keep_bars_sized(_Blind()) is None
    assert "not followed" in capsys.readouterr().err
