#!/usr/bin/env python3
"""Sensor logging, curve control and summary for the cooling load test.

``scripts/cooling-test.sh`` drives a run (see docs/COOLING_TUNING.md); this
script does the parts that talk to the cooler and the sensors:

    cooling_test.py apply PROFILE            write a profile's curves to the cooler
    cooling_test.py liquid                   print the liquid temperature
    cooling_test.py settle OUT PROFILE BASE  log until the liquid is back near BASE
    cooling_test.py watch OUT PROFILE PID    log while PID (the load) runs; stop it
                                             if the CPU hits 100 C or the liquid 55 C
    cooling_test.py summary OUT              one line per profile
"""

from __future__ import annotations

import argparse
import bisect
import csv
import errno
import importlib
import os
import signal
import sys
import time
from pathlib import Path
from typing import Protocol

REPO = Path(__file__).resolve().parent.parent
#: liquidctl from the OpenKraken .deb, after the system packages so they win.
VENDOR = "/usr/lib/openkraken/vendor"

PROFILES = ("silent", "balanced", "performance")
COLUMNS = (
    "epoch",
    "profile",
    "phase",
    "cpu_c",
    "liquid_c",
    "pump_rpm",
    "fan_rpm",
    "pump_pwm",
    "fan_pwm",
)
SETTLE_MIN_S = 60
SETTLE_MAX_S = 420
SETTLE_MARGIN_C = 0.7
ABORT_CPU_C = 100.0
ABORT_LIQUID_C = 55.0
BURST_S = 90
TAIL_S = 60


class _Cooler(Protocol):
    def connect(self) -> bool: ...
    def disconnect(self) -> None: ...
    def set_speed_profile(self, channel: str, points: list[tuple[float, int]]) -> bool: ...


def log(msg: str) -> None:
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


# ----------------------------------------------------------------- sensors
def _hwmon(prefix: str) -> Path:
    for path in sorted(Path("/sys/class/hwmon").iterdir()):
        if (path / "name").read_text().strip().startswith(prefix):
            return path
    msg = f"no hwmon sensor named {prefix}*"
    raise SystemExit(msg)


def _read_int(path: Path) -> int:
    try:
        return int(path.read_text())
    except (OSError, ValueError):
        return -1


def sample() -> dict[str, float]:
    core, kraken = _hwmon("coretemp"), _hwmon("kraken")
    return {
        "cpu_c": _read_int(core / "temp1_input") / 1000,
        "liquid_c": _read_int(kraken / "temp1_input") / 1000,
        "pump_rpm": _read_int(kraken / "fan1_input"),
        "fan_rpm": _read_int(kraken / "fan2_input"),
        "pump_pwm": _read_int(kraken / "pwm1"),
        "fan_pwm": _read_int(kraken / "pwm2"),
    }


def _record(out: Path, profile: str, phase: str) -> dict[str, float]:
    path = out / "samples.csv"
    new = not path.exists()
    row = sample()
    with path.open("a", newline="") as fh:
        writer = csv.DictWriter(fh, COLUMNS)
        if new:
            writer.writeheader()
        writer.writerow({"epoch": round(time.time(), 1), "profile": profile, "phase": phase, **row})
    return row


# ---------------------------------------------------------------- commands
def apply(profile: str) -> None:
    sys.path.insert(0, str(REPO))
    sys.path.append(VENDOR)
    curves = importlib.import_module("openkraken.backend.curves")
    device = importlib.import_module("openkraken.backend.device")
    cooler: _Cooler = device.KrakenDevice()
    if not cooler.connect():
        msg = "cooler not found (is OpenKraken still running?)"
        raise SystemExit(msg)
    try:
        for channel in ("pump", "fan"):
            points = [(float(t), int(d)) for t, d in curves.PROFILES[profile][channel]]
            if not cooler.set_speed_profile(channel, points):
                msg = f"could not apply {profile} {channel}"
                raise SystemExit(msg)
    finally:
        cooler.disconnect()


