"""Updater: follows the gianghn fork and upgrades .deb installs only via apt."""

import unittest
from unittest import mock

from openkraken.backend import updater


class UpdaterTest(unittest.TestCase):
    def test_checks_the_fork(self) -> None:
        assert updater.REPO == "gianghn/OpenKraken"

    def test_version_compare(self) -> None:
        assert updater._version_tuple("v0.5.3") > updater._version_tuple("0.5.2")
        assert updater._version_tuple("garbage") == ()

    def test_deb_without_the_apt_source_reports_but_does_not_apply(self) -> None:
        with (
            mock.patch.object(updater, "_install_flavor", return_value="deb"),
            mock.patch.object(updater, "latest_release_version", return_value="99.0.0"),
            mock.patch.object(updater, "_can_apt_update", return_value=False),
        ):
            status = updater._check_packaged("abc1234")
        assert status.update_available
        assert not status.can_apply
        assert "APT repository" in status.message

    def test_deb_upgrade_runs_only_the_apt_helper(self) -> None:
        done = mock.Mock(returncode=0, stdout="", stderr="")
        with (
            mock.patch.object(updater, "_git_head", return_value=None),
            mock.patch.object(updater, "_install_flavor", return_value="deb"),
            mock.patch.object(updater, "_can_apt_update", return_value=True),
            mock.patch("subprocess.run", return_value=done) as run,
        ):
            ok, _ = updater.apply_update()
        assert ok
        assert run.call_args.args[0] == ["/usr/bin/pkexec", "/usr/lib/openkraken/apt-update"]

    def test_pacman_install_is_report_only(self) -> None:
        with (
            mock.patch.object(updater, "_git_head", return_value=None),
            mock.patch.object(updater, "_install_flavor", return_value="pacman"),
            mock.patch("subprocess.run") as run,
        ):
            ok, msg = updater.apply_update()
        assert not ok
        assert "package manager" in msg
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
