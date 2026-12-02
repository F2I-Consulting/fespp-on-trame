"""engine/lod_threshold: drawn by the processor, every gesture draws the decimated copy; a graphics card keeps
trame's setting; FESPP_LOD_MB forces any threshold."""
import pytest

from fespp_on_trame.engine import lod_threshold as lod


def test_the_processor_decimates_every_gesture():
    assert lod.threshold("software") == (0.0, "software rendering")


@pytest.mark.parametrize("kind", ["gpu", ""])
def test_a_card_or_an_unknown_backend_keeps_trames_setting(kind):
    assert lod.threshold(kind) is None


def test_fespp_lod_mb_forces_a_threshold_on_any_backend():
    assert lod.threshold("gpu", "5") == (5.0, "FESPP_LOD_MB")
    assert lod.threshold("software", " 102400 ") == (102400.0, "FESPP_LOD_MB")


def test_a_forced_text_that_is_not_a_number_is_refused():
    with pytest.raises(ValueError):
        lod.threshold("software", "always")


def test_what_is_said_names_the_rule():
    assert lod.said(0.0, "software rendering").startswith("interactive LOD: every gesture draws a decimated copy")
    assert "more than 20 MB" in lod.said(20.0, "FESPP_LOD_MB")


def test_the_bars_choice_and_the_threshold_say_the_same():
    assert lod.mb_for(lod.SIMPLIFIED) == 0.0 and lod.mb_for(lod.FULL) == lod.NEVER_MB
    assert lod.moving(0.0) == lod.SIMPLIFIED and lod.moving(20.0) == lod.SIMPLIFIED
    assert lod.moving(None) == lod.FULL and lod.moving(lod.NEVER_MB) == lod.FULL


def test_a_choice_the_bar_does_not_offer_is_refused():
    with pytest.raises(ValueError):
        lod.mb_for("decimated")


def test_a_view_that_never_decimates_says_so():
    assert "whole geometry" in lod.said(lod.NEVER_MB, "chosen in the bar")
