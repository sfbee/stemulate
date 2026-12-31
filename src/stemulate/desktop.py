"""Shared desktop dialogs and short tuning previews."""
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QObject, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .audition import note_pcm
from .domain import Note, MP3_BITRATES, DEVICES
from .model_manager import ModelManager
from .tunings import parse_tuning
from .separation import PRESETS, Separation


class BusyDialog(QDialog):
    def __init__(self, parent, message):
        super().__init__(parent)
        self.setWindowTitle("Stemulate")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        label = QLabel(message)
        label.setWordWrap(True)
        layout.addWidget(label)
        bar = QProgressBar()
        bar.setRange(0, 0)
        layout.addWidget(bar)
        self.show()

    def reject(self):
        pass


class PathSettings(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Stemulate · Settings")
        self.resize(620, 510)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        self.separation = SeparationSettings(parent)
        tabs.addTab(self.separation, "Separation")
        self.models = ModelManager(self, self.separation.model)
        tabs.addTab(self.models, "Models")
        hardware = QWidget()
        tabs.addTab(hardware, "Hardware")
        hardware_form = QFormLayout(hardware)
        self.device = QComboBox()
        self.device.addItems(DEVICES)
        self.device.setCurrentText(parent.device.currentText())
        hardware_form.addRow("Separation device", self.device)
        self.gpu_limit = QSpinBox()
        self.gpu_limit.setRange(0, 100)
        self.gpu_limit.setSingleStep(10)
        self.gpu_limit.setSpecialValueText("Automatic")
        self.gpu_limit.setSuffix("%")
        self.gpu_limit.setValue(parent.gpu_limit)
        self.gpu_limit.setToolTip("Budget for the GPU allocator. Use 0 for automatic or 10–100%.")
        hardware_form.addRow("GPU memory limit", self.gpu_limit)
        self.device.currentTextChanged.connect(lambda device: self.gpu_limit.setEnabled(device != "cpu"))
        self.gpu_limit.setEnabled(self.device.currentText() != "cpu")
        note = QLabel("MPS uses Apple GPUs. CUDA requires a compatible NVIDIA GPU and PyTorch build. "
                      "Automatic mode prefers a compatible GPU. Failed GPU jobs retry on CPU. "
                      "On MPS the limit refers to the recommended working set. On CUDA it refers to "
                      "device memory. For lower memory use, shorten the segment under Separation.")
        note.setWordWrap(True)
        hardware_form.addRow(note)
        output = QWidget()
        tabs.addTab(output, "Output")
        output_form = QFormLayout(output)
        self.audio_format = QComboBox()
        self.audio_format.addItems(["WAV", "MP3"])
        self.audio_format.setCurrentText(parent.audio_format.upper())
        self.bitrate = QComboBox()
        self.bitrate.addItems([f"{rate} kbps" for rate in MP3_BITRATES])
        self.bitrate.setCurrentText(f"{parent.mp3_bitrate} kbps")
        self.audio_format.currentTextChanged.connect(lambda format: self.bitrate.setEnabled(format == "MP3"))
        self.bitrate.setEnabled(parent.audio_format == "mp3")
        output_form.addRow("Audio stems", self.audio_format)
        output_form.addRow("MP3 bitrate", self.bitrate)
        note = QLabel("WAV is lossless. MP3 saves space. MIDI analysis uses uncompressed audio, and section clips and Live Sets use WAV.")
        note.setWordWrap(True)
        output_form.addRow(note)
        folders = QWidget()
        tabs.addTab(folders, "Default folders")
        self.fields = {}
        form = QFormLayout(folders)
        for key, label in (("output", "Save projects"), ("album_root", "Album library root"),
                           ("input", "Local input"), ("presets", "Presets"),
                           ("sections", "Section exports"), ("config", "Drum configurations"),
                           ("groovee", "Groovee MIDI")):
            edit = QLineEdit(parent.base_dir(key))
            edit.setToolTip(f"Default folder for {label.lower()}. Leave blank to use the app default.")
            self.fields[key] = edit
            form.addRow(label, parent.field(edit, lambda field=edit: parent.folder(field)))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.store)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def reject(self):
        if self.models.worker is not None:
            self.models.stop()
            return
        super().reject()

    def store(self):
        if self.models.worker is not None:
            self.models.message.setText("Finish or cancel the model download before saving.")
            return
        if 0 < self.gpu_limit.value() < 10:
            QMessageBox.warning(self, "GPU memory", "Choose automatic or 10–100%.")
            return
        parent = self.parent()
        paths = {}
        for key, field in self.fields.items():
            text = field.text().strip()
            if text == parent.base_dir(key):
                continue
            if text:
                path = Path(text).expanduser()
                if not path.is_absolute() or (path.exists() and not path.is_dir()):
                    QMessageBox.warning(self, "Invalid folder", f"Enter an absolute folder path for {key}.")
                    return
                text = str(path)
            paths[key] = text
        parent.refresh_models()
        parent.device.setCurrentText(self.device.currentText())
        parent.gpu_limit = self.gpu_limit.value()
        parent.audio_format = self.audio_format.currentText().lower()
        parent.mp3_bitrate = int(self.bitrate.currentText().split()[0])
        parent.update_audio_labels()
        parent.separation = self.separation.values()
        parent.sep.setCurrentText(self.separation.model.currentText())
        for key, value in parent.separation_values().items():
            parent.preferences.setValue(key, value)
        for key in ("separator", "device", "audio_format", "mp3_bitrate", "gpu_limit"):
            parent.preferences.setValue(key, parent.settings_values()[key])
        for key, text in paths.items():
            parent.preferences.setValue("paths/" + key, text)
        for key in ("output", "album_root", "groovee"):
            if key in paths:
                getattr(parent, key).setText(parent.base_dir(key))
        parent.preferences.sync()
        self.accept()


