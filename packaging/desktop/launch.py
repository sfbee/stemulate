"""Install this archive into a private environment, then launch Stemulate."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
WHEELS = ROOT / "wheels"
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
READY = ENV / "stemulate-installed"


def install():
    if sys.version_info[:2] != (3, 10):
        raise SystemExit("Use Python 3.10 for this build.")
    if not shutil.which("ffmpeg"):
        raise SystemExit("Install FFmpeg and add it to PATH. See INSTALL.txt.")
    wheel, = WHEELS.glob("stemulate-*.whl")
    if PYTHON.is_file() and READY.is_file() and READY.read_text() == wheel.name:
        return
    print("Installing Stemulate in this folder…", flush=True)
    READY.unlink(missing_ok=True)
    venv.create(ENV, with_pip=True)
    subprocess.run([PYTHON, "-m", "pip", "install", "--disable-pip-version-check",
                    "--no-index", "--find-links", WHEELS, f"{wheel}[desktop,models,mcp]"], check=True)
    subprocess.run([PYTHON, "-m", "pip", "check"], check=True)
    READY.write_text(wheel.name)


def main():
    os.environ.pop("PYTHONPATH", None)
    os.environ.pop("PYTHONHOME", None)
    install()
    if sys.argv[1:] == ["--install-only"]:
        return
    subprocess.run([PYTHON, "-m", "stemulate.gui"], check=True)


if __name__ == "__main__":
    main()
