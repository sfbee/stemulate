"""Real desktop workflow, using silent local test stems; no music is generated."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import tempfile
import wave
from PySide6.QtCore import QTimer, QSettings
from stemulate.gui import main

with tempfile.TemporaryDirectory() as d:
    root=Path(d); source=root/"stems";source.mkdir()
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,str(root/"prefs"))
    QSettings.setPath(QSettings.Format.NativeFormat,QSettings.Scope.UserScope,str(root/"prefs-native"))
    legacy=QSettings("StemScribe","StemScribe")
    legacy.setValue("bpm", 184)
    legacy.setValue("device","cpu")
    legacy.sync()
    for name in ("drums","bass"):
        with wave.open(str(source/f"{name}.wav"),"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(22050);w.writeframes(bytes(44100))
    failures=[]
    def ready(window,app):
        assert window.windowTitle().startswith("Stemulate")
        assert window.bpm.value()==184
        assert window.device.currentText()=="cpu"
        window.source.setText(str(source));window.output.setText(str(root/"output"))
        window.device.setCurrentText("cpu")
        window.bpm.setValue(183)
        for name, box in window.instruments.items(): box.setChecked(name=="bass")
        window.start.click()
        assert window.result_stack.currentWidget() is window.preloader
        assert window.preloader.timer.isActive()
        step=0
        timer=QTimer(window);deadline=QTimer(window);deadline.setSingleShot(True)
        def poll():
            nonlocal step
            if window.worker is not None:return
            try:
                assert window.project and window.project.exists(),window.status.text()
                assert window.result_stack.currentWidget() is window.table
                assert not window.preloader.timer.isActive()
                assert window.progress.value()==100
                assert window.table.rowCount()==1
                if step==0:
                    assert (window.project/"midi"/"bass.mid").is_file()
                    assert not (window.project/"midi"/"drums.mid").exists()
                    assert (window.project/"stems"/"drums.wav").exists()
                    assert window.preferences.value("device",type=str)=="cpu"
                    assert window.preferences.value("bpm",type=float)==183
                    window.reuse.click()
                    assert window.source.text()==str(window.project)
                    for name, box in window.instruments.items(): box.setChecked(name=="drums")
                    step=1
                    window.start.click()
                    return
                assert (window.project/"midi"/"drums.mid").exists()
                assert not (window.project/"midi"/"bass.mid").exists()
                assert window.preferences.value("instruments/drums",type=bool)
                assert not window.preferences.value("instruments/bass",type=bool)
                print("GUI selection, saved preferences, reuse and 100% progress passed.",flush=True)
            except Exception as exc: failures.append(exc)
            timer.stop();deadline.stop();app.quit()
        def expired():
            failures.append(RuntimeError("GUI workflow timed out"));app.quit()
        timer.timeout.connect(poll);timer.start(100)
        deadline.timeout.connect(expired);deadline.start(30000)
    main(on_ready=ready)
    if failures: raise failures[0]
