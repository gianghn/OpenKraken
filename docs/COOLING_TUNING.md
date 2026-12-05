# Cooling tuning: Kraken 240 Elite (2023) on a Core Ultra 7 270K Plus

Load tests used to set the built-in Silent / Balanced / Performance curves in
`openkraken/backend/curves.py`. Raw data for each run is in `docs/cooling-tests/`.

## Setup

| | |
|---|---|
| CPU | Intel Core Ultra 7 270K Plus, 24 threads |
| Power limits (BIOS) | PL1 200 W sustained, PL2 250 W bursts |
| Cooler | NZXT Kraken 240 Elite 2023 (`1e71:300c`), 2 radiator fans on the NZXT RGB Controller |
| Room | warm: coolant idles at 30.5-31.5 °C |
| Curves | all driven by coolant temperature, stored in the cooler's firmware |

## Method

Run it with `scripts/cooling-test.sh docs/cooling-tests/<date>-runN` (quit
OpenKraken first; it asks for sudo once, for turbostat). It needs `stress-ng`
and `turbostat`, and prints a summary at the end. To summarise any saved run
again: `python3 scripts/cooling_test.py summary docs/cooling-tests/<run>`.

For each profile, in order Silent, Balanced, Performance:

1. Write the profile's pump and fan curves to the cooler.
2. Idle until the coolant is back within 0.7 °C of the starting coolant
   temperature (at least 1 minute, at most 7).
3. Run `stress-ng --cpu 0 --cpu-method matrixprod` for 5 minutes.
4. Log every second: CPU package temperature (coretemp), coolant temperature,
   pump and fan RPM and duty (nzxt_kraken3 hwmon), and CPU package power and
   clock (`turbostat --Summary`).

The load stops early if the CPU reaches 100 °C or the coolant 55 °C (the
firmware's critical point is 59 °C).

## Run 1 — 2026-12-05, first retuned curves

Curves (coolant °C → duty %):

| Profile | Pump | Fans |
|---|---|---|
| Silent | 60 flat to 38, 80 at 44, 100 at 48 | 25 to 34, 45 at 39, 70 at 43, 100 at 47 |
| Balanced | 65 flat to 36, 85 at 42, 100 at 46 | 25 to 33, 50 at 38, 80 at 42, 100 at 45 |
| Performance | 80 flat to 34, 100 at 40 | 40 at 20, 50 at 32, 70 at 36, 100 at 40 |

Results:

| | Silent | Balanced | Performance |
|---|---|---|---|
| Outcome | stopped at 81 s, CPU hit 100 °C | full 5 min | full 5 min |
| CPU peak during the 250 W burst | 100 °C | 97 °C | 93 °C |
| CPU after power drops to 200 W | n/a | 83-84 °C | 79-80 °C |
| Coolant at the end | 39.1 °C, still rising | 40.0 °C, steady | 38.0 °C, steady |
| Fans at the end | ~950 RPM | ~1250 RPM | ~1550 RPM |
| Pump at the end | 2205 RPM | 2590 RPM | 2860 RPM |
| Package power | 250 W | 250 W for 60-90 s, then 200 W | 250 W for 60-90 s, then 200 W |

### Findings

1. **The burst peak is set by heat transfer into the cold plate, not by the
   radiator.** At 250 W the CPU runs about 60 °C above the coolant. All three
   profiles reached 93-100 °C within the first minute while the coolant was
   still around 36 °C, so the fans could not have helped yet.
2. **The pump is the lever for bursts.** Performance started with the pump at
   2586 RPM and peaked about 7 °C cooler than Silent at 2205 RPM.
3. **The radiator copes with the sustained 200 W.** Coolant levelled off at
   38-40 °C and the CPU at 80-84 °C. Going from Balanced to Performance fans
   gained only 2-3 °C for about 300 RPM more fan speed.
4. **Silent's 60 % pump is too low for this CPU's bursts;** its fan curve was
   not the problem.
5. **The power limits matter more than any curve.** Lowering the burst limit
   (PL2) to about 200 W and the sustained limit (PL1) to about 150 W in the
   BIOS should cut the peaks by more than any pump or fan setting. Not tested
   yet.

### Change made after run 1

Raise the pump in every profile and keep the fan curves:

| Profile | Pump | Fans |
|---|---|---|
| Silent | 70 flat to 40, 100 at 46 | unchanged |
| Balanced | 80 flat to 36, 100 at 42 | unchanged |
| Performance | 100 at every temperature | unchanged |

## Run 2 — 2026-12-05, faster pump

Curves as in "Change made after run 1". The coolant started about 1 °C cooler
than in run 1 (29.6 °C at idle).

| | Silent | Balanced | Performance |
|---|---|---|---|
| Outcome | full 5 min | full 5 min | full 5 min |
| CPU peak during the 250 W burst | 97 °C (run 1: 100, stopped) | 96 °C (run 1: 97) | 91 °C (run 1: 93) |
| CPU after power drops to 200 W | 84 °C | 82-83 °C (run 1: 83-84) | 80 °C (run 1: 79-80) |
| Coolant at the end | 41.0 °C | 40.0 °C (run 1: 40.0) | 38.0 °C (run 1: 38.0) |
| Fans at the end | ~1150 RPM | ~1260 RPM | ~1490 RPM |
| Pump at the end | 2510 RPM (run 1: 2205) | 2840 RPM (run 1: 2590) | 2980 RPM (run 1: 2860) |

### Findings

1. **The faster pump fixed Silent.** It now completes the full load, peaking at
   97 °C instead of hitting the 100 °C safety stop.
2. **Balanced and Performance gained only 1-2 °C.** The pump is close to the
   point where more flow stops helping; the remaining burst peaks of 91-97 °C
   come from the 250 W burst itself.
3. **Next step is the BIOS power limits, not the curves.** Lower PL2 (bursts)
   from 250 W to about 200 W and PL1 (sustained) from 200 W to about 150 W,
   then rerun to measure the change.
