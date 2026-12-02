"""The most pixels a 3D view's image is drawn at, as a game's resolution.

The server draws a view at most `cap` = (width, height) pixels: a view
larger than that on either side is drawn smaller, one scale for both sides
so its proportions stay, and the browser stretches the image back to the
view. It is a ceiling, never a target: a view smaller than the cap is drawn
at its own size, and a narrow, tall view keeps its narrowness under a wide
cap (500 x 1600 under 1600 x 900 is drawn 281 x 900). None is no cap: the
view's own size. A cap of other proportions than the view's binds on one
side only.
"""

#: the choices offered, smallest first: (name, width, height), the display resolution standards' names
PRESETS = (
    ("FWQVGA", 432, 240),
    ("FWVGA", 854, 480),
    ("qHD", 960, 540),
    ("HD", 1280, 720),
    ("HD+", 1600, 900),
    ("FHD", 1920, 1080),
    ("WQHD", 2560, 1440),
)
#: where a deployment starts when it says nothing (FESPP_MAX_RESOLUTION): qHD
DEFAULT = (960, 540)
#: the words that mean "no cap, the view's own size"
NATIVE_WORDS = ("native", "none", "off", "0", "")


def parse(text):
    """Read a cap: "1600x900" (or 1600×900, 1600*900), a preset's name
    ("HD+", any case), or a word for no cap ("native", "none", "off", "0",
    "") -> None. Anything else raises ValueError, never a guess."""
    raw = str(text if text is not None else "").strip()
    if raw.lower() in NATIVE_WORDS:
        return None
    for name, width, height in PRESETS:
        if raw.lower() == name.lower():
            return (width, height)
    for sep in ("x", "X", "×", "*"):
        if sep in raw:
            left, _, right = (part.strip() for part in raw.partition(sep))
            if left.isdigit() and right.isdigit() and int(left) >= 64 and int(right) >= 64:
                return (int(left), int(right))
            break
    raise ValueError(f"not a resolution: {text!r} (e.g. 1600x900, HD+, native)")


def key(cap):
    """The cap as the interface keeps it: "1600x900", "native" for none."""
    return "native" if cap is None else f"{int(cap[0])}x{int(cap[1])}"


def label(cap):
    """The cap as a person reads it: "HD+ 1600 × 900", "1700 × 1000",
    "the view's own size"."""
    if cap is None:
        return "the view's own size"
    for name, width, height in PRESETS:
        if (width, height) == tuple(cap):
            return f"{name} {width} × {height}"
    return f"{int(cap[0])} × {int(cap[1])}"


def capped_size(width, height, cap):
    """The (width, height) a view of `width` x `height` pixels is drawn at
    under `cap`: one scale for both sides, never above 1, at least 1 pixel."""
    width, height = float(width), float(height)
    if cap is None or width <= 0 or height <= 0:
        return int(width + 0.5), int(height + 0.5)
    scale = min(1.0, cap[0] / width, cap[1] / height)
    return max(1, int(width * scale + 0.5)), max(1, int(height * scale + 0.5))


def options():
    """The choices the bar offers, smallest first, then no cap:
    [{value, label, title}] (the shared kit's option shape)."""
    out = [{"value": key((w, h)), "label": f"{name} · {w} × {h}", "title": f"At most {w} × {h} pixels"}
           for name, w, h in PRESETS]
    return out + [{"value": key(None), "label": "View size", "title": "The view's own size, no limit"}]
