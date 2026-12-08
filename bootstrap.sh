#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
NIX=/nix/var/nix/profiles/default/bin/nix

fail() {
  printf 'error: %s\n' "$1" >&2
  exit 1
}

[ "$(uname -sm)" = "Darwin arm64" ] || fail "this setup needs an Apple silicon Mac"
[ "$(id -un)" = chaoticqubit ] || fail "this setup needs the macOS account to be named chaoticqubit"

if ! xcode-select -p >/dev/null 2>&1; then
  echo "Installing Apple Command Line Tools. Click Install in the window that opens."
  xcode-select --install || true
  for _ in $(seq 1 360); do
    if xcode-select -p >/dev/null 2>&1; then
      break
    fi
    sleep 10
  done
  xcode-select -p >/dev/null 2>&1 || fail "Command Line Tools did not install within an hour; run this script again"
fi

if [ ! -x "$NIX" ]; then
  echo "Installing Determinate Nix. Enter your Mac password when asked."
  installer="$(mktemp)"
  trap 'rm -f "$installer"' EXIT
  curl --proto '=https' --tlsv1.2 -fsSL https://install.determinate.systems/nix -o "$installer"
  sh "$installer" install --no-confirm
fi
[ -x "$NIX" ] || fail "the Nix installer finished but $NIX is missing"

"$NIX" --version
printf '\nReady. Next:\n  1. %q\n  2. Sign in to the App Store, then run %q\n' "$DIR/rebuild.sh" "$DIR/apps.sh"
