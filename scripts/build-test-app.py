"""Build a numbered or replaceable macOS test app using the installed runtime."""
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
FIXED_BUILD = REPO / "build" / "test-build"


def test_builds():
    builds = REPO / "build"
    if builds.is_symlink():
        raise SystemExit("Refusing to use a symlinked build directory.")
    for path in builds.iterdir() if builds.exists() else ():
        if ((path == FIXED_BUILD or re.fullmatch(r"live-set-test(?:-[0-9]+)?", path.name))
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


def build(*, fixed=False):
    if sys.platform != "darwin":
        raise SystemExit("The test app requires macOS.")
    python = runtime_python()
    builds = REPO / "build"
    builds.mkdir(exist_ok=True)
    numbers = [int(path.name.rsplit("-", 1)[-1]) for path in test_builds()
               if path.name.rsplit("-", 1)[-1].isdigit()]
    number = max(numbers, default=1) + 1
    destination = FIXED_BUILD if fixed else builds / f"live-set-test-{number}"
    name = "Stemulate" if fixed else f"Stemulate Live Set Test {number}"
    build_id = "test-build" if fixed else destination.name
    bundle_id = "org.stemulate.testbuild" if fixed else f"org.stemulate.livesettest{number}"
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise SystemExit(f"Expected a regular build directory at {destination}")
    with tempfile.TemporaryDirectory(dir=builds) as temp:
        stage = Path(temp) / "output"
        stage.mkdir()
        subprocess.run([python, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation",
                        "--wheel-dir", stage, REPO], check=True)
        wheel, = stage.glob("stemulate-*.whl")
        app = stage / (name if fixed else f"{name}.app")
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
log="$HOME/Library/Logs/Stemulate/{build_id}.log"
mkdir -p "$(dirname "$log")"
exec "$runtime/venv/bin/python" -u -m stemulate.gui >> "$log" 2>&1
''')
        launcher.chmod(0o755)
        info = dict(CFBundleExecutable="Stemulate", CFBundleName=name, CFBundleDisplayName=name,
                    CFBundleIdentifier=bundle_id, CFBundlePackageType="APPL",
                    CFBundleShortVersionString=wheel.name.split("-")[1], CFBundleVersion="1" if fixed else str(number),
                    CFBundleIconFile="Stemulate.icns", NSHighResolutionCapable=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(["codesign", "--sign", "-", app], check=True)
        subprocess.run(["codesign", "--verify", "--strict", app], check=True)
        previous = Path(temp) / "previous"
        if fixed and destination.exists():
            destination.rename(previous)
        try:
            stage.rename(destination)
        except OSError:
            if previous.exists():
                previous.rename(destination)
            raise
    print(destination / app.name)


if __name__ == "__main__":
    if sys.argv[1:] == ["--clean"]:
        clean()
    elif sys.argv[1:] == ["--fixed"]:
        build(fixed=True)
    elif len(sys.argv) == 1:
        build()
    else:
        raise SystemExit("Usage: build-test-app.py [--clean | --fixed]")
