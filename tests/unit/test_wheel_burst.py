from fespp_on_trame.engine.wheel_burst import WheelBursts


def test_first_notch_starts_the_burst_the_next_do_not():
    bursts = WheelBursts()
    assert bursts.notch("v1") is True
    assert bursts.notch("v1") is False
    assert bursts.notch("v1") is False
    assert bursts.moving("v1")


def test_end_puts_every_moving_view_back_once():
    bursts = WheelBursts()
    bursts.notch("v2")
    bursts.notch("v1")
    assert bursts.end() == ["v1", "v2"]
    assert bursts.end() == []
    assert not bursts.moving("v1")
    # the next burst starts again
    assert bursts.notch("v1") is True


def test_an_end_without_a_burst_changes_nothing():
    # a drag's own end: the drag's release has put its view back
    assert WheelBursts().end() == []


def test_end_while_a_button_is_held_waits_for_the_next_end():
    bursts = WheelBursts()
    bursts.notch("v1")
    assert bursts.end(held=True) == []
    assert bursts.moving("v1")
    assert bursts.end() == ["v1"]


def test_a_closed_view_is_forgotten():
    bursts = WheelBursts()
    bursts.notch("v1")
    bursts.forget("v1")
    assert bursts.end() == []
