"""What the frames of a camera drag are made of, per rendering backend.

While the mouse is down trame streams JPEGs of the view; on release it sends
one at full resolution. trame's default drag frame is half the resolution
(a quarter of the pixels) at JPEG quality 60 — blurred on purpose, because a
rasteriser on the CPU pays per pixel. A GPU does not: at full resolution the
frame rate stays within the noise of the blurred one, and the frames are
sharp (tests/browser/specs/25-fluidity.spec.mjs measures both). So a
GPU-rendered view drags at full resolution and quality 90, a
software-rendered one keeps trame's quarter — and both say so once.

FESPP_INTERACTIVE_RATIO (0.25..1) and FESPP_INTERACTIVE_QUALITY (1..100)
force either on any backend — a deployment behind a thin link may prefer the
smaller frames — and a value that is not a number, or out of range, is said
and ignored, never silently applied.
"""
import os
import sys

# (ratio of the resting resolution, JPEG quality) of one drag frame
SOFTWARE = (0.5, 60)   # trame's default: a quarter of the pixels
GPU = (1.0, 90)        # all of them: the drag costs the render, not the pixels
_SAID = []
_BACKEND = []   # [kind] once the manager has read the OpenGL engine
_DRAG_SAID = []  # [True] once a drag frame's share could not be read


def remember_backend(kind):
    """Keep the backend kind the view manager read from the OpenGL engine.

    `kind` is "gpu", "software", or "" when the window would not say; only
    the first call counts, and the panels read it back via
    ``render_backend``.
    """
    if not _BACKEND:
        _BACKEND.append(kind)


def render_backend():
    """Return the backend kind the manager remembered, "" before it has
    read one."""
    return _BACKEND[0] if _BACKEND else ""


def _links():
    """trame's link protocols of the ParaView module (image delivery, mouse...), on every server."""
    from trame_vtk.modules.paraview import HELPERS_PER_SERVER
    for helper in HELPERS_PER_SERVER.values():
        root = getattr(helper, "_root_protocol", None)
        yield from (root.getLinkProtocols() if root is not None else ())


def web_application():
    """ParaView's web application, which trame's protocols share and on which
    they announce a gesture's start and end (Start/EndInteractionEvent); None
    before the protocols exist."""
    try:
        for link in _links():
            app = getattr(link, "app", None)
            if app is not None:
                return app
    except Exception as exc:
        print(f"[fespp] the web application not read ({exc!r})", file=sys.stderr, flush=True)
    return None


#: the most images a second trame pushes while a view moves (its own: 30); FESPP_MAX_FPS forces another
MAX_FPS = 60


def push_rate(**_state):
    """Let trame push up to MAX_FPS images a second while a view moves (its
    image delivery climbs one image a second at a time toward that ceiling
    and falls back on its own when the frames take longer). Called once the
    protocols exist (an `on_server_ready` handler: the state trame hands it
    is not read); returns the rate set, None when there was no protocol."""
    fps = _forced("FESPP_MAX_FPS", 1, 120, float) or MAX_FPS
    done = None
    try:
        for link in _links():
            if hasattr(link, "max_frame_rate"):
                link.max_frame_rate = fps
                link.target_frame_rate = fps
                done = fps
    except Exception as exc:
        print(f"[fespp] image push: the rate not set ({exc!r})", file=sys.stderr, flush=True)
        return None
    if done:
        print(f"[fespp] image push: up to {done:g} images/s while a view moves", file=sys.stderr, flush=True)
    return done


def drag_ratio(view):
    """Return the share of its resting resolution `view` (a view proxy) is
    drawn at: below 1 while trame streams the smaller frames of a drag, which
    the browser stretches back — and with them what is drawn a fixed size in
    pixels, a name or a pictogram —, 1 at rest or when trame follows no size
    for the view."""
    try:
        gid = view.GetGlobalIDAsString()
        for link in _links():
            rest = ((getattr(link, "tracking_views", None) or {}).get(gid) or {}).get("originalSize")
            if rest and rest[0] > 0:
                return max(0.05, min(1.0, float(view.ViewSize[0]) / float(rest[0])))
    except Exception as exc:
        if not _DRAG_SAID:
            _DRAG_SAID.append(True)
            print(f"[fespp] drag frames: the share of the resolution not read ({exc!r}) — what is drawn a fixed"
                  f" size in pixels shows larger while dragging", file=sys.stderr, flush=True)
    return 1.0


