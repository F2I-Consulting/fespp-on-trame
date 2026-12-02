"""A colour bar kept its size on screen in the frames of a drag.

A frame of a drag drawn by the processor is a share of the view's
resolution (app/views/frames: half of it), stretched back by the browser:
what the bar draws a fixed size in pixels — its thickness, its title and
its labels — would show that many times larger while the view moves, and
jump back on release. Its length is a share of the view and needs nothing.
So in such a frame those sizes are its sizes at rest times the share, and
at rest they are put back as they were.
"""

#: what a ParaView scalar bar draws a fixed size in pixels
PIXEL_SIZED = ("ScalarBarThickness", "TitleFontSize", "LabelFontSize")


def sized_for_frame(rest, ratio):
    """The pixel sizes of a bar in a frame drawn at `ratio` of the view's
    resolution: `rest` ({name: size}) times `ratio`, at least 1, the sizes at
    rest themselves from a ratio of 1 on."""
    if ratio >= 1.0:
        return dict(rest)
    return {name: max(1, int(round(size * ratio))) for name, size in rest.items()}


class BarFrames:
    """The bars of one view through the frames of its drags: `frame(bars,
    ratio)` with the view's bars ({key: bar}, a bar reads and takes the
    PIXEL_SIZED attributes) and the frame's share of the resolution."""

    def __init__(self):
        self._rest = {}  # key -> {name: size} of a bar while a drag lasts

    def frame(self, bars, ratio):
        """Size `bars` for a frame of `ratio`; returns how many were changed."""
        changed = 0
        for key, bar in bars.items():
            if ratio >= 1.0:
                rest = self._rest.pop(key, None)
                if rest is None:
                    continue
                wanted = rest
            else:
                rest = self._rest.get(key)
                if rest is None:
                    rest = self._rest[key] = {name: int(getattr(bar, name)) for name in PIXEL_SIZED}
                wanted = sized_for_frame(rest, ratio)
            for name, size in wanted.items():
                if int(getattr(bar, name)) != size:
                    setattr(bar, name, size)
                    changed += 1
        # a bar gone during the drag: nothing to put back
        for key in [k for k in self._rest if k not in bars]:
            self._rest.pop(key)
        return changed
