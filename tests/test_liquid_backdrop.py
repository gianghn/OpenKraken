"""Liquid screen: the backdrop is shown before the firmware liquid mode."""

import unittest
from pathlib import Path

from PIL import Image

from openkraken.backend.device import KrakenDevice
from openkraken.backend.lcd_backdrop import render_liquid_backdrop
from openkraken.backend.lcd_render import CANVAS


class _Driver:
    def __init__(self) -> None:
        self.modes: list[tuple[str, object]] = []

    def set_screen(self, _channel: str, mode: str, value: object) -> None:
        self.modes.append((mode, value))


def _connected(driver: _Driver) -> KrakenDevice:
    device = KrakenDevice()
    device._dev = driver
    device._connected = True
    return device


class LiquidBackdropTest(unittest.TestCase):
    def test_backdrop_goes_up_before_the_liquid_switch(self) -> None:
        # The firmware draws the number over the last image; an old sensor
        # frame showed through until the backdrop was shown first.
        driver = _Driver()
        assert _connected(driver).set_lcd_liquid_mode("bg.png")
        assert driver.modes == [("static", "bg.png"), ("liquid", None)]

    def test_without_a_backdrop_only_the_liquid_switch_is_sent(self) -> None:
        driver = _Driver()
        assert _connected(driver).set_lcd_liquid_mode()
        assert driver.modes == [("liquid", None)]

    def test_backdrop_is_black_in_the_middle_and_ringed(self) -> None:
        path = Path(render_liquid_backdrop((124, 58, 237)))
        with Image.open(path) as img:
            assert img.size == (CANVAS, CANVAS)
            assert img.getpixel((CANVAS // 2, CANVAS // 2)) == (0, 0, 0)
            assert img.getpixel((CANVAS // 2, 26)) == (124, 58, 237)


if __name__ == "__main__":
    unittest.main()
