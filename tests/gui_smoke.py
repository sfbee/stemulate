"""Run explicitly: QT_QPA_PLATFORM=offscreen PYTHONPATH=src python tests/gui_smoke.py"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import wave
from PySide6.QtCore import QTimer
from stemscribe.gui import main

with tempfile.TemporaryDirectory() as d:
    root = Path(d); source = root/"stems"; source.mkdir()
    with wave.open(str(source/"drums.wav"),"wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050); w.writeframes(bytes(44100))
    failures = []
    def ready(window, app):
        window.source.setText(str(source))
        window.output.setText(str(root/"output"))
        window.start.click()
        timer = QTimer(window)
        deadline = QTimer(window)
        deadline.setSingleShot(True)
        def poll():
            if window.worker is None:
                try:
                    assert window.project and window.project.is_dir(), window.status.text()
                    assert window.table.rowCount() == 1
                    assert window.open.isEnabled()
                    assert (window.project/"midi"/"drums.mid").is_file()
                    print("GUI silent-stem transcription and result table passed.", flush=True)
                except Exception as exc:
                    failures.append(exc)
                timer.stop(); deadline.stop(); app.quit()
        def expired():
            failures.append(RuntimeError("GUI smoke timed out")); app.quit()
        timer.timeout.connect(poll); timer.start(100)
        deadline.timeout.connect(expired); deadline.start(15000)
    main(on_ready=ready)
    if failures:
        raise failures[0]
