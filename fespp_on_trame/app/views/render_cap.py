"""How the 3D views draw their image, chosen live from the bar's door
(widgets/newview ImageDoor): the most pixels a view is drawn at
(engine/render_cap) and what a view draws while it moves, a decimated copy
or the whole geometry (engine/lod_threshold).

trame's image delivery draws a view at the size the browser reports for it
(viewport.image.push.original.size), times the drag ratio while a gesture
lasts. Its handler is wrapped once, before the server registers it (wslink
maps each RPC to the class's function when the server starts): the size it
keeps is the reported one brought under the cap, and the browser stretches
the image back to the view as it does a drag frame's. Picking
(selection_state._display_xy) and the drag ratio (frames.drag_ratio) read
sizes relative to the drawn one, so they follow.

FESPP_MAX_RESOLUTION (960x540, qHD, native...) sets where a deployment
starts; a value that cannot be read is said and the default kept. The
moving geometry starts as the backend deserves (decimated when the
processor draws, whole on a graphics card; FESPP_LOD_MB forces it), and a
choice made in the bar holds for the views opened after it.
"""
import functools
import os
import sys

from fespp_on_trame.engine import lod_threshold
from fespp_on_trame.engine import render_cap as rule

#: the interface's key of the chosen cap ("960x540", "native")
STATE_KEY = "ui_max_resolution"
#: what a view draws while it moves, as the door shows it ("simplified", "full"; "" before a view says its backend)
MOVING_KEY = "ui_moving_geometry"
_MOVING = []     # [choice] once made in the bar
_DEFAULT = []    # [what the backend draws] once said to the door: not a choice when it comes back
_STATE = []      # [the server's state] once the door is built
_CAP = []        # [cap] once read: (width, height), or None for the view's own size
_REPORTED = {}   # (id(protocol), view's global id) -> (protocol, view id as asked, width, height)
_ORIGINAL = []   # [the unwrapped set_view_size] once installed


def _note(text):
    print(f"[fespp] {text}", file=sys.stderr, flush=True)


def current():
    """The cap in force: FESPP_MAX_RESOLUTION at the first call, then the
    last one chosen."""
    if not _CAP:
        raw = os.environ.get("FESPP_MAX_RESOLUTION")
        cap = rule.DEFAULT
        if raw is not None:
            try:
                cap = rule.parse(raw)
            except ValueError:
                _note(f"FESPP_MAX_RESOLUTION={raw!r} is not a resolution — {rule.label(cap)} kept")
        _CAP.append(cap)
        _note(f"3D views drawn at most at {rule.label(cap)}")
    return _CAP[0]


def install(cls=None):
    """Wrap the image delivery's size handler (`cls`, trame's ParaView one
    when None) once; returns whether the cap is in force."""
    if _ORIGINAL:
        return True
    if cls is None:
        try:
            from trame_vtk.modules.paraview.protocols.publish_image_delivery import (
                ParaViewWebPublishImageDelivery as cls)
        except ImportError as exc:
            _note(f"3D views drawn at their own size: the image delivery not found ({exc!r})")
            return False
    original = cls.set_view_size

    @functools.wraps(original)  # carries the RPC's name (wslink's _wslinkuris) along
    def set_view_size(self, view_id, width, height):
        view = self.get_view(view_id)
        if view is not None:
            _REPORTED[(id(self), view.GetGlobalIDAsString())] = (self, view_id, width, height)
        capped = rule.capped_size(width, height, current())
        return original(self, view_id, *capped)

    cls.set_view_size = set_view_size
    _ORIGINAL.append(original)
    return True


def set_cap(cap):
    """Draw every view at most at `cap` from now on, the views already shown
    redrawn at once; returns how many were."""
    current()
    _CAP[0] = cap
    redrawn = 0
    for (_, gid), (proto, view_id, width, height) in list(_REPORTED.items()):
        try:
            info = proto.tracking_views.get(gid)
            if not info:
                continue
            proto.set_view_size(view_id, width, height)
            # the drawn size now, at the ratio in force (a drag's if one lasts)
            proto.set_view_quality(view_id, info.get("quality", 100), info.get("ratio", 1), False)
            proto.app.InvalidateCache(proto.get_view(view_id).SMProxy)
            proto.push_render(gid)
            redrawn += 1
        except Exception as exc:
            _note(f"a view not redrawn at {rule.label(cap)} ({exc!r})")
    _note(f"3D views drawn at most at {rule.label(cap)} ({redrawn} redrawn)")
    return redrawn


def lod_for(kind):
    """(MB, why) of the LOD threshold a view drawn by `kind` gets: the bar's
    choice once made, else its backend's (engine/lod_threshold, FESPP_LOD_MB
    first); None leaves the view as trame set it. Says the backend's choice
    to the door the first time."""
    if _MOVING:
        return lod_threshold.mb_for(_MOVING[0]), "chosen in the bar"
    forced = os.environ.get("FESPP_LOD_MB", "")
    try:
        chosen = lod_threshold.threshold(kind, forced)
    except ValueError:
        _note(f"FESPP_LOD_MB={forced.strip()!r} is not a number — ignored")
        chosen = lod_threshold.threshold(kind)
    if _STATE and not _STATE[0][MOVING_KEY]:
        _DEFAULT[:] = [lod_threshold.moving(chosen[0] if chosen else None)]
        _STATE[0][MOVING_KEY] = _DEFAULT[0]
    return chosen


def _render_views():
    from paraview import simple as pvsimple
    return pvsimple.GetRenderViews()


def _settings():
    from paraview import simple as pvsimple
    return pvsimple.GetSettingsProxy("RenderViewSettings")


def set_moving(choice):
    """Draw every view's moving geometry as `choice` says ("simplified",
    "full"), the views opened later too; returns how many views took it."""
    mb = lod_threshold.mb_for(choice)
    _MOVING[:] = [choice]
    took = 0
    try:
        _settings().LODThreshold = mb
    except Exception as exc:
        _note(f"the views opened later keep their threshold ({exc!r})")
    for view in _render_views():
        try:
            view.LODThreshold = mb
            took += 1
        except Exception as exc:
            _note(f"a view keeps its threshold ({exc!r})")
    _note(f"{lod_threshold.said(mb, 'chosen in the bar')} ({took} views)")
    return took


def build(server):
    """The bar's door to the 3D image, in the toolbar being built."""
    from trame_fespp_newview.widgets import ImageDoor
    install()
    state = server.state
    state.setdefault(STATE_KEY, rule.key(current()))
    state.setdefault(MOVING_KEY, _MOVING[0] if _MOVING else "")
    state.setdefault("ui_resolution_options", rule.options())
    _STATE[:] = [state]
    ImageDoor(
        resolutions=("ui_resolution_options",),
        resolution=(STATE_KEY,),
        moving=(MOVING_KEY,),
        pick_resolution=f"{STATE_KEY} = $event",
        pick_moving=f"{MOVING_KEY} = $event",
    )

    @state.change(STATE_KEY)
    def _chosen(**kwargs):
        try:
            cap = rule.parse(kwargs.get(STATE_KEY))
        except ValueError as exc:
            _note(f"{exc} — {rule.label(current())} kept")
            return
        if cap != current():
            set_cap(cap)

    @state.change(MOVING_KEY)
    def _moving(**kwargs):
        choice = kwargs.get(MOVING_KEY)
        # nothing to change: the choice in force, or the backend's own value said to the door
        if not choice or choice == (_MOVING or _DEFAULT or [None])[0]:
            return
        try:
            set_moving(choice)
        except ValueError as exc:
            _note(str(exc))
