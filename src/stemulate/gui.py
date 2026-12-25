"""Desktop front end. Qt stays responsive while a QThread performs local inference."""
import sys
import time
from pathlib import Path
from .compat import default_output, migrate_settings, migrate_output_default
from .batch import discover_wavs, run_batch
from .domain import Config, GUITAR, BASS, STEMS
from .progress import decode, quiet_info
from .job_worker import run_job

def main(*, on_ready=None):
    try:
        from PySide6.QtCore import QThread, Signal, Qt, QUrl, QSettings, QTimer
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
            QFormLayout, QLabel, QLineEdit, QPushButton, QFileDialog, QComboBox, QDoubleSpinBox,
            QSpinBox, QTextBrowser, QGroupBox, QMessageBox, QProgressBar, QTableWidget,
            QTableWidgetItem, QHeaderView, QAbstractItemView, QCheckBox, QStackedWidget, QSizePolicy)
        from .preloader import SignalPreloader
    except ImportError:
        print("Install the desktop extra: pip install '.[desktop]'", file=sys.stderr)
        return 1
    import json
    from html import escape
    class Worker(QThread):
        progress = Signal(str)
        measured = Signal(int, str, object)
        succeeded = Signal(str)
        failed = Signal(str)
        batch_item = Signal(int, str, object)
        batch_finished = Signal(object)
        def __init__(self, cfg, files=None):
            super().__init__()
            self.cfg = cfg
            self.files = files
        def run(self):
            try:
                if self.files is None:
                    self.succeeded.emit(str(run_job(self.cfg, self.log)))
                else:
                    self.batch_finished.emit(run_batch(
                        self.cfg, self.files, self.log, runner=run_job,
                        progress=self.measured.emit, item_changed=self.batch_item.emit,
                        stop_requested=self.isInterruptionRequested))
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
            self.batch_projects = {}
            self.batch_output = None
            self.mps_failed = False
            self.preferences = QSettings("Stemulate", "Stemulate")
            migrate_settings(self.preferences, QSettings("StemScribe", "StemScribe"))
            migrate_output_default(self.preferences)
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
            row.addWidget(self.button("Stem folder…", self.stem_folder))
            row.addWidget(self.button("WAV batch folder…", self.batch_folder))
            row.addWidget(self.button("Previous project…", self.previous_project))
            form.addRow("Local input", row)
            self.batch = QCheckBox("Batch mode — each WAV is a separate song (not stems)")
            form.addRow("Folder interpretation", self.batch)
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
            self.stop = self.button("Stop after current file", self.stop_batch)
            self.stop.setEnabled(False); self.stop.hide()
            self.open_batch = self.button("Open batch output", self.open_batch_output)
            self.open_batch.setEnabled(False); self.open_batch.hide()
            controls.addWidget(self.start); controls.addWidget(self.stop)
            controls.addWidget(self.open); controls.addWidget(self.open_batch); controls.addWidget(self.reuse)
            self.progress = QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0); self.progress.setTextVisible(True)
            controls.addWidget(self.progress, 1)
            layout.addLayout(controls)
            self.status = QLabel("Ready · first mixed-song run may download model weights.")
            self.status.setWordWrap(True); layout.addWidget(self.status)
            self.queue = QTableWidget(0, 3)
            self.queue.setHorizontalHeaderLabels(["WAV file", "Status", "Project / error"])
            self.queue.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            self.queue.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            self.queue.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.queue.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.queue.itemSelectionChanged.connect(self.select_batch_project)
            self.queue.hide()
            layout.addWidget(self.queue, 1)
            self.table = QTableWidget(0, 4)
            self.table.setHorizontalHeaderLabels(["Stem", "Notes", "Transcription engine", "Unplaced tab notes"])
            self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.preloader = SignalPreloader()
            self.result_stack = QStackedWidget()
            self.result_stack.addWidget(self.table)
            self.result_stack.addWidget(self.preloader)
            self.result_stack.setCurrentWidget(self.table)
            # A hidden animation must not increase the idle window minimum size.
            self.result_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
            self.result_stack.setMinimumHeight(90)
            layout.addWidget(self.result_stack, 1)
            self.console = QTextBrowser(); self.console.setReadOnly(True)
            self.console.document().setMaximumBlockCount(1200); self.console.setMaximumHeight(120)
            self.console.setOpenLinks(False); self.console.setOpenExternalLinks(False)
            self.console.anchorClicked.connect(self.open_saved_path)
            layout.addWidget(self.console)
            self.main_layout = layout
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
            self.batch.setChecked(self.preferences.value("batch_mode", False, type=bool))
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
            self.preferences.setValue("batch_mode", self.batch.isChecked())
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
                    self.batch.setChecked(False)
        def reuse_project(self):
            if self.project:
                self.source.setText(str(self.project))
                self.batch.setChecked(False)
                self.status.setText("Previous project selected. Choose instruments and transcribe without separation.")
        def append_log(self, message):
            # Never interpret model diagnostics or filenames as markup.
            if message.startswith("Saved "):
                path = Path(message[len("Saved "):])
                url = QUrl.fromLocalFile(str(path.absolute())).toString(QUrl.ComponentFormattingOption.FullyEncoded)
                self.console.append('Saved <a href="' + escape(url, quote=True) + '">' + escape(str(path)) + "</a>")
            else:
                self.console.append('<span style="white-space: pre-wrap">' + escape(message).replace("\n", "<br>") + "</span>")
        def open_saved_path(self, url):
            if url.isLocalFile():
                path = Path(url.toLocalFile())
                if path.is_dir():
                    QDesktopServices.openUrl(url)
                else:
                    QMessageBox.warning(self, "Folder unavailable", f"The saved folder no longer exists: {path}")
        def on_log(self, message):
            if message.startswith("MPS separation failed"):
                self.mps_failed = True
            if not quiet_info(message):
                self.append_log(message)
        def on_progress(self, pct, stage, eta):
            if not self.started:
                return
            self.progress.setValue(pct)
            self.stage = stage
            self.preloader.advance(stage)
            self.eta = eta
            self.eta_at = time.monotonic()
            self.update_status()
        def update_status(self):
            if not self.started:
                return
            elapsed = int(time.monotonic()-self.started)
            estimate = "file-weighted progress" if self.batch_output is not None else "estimating…"
            if self.worker is not None and self.worker.isInterruptionRequested():
                estimate = "stopping after current file"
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
        def stem_folder(self):
            self.choose_source_folder(False)
        def batch_folder(self):
            self.choose_source_folder(True)
        def choose_source_folder(self, batch):
            path = QFileDialog.getExistingDirectory(self, "Choose WAV batch folder" if batch else "Choose separated stems",
                                                    self.source.text() or str(Path.home()))
            if path:
                self.source.setText(path)
                self.batch.setChecked(batch)
        def file_source(self):
            p, _ = QFileDialog.getOpenFileName(self, "Choose local audio", "", "Audio (*.wav *.mp3 *.flac *.aiff *.aif *.m4a *.ogg *.aac)")
            if p:
                self.source.setText(p)
                self.batch.setChecked(False)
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
                files = discover_wavs(cfg.source) if self.batch.isChecked() else None
            except Exception as exc:
                QMessageBox.warning(self, "Check settings", str(exc)); return
            self.save_preferences()
            self.project = None; self.open.setEnabled(False); self.reuse.setEnabled(False); self.table.setRowCount(0); self.console.clear()
            self.batch_projects = {}; self.batch_output = cfg.output if files is not None else None
            self.queue.clearSelection(); self.queue.setRowCount(0); self.queue.setVisible(files is not None)
            self.stop.setVisible(files is not None); self.stop.setEnabled(files is not None)
            self.open_batch.setVisible(files is not None); self.open_batch.setEnabled(False)
            if files is not None:
                self.queue.setRowCount(len(files))
                for index, path in enumerate(files):
                    for col, value in enumerate((path.name, "Queued", "")):
                        self.queue.setItem(index, col, QTableWidgetItem(value))
            if device == "cpu" and self.device.currentText() == "auto":
                self.append_log("Using CPU because MPS failed earlier in this session.")
            self.start.setEnabled(False); self.settings.setEnabled(False); self.panel.setEnabled(False)
            self.progress.setRange(0,100); self.progress.setValue(0)
            self.started = time.monotonic(); self.stage = "Preparing input"; self.eta = None; self.timer.start(); self.update_status()
            self.animation_lanes = (STEMS if cfg.separator == "htdemucs_6s" or (cfg.source.is_dir() and files is None)
                                    else tuple(name for name in STEMS if name not in ("guitar", "piano")))
            self.animation_selected = cfg.instruments
            self.preloader.begin(self.animation_lanes, self.animation_selected, cfg.source.is_dir() and files is None)
            self.settings.hide()
            self.result_stack.setMinimumHeight(252)
            self.result_stack.setCurrentWidget(self.preloader)
            self.console.setMaximumHeight(260)
            self.main_layout.setStretchFactor(self.console,1)
            self.preloader.start()
            self.worker = Worker(cfg, files)
            self.worker.progress.connect(self.on_log)
            self.worker.measured.connect(self.on_progress)
            self.worker.succeeded.connect(self.done)
            self.worker.failed.connect(self.error)
            self.worker.batch_item.connect(self.batch_item)
            self.worker.batch_finished.connect(self.batch_done)
            self.worker.finished.connect(self.finished)
            self.worker.start()
        def show_project(self, path):
            self.project = Path(path) if path is not None else None
            self.table.setRowCount(0)
            self.open.setEnabled(self.project is not None)
            self.reuse.setEnabled(self.project is not None and self.worker is None)
            if self.project is None:
                return
            manifest = json.loads((self.project/"manifest.json").read_text())
            for index, (name, details) in enumerate(manifest["tracks"].items()):
                self.table.insertRow(index)
                for col, value in enumerate((name, details["notes"], details["engine"], details.get("unplaced_tab_notes", "—"))):
                    self.table.setItem(index, col, QTableWidgetItem(str(value)))
        def done(self, path):
            self.show_project(path)
            self.status.setText(f"Saved: {self.project}")
            self.timer.stop(); self.started = 0.0
            self.progress.setRange(0,100); self.progress.setValue(100)
            self.open.setEnabled(True)
        def stop_batch(self):
            if self.worker is not None:
                self.worker.requestInterruption()
                self.stop.setEnabled(False)
                self.append_log("Stop requested; the active file will finish before the queue stops.")
        def batch_item(self, index, status, item):
            if status == "Running":
                self.preloader.begin(self.animation_lanes, self.animation_selected)
            self.queue.item(index, 1).setText(status)
            if item is not None:
                if item.project is not None:
                    self.batch_projects[index] = item.project
                    self.queue.item(index, 2).setText(str(item.project))
                    self.queue.item(index, 2).setToolTip(str(item.project))
                    if self.project is None:
                        self.queue.selectRow(index)
                else:
                    self.queue.item(index, 2).setText(item.error)
                    self.queue.item(index, 2).setToolTip(item.error)
            if self.queue.currentRow() == index:
                self.select_batch_project()
        def select_batch_project(self):
            self.show_project(self.batch_projects.get(self.queue.currentRow()))
        def batch_done(self, result):
            self.timer.stop(); self.started = 0.0
            self.status.setText(("Batch stopped · " if result.skipped else "Batch finished · ") + result.summary())
            self.progress.setValue(int(len(result.items)*100/result.total))
            self.open_batch.setEnabled(self.batch_output.is_dir())
            self.stop.setEnabled(False)
        def open_batch_output(self):
            if self.batch_output is not None:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.batch_output)))
        def restore_results_view(self):
            self.preloader.stop()
            self.result_stack.setCurrentWidget(self.table)
            self.result_stack.setMinimumHeight(90)
            self.console.setMaximumHeight(120)
            self.main_layout.setStretchFactor(self.console,0)
            self.settings.show()
        def error(self, message):
            self.restore_results_view()
            self.status.setText("Transcription failed. See log.")
            self.append_log(message)
            self.timer.stop(); self.started = 0.0
            self.progress.setRange(0,100); self.progress.setValue(0)
            QMessageBox.critical(self, "Transcription failed", message)
        def finished(self):
            self.restore_results_view()
            self.start.setEnabled(True); self.settings.setEnabled(True); self.panel.setEnabled(True)
            self.worker.deleteLater(); self.worker = None
            self.stop.setEnabled(False)
            self.reuse.setEnabled(self.project is not None)
        def open_output(self):
            if self.project: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project)))
        def closeEvent(self, event):
            if self.worker is not None and self.worker.isRunning():
                QMessageBox.information(self, "Transcription running", "Wait for transcription to finish before closing. In batch mode you can stop after the current file.")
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
