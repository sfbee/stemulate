"""Install an extracted release in a clean directory and smoke-test the shipped app."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


def verify(archive):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(root)
        app = root / "Stemulate"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        subprocess.run([sys.executable, "launch.py", "--install-only"], cwd=app, env=env, check=True)
        python = app / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run([python, "-m", "stemulate.cli", "doctor"], cwd=root, env=env, check=True)
        subprocess.run([python, "-c", SMOKE], cwd=root, env=env, check=True, timeout=120)


SMOKE = """
from pathlib import Path
import wave
import torch, torchaudio, demucs, basic_pitch, onnxruntime
from PySide6 import QtCore
from stemulate import themes
from stemulate.domain import Config
from stemulate.gui import main
from stemulate.job_worker import run_job
from stemulate.model_catalog import checkpoints
from stemulate.pitch_worker import cpu_model

root = Path.cwd()
themes.directory = lambda: root / "themes"
settings = QtCore.QSettings
QtCore.QSettings = lambda org, name: settings(str(root / (name + ".ini")), settings.Format.IniFormat)
assert checkpoints("htdemucs_6s")
cpu_model()
source = root / "stems"
source.mkdir()
with wave.open(str(source / "bass.wav"), "wb") as wav:
    wav.setparams((1, 2, 22050, 0, "NONE", ""))
    wav.writeframes(bytes(44100))
project = run_job(Config(source, root / "projects"), print)
assert (project / "midi/bass.mid").is_file()

def ready(window, app):
    window.view_help()
    assert "Stemulate Help" in window.help_viewer.browser.toPlainText()
    window.help_viewer.close()
    window.show_project(project)
    assert window.table.rowCount() == 1
    QtCore.QTimer.singleShot(0, app.quit)

assert main(on_ready=ready) == 0
"""

if __name__ == "__main__":
    archive, = Path("dist").glob("Stemulate-*.zip")
    verify(archive)
