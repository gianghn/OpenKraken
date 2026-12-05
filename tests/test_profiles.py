"""The built-in cooling profiles stay safe for the loop."""

import unittest

from openkraken.backend import curves

_PUMP_FLOOR = 20
_ORDER = ("silent", "balanced", "performance")


class ProfileSafetyTest(unittest.TestCase):
    def test_every_curve_reaches_full_speed_before_the_critical_temperature(self) -> None:
        for name, preset in curves.PROFILES.items():
            for channel, points in preset.items():
                with self.subTest(profile=name, channel=channel):
                    assert curves.interpolate(points, curves.CRITICAL_TEMP - 10) == curves.DUTY_MAX

    def test_the_pump_never_drops_below_the_firmware_floor(self) -> None:
        for name, preset in curves.PROFILES.items():
            with self.subTest(profile=name):
                assert min(duty for _t, duty in preset["pump"]) >= _PUMP_FLOOR

    def test_curves_never_slow_down_as_the_liquid_warms(self) -> None:
        for name, preset in curves.PROFILES.items():
            for channel, points in preset.items():
                with self.subTest(profile=name, channel=channel):
                    duties = [duty for _t, duty in sorted(points)]
                    assert duties == sorted(duties)

    def test_each_profile_is_at_least_as_strong_as_the_quieter_one(self) -> None:
        for channel in ("pump", "fan"):
            for temp in range(20, curves.CRITICAL_TEMP):
                duties = [curves.interpolate(curves.PROFILES[p][channel], temp) for p in _ORDER]
                with self.subTest(channel=channel, temp=temp):
                    assert duties == sorted(duties)


if __name__ == "__main__":
    unittest.main()
