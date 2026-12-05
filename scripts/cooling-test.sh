#!/usr/bin/env bash
#
# cooling-test.sh - load-test the Silent, Balanced and Performance curves.
#
# Usage: scripts/cooling-test.sh OUT_DIR [LOAD_SECONDS]
#   e.g. scripts/cooling-test.sh docs/cooling-tests/2026-12-06-run3
#
# For each profile: write its curves to the cooler, idle until the liquid is
# back near its starting temperature, then run an all-core stress-ng load while
# logging the sensors every second.  turbostat logs CPU package power alongside
# (asks for sudo once).  Restores Balanced at the end and prints a summary.
# Quit OpenKraken first: the test needs the cooler to itself.
# See docs/COOLING_TUNING.md for the method and earlier results.
set -euo pipefail

readonly PROFILES=(silent balanced performance)
readonly TURBOSTAT_FIELDS="Time_Of_Day_Seconds,Busy%,Bzy_MHz,PkgTmp,PkgWatt"
HELPER="$(dirname -- "${BASH_SOURCE[0]}")/cooling_test.py"
readonly HELPER
TURBOSTAT_PID=""

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

cleanup() {
  python3 "$HELPER" apply balanced || printf 'warning: could not restore balanced\n' >&2
  if [[ -n "$TURBOSTAT_PID" ]]; then
    sudo kill "$TURBOSTAT_PID" 2>/dev/null || true
  fi
}

start_turbostat() {
  local out="$1"
  if ! command -v turbostat >/dev/null 2>&1; then
    printf 'turbostat not found: no power column\n'
    return 0
  fi
  sudo -v
  sudo turbostat --quiet --Summary --interval 1 --show "$TURBOSTAT_FIELDS" \
    --out "$out/turbostat.txt" &
  TURBOSTAT_PID=$!
}

test_profile() {
  local out="$1" profile="$2" baseline="$3" seconds="$4" load_pid
  python3 "$HELPER" apply "$profile"
  printf '%s: settling\n' "$profile"
  python3 "$HELPER" settle "$out" "$profile" "$baseline"
  printf '%s: load %ss\n' "$profile" "$seconds"
  stress-ng --cpu 0 --cpu-method matrixprod --timeout "${seconds}s" --quiet &
  load_pid=$!
  python3 "$HELPER" watch "$out" "$profile" "$load_pid"
  wait "$load_pid" || true
}

main() {
  local out="${1:-}" seconds="${2:-300}" baseline profile
  [[ -n "$out" ]] || die "usage: $0 OUT_DIR [LOAD_SECONDS]"
  command -v stress-ng >/dev/null 2>&1 || die "stress-ng not found (sudo apt install stress-ng)"
  [[ ! -e "$out/samples.csv" ]] || die "$out already has a run; pick a new folder"
  mkdir -p "$out"
  trap cleanup EXIT
  start_turbostat "$out"
  baseline="$(python3 "$HELPER" liquid)"
  printf 'baseline liquid %s C\n' "$baseline"
  for profile in "${PROFILES[@]}"; do
    test_profile "$out" "$profile" "$baseline" "$seconds"
  done
  python3 "$HELPER" summary "$out"
}

main "$@"
