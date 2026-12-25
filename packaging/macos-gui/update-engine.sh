#!/bin/bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd -P)"
ROOT="$HOME/Library/Application Support/Stemulate"
if [[ ! -f "$ROOT/current-release" ]]; then ROOT="$HOME/Library/Application Support/StemScribe"; fi
APP="$HOME/Applications/Stemulate.app"
LOG_DIR="$HOME/Library/Logs/Stemulate"
WHEEL=stemulate-0.1.11-py3-none-any.whl
EXPECTED="@CURRENT_SHA256@"
OLD_WHEEL=stemulate-0.1.10-py3-none-any.whl
OLD_EXPECTED="@PREVIOUS_SHA256@"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/update-$(date +%Y%m%d-%H%M%S)-$$.log"
exec > >(/usr/bin/tee -a "$LOG") 2>&1
LOCK=""
APP_STAGE=""
SWAPPED=0
SUCCESS=0
PACKAGE_CHANGED=0
finish() {
  status=$?
  trap - EXIT INT TERM
  set +e
  if [[ "$SUCCESS" == 0 && "$SWAPPED" == 1 ]]; then
    rm -rf "$APP"
    if [[ -d "$APP_STAGE/previous.app" ]]; then mv "$APP_STAGE/previous.app" "$APP"; fi
  fi
  if [[ "$SUCCESS" == 0 && "$PACKAGE_CHANGED" == 1 ]]; then
    if "$PYTHON" -m pip install --no-index --no-deps --force-reinstall "$HERE/$OLD_WHEEL"; then
      echo "Restored previous Stemulate package."
    else
      echo "Package rollback failed. Run the full installer to repair."
    fi
  fi
  [[ -z "$APP_STAGE" ]] || rm -rf "$APP_STAGE"
  [[ -z "$LOCK" ]] || rmdir "$LOCK" 2>/dev/null
  if [[ "$status" != 0 ]]; then echo "Update not completed. Existing projects are preserved. See $LOG"; fi
  if [[ -t 0 ]]; then read -r -p "Press Return to close... " _ || true; fi
  exit "$status"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
[[ "$(/usr/bin/uname -s)" == Darwin ]] || { echo "This updater requires macOS."; exit 1; }
[[ -f "$ROOT/current-release" ]] || { echo "No prior installation found. Use the full Stemulate installer."; exit 1; }
if /usr/bin/pgrep -f 'python[^ ]* ([^ ]+ )*-m (stemulate|stemscribe)\.(gui|job_worker|pitch_worker)' >/dev/null 2>&1; then
  echo "Quit StemScribe and Stemulate and wait for any active job before updating."; exit 1
fi
if mkdir "$ROOT/.install-lock" 2>/dev/null; then LOCK="$ROOT/.install-lock"; else
  echo "Another install/update is running or left a lock."; exit 1
fi
IFS= read -r RELEASE < "$ROOT/current-release"
[[ "$RELEASE" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[A-Za-z0-9]+$ ]] || { echo "Unexpected legacy release path."; exit 1; }
PYTHON="$ROOT/releases/$RELEASE/venv/bin/python"
[[ -x "$PYTHON" ]] || { echo "Legacy Python environment not found; use the full installer."; exit 1; }
cd "$HERE"
[[ -f "$WHEEL" && -f "$OLD_WHEEL" ]] || { echo "Missing bundled wheel."; exit 1; }
[[ "$(/usr/bin/shasum -a 256 "$WHEEL" | /usr/bin/awk '{print $1}')" == "$EXPECTED" ]] || { echo "Installer payload checksum failed."; exit 1; }
[[ "$(/usr/bin/shasum -a 256 "$OLD_WHEEL" | /usr/bin/awk '{print $1}')" == "$OLD_EXPECTED" ]] || { echo "Rollback payload checksum failed."; exit 1; }
if [[ -e "$APP" || -L "$APP" ]]; then
  [[ ! -L "$APP" ]] || { echo "A different shortcut occupies $APP."; exit 1; }
  [[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist" 2>/dev/null || true)" == org.stemulate.local ]] || { echo "A different app occupies $APP."; exit 1; }
fi
 "$PYTHON" -c 'from importlib.metadata import version; assert version("stemulate")=="0.1.10", "Update requires Stemulate 0.1.10; use the full installer otherwise."'
mkdir -p "$HOME/Applications"
APP_STAGE="$(/usr/bin/mktemp -d "$HOME/Applications/.stemulate-update.XXXXXXXX")"
STAGED="$APP_STAGE/Stemulate.app"
mkdir -p "$STAGED/Contents/MacOS" "$STAGED/Contents/Resources"
cp "$HERE/setup.icns" "$STAGED/Contents/Resources/Stemulate.icns"
cp "$HERE/recovery.sh" "$STAGED/Contents/Resources/recovery.sh"
cat > "$STAGED/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>Stemulate</string>
  <key>CFBundleIdentifier</key><string>org.stemulate.local</string>
  <key>CFBundleName</key><string>Stemulate</string>
  <key>CFBundleDisplayName</key><string>Stemulate</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.11</string>
  <key>CFBundleVersion</key><string>12</string>
  <key>CFBundleIconFile</key><string>Stemulate.icns</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
cat > "$STAGED/Contents/MacOS/Stemulate" <<'LAUNCHER'
#!/bin/bash
set -euo pipefail
ROOT="$HOME/Library/Application Support/Stemulate"
if [[ ! -f "$ROOT/current-release" ]]; then
  ROOT="$HOME/Library/Application Support/StemScribe"
fi
LOG="$HOME/Library/Logs/Stemulate/app.log"
mkdir -p "$(dirname "$LOG")"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin"
RES="$(cd "$(dirname "$0")/../Resources" && pwd -P)"
source "$RES/recovery.sh"
export PYTORCH_ENABLE_MPS_FALLBACK="${PYTORCH_ENABLE_MPS_FALLBACK:-1}"
export PYTHONFAULTHANDLER=1
export PYTHONUNBUFFERED=1
if [[ -f "$ROOT/current-release" ]]; then
  IFS= read -r RELEASE < "$ROOT/current-release"
  PYTHON="$ROOT/releases/$RELEASE/venv/bin/python"
  if [[ "$RELEASE" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[A-Za-z0-9]+$ && -x "$PYTHON" ]]; then
    configure_runtime_environment "$ROOT" "$ROOT/releases/$RELEASE"
    printf '\n--- %s ---\n' "$(date)" >> "$LOG"
    if "$PYTHON" -m stemulate.gui >> "$LOG" 2>&1; then exit 0; fi
  fi
fi
/usr/bin/osascript -e 'display alert "Stemulate could not start" message "See ~/Library/Logs/Stemulate/app.log or run the installer again." as critical' >/dev/null 2>&1 || true
exit 1
LAUNCHER
chmod 755 "$STAGED/Contents/MacOS/Stemulate"
/usr/bin/plutil -lint "$STAGED/Contents/Info.plist"
/usr/bin/codesign --force --sign - "$STAGED"
/usr/bin/codesign --verify "$STAGED"

echo "Installing Stemulate 0.1.11 without downloading dependencies or models..."
PACKAGE_CHANGED=1
"$PYTHON" -m pip install --no-index --no-deps --force-reinstall "./$WHEEL"
"$PYTHON" -c 'from importlib.metadata import version; import stemulate.gui,stemulate.batch,stemulate.preloader,stemulate.album; assert version("stemulate")=="0.1.11"; print("Verified Stemulate", version("stemulate"))'
if [[ -d "$APP" ]]; then mv "$APP" "$APP_STAGE/previous.app"; fi
SWAPPED=1
mv "$STAGED" "$APP"
SUCCESS=1
echo "Update complete! Existing projects, model weights and custom settings preserved."
if [[ "${STEMULATE_GUI:-0}" != 1 ]] && ! /usr/bin/open "$APP"; then echo "Open Stemulate.app in your personal Applications folder."; fi
