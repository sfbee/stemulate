"""Desktop front end. Qt stays responsive while a QThread performs local inference."""
import os
import sys
import time
from pathlib import Path
from .compat import default_output, migrate_settings, migrate_output_default
from .batch import discover_wavs, run_batch
from .album import detect_album, suggested_path
from .domain import Config, STEMS
from .tunings import BASS_PRESETS, GUITAR_PRESETS, format_tuning, parse_tuning
from .progress import decode, quiet_info
from .job_worker import run_job
from .process import JobControl

def main(*, on_ready=None):
    try:
        from PySide6.QtCore import QThread, Signal, Qt, QUrl, QSettings, QTimer, QSignalBlocker
        from PySide6.QtGui import QDesktopServices, QColor, QPixmap
        from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
            QFormLayout, QGridLayout, QLabel, QLineEdit, QPushButton, QFileDialog, QComboBox, QDoubleSpinBox,
            QSpinBox, QTextBrowser, QGroupBox, QMessageBox, QProgressBar, QTableWidget,
            QTableWidgetItem, QHeaderView, QAbstractItemView, QCheckBox, QStackedWidget, QSizePolicy,
            QDialog, QMenu)
        from .sections import export_sections, next_section_folder
        from .preloader import SignalPreloader
        from .appearance import ICON_PATH, THEMES, app_icon, apply_theme, colors
    except ImportError:
        print("Install the desktop extra: pip install '.[desktop]'", file=sys.stderr)
        return 1
    import json
    from html import escape
    class TuningRow:
        def __init__(self, instrument, presets, detect):
            self.instrument = instrument
            self.tunings = list(presets.values())
            self.preset = QComboBox()
            self.preset.setAccessibleName(f"{instrument.capitalize()} tuning preset")
            self.preset.addItems(list(presets))
            self.preset.addItem("Custom")
            self.edit = QLineEdit()
            self.edit.setAccessibleName(f"{instrument.capitalize()} musical notes")
            self.edit.setPlaceholderText("E2 A2 D3 …")
            self.edit.setToolTip("Enter strings low to high. Separate with spaces or commas. C4 = MIDI 60.")
            self.midi = QLineEdit()
            self.midi.setAccessibleName(f"{instrument.capitalize()} MIDI notes")
            self.midi.setPlaceholderText("40, 45, 50, …")
            self.midi.setToolTip("Enter MIDI numbers from 0 to 127, low to high.")
            self.detect = QPushButton("Detect tuning")
            self.detect.setAccessibleName(f"Detect {instrument} tuning")
            self.detect.setToolTip(f"Suggest a {instrument} preset from the lowest recurring pitch.")
            self.detect.clicked.connect(detect)
            self.preset.activated.connect(self.select_preset)
            self.edit.textChanged.connect(lambda text: self.sync(text, self.midi))
            self.midi.textChanged.connect(lambda text: self.sync(text, self.edit))
            self.edit.editingFinished.connect(self.normalize_fields)
            self.midi.editingFinished.connect(self.normalize_fields)
            self.select_preset(0)

        def select_preset(self, index):
            if index == len(self.tunings):
                self.edit.setFocus()
                self.edit.selectAll()
            else:
                self.set_pitches(self.tunings[index])

        def set_pitches(self, pitches):
            with QSignalBlocker(self.edit):
                self.edit.setText(format_tuning(pitches))
            self.sync(self.edit.text(), self.midi)

        def normalize_fields(self):
            if self.edit.text() and self.midi.text():
                self.set_pitches(parse_tuning(self.edit.text(), self.instrument))

        def sync(self, text, target):
            try:
                pitches = parse_tuning(text, self.instrument)
            except ValueError:
                self.preset.setCurrentIndex(len(self.tunings))
                with QSignalBlocker(target):
                    target.clear()
                return
            index = self.tunings.index(pitches) if pitches in self.tunings else len(self.tunings)
            self.preset.setCurrentIndex(index)
            with QSignalBlocker(target):
                target.setText(format_tuning(pitches) if target is self.edit else ", ".join(map(str, pitches)))

        def restore(self, value):
            try:
                self.set_pitches(parse_tuning(value, self.instrument))
            except ValueError:
                self.edit.setText(value)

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
    class AnalysisWorker(QThread):
        detected = Signal(str, object)
        failed = Signal(str)

        def __init__(self, cfg, mode, instrument):
            super().__init__()
            self.cfg = cfg
            self.mode = mode
            self.instrument = instrument

        def run(self):
            from .analysis import analyze
            try:
                self.detected.emit(*analyze(self.cfg, self.mode, instrument=self.instrument))
            except Exception as exc:
                self.failed.emit(str(exc))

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
    class SectionWorker(QThread):
        exported = Signal(str)
        failed = Signal(str)

        def run(self):
            try:
                if "live_project" in self.options:
                    from .ableton import export_project_set
                    output = export_project_set(self.options["live_project"], midi=self.options["midi"])
                elif "folder" in self.options:
                    from .ableton import export_ableton_set
                    output = export_ableton_set(**self.options)
                else:
                    output = export_sections(**self.options)
                    if self.options.get("live_template"):
                        output = output / ("Stemulate-MIDI.als" if self.options["live_midi"] else "Stemulate.als")
            except Exception as error:
                self.failed.emit(str(error))
            else:
                self.exported.emit(str(output))

    class NoteDialog(QDialog):
        def __init__(self, parent, name, notes):
            super().__init__(parent)
            self.setWindowTitle(f"{name.capitalize()} notes")
            self.resize(560, 420)
            self.notes = notes
            self.sink = None
            layout = QVBoxLayout(self)
            self.table = QTableWidget(len(notes), 5)
            self.table.setHorizontalHeaderLabels(["Start (s)", "Duration (s)", "Note", "MIDI", "Velocity"])
            self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.table.customContextMenuRequested.connect(self.note_menu)
            for index, note in enumerate(notes):
                values = (f"{note.start:.3f}", f"{note.end - note.start:.3f}",
                          format_tuning([note.pitch]), note.pitch, note.velocity)
                for col, value in enumerate(values):
                    self.table.setItem(index, col, QTableWidgetItem(str(value)))
            self.table.selectRow(0)
            layout.addWidget(self.table)
            self.status = QLabel("Right-click a note to play its pitch.")
            layout.addWidget(self.status)
            self.finished.connect(self.stop_note)

        def note_menu(self, position):
            index = self.table.indexAt(position)
            if not index.isValid():
                return
            self.table.selectRow(index.row())
            menu = QMenu(self)
            play = menu.addAction("Play note")
            if menu.exec(self.table.viewport().mapToGlobal(position)) == play:
                self.play_note(index.row())
            menu.deleteLater()

        def stop_note(self):
            if self.sink is not None:
                self.sink.stop()
                self.sink.deleteLater()
                self.sink = None

        def play_note(self, index):
            from .audition import note_pcm
            from PySide6.QtCore import QBuffer, QIODevice
            from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices
            self.stop_note()
            device = QMediaDevices.defaultAudioOutput()
            if device.isNull():
                self.status.setText("No audio output device available.")
                return
            fmt = device.preferredFormat()
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if not device.isFormatSupported(fmt):
                self.status.setText("The audio device does not support the preview format.")
                return
            note = self.notes[index]
            self.sink = QAudioSink(device, fmt, self)
            self.buffer = QBuffer(self.sink)
            self.buffer.setData(note_pcm(note, fmt.sampleRate(), fmt.channelCount()))
            self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            self.sink.start(self.buffer)
            if self.sink.error() != QAudio.Error.NoError:
                self.status.setText("Unable to play the note on the current audio device.")
                return
            self.status.setText(f"{format_tuning([note.pitch])} · MIDI {note.pitch}")

    class SectionDialog(QDialog):
        def __init__(self, parent):
            super().__init__(parent)
            self.setWindowTitle("Deconstruct song")
            self.resize(720, 390)
            self.worker = SectionWorker(self)
            self.worker.exported.connect(self.exported)
            self.worker.failed.connect(self.show_error)
            self.worker.finished.connect(self.enable_controls)
            layout = QVBoxLayout(self)
            self.settings = QWidget()
            form = QFormLayout(self.settings)
            self.project = QLineEdit()
            self.output = QLineEdit()
            self.bpm = QDoubleSpinBox()
            self.bpm.setRange(20, 300)
            self.bpm.setDecimals(3)
            self.mode = QComboBox()
            self.mode.addItems(["Automatic sections", "Fixed bars", "Markers file"])
            self.bars = QSpinBox()
            self.bars.setRange(1, 1024)
            self.bars.setValue(4)
            self.markers = QLineEdit()
            form.addRow("Project or stems", parent.field(self.project, self.choose_project))
            self.key_label = QLabel()
            tempo_row = QHBoxLayout()
            tempo_row.addWidget(self.bpm)
            tempo_row.addWidget(self.key_label)
            form.addRow("Tempo (4/4)", tempo_row)
            form.addRow("Split by", self.mode)
            form.addRow("Bars per clip", self.bars)
            self.marker_row = parent.field(self.markers, lambda: parent.json_file(self.markers))
            form.addRow("Markers JSON", self.marker_row)
            form.addRow("Output folder", parent.field(self.output, self.choose_output))
            self.live_format = QComboBox()
            self.live_format.addItem("Audio clips", False)
            self.live_format.addItem("MIDI clips only", True)
            form.addRow("Ableton Live Set", self.live_format)
            self.live_format.currentIndexChanged.connect(self.update_destination)
            self.destination = QLabel()
            self.destination.setWordWrap(True)
            form.addRow(self.destination)
            self.output.textChanged.connect(self.update_destination)
            self.mode.currentIndexChanged.connect(self.change_mode)
            self.change_mode(0)
            layout.addWidget(self.settings)
            self.status = QLabel()
            self.status.setTextFormat(Qt.TextFormat.PlainText)
            self.status.setWordWrap(True)
            layout.addWidget(self.status)
            buttons = QHBoxLayout()
            self.start = parent.button("Export clips", self.export)
            self.open_button = parent.button("Open folder", self.open_clips)
            self.open_button.setEnabled(False)
            buttons.addWidget(self.start)
            self.live_button = parent.button("Export Ableton Live Set", self.export_live)
            buttons.addWidget(self.live_button)
            self.open_set = parent.button("Open Live Set", self.open_live_set)
            self.open_set.setEnabled(False)
            buttons.addWidget(self.open_set)
            buttons.addWidget(self.open_button)
            layout.addLayout(buttons)
            self.project.textChanged.connect(self.load_project)
            source = Path(parent.source.text()).expanduser()
            if parent.project or (parent.source.text() and source.is_dir()):
                self.project.setText(str(parent.project or source))
            else:
                self.bpm.setValue(parent.bpm.value())
                self.status.setText("Choose a project or a folder of named WAV or MIDI stems.")

        def choose_project(self):
            parent = self.parent()
            folder = QFileDialog.getExistingDirectory(
                self, "Choose project or stems", self.project.text() or parent.output.text())
            if folder:
                self.project.setText(folder)

        def choose_output(self):
            current = Path(self.output.text().strip()).expanduser()
            start = current if current.is_dir() else current.parent
            folder = QFileDialog.getExistingDirectory(
                self, "Choose output location or existing section clips", str(start))
            if folder:
                path = Path(folder)
                if not (path / "arrangement.json").is_file():
                    path = next_section_folder(path)
                self.output.setText(str(path))

        def update_destination(self):
            folder = Path(self.output.text().strip()).expanduser()
            if (folder / "arrangement.json").is_file():
                self.show_key(folder / "arrangement.json")
            if self.live_format.currentData():
                self.destination.setText("The set uses section MIDI files only. Assign instruments in Live to hear the tracks.")
                return
            if self.output.text().strip() and (folder / "arrangement.json").is_file():
                self.destination.setText("Live Set export will use the clips and scene names in this folder.")
            else:
                self.destination.setText("Live Set export creates the clips and set together in a new folder.")

        def show_key(self, metadata):
            try:
                key = json.loads(metadata.read_text(encoding="utf-8")).get("key")
                self.key_label.setText(f"Estimated key · {key['name']}" if key else "Key undetermined")
            except (OSError, ValueError, KeyError, TypeError):
                self.key_label.clear()

        def load_project(self, path):
            self.output.clear()
            self.key_label.clear()
            self.bpm.setValue(self.parent().bpm.value())
            if not path.strip():
                return
            folder = Path(path).expanduser()
            if (folder / "arrangement.json").is_file():
                self.output.setText(str(folder))
                self.status.setText("Export a Live Set from these section clips.")
                return
            try:
                project = folder.parent if folder.name == "midi" else folder
                self.show_key(project / "manifest.json")
                manifest = json.loads((project / "manifest.json").read_text(encoding="utf-8"))
                if manifest.get("stem_format") == "midi":
                    self.live_format.setCurrentIndex(1)
                bpm = manifest["bpm"]
                if 20 <= bpm <= 300:
                    self.bpm.setValue(bpm)
            except (OSError, ValueError, KeyError, TypeError):
                pass
            if any((folder / f"{name}.mid").is_file() for name in STEMS):
                self.live_format.setCurrentIndex(1)
            self.output.setText(str(next_section_folder(folder)))
            self.status.setText("Check the tempo. The grid starts at the first downbeat at time zero.")

        def change_mode(self, index):
            form = self.settings.layout()
            form.setRowVisible(self.bars, index == 1)
            form.setRowVisible(self.marker_row, index == 2)

        def export(self, *, live_template=None):
            mode = self.mode.currentIndex()
            if not self.project.text().strip() or not self.output.text().strip():
                self.status.setText("Choose a project and a new output folder.")
                return
            if mode == 2 and not self.markers.text().strip():
                self.status.setText("Choose a markers JSON file.")
                return
            output = Path(self.output.text().strip()).expanduser()
            if output.is_dir():
                output = next_section_folder(output.parent if (output / "arrangement.json").is_file() else output)
                self.output.setText(str(output))
            self.worker.options = dict(
                project=self.project.text(), output=output, bpm=self.bpm.value(), live_template=live_template,
                live_midi=self.live_format.currentData(),
                bars_per_clip=self.bars.value() if mode == 1 else None,
                markers=Path(self.markers.text()).expanduser() if mode == 2 else None)
            self.start_export("Exporting clips and Ableton Live Set…" if live_template else "Exporting clips…")

        def export_live(self):
            from .ableton import default_live_template
            folder = self.output.text().strip()
            if not folder:
                self.status.setText("Choose an output folder.")
                return
            try:
                template = default_live_template()
            except ValueError:
                template, _ = QFileDialog.getOpenFileName(
                    self, "Choose Live 12 DefaultLiveSet.als", "", "Live Set (*.als)")
                if not template:
                    return
            if (Path(folder).expanduser() / "arrangement.json").is_file():
                self.worker.options = dict(folder=folder, template=template, midi=self.live_format.currentData())
                self.start_export("Exporting Ableton Live Set…")
            else:
                self.export(live_template=template)

        def start_export(self, message):
            self.settings.setEnabled(False)
            self.start.setEnabled(False)
            self.live_button.setEnabled(False)
            self.open_button.setEnabled(False)
            self.open_set.setEnabled(False)
            self.status.setText(message)
            self.worker.start()

        def exported(self, output):
            if Path(output).suffix == ".als":
                self.saved = str(Path(output).parent)
                self.set_path = output
                self.open_set.setEnabled(True)
                self.status.setText(f"Ableton Live Set saved at {output}")
            else:
                self.saved = output
                self.status.setText(f"Clips saved in {output}")
            self.open_button.setEnabled(True)
            self.update_destination()

        def open_live_set(self):
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(self.set_path)):
                self.status.setText(f"Open this file in Ableton Live 12 manually. {self.set_path}")

        def open_clips(self):
            self.parent().open_saved_path(QUrl.fromLocalFile(self.saved))

        def show_error(self, message):
            self.status.setText(message)

        def enable_controls(self):
            self.settings.setEnabled(True)
            self.start.setEnabled(True)
            self.live_button.setEnabled(True)

        def reject(self):
            if not self.worker.isRunning():
                super().reject()

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(os.environ.get("STEMULATE_BUILD_NAME", "Stemulate · Local transcription"))
            self.resize(1010, 860)
            self.worker = None
            self.project = None
            self.batch_projects = {}
            self.stem_paths = {}
            self.batch_output = None
            self.album_workers = set()
            self.analysis_worker = None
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
            self.deconstruct = self.button("Deconstruct song", self.deconstruct_song)
            header.addWidget(self.deconstruct)
            self.section_dialog = None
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
            self.detect_pitch = self.button("Detect Pitch", lambda: self.analyze_input("pitch"))
            self.detect_pitch.setToolTip("Estimate dominant pitch and key before transcribing.")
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
            self.settings.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            form = QFormLayout(self.settings)
            self.bpm = QDoubleSpinBox()
            self.bpm.setRange(20, 300); self.bpm.setValue(120); self.bpm.setSuffix(" BPM")
            self.bpm.setDecimals(2)
            self.fallback_bpm = QDoubleSpinBox()
            self.fallback_bpm.setRange(20, 300)
            self.fallback_bpm.setDecimals(2)
            self.fallback_bpm.setValue(120)
            self.fallback_bpm.setSuffix(" BPM")
            self.auto_bpm = QCheckBox()
            self.auto_bpm.setToolTip("Uses the fallback tempo in Advanced settings if no clear pulse is found.")
            self.detect_tempo = self.button("Detect now", lambda: self.analyze_input("tempo"))
            self.detect_tempo.setAccessibleName("Detect tempo now")
            self.detect_tempo.setToolTip("Estimate BPM from the mix or drum stem.")
            self.sep = QComboBox(); self.sep.addItems(["htdemucs_6s", "htdemucs"])
            self.device = QComboBox(); self.device.addItems(["auto", "cpu", "mps"])
            self.runtime = QComboBox(); self.runtime.addItems(["cpu", "auto"])
            self.guitar_tuning = TuningRow("guitar", GUITAR_PRESETS, lambda: self.analyze_input("tuning", "guitar"))
            self.bass_tuning = TuningRow("bass", BASS_PRESETS, lambda: self.analyze_input("tuning", "bass"))
            self.tuning_panel = QWidget()
            grid = QGridLayout(self.tuning_panel)
            grid.setContentsMargins(0, 0, 0, 0)
            self.key_label = QLabel()
            self.key_label.setTextFormat(Qt.TextFormat.PlainText)
            self.key_label.setAccessibleName("Project pitch")
            grid.addWidget(QLabel("Project pitch"), 0, 0)
            grid.addWidget(self.key_label, 0, 1, 1, 3)
            grid.addWidget(self.detect_pitch, 0, 4)
            for col, title in enumerate(("Preset", "Musical notes", "MIDI notes"), 1):
                label = QLabel(title)
                label.setObjectName("mutedText")
                grid.addWidget(label, 1, col)
            for index, row in enumerate((self.guitar_tuning, self.bass_tuning), 2):
                grid.addWidget(QLabel(f"{row.instrument.capitalize()} tuning"), index, 0)
                grid.addWidget(row.preset, index, 1)
                grid.addWidget(row.edit, index, 2)
                grid.addWidget(row.midi, index, 3)
                grid.addWidget(row.detect, index, 4)
            grid.setColumnStretch(2, 1)
            grid.setColumnStretch(3, 1)
            self.guitar = self.guitar_tuning.edit
            self.bass = self.bass_tuning.edit
            self.fret = QSpinBox(); self.fret.setRange(1,36); self.fret.setValue(24)
            self.limit_playable_range = QCheckBox("Limit MIDI to playable range")
            self.limit_playable_range.setToolTip("Exclude guitar and bass notes that cannot be played with the tuning and maximum fret.")
            self.pitch_sensitivity = QComboBox()
            self.pitch_sensitivity.addItem("Standard", "standard")
            self.pitch_sensitivity.addItem("Low · fewer notes", "low")
            self.pitch_sensitivity.addItem("High · more notes", "high")
            self.single_note_bass = QCheckBox("Single-note bass")
            self.single_note_bass.setChecked(True)
            self.single_note_bass.setToolTip("Choose one bass pitch at a time. Turn off for chords or layered bass.")
            self.stem_format = QComboBox()
            self.stem_format.addItem("WAV + MIDI", "both")
            self.stem_format.addItem("WAV stems only", "wav")
            self.stem_format.addItem("MIDI stems only", "midi")
            form.addRow("Export stems", self.stem_format)
            tempo = QHBoxLayout()
            tempo.addWidget(self.auto_bpm)
            tempo.addWidget(self.detect_tempo, 0, Qt.AlignmentFlag.AlignLeft)
            tempo.addWidget(self.bpm)
            tempo.addStretch(1)
            form.addRow("MIDI tempo", tempo)
            self.auto_bpm.toggled.connect(self.update_tempo_label)
            self.fallback_bpm.valueChanged.connect(self.update_tempo_label)
            self.update_tempo_label()
            instruments = QHBoxLayout()
            self.instruments = {}
            for name in STEMS:
                checkbox = QCheckBox(name.capitalize());checkbox.setProperty("stem",name)
                checkbox.setChecked(True)
                self.instruments[name] = checkbox
                checkbox.toggled.connect(self.clear_project_pitch)
                instruments.addWidget(checkbox)
            form.addRow("Instruments", instruments)
            self.cache = QCheckBox("Reuse cached separation for matching audio and model")
            self.cache.setChecked(True)
            form.addRow(self.tuning_panel)
            self.source.textChanged.connect(self.clear_project_pitch)
            self.advanced = QCheckBox("Advanced settings")
            form.addRow(self.advanced)
            self.advanced_panel = QWidget()
            form.addRow(self.advanced_panel)
            form = QFormLayout(self.advanced_panel)
            form.setContentsMargins(0, 0, 0, 0)
            self.stem_layout = QComboBox()
            self.stem_layout.addItem("Whole song", False)
            self.stem_layout.addItem("Song sections", True)
            self.stem_layout.setToolTip("Song sections also saves automatically split clips for the selected instruments.")
            form.addRow("Stem layout", self.stem_layout)
            self.stem_layout.currentIndexChanged.connect(self.update_stem_format)
            form.addRow("Fallback tempo", self.fallback_bpm)
            form.addRow("Separation model", self.sep)
            form.addRow("Separation device", self.device)
            form.addRow("Pitch runtime", self.runtime)
            pitch_row = QHBoxLayout()
            pitch_row.addWidget(self.pitch_sensitivity)
            pitch_row.addWidget(self.single_note_bass)
            form.addRow("Pitch sensitivity", pitch_row)
            form.addRow("Stem cache", self.cache)
            fret_row = QHBoxLayout()
            fret_row.addWidget(self.fret)
            fret_row.addWidget(self.limit_playable_range)
            form.addRow("Maximum fret", fret_row)
            self.map = QLineEdit(); self.map.setPlaceholderText("Default General MIDI")
            self.adapter = QLineEdit(); self.adapter.setPlaceholderText("Default experimental drum estimator")
            self.groovee = QLineEdit(); self.groovee.setPlaceholderText("Optional existing MIDI import folder")
            form.addRow("Drum map JSON", self.field(self.map, lambda: self.json_file(self.map)))
            form.addRow("Trusted drum adapter JSON", self.field(self.adapter, lambda: self.json_file(self.adapter)))
            form.addRow("Groovee folder", self.field(self.groovee, lambda: self.folder(self.groovee)))
            self.advanced_panel.hide()
            self.advanced.toggled.connect(self.toggle_advanced)
            layout.addWidget(self.settings)
            self.panel = panel
            controls = QHBoxLayout()
            self.start = self.button("Transcribe", self.launch);self.start.setObjectName("primaryAction")
            self.stem_format.currentIndexChanged.connect(self.update_stem_format)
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
            self.live_worker = SectionWorker(self)
            self.live_worker.exported.connect(self.live_exported)
            self.live_worker.failed.connect(self.status.setText)
            self.live_worker.finished.connect(self.enable_live_actions)
            self.live_actions = QWidget()
            actions = QHBoxLayout(self.live_actions)
            actions.setContentsMargins(0, 0, 0, 0)
            actions.addWidget(QLabel("Generate Ableton Set"))
            self.live_wav = self.button("WAV", lambda: self.generate_live_set(False))
            self.live_midi = self.button("MIDI", lambda: self.generate_live_set(True))
            actions.addWidget(self.live_wav)
            actions.addWidget(self.live_midi)
            self.open_live = self.button("Open Live Set", self.open_generated_set)
            self.open_live.hide()
            actions.addWidget(self.open_live)
            actions.addStretch()
            self.view_notes = self.button("View notes", self.show_notes)
            actions.addWidget(self.view_notes)
            self.live_actions.hide()
            layout.addWidget(self.live_actions)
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
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.table.customContextMenuRequested.connect(self.result_menu)
            self.table.itemSelectionChanged.connect(self.update_note_action)
            self.table.itemDoubleClicked.connect(lambda _: self.show_notes())
            self.table.setToolTip("Double-click a stem to view its notes.")
            self.preloader = SignalPreloader()
            self.preloader.canvas.activated.connect(self.reveal_stem)
            self.result_stack = QStackedWidget()
            self.result_stack.addWidget(self.table)
            self.result_stack.addWidget(self.preloader)
            self.result_stack.setCurrentWidget(self.table)
            # A hidden animation must not increase the idle window minimum size.
            self.result_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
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
            self.toggle_advanced(False)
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
        def update_stem_format(self):
            midi = self.stem_format.currentData() != "wav"
            tempo = midi or self.stem_layout.currentData()
            self.auto_bpm.setEnabled(tempo)
            self.bpm.setEnabled(tempo)
            self.fallback_bpm.setEnabled(tempo)
            self.limit_playable_range.setEnabled(midi)
            self.pitch_sensitivity.setEnabled(midi)
            self.single_note_bass.setEnabled(midi)
            self.start.setText("Transcribe" if midi else "Export WAV stems")
            for widget in (self.runtime, self.tuning_panel, self.fret, self.map, self.adapter, self.groovee):
                widget.setEnabled(midi)

        def toggle_advanced(self, visible):
            self.advanced_panel.setVisible(visible)
            self.settings.layout().activate()
            self.settings.setFixedHeight(self.settings.sizeHint().height())

        def update_tempo_label(self):
            self.auto_bpm.setText(f"Automatic Tempo Detection (Default: {self.fallback_bpm.value():g} BPM)")
            self.bpm.setVisible(not self.auto_bpm.isChecked())

        def restore_preferences(self):
            self.stem_layout.setCurrentIndex(int(self.preferences.value("split_sections", False, type=bool)))
            self.auto_bpm.setChecked(self.preferences.value("auto_bpm", False, type=bool))
            self.limit_playable_range.setChecked(self.preferences.value("limit_playable_range", False, type=bool))
            self.single_note_bass.setChecked(self.preferences.value("single_note_bass", True, type=bool))
            sensitivity = self.preferences.value("pitch_sensitivity", "standard", type=str)
            self.pitch_sensitivity.setCurrentIndex(max(0, self.pitch_sensitivity.findData(sensitivity)))
            index = self.stem_format.findData(self.preferences.value("stem_format", "both", type=str))
            self.stem_format.setCurrentIndex(max(0, index))
            for key, edit in (("source", self.source), ("output", self.output), ("map", self.map), ("adapter", self.adapter), ("groovee", self.groovee)):
                edit.setText(self.preferences.value(key, edit.text(), type=str))
            for row in (self.guitar_tuning, self.bass_tuning):
                row.restore(self.preferences.value(row.instrument, row.edit.text(), type=str))
            for key, combo in (("separator", self.sep), ("device", self.device), ("runtime", self.runtime)):
                value = self.preferences.value(key, combo.currentText(), type=str)
                if combo.findText(value) >= 0:
                    combo.setCurrentText(value)
            appearance=self.preferences.value("appearance","Midnight",type=str)
            if self.theme.findText(appearance)>=0:self.theme.setCurrentText(appearance)
            self.bpm.setValue(self.preferences.value("bpm", 120.0, type=float))
            fallback = self.bpm.value() if self.auto_bpm.isChecked() else 120.0
            self.fallback_bpm.setValue(self.preferences.value("fallback_bpm", fallback, type=float))
            self.fret.setValue(self.preferences.value("max_fret", 24, type=int))
            self.cache.setChecked(self.preferences.value("reuse_cache", True, type=bool))
            self.album_root.setText(self.preferences.value("album_root",self.album_root.text(),type=str))
            self.last_album_path=self.preferences.value("last_album_path","",type=str)
            self.batch.setChecked(self.preferences.value("batch_mode", False, type=bool))
            for name, checkbox in self.instruments.items():
                checkbox.setChecked(self.preferences.value(f"instruments/{name}", True, type=bool))
        def save_preferences(self):
            self.preferences.setValue("split_sections", self.stem_layout.currentData())
            self.preferences.setValue("stem_format", self.stem_format.currentData())
            for row in (self.guitar_tuning, self.bass_tuning):
                self.preferences.setValue(row.instrument, row.edit.text())
            for key, edit in (("source", self.source), ("output", self.output), ("map", self.map), ("adapter", self.adapter), ("groovee", self.groovee)):
                self.preferences.setValue(key, edit.text())
            for key, combo in (("separator", self.sep), ("device", self.device), ("runtime", self.runtime)):
                self.preferences.setValue(key, combo.currentText())
            self.preferences.setValue("appearance",self.theme.currentText())
            self.preferences.setValue("bpm", self.bpm.value())
            self.preferences.setValue("fallback_bpm", self.fallback_bpm.value())
            self.preferences.setValue("auto_bpm", self.auto_bpm.isChecked())
            self.preferences.setValue("limit_playable_range", self.limit_playable_range.isChecked())
            self.preferences.setValue("single_note_bass", self.single_note_bass.isChecked())
            self.preferences.setValue("pitch_sensitivity", self.pitch_sensitivity.currentData())
            self.preferences.setValue("max_fret", self.fret.value())
            self.preferences.setValue("reuse_cache", self.cache.isChecked())
            self.preferences.setValue("batch_mode", self.batch.isChecked())
            self.preferences.setValue("album_root",self.album_root.text())
            self.preferences.setValue("last_album_path",self.last_album_path)
            for name, checkbox in self.instruments.items():
                self.preferences.setValue(f"instruments/{name}", checkbox.isChecked())
            self.preferences.sync()
        def album_mode_changed(self,enabled):
            for button in (self.guitar_tuning.detect, self.bass_tuning.detect, self.detect_pitch, self.detect_tempo):
                button.setEnabled(not enabled)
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
        def deconstruct_song(self):
            self.section_dialog = SectionDialog(self)
            self.section_dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.section_dialog.finished.connect(self.section_closed)
            self.section_dialog.open()

        def section_closed(self):
            self.section_dialog = None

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
        def clear_project_pitch(self):
            self.key_label.setText("Not detected")
            self.key_label.setToolTip("")

        def analyze_input(self, mode, instrument=None):
            if self.analysis_worker is not None or self.worker is not None or self.live_worker.isRunning():
                return
            if not self.source.text().strip() or self.batch.isChecked():
                self.status.setText("Choose one audio file or a folder of named stems for analysis.")
                return
            try:
                cfg = Config(source=Path(self.source.text().strip()).expanduser(),
                             output=Path(self.output.text().strip()).expanduser(),
                             instruments=tuple(name for name, box in self.instruments.items() if box.isChecked()),
                             separator=self.sep.currentText(), device=self.device.currentText(),
                             reuse_cache=self.cache.isChecked() and bool(self.output.text().strip()))
                if instrument:
                    setattr(cfg, instrument, parse_tuning(getattr(self, instrument).text(), instrument))
                cfg.validate()
            except ValueError as error:
                self.status.setText(str(error))
                return
            self.panel.setEnabled(False)
            self.settings.setEnabled(False)
            self.start.setEnabled(False)
            self.reuse.setEnabled(False)
            if mode == "pitch":
                self.clear_project_pitch()
            self.status.setText(f"Detecting {instrument} tuning… Separating stems if needed."
                                if instrument else f"Detecting {mode}…")
            self.analysis_worker = AnalysisWorker(cfg, mode, instrument)
            self.analysis_worker.detected.connect(self.analysis_result)
            self.analysis_worker.failed.connect(self.status.setText)
            self.analysis_worker.finished.connect(self.analysis_finished)
            self.analysis_worker.start()

        def analysis_result(self, message, suggestions):
            self.status.setText(message)
            if "pitch" in suggestions:
                self.key_label.setText(suggestions["pitch"])
                self.key_label.setToolTip(message)
                return
            if not suggestions:
                return
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Tempo estimate" if "bpm" in suggestions else "Tuning suggestions")
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            dialog.setText(message)
            apply = dialog.addButton("Use estimate" if "bpm" in suggestions else "Use suggested tuning",
                                     QMessageBox.ButtonRole.AcceptRole)
            cancel = dialog.addButton("Keep current settings", QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(cancel)
            dialog.exec()
            if dialog.clickedButton() is apply:
                if "bpm" in suggestions:
                    self.bpm.setValue(suggestions["bpm"])
                    self.auto_bpm.setChecked(False)
                else:
                    for name, pitches in suggestions.items():
                        getattr(self, f"{name}_tuning").set_pitches(pitches)

        def analysis_finished(self):
            self.analysis_worker.deleteLater()
            self.analysis_worker = None
            self.panel.setEnabled(True)
            self.settings.setEnabled(True)
            self.start.setEnabled(True)
            self.reuse.setEnabled(self.project is not None and (self.project/"stems").is_dir())

        def launch(self):
            try:
                if not self.source.text().strip() or not self.output.text().strip():
                    raise ValueError("Choose an input and output folder.")
                opt = lambda widget: Path(widget.text()).expanduser() if widget.text().strip() else None
                device = self.device.currentText()
                if device == "auto" and self.mps_failed:
                    device = "cpu"
                cfg = Config(source=Path(self.source.text()).expanduser(), output=Path(self.output.text()).expanduser(),
                    bpm=self.fallback_bpm.value() if self.auto_bpm.isChecked() else self.bpm.value(),
                    auto_bpm=self.auto_bpm.isChecked(),
                    split_sections=self.stem_layout.currentData(),
                    device=device, separator=self.sep.currentText(),
                    pitch_runtime=self.runtime.currentText(), max_fret=self.fret.value(),
                    instruments=tuple(name for name, box in self.instruments.items() if box.isChecked()),
                    reuse_cache=self.cache.isChecked(), stem_format=self.stem_format.currentData())
                if cfg.stem_format != "wav":
                    cfg.limit_playable_range = self.limit_playable_range.isChecked()
                    cfg.pitch_sensitivity = self.pitch_sensitivity.currentData()
                    cfg.single_note_bass = self.single_note_bass.isChecked()
                    cfg.guitar = parse_tuning(self.guitar.text(), "guitar")
                    cfg.bass = parse_tuning(self.bass.text(), "bass")
                    cfg.drum_map = opt(self.map)
                    cfg.drum_adapter = opt(self.adapter)
                    cfg.groovee_dir = opt(self.groovee)
                cfg.validate()
                files = discover_wavs(cfg.source) if self.batch.isChecked() else None
            except Exception as exc:
                QMessageBox.warning(self, "Check settings", str(exc)); return
            self.save_preferences()
            self.project = None; self.open.setEnabled(False); self.reuse.setEnabled(False); self.table.setRowCount(0); self.console.clear()
            self.clear_project_pitch()
            self.live_actions.hide()
            self.open_live.hide()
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
            self.clear_project_pitch()
            self.open_live.hide()
            self.live_actions.setVisible(path is not None)
            self.project = Path(path) if path is not None else None
            self.table.setRowCount(0)
            self.open.setEnabled(self.project is not None)
            self.reuse.setEnabled(self.project is not None and self.worker is None and (self.project/"stems").is_dir())
            if self.project is None:
                return
            manifest = json.loads((self.project/"manifest.json").read_text())
            self.live_wav.setEnabled(any("stem" in track for track in manifest["tracks"].values()))
            self.live_midi.setEnabled(any("midi" in track for track in manifest["tracks"].values()))
            self.live_actions.setEnabled(self.worker is None)
            summary = []
            if manifest.get("tempo_mode", "").startswith("automatic"):
                label = "Fallback" if "fallback" in manifest["tempo_mode"] else "Detected"
                summary.append(f"{label} tempo · {manifest['bpm']:g} BPM")
            if "key" in manifest:
                key = manifest["key"]
                summary.append(f"Estimated key · {key['name']}" if key else "Key undetermined")
                self.key_label.setText(summary[-1])
            if summary:
                self.status.setText(" · ".join(summary))
            for index, (name, details) in enumerate(manifest["tracks"].items()):
                self.table.insertRow(index)
                for col, value in enumerate((name, details.get("notes", "—"), details["engine"], details.get("unplaced_tab_notes", "—"))):
                    self.table.setItem(index, col, QTableWidgetItem(str(value)))
                if name in colors(self.theme.currentText())["stems"]:
                    self.table.item(index,0).setForeground(QColor(colors(self.theme.currentText())["stems"][name]))
            if self.table.rowCount():
                self.table.selectRow(0)
            return summary

        def update_note_action(self):
            item = self.table.item(self.table.currentRow(), 1)
            self.view_notes.setEnabled(bool(item and item.text().isdigit() and int(item.text()) > 0))

        def result_menu(self, position):
            index = self.table.indexAt(position)
            if not index.isValid():
                return
            self.table.selectRow(index.row())
            menu = QMenu(self)
            menu.addAction("View notes", self.show_notes).setEnabled(self.view_notes.isEnabled())
            menu.addAction("Open output", self.open_output)
            menu.exec(self.table.viewport().mapToGlobal(position))
            menu.deleteLater()

        def show_notes(self):
            if not self.view_notes.isEnabled() or self.project is None:
                return
            from .sections import load_notes
            name = self.table.item(self.table.currentRow(), 0).text()
            try:
                notes = load_notes(self.project, [name], {"tracks": {name: {}}})[name]
            except (OSError, ValueError) as error:
                self.status.setText(str(error))
                return
            NoteDialog(self, name, notes).exec()
        def generate_live_set(self, midi):
            if self.project is None or self.live_worker.isRunning():
                return
            self.live_worker.options = {"live_project": self.project, "midi": midi}
            self.start.setEnabled(False)
            self.live_actions.setEnabled(False)
            self.queue.setEnabled(False)
            self.open_live.hide()
            self.status.setText("Generating Ableton Live Set…")
            self.live_worker.start()

        def live_exported(self, path):
            self.live_path = path
            self.open_live.show()
            self.status.setText(f"Ableton Live Set saved at {path}")

        def enable_live_actions(self):
            self.start.setEnabled(True)
            self.live_actions.setEnabled(True)
            self.queue.setEnabled(True)

        def open_generated_set(self):
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(self.live_path)):
                self.status.setText(f"Open this file in Ableton Live 12 manually. {self.live_path}")

        def done(self, path):
            summary = self.show_project(path)
            self.status.setText(" · ".join([*summary, f"Saved: {self.project}"]))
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
            if self.stem_format.currentData() == "midi":
                self.append_log("MIDI stems are available in the midi folder after export.")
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
            self.live_actions.setEnabled(True)
            self.start.setEnabled(True); self.settings.setEnabled(True); self.panel.setEnabled(True)
            self.worker.deleteLater(); self.worker = None
            self.stop.setEnabled(False)
            self.reuse.setEnabled(self.project is not None and (self.project/"stems").is_dir())
        def open_output(self):
            if self.project: self.open_saved_path(QUrl.fromLocalFile(str(self.project.absolute())))
        def closeEvent(self, event):
            if self.live_worker.isRunning():
                self.status.setText("Wait for the Live Set export to finish before closing.")
                event.ignore()
                return
            if self.analysis_worker is not None:
                self.status.setText("Wait for the audio analysis to finish before closing.")
                event.ignore()
                return
            if self.section_dialog and self.section_dialog.worker.isRunning():
                event.ignore()
                return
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
    if os.environ.get("STEMULATE_BUILD_NAME"):
        buttons = (window.guitar_tuning.detect, window.bass_tuning.detect, window.detect_pitch, window.detect_tempo)
        print(window.windowTitle(), "·", ", ".join(b.accessibleName() or b.text() for b in buttons if b.isVisible()))
    if on_ready is not None:
        on_ready(window, app)
    status = app.exec()
    window.close()
    app.processEvents()
    return status

if __name__ == "__main__":
    raise SystemExit(main())
