"""app/views/render_cap: trame's size handler wrapped (its RPC name kept), the
drawn size brought under the cap, a new cap applied live to the views shown."""
import pytest

from fespp_on_trame.app.views import render_cap


class _Proxy:
    pass


class _View:
    def __init__(self, gid):
        self.gid = gid
        self.SMProxy = _Proxy()

    def GetGlobalIDAsString(self):
        return self.gid


class _App:
    def __init__(self):
        self.invalidated = 0

    def InvalidateCache(self, _proxy):
        self.invalidated += 1


def _delivery_class():
    """A stand-in for trame's ParaViewWebPublishImageDelivery: the size and
    quality handlers as trame writes them, the RPC name as wslink marks it."""
    class Delivery:
        def __init__(self):
            self.views = {"7": _View("7")}
            self.tracking_views = {"7": {"quality": 90, "ratio": 1}}
            self.app = _App()
            self.sizes, self.pushed = [], []

        def get_view(self, view_id):
            return self.views[str(view_id)]

        def set_view_size(self, view_id, width, height):
            self.tracking_views[self.get_view(view_id).gid]["originalSize"] = (int(width + 0.5), int(height + 0.5))
            return {"result": "success"}

        def set_view_quality(self, view_id, quality, ratio=1, update_linked_view=True):
            info = self.tracking_views[self.get_view(view_id).gid]
            info.update(quality=quality, ratio=ratio)
            self.sizes.append(tuple(int(s * ratio + 0.5) for s in info["originalSize"]))

        def push_render(self, gid):
            self.pushed.append(gid)

    Delivery.set_view_size.__dict__["_wslinkuris"] = [{"uri": "viewport.image.push.original.size"}]
    return Delivery


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.delenv("FESPP_MAX_RESOLUTION", raising=False)
    monkeypatch.delenv("FESPP_LOD_MB", raising=False)
    kept = (render_cap._CAP, render_cap._ORIGINAL, render_cap._MOVING, render_cap._DEFAULT, render_cap._STATE)
    for k in kept:
        k.clear()
    render_cap._REPORTED.clear()
    yield
    for k in kept:
        k.clear()
    render_cap._REPORTED.clear()


def test_the_wrapped_handler_keeps_its_rpc_name_and_draws_under_the_default():
    cls = _delivery_class()
    assert render_cap.install(cls)
    assert cls.set_view_size.__dict__["_wslinkuris"][0]["uri"] == "viewport.image.push.original.size"
    proto = cls()
    proto.set_view_size("7", 3200, 1050)
    # qHD: the width binds (960 / 3200), the height follows
    assert proto.tracking_views["7"]["originalSize"] == (960, 315)


def test_install_wraps_once():
    cls = _delivery_class()
    render_cap.install(cls)
    once = cls.set_view_size
    render_cap.install(cls)
    assert cls.set_view_size is once


def test_a_new_cap_redraws_the_views_shown_at_their_reported_size():
    cls = _delivery_class()
    render_cap.install(cls)
    proto = cls()
    proto.set_view_size("7", 3200, 1050)
    assert render_cap.set_cap(None) == 1
    assert proto.tracking_views["7"]["originalSize"] == (3200, 1050)
    assert proto.sizes[-1] == (3200, 1050) and proto.pushed == ["7"] and proto.app.invalidated == 1
    render_cap.set_cap((960, 540))
    assert proto.tracking_views["7"]["originalSize"] == (960, 315)


def test_a_drag_in_progress_keeps_its_ratio_under_a_new_cap():
    cls = _delivery_class()
    render_cap.install(cls)
    proto = cls()
    proto.set_view_size("7", 3200, 1050)
    proto.tracking_views["7"]["ratio"] = 0.5
    render_cap.set_cap((1920, 1080))
    assert proto.sizes[-1] == (960, 315)


def test_the_deployment_sets_the_start(monkeypatch):
    monkeypatch.setenv("FESPP_MAX_RESOLUTION", "native")
    assert render_cap.current() is None


def test_a_value_that_cannot_be_read_keeps_the_default(monkeypatch, capsys):
    monkeypatch.setenv("FESPP_MAX_RESOLUTION", "huge")
    assert render_cap.current() == (960, 540)
    assert "is not a resolution" in capsys.readouterr().err


class _Threshold:
    LODThreshold = None


def _views(monkeypatch, n=2):
    """n fake render views and the settings later views are born from."""
    views, settings = [_Threshold() for _ in range(n)], _Threshold()
    monkeypatch.setattr(render_cap, "_render_views", lambda: views)
    monkeypatch.setattr(render_cap, "_settings", lambda: settings)
    return views, settings


def test_the_processor_starts_simplified_and_a_card_full_and_the_door_is_told():
    state = {render_cap.MOVING_KEY: ""}
    render_cap._STATE[:] = [state]
    assert render_cap.lod_for("software") == (0.0, "software rendering")
    assert state[render_cap.MOVING_KEY] == "simplified"
    render_cap._STATE[:] = [{render_cap.MOVING_KEY: ""}]
    assert render_cap.lod_for("gpu") is None
    assert render_cap._STATE[0][render_cap.MOVING_KEY] == "full"


def test_a_choice_in_the_bar_applies_to_every_view_and_to_the_views_opened_later(monkeypatch):
    views, settings = _views(monkeypatch)
    assert render_cap.set_moving("full") == 2
    assert [v.LODThreshold for v in views] == [102400.0, 102400.0] and settings.LODThreshold == 102400.0
    # a view opened after the choice takes it, whatever its backend would have
    assert render_cap.lod_for("software") == (102400.0, "chosen in the bar")
    render_cap.set_moving("simplified")
    assert [v.LODThreshold for v in views] == [0.0, 0.0]


def test_fespp_lod_mb_still_forces_the_start(monkeypatch):
    monkeypatch.setenv("FESPP_LOD_MB", "20")
    assert render_cap.lod_for("gpu") == (20.0, "FESPP_LOD_MB")
