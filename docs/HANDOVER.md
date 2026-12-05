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
   world-writable (`chmod a+w`); `setup.sh` installs liquidctl from git main.
   (The unsigned self-update was fixed in v0.5.3.)
4. **Lights after a reboot**: the coolers do not store lighting, and spectrum is
   animated by the app, so OpenKraken must autostart (README, "Autostart on
   login"). Lights show the firmware default until login.
5. The NVIDIA GPU dropped off the bus once (Xid 79, 2026-12-05 21:48); OpenKraken
   was idle at the time. Watch for it again.
6. **USB contention can wedge the cooler.** Two processes talking to the Kraken at
   once (the app plus a test script) made it drop off USB; it needed a full power
   off. Quit OpenKraken before running anything else against the cooler.

## v0.5.3: fork updates and the liquid screen

| Area | Change | Where |
|---|---|---|
| Liquid screen | The firmware's liquid mode draws only the number, in a black box, over the last image shown, so old CPU/GPU frames showed around it. The app now shows a black backdrop with a ring (LCD ring colour), "LIQUID" and "°C" first. | `openkraken/backend/lcd_backdrop.py`, `device.set_lcd_liquid_mode`, `tests/test_liquid_backdrop.py` |
| Updates follow the fork | The update check uses `gianghn/OpenKraken`. A .deb install upgrades through `/usr/lib/openkraken/apt-update` (pkexec), which runs apt against the signed repo only, so the signature and pins are checked; the unsigned download-and-install path is gone. Arch installs are report-only. No process gets variable arguments any more. | `openkraken/backend/updater.py`, `packaging/apt-update.sh`, `tests/test_updater.py` |
| APT repo | Our own signed repo at `https://gianghn.github.io/OpenKraken` (gh-pages), key fingerprint `E78A 089A 6C87 183F 9B5E 77FD ABF1 1F09 48E1 C943`. Secret key in `~/.config/openkraken-apt/gnupg`, backup in `~/.local/bin/.openkraken-bak/apt-signing/`. `packaging/release.sh` publishes to it. | `packaging/release.sh`, `packaging/apt/build-repo.sh`, README |
| Machine setup | setup-linux-dev-box installs from our repo and pins `davidboulay.github.io` to -1 (`/etc/apt/preferences.d/openkraken`). | `setup-linux-dev-box/tasks/openkraken.yml` |
