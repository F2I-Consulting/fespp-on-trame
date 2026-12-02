"""When a 3D view draws a decimated copy of its geometry while it moves
(ParaView's interactive LOD threshold, in MB of geometry).

Drawn by the processor, every gesture (a drag, a burst of wheel notches)
draws the decimated copy and the release the whole geometry: the copy keeps
the 30 images a second a gesture aims at where the whole would not, and in
the middle of a gesture its image (a quarter of the pixels, JPEG 60) hides
what the decimation changes. Drawn by a graphics card, ParaView's own
setting stays (trame's: never decimate), a card drawing the whole at that
pace. FESPP_LOD_MB forces a threshold on any backend (0 = always,
102400 = never), which is how to compare them.
"""

#: drawn by the processor: every gesture draws the decimated copy
SOFTWARE_MB = 0.0
#: never decimated (trame's own setting)
NEVER_MB = 102400.0
#: what a view draws while it moves, as the bar offers it
SIMPLIFIED, FULL = "simplified", "full"


def threshold(kind, forced=""):
    """(MB, why) for a view drawn by `kind` ("gpu", "software", "" when the
    window would not say), FESPP_LOD_MB's text `forced` first; None leaves
    the view as trame set it. A `forced` text that is not a number raises
    ValueError."""
    forced = str(forced or "").strip()
    if forced:
        return float(forced), "FESPP_LOD_MB"
    if kind == "software":
        return SOFTWARE_MB, "software rendering"
    return None


def moving(mb):
    """What a view with threshold `mb` (None: trame's own) draws while it
    moves: FULL when it never decimates, SIMPLIFIED otherwise."""
    return FULL if mb is None or mb >= NEVER_MB else SIMPLIFIED


def mb_for(choice):
    """The threshold of a choice of the bar: SIMPLIFIED decimates every
    gesture, FULL none. Anything else raises ValueError."""
    if choice == SIMPLIFIED:
        return SOFTWARE_MB
    if choice == FULL:
        return NEVER_MB
    raise ValueError(f"not a way of drawing a moving view: {choice!r}")


def said(mb, why):
    """What the application says of the threshold it set."""
    if mb >= NEVER_MB:
        return f"interactive LOD: a moving view draws its whole geometry ({why})"
    when = "every gesture" if mb <= 0 else f"a gesture on more than {mb:g} MB of geometry"
    return f"interactive LOD: {when} draws a decimated copy, the release the whole ({why})"
