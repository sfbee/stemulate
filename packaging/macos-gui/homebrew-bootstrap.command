#!/bin/bash
# Only launched when native Homebrew is missing. Terminal owns password input.
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd -P)"
TEMP=""
finish() {
  code=$?
  trap - EXIT INT TERM
  set +e
  [[ -z "$TEMP" ]] || rm -f "$TEMP"
  printf '%s\n' "$code" > "$HERE/brew-result.tmp"
  mv -f "$HERE/brew-result.tmp" "$HERE/brew-result"
  echo
  if [[ "$code" == 0 ]]; then
    echo "Homebrew ready. Return to Stemulate Setup; installation will continue."
  else
    echo "Homebrew setup did not complete. Return to Stemulate Setup for details."
  fi
  if [[ -t 0 ]]; then read -r -p "Press Return to close this Terminal window..." _ || true; fi
  exit "$code"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
exec > >(/usr/bin/tee -a "$HERE/brew.log") 2>&1
if [[ -x /opt/homebrew/bin/brew ]]; then exit 0; fi
[[ "$(uname -s)" == Darwin && "$(/usr/sbin/sysctl -n hw.optional.arm64)" == 1 ]] || { echo "Apple Silicon macOS required."; exit 1; }
[[ "$(id -u)" != 0 ]] || { echo "Do not run as root."; exit 1; }
echo "Installing official Homebrew. Enter your macOS password only at Terminal's sudo prompt."
TEMP="$(/usr/bin/mktemp -t stemulate-homebrew)"
/usr/bin/curl -fL --retry 3 --proto '=https' https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh -o "$TEMP"
/usr/bin/arch -arm64 /bin/bash "$TEMP"
[[ -x /opt/homebrew/bin/brew ]]
