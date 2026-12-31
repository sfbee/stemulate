"""Build a numbered macOS test app using the installed Stemulate runtime."""
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


REPO = Path(__file__).resolve().parents[1]
PACKAGING = REPO / "packaging" / "macos-gui"


def test_builds():
    builds = REPO / "build"
    if builds.is_symlink():
        raise SystemExit("Refusing to use a symlinked build directory.")
    for path in builds.glob("live-set-test*"):
        if (re.fullmatch(r"live-set-test(?:-[0-9]+)?", path.name)
                and not path.is_symlink() and path.is_dir()):
            yield path


def clean():
    for path in test_builds():
        shutil.rmtree(path)
        print(f"Removed {path.relative_to(REPO)}")


def runtime_python():
    root = Path.home() / "Library/Application Support/Stemulate"
    if not (root / "current-release").is_file():
        root = root.with_name("StemScribe")
    release = (root / "current-release").read_text().strip()
    python = root / "releases" / release / "venv/bin/python"
    if not python.is_file():
        raise SystemExit("Install Stemulate first to provide the desktop runtime.")
    return python


def build():
    if sys.platform != "darwin":
        raise SystemExit("The test app requires macOS.")
    python = runtime_python()
    builds = REPO / "build"
    builds.mkdir(exist_ok=True)
    numbers = [int(path.name.rsplit("-", 1)[-1]) for path in test_builds()
               if path.name.rsplit("-", 1)[-1].isdigit()]
    number = max(numbers, default=1) + 1
    destination = builds / f"live-set-test-{number}"
    name = f"Stemulate Live Set Test {number}"
    with tempfile.TemporaryDirectory(dir=builds) as temp:
        stage = Path(temp) / "output"
        stage.mkdir()
        subprocess.run([python, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation",
                        "--wheel-dir", stage, REPO], check=True)
        wheel, = stage.glob("stemulate-*.whl")
        app = stage / f"{name}.app"
        contents = app / "Contents"
        resources = contents / "Resources"
        resources.mkdir(parents=True)
        launcher = contents / "MacOS" / "Stemulate"
        launcher.parent.mkdir()
        shutil.copy2(PACKAGING / "setup.icns", resources / "Stemulate.icns")
        shutil.copy2(PACKAGING / "recovery.sh", resources)
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(resources / "python")
        launcher.write_text(f'''#!/bin/bash
set -euo pipefail
root="$HOME/Library/Application Support/Stemulate"
if [[ ! -f "$root/current-release" ]]; then
    root="$HOME/Library/Application Support/StemScribe"
fi
resources="$(cd "$(dirname "$0")/../Resources" && pwd -P)"
source "$resources/recovery.sh"
release="$(cat "$root/current-release")"
valid_release_id "$release" || exit 1
runtime="$root/releases/$release"
configure_runtime_environment "$root" "$runtime"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONPATH="$resources/python"
export PYTHONDONTWRITEBYTECODE=1
export STEMULATE_BUILD_NAME="{name}"
export PYTORCH_ENABLE_MPS_FALLBACK=1
export NUMBA_CACHE_DIR="$HOME/Library/Caches/Stemulate/numba"
log="$HOME/Library/Logs/Stemulate/live-set-test-{number}.log"
mkdir -p "$(dirname "$log")"
exec "$runtime/venv/bin/python" -u -m stemulate.gui >> "$log" 2>&1
''')
        launcher.chmod(0o755)
        info = dict(CFBundleExecutable="Stemulate", CFBundleName=name, CFBundleDisplayName=name,
                    CFBundleIdentifier=f"org.stemulate.livesettest{number}", CFBundlePackageType="APPL",
                    CFBundleShortVersionString=wheel.name.split("-")[1], CFBundleVersion=str(number),
                    CFBundleIconFile="Stemulate.icns", NSHighResolutionCapable=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(["codesign", "--sign", "-", app], check=True)
        subprocess.run(["codesign", "--verify", "--strict", app], check=True)
        stage.rename(destination)
    print(destination / app.name)


if __name__ == "__main__":
    if sys.argv[1:] == ["--clean"]:
        clean()
    elif len(sys.argv) == 1:
        build()
    else:
        raise SystemExit("Usage: build-test-app.py [--clean]")
