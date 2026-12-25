"""Desktop front end. Qt stays responsive while a QThread performs local inference."""
import sys
import time
from pathlib import Path
from .compat import default_output, migrate_settings
from .domain import Config, GUITAR, BASS, STEMS
from .progress import decode, quiet_info
from .job_worker import run_job

def main(*, on_ready=None):
    try:
        from PySide6.QtCore import QThread, Signal, Qt, QUrl, QSettings, QTimer
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
            QFormLayout, QLabel, QLineEdit, QPushButton, QFileDialog, QComboBox, QDoubleSpinBox,
            QSpinBox, QPlainTextEdit, QGroupBox, QMessageBox, QProgressBar, QTableWidget,
            QTableWidgetItem, QHeaderView, QAbstractItemView, QCheckBox)
    except ImportError:
        print("Install the desktop extra: pip install '.[desktop]'", file=sys.stderr)
        return 1
    import json
    class Worker(QThread):
        progress = Signal(str)
        measured = Signal(int, str, object)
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
            parsed = decode(message)
            if parsed is not None:
                self.measured.emit(*parsed)
                return
            print(message, flush=True)
            self.progress.emit(message)
    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Stemulate · Local transcription")
            self.resize(1010, 860)
            self.worker = None
            self.project = None
            self.mps_failed = False
            self.preferences = QSettings("Stemulate", "Stemulate")
            migrate_settings(self.preferences, QSettings("StemScribe", "StemScribe"))
            self.started = 0.0
            self.eta_at = 0.0
            self.eta = None
            self.stage = ""
            self.timer = QTimer(self)
            self.timer.setInterval(1000)
            self.timer.timeout.connect(self.update_status)
            central = QWidget()
            self.setCentralWidget(central)
            layout = QVBoxLayout(central)
            title = QLabel("Stemulate")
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
            row.addWidget(self.button("Previous project…", self.previous_project))
            form.addRow("Local input", row)
            self.output = QLineEdit(str(default_output()))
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
            instruments = QHBoxLayout()
            self.instruments = {}
            for name in STEMS:
                checkbox = QCheckBox(name.capitalize())
                checkbox.setChecked(True)
                self.instruments[name] = checkbox
                instruments.addWidget(checkbox)
            form.addRow("Transcribe instruments", instruments)
            self.cache = QCheckBox("Reuse cached separation for matching audio and model")
            self.cache.setChecked(True)
            form.addRow("Stem cache", self.cache)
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
            self.reuse = self.button("Reuse these stems", self.reuse_project); self.reuse.setEnabled(False)
            controls.addWidget(self.start); controls.addWidget(self.open); controls.addWidget(self.reuse)
            self.progress = QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0); self.progress.setTextVisible(True)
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
            self.restore_preferences()
        def restore_preferences(self):
            for key, edit in (("source", self.source), ("output", self.output), ("guitar", self.guitar),
                              ("bass", self.bass), ("map", self.map), ("adapter", self.adapter), ("groovee", self.groovee)):
                edit.setText(self.preferences.value(key, edit.text(), type=str))
            for key, combo in (("separator", self.sep), ("device", self.device), ("runtime", self.runtime)):
                value = self.preferences.value(key, combo.currentText(), type=str)
                if combo.findText(value) >= 0:
                    combo.setCurrentText(value)
            self.bpm.setValue(self.preferences.value("bpm", 120.0, type=float))
            self.fret.setValue(self.preferences.value("max_fret", 24, type=int))
            self.cache.setChecked(self.preferences.value("reuse_cache", True, type=bool))
            for name, checkbox in self.instruments.items():
                checkbox.setChecked(self.preferences.value(f"instruments/{name}", True, type=bool))
        def save_preferences(self):
            for key, edit in (("source", self.source), ("output", self.output), ("guitar", self.guitar),
                              ("bass", self.bass), ("map", self.map), ("adapter", self.adapter), ("groovee", self.groovee)):
                self.preferences.setValue(key, edit.text())
            for key, combo in (("separator", self.sep), ("device", self.device), ("runtime", self.runtime)):
                self.preferences.setValue(key, combo.currentText())
            self.preferences.setValue("bpm", self.bpm.value())
            self.preferences.setValue("max_fret", self.fret.value())
            self.preferences.setValue("reuse_cache", self.cache.isChecked())
            for name, checkbox in self.instruments.items():
                self.preferences.setValue(f"instruments/{name}", checkbox.isChecked())
            self.preferences.sync()
        def previous_project(self):
            path = QFileDialog.getExistingDirectory(self, "Choose a Stemulate project", self.output.text())
            if path:
                folder = Path(path)
                if not (folder/"manifest.json").is_file() or not (folder/"stems").is_dir():
                    QMessageBox.warning(self, "Choose a project", "Select a project containing manifest.json and a stems folder.")
                else:
                    self.source.setText(str(folder))
        def reuse_project(self):
            if self.project:
                self.source.setText(str(self.project))
                self.status.setText("Previous project selected. Choose instruments and transcribe without separation.")
        def on_log(self, message):
            if message.startswith("MPS separation failed"):
                self.mps_failed = True
            if not quiet_info(message):
                self.console.appendPlainText(message)
        def on_progress(self, pct, stage, eta):
            if not self.started:
                return
            self.progress.setValue(pct)
            self.stage = stage
            self.eta = eta
            self.eta_at = time.monotonic()
            self.update_status()
        def update_status(self):
            if not self.started:
                return
            elapsed = int(time.monotonic()-self.started)
            estimate = "estimating…"
            if self.eta is not None:
                remaining = max(0, int(self.eta - (time.monotonic()-self.eta_at)))
                estimate = f"about {remaining//60}m {remaining%60:02d}s remaining" if remaining else "finishing / recalculating…"
            self.status.setText(f"{self.stage} · {elapsed//60}m {elapsed%60:02d}s elapsed · {estimate}")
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
                device = self.device.currentText()
                if device == "auto" and self.mps_failed:
                    device = "cpu"
                cfg = Config(source=Path(self.source.text()).expanduser(), output=Path(self.output.text()).expanduser(),
                    bpm=self.bpm.value(), device=device, separator=self.sep.currentText(),
                    pitch_runtime=self.runtime.currentText(), guitar=tuple(int(x) for x in self.guitar.text().split(",")),
                    bass=tuple(int(x) for x in self.bass.text().split(",")), max_fret=self.fret.value(),
                    drum_map=opt(self.map), drum_adapter=opt(self.adapter), groovee_dir=opt(self.groovee),
                    instruments=tuple(name for name, box in self.instruments.items() if box.isChecked()),
                    reuse_cache=self.cache.isChecked())
                cfg.validate()
            except Exception as exc:
                QMessageBox.warning(self, "Check settings", str(exc)); return
            self.save_preferences()
            self.project = None; self.open.setEnabled(False); self.reuse.setEnabled(False); self.table.setRowCount(0); self.console.clear()
            if device == "cpu" and self.device.currentText() == "auto":
                self.console.appendPlainText("Using CPU because MPS failed earlier in this session.")
            self.start.setEnabled(False); self.settings.setEnabled(False); self.panel.setEnabled(False)
            self.progress.setRange(0,100); self.progress.setValue(0)
            self.started = time.monotonic(); self.stage = "Preparing input"; self.eta = None; self.timer.start(); self.update_status()
            self.worker = Worker(cfg)
            self.worker.progress.connect(self.on_log)
            self.worker.measured.connect(self.on_progress)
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
            self.timer.stop(); self.started = 0.0
            self.progress.setRange(0,100); self.progress.setValue(100)
            self.open.setEnabled(True); self.reuse.setEnabled(True)
        def error(self, message):
            self.status.setText("Transcription failed. See log.")
            self.console.appendPlainText(message)
            self.timer.stop(); self.started = 0.0
            self.progress.setRange(0,100); self.progress.setValue(0)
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
                self.save_preferences()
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
