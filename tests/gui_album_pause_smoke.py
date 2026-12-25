"""Offscreen album suggestion and genuine process-group pause/resume via the UI."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import tempfile
import wave
from unittest.mock import patch
from PySide6.QtCore import QSettings,QTimer,QUrl
from PySide6.QtTest import QTest
from stemulate.gui import main
from stemulate.job_worker import run_job
from stemulate.process import run_child

with tempfile.TemporaryDirectory() as d:
    root=Path(d); library=root/"Library"; base=root/"output"
    first=library/"The Band"/"First Record"; first.mkdir(parents=True)
    second=library/"The Band - Second Record";second.mkdir()
    stems=root/"stems";stems.mkdir()
    for path in (first/"01.wav",second/"01.wav",stems/"bass.wav"):
        with wave.open(str(path),"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(16000))
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,str(root/"prefs"))
    QSettings.setPath(QSettings.Format.NativeFormat,QSettings.Scope.UserScope,str(root/"prefs-native"))
    heartbeat=root/"heartbeat";stop=root/"stop"
    (root/"heartbeat_module.py").write_text("""import pathlib,sys,time
beat,stop=map(pathlib.Path,sys.argv[1:])
while not stop.exists():
    with beat.open('ab') as f:f.write(b'x')
    time.sleep(.03)
""")
    def runner(cfg,log,*,control=None,stem_ready=None):
        run_child("heartbeat_module",[heartbeat,stop],log,label="test pause",
                  env=dict(os.environ,PYTHONPATH=str(root)),control=control)
        return run_job(cfg,log,control=control,stem_ready=stem_ready)
    errors=[]
    def await_condition(predicate,timeout=6000):
        for _ in range(timeout//30):
            if predicate():return True
            QTest.qWait(30)
        return False
    def exercise(window,app):
        try:
            window.album_root.setText(str(base))
            window.output.setText(str(base))
            window.source.setText(str(first));window.batch.setChecked(True)
            assert await_condition(lambda:window.album_artist.isEnabled() and window.album_artist.text()=="The Band"),window.album_basis.text()
            assert window.output.text()==str(base/"The Band"/"First Record"),window.output.text()
            window.source.setText(str(second));window.refresh_album()
            assert await_condition(lambda:window.album_name.text()=="Second Record")
            assert window.output.text()==str(base/"The Band"/"Second Record"),window.output.text()
            window.output.setText(str(root/"manual")); window.source.setText(str(first));window.refresh_album()
            assert await_condition(lambda:window.album_name.text()=="First Record")
            assert window.output.text()==str(root/"manual")
            window.album_artist.setText("AC/DC");window.album_name.setText("Edited Album")
            window.apply_album.click();assert window.output.text()==str(base/"AC-DC"/"Edited Album")
            assert not base.exists() # suggestion itself writes nothing
            window.batch.setChecked(False);window.source.setText(str(stems));window.output.setText(str(root/"single"))
            window.device.setCurrentText("cpu")
            for name,box in window.instruments.items():box.setChecked(name=="bass")
            window.start.click()
            assert await_condition(lambda:heartbeat.exists() and heartbeat.stat().st_size>2)
            window.pause_job.click()
            assert window.worker.control.paused
            assert "Paused" in window.status.text()
            assert not window.preloader.timer.isActive()
            QTest.qWait(120);count=heartbeat.stat().st_size
            QTest.qWait(250);assert heartbeat.stat().st_size==count
            window.pause_job.click()
            assert not window.worker.control.paused
            assert await_condition(lambda:heartbeat.stat().st_size>count)
            stop.touch()
            assert await_condition(lambda:window.worker is None,10000)
            assert window.project and (window.project/"midi"/"bass.mid").exists()
            assert not window.pause_job.isEnabled()
            assert "bass" in window.stem_paths
            with patch("PySide6.QtGui.QDesktopServices.openUrl",return_value=True) as opener:
                window.reveal_stem("bass")
                opener.assert_called_once_with(QUrl.fromLocalFile(str(window.project/"stems")))
                opener.reset_mock()
                window.reveal_stem("drums")
                opener.assert_not_called()
            print("GUI album suggestion, manual override, real pause/resume and final export passed.")
        except Exception as exc:errors.append(exc)
        finally:
            stop.touch()
            if window.worker is not None and window.worker.control.paused:
                window.worker.control.resume()
            await_condition(lambda:window.worker is None,10000)
            app.quit()
    def ready(window,app):
        QTimer.singleShot(0,lambda:exercise(window,app))
    with patch("stemulate.gui.run_job",runner):main(on_ready=ready)
    if errors:raise errors[0]
