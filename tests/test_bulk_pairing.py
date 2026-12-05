"""The LCD bulk interface is paired even when the serial has trailing NULs."""

import errno
import sys
import types
import unittest
from unittest import mock

import usb.core

from openkraken.backend.device import KrakenDevice

_SERIAL = "\xbaL\x92\x82"


class _Handle:
    def __init__(self, serial: str) -> None:
        self.serial_number = serial
        self.opened = False

    def open(self) -> None:
        self.opened = True


class _BusyHandle(_Handle):
    def open(self) -> None:
        msg = "busy"
        raise usb.core.USBError(msg, errno=errno.EBUSY)


class _Hid:
    serial_number = _SERIAL


class _Driver:
    vendor_id = 0x1E71
    product_id = 0x300C
    device = _Hid()
    bulk_device: _Handle | None = None


def _paired(handles: list[_Handle]) -> _Handle | None:
    usb_module = types.SimpleNamespace(
        PyUsbDevice=types.SimpleNamespace(enumerate=lambda _v, _p: handles)
    )
    device = KrakenDevice()
    driver = _Driver()
    device._dev = driver
    with mock.patch.dict(sys.modules, {"liquidctl.driver.usb": usb_module}):
        device._pair_bulk_interface()
    return driver.bulk_device


class BulkPairingTest(unittest.TestCase):
    def test_pairs_handle_whose_serial_has_trailing_nuls(self) -> None:
        handle = _Handle(_SERIAL + "\x00\x00\x00")
        assert _paired([_Handle("other"), handle]) is handle
        assert handle.opened

    def test_leaves_bulk_unset_when_no_serial_matches(self) -> None:
        assert _paired([_Handle("other")]) is None

    def test_a_busy_interface_leaves_bulk_unset(self) -> None:
        handle = _BusyHandle(_SERIAL + "\x00")
        assert _paired([handle]) is None

    def test_a_bulk_interface_liquidctl_paired_is_kept(self) -> None:
        kept = _Handle(_SERIAL)
        device = KrakenDevice()
        driver = _Driver()
        driver.bulk_device = kept
        device._dev = driver
        device._pair_bulk_interface()
        assert driver.bulk_device is kept
        assert not kept.opened


if __name__ == "__main__":
    unittest.main()
