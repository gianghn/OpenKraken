#!/usr/bin/env bash
#
# release.sh — cut an OpenKraken release (gianghn fork).
#
# Usage:
#   packaging/release.sh patch|minor|major     # bump from the current version
#   packaging/release.sh X.Y.Z                  # set an explicit version
#   packaging/release.sh --print                # just print the current version
#   packaging/release.sh --apt-only X.Y.Z       # only step 6, for a release that already exists
#
# Steps it performs:
#   1. compute the new version and write it to pyproject.toml + openkraken/__init__.py
#   2. commit "Release vX.Y.Z" and create an annotated tag vX.Y.Z
#   3. push the branch and the tag
#   4. build the .deb (packaging/build-deb.sh) and, when makepkg is available,
#      the Arch package (packaging/arch/build-pkg.sh)
#   5. create a GitHub release for the tag with both packages attached (needs `gh`)
#   6. rebuild the signed APT repo from every release .deb and push it to gh-pages
#
# --apt-only X.Y.Z skips the preflight and steps 1-5 and runs only step 6 for
# an existing release: the fix for a release cut on a machine without the APT
# signing keyring, or for an APT publish that failed.
#
# The GitHub Actions workflow (.github/workflows/release.yml) ALSO builds and
# attaches a .deb on any pushed tag, so step 5 is belt-and-braces for local runs
# and a no-op-safe if a release already exists. CI does NOT build the Arch
# package (no makepkg on the runner), so that asset only appears on releases cut
# from a machine that has it. The in-app updater upgrades .deb installs from the
# APT repo (step 6), so step 6 is what makes a release reach users.
set -euo pipefail

SELF="$(readlink -f -- "${BASH_SOURCE[0]}")"
SCRIPT_DIR="${SELF%/*}"
ROOT="${SCRIPT_DIR%/*}"
INIT_PY="${ROOT}/openkraken/__init__.py"
PYPROJECT="${ROOT}/pyproject.toml"
PKGBUILD_FILE="${ROOT}/packaging/arch/PKGBUILD"
# The APT signing key lives ONLY on the release machine (backup in
# ~/.local/bin/.openkraken-bak/apt-signing/). CI's apt-repo.yml is an optional
# mirror that stays dormant unless an APT_GPG_PRIVATE_KEY repo secret is set.
APT_GNUPGHOME="${HOME}/.config/openkraken-apt/gnupg"
APT_TMP=""

err() {
  printf '\033[1;31merror:\033[0m %s\n' "$*" >&2
  exit 1
}
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }
info() { printf '\033[1;35m==>\033[0m %s\n' "$*"; }

# Print what step 6 is missing, or nothing when it can run.
apt_missing() {
  [[ -d "${APT_GNUPGHOME}" ]] || echo "the signing keyring (${APT_GNUPGHOME})"
  local tool
  for tool in gh dpkg-scanpackages apt-ftparchive; do
    command -v "${tool}" >/dev/null 2>&1 || echo "${tool}"
  done
}

# --- 6. APT repository (GitHub Pages) -----------------------------------------
# Rebuild the flat, GPG-signed APT repo from ALL release .debs and force-push it
# to gh-pages. Call only when apt_missing printed nothing.
publish_apt() {
  local new="$1" tag stamp
  info "publishing the APT repository to gh-pages"
  APT_TMP="$(mktemp -d)"
  trap 'rm -rf "${APT_TMP:?}"' EXIT
  mkdir -p "${APT_TMP}/debs"
  for tag in $(gh release list --limit 100 --json tagName -q '.[].tagName'); do
    gh release download "${tag}" --pattern '*.deb' --dir "${APT_TMP}/debs" \
      --skip-existing 2>/dev/null || true
  done
  GNUPGHOME="${APT_GNUPGHOME}" \
    PAGES_URL="https://gianghn.github.io/OpenKraken" \
    "${SCRIPT_DIR}/apt/build-repo.sh" "${APT_TMP}/debs" "${APT_TMP}/public"
  touch "${APT_TMP}/public/.nojekyll"
  stamp="$(date -u +%FT%TZ)"
  (
    cd "${APT_TMP}/public" || exit 1
    git init -q
    git checkout -q -b gh-pages
    git add -A
    git -c user.name="gianghn" \
      -c user.email="gianghn@users.noreply.github.com" \
      commit -qm "APT repo: v${new} (${stamp})"
    git push -f "https://github.com/gianghn/OpenKraken" gh-pages
  )
  info "APT repository published (gianghn.github.io/OpenKraken)"
}

