#!/usr/bin/env bash
set -euo pipefail
export PATH="$PATH:/opt/homebrew/bin"

XCODE=/Applications/Xcode.app/Contents/Developer
FREEFLOW_URL=https://github.com/ChaoticQubit/freeflow.git
FREEFLOW_DIR="$HOME/Tools/installed/freeflow"
FREEFLOW_DATA="$HOME/Library/Application Support/FreeFlow"

failed=""

prepare_xcode() {
  [ -d /Applications/Xcode.app ] || return 1
  if [ "$(xcode-select -p)" = "$XCODE" ] && xcodebuild -license check >/dev/null 2>&1; then
    return 0
  fi
  echo "Setting up Xcode. Enter your Mac password if asked."
  sudo xcode-select -s "$XCODE" || return 1
  sudo xcodebuild -license accept || return 1
  sudo xcodebuild -runFirstLaunch
}

install_freeflow() {
  if [ ! -d "$FREEFLOW_DIR/.git" ]; then
    mkdir -p "$(dirname "$FREEFLOW_DIR")" || return 1
    git clone "$FREEFLOW_URL" "$FREEFLOW_DIR" || return 1
  fi
  mkdir -p "$FREEFLOW_DATA" || return 1
  ln -sfn "$FREEFLOW_DIR/scripts/update.command" "$FREEFLOW_DATA/local-update.command" || return 1
  "$FREEFLOW_DIR/scripts/update.command" || return 1
  [ -d /Applications/FreeFlow.app ]
}

freeflow_is_current() {
  [ -d /Applications/FreeFlow.app ] && [ -d "$FREEFLOW_DIR/.git" ] &&
    git -C "$FREEFLOW_DIR" fetch --quiet origin &&
    [ "$(git -C "$FREEFLOW_DIR" rev-parse HEAD)" = "$(git -C "$FREEFLOW_DIR" rev-parse '@{upstream}')" ]
}

install_app_store_apps() {
  local id name
  while read -r id name; do
    if [ -d "/Applications/$name.app" ]; then
      echo "Already installed: $name"
      continue
    fi
    echo "Installing $name"
    mas install "$id" </dev/tty || mas get "$id" </dev/tty || failed="$failed  $name"$'\n'
  done <<'APPS'
442160987 Flycut
462054704 Microsoft Word
462058435 Microsoft Excel
462062816 Microsoft PowerPoint
985367838 Microsoft Outlook
899247664 TestFlight
640199958 Developer
424389933 Final Cut Pro
497799835 Xcode
APPS
  echo "Updating App Store apps"
  mas upgrade </dev/tty || failed="$failed  App Store updates"$'\n'
}

arrange_dock() {
  local app tiles=()
  while read -r app; do
    if [ ! -d "$app" ]; then
      echo "Not added to the Dock, not installed: $app"
      continue
    fi
    tiles+=("<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$app</string><key>_CFURLStringType</key><integer>0</integer></dict></dict></dict>")
  done <<DOCK
/System/Applications/Apps.app
$HOME/Applications/Chrome Apps.localized/YouTube Music.app
/Applications/Microsoft Outlook.app
/Applications/Claude.app
/Applications/ChatGPT.app
/Applications/Brave Browser.app
/Applications/Discord.app
/Applications/Final Cut Pro.app
/Applications/OBS.app
/Applications/Postman.app
/Applications/WezTerm.app
/Applications/iTerm.app
/Applications/Antigravity IDE.app
/Applications/Visual Studio Code.app
/Applications/Linear.app
$HOME/Applications/Brave Browser Apps.localized/Microsoft Azure portal (PWA).app
/Applications/Obsidian.app
$HOME/Applications/Brave Browser Apps.localized/NotebookLM.app
DOCK
  if [ "${#tiles[@]}" -eq 0 ]; then
    return 0
  fi
  defaults write com.apple.dock persistent-apps -array "${tiles[@]}"
  killall Dock
}

if ! command -v mas >/dev/null; then
  echo "error: mas is not installed; run rebuild.sh first" >&2
  exit 1
fi

install_app_store_apps
if freeflow_is_current; then
  echo "Already up to date: FreeFlow"
elif prepare_xcode; then
  echo "Building FreeFlow from your fork"
  install_freeflow || failed="$failed  FreeFlow"$'\n'
else
  failed="$failed  FreeFlow (needs Xcode)"$'\n'
fi
arrange_dock

cat <<'MANUAL'

Install by hand (no Homebrew or App Store package):
  CrazyAgent          https://github.com/ChaoticQubit/CrazyAgent/releases
  CodeBurn menu bar   run: codeburn menubar
  ScholarScope, DataVeritas   build from your own repositories
  Claude Science, INDEX 0, Disco   download from their websites
  YouTube Music, NotebookLM, Azure portal   install as browser apps
MANUAL

if [ -n "$failed" ]; then
  printf '\nFailed. Check your App Store sign-in, then run this script again:\n%s' "$failed" >&2
  exit 1
fi
