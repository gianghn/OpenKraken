"""Lighting routed to the NZXT 2023 RGB Controller (1e71:2012).

On 2023 Kraken setups the pump has no LEDs; the fan RGB hangs off a separate
controller. Hardware-free: fakes stand in for both liquidctl drivers and record
every HID report.

Run with:  python3 -m unittest discover -s tests
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openkraken.backend.device import KrakenDevice, _find_rgb_controller

_F140_RGB_CORE = 0x17


class _FakeHid:
    def __init__(self) -> None:
        self.reports: list[list[int]] = []

    def write(self, data: list[int]) -> None:
        self.reports.append(list(data))


class _Accessory:
    """Mimics liquidctl's ``Hue2Accessory``: the id is in ``.value``."""

    def __init__(self, value: int) -> None:
        self.value = value


class Nzxt2023RgbController:
    """Named like the liquidctl driver, which is how the device finds it."""

    vendor_id = 0x1E71

    def __init__(self) -> None:
        self.device = _FakeHid()
        self.released = False

    def connect(self) -> None:
        pass

    def initialize(self) -> list[tuple[str, object, str]]:
        return [
            ("Firmware version", "1.4.0", ""),
            ("LED 2", _Accessory(_F140_RGB_CORE), ""),
            ("LED 3", _Accessory(_F140_RGB_CORE), ""),
        ]

    def disconnect(self) -> None:
        self.released = True


class _FakeKraken:
    def __init__(self) -> None:
        self.device = _FakeHid()

    def disconnect(self) -> None:
        pass


def _device_with_controller() -> tuple[KrakenDevice, _FakeKraken, Nzxt2023RgbController]:
    device = KrakenDevice()
    kraken = _FakeKraken()
    device._dev = kraken
    device._connected = True
    controller = Nzxt2023RgbController()
    device._attach_rgb_controller(controller)
    return device, kraken, controller


class RgbControllerTest(unittest.TestCase):
    def test_finds_controller_among_candidates(self) -> None:
        controller = Nzxt2023RgbController()
        assert _find_rgb_controller([_FakeKraken(), controller]) is controller
        assert _find_rgb_controller([_FakeKraken()]) is None

    def test_fans_led_count_is_the_sum_of_the_controller_fans(self) -> None:
        device, _, _ = _device_with_controller()
        assert device.led_count_for("fans") == 16
        info = device.lighting_info
        assert info is not None
        assert info.accessories["fans"] == [_F140_RGB_CORE] * 2

    def test_fans_frame_is_split_across_controller_channels(self) -> None:
        device, kraken, controller = _device_with_controller()
        frame = [(1, 2, 3)] * 8 + [(4, 5, 6)] * 8

        assert device.write_lighting_frame("fans", frame)

        assert kraken.device.reports == []
        reports = controller.device.reports
        # Per channel: 0x22 0x10, 0x22 0x11, apply -- as liquidctl's driver sends.
        assert [r[:3] for r in reports] == [
            [0x22, 0x10, 0x02],
            [0x22, 0x11, 0x02],
            [0x22, 0xA0, 0x02],
            [0x22, 0x10, 0x04],
            [0x22, 0x11, 0x04],
            [0x22, 0xA0, 0x04],
        ]
        # GRB on the wire; LED 2 gets the first 8 LEDs, LED 3 the next 8, rest dark.
        assert reports[0][4:7] == [2, 1, 3]
        assert reports[0][4 + 8 * 3 : 7 + 8 * 3] == [0, 0, 0]
        assert reports[3][4:7] == [5, 4, 6]
        # liquidctl's apply byte 7 for this controller.
        assert reports[2][7] == 0x08

    def test_ring_frame_still_goes_to_the_cooler(self) -> None:
        device, kraken, controller = _device_with_controller()
        assert device.write_lighting_frame("ring", [(9, 9, 9)] * 24)
        assert controller.device.reports == []
        assert kraken.device.reports[0][:3] == [0x22, 0x10, 0x01]

    def test_disconnect_releases_the_controller(self) -> None:
        device, _, controller = _device_with_controller()
        device.disconnect()
        assert controller.released
        assert not device.write_lighting_frame("fans", [(1, 1, 1)] * 16)


if __name__ == "__main__":
    unittest.main()
