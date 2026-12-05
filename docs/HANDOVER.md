# Handover: v0.5.2 (gianghn fork)

Work done on 2026-12-05/06 on a Kraken 240 Elite 2023 (`1e71:300c`) with an NZXT
RGB Controller (`1e71:2012`) and a Core Ultra 7 270K Plus, Ubuntu with Python 3.14.

## What changed

| Area | Change | Where |
|---|---|---|
| Fan lighting | 2023 Kraken setups drive the fan LEDs through the separate NZXT RGB Controller; OpenKraken now finds it and sends the "fans" channel there (8 LEDs per F140 fan). The 2023 Elite pump itself has no LEDs. | `openkraken/backend/device.py` (`_attach_rgb_controller`, `_rgb_controller_reports`), `tests/test_rgb_controller.py` |
| LCD uploads | The 2023 Elite reports a binary serial number that pyusb returns with trailing NULs and hidapi without, so liquidctl never opened the LCD's bulk interface and every image, GIF or sensor-screen upload failed with "Cannot find bulk out device". OpenKraken now pairs it with the NULs stripped. | `device.py` (`_pair_bulk_interface`), `tests/test_bulk_pairing.py` |
| Ubuntu package | The .deb vendored compiled Pillow and hidapi built for the CI's Python 3.12, which crash on import on Python 3.14. Only liquidctl (pure Python) is vendored now; its dependencies come from Ubuntu (`python3-hid`, `python3-usb`, `python3-smbus`, `python3-docopt`, `python3-colorlog`, `python3-crcmod`). The build refuses to ship any `.so` in `vendor/`. | `packaging/build-deb.sh` |
| Cooling curves | Silent / Balanced / Performance retuned from load tests for a warm room (liquid idles ~30 °C): fans flat to ~33 °C, pump held high (70 / 80 / 100 %). | `openkraken/backend/curves.py`, `tests/test_profiles.py`, `docs/COOLING_TUNING.md` |
| Lint cleanup | `device.py`: suppressions removed, long methods split into helpers, `Any` replaced by real types, `set_screen` error handling unchanged in behaviour and now covered by tests. | `device.py`, `tests/test_set_screen_errors.py` |

## Tuning script

`scripts/cooling-test.sh OUT_DIR [LOAD_SECONDS]` load-tests the three profiles:

1. writes each profile's curves to the cooler,
2. idles until the liquid is back within 0.7 °C of where it started (1-7 min),
3. runs `stress-ng --cpu 0 --cpu-method matrixprod` for 5 minutes,
4. logs every second to `OUT_DIR/samples.csv` (CPU and liquid temperature, pump
   and fan RPM and duty) and `OUT_DIR/turbostat.txt` (package power and clock),
5. restores Balanced and prints a one-line summary per profile.

Quit OpenKraken first (the test needs the cooler to itself). It needs
`stress-ng` and `turbostat` and asks for sudo once. The load stops early if the
CPU reaches 100 °C or the liquid 55 °C. `scripts/cooling_test.py` holds the
parts that talk to the cooler and sensors; `cooling_test.py summary DIR`
re-summarises any saved run. Results and raw data: `docs/COOLING_TUNING.md`,
`docs/cooling-tests/`.

## Results so far

- Burst peaks (250 W) reach 91-97 °C whatever the curve: at that power the CPU
  runs ~60 °C above the liquid. The faster pump took Silent from a 100 °C
  safety stop to a full run; Balanced and Performance gained 1-2 °C.
- Under the sustained 200 W the liquid levels at 38-41 °C and the CPU at 80-84 °C.

## Open items

1. **BIOS power limits** (biggest remaining lever): PL1 is 200 W and PL2 250 W.
   Try PL2 ≈ 200 W and PL1 ≈ 150 W, then run `scripts/cooling-test.sh` again and
   add the run to `docs/COOLING_TUNING.md`.
2. **Private liquidctl API (17 SLF001 findings in `device.py`)**: the LCD ring
   streaming and switch guard call liquidctl internals that have no public
   equivalent. Choose: a clean-room implementation, dropping those features for
   the public `set_screen`, or asking liquidctl upstream for a public API.
3. **Security review items not yet fixed**: udev rule makes the hwmon pwm files
   world-writable (`chmod a+w`); the self-updater installs the downloaded .deb
   without a signature check (and from `/tmp`); `setup.sh` installs liquidctl
   from git main.
4. **Lights after a reboot**: the coolers do not store lighting, and spectrum is
   animated by the app, so OpenKraken must autostart (README, "Autostart on
   login"). Lights show the firmware default until login.
5. **Fork vs upstream updates**: the in-app update check and the APT source in
   `/etc/apt/sources.list.d/openkraken.list` both still point at
   `davidboulay/OpenKraken`. A newer upstream release would replace this fork on
   `apt upgrade`; `sudo apt-mark hold openkraken` prevents that.
6. The NVIDIA GPU dropped off the bus once (Xid 79, 2026-12-05 21:48); OpenKraken
   was idle at the time. Watch for it again.
