"""Check GitHub for a newer OpenKraken and (where we can) apply it.

Pure stdlib (``urllib``/``subprocess``) so it adds no dependency.  All network
and process work is best-effort and never raises out of the public functions;
the GUI runs them on a worker thread.

Update model:

* **git checkout** (the dev / ``install.sh`` layout): compare the local ``HEAD``
  to ``main`` on GitHub.  :func:`apply_update` does ``git pull --ff-only`` and
  the app then restarts.
* **Debian/Ubuntu package**: compare the installed version to the newest GitHub
  release.  :func:`apply_update` runs ``/usr/lib/openkraken/apt-update`` as root
  through ``pkexec``; it upgrades ``openkraken`` from the signed APT repository
  only, so apt checks the signature and the user's pins.
* **anything else** (Arch package, unknown): we still *report* whether a newer
  version exists, and point at the package manager or the releases page.

Every process runs with a fixed argument list; variable text (notification
title and body, icon path) goes through the environment, never the command.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openkraken import __version__

_LOGGER = logging.getLogger(__name__)

REPO = "gianghn/OpenKraken"
RELEASES_URL = f"https://github.com/{REPO}/releases"
_TIMEOUT = 6.0
_HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "OpenKraken-updater"}

#: Root helper shipped in the .deb (packaging/apt-update.sh).
_APT_HELPER = Path("/usr/lib/openkraken/apt-update")
_APT_SOURCE = Path("/etc/apt/sources.list.d/openkraken.list")
_PKEXEC = Path("/usr/bin/pkexec")
_NOTIFY_SEND = Path("/usr/bin/notify-send")
_XDG_OPEN = Path("/usr/bin/xdg-open")
#: pkexec exit codes when the password dialog is dismissed or auth fails.
_PKEXEC_CANCELLED = (126, 127)
#: apt-update's exit code when the APT source is not set up.
_APT_NO_SOURCE = 3

_FETCH_ERRORS = (urllib.error.URLError, OSError, ValueError)


def _as_dict(raw: bytes) -> dict[str, Any] | None:
    payload = json.loads(raw.decode("utf-8"))
    return payload if isinstance(payload, dict) else None


# The GitHub URLs are written out in each urlopen call so the linter can see
# they are fixed https URLs.
def _latest_release() -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(
            urllib.request.Request(
                "https://api.github.com/repos/gianghn/OpenKraken/releases/latest",
                headers=_HEADERS,
            ),
            timeout=_TIMEOUT,
        ) as resp:
            return _as_dict(resp.read())
    except _FETCH_ERRORS as exc:
        _LOGGER.info("update check: GitHub request failed (%s)", exc)
        return None


def _fetch_remote_head() -> str | None:
    """Latest commit SHA on ``main`` via the GitHub API."""
    try:
        with urllib.request.urlopen(
            urllib.request.Request(
                "https://api.github.com/repos/gianghn/OpenKraken/commits/main",
                headers=_HEADERS,
            ),
            timeout=_TIMEOUT,
        ) as resp:
            payload = _as_dict(resp.read())
    except _FETCH_ERRORS as exc:
        _LOGGER.info("update check: could not reach GitHub (%s)", exc)
        return None
    sha = payload.get("sha") if payload else None
    return sha if isinstance(sha, str) and sha else None


def _version_tuple(text: str) -> tuple[int, ...]:
    """Parse 'v1.2.3' / '1.2.3' into a comparable tuple; () if unparsable."""
    cleaned = (text or "").lstrip("vV").split("-")[0].split("+")[0]
    try:
        return tuple(int(p) for p in cleaned.split(".") if p)
    except ValueError:
        return ()


def latest_release_version() -> str | None:
    """Tag of the newest published GitHub release (without the 'v'), or None."""
    payload = _latest_release()
    tag = payload.get("tag_name") if payload else None
    return tag.lstrip("vV") if isinstance(tag, str) and tag else None


@dataclass
class UpdateStatus:
    """Result of an update check."""

    checked: bool  # the network check completed
    update_available: bool
    can_apply: bool  # an in-app update path exists (git pull / apt)
    local_rev: str | None  # short local commit (git checkout) else None
    remote_rev: str | None  # short upstream commit, or the newest version
    message: str  # human-readable summary for the UI
    error: str | None = None  # set when the check itself failed
    latest_version: str | None = None  # newest release version, when known
    #: How this copy was installed: "git", "deb", "pacman" or "unknown".
    flavor: str = "unknown"


def _repo_dir() -> Path:
    """Directory of the installed package tree (…/openkraken/..)."""
    return Path(__file__).resolve().parent.parent.parent


def _git_output(proc: subprocess.CompletedProcess[str]) -> tuple[int, str]:
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def _git_head(repo: Path) -> str | None:
    """Local ``HEAD`` of the checkout at *repo*, or None if it is not one."""
    if not (repo / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            ["/usr/bin/git", "rev-parse", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    rc, out = _git_output(proc)
    return out if rc == 0 and out else None


def _owned_by(listing: Path, me: str) -> bool:
    try:
        return me in listing.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False


def _install_flavor() -> str:
    """How this copy of OpenKraken was installed.

    ``"git"`` (a checkout), ``"deb"`` or ``"pacman"`` (a package that owns this
    very file, read from the package manager's own file lists), or
    ``"unknown"``.  Asking who owns this file, rather than sniffing
    ``/etc/os-release``, is what decides which command can upgrade us.
    """
    if _git_head(_repo_dir()) is not None:
        return "git"
    me = str(Path(__file__).resolve())
    if _owned_by(Path("/var/lib/dpkg/info/openkraken.list"), me):
        return "deb"
    for files in Path("/var/lib/pacman/local").glob("openkraken-*/files"):
        if _owned_by(files, me.lstrip("/")):
            return "pacman"
    return "unknown"


def _can_apt_update() -> bool:
    return _APT_HELPER.exists() and _APT_SOURCE.exists() and _PKEXEC.exists()


def _manual_update_hint(flavor: str) -> str:
    """One sentence telling the user how to update this kind of install."""
    if flavor == "pacman":
        return (
            "Update with your package manager, or rebuild from "
            "packaging/arch/ in an updated checkout."
        )
    if flavor == "deb":
        return "Add the OpenKraken APT repository (README), then run `sudo apt upgrade`."
    return "Update via your package manager or the releases page."


def _check_packaged(remote_short: str) -> UpdateStatus:
    """Compare the installed version to the newest GitHub release."""
    flavor = _install_flavor()
    latest = latest_release_version()
    if latest and _version_tuple(latest) > _version_tuple(__version__):
        can_apply = flavor == "deb" and _can_apt_update()
        hint = "" if can_apply else f" {_manual_update_hint(flavor)}"
        return UpdateStatus(
            checked=True,
            update_available=True,
            can_apply=can_apply,
            local_rev=None,
            remote_rev=latest,
            message=f"v{latest} is available (you have v{__version__}).{hint}",
            latest_version=latest,
            flavor=flavor,
        )
    return UpdateStatus(
        checked=True,
        update_available=False,
        can_apply=False,
        local_rev=None,
        remote_rev=latest or remote_short,
        message=f"OpenKraken v{__version__} is up to date.",
        latest_version=latest,
        flavor=flavor,
    )


def check_for_update() -> UpdateStatus:
    """Check GitHub for a newer version or commit; never raises."""
    local = _git_head(_repo_dir())
    remote = _fetch_remote_head()
    if remote is None:
        return UpdateStatus(
            checked=False,
            update_available=False,
            can_apply=False,
            local_rev=local[:7] if local else None,
            remote_rev=None,
            message="Couldn't reach GitHub to check for updates.",
            error="network",
        )
    if local is None:
        return _check_packaged(remote[:7])
    available = local != remote
    return UpdateStatus(
        checked=True,
        update_available=available,
        can_apply=True,
        local_rev=local[:7],
        remote_rev=remote[:7],
        message=(
            f"Update available ({local[:7]} → {remote[:7]})."
            if available
            else "OpenKraken is up to date."
        ),
        flavor="git",
    )


def _icon_path() -> str:
    """Path of the packaged app icon (for notifications), or a themed name."""
    icon = _repo_dir() / "openkraken" / "resources" / "openkraken-mark.png"
    return str(icon) if icon.exists() else "openkraken"


def _supports_actions() -> bool:
    try:
        proc = subprocess.run(
            ["/usr/bin/notify-send", "--help"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "--action" in (proc.stdout or "")


def notify_update(status: UpdateStatus, timeout: float = 600.0) -> str | None:
    """Desktop notification that an update is available; returns the action.

    Uses ``notify-send`` action buttons when supported (COSMIC/GNOME do):
    **Update now** (only when ``status.can_apply``) and **Release notes**.
    Blocks until the user clicks or dismisses, so call it from a worker thread.
    Returns ``"update"``, ``"open"``, or ``None`` (dismissed / no notify-send /
    no action support -- a plain notification is shown instead when possible).
    Never raises.
    """
    if not _NOTIFY_SEND.exists():
        return None
    latest = status.latest_version or status.remote_rev or "a new version"
    env = {
        **os.environ,
        "OK_ICON": _icon_path(),
        "OK_TITLE": f"OpenKraken {latest} is available",
        "OK_BODY": f"You have {__version__}.",
        "OK_CAN_APPLY": "1" if status.can_apply else "",
    }
    if not _supports_actions():
        # Informational fallback: no buttons available.
        with contextlib.suppress(OSError):
            subprocess.Popen(
                [
                    "/bin/sh",
                    "-c",
                    (
                        'exec /usr/bin/notify-send --app-name OpenKraken --icon "$OK_ICON" '
                        '"$OK_TITLE" "$OK_BODY Open Settings → Check for updates."'
                    ),
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        return None
    try:
        # Blocks until clicked or dismissed and prints the chosen action key;
        # "Update now" only when OK_CAN_APPLY is set.
        proc = subprocess.run(
            [
                "/bin/sh",
                "-c",
                (
                    'set -- --action open="Release notes"; '
                    '[ -n "${OK_CAN_APPLY-}" ] && set -- --action update="Update now" "$@"; '
                    'exec /usr/bin/notify-send --app-name OpenKraken --icon "$OK_ICON" "$@" '
                    '"$OK_TITLE" "$OK_BODY"'
                ),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    key = (proc.stdout or "").strip()
    if key == "open":
        _open_release_page()
        return "open"
    return key or None


def _open_release_page() -> None:
    if not _XDG_OPEN.exists():
        return
    with contextlib.suppress(OSError):
        subprocess.Popen(
            ["/usr/bin/xdg-open", "https://github.com/gianghn/OpenKraken/releases"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def _git_pull(repo: Path) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["/usr/bin/git", "pull", "--ff-only", "origin", "main"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=_TIMEOUT * 10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"Update failed: {exc}"
    rc, out = _git_output(proc)
    if rc != 0:
        _LOGGER.warning("git pull failed: %s", out)
        return False, f"Update failed: {out.splitlines()[-1] if out else 'git pull error'}"
    _LOGGER.info("updated via git pull: %s", out.replace("\n", " ")[:200])
    return True, "Updated. Restart OpenKraken to run the new version."


def _apt_update(timeout: float = 300.0) -> tuple[bool, str]:
    """Upgrade the package from the signed APT repo, as root via PolicyKit.

    ``pkexec`` raises the desktop's authentication dialog; a dismissed or
    failed prompt comes back as exit code 126/127, which we report as a
    cancellation rather than an apt failure.
    """
    try:
        proc = subprocess.run(
            ["/usr/bin/pkexec", "/usr/lib/openkraken/apt-update"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode == 0:
        return True, "Update installed. Restart OpenKraken to run the new version."
    if proc.returncode in _PKEXEC_CANCELLED:
        return False, "Authentication cancelled."
    if proc.returncode == _APT_NO_SOURCE:
        return False, _manual_update_hint("deb")
    detail = (proc.stderr or proc.stdout or "").strip().splitlines()
    return False, detail[-1] if detail else f"apt-update exited {proc.returncode}"


def apply_update(status: UpdateStatus | None = None) -> tuple[bool, str]:
    """Apply the available update; return (success, message). Never raises.

    * git checkout -> ``git pull --ff-only``;
    * Debian/Ubuntu package -> ``apt-get install --only-upgrade openkraken``
      from the signed APT repo, as root via ``pkexec``.

    ``status`` (from :func:`check_for_update`) supplies the flavour; when
    omitted it is re-derived.
    """
    repo = _repo_dir()
    if _git_head(repo) is not None:
        return _git_pull(repo)
    flavor = status.flavor if status is not None and status.flavor != "unknown" else None
    flavor = flavor or _install_flavor()
    if flavor != "deb" or not _can_apt_update():
        return False, _manual_update_hint(flavor)
    return _apt_update()