def settle(out: Path, profile: str, baseline: float) -> None:
    start = time.monotonic()
    while time.monotonic() - start < SETTLE_MAX_S:
        row = _record(out, profile, "settle")
        settled = row["liquid_c"] <= baseline + SETTLE_MARGIN_C
        if time.monotonic() - start > SETTLE_MIN_S and settled:
            return
        time.sleep(1)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError as exc:
        return exc.errno == errno.EPERM
    return True


def watch(out: Path, profile: str, pid: int) -> None:
    while _alive(pid):
        row = _record(out, profile, "load")
        if row["cpu_c"] >= ABORT_CPU_C or row["liquid_c"] >= ABORT_LIQUID_C:
            log(f"{profile}: safety stop (CPU {row['cpu_c']} C, liquid {row['liquid_c']} C)")
            os.kill(pid, signal.SIGTERM)
        time.sleep(1)


# ----------------------------------------------------------------- summary
def _power_series(path: Path) -> tuple[list[float], list[float]]:
    times: list[float] = []
    watts: list[float] = []
    if not path.exists():
        return times, watts
    for line in path.read_text().splitlines():
        fields = line.split()
        try:
            stamp, watt = float(fields[0]), float(fields[-1])
        except (ValueError, IndexError):
            continue
        times.append(stamp)
        watts.append(watt)
    return times, watts


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else float("nan")


def _watts_at(series: tuple[list[float], list[float]], epochs: list[float]) -> list[float]:
    times, watts = series
    if not times:
        return []
    return [watts[min(bisect.bisect_left(times, e), len(times) - 1)] for e in epochs]


def _profile_line(name: str, load: list[dict[str, str]], power: list[float]) -> str:
    def col(key: str, rows: list[dict[str, str]]) -> list[float]:
        return [float(r[key]) for r in rows]

    tail = load[-TAIL_S:]
    liquid = col("liquid_c", load)
    stopped = max(col("cpu_c", load)) >= ABORT_CPU_C
    return (
        f"{name:<12} {len(load):>4} s{' STOPPED' if stopped else '':<8}"
        f" CPU burst max {max(col('cpu_c', load[:BURST_S])):>5.1f}"
        f"  CPU last min {_mean(col('cpu_c', tail)):>5.1f}"
        f"  liquid {liquid[0]:.1f}->{liquid[-1]:.1f}"
        f"  pump {_mean(col('pump_rpm', tail)):>5.0f} rpm"
        f"  fan {_mean(col('fan_rpm', tail)):>5.0f} rpm"
        f"  power {_mean(power[:TAIL_S]):>4.0f}/{_mean(power[-TAIL_S:]):>4.0f} W"
    )


def summary(out: Path) -> None:
    with (out / "samples.csv").open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    series = _power_series(out / "turbostat.txt")
    for name in PROFILES:
        load = [r for r in rows if r["profile"] == name and r["phase"] == "load"]
        if not load:
            log(f"{name:<12} no load data")
            continue
        power = _watts_at(series, [float(r["epoch"]) for r in load])
        log(_profile_line(name, load, power))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Cooling load test helper.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("apply").add_argument("profile", choices=PROFILES)
    sub.add_parser("liquid")
    for name, last, kind in (("settle", "baseline", float), ("watch", "pid", int)):
        cmd = sub.add_parser(name)
        cmd.add_argument("out", type=Path)
        cmd.add_argument("profile", choices=PROFILES)
        cmd.add_argument(last, type=kind)
    sub.add_parser("summary").add_argument("out", type=Path)
    return parser


def main() -> None:
    args = _parser().parse_args()
    if args.command == "apply":
        apply(args.profile)
    elif args.command == "liquid":
        log(f"{sample()['liquid_c']:.1f}")
    elif args.command == "settle":
        settle(args.out, args.profile, args.baseline)
    elif args.command == "watch":
        watch(args.out, args.profile, args.pid)
    else:
        summary(args.out)


if __name__ == "__main__":
    main()
