"""engine/render_cap: the most pixels a 3D view is drawn at, its proportions kept."""
import pytest

from fespp_on_trame.engine import render_cap as rc


def test_a_view_larger_than_the_cap_is_drawn_at_it_with_its_proportions():
    # the PO's 4K screen: a 3200 x 1050 view under HD+ is drawn at half its size
    assert rc.capped_size(3200, 1050, (1600, 900)) == (1600, 525)
    # a 3840 x 2160 view under FHD: exactly the cap
    assert rc.capped_size(3840, 2160, (1920, 1080)) == (1920, 1080)


def test_the_cap_is_a_ceiling_never_a_target():
    assert rc.capped_size(1200, 700, (1600, 900)) == (1200, 700)
    assert rc.capped_size(1600, 900, (1600, 900)) == (1600, 900)


def test_a_narrow_tall_view_keeps_its_narrowness():
    # the height binds: 1600 -> 900, the width follows (500 -> 281)
    assert rc.capped_size(500, 1600, (1600, 900)) == (281, 900)


def test_no_cap_is_the_views_own_size():
    assert rc.capped_size(3200, 1050, None) == (3200, 1050)


def test_parse_reads_sizes_presets_and_the_words_for_none():
    assert rc.parse("1600x900") == (1600, 900)
    assert rc.parse(" 1920 × 1080 ") == (1920, 1080)
    assert rc.parse("hd+") == (1600, 900)
    assert rc.parse("WQHD") == (2560, 1440)
    for word in ("native", "None", "off", "0", ""):
        assert rc.parse(word) is None


@pytest.mark.parametrize("bad", ["big", "1600", "16x9", "1600xabc", "x900"])
def test_parse_refuses_what_it_cannot_read(bad):
    with pytest.raises(ValueError):
        rc.parse(bad)


def test_key_and_label_round_trip_the_presets():
    for name, width, height in rc.PRESETS:
        cap = (width, height)
        assert rc.parse(rc.key(cap)) == cap
        assert rc.label(cap) == f"{name} {width} × {height}"
    assert rc.key(None) == "native" and rc.parse(rc.key(None)) is None
    assert rc.label((1700, 1000)) == "1700 × 1000"


def test_the_default_is_qhd():
    assert rc.DEFAULT == (960, 540) and rc.label(rc.DEFAULT).startswith("qHD")


def test_the_presets_go_from_fwqvga_to_wqhd_smallest_first():
    names = [name for name, _w, _h in rc.PRESETS]
    assert names == ["FWQVGA", "FWVGA", "qHD", "HD", "HD+", "FHD", "WQHD"]
    sizes = [w * h for _n, w, h in rc.PRESETS]
    assert sizes == sorted(sizes)


def test_the_bar_offers_every_preset_then_the_views_own_size():
    opts = rc.options()
    assert [o["value"] for o in opts] == [rc.key((w, h)) for _n, w, h in rc.PRESETS] + ["native"]
    assert opts[0]["label"] == "FWQVGA · 432 × 240" and opts[-1]["label"] == "View size"
    assert all(o["title"] for o in opts)
