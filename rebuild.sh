#!/usr/bin/env bash
set -euo pipefail
export PATH="$PATH:/nix/var/nix/profiles/default/bin:/opt/homebrew/bin"
export HOMEBREW_NO_AUTO_UPDATE=1
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
STATE="$HOME/.local/state"
LOG="$STATE/rebuild-removed.log"

snapshot() {
  local casks="" formulae="" list
  if command -v brew >/dev/null; then
    casks="$(brew list --cask -1)" || return 1
    formulae="$(brew list --formula -1)" || return 1
  fi
  {
    printf '%s\n' "$casks" | sed -e '/^$/d' -e 's/^/app /'
    printf '%s\n' "$formulae" | sed -e '/^$/d' -e 's/^/formula /'
    for list in npm-globals uv-tools imperative-tools; do
      if [ -f "$STATE/home-manager-managed/$list" ]; then
        sed -e '/^$/d' -e "s/^/$list /" "$STATE/home-manager-managed/$list"
      fi
    done
  } | LC_ALL=C sort -u
}

leftover_data() {
  local pattern
  brew info --json=v2 --cask "$1" 2>/dev/null |
    jq -r '.casks[].artifacts[].zap[]? | (.trash, .delete, .rmdir) // empty | if type == "array" then .[] else . end' |
    LC_ALL=C sort -u |
    while read -r pattern; do
      compgen -G "${pattern/#\~/$HOME}" | sed 's/^/      data left: /' || true
    done || true
}

report_removed() {
  local after removed kind name
  if ! after="$(snapshot)"; then
    echo "warning: could not list Homebrew packages, so removals are unknown" >&2
    return 0
  fi
  removed="$(LC_ALL=C comm -23 <(printf '%s\n' "$1") <(printf '%s\n' "$after"))"
  if [ -z "$removed" ]; then
    printf '\nRemoved by this rebuild: nothing\n'
    return 0
  fi
  mkdir -p "$STATE"
  {
    printf '\nRemoved by this rebuild (%s):\n' "$(date '+%Y-%m-%d %H:%M')"
    while read -r kind name; do
      echo "  $kind $name"
      if [ "$kind" = app ]; then
        leftover_data "$name"
      fi
    done <<<"$removed"
  } | tee -a "$LOG"
  echo "Saved to $LOG"
}

if ! command -v nix >/dev/null; then
  echo "error: Nix is not installed; run $DIR/bootstrap.sh first" >&2
  exit 1
fi
ln -sfn "$DIR" ~/.dotfiles
if [ -x /usr/local/bin/determinate-nixd ]; then
  sudo -H /usr/local/bin/determinate-nixd upgrade || echo "warning: Nix itself was not upgraded" >&2
fi
nix flake update --flake "$DIR"
before="$(snapshot)"
status=0
if DARWIN_REBUILD="$(command -v darwin-rebuild)"; then
  sudo -H "$DARWIN_REBUILD" switch --flake "$DIR#myMac" || status=$?
else
  sudo -H /nix/var/nix/profiles/default/bin/nix run "$DIR#darwin-rebuild" -- switch --flake "$DIR#myMac" || status=$?
fi
report_removed "$before"
if [ "$status" -eq 0 ]; then
  "/etc/profiles/per-user/$(id -un)/bin/nvim" --headless "+Lazy! update" +qa || echo "warning: Neovim plugins were not updated" >&2
else
  echo "error: the rebuild did not finish; fix the first error above, then run this script again" >&2
fi
exit "$status"
