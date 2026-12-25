"""Desktop front end. Qt stays responsive while a QThread performs local inference."""
import sys
import time
from pathlib import Path
from .compat import default_output, migrate_settings, migrate_output_default
from .batch import discover_wavs, run_batch
from .album import detect_album, suggested_path
from .domain import Config, GUITAR, BASS, STEMS
from .progress import decode, quiet_info
from .job_worker import run_job
from .process import JobControl

def main(*, on_ready=None):
    try:
        from PySide6.QtCore import QThread, Signal, Qt, QUrl, QSettings, QTimer
        from PySide6.QtGui import QDesktopServices, QColor, QPixmap
        from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
            QFormLayout, QLabel, QLineEdit, QPushButton, QFileDialog, QComboBox, QDoubleSpinBox,
            QSpinBox, QTextBrowser, QGroupBox, QMessageBox, QProgressBar, QTableWidget,
            QTableWidgetItem, QHeaderView, QAbstractItemView, QCheckBox, QStackedWidget, QSizePolicy)
        from .preloader import SignalPreloader
        from .appearance import ICON_PATH, THEMES, app_icon, apply_theme, colors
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
        stem_ready = Signal(str,str,str)
        def __init__(self, cfg, files=None):
            super().__init__()
            self.cfg = cfg
            self.files = files
            self.control = JobControl()
        def run(self):
            try:
                if self.files is None:
                    self.succeeded.emit(str(run_job(self.cfg, self.log,control=self.control,stem_ready=self.stem_ready.emit)))
                else:
                    self.batch_finished.emit(run_batch(
                        self.cfg, self.files, self.log, runner=lambda cfg,log:run_job(cfg,log,control=self.control,stem_ready=self.stem_ready.emit),
                        before_file=self.control.wait_until_running,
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
    class AlbumWorker(QThread):
        detected = Signal(int, object)
        def __init__(self, folder, token):
            super().__init__()
            self.folder=folder
            self.token=token
        def run(self):
            try:
                files=discover_wavs(self.folder)
                result=detect_album(self.folder,files,cancelled=self.isInterruptionRequested)
                self.detected.emit(self.token,result)
            except Exception:
                self.detected.emit(self.token,None)
    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Stemulate · Local transcription")
            self.resize(1010, 860)
            self.worker = None
            self.project = None
            self.batch_projects = {}
            self.stem_paths = {}
            self.batch_output = None
            self.album_workers = set()
            self.album_token = 0
            self.album_source = None
            self.last_album_path = ""
            self.mps_failed = False
            self.preferences = QSettings("Stemulate", "Stemulate")
            migrate_settings(self.preferences, QSettings("StemScribe", "StemScribe"))
            migrate_output_default(self.preferences)
            self.started = 0.0
            self.paused_at = None
            self.paused_seconds = 0.0
            self.had_pause = False
            self.eta_at = 0.0
            self.eta = None
            self.stage = ""
            self.timer = QTimer(self)
            self.timer.setInterval(1000)
            self.timer.timeout.connect(self.update_status)
            central = QWidget()
            self.setCentralWidget(central)
            layout = QVBoxLayout(central)
            header=QHBoxLayout()
            mark=QLabel();mark.setFixedSize(62,62)
            mark.setPixmap(QPixmap(str(ICON_PATH)).scaled(62,62,Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation))
            mark.setAccessibleName("Stemulate fragmented waveform logo")
            header.addWidget(mark)
            brand=QVBoxLayout();brand.setSpacing(1)
            title=QLabel("Stemulate");title.setObjectName("brandTitle");brand.addWidget(title)
            subtitle=QLabel("Audio → stems → MIDI + guitar / bass tablature");subtitle.setObjectName("brandSubtitle");brand.addWidget(subtitle)
            header.addLayout(brand,1)
            self.theme=QComboBox();self.theme.addItems(list(THEMES));self.theme.setAccessibleName("Appearance")
            self.theme.setToolTip("Choose the Midnight or Daybreak color theme")
            header.addWidget(QLabel("Appearance"));header.addWidget(self.theme)
            layout.addLayout(header)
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
            self.album_panel = QWidget()
            album_form=QFormLayout(self.album_panel)
            album_form.setContentsMargins(0,0,0,0)
            self.album_root=QLineEdit(str(default_output()))
            album_form.addRow("Album library root",self.field(self.album_root,lambda:self.folder(self.album_root)))
            names=QHBoxLayout()
            self.album_artist=QLineEdit();self.album_artist.setPlaceholderText("Artist")
            self.album_name=QLineEdit();self.album_name.setPlaceholderText("Album")
            self.album_artist.setAccessibleName("Suggested artist");self.album_name.setAccessibleName("Suggested album")
            names.addWidget(self.album_artist);names.addWidget(self.album_name)
            self.detect_album_button=self.button("Detect again",lambda:self.refresh_album(force=True))
            names.addWidget(self.detect_album_button)
            album_form.addRow("Artist / album",names)
            suggestion=QHBoxLayout()
            self.album_preview=QLabel();self.album_preview.setObjectName("albumPreview");self.album_preview.setWordWrap(True)
            self.album_preview.setTextFormat(Qt.TextFormat.PlainText)
            self.album_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            suggestion.addWidget(self.album_preview,1)
            self.apply_album=self.button("Use suggested path",self.use_album_path)
            self.apply_album.setEnabled(False)
            suggestion.addWidget(self.apply_album)
            album_form.addRow("Suggested destination",suggestion)
            self.album_basis=QLabel();self.album_basis.setObjectName("mutedText");self.album_basis.setWordWrap(True)
            self.album_basis.setTextFormat(Qt.TextFormat.PlainText)
            album_form.addRow("",self.album_basis)
            form.addRow(self.album_panel)
            layout.addWidget(panel)
            for field in (self.album_root,self.album_artist,self.album_name):
                field.textChanged.connect(self.update_album_preview)
            self.batch.toggled.connect(self.album_mode_changed)
            self.source.textChanged.connect(self.album_source_changed)
            self.source.editingFinished.connect(self.refresh_album)
            self.album_panel.hide()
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
                checkbox = QCheckBox(name.capitalize());checkbox.setProperty("stem",name)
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
            self.start = self.button("Transcribe", self.launch);self.start.setObjectName("primaryAction")
            self.pause_job = self.button("Pause transcription",self.toggle_job_pause);self.pause_job.setObjectName("pauseAction")
            self.pause_job.setEnabled(False)
            if not JobControl.supported:
                self.pause_job.setToolTip("Transcription pause requires macOS or Linux.")
            self.open = self.button("Open output", self.open_output); self.open.setEnabled(False)
            self.reuse = self.button("Reuse these stems", self.reuse_project); self.reuse.setEnabled(False)
            self.stop = self.button("Stop after current file", self.stop_batch)
            self.stop.setEnabled(False); self.stop.hide()
            self.open_batch = self.button("Open batch output", self.open_batch_output)
            self.open_batch.setEnabled(False); self.open_batch.hide()
            controls.addWidget(self.start); controls.addWidget(self.pause_job); controls.addWidget(self.stop)
            controls.addWidget(self.open); controls.addWidget(self.open_batch); controls.addWidget(self.reuse)
            self.progress = QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0); self.progress.setTextVisible(True)
            controls.addWidget(self.progress, 1)
            layout.addLayout(controls)
            self.status = QLabel("Ready · first mixed-song run may download model weights.")
            self.status.setObjectName("jobStatus");self.status.setWordWrap(True); layout.addWidget(self.status)
            self.queue = QTableWidget(0, 3);self.queue.setAlternatingRowColors(True)
            self.queue.setHorizontalHeaderLabels(["WAV file", "Status", "Project / error"])
            self.queue.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            self.queue.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            self.queue.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.queue.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.queue.itemSelectionChanged.connect(self.select_batch_project)
            self.queue.itemDoubleClicked.connect(self.open_batch_item)
            self.queue.setToolTip("Double-click a saved row to open its project folder.")
            self.queue.hide()
            layout.addWidget(self.queue, 1)
            self.table = QTableWidget(0, 4);self.table.setAlternatingRowColors(True)
            self.table.setHorizontalHeaderLabels(["Stem", "Notes", "Transcription engine", "Unplaced tab notes"])
            self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.itemDoubleClicked.connect(lambda _: self.open_output())
            self.table.setToolTip("Double-click a result to open the saved project folder.")
            self.preloader = SignalPreloader()
            self.preloader.canvas.activated.connect(self.reveal_stem)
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
            warning.setObjectName("mutedText");warning.setWordWrap(True); layout.addWidget(warning)
            self.restore_preferences()
            self.album_mode_changed(self.batch.isChecked())
            self.theme.currentTextChanged.connect(self.change_theme)
            self.change_theme(self.theme.currentText())
        def change_theme(self,name):
            apply_theme(QApplication.instance(),name)
            self.preferences.setValue("appearance",name)
            c=colors(name)
            self.console.document().setDefaultStyleSheet("a { color: "+c["link"]+"; }")
            for index in range(self.table.rowCount()):
                item=self.table.item(index,0)
                if item and item.text() in c["stems"]:
                    item.setForeground(QColor(c["stems"][item.text()]))
            for index in range(self.queue.rowCount()):
                self.color_queue(index)
        def color_queue(self,index):
            item=self.queue.item(index,1)
            if item:
                c=colors(self.theme.currentText())
                hue={"Saved":c["filled"],"Failed":c["error"],"Running":c["accent"],"Not processed":c["warning"]}.get(item.text(),c["secondary"])
                item.setForeground(QColor(hue))
        def restore_preferences(self):
            for key, edit in (("source", self.source), ("output", self.output), ("guitar", self.guitar),
                              ("bass", self.bass), ("map", self.map), ("adapter", self.adapter), ("groovee", self.groovee)):
                edit.setText(self.preferences.value(key, edit.text(), type=str))
            for key, combo in (("separator", self.sep), ("device", self.device), ("runtime", self.runtime)):
                value = self.preferences.value(key, combo.currentText(), type=str)
                if combo.findText(value) >= 0:
                    combo.setCurrentText(value)
            appearance=self.preferences.value("appearance","Midnight",type=str)
            if self.theme.findText(appearance)>=0:self.theme.setCurrentText(appearance)
            self.bpm.setValue(self.preferences.value("bpm", 120.0, type=float))
            self.fret.setValue(self.preferences.value("max_fret", 24, type=int))
            self.cache.setChecked(self.preferences.value("reuse_cache", True, type=bool))
            self.album_root.setText(self.preferences.value("album_root",self.album_root.text(),type=str))
            self.last_album_path=self.preferences.value("last_album_path","",type=str)
            self.batch.setChecked(self.preferences.value("batch_mode", False, type=bool))
            for name, checkbox in self.instruments.items():
                checkbox.setChecked(self.preferences.value(f"instruments/{name}", True, type=bool))
        def save_preferences(self):
            for key, edit in (("source", self.source), ("output", self.output), ("guitar", self.guitar),
                              ("bass", self.bass), ("map", self.map), ("adapter", self.adapter), ("groovee", self.groovee)):
                self.preferences.setValue(key, edit.text())
            for key, combo in (("separator", self.sep), ("device", self.device), ("runtime", self.runtime)):
                self.preferences.setValue(key, combo.currentText())
            self.preferences.setValue("appearance",self.theme.currentText())
            self.preferences.setValue("bpm", self.bpm.value())
            self.preferences.setValue("max_fret", self.fret.value())
            self.preferences.setValue("reuse_cache", self.cache.isChecked())
            self.preferences.setValue("batch_mode", self.batch.isChecked())
            self.preferences.setValue("album_root",self.album_root.text())
            self.preferences.setValue("last_album_path",self.last_album_path)
            for name, checkbox in self.instruments.items():
                self.preferences.setValue(f"instruments/{name}", checkbox.isChecked())
            self.preferences.sync()
        def album_mode_changed(self,enabled):
            self.album_panel.setVisible(enabled)
            if enabled:
                self.refresh_album()
            else:
                self.cancel_album_detection()
        def cancel_album_detection(self):
            self.album_token+=1
            self.album_source=None
            for worker in tuple(self.album_workers):
                worker.requestInterruption()
        def album_source_changed(self,_text):
            if self.batch.isChecked():
                self.cancel_album_detection()
                self.album_artist.clear();self.album_name.clear()
                self.album_basis.setText("Select a WAV folder or finish editing its path.")
                self.album_artist.setEnabled(True);self.album_name.setEnabled(True)
                self.detect_album_button.setEnabled(True)
        def refresh_album(self,force=False):
            if not self.batch.isChecked():
                return
            text=self.source.text().strip()
            if not text or not Path(text).expanduser().is_dir():
                self.album_basis.setText("Choose an existing WAV batch folder.")
                return
            folder=Path(text).expanduser()
            if not force and folder==self.album_source:
                return
            self.cancel_album_detection()
            self.album_source=folder
            self.album_artist.clear();self.album_name.clear()
            self.album_artist.setEnabled(False);self.album_name.setEnabled(False)
            self.detect_album_button.setEnabled(False)
            self.album_basis.setText("Checking local WAV metadata and folder names…")
            worker=AlbumWorker(folder,self.album_token)
            self.album_workers.add(worker)
            worker.detected.connect(self.album_detected)
            worker.finished.connect(self.album_worker_finished)
            worker.start()
        def album_worker_finished(self):
            worker=self.sender()
            self.album_workers.discard(worker)
            worker.deleteLater()
        def album_detected(self,token,result):
            if token!=self.album_token or not self.batch.isChecked():
                return
            self.album_artist.setEnabled(True);self.album_name.setEnabled(True)
            self.detect_album_button.setEnabled(True)
            if result is None:
                self.album_basis.setText("No WAV folder detected. Enter artist and album manually.")
            else:
                self.album_artist.setText(result.artist)
                self.album_name.setText(result.album)
                self.album_basis.setText("Detected from: "+result.basis+(". "+" ".join(result.warnings) if result.warnings else ""))
            self.update_album_preview()
            # Only prefill an untouched root or a previous accepted suggestion.
            # Never replace a manually chosen output or change a running job.
            if (result is not None and not result.warnings and self.worker is None
                    and self.output.text() in (self.album_root.text(),str(default_output()),self.last_album_path)
                    and self.output.text()):
                self.use_album_path()
        def update_album_preview(self):
            path=suggested_path(self.album_root.text(),self.album_artist.text(),self.album_name.text())
            self.album_preview.setText(str(path) if path else "Enter an artist and album to suggest a destination.")
            self.apply_album.setEnabled(path is not None)
        def use_album_path(self):
            path=suggested_path(self.album_root.text(),self.album_artist.text(),self.album_name.text())
            if path is not None:
                self.output.setText(str(path))
                self.last_album_path=str(path)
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
            now=self.paused_at if self.paused_at is not None else time.monotonic()
            elapsed = max(0,int(now-self.started-self.paused_seconds))
            estimate = "file-weighted progress" if self.batch_output is not None else "estimating…"
            if self.worker is not None and self.worker.isInterruptionRequested():
                estimate = "stopping after current file"
            if self.had_pause and self.batch_output is None:
                estimate="ETA unavailable after pause"
            if self.eta is not None and not self.had_pause:
                remaining = max(0, int(self.eta - (time.monotonic()-self.eta_at)))
                estimate = f"about {remaining//60}m {remaining%60:02d}s remaining" if remaining else "finishing / recalculating…"
            if self.paused_at is not None:
                self.status.setText(f"Paused · {self.stage} · {elapsed//60}m {elapsed%60:02d}s active elapsed")
            else:
                self.status.setText(f"{self.stage} · {elapsed//60}m {elapsed%60:02d}s active elapsed · {estimate}")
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
                if batch:self.refresh_album()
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
            self.stem_paths = {}
            self.batch_projects = {}; self.batch_output = cfg.output if files is not None else None
            self.queue.clearSelection(); self.queue.setRowCount(0); self.queue.setVisible(files is not None)
            self.stop.setVisible(files is not None); self.stop.setEnabled(files is not None)
            self.open_batch.setVisible(files is not None); self.open_batch.setEnabled(False)
            if files is not None:
                self.queue.setRowCount(len(files))
                for index, path in enumerate(files):
                    for col, value in enumerate((path.name, "Queued", "")):
                        self.queue.setItem(index, col, QTableWidgetItem(value))
                    self.color_queue(index)
            if device == "cpu" and self.device.currentText() == "auto":
                self.append_log("Using CPU because MPS failed earlier in this session.")
            self.start.setEnabled(False); self.settings.setEnabled(False); self.panel.setEnabled(False)
            self.progress.setRange(0,100); self.progress.setValue(0)
            self.paused_at=None;self.paused_seconds=0.0;self.had_pause=False
            self.pause_job.setText("Pause transcription");self.pause_job.setEnabled(JobControl.supported)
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
            self.worker.stem_ready.connect(self.record_stem)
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
                if name in colors(self.theme.currentText())["stems"]:
                    self.table.item(index,0).setForeground(QColor(colors(self.theme.currentText())["stems"][name]))
        def done(self, path):
            self.show_project(path)
            self.status.setText(f"Saved: {self.project}")
            self.timer.stop(); self.started = 0.0
            self.progress.setRange(0,100); self.progress.setValue(100)
            self.open.setEnabled(True)
        def toggle_job_pause(self):
            if self.worker is None or not self.worker.isRunning():
                return
            try:
                if self.worker.control.paused:
                    self.worker.control.resume()
                    if self.paused_at is not None:
                        self.paused_seconds+=time.monotonic()-self.paused_at
                    self.paused_at=None
                    self.pause_job.setText("Pause transcription")
                    self.preloader.start()
                    self.append_log("Transcription resumed.")
                else:
                    self.worker.control.pause()
                    self.paused_at=time.monotonic()
                    self.had_pause=True
                    self.pause_job.setText("Resume transcription")
                    self.preloader.stop()
                    self.append_log("Transcription paused. Active worker processes suspended.")
                self.update_status()
            except (OSError,RuntimeError) as exc:
                QMessageBox.warning(self,"Could not change transcription state",str(exc))
        def stop_batch(self):
            if self.worker is not None:
                self.worker.requestInterruption()
                if self.worker.control.paused:
                    self.toggle_job_pause()
                self.stop.setEnabled(False)
                self.append_log("Stop requested; the active file will finish before the queue stops.")
        def record_stem(self,name,staged,published):
            if name in STEMS:
                self.stem_paths[name]=(Path(staged),Path(published))
        def reveal_stem(self,name):
            if name not in self.preloader.state.completed:
                return
            paths=self.stem_paths.get(name,())
            # Prefer the final stable location when the atomic publish has occurred.
            path=next((p for p in reversed(paths) if p.is_file() and p.name==name+".wav"),None)
            if path is None:
                self.append_log("Stem location is being finalized or no longer available. Try Open output after saving.")
                return
            if sys.platform=="darwin":
                import subprocess
                try:
                    subprocess.Popen(["/usr/bin/open","-R",str(path)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                except OSError as exc:
                    QMessageBox.warning(self,"Could not reveal stem",str(exc))
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        def batch_item(self, index, status, item):
            if status == "Running":
                self.stem_paths = {}
                self.preloader.begin(self.animation_lanes, self.animation_selected)
            self.queue.item(index, 1).setText(status)
            self.color_queue(index)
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
        def open_batch_item(self,item):
            path=self.batch_projects.get(item.row())
            if path is not None:
                self.open_saved_path(QUrl.fromLocalFile(str(path.absolute())))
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
            self.pause_job.setEnabled(False)
            self.pause_job.setText("Pause transcription")
            self.paused_at=None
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
            if self.project: self.open_saved_path(QUrl.fromLocalFile(str(self.project.absolute())))
        def closeEvent(self, event):
            if self.worker is not None and self.worker.isRunning():
                QMessageBox.information(self, "Transcription running", "Resume any paused transcription and wait for it to finish before closing. In batch mode you can stop after the current file.")
                event.ignore()
            else:
                self.cancel_album_detection()
                for worker in tuple(self.album_workers):
                    if worker.isRunning() and not worker.wait(3000):
                        QMessageBox.information(self,"Checking metadata","Please wait for the local metadata reader to finish.")
                        event.ignore()
                        return
                self.save_preferences()
                event.accept()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Stemulate")
    app.setApplicationDisplayName("Stemulate")
    app.setWindowIcon(app_icon())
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
