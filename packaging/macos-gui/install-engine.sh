#!/bin/bash
# Stemulate macOS user-local bootstrap installer.
set -Eeuo pipefail

if [[ "$(/usr/bin/uname -s)" != "Darwin" ]]; then
  echo "This installer is for Apple Silicon macOS."
  exit 1
fi
if [[ "$(/usr/sbin/sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" != 1 ]]; then
  echo "This installer targets Apple Silicon Macs."
  exit 1
fi
if [[ "$(/usr/bin/uname -m)" != "arm64" ]]; then
  exec /usr/bin/arch -arm64 /bin/bash "$0" "$@"
fi
if [[ "$(id -u)" == 0 ]]; then
  echo "Do not run the installer as root or with sudo. Run it as your own user."
  exit 1
fi

HERE="$(cd "$(dirname "$0")" && pwd -P)"
MODE=full
case "${1:-}" in
  "") ;;
  --force) MODE=force;;
  *) echo "Usage: install-engine.sh [--force]"; exit 64;;
esac
[[ "$#" -le 1 ]] || exit 64
source "$HERE/recovery.sh"
PAYLOAD="$HERE/Stemulate-payload.zip"
EXPECTED_SHA256="@PAYLOAD_SHA256@"
ROOT="$HOME/Library/Application Support/Stemulate"
LOG_DIR="$HOME/Library/Logs/Stemulate"
CACHE_DIR="$HOME/Library/Caches/Stemulate"
# Reuse the official model checkpoints cached by the old installation.
if [[ ! -d "$CACHE_DIR/torch" && -d "$HOME/Library/Caches/StemScribe/torch" ]]; then
  CACHE_DIR="$HOME/Library/Caches/StemScribe"
fi
APPS="$HOME/Applications"
APP="$APPS/Stemulate.app"
BUNDLE_ID="org.stemulate.local"
VERSION="0.1.11"
RELEASE=""
APP_STAGE=""
LOCK=""
APP_SWAPPED=0
SUCCESS=0

mkdir -p "$ROOT/releases" "$LOG_DIR" "$CACHE_DIR" "$APPS"
LOG="$LOG_DIR/install-$(date +%Y%m%d-%H%M%S)-$$.log"
exec > >(/usr/bin/tee -a "$LOG") 2>&1

finish() {
  status=$?
  trap - EXIT INT TERM
  set +e
  if [[ "$SUCCESS" == 0 ]]; then
    if [[ "$APP_SWAPPED" == 1 ]]; then
      # Only touches the app bundle staged by this installer.
      rm -rf "$APP"
      if [[ -n "$APP_STAGE" && -d "$APP_STAGE/previous.app" ]]; then
        mv "$APP_STAGE/previous.app" "$APP"
      fi
    fi
    if [[ -n "$RELEASE" && -d "$RELEASE" ]]; then
      rm -rf "$RELEASE"
    fi
    echo
    echo "Installation did not complete. Your existing Stemulate projects and installations are preserved."
    echo "Log: $LOG"
    echo "Run this installer again after correcting the reported problem."
  fi
  if [[ -n "$APP_STAGE" && -d "$APP_STAGE" ]]; then rm -rf "$APP_STAGE"; fi
  if [[ -n "$LOCK" ]]; then rmdir "$LOCK" 2>/dev/null || true; fi
  if [[ -t 0 ]]; then
    echo
    read -r -p "Press Return to close this installer... " _ || true
  fi
  exit "$status"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "=========================================="
echo " Stemulate $VERSION — macOS Setup — $MODE installer"
echo "=========================================="
echo "Installs Stemulate for your current macOS account."
echo "Internet is required for dependencies and model weights."
echo "Allow several GB of disk space and time for downloads."
echo "If Homebrew is missing, its official installer may ask for your password and permission to install Apple's Command Line Tools."
echo "No recordings are downloaded. Existing music projects will not be changed."
echo

# Validate package before modifying dependencies.
[[ -f "$PAYLOAD" ]] || { echo "Missing Stemulate-payload.zip. Keep the two installer files together."; exit 1; }
ACTUAL_SHA256="$(/usr/bin/shasum -a 256 "$PAYLOAD" | /usr/bin/awk '{print $1}')"
[[ "$ACTUAL_SHA256" == "$EXPECTED_SHA256" ]] || { echo "Installer payload integrity check failed. Download the complete installer again."; exit 1; }
/usr/bin/unzip -tq "$PAYLOAD"

# Avoid competing installs.
if mkdir "$ROOT/.install-lock" 2>/dev/null; then
  LOCK="$ROOT/.install-lock"
else
  echo "Another installation may be running. If no installer is running, remove the empty $ROOT/.install-lock directory and retry."
  exit 1
fi

if [[ -e "$APP" || -L "$APP" ]]; then
  if [[ -L "$APP" ]]; then
    echo "An existing app shortcut occupies $APP. Move it before continuing."
    exit 1
  fi
  existing_id="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP/Contents/Info.plist" 2>/dev/null || true)"
  if [[ "$existing_id" != "$BUNDLE_ID" ]]; then
    if [[ "$MODE" == force && -z "$existing_id" && -f "$APP/Contents/MacOS/Stemulate" && ! -L "$APP/Contents/MacOS/Stemulate" ]] &&
       /usr/bin/grep -Fq 'stemulate.gui' "$APP/Contents/MacOS/Stemulate"; then
      echo "Force repair: found a damaged Stemulate launcher. It will be replaced after verification."
    else
      echo "A different or unrecognized app occupies $APP. Move it before continuing."
      exit 1
    fi
  fi