class SeparationSettings(QWidget):
    def __init__(self, parent):
        super().__init__()
        form = QFormLayout(self)
        self.profile = QComboBox()
        self.profile.addItems([*PRESETS, "Custom"])
        self.profile.setToolTip("Choose a starting point for the mix. Edit any value to customize it.")
        form.addRow("Genre preset", self.profile)
        self.hint = QLabel("Presets are starting points. More shifts and overlap take longer. Supplied stems skip separation.")
        self.hint.setWordWrap(True)
        self.hint.setObjectName("mutedText")
        form.addRow(self.hint)
        self.model = QComboBox()
        self.model.addItems([parent.sep.itemText(i) for i in range(parent.sep.count())])
        self.model.setCurrentText(parent.sep.currentText())
        self.model.setToolTip(parent.sep.toolTip())
        form.addRow("Demucs model", self.model)
        self.fields = {}

        def choice(key, label, options, tip):
            control = QComboBox()
            for title, value in options:
                control.addItem(title, value)
            control.setToolTip(tip)
            self.fields[key] = control
            form.addRow(label, control)
            control.currentIndexChanged.connect(self.changed)

        def number(key, label, limit, suffix, special, tip, minimum=0):
            control = QSpinBox()
            control.setRange(minimum, limit)
            control.setSuffix(suffix)
            control.setSpecialValueText(special)
            control.setToolTip(tip)
            self.fields[key] = control
            form.addRow(label, control)
            control.valueChanged.connect(self.changed)

        number("shifts", "Demucs shifts", 10, "", "Off", "Average shifted passes to reduce artifacts. More passes take longer.")
        number("overlap", "Demucs overlap", 75, "%", "", "Overlap adjacent chunks to smooth transitions.")
        number("segment", "Demucs segment", 7, " s", "Auto", "Shorter chunks use less memory but provide less musical context.")
        choice("clip_mode", "Output peaks", [("Rescale", "rescale"), ("Clamp", "clamp")],
               "Rescale reduces peak levels. Clamp clips samples outside the output range.")
        choice("resampler", "Resampling to 44.1 kHz", [
            ("FFmpeg · default", "ffmpeg"), ("TorchAudio · Hann", "sinc_interp_hann"),
            ("TorchAudio · Kaiser", "sinc_interp_kaiser")], "Choose the sample-rate conversion for mixes recorded at other rates.")
        number("filter_width", "TorchAudio filter width", 32, "", "", "A wider filter improves frequency selectivity at a higher CPU cost.", 6)
        number("highpass_hz", "TorchAudio high-pass", 40, " Hz", "Off", "Reduce rumble. Higher values may remove low bass.")
        reset = QPushButton("Reset to defaults")
        reset.setToolTip("Restore the original separation options and six-stem model.")
        reset.clicked.connect(self.reset)
        form.addRow(reset)
        self.profile.activated.connect(self.choose)
        self.set_values(parent.separation)

    def reset(self):
        self.model.setCurrentText("htdemucs_6s")
        self.set_values(PRESETS["Default"])

    def choose(self, index):
        name = self.profile.itemText(index)
        if name in PRESETS:
            self.set_values(PRESETS[name])

    def set_values(self, settings):
        for key, field in self.fields.items():
            value = getattr(settings, key)
            if isinstance(field, QComboBox):
                field.setCurrentIndex(field.findData(value))
            else:
                field.setValue(value)
        self.changed()

    def values(self):
        return Separation(**{key: field.currentData() if isinstance(field, QComboBox) else field.value()
                             for key, field in self.fields.items()})

    def changed(self):
        settings = self.values()
        self.fields["filter_width"].setEnabled(settings.resampler != "ffmpeg")
        self.profile.setCurrentText(next((name for name, preset in PRESETS.items() if settings == preset), "Custom"))


class TuningPreview(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.sink = None

    def stop(self):
        if self.sink:
            self.sink.stop()
            self.sink.deleteLater()
            self.sink = None

    def play(self, row):
        from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices
        self.stop()
        try:
            pitches = parse_tuning(row.edit.text(), row.instrument)
        except ValueError as exc:
            self.parent().status.setText(str(exc))
            return
        device = QMediaDevices.defaultAudioOutput()
        fmt = device.preferredFormat()
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if device.isNull() or not device.isFormatSupported(fmt):
            self.parent().status.setText("No compatible audio output available.")
            return
        rate, channels = fmt.sampleRate(), fmt.channelCount()
        gap = bytes(round(.065 * rate) * channels * 2)
        data = gap.join(note_pcm(Note(0, .38, pitch, 95), rate, channels) for pitch in pitches)
        self.sink = QAudioSink(device, fmt, self)
        self.buffer = QBuffer(self.sink)
        self.buffer.setData(data)
        self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.sink.start(self.buffer)
        if self.sink.error() != QAudio.Error.NoError:
            self.parent().status.setText("Unable to play the tuning.")
