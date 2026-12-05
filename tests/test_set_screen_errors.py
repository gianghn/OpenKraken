"""set_screen error handling: which failures keep the cooler connected."""

import errno
import unittest

import usb.core

from openkraken.backend.device import KrakenDevice, _get_int, _parse_tuples

#: Never opened: the fake driver accepts any path.
_IMAGE = "lcd.png"
_DESYNC = AssertionError("missing messages (HID read desync)")


class _Hid:
    def __init__(self) -> None:
        self.flushes = 0

    def clear_enqueued_reports(self) -> None:
        self.flushes += 1


class _Driver:
    """``set_screen`` raises each queued error in turn, then succeeds."""

    def __init__(self, *errors: BaseException) -> None:
        self.errors = list(errors)
        self.calls = 0
        self.device = _Hid()
        self.disconnected = False

    def set_screen(self, _channel: str, _mode: str, _value: object) -> None:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)

    def disconnect(self) -> None:
        self.disconnected = True


def _connected(driver: _Driver) -> KrakenDevice:
    device = KrakenDevice()
    device._dev = driver
    device._connected = True
    return device


class SetScreenErrorTest(unittest.TestCase):
    def test_busy_bulk_interface_keeps_the_cooler_connected(self) -> None:
        # Issue #1: EBUSY on the image interface used to start a reconnect storm.
        device = _connected(_Driver(usb.core.USBError("busy", errno=errno.EBUSY)))
        assert not device.set_lcd_static(_IMAGE)
        assert device.is_connected
        assert device._lcd_bulk_unavailable

    def test_busy_hid_write_does_not_latch_image_uploads_off(self) -> None:
        device = _connected(_Driver(usb.core.USBError("busy", errno=errno.EBUSY)))
        assert not device.set_lcd_brightness(40)
        assert device.is_connected
        assert not device._lcd_bulk_unavailable

    def test_a_vanished_device_is_marked_disconnected(self) -> None:
        driver = _Driver(usb.core.USBError("gone", errno=errno.ENODEV))
        device = _connected(driver)
        assert not device.set_lcd_static(_IMAGE)
        assert not device.is_connected
        assert driver.disconnected

    def test_a_rejected_image_keeps_the_cooler_connected(self) -> None:
        device = _connected(_Driver(AssertionError("Max file size after resize is 24MB")))
        assert not device.set_lcd_gif("huge.gif")
        assert device.is_connected

    def test_a_desync_is_flushed_and_retried(self) -> None:
        driver = _Driver(_DESYNC)
        device = _connected(driver)
        assert device.set_lcd_brightness(40)
        assert driver.calls == 2
        assert driver.device.flushes == 1
        assert device.lcd_brightness == 40

    def test_a_desync_that_outlasts_the_retries_keeps_the_cooler_connected(self) -> None:
        driver = _Driver(_DESYNC, _DESYNC, _DESYNC)
        device = _connected(driver)
        assert not device.set_lcd_brightness(40)
        assert device.is_connected
        assert driver.calls == 3

    def test_a_successful_image_upload_clears_the_busy_latch(self) -> None:
        device = _connected(_Driver())
        device._lcd_bulk_unavailable = True
        assert device.set_lcd_static(_IMAGE)
        assert not device._lcd_bulk_unavailable


class StatusParsingTest(unittest.TestCase):
    def test_numbers_and_numeric_strings_are_rounded(self) -> None:
        parsed = _parse_tuples([("Pump speed", 41.6, "rpm"), ("Fan duty", "39.4", "%")])
        assert _get_int(parsed, "pump speed") == 42
        assert _get_int(parsed, "fan duty") == 39

    def test_unusable_values_and_rows_are_skipped(self) -> None:
        parsed = _parse_tuples([("Firmware", object(), ""), ("short",), (3, 1, "")])
        assert parsed[0][0] == "firmware"
        assert len(parsed) == 1
        assert _get_int(parsed, "firmware") is None

    def test_a_non_iterable_payload_parses_to_nothing(self) -> None:
        assert _parse_tuples(42) == []
        assert _parse_tuples(None) == []


if __name__ == "__main__":
    unittest.main()