fi

if [[ "$MODE" == force ]]; then
  echo "Force repair: checking for stuck or paused Stemulate processes..."
  /bin/bash "$HERE/stop-workers.sh"
fi
# Do not silently stop development/CLI installations outside the managed paths.
if /usr/bin/pgrep -u "$(id -u)" -f 'python[^ ]* ([^ ]+ )*-m (stemulate|stemscribe)\.(gui|job_worker|pitch_worker)' >/dev/null 2>&1; then
  echo "A Stemulate process is still running. Force repair stops recognized installed workers only; quit any other Stemulate instance before continuing."
  exit 1
fi

echo "[1/6] Checking Homebrew"
if [[ ! -x /opt/homebrew/bin/brew ]]; then
  if [[ "${STEMULATE_GUI:-0}" == 1 ]]; then
    echo "Homebrew is missing. Complete the interactive Homebrew setup in the installer first."
    exit 1
  fi
  echo "Installing official Homebrew for Apple Silicon..."
  # Official installer is intentionally interactive and can request sudo.
  BREW_INSTALLER="$(/usr/bin/mktemp -t stemulate-homebrew)"
  if ! /usr/bin/curl -fL --retry 3 --proto '=https' https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh -o "$BREW_INSTALLER"; then
    rm -f "$BREW_INSTALLER"
    echo "Could not download the Homebrew installer."
    exit 1
  fi
  if ! /bin/bash "$BREW_INSTALLER"; then
    rm -f "$BREW_INSTALLER"
    echo "Homebrew installation did not finish."
    exit 1
  fi
  rm -f "$BREW_INSTALLER"
fi
[[ -x /opt/homebrew/bin/brew ]] || { echo "Native Homebrew not found in /opt/homebrew."; exit 1; }
eval "$(/opt/homebrew/bin/brew shellenv)"
export HOMEBREW_NO_INSTALL_CLEANUP=1
BREW=/opt/homebrew/bin/brew
echo "[2/6] Installing missing FFmpeg, libsndfile and uv"
for FORMULA in ffmpeg libsndfile uv; do
  if ! "$BREW" list --versions "$FORMULA" >/dev/null 2>&1; then
    "$BREW" install "$FORMULA"
  else
    echo "$FORMULA is already installed."
  fi
done
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin"
command -v ffmpeg >/dev/null
command -v uv >/dev/null
ffmpeg -version | /usr/bin/sed -n '1p'

echo "[3/6] Installing isolated Python 3.10"
# Use uv-managed Python rather than accidentally selecting a Rosetta interpreter.
RELEASE="$(/usr/bin/mktemp -d "$ROOT/releases/$VERSION.XXXXXXXX")"
configure_install_environment "$ROOT" "$RELEASE" "$MODE" "$CACHE_DIR"
export PYTORCH_ENABLE_MPS_FALLBACK=1
export UV_LINK_MODE=copy
uv python install 3.10
PYTHON="$(uv python find --managed-python 3.10)"
"$PYTHON" -c 'import platform,sys; assert platform.machine()=="arm64", platform.machine(); assert sys.version_info[:2]==(3,10)'

