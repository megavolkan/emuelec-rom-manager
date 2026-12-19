from types import SimpleNamespace as E

from src.ui.wheel import wheel_units


def test_windows_one_notch_is_three_rows():
    assert wheel_units(E(num=None, delta=-120), is_windows=True) == 3
    assert wheel_units(E(num=None, delta=120), is_windows=True) == -3


def test_windows_small_precision_delta_still_moves():
    assert wheel_units(E(num=None, delta=-30), is_windows=True) == 1


def test_mac_uses_delta_directly():
    assert wheel_units(E(num=None, delta=-2), is_windows=False) == 2
    assert wheel_units(E(num=None, delta=1), is_windows=False) == -1


def test_linux_buttons():
    assert wheel_units(E(num=4, delta=0), is_windows=False) == -3
    assert wheel_units(E(num=5, delta=0), is_windows=False) == 3