apt_only() {
  local new="$1" missing
  case "${new}" in
    [0-9]*.[0-9]*.[0-9]*) ;;
    *) err "invalid version: ${new}" ;;
  esac
  command -v gh >/dev/null 2>&1 || err "gh not found; --apt-only needs it to list and download the releases"
  gh release view "v${new}" >/dev/null 2>&1 || err "no GitHub release v${new} to publish the APT repo for"
  missing="$(apt_missing)"
  [[ -z "${missing}" ]] || err "APT publish needs: ${missing//$'\n'/, }"
  publish_apt "${new}"
  info "Done: APT repository republished for v${new}."
}

# Print the version a bump argument (patch|minor|major|X.Y.Z) leads to.
next_version() {
  local bump="$1" cur="$2" ma mi pa
  case "${bump}" in
    major | minor | patch)
      IFS=. read -r ma mi pa <<<"${cur}"
      case "${bump}" in
        major) echo "$((ma + 1)).0.0" ;;
        minor) echo "${ma}.$((mi + 1)).0" ;;
        *) echo "${ma}.${mi}.$((pa + 1))" ;;
      esac
      ;;
    [0-9]*.[0-9]*.[0-9]*) echo "${bump}" ;;
    *) err "invalid version/bump: ${bump}" ;;
  esac
}

preflight() {
  local new="$1" dirty
  dirty="$(git -C "${ROOT}" status --porcelain)"
  [[ -z "${dirty}" ]] || err "working tree is dirty; commit or stash first"
  if git -C "${ROOT}" rev-parse "v${new}" >/dev/null 2>&1; then
    err "tag v${new} already exists"
  fi
  # Checked BEFORE anything is committed, tagged or pushed: step 4 builds the
  # .deb and steps 5-6 need that file, so a missing dpkg-deb would otherwise
  # leave a pushed tag with no release asset.
  command -v dpkg-deb >/dev/null 2>&1 || err "dpkg-deb not found; the .deb build (step 4) would fail
       after the tag was already pushed. Install it (Arch: pacman -S dpkg),
       or push the tag and let .github/workflows/release.yml build the .deb."
}

bump_commit_tag_push() {
  local new="$1" branch
  # --- 1. write the new version ----------------------------------------------
  sed -i -E "s/^__version__ = \"[0-9.]+\"/__version__ = \"${new}\"/" "${INIT_PY}"
  sed -i -E "0,/^version = \"[0-9.]+\"/s//version = \"${new}\"/" "${PYPROJECT}"
  # The Arch package carries its own pkgver, and the PKGBUILD's prepare() refuses
  # to build when that has drifted from pyproject.toml -- so it must move in the
  # same commit. A new upstream version restarts the package release counter.
  sed -i -E -e "s/^pkgver=.*/pkgver=${new}/" -e "s/^pkgrel=.*/pkgrel=1/" "${PKGBUILD_FILE}"
  info "version bumped in __init__.py + pyproject.toml + packaging/arch/PKGBUILD"

  # --- 2. commit + tag -------------------------------------------------------
  git -C "${ROOT}" add openkraken/__init__.py pyproject.toml packaging/arch/PKGBUILD
  # Re-running for a version whose bump is already committed stages nothing, and
  # `git commit` would then fail; tag the existing commit instead.
  if git -C "${ROOT}" diff --cached --quiet; then
    info "version files already say v${new}; tagging the existing commit"
  else
    git -C "${ROOT}" commit -q -m "Release v${new}"
  fi
  git -C "${ROOT}" tag -a "v${new}" -m "OpenKraken v${new}"
  info "committed and tagged v${new}"

  # --- 3. push ---------------------------------------------------------------
  branch="$(git -C "${ROOT}" rev-parse --abbrev-ref HEAD)"
  git -C "${ROOT}" push origin "${branch}"
  git -C "${ROOT}" push origin "v${new}"
  info "pushed ${branch} and tag v${new}"
}

