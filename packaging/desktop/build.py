"""Build a native install archive with its own platform-specific wheelhouse."""
import argparse
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
TARGETS = {
    ("Darwin", "arm64"): ("macos-arm64", "Stemulate.command"),
    ("Linux", "x86_64"): ("linux-x64", "stemulate.sh"),
    ("Windows", "AMD64"): ("windows-x64", "Stemulate.cmd"),
}


def pip(*args):
    subprocess.run([sys.executable, "-m", "pip", *args], check=True, cwd=ROOT)


def build(output):
    target = TARGETS.get((platform.system(), platform.machine()))
    if not target or sys.version_info[:2] != (3, 10):
        raise SystemExit("Build on a supported native platform with Python 3.10.")
    label, launcher = target
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp) / "Stemulate"
        wheels = folder / "wheels"
        wheels.mkdir(parents=True)
        pip("wheel", "--no-deps", "--wheel-dir", wheels, ".")
        wheel, = wheels.glob("stemulate-*.whl")
        release = wheel.name.split("-")[1]
        args = ["wheel", "--wheel-dir", wheels, "--find-links", wheels]
        if platform.system() == "Darwin":
            args.extend(["--constraint", ROOT / "docs/requirements-macos-arm64.txt"])
        else:
            # Resolve only the two CPU wheels against PyTorch's index.
            pip("download", "--no-deps", "--only-binary=:all:", "--dest", wheels,
                "--index-url", "https://download.pytorch.org/whl/cpu",
                "torch==2.5.1+cpu", "torchaudio==2.5.1+cpu")
        pip(*args, f"{wheel}[desktop,models,mcp]")
        for name in (launcher, "launch.py", "INSTALL.txt"):
            shutil.copy2(HERE / name, folder / name)
        if platform.system() != "Windows":
            (folder / launcher).chmod(0o755)
        archive = output / f"Stemulate-{release}-{label}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as bundle:
            for file in sorted(folder.rglob("*")):
                if file.is_file():
                    bundle.write(file, file.relative_to(folder.parent))
        return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    print(build(parser.parse_args().output))
