"""Run real cached silent WAV jobs via isolated children; test batch and link UI."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import wave
from unittest.mock import patch
from PySide6.QtCore import QTimer, QSettings, QUrl
from stemulate.gui import main
from stemulate import cache
from stemulate.domain import STEMS

with tempfile.TemporaryDirectory() as d:
    root=Path(d); source=root/"wav folder"; source.mkdir()
    out=root/"output & spaces"
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,str(root/"prefs"))
    QSettings.setPath(QSettings.Format.NativeFormat,QSettings.Scope.UserScope,str(root/"prefs-native"))
    legacy=QSettings("StemScribe","StemScribe")
    legacy.setValue("output",str(Path.home()/"StemScribe"));legacy.sync()
    for name in ("01.wav", "03.WAV"):
        path=source/name
        with wave.open(str(path),"wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050); w.writeframes(bytes(44100))
        cache.write_cache(out/".stemulate-cache",cache.key_for(path,"htdemucs_6s"),"htdemucs_6s",
                          {name:path for name in STEMS},"cpu",lambda _:None)
    (source/"02.wav").write_text("bad WAV")
    for name in ("._01.wav", "._02.wav", "._03.WAV", "._orphan.wav"):
        (source/name).write_bytes(bytes.fromhex("00051607") + bytes(32))
    failures=[]
    # Simulate the failure without loading Demucs; genuine jobs for the two silent cached WAVs.
    from stemulate.job_worker import run_job
    def runner(cfg,log,**kwargs):
        if cfg.source.name=="02.wav": raise RuntimeError("invalid WAV")
        return run_job(cfg,log,**kwargs)
    def ready(window, app):
        assert window.output.text()==str(Path.home()/"Stemulate"), window.output.text()
        window.source.setText(str(source)); window.output.setText(str(out))
        window.batch.setChecked(True); window.device.setCurrentText("cpu")
        for name, box in window.instruments.items(): box.setChecked(name=="bass")
        window.start.click()
        assert window.result_stack.currentWidget() is window.preloader
        assert window.preloader.timer.isActive()
        timer=QTimer(window); deadline=QTimer(window); deadline.setSingleShot(True)
        def poll():
            if window.worker is not None:return
            try:
                assert "2 saved" in window.status.text(),window.status.text()
                assert window.result_stack.currentWidget() is window.table
                assert not window.preloader.timer.isActive()
                assert window.progress.value()==100
                assert [window.queue.item(i,1).text() for i in range(3)]==["Saved","Failed","Saved"]
                assert len(window.batch_projects)==2
                assert window.queue.rowCount()==3
                assert all(not window.queue.item(i,0).text().startswith("._") for i in range(3))
                assert (source/"._orphan.wav").is_file()
                window.queue.selectRow(2)
                assert window.project==window.batch_projects[2]
                assert window.table.rowCount()==1 and window.reuse.isEnabled()
                for path in window.batch_projects.values():
                    assert (path/"midi"/"bass.mid").is_file()
                    assert str(path) in window.console.toPlainText()
                    url=QUrl.fromLocalFile(str(path))
                    # Actual document must contain a hyperlink, not just text.
                    anchors=[]
                    block=window.console.document().begin()
                    while block.isValid():
                        frag=block.begin()
                        while not frag.atEnd():
                            f=frag.fragment()
                            if f.isValid() and f.charFormat().isAnchor():
                                anchors.append(QUrl(f.charFormat().anchorHref()))
                            frag+=1
                        block=block.next()
                    assert url in anchors, anchors
                    with patch("PySide6.QtGui.QDesktopServices.openUrl",return_value=True) as opener:
                        window.console.anchorClicked.emit(url)
                        opener.assert_called_once_with(url)
                with patch("PySide6.QtGui.QDesktopServices.openUrl",return_value=True) as opener:
                    window.queue.itemDoubleClicked.emit(window.queue.item(0,0))
                    opener.assert_called_once_with(QUrl.fromLocalFile(str(window.batch_projects[0])))
                    opener.reset_mock()
                    window.queue.itemDoubleClicked.emit(window.queue.item(1,0)) # failed row
                    opener.assert_not_called()
                    window.queue.itemDoubleClicked.emit(window.queue.item(2,1))
                    opener.assert_called_once_with(QUrl.fromLocalFile(str(window.batch_projects[2])))
                    opener.reset_mock()
                    window.table.itemDoubleClicked.emit(window.table.item(0,0))
                    opener.assert_called_once_with(QUrl.fromLocalFile(str(window.project)))
                window.reuse.click()
                assert not window.batch.isChecked()
                print("GUI batch, failure continuation, migration, queue selection, and clickable paths passed.")
            except Exception as exc:failures.append(exc)
            timer.stop();deadline.stop();app.quit()
        def expired(): failures.append(RuntimeError("batch timed out")); app.quit()
        timer.timeout.connect(poll);timer.start(100)
        deadline.timeout.connect(expired);deadline.start(30000)
    with patch("stemulate.gui.run_job",runner):
        main(on_ready=ready)
    if failures:raise failures[0]