# --- 4. build the packages; prints one asset path per line ---------------------
build_packages() {
  local new="$1"
  local -a debs pkgs
  info "building the .deb" >&2
  "${SCRIPT_DIR}/build-deb.sh" >&2
  shopt -s nullglob
  debs=("${SCRIPT_DIR}/dist/openkraken_${new}_"*.deb)
  [[ ${#debs[@]} -gt 0 ]] || err "build-deb.sh did not produce openkraken_${new}_*.deb"
  echo "${debs[0]}"

  # The Arch package is optional: makepkg only exists on pacman distros. --force
  # because a local build of this version may already sit in packaging/arch/dist/.
  if command -v makepkg >/dev/null 2>&1; then
    info "building the Arch package" >&2
    "${SCRIPT_DIR}/arch/build-pkg.sh" --force >/dev/null
    pkgs=("${SCRIPT_DIR}/arch/dist/openkraken-${new}-"*.pkg.tar.*)
    [[ ${#pkgs[@]} -gt 0 ]] || err "build-pkg.sh did not produce openkraken-${new}-*.pkg.tar.*"
    echo "${pkgs[0]}"
  else
    warn "makepkg not found — this release will ship no Arch package."
  fi
}

# --- 5. GitHub release ----------------------------------------------------------
github_release() {
  local new="$1"
  shift
  if ! command -v gh >/dev/null 2>&1; then
    info "gh not found — tag pushed; the GitHub Actions workflow will build the release."
    return
  fi
  info "creating GitHub release v${new}"
  if gh release view "v${new}" >/dev/null 2>&1; then
    gh release upload "v${new}" "$@" --clobber
  else
    gh release create "v${new}" "$@" --title "OpenKraken v${new}" --generate-notes
  fi
  info "GitHub release v${new} ready"
}

main() {
  local cur new assets_text missing
  local -a assets
  [[ -f "${INIT_PY}" ]] || err "cannot find ${INIT_PY} (run from the repo)"
  [[ -f "${PKGBUILD_FILE}" ]] || err "cannot find ${PKGBUILD_FILE} (run from the repo)"
  cur="$(grep -oP '^__version__\s*=\s*"\K[0-9]+\.[0-9]+\.[0-9]+' "${INIT_PY}")"

  case "${1:-}" in
    --print)
      echo "${cur}"
      return
      ;;
    --apt-only)
      [[ $# -eq 2 ]] || err "usage: release.sh --apt-only X.Y.Z"
      apt_only "$2"
      return
      ;;
    *) ;;
  esac
  [[ $# -eq 1 ]] || err "usage: release.sh patch|minor|major|X.Y.Z|--print"
  # err inside the substitution prints the message; set -e then stops here.
  new="$(next_version "$1" "${cur}")"
  info "Releasing v${new} (was v${cur})"

  preflight "${new}"
  bump_commit_tag_push "${new}"
  assets_text="$(build_packages "${new}")"
  mapfile -t assets <<<"${assets_text}"
  info "built ${assets[*]}"
  github_release "${new}" "${assets[@]}"

  missing="$(apt_missing)"
  if [[ -z "${missing}" ]]; then
    publish_apt "${new}"
  else
    info "APT publish skipped (missing: ${missing//$'\n'/, })."
  fi
  info "Done: v${new} released."
}

main "$@"
