#!/usr/bin/env bash
# Upgrade openkraken from its signed APT repository only.
#
# Installed as /usr/lib/openkraken/apt-update and run as root by the in-app
# updater through pkexec. It refreshes just the OpenKraken source, so apt checks
# the repository signature and the user's pins, then upgrades only this package.
# Exit 3 means the APT source is not set up (README, "Get OpenKraken").
set -euo pipefail

readonly LIST=/etc/apt/sources.list.d/openkraken.list
if [[ ! -f "${LIST}" ]]; then
  echo "The OpenKraken APT repository is not set up (${LIST})." >&2
  exit 3
fi

apt-get update \
  -o Dir::Etc::sourcelist="${LIST}" \
  -o Dir::Etc::sourceparts=- \
  -o APT::Get::List-Cleanup=0
apt-get install -y --only-upgrade openkraken
