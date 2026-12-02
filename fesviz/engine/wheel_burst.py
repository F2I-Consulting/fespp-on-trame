"""A burst of wheel notches drawn as a drag.

trame hands a press-and-drag to ParaView as an interaction: until the
release, the view draws its frames interactively (a decimated copy of the
geometry past the LOD threshold), then whole. A burst of wheel notches had no
such thing: each notch drew the whole geometry, so with no graphics card the
zoom of a heavy grid jerked where its rotation was fluid. A burst is now
drawn as a drag: the view moves from its first notch until the browser ends
the interaction (trame's EndInteractionEvent, 200 ms after the last notch),
and its next frame, at rest, is whole.
"""


class WheelBursts:
    """The views a wheel burst is moving."""

    def __init__(self):
        self._moving = set()

    def notch(self, vid):
        """A wheel notch on view `vid`: True when it starts the view's burst
        (the view now draws as in a drag), False when it was already moving."""
        if vid in self._moving:
            return False
        self._moving.add(vid)
        return True

    def end(self, held=False):
        """The browser ended an interaction: the views to put back at rest.
        None while a mouse button is held: that end is a drag's the wheel
        crossed, and the drag's release puts its view back itself; the views
        stay moving until the next end."""
        if held:
            return []
        done = sorted(self._moving)
        self._moving.clear()
        return done

    def moving(self, vid):
        return vid in self._moving

    def forget(self, vid):
        """View `vid` closed."""
        self._moving.discard(vid)