def keep_bars_sized(view):
    """The colour bars of `view` (a view proxy) kept their size on screen in
    the frames of a drag (engine/bar_frame): before each frame, when the view
    is about to draw at another size, their pixel sizes follow the frame's
    share of the resolution, and come back on release. Returns what the
    caller keeps alive (VTK holds no reference to a Python callable), None
    when the view's size cannot be followed."""
    from fesviz.engine.bar_frame import BarFrames
    keeper = BarFrames()

    def bars():
        # every bar, a hidden one too: one hidden during a drag still gets its sizes back
        return {r.GetGlobalIDAsString(): r for r in view.Representations
                if r.GetXMLName() == "ScalarBarWidgetRepresentation"}

    def sized(*_):
        try:
            keeper.frame(bars(), drag_ratio(view))
        except Exception as exc:
            print(f"[fespp] colour bars not sized for the frame ({exc!r})", file=sys.stderr, flush=True)

    try:
        prop = view.GetProperty("ViewSize").SMProperty
        return keeper, sized, prop, prop.AddObserver("ModifiedEvent", sized)
    except Exception as exc:
        print(f"[fespp] colour bars not followed through drags ({exc!r})", file=sys.stderr, flush=True)
        return None


def in_drag(view):
    """Whether `view` (a view proxy) draws a frame of a camera drag. trame's
    mouse handler raises the view's UseInteractiveRenderingForScreenshots
    while a button is down and lowers it before the release is handled, so
    the frame at release is at rest; a GPU drags at full resolution (GPU
    above), which the frame's share of the resolution cannot tell. A frame
    smaller than the view at rest is a drag's too."""
    if int(getattr(view, "UseInteractiveRenderingForScreenshots", 0) or 0):
        return True
    return drag_ratio(view) < 1.0


def _forced(name, lo, hi, cast):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = cast(raw)
    except ValueError:
        print(f"[fespp] {name}={raw!r} is not a number — ignored",
              file=sys.stderr, flush=True)
        return None
    if not lo <= value <= hi:
        print(f"[fespp] {name}={raw} is outside {lo:g}..{hi:g} — ignored",
              file=sys.stderr, flush=True)
        return None
    return value


def interactive_frames(kind):
    """Return the (ratio, quality) of a drag frame for the backend `kind`.

    `kind` is "gpu", "software", or "" when the window would not say (then
    the safe, blurred default). The environment overrides apply on top, and
    the choice is printed once per session.
    """
    ratio, quality = GPU if kind == "gpu" else SOFTWARE
    why = "GPU" if kind == "gpu" else (
        "software rendering" if kind == "software" else "backend unknown")
    forced_ratio = _forced("FESPP_INTERACTIVE_RATIO", 0.25, 1.0, float)
    forced_quality = _forced("FESPP_INTERACTIVE_QUALITY", 1, 100, int)
    if forced_ratio is not None:
        ratio = forced_ratio
        why = "FESPP_INTERACTIVE_RATIO"
    if forced_quality is not None:
        quality = forced_quality
        why = "FESPP_INTERACTIVE_QUALITY" if forced_ratio is None else (
            "FESPP_INTERACTIVE_RATIO and FESPP_INTERACTIVE_QUALITY")
    if not _SAID:
        _SAID.append(True)
        pixels = "full resolution" if ratio >= 1.0 else f"{ratio:g} of the resolution"
        print(f"[fespp] drag frames: {pixels}, JPEG {quality} ({why})",
              file=sys.stderr, flush=True)
    return ratio, quality
