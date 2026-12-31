"""Desktop front end. Qt stays responsive while a QThread performs local inference."""
import os
import sys
import time
from pathlib import Path
from .compat import default_output, migrate_settings, migrate_output_default
from .batch import discover_wavs, run_batch
from .album import detect_album, suggested_path
from .domain import Config, STEMS, DEVICES, MP3_BITRATES
from .model_catalog import selectable_models
from .tunings import BASS_PRESETS, GUITAR_PRESETS, format_tuning, parse_tuning
from .progress import decode, quiet_info
from .job_worker import run_job
from .output import matching_project
from .process import JobControl
from .separation import DEFAULT, Separation
from dataclasses import asdict

def main(*, on_ready=None):
    try:
        from PySide6.QtCore import QThread, Signal, Qt, QUrl, QSettings, QTimer, QSignalBlocker
        from PySide6.QtGui import QDesktopServices, QColor, QPixmap, QAction, QActionGroup, QKeySequence
        from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
            QFormLayout, QGridLayout, QLabel, QLineEdit, QPushButton, QButtonGroup, QFileDialog, QComboBox, QDoubleSpinBox,
            QSpinBox, QTextBrowser, QGroupBox, QMessageBox, QProgressBar, QTableWidget,
            QTableWidgetItem, QHeaderView, QAbstractItemView, QCheckBox, QStackedWidget, QSizePolicy,
            QDialog, QMenu, QFrame)
        from .sections import export_sections, next_section_folder
        from .preloader import SignalPreloader
        from .desktop import BusyDialog, PathSettings, TuningPreview
        from .themes import ThemeEditor, load_themes, system_theme
        from .appearance import ICON_PATH, THEMES, app_icon, apply_theme, colors
    except ImportError:
        print("Install the desktop extra: pip install '.[desktop]'", file=sys.stderr)
        return 1
    import json
    from html import escape
    def confirm_overwrite(parent, folder):
        dialog = QMessageBox(parent)
        dialog.setWindowTitle("Overwrite output folder?")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"Overwrite the existing export at {folder}?")
        dialog.setInformativeText("Stemulate will keep the previous folder as a hidden recovery copy beside it.")
        overwrite = dialog.addButton("Overwrite", QMessageBox.ButtonRole.DestructiveRole)
        new = dialog.addButton("Save as new", QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
        overwrite.setToolTip("Replace this export and retain a recovery copy.")
        new.setToolTip("Keep the existing export and create another folder.")
        cancel.setToolTip("Stop without changing the export.")
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        if dialog.clickedButton() is overwrite:
            return True
        if dialog.clickedButton() is new:
            return False
        return None

    class TuningRow:
        def __init__(self, instrument, presets, detect):
            self.instrument = instrument
            self.tunings = list(presets.values())
            self.preset = QComboBox()
            self.preset.setAccessibleName(f"{instrument.capitalize()} tuning preset")
            self.preset.setToolTip(f"Choose a {instrument} tuning or select Custom to edit the strings.")
            self.preset.addItem("Auto")
            self.preset.addItems(list(presets))
            self.preset.addItem("Custom")
            self.edit = QLineEdit()
            self.edit.setAccessibleName(f"{instrument.capitalize()} musical notes")
            self.edit.setPlaceholderText("Auto")
            self.edit.setToolTip("Enter strings low to high. Separate with spaces or commas. C4 = MIDI 60.")
            self.midi = QLineEdit()
            self.midi.setAccessibleName(f"{instrument.capitalize()} MIDI notes")
            self.midi.setPlaceholderText("Auto")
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
            if index == 0:
                with QSignalBlocker(self.edit), QSignalBlocker(self.midi):
                    self.edit.clear()
                    self.midi.clear()
                self.preset.setCurrentIndex(0)
            elif index == len(self.tunings) + 1:
                self.edit.setFocus()
                self.edit.selectAll()
            else:
                self.set_pitches(self.tunings[index-1])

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
                self.preset.setCurrentIndex(len(self.tunings) + 1)
                with QSignalBlocker(target):
                    target.clear()
                return
            index = self.tunings.index(pitches) + 1 if pitches in self.tunings else len(self.tunings) + 1
            self.preset.setCurrentIndex(index)
            with QSignalBlocker(target):
                target.setText(format_tuning(pitches) if target is self.edit else ", ".join(map(str, pitches)))

        def restore(self, value):
            if value == "Auto":
                self.select_preset(0)
                return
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
            self.table.setToolTip("Right-click a note to hear a short pitch reference.")
            for col, tip in enumerate(("Time from the start of the song.", "Length of the note.",
                                       "Pitch and octave, with middle C shown as C4.",
                                       "MIDI pitch number from 0 to 127.", "Estimated attack strength from 1 to 127.")):
                self.table.horizontalHeaderItem(col).setToolTip(tip)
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
            play.setToolTip("Play the selected pitch as a reference tone.")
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
            self.mode.addItems(["Automatic sections", "Fixed bars", "Markers file", "Waveform selections"])
            self.selections = []
            self.waveform_button = parent.button("Edit selections…", self.edit_waveforms,
                                                "Drag across the audio to define named ranges and choose their instruments.")
            self.mode.setToolTip("Split automatically, by bar count, from markers or by waveform selections.")
            self.bars = QSpinBox()
            self.bars.setRange(1, 1024)
            self.bars.setValue(4)
            self.markers = QLineEdit()
            self.project.setToolTip("Choose a project, named stem folder, or existing section clips.")
            self.output.setToolTip("Save section clips here or reuse a folder containing arrangement.json.")
            self.bpm.setToolTip("Set the tempo for the 4/4 section grid.")
            self.bars.setToolTip("Set the number of bars per clip. The final clip may be shorter.")
            self.markers.setToolTip("Choose a JSON file with section names and start times or bars.")
            form.addRow("Project or stems", parent.field(self.project, self.choose_project))
            self.key_label = QLabel()
            self.key_label.setToolTip("Estimated key from the selected project's metadata.")
            tempo_row = QHBoxLayout()
            tempo_row.addWidget(self.bpm)
            tempo_row.addWidget(self.key_label)
            form.addRow("Tempo (4/4)", tempo_row)
            form.addRow("Split by", self.mode)
            form.addRow("Bars per clip", self.bars)
            self.marker_row = parent.field(self.markers, lambda: parent.json_file(self.markers))
            form.addRow("Markers JSON", self.marker_row)
            form.addRow("Waveform", self.waveform_button)
            form.addRow("Output folder", parent.field(self.output, self.choose_output))
            self.live_format = QComboBox()
            self.live_format.addItem("Audio clips", False)
            self.live_format.addItem("MIDI clips only", True)
            self.live_format.setToolTip("Choose WAV audio clips or embedded MIDI notes for the Live Set.")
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
            self.start = parent.button("Export clips", self.export, "Save aligned clips and section markers.")
            self.open_button = parent.button("Open folder", self.open_clips, "Show the exported clips in your file manager.")
            self.open_button.setEnabled(False)
            buttons.addWidget(self.start)
            self.live_button = parent.button("Export Ableton Live Set", self.export_live, "Build a Live Set from new or existing section clips.")
            buttons.addWidget(self.live_button)
            self.open_set = parent.button("Open Live Set", self.open_live_set, "Open the last exported set in Ableton Live.")
            self.open_set.setEnabled(False)
            buttons.addWidget(self.open_set)
            buttons.addWidget(self.open_button)
            layout.addLayout(buttons)
            self.project.textChanged.connect(self.load_project)
            source = Path(parent.source.text()).expanduser()
            if parent.project or (parent.source.text() and source.is_dir()):
                self.project.setText(str(parent.project or source))
            else:
                self.bpm.setValue(parent.bpm.value() or parent.fallback_bpm.value())
                self.status.setText("Choose a project or a folder of named WAV or MIDI stems.")

        def choose_project(self):
            parent = self.parent()
            folder = QFileDialog.getExistingDirectory(
                self, "Choose project or stems", self.project.text() or parent.output.text())
            if folder:
                self.project.setText(folder)

        def choose_output(self):
            current = Path(self.output.text().strip()).expanduser()
            start = Path(self.parent().base_dir("sections")) if self.parent().preferences.value("paths/sections") else (current if current.is_dir() else current.parent)
            folder = QFileDialog.getExistingDirectory(
                self, "Choose output location or existing section clips", str(start))
            if folder:
                path = Path(folder)
                if not (path / "arrangement.json").is_file():
                    path = path / "section-clips"
                self.output.setText(str(path))

        def update_destination(self):
            folder = Path(self.output.text().strip()).expanduser()
            if (folder / "arrangement.json").is_file():
                self.show_key(folder / "arrangement.json")
            if self.live_format.currentData():
                self.destination.setText("The set uses section MIDI files only. Assign instruments in Live to hear the tracks.")
                return
            if self.mode.currentIndex() != 3 and self.output.text().strip() and (folder / "arrangement.json").is_file():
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
            self.selections = []
            self.waveform_button.setText("Edit selections…")
            self.output.clear()
            self.key_label.clear()
            self.bpm.setValue(self.parent().bpm.value() or self.parent().fallback_bpm.value())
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
            self.output.setText(str(folder / "section-clips"))
            self.status.setText("Check the tempo. The grid starts at the first downbeat at time zero.")

        def change_mode(self, index):
            form = self.settings.layout()
            form.setRowVisible(self.bars, index == 1)
            form.setRowVisible(self.marker_row, index == 2)
            form.setRowVisible(self.waveform_button, index == 3)
            self.update_destination()

        def edit_waveforms(self):
            from .waveform import WaveformEditor
            if not self.project.text().strip():
                self.status.setText("Choose a project or named audio stems first.")
                return
            folder = Path(self.project.text().strip()).expanduser()
            editor = WaveformEditor(self, folder, self.selections)
            if editor.exec():
                self.selections = editor.ranges
                self.waveform_button.setText(f"Edit selections… ({len(self.selections)})")
                self.status.setText("Export the selected ranges as separate clips.")
            editor.deleteLater()

        def export(self, *, live_template=None):
            mode = self.mode.currentIndex()
            if not self.project.text().strip() or not self.output.text().strip():
                self.status.setText("Choose a project and a new output folder.")
                return
            if mode == 3 and not self.selections:
                self.status.setText("Choose Edit selections… to define the sections.")
                return
            if mode == 2 and not self.markers.text().strip():
                self.status.setText("Choose a markers JSON file.")
                return
            output = Path(self.output.text().strip()).expanduser()
            overwrite = False
            if output.is_dir() and not (output / "arrangement.json").is_file():
                output = output / "section-clips"
                self.output.setText(str(output))
            if output.is_dir():
                overwrite = confirm_overwrite(self, output)
                if overwrite is None:
                    return
                if not overwrite:
                    output = next_section_folder(output.parent)
                    self.output.setText(str(output))
            self.worker.options = dict(
                project=self.project.text(), output=output, bpm=self.bpm.value(), live_template=live_template,
                overwrite=overwrite,
                live_midi=self.live_format.currentData(),
                bars_per_clip=self.bars.value() if mode == 1 else None,
                selections=self.selections if mode == 3 else None,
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
            if self.mode.currentIndex() != 3 and (Path(folder).expanduser() / "arrangement.json").is_file():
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
            self.busy = BusyDialog(self, message)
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
            self.busy.accept()
            self.busy.deleteLater()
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
            subtitle=QLabel("Generate and export audio stems and MIDI tracks from complete recordings you own.")
            subtitle.setObjectName("brandSubtitle")
            subtitle.setWordWrap(True)
            brand.addWidget(subtitle)
            header.addLayout(brand,1)
            self.deconstruct = self.button("Deconstruct song", self.deconstruct_song, "Split existing stems into sections or export a Live Set.")
            header.addWidget(self.deconstruct)
            self.section_dialog = None
            self.preview = TuningPreview(self)
            self.theme_errors = load_themes()
            self.theme = QComboBox(self)
            self.theme.hide()
            self.theme.addItems(list(THEMES))
            self.theme.setCurrentText(system_theme())
            self.setup_menus()
            layout.addLayout(header)
            panel = QGroupBox("Source & destination")
            form = QFormLayout(panel)
            self.source = QLineEdit()
            self.source.setToolTip("Enter a local audio file, stem folder or batch folder.")
            row = QHBoxLayout()
            row.addWidget(self.source)
            self.input_menu = QPushButton("Choose input")
            self.input_menu.setToolTip("Choose a recording, a folder of stems, a batch of songs or a previous project.")
            menu = QMenu(self.input_menu)
            menu.addAction("Audio file…", self.file_source)
            menu.addAction("Stem folder…", self.stem_folder)
            menu.addAction("WAV batch folder…", self.batch_folder)
            self.switch_folder = menu.addAction("", lambda: self.batch.toggle())
            menu.aboutToShow.connect(self.update_folder_action)
            self.input_menu.setMenu(menu)
            row.addWidget(self.input_menu)
            form.addRow("Local input", row)
            self.detect_pitch = self.button("Detect Pitch", lambda: self.analyze_input("pitch"))
            self.detect_pitch.setToolTip("Estimate dominant pitch and key before transcribing.")
            self.batch = QCheckBox(self)
            self.batch.hide()
            self.source.textEdited.connect(lambda: self.batch.setChecked(False))
            self.source.textChanged.connect(self.update_input_label)
            self.output = QLineEdit(self.base_dir("output"))
            self.output.setToolTip("Choose where Stemulate saves completed projects and cached stems.")
            form.addRow("Save projects", self.field(self.output, lambda: self.folder(self.output)))
            self.album_panel = QWidget()
            album_form=QFormLayout(self.album_panel)
            album_form.setContentsMargins(0,0,0,0)
            self.album_root=QLineEdit(self.base_dir("album_root"))
            self.album_root.setToolTip("Choose the parent folder for artist and album directories.")
            album_form.addRow("Album library root",self.field(self.album_root,lambda:self.folder(self.album_root)))
            names=QHBoxLayout()
            self.album_artist=QLineEdit();self.album_artist.setPlaceholderText("Artist")
            self.album_name=QLineEdit();self.album_name.setPlaceholderText("Album")
            self.album_artist.setToolTip("Edit the artist name used in the suggested path.")
            self.album_name.setToolTip("Edit the album name used in the suggested path.")
            self.album_artist.setAccessibleName("Suggested artist");self.album_name.setAccessibleName("Suggested album")
            names.addWidget(self.album_artist);names.addWidget(self.album_name)
            self.detect_album_button=self.button("Detect again",lambda:self.refresh_album(force=True), "Read album details from the selected WAV files again.")
            names.addWidget(self.detect_album_button)
            album_form.addRow("Artist / album",names)
            suggestion=QHBoxLayout()
            self.album_preview=QLabel();self.album_preview.setObjectName("albumPreview");self.album_preview.setWordWrap(True)
            self.album_preview.setTextFormat(Qt.TextFormat.PlainText)
            self.album_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            suggestion.addWidget(self.album_preview,1)
            self.apply_album=self.button("Use suggested path",self.use_album_path, "Set the project destination to the suggested album folder.")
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
            self.bpm.setRange(0, 300); self.bpm.setValue(0); self.bpm.setSuffix(" BPM")
            self.bpm.setSpecialValueText("Auto")
            self.bpm.setDecimals(2)
            self.bpm.setToolTip("Auto detects tempo during transcription. Enter 20–300 BPM to override it.")
            self.fallback_bpm = QDoubleSpinBox()
            self.fallback_bpm.setRange(20, 300)
            self.fallback_bpm.setDecimals(2)
            self.fallback_bpm.setValue(120)
            self.fallback_bpm.setSuffix(" BPM")
            self.fallback_bpm.setToolTip("Use this tempo when automatic detection finds no clear pulse.")
            self.detect_tempo = self.button("Detect Tempo", lambda: self.analyze_input("tempo"))
            self.detect_tempo.setAccessibleName("Detect tempo now")
            self.detect_tempo.setToolTip("Estimate BPM from the mix or drum stem.")
            self.separation = DEFAULT
            self.audio_format = "wav"
            self.mp3_bitrate = 320
            self.gpu_limit = 0
            self.sep = QComboBox()
            self.refresh_models()
            self.device = QComboBox(); self.device.addItems(DEVICES)
            self.runtime = QComboBox(); self.runtime.addItems(["cpu", "auto"])
            self.sep.setToolTip("htdemucs_6s adds guitar and piano. Download other models under Settings → Models.")
            self.device.setToolTip("Choose the processor for stem separation. Auto selects a supported device.")
            self.runtime.setToolTip("Choose the pitch analysis runtime. Both options currently use ONNX on the CPU.")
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
            grid.addWidget(self.detect_pitch, 0, 5)
            title = QLabel("Tunings")
            title.setObjectName("tuningsTitle")
            grid.addWidget(title, 1, 0, 1, 6)
            line = QFrame()
            line.setFrameShape(QFrame.Shape.HLine)
            line.setObjectName("tuningsSeparator")
            grid.addWidget(line, 2, 0, 1, 6)
            hint = QLabel("Stemulate estimates tunings by default. Choose a preset or enter the open strings manually.")
            hint.setObjectName("mutedText")
            hint.setWordWrap(True)
            grid.addWidget(hint, 3, 0, 1, 6)
            for col, title in enumerate(("Preset", "Musical notes", "MIDI notes"), 1):
                label = QLabel(title)
                label.setObjectName("mutedText")
                grid.addWidget(label, 4, col)
            for index, row in enumerate((self.guitar_tuning, self.bass_tuning), 5):
                grid.addWidget(QLabel(f"{row.instrument.capitalize()} tuning"), index, 0)
                grid.addWidget(row.preset, index, 1)
                grid.addWidget(row.edit, index, 2)
                grid.addWidget(row.midi, index, 3)
                row.play = self.button("▶", lambda tuning=row: self.preview.play(tuning),
                                       "Play the open strings from low to high.")
                row.play.setAccessibleName(f"Play {row.instrument} tuning")
                row.play.setFixedWidth(40)
                row.play.setEnabled(False)
                row.preset.currentIndexChanged.connect(lambda i, tuning=row: tuning.play.setEnabled(i != 0))
                grid.addWidget(row.play, index, 4)
                grid.addWidget(row.detect, index, 5)
            grid.setColumnStretch(2, 1)
            grid.setColumnStretch(3, 1)
            self.guitar = self.guitar_tuning.edit
            self.bass = self.bass_tuning.edit
            self.fret = QSpinBox(); self.fret.setRange(1,36); self.fret.setValue(24)
            self.fret.setToolTip("Set the highest fret available for tablature and playable-range filtering.")
            self.limit_playable_range = QCheckBox("Limit MIDI to playable range")
            self.limit_playable_range.setToolTip("Exclude guitar and bass notes that cannot be played with the tuning and maximum fret.")
            self.pitch_sensitivity = QComboBox()
            self.pitch_sensitivity.addItem("Standard", "standard")
            self.pitch_sensitivity.addItem("Low · fewer notes", "low")
            self.pitch_sensitivity.addItem("High · more notes", "high")
            self.pitch_sensitivity.setToolTip("Lower sensitivity to reduce stray notes. Raise it to catch quieter notes.")
            self.single_note_bass = QCheckBox("Single-note bass")
            self.single_note_bass.setChecked(True)
            self.single_note_bass.setToolTip("Choose one bass pitch at a time. Turn off for chords or layered bass.")
            self.stem_format = QComboBox()
            self.stem_format.addItem("WAV + MIDI", "both")
            self.stem_format.addItem("WAV stems only", "wav")
            self.stem_format.addItem("MIDI stems only", "midi")
            self.stem_format.setToolTip("Save audio stems, transcribed MIDI notes, or both. Choose WAV or MP3 in Settings → Output.")
            formats = QHBoxLayout()
            formats.addWidget(self.stem_format, 1)
            formats.addWidget(QLabel("Demucs model"))
            formats.addWidget(self.sep, 1)
            form.addRow("Export stems", formats)
            tempo = QHBoxLayout()
            tempo.addWidget(self.bpm)
            tempo.addWidget(self.detect_tempo, 0, Qt.AlignmentFlag.AlignLeft)
            tempo.addStretch(1)
            form.addRow("Project Tempo", tempo)
            instruments = QHBoxLayout()
            self.instruments = {}
            self.auto_instruments = True
            for name in STEMS:
                checkbox = QCheckBox(name.capitalize());checkbox.setProperty("stem",name)
                checkbox.setToolTip(f"Include {name} in the selected stem exports.")
                checkbox.setChecked(True)
                self.instruments[name] = checkbox
                checkbox.toggled.connect(self.clear_project_pitch)
                checkbox.clicked.connect(self.manual_instruments)
                instruments.addWidget(checkbox)
            self.detect_instruments = self.button("Detect instruments", lambda: self.analyze_input("instruments"),
                                                  "Check the available stems. A mixed recording needs separation first.")
            instruments.addWidget(self.detect_instruments)
            form.addRow("Instruments", instruments)
            self.cache = QCheckBox("Reuse cached separation for matching audio and settings")
            self.cache.setToolTip("Reuse verified stems when the recording, model and separation settings match.")
            self.cache.setChecked(True)
            form.addRow(self.tuning_panel)
            self.source.textChanged.connect(self.clear_project_pitch)
            self.source.textChanged.connect(self.update_available_stems)
            self.advanced = QCheckBox("Advanced settings")
            self.advanced.setToolTip("Show or hide layout, model, pitch, fret, and integration settings.")
            form.addRow(self.advanced)
            self.advanced_panel = QWidget()
            form.addRow(self.advanced_panel)
            form = QFormLayout(self.advanced_panel)
            form.setContentsMargins(0, 0, 0, 0)
            self.stem_layout = QButtonGroup(self)
            self.whole_song = QPushButton("Whole song")
            self.song_sections = QPushButton("Song sections")
            layout_buttons = QHBoxLayout()
            for button in (self.whole_song, self.song_sections):
                button.setCheckable(True)
                button.setObjectName("stemLayout")
                self.stem_layout.addButton(button)
                layout_buttons.addWidget(button)
            self.whole_song.setChecked(True)
            self.whole_song.setToolTip("Save full-length stems and use one scene for the Live Set.")
            self.song_sections.setToolTip("Also save automatically split clips for the selected instruments.")
            form.addRow("Stem layout", layout_buttons)
            self.song_sections.toggled.connect(self.update_stem_format)
            form.addRow("Fallback tempo", self.fallback_bpm)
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
            self.groovee = QLineEdit(self.base_dir("groovee")); self.groovee.setPlaceholderText("Optional existing MIDI import folder")
            self.map.setToolTip("Choose a JSON file that maps drum sounds to MIDI note numbers.")
            self.adapter.setToolTip("Choose a trusted JSON configuration for an external drum detector.")
            self.groovee.setToolTip("Copy the exported drum MIDI into this existing Groovee folder.")
            form.addRow("Drum map JSON", self.field(self.map, lambda: self.json_file(self.map)))
            form.addRow("Trusted drum adapter JSON", self.field(self.adapter, lambda: self.json_file(self.adapter)))
            form.addRow("Groovee folder", self.field(self.groovee, lambda: self.folder(self.groovee)))
            self.advanced_panel.hide()
            self.advanced.toggled.connect(self.toggle_advanced)
            layout.addWidget(self.settings)
            self.panel = panel
            controls = QHBoxLayout()
            self.start = self.button("Transcribe", self.launch, "Start processing the selected input and save the chosen formats.");self.start.setObjectName("primaryAction")
            self.stem_format.currentIndexChanged.connect(self.update_stem_format)
            self.pause_job = self.button("Pause transcription",self.toggle_job_pause,"Pause or resume the current job.");self.pause_job.setObjectName("pauseAction")
            self.pause_job.setEnabled(False)
            if not JobControl.supported:
                self.pause_job.setToolTip("Transcription pause requires macOS or Linux.")
            self.open = self.button("Open output", self.open_output, "Show the selected project in your file manager."); self.open.setEnabled(False)
            self.reuse = self.button("Reuse these stems", self.reuse_project, "Use this project's WAV stems for another transcription."); self.reuse.setEnabled(False)
            self.stop = self.button("Stop after current file", self.stop_batch, "Finish the current song and skip remaining batch files.")
            self.stop.setEnabled(False); self.stop.hide()
            self.open_batch = self.button("Open batch output", self.open_batch_output, "Show the folder containing the batch projects.")
            self.open_batch.setEnabled(False); self.open_batch.hide()
            self.cancel_job = self.button("Cancel transcription", self.cancel_transcription,
                                          "Stop the current transcription and discard unfinished output.")
            self.cancel_job.hide()
            controls.addWidget(self.cancel_job)
            controls.addWidget(self.start); controls.addWidget(self.pause_job); controls.addWidget(self.stop)
            controls.addWidget(self.open); controls.addWidget(self.open_batch); controls.addWidget(self.reuse)
            self.progress = QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0); self.progress.setTextVisible(True)
            for control in (self.pause_job, self.open, self.reuse, self.progress):
                control.hide()
            self.progress.setToolTip("Estimated completion of the current job or batch.")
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
            self.live_formats = QButtonGroup(self)
            self.live_wav = QPushButton("WAV")
            self.live_midi = QPushButton("MIDI")
            self.live_wav.setToolTip("Select WAV clips for the Live Set. MP3 stems are decoded to WAV for Live.")
            self.live_midi.setToolTip("Select editable MIDI clips for the Live Set. Requires transcribed notes.")
            for button in (self.live_wav, self.live_midi):
                button.setCheckable(True)
                button.setObjectName("stemLayout")
                self.live_formats.addButton(button)
                actions.addWidget(button)
            self.generate_live = self.button("Generate Ableton Set", self.generate_live_set, "Create a Live Set in the selected format and saved stem layout.")
            self.generate_live.setObjectName("primaryAction")
            self.generate_live.setEnabled(False)
            actions.addWidget(self.generate_live)
            self.live_formats.buttonToggled.connect(self.live_format_changed)
            self.open_live = self.button("Open Live Set", self.open_generated_set, "Open the generated set in Ableton Live.")
            self.open_live.hide()
            actions.addWidget(self.open_live)
            actions.addStretch()
            self.player_button = self.button("Clip player", self.show_player, "Play whole songs, sections or individual parts.")
            actions.addWidget(self.player_button)
            self.view_notes = self.button("View notes", self.show_notes, "Inspect and audition notes from the selected stem.")
            actions.addWidget(self.view_notes)
            self.live_actions.hide()
            layout.addWidget(self.live_actions)
            self.queue = QTableWidget(0, 3);self.queue.setAlternatingRowColors(True)
            self.queue.setHorizontalHeaderLabels(["WAV file", "Status", "Project / error"])
            for col, tip in enumerate(("Source recording for this batch item.", "Current processing state.",
                                       "Saved project path or the reason processing failed.")):
                self.queue.horizontalHeaderItem(col).setToolTip(tip)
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
            for col, tip in enumerate(("Instrument or vocal part.", "Number of detected MIDI notes.",
                                       "Method used to process this stem.", "Notes without a playable string and fret assignment.")):
                self.table.horizontalHeaderItem(col).setToolTip(tip)
            self.preloader = SignalPreloader()
            self.preloader.canvas.activated.connect(self.reveal_stem)
            self.result_stack = QStackedWidget()
            self.result_stack.addWidget(self.table)
            self.result_stack.addWidget(self.preloader)
            self.result_stack.setCurrentWidget(self.table)
            # A hidden animation must not increase the idle window minimum size.
            self.result_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.result_stack.setMinimumHeight(90)
            self.result_stack.hide()
            layout.addWidget(self.result_stack, 1)
            self.console = QTextBrowser(); self.console.setReadOnly(True)
            self.console.setToolTip("Read processing details and click a saved project path to open it.")
            self.console.document().setMaximumBlockCount(1200); self.console.setMaximumHeight(120)
            self.console.setOpenLinks(False); self.console.setOpenExternalLinks(False)
            self.console.anchorClicked.connect(self.open_saved_path)
            self.details = QCheckBox("Processing log")
            self.details.setToolTip("Show processing details and links to saved projects.")
            self.details.toggled.connect(self.console.setVisible)
            self.console.hide()
            self.details.hide()
            layout.addWidget(self.details)
            layout.addWidget(self.console)
            self.main_layout = layout
            warning = QLabel("Estimates only: mixed and layered instruments are not always separable. Drum inference and six-stem separation are experimental.")
            warning.setObjectName("mutedText");warning.setWordWrap(True); layout.addWidget(warning)
            self.restore_preferences()
            if self.theme_errors:
                self.status.setText("Theme warning · " + self.theme_errors[0])
            self.album_mode_changed(self.batch.isChecked())
            self.theme.currentTextChanged.connect(self.change_theme)
            QApplication.styleHints().colorSchemeChanged.connect(self.system_scheme_changed)
            self.change_theme(self.theme.currentText())
            self.toggle_advanced(self.advanced.isChecked())
        def change_theme(self,name):
            apply_theme(QApplication.instance(),name)
            self.preferences.setValue("appearance", name)
            if name in self.theme_actions:
                self.theme_actions[name].setChecked(True)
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
        def refresh_models(self):
            current = self.sep.currentText()
            self.sep.clear()
            self.sep.addItems(selectable_models())
            if current:
                self.sep.setCurrentText(current)

        def update_audio_labels(self):
            label = self.audio_format.upper()
            self.stem_format.setItemText(0, label + " + MIDI")
            self.stem_format.setItemText(1, label + " stems only")
            self.update_stem_format()

        def update_stem_format(self):
            midi = self.stem_format.currentData() != "wav"
            self.limit_playable_range.setEnabled(midi)
            self.pitch_sensitivity.setEnabled(midi)
            self.single_note_bass.setEnabled(midi)
            self.start.setText("Transcribe" if midi else f"Export {self.audio_format.upper()} stems")
            for widget in (self.runtime, self.tuning_panel, self.fret, self.map, self.adapter, self.groovee):
                widget.setEnabled(midi)

        def toggle_advanced(self, visible):
            self.advanced_panel.setVisible(visible)
            self.settings.layout().activate()
            self.settings.setFixedHeight(self.settings.sizeHint().height())

        def separation_values(self):
            return {"separation/" + key: value for key, value in asdict(self.separation).items()}

        def settings_values(self):
            values = {
                "source": self.source.text(), "output": self.output.text(),
                "album_root": self.album_root.text(), "album_artist": self.album_artist.text(),
                "album_name": self.album_name.text(), "last_album_path": self.last_album_path,
                "map": self.map.text(), "adapter": self.adapter.text(), "groovee": self.groovee.text(),
                "separator": self.sep.currentText(), "device": self.device.currentText(),
                "audio_format": self.audio_format, "mp3_bitrate": self.mp3_bitrate, "gpu_limit": self.gpu_limit,
                "runtime": self.runtime.currentText(), "appearance": self.theme.currentText(),
                "stem_format": self.stem_format.currentData(), "split_sections": self.song_sections.isChecked(),
                "bpm": self.bpm.value(), "fallback_bpm": self.fallback_bpm.value(),
                "limit_playable_range": self.limit_playable_range.isChecked(),
                "single_note_bass": self.single_note_bass.isChecked(),
                "pitch_sensitivity": self.pitch_sensitivity.currentData(), "max_fret": self.fret.value(),
                "reuse_cache": self.cache.isChecked(), "batch_mode": self.batch.isChecked(),
                "advanced": self.advanced.isChecked(), "auto_instruments": self.auto_instruments,
            }
            values.update(self.separation_values())
            for row in (self.guitar_tuning, self.bass_tuning):
                values[row.instrument] = "Auto" if row.preset.currentIndex() == 0 else row.edit.text()
            for name, box in self.instruments.items():
                values[f"instruments/{name}"] = box.isChecked()
            return values

        def restore_preferences(self):
            values = {key: self.preferences.value(key, default, type=type(default))
                      for key, default in self.settings_values().items()}
            if self.preferences.value("auto_bpm", False, type=bool):
                values["bpm"] = 0.0
            if not self.preferences.contains("auto_instruments"):
                values["auto_instruments"] = all(values[f"instruments/{name}"] for name in STEMS)
            for key in ("output", "album_root", "groovee"):
                if self.preferences.value("paths/" + key):
                    values[key] = self.base_dir(key)
            try:
                self.separation_from(values)
            except ValueError:
                values.update(self.separation_values())
            if self.follow_system or values["appearance"] not in THEMES:
                values["appearance"] = system_theme()
            self.apply_settings(values)

        def separation_from(self, values):
            settings = Separation(**{key: values["separation/" + key] for key in asdict(DEFAULT)})
            settings.validate()
            return settings

        def apply_settings(self, values):
            self.separation = self.separation_from(values)
            self.audio_format = values["audio_format"]
            self.mp3_bitrate = values["mp3_bitrate"]
            self.gpu_limit = values["gpu_limit"]
            self.update_audio_labels()
            self.stem_layout.buttons()[int(values["split_sections"])].setChecked(True)
            self.limit_playable_range.setChecked(values["limit_playable_range"])
            self.single_note_bass.setChecked(values["single_note_bass"])
            self.pitch_sensitivity.setCurrentIndex(self.pitch_sensitivity.findData(values["pitch_sensitivity"]))
            self.stem_format.setCurrentIndex(self.stem_format.findData(values["stem_format"]))
            for key, edit in (("source", self.source), ("output", self.output), ("map", self.map),
                              ("adapter", self.adapter), ("groovee", self.groovee), ("album_root", self.album_root)):
                edit.setText(values[key])
            for row in (self.guitar_tuning, self.bass_tuning):
                row.restore(values[row.instrument])
            for key, combo in (("separator", self.sep), ("device", self.device), ("runtime", self.runtime),
                               ("appearance", self.theme)):
                combo.setCurrentText(values[key])
            self.bpm.setValue(values["bpm"])
            self.fallback_bpm.setValue(values["fallback_bpm"])
            self.fret.setValue(values["max_fret"])
            self.cache.setChecked(values["reuse_cache"])
            self.last_album_path = values["last_album_path"]
            self.batch.setChecked(values["batch_mode"])
            self.album_artist.setText(values["album_artist"])
            self.album_name.setText(values["album_name"])
            self.auto_instruments = values["auto_instruments"]
            for name, checkbox in self.instruments.items():
                checkbox.setChecked(values[f"instruments/{name}"])
            self.advanced.setChecked(values["advanced"])

        def save_preferences(self):
            for key, value in self.settings_values().items():
                self.preferences.setValue(key, value)
            self.preferences.setValue("follow_system", self.follow_system)
            self.preferences.setValue("auto_bpm", self.bpm.value() == 0)
            self.preferences.sync()

        def save_settings_preset(self):
            from PySide6.QtCore import QSaveFile, QIODevice
            path, _ = QFileDialog.getSaveFileName(self, "Save Stemulate preset", str(Path(self.base_dir("presets")) / "Stemulate.json"), "JSON (*.json)")
            if not path:
                return
            file = QSaveFile(path)
            payload = json.dumps({"version": 1, "settings": self.settings_values()}, indent=2).encode()
            if not file.open(QIODevice.OpenModeFlag.WriteOnly) or file.write(payload) != len(payload) or not file.commit():
                self.status.setText(f"Could not save preset. {file.errorString()}")
                return
            self.status.setText(f"Preset saved · {path}")

        def load_settings_preset(self):
            path, _ = QFileDialog.getOpenFileName(self, "Load Stemulate preset", self.base_dir("presets"), "JSON (*.json)")
            if not path:
                return
            try:
                document = json.loads(Path(path).read_text(encoding="utf-8"))
                values = self.validate_settings(document)
            except (OSError, ValueError, KeyError, TypeError) as error:
                self.status.setText(f"Could not load preset. {error}")
                return
            self.select_theme(values["appearance"])
            self.apply_settings(values)
            self.status.setText(f"Preset loaded · {path}")

        def validate_settings(self, document):
            values = document["settings"]
            defaults = self.settings_values()
            if isinstance(values, dict):
                values = dict(values)
                legacy = {"audio_format": "wav", "mp3_bitrate": 320, "gpu_limit": 0}
                legacy.update({"separation/" + key: value for key, value in asdict(DEFAULT).items()})
                for key, default in legacy.items():
                    values.setdefault(key, default)
            if document["version"] != 1 or not isinstance(values, dict) or values.keys() != defaults.keys():
                raise ValueError("Expected a complete Stemulate preset.")
            for key, default in defaults.items():
                if type(values[key]) is not type(default):
                    raise ValueError(f"Invalid value for {key}.")
            for key, combo in (("separator", self.sep), ("device", self.device), ("runtime", self.runtime),
                               ("appearance", self.theme)):
                if combo.findText(values[key]) < 0:
                    raise ValueError(f"Unknown {key}.")
            for key, combo in (("stem_format", self.stem_format), ("pitch_sensitivity", self.pitch_sensitivity)):
                if combo.findData(values[key]) < 0:
                    raise ValueError(f"Unknown {key}.")
            if not (values["bpm"] == 0 or 20 <= values["bpm"] <= 300) or not 20 <= values["fallback_bpm"] <= 300:
                raise ValueError("Invalid project tempo.")
            if not 1 <= values["max_fret"] <= 36:
                raise ValueError("Invalid maximum fret.")
            for name in ("guitar", "bass"):
                if values[name] != "Auto":
                    parse_tuning(values[name], name)
            self.separation_from(values)
            if values["audio_format"] not in ("wav", "mp3") or values["mp3_bitrate"] not in MP3_BITRATES:
                raise ValueError("Invalid audio output settings.")
            if not (values["gpu_limit"] == 0 or 10 <= values["gpu_limit"] <= 100):
                raise ValueError("Invalid GPU memory limit.")
            return values

        def manual_instruments(self):
            self.auto_instruments = False

        def update_available_stems(self):
            if not self.auto_instruments or self.batch.isChecked():
                return
            source = Path(self.source.text().strip()).expanduser()
            available = STEMS
            if self.source.text().strip() and source.is_dir():
                from .pipeline import discover
                try:
                    available = discover(source)
                except (OSError, ValueError):
                    return
            for name, box in self.instruments.items():
                box.setChecked(name in available)

        def update_folder_action(self):
            path = self.source.text().strip()
            self.switch_folder.setVisible(bool(path) and Path(path).expanduser().is_dir())
            self.switch_folder.setText("Treat as stems" if self.batch.isChecked() else "Treat as WAV batch")

        def update_input_label(self):
            text = self.source.text().strip()
            path = Path(text).expanduser()
            label = "Choose input"
            if text:
                if self.batch.isChecked():
                    label = "WAV batch"
                elif path.is_dir():
                    label = "Project" if (path / "manifest.json").is_file() else "Stem folder"
                else:
                    label = "Audio file"
            self.input_menu.setText(label)

        def album_mode_changed(self,enabled):
            self.update_input_label()
            for button in (self.guitar_tuning.detect, self.bass_tuning.detect, self.detect_pitch, self.detect_tempo, self.detect_instruments):
                button.setEnabled(not enabled)
            self.album_panel.setVisible(enabled)
            self.update_available_stems()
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

        def setup_menus(self):
            self.app_menu = self.menuBar().addMenu("Stemulate")
            save_project = self.app_menu.addAction("Save Project…", self.save_project, QKeySequence.StandardKey.Save)
            load_project = self.app_menu.addAction("Load Project…", self.load_project, QKeySequence.StandardKey.Open)
            self.app_menu.addSeparator()
            self.save_preset = self.app_menu.addAction("Save Preset…", self.save_settings_preset)
            self.load_preset = self.app_menu.addAction("Load Preset…", self.load_settings_preset)
            self.app_menu.addSeparator()
            self.settings_action = self.app_menu.addAction("Settings…", lambda: PathSettings(self).exec())
            self.settings_action.setMenuRole(QAction.MenuRole.PreferencesRole)
            self.settings_action.setShortcut(QKeySequence.StandardKey.Preferences)
            self.project_actions = (save_project, load_project, self.save_preset, self.load_preset, self.settings_action)
            if sys.platform == "darwin" and self.menuBar().isNativeMenuBar():
                for action in self.project_actions[:-1]:
                    action.setMenuRole(QAction.MenuRole.ApplicationSpecificRole)
            self.theme_menu = self.menuBar().addMenu("View").addMenu("Theme")
            help_menu = self.menuBar().addMenu("Help")
            help_menu.addAction("View Help", self.view_help, QKeySequence.StandardKey.HelpContents)
            help_menu.addAction("Search Help…", lambda: self.view_help(search=True))
            self.help_viewer = None
            self.follow_system = not self.preferences.contains("appearance") or self.preferences.value(
                "follow_system", False, type=bool)
            self.theme_actions = {}
            self.theme_menu.aboutToShow.connect(self.refresh_themes)
            self.build_theme_menu()

        def enable_project_actions(self, enabled):
            for action in self.project_actions:
                action.setEnabled(enabled)

        def view_help(self, search=False):
            from .help_viewer import HelpViewer
            if self.help_viewer is None:
                self.help_viewer = HelpViewer(self)
            if not search:
                self.help_viewer.search.clear()
                self.help_viewer.open_page("index.md")
            self.help_viewer.show()
            self.help_viewer.raise_()
            self.help_viewer.activateWindow()
            if search:
                self.help_viewer.search.setFocus()
                self.help_viewer.search.selectAll()

        def build_theme_menu(self):
            self.theme_menu.clear()
            self.theme_actions.clear()
            if hasattr(self, "theme_group"):
                self.theme_group.deleteLater()
            self.theme_group = QActionGroup(self.theme_menu)
            for name in ("Daybreak", "Midnight", "Sepia", *sorted(set(THEMES) - {"Daybreak", "Midnight", "Sepia"})):
                action = self.theme_menu.addAction(name.replace("&", "&&"))
                action.setCheckable(True)
                action.setChecked(name == self.theme.currentText())
                action.triggered.connect(lambda checked=False, value=name: self.select_theme(value))
                self.theme_group.addAction(action)
                self.theme_actions[name] = action
            self.theme_menu.addSeparator()
            self.theme_menu.addAction("Custom", self.custom_theme)

        def refresh_themes(self):
            current = self.theme.currentText()
            errors = load_themes()
            if errors:
                self.status.setText("Theme warning · " + errors[0])
            with QSignalBlocker(self.theme):
                self.theme.clear()
                self.theme.addItems(list(THEMES))
                self.theme.setCurrentText(current if current in THEMES else system_theme())
            self.build_theme_menu()
            self.change_theme(self.theme.currentText())

        def select_theme(self, name):
            self.follow_system = False
            self.preferences.setValue("follow_system", False)
            self.theme.setCurrentText(name)

        def system_scheme_changed(self, scheme):
            if self.follow_system:
                self.theme.setCurrentText(system_theme())

        def custom_theme(self):
            editor = ThemeEditor(self, self.theme.currentText())
            accepted = editor.exec()
            THEMES.pop("Preview", None)
            self.refresh_themes()
            if accepted:
                self.select_theme(editor.name.text().strip())

        def base_dir(self, key):
            default = str(default_output()) if key in ("output", "album_root") else str(Path.home())
            if key in ("groovee", "sections"):
                default = ""
            return self.preferences.value("paths/" + key) or default

        def save_project(self):
            from PySide6.QtCore import QSaveFile, QIODevice
            title = self.project.name if self.project else "Untitled"
            path, _ = QFileDialog.getSaveFileName(self, "Save Stemulate project",
                str(Path(self.base_dir("output")) / (title + ".stemulate")), "Stemulate projects (*.stemulate)")
            if not path:
                return
            if Path(path).suffix.lower() != ".stemulate":
                path += ".stemulate"
            document = {"version": 1, "settings": self.settings_values(),
                        "results": str(self.project.absolute()) if self.project else None}
            file = QSaveFile(path)
            data = json.dumps(document, indent=2).encode()
            if not file.open(QIODevice.OpenModeFlag.WriteOnly) or file.write(data) != len(data) or not file.commit():
                self.status.setText("Unable to save project · " + file.errorString())
                return
            self.status.setText("Project saved · " + path)

        def load_project(self):
            path, _ = QFileDialog.getOpenFileName(self, "Load Stemulate project", self.base_dir("output"),
                "Stemulate projects (*.stemulate manifest.json)")
            if not path:
                return
            try:
                file = Path(path)
                values = None
                if file.name == "manifest.json":
                    project = file.parent
                else:
                    document = json.loads(file.read_text(encoding="utf-8"))
                    values = self.validate_settings(document)
                    project = Path(document["results"]) if document["results"] else None
                if project:
                    manifest = json.loads((project / "manifest.json").read_text(encoding="utf-8"))
                    tracks = manifest["tracks"]
                    separation = Separation(**(manifest.get("separation_settings") or {}))
                    separation.validate()
                    if not isinstance(tracks, dict) or not tracks or any(
                            name not in STEMS or not isinstance(track["engine"], str) for name, track in tracks.items()):
                        raise ValueError("Invalid project tracks")
                    if not isinstance(manifest["bpm"], (int, float)) or not 20 <= manifest["bpm"] <= 300:
                        raise ValueError("Invalid project tempo")
                    if manifest["stem_format"] not in ("both", "wav", "midi"):
                        raise ValueError("Unknown project format")
                    if manifest.get("key") and not isinstance(manifest["key"]["name"], str):
                        raise ValueError("Invalid key name")
                    if not isinstance(manifest.get("max_fret", 24), int):
                        raise ValueError("Invalid maximum fret")
                    for name in ("guitar", "bass"):
                        if name + "_tuning" in manifest or (manifest.get("auto_" + name) and name in tracks):
                            parse_tuning(format_tuning(manifest[name + "_tuning"]), name)
                    if not isinstance(manifest.get("tempo_mode", ""), str):
                        raise ValueError("Invalid tempo mode")
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                self.status.setText("Could not load project · " + str(exc))
                return
            self.queue.hide()
            self.batch_projects.clear()
            self.open_batch.hide()
            self.console.clear()
            self.details.setChecked(False)
            self.details.hide()
            if values:
                self.select_theme(values["appearance"])
                self.apply_settings(values)
            else:
                self.batch.setChecked(False)
                self.source.setText(str(project) if (project / "stems").is_dir() else "")
                self.bpm.setValue(manifest["bpm"])
                if manifest.get("audio_format") in ("wav", "mp3"):
                    self.audio_format = manifest["audio_format"]
                    self.mp3_bitrate = manifest.get("mp3_bitrate") or 320
                    self.update_audio_labels()
                if self.sep.findText(manifest.get("separator") or "") >= 0:
                    self.sep.setCurrentText(manifest["separator"])
                    self.separation = separation
                self.auto_instruments = False
                self.fret.setValue(manifest.get("max_fret", 24))
                self.stem_format.setCurrentIndex(self.stem_format.findData(manifest["stem_format"]))
                self.song_sections.setChecked(bool(manifest.get("split_sections")))
                self.whole_song.setChecked(not manifest.get("split_sections"))
                for name, box in self.instruments.items():
                    box.setChecked(name in tracks)
                for row in (self.guitar_tuning, self.bass_tuning):
                    if row.instrument + "_tuning" in manifest:
                        row.set_pitches(tuple(manifest[row.instrument + "_tuning"]))
                    else:
                        row.select_preset(0)
            summary = self.show_project(project) or []
            self.status.setText(" · ".join(["Project loaded", *summary, path]))

        def show_player(self):
            from .player import Player
            self.preview.stop()
            try:
                player = Player(self, self.project, self.project_tracks)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                self.status.setText("Unable to open clips · " + str(exc))
                return
            player.exec()
            player.deleteLater()

        def reuse_project(self):
            if self.project:
                self.source.setText(str(self.project))
                self.batch.setChecked(False)
                self.status.setText("Previous project selected. Choose instruments and transcribe without separation.")
        def append_log(self, message):
            self.details.show()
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
            if message.startswith(("MPS separation failed", "CUDA separation failed")):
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
            if self.worker is not None and self.worker.control.cancelled:
                return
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
        def button(self, name, callback, tip=""):
            b = QPushButton(name)
            b.clicked.connect(callback)
            b.setToolTip(tip)
            return b
        def field(self, edit, callback):
            row = QHBoxLayout()
            row.addWidget(edit)
            row.addWidget(self.button("Browse…", callback, edit.toolTip()))
            return row
        def folder(self, edit):
            p = QFileDialog.getExistingDirectory(self, "Choose folder", edit.text() or str(Path.home()))
            if p: edit.setText(p)
        def stem_folder(self):
            self.choose_source_folder(False)
        def batch_folder(self):
            self.choose_source_folder(True)
        def choose_source_folder(self, batch):
            path = QFileDialog.getExistingDirectory(self, "Choose WAV batch folder" if batch else "Choose separated stems",
                                                    self.source.text() or self.base_dir("input"))
            if path:
                self.source.setText(path)
                self.batch.setChecked(batch)
                if batch:self.refresh_album()
        def file_source(self):
            p, _ = QFileDialog.getOpenFileName(self, "Choose local audio", self.base_dir("input"), "Audio (*.wav *.mp3 *.flac *.aiff *.aif *.m4a *.ogg *.aac)")
            if p:
                self.source.setText(p)
                self.batch.setChecked(False)
        def json_file(self, edit):
            p, _ = QFileDialog.getOpenFileName(self, "Choose JSON configuration", self.base_dir("config"), "JSON (*.json)")
            if p: edit.setText(p)
        def clear_project_pitch(self):
            self.key_label.setText("Not detected")
            self.key_label.setToolTip("Use Detect Pitch to estimate the dominant pitch and key.")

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
                             separator=self.sep.currentText(), device=self.device.currentText(), separation=self.separation, gpu_limit=self.gpu_limit,
                             reuse_cache=self.cache.isChecked() and bool(self.output.text().strip()))
                if instrument and getattr(self, f"{instrument}_tuning").preset.currentIndex() != 0:
                    setattr(cfg, instrument, parse_tuning(getattr(self, instrument).text(), instrument))
                cfg.validate()
            except ValueError as error:
                self.status.setText(str(error))
                return
            self.enable_project_actions(False)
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
            self.analysis_busy = BusyDialog(self, self.status.text())
            self.analysis_worker.start()

        def analysis_result(self, message, suggestions):
            self.analysis_busy.accept()
            self.status.setText(message)
            if "instruments" in suggestions:
                self.auto_instruments = True
                for name, box in self.instruments.items():
                    box.setChecked(name in suggestions["instruments"])
                return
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
                else:
                    for name, pitches in suggestions.items():
                        getattr(self, f"{name}_tuning").set_pitches(pitches)

        def analysis_finished(self):
            self.analysis_busy.accept()
            self.analysis_busy.deleteLater()
            self.analysis_worker.deleteLater()
            self.analysis_worker = None
            self.enable_project_actions(True)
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
                    bpm=self.bpm.value() or self.fallback_bpm.value(),
                    auto_bpm=self.bpm.value() == 0,
                    auto_instruments=self.auto_instruments,
                    auto_guitar=self.guitar_tuning.preset.currentIndex() == 0,
                    auto_bass=self.bass_tuning.preset.currentIndex() == 0,
                    split_sections=self.song_sections.isChecked(),
                    device=device, separator=self.sep.currentText(), separation=self.separation,
                    audio_format=self.audio_format, mp3_bitrate=self.mp3_bitrate, gpu_limit=self.gpu_limit,
                    pitch_runtime=self.runtime.currentText(), max_fret=self.fret.value(),
                    instruments=tuple(name for name, box in self.instruments.items() if box.isChecked()),
                    reuse_cache=self.cache.isChecked(), stem_format=self.stem_format.currentData())
                if cfg.stem_format != "wav":
                    cfg.limit_playable_range = self.limit_playable_range.isChecked()
                    cfg.pitch_sensitivity = self.pitch_sensitivity.currentData()
                    cfg.single_note_bass = self.single_note_bass.isChecked()
                    if not cfg.auto_guitar:
                        cfg.guitar = parse_tuning(self.guitar.text(), "guitar")
                    if not cfg.auto_bass:
                        cfg.bass = parse_tuning(self.bass.text(), "bass")
                    cfg.drum_map = opt(self.map)
                    cfg.drum_adapter = opt(self.adapter)
                    cfg.groovee_dir = opt(self.groovee)
                cfg.validate()
                files = discover_wavs(cfg.source) if self.batch.isChecked() else None
                if files is None:
                    existing = matching_project(cfg.output, cfg.source)
                    if existing is not None:
                        overwrite = confirm_overwrite(self, existing)
                        if overwrite is None:
                            return
                        if existing == cfg.output:
                            cfg.output = existing.parent
                        if overwrite:
                            cfg.replace_project = existing
                            cfg.validate()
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
            self.enable_project_actions(False)
            self.start.setEnabled(False); self.settings.setEnabled(False); self.panel.setEnabled(False)
            self.preview.stop()
            self.cancel_job.setEnabled(True)
            self.cancel_job.show()
            self.progress.show()
            self.pause_job.setVisible(JobControl.supported)
            self.open.hide()
            self.reuse.hide()
            self.result_stack.show()
            self.details.show()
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
            self.worker.failed.connect(self.job_failed)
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
            self.open.setVisible(self.project is not None)
            self.reuse.setVisible(self.project is not None and (self.project/"stems").is_dir())
            self.result_stack.setVisible(self.project is not None or self.worker is not None)
            self.open.setEnabled(self.project is not None)
            self.reuse.setEnabled(self.project is not None and self.worker is None and (self.project/"stems").is_dir())
            if self.project is None:
                return
            manifest = json.loads((self.project/"manifest.json").read_text())
            self.project_tracks = manifest["tracks"]
            self.live_wav.setEnabled(any("stem" in track for track in manifest["tracks"].values()))
            self.live_midi.setEnabled(any("midi" in track for track in manifest["tracks"].values()))
            self.live_formats.setExclusive(False)
            for button in self.live_formats.buttons():
                button.setChecked(False)
            self.live_formats.setExclusive(True)
            self.generate_live.setEnabled(False)
            self.live_actions.setEnabled(self.worker is None)
            summary = []
            if manifest.get("tempo_mode", "").startswith("automatic"):
                label = "Fallback" if "fallback" in manifest["tempo_mode"] else "Detected"
                summary.append(f"{label} tempo · {manifest['bpm']:g} BPM")
            if "key" in manifest:
                key = manifest["key"]
                summary.append(f"Estimated key · {key['name']}" if key else "Key undetermined")
                self.key_label.setText(summary[-1])
            for name in ("guitar", "bass"):
                if manifest.get(f"auto_{name}") and name in manifest["tracks"]:
                    summary.append(f"{name.capitalize()} tuning · {format_tuning(manifest[f'{name}_tuning'])}")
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
        def live_format_changed(self, button, checked):
            if checked:
                self.generate_live.setEnabled(True)
                self.open_live.hide()

        def generate_live_set(self):
            selected = self.live_formats.checkedButton()
            if self.project is None or self.live_worker.isRunning() or selected is None:
                return
            self.live_worker.options = {"live_project": self.project, "midi": selected is self.live_midi}
            self.start.setEnabled(False)
            self.live_actions.setEnabled(False)
            self.queue.setEnabled(False)
            self.open_live.hide()
            self.status.setText("Generating Ableton Live Set…")
            self.live_busy = BusyDialog(self, self.status.text())
            self.live_worker.start()

        def live_exported(self, path):
            self.live_path = path
            self.open_live.show()
            self.status.setText(f"Ableton Live Set saved at {path}")

        def enable_live_actions(self):
            self.live_busy.accept()
            self.live_busy.deleteLater()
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
        def cancel_transcription(self):
            if self.worker is None:
                return
            if not self.worker.control.cancel():
                if self.worker.control.paused:
                    self.toggle_job_pause()
                self.status.setText("Finishing the saved project…")
                return
            self.worker.requestInterruption()
            self.cancel_job.setEnabled(False)
            self.pause_job.setEnabled(False)
            self.stop.setEnabled(False)
            self.timer.stop()
            self.started = 0.0
            self.status.setText("Cancelling transcription…")

        def job_failed(self, message):
            if self.worker.control.cancelled:
                self.timer.stop()
                self.started = 0.0
                self.status.setText("Transcription cancelled.")
            else:
                self.error(message)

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
            path=next((p for p in reversed(paths) if p.is_file() and p.stem==name and p.suffix in (".wav", ".mp3")),None)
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
            if status == "Not processed" and self.worker.control.cancelled and self.queue.item(index, 1).text() == "Running":
                status = "Cancelled"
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
            prefix = "Batch cancelled · " if self.worker.control.cancelled else "Batch stopped · " if result.skipped else "Batch finished · "
            self.status.setText(prefix + result.summary())
            self.progress.setValue(int(len(result.items)*100/result.total))
            self.open_batch.setEnabled(self.batch_output.is_dir())
            self.stop.setEnabled(False)
        def open_batch_output(self):
            if self.batch_output is not None:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.batch_output)))
        def restore_results_view(self):
            self.preloader.stop()
            self.cancel_job.hide()
            self.pause_job.hide()
            self.stop.hide()
            self.progress.hide()
            self.result_stack.setVisible(self.project is not None)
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
            self.details.setChecked(True)
            self.status.setText("Transcription failed. See log.")
            self.append_log(message)
            self.timer.stop(); self.started = 0.0
            self.progress.setRange(0,100); self.progress.setValue(0)
            QMessageBox.critical(self, "Transcription failed", message)
        def finished(self):
            self.restore_results_view()
            self.live_actions.setEnabled(True)
            self.enable_project_actions(True)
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
                QMessageBox.information(self, "Transcription running", "Wait for transcription to finish or click Cancel transcription before closing.")
                event.ignore()
            else:
                self.cancel_album_detection()
                for worker in tuple(self.album_workers):
                    if worker.isRunning() and not worker.wait(3000):
                        QMessageBox.information(self,"Checking metadata","Please wait for the local metadata reader to finish.")
                        event.ignore()
                        return
                self.preview.stop()
                self.save_preferences()
                event.accept()
    # Cocoa falls back to argv[0] for an unbundled interpreter.
    app = QApplication(["Stemulate", *sys.argv[1:]])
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