echo "[4/6] Installing Stemulate and Python dependencies"
/usr/bin/unzip -q "$PAYLOAD" -d "$RELEASE"
SRC="$RELEASE/Stemulate"
ENV="$RELEASE/venv"
# Use Python's own venv and pip, from the unpacked wheel directory, to avoid
# parsing spaces in Library/Application Support as part of a requirement.
# The bundled wheel avoids a local source build; dependencies still use PyPI.
"$PYTHON" -m venv "$ENV"
(
  cd "$SRC"
  "$ENV/bin/python" -m pip install --disable-pip-version-check --constraint requirements-macos-arm64.txt './stemulate-0.1.11-py3-none-any.whl[desktop,models,mcp]'
)
"$ENV/bin/python" -m pip check
"$ENV/bin/python" -m stemulate.cli doctor
"$ENV/bin/python" -c 'from importlib.metadata import version; assert version("stemulate")=="0.1.11"; import stemulate.gui,stemulate.job_worker,stemulate.cache; print("Stemulate package verified:",version("stemulate"))'

echo "[5/6] Downloading official model checkpoints and checking imports"
"$ENV/bin/python" - <<'PY'
from PySide6 import QtCore, QtWidgets
import torch, torchaudio
from demucs.pretrained import get_model
from stemulate.pitch_worker import cpu_model
import onnxruntime, mcp, soundfile
print("PySide6:", QtCore.__version__)
print("Torch:", torch.__version__, "MPS available:", torch.backends.mps.is_available())
print("Checking bundled Basic Pitch CPU model...")
pitch = cpu_model()
del pitch
for name in ("htdemucs", "htdemucs_6s"):
    print("Caching official Demucs model:", name, flush=True)
    model = get_model(name)
    print("Model ready:", name, flush=True)
    del model
print("All requested model checkpoints and imports verified.")
PY

echo "[6/6] Creating Applications launcher"
APP_STAGE="$(/usr/bin/mktemp -d "$APPS/.stemulate-setup.XXXXXXXX")"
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

if [[ "$MODE" == force ]]; then
  /bin/bash "$HERE/stop-workers.sh"
fi
if /usr/bin/pgrep -u "$(id -u)" -f 'python[^ ]* ([^ ]+ )*-m (stemulate|stemscribe)\.(gui|job_worker|pitch_worker)' >/dev/null 2>&1; then
  echo "A Stemulate process started during installation. Quit it or choose Force clean install."
  exit 1
fi
# Keep prior releases until the user explicitly removes them. The current-release
# file is atomically replaced only after dependency/model validation succeeds.
POINTER="$(/usr/bin/mktemp "$ROOT/.current-release.XXXXXXXX")"
printf '%s\n' "$(basename "$RELEASE")" > "$POINTER"
if [[ -d "$APP" ]]; then
  mv "$APP" "$APP_STAGE/previous.app"
fi
APP_SWAPPED=1
mv "$STAGED" "$APP"
mv -f "$POINTER" "$ROOT/current-release"
SUCCESS=1
if [[ "$MODE" == force && -d "$APP_STAGE/previous.app" ]]; then
  if mkdir -p "$ROOT/recovery" && mv "$APP_STAGE/previous.app" "$ROOT/recovery/Stemulate-$(basename "$RELEASE").app"; then
    echo "Previous application launcher archived in $ROOT/recovery."
  else
    echo "Could not archive previous launcher; preserving the staging directory: $APP_STAGE"
    APP_STAGE=""
  fi
fi
# Retire only the verified old app launcher, not its installed files or projects.
OLD_APP="$HOME/Applications/StemScribe.app"
if [[ -d "$OLD_APP" && ! -L "$OLD_APP" ]]; then
  OLD_ID="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$OLD_APP/Contents/Info.plist" 2>/dev/null || true)"
  if [[ "$OLD_ID" == "org.stemscribe.local" ]]; then
    if mkdir -p "$ROOT/legacy-launchers" && mv "$OLD_APP" "$ROOT/legacy-launchers/StemScribe-$(date +%Y%m%d-%H%M%S)-$$.backup"; then
      echo "Previous StemScribe launcher archived; your original installation remains on disk."
    else
      echo "Could not archive old launcher; you can leave it or remove it manually."
    fi
  fi
fi
echo
echo "Stemulate $VERSION installed successfully!"
echo "Application: $APP"
echo "Install log: $LOG"
echo "You can open the app from Spotlight or your personal Applications folder."
if [[ "${STEMULATE_GUI:-0}" != 1 ]] && ! /usr/bin/open "$APP"; then
  echo "Automatic launch did not succeed. Open Stemulate.app manually."
fi
