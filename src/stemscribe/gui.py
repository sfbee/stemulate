"""Desktop front end. Qt stays responsive while a QThread performs local inference."""
import sys
from pathlib import Path
from .domain import Config, GUITAR, BASS
from .job_worker import run_job

def main(*, on_ready=None):
    try:
        from PySide6.QtCore import QThread, Signal, Qt, QUrl
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
            QFormLayout, QLabel, QLineEdit, QPushButton, QFileDialog, QComboBox, QDoubleSpinBox,
            QSpinBox, QPlainTextEdit, QGroupBox, QMessageBox, QProgressBar, QTableWidget,
            QTableWidgetItem, QHeaderView, QAbstractItemView)
    except ImportError:
        print("Install the desktop extra: pip install '.[desktop]'", file=sys.stderr)
        return 1
    import json
    class Worker(QThread):
        progress = Signal(str)
        succeeded = Signal(str)
        failed = Signal(str)
        def __init__(self, cfg):
            super().__init__()
            self.cfg = cfg
        def run(self):
            try:
                self.succeeded.emit(str(run_job(self.cfg, self.log)))
            except Exception as exc:
                print(str(exc), file=sys.stderr, flush=True)
                self.failed.emit(str(exc))
        def log(self, message):
            print(message, flush=True)
            self.progress.emit(message)
    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("StemScribe · Local transcription")
            self.resize(960, 800)
            self.worker = None
            self.project = None
            central = QWidget()
            self.setCentralWidget(central)
            layout = QVBoxLayout(central)
            title = QLabel("StemScribe")
            title.setStyleSheet("font-size: 26px; font-weight: 700;")
            layout.addWidget(title)
            layout.addWidget(QLabel("Audio → stems → MIDI + guitar / bass tablature"))
            panel = QGroupBox("Source & destination")
            form = QFormLayout(panel)
            self.source = QLineEdit()
            row = QHBoxLayout()
            row.addWidget(self.source)
            row.addWidget(self.button("Audio file…", self.file_source))
            row.addWidget(self.button("Stem folder…", lambda: self.folder(self.source)))
            form.addRow("Local input", row)
            self.output = QLineEdit(str(Path.home()/"StemScribe"))
            form.addRow("Save projects", self.field(self.output, lambda: self.folder(self.output)))
            layout.addWidget(panel)
            self.settings = QGroupBox("Transcription settings")
            form = QFormLayout(self.settings)
            self.bpm = QDoubleSpinBox()
            self.bpm.setRange(20, 300); self.bpm.setValue(120); self.bpm.setSuffix(" BPM")
            self.sep = QComboBox(); self.sep.addItems(["htdemucs_6s", "htdemucs"])
            self.device = QComboBox(); self.device.addItems(["auto", "cpu", "mps"])
            self.runtime = QComboBox(); self.runtime.addItems(["cpu", "auto"])
            self.guitar = QLineEdit(",".join(map(str,GUITAR)))
            self.bass = QLineEdit(",".join(map(str,BASS)))
            self.fret = QSpinBox(); self.fret.setRange(1,36); self.fret.setValue(24)
            form.addRow("MIDI tempo (no quantization)", self.bpm)
            form.addRow("Separation model", self.sep)
            form.addRow("Separation device", self.device)
            form.addRow("Pitch runtime", self.runtime)
            form.addRow("Guitar tuning · low → high", self.guitar)
            form.addRow("Bass tuning · low → high", self.bass)
            form.addRow("Maximum fret", self.fret)
            self.map = QLineEdit(); self.map.setPlaceholderText("Default General MIDI")
            self.adapter = QLineEdit(); self.adapter.setPlaceholderText("Default experimental drum estimator")
            self.groovee = QLineEdit(); self.groovee.setPlaceholderText("Optional existing MIDI import folder")
            form.addRow("Drum map JSON", self.field(self.map, lambda: self.json_file(self.map)))
            form.addRow("Trusted drum adapter JSON", self.field(self.adapter, lambda: self.json_file(self.adapter)))
            form.addRow("Groovee folder", self.field(self.groovee, lambda: self.folder(self.groovee)))
            layout.addWidget(self.settings)
            self.panel = panel
            controls = QHBoxLayout()
            self.start = self.button("Transcribe", self.launch)
            self.open = self.button("Open output", self.open_output); self.open.setEnabled(False)
            controls.addWidget(self.start); controls.addWidget(self.open)
            self.progress = QProgressBar(); self.progress.setRange(0,1); self.progress.setValue(0); self.progress.setTextVisible(False)
            controls.addWidget(self.progress, 1)
            layout.addLayout(controls)
            self.status = QLabel("Ready · first mixed-song run may download model weights.")
            self.status.setWordWrap(True); layout.addWidget(self.status)
            self.table = QTableWidget(0, 4)
            self.table.setHorizontalHeaderLabels(["Stem", "Notes", "Transcription engine", "Unplaced tab notes"])
            self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            layout.addWidget(self.table, 1)
            self.console = QPlainTextEdit(); self.console.setReadOnly(True); self.console.setMaximumBlockCount(1200); self.console.setMaximumHeight(120)
            layout.addWidget(self.console)
            warning = QLabel("Estimates only: mixed and layered instruments are not always separable. Drum inference and six-stem separation are experimental.")
            warning.setWordWrap(True); layout.addWidget(warning)
        def button(self, name, callback):
            b = QPushButton(name); b.clicked.connect(callback); return b
        def field(self, edit, callback):
            row = QHBoxLayout(); row.addWidget(edit); row.addWidget(self.button("Browse…", callback)); return row
        def folder(self, edit):
            p = QFileDialog.getExistingDirectory(self, "Choose folder", edit.text() or str(Path.home()))
            if p: edit.setText(p)
        def file_source(self):
            p, _ = QFileDialog.getOpenFileName(self, "Choose local audio", "", "Audio (*.wav *.mp3 *.flac *.aiff *.aif *.m4a *.ogg *.aac)")
            if p: self.source.setText(p)
        def json_file(self, edit):
            p, _ = QFileDialog.getOpenFileName(self, "Choose JSON configuration", "", "JSON (*.json)")
            if p: edit.setText(p)
        def launch(self):
            try:
                if not self.source.text().strip() or not self.output.text().strip():
                    raise ValueError("Choose an input and output folder.")
                opt = lambda widget: Path(widget.text()).expanduser() if widget.text().strip() else None
                cfg = Config(source=Path(self.source.text()).expanduser(), output=Path(self.output.text()).expanduser(),
                    bpm=self.bpm.value(), device=self.device.currentText(), separator=self.sep.currentText(),
                    pitch_runtime=self.runtime.currentText(), guitar=tuple(int(x) for x in self.guitar.text().split(",")),
                    bass=tuple(int(x) for x in self.bass.text().split(",")), max_fret=self.fret.value(),
                    drum_map=opt(self.map), drum_adapter=opt(self.adapter), groovee_dir=opt(self.groovee))
                cfg.validate()
            except Exception as exc:
                QMessageBox.warning(self, "Check settings", str(exc)); return
            self.project = None; self.open.setEnabled(False); self.table.setRowCount(0); self.console.clear()
            self.start.setEnabled(False); self.settings.setEnabled(False); self.panel.setEnabled(False)
            self.progress.setRange(0,0); self.status.setText("Analyzing supplied audio…")
            self.worker = Worker(cfg)
            self.worker.progress.connect(self.console.appendPlainText)
            self.worker.succeeded.connect(self.done)
            self.worker.failed.connect(self.error)
            self.worker.finished.connect(self.finished)
            self.worker.start()
        def done(self, path):
            self.project = Path(path)
            manifest = json.loads((self.project/"manifest.json").read_text())
            for index, (name, details) in enumerate(manifest["tracks"].items()):
                self.table.insertRow(index)
                for col, value in enumerate((name, details["notes"], details["engine"], details.get("unplaced_tab_notes", "—"))):
                    self.table.setItem(index, col, QTableWidgetItem(str(value)))
            self.status.setText(f"Saved: {self.project}")
            self.progress.setRange(0,1); self.progress.setValue(1)
            self.open.setEnabled(True)
        def error(self, message):
            self.status.setText("Transcription failed. See log.")
            self.console.appendPlainText(message)
            self.progress.setRange(0,1); self.progress.setValue(0)
            QMessageBox.critical(self, "Transcription failed", message)
        def finished(self):
            self.start.setEnabled(True); self.settings.setEnabled(True); self.panel.setEnabled(True)
            self.worker.deleteLater(); self.worker = None
        def open_output(self):
            if self.project: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project)))
        def closeEvent(self, event):
            if self.worker is not None and self.worker.isRunning():
                QMessageBox.information(self, "Transcription running", "Wait for the current transcription to finish before closing.")
                event.ignore()
            else:
                event.accept()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Window()
    window.show()
    if on_ready is not None:
        on_ready(window, app)
    status = app.exec()
    window.close()
    app.processEvents()
    return status

if __name__ == "__main__":
    raise SystemExit(main())
