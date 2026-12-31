"""Audition exported clips with a single sample clock for all active parts."""
from contextlib import ExitStack
import json
from pathlib import Path
import wave
import tempfile

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .appearance import colors
from .domain import STEMS
from .midi import read_section_midi


def scenes(project, tracks):
    directory = project / "section-clips"
    arrangement = directory / "arrangement.json"
    if arrangement.is_file():
        rows = json.loads(arrangement.read_text(encoding="utf-8"))["sections"]
    else:
        directory = project
        rows = [{"name": "Whole song", "clips": {
            name: {"audio": track.get("stem"), "midi": track.get("midi")}
            for name, track in tracks.items()
        }}]
    for row in rows:
        clips = {}
        for name, clip in row["clips"].items():
            if name not in STEMS:
                continue
            path = (directory / (clip.get("audio") or clip["midi"])).resolve()
            if not path.is_relative_to(directory.resolve()) or path.suffix.lower() not in (".wav", ".mp3", ".mid"):
                raise ValueError("Invalid clip path")
            clips[name] = path
        yield row["name"], clips


class Mixer:
    def __init__(self, paths, resources):
        self.audio = []
        self.notes = []
        self.rate = None
        self.length = self.position = 0
        for path in paths:
            if path.suffix.lower() == ".mp3":
                from .models import normalize
                folder = resources.enter_context(tempfile.TemporaryDirectory(prefix="stemulate-play-"))
                pcm = Path(folder) / "clip.wav"
                normalize(path, pcm)
                path = pcm
            if path.suffix.lower() == ".wav":
                source = resources.enter_context(wave.open(str(path)))
                self.rate = self.rate or source.getframerate()
                if (source.getframerate() != self.rate or source.getsampwidth() != 2
                        or source.getnchannels() not in (1, 2)):
                    raise ValueError("Use mono or stereo 16-bit WAV clips with matching rates.")
                self.audio.append(source)
                self.length = max(self.length, source.getnframes())
        self.rate = self.rate or 44100
        for path in paths:
            if path.suffix.lower() == ".mid":
                events, seconds, bpm = read_section_midi(path)
                self.length = max(self.length, round(seconds * self.rate))
                for event in events:
                    start = round(event.start * 60 / bpm * self.rate)
                    end = round(event.end * 60 / bpm * self.rate)
                    self.notes.append((start, end, event))
        self.notes.sort(key=lambda event: event[0])
        self.next_note = 0
        self.active = []
        self.count = len(paths)

    def read(self, frames):
        frames = min(frames, self.length - self.position)
        mix = np.zeros((frames, 2))
        for source in self.audio:
            data = np.frombuffer(source.readframes(frames), dtype="<i2").reshape(-1, source.getnchannels())
            mix[:len(data)] += data
        while self.next_note < len(self.notes) and self.notes[self.next_note][0] < self.position + frames:
            self.active.append(self.notes[self.next_note])
            self.next_note += 1
        self.active = [event for event in self.active if event[1] > self.position]
        for start, end, note in self.active:
            left = max(start, self.position)
            right = min(end, self.position + frames)
            if right <= left:
                continue
            t = np.arange(left - start, right - start) / self.rate
            envelope = np.minimum(1, np.minimum(t / .008, ((end-start) / self.rate - t) / .035))
            tone = np.sin(2 * np.pi * 440 * 2 ** ((note.pitch - 69) / 12) * t)
            mix[left-self.position:right-self.position] += (tone * envelope * 9000 * note.velocity / 127)[:, None]
        self.position += frames
        return np.clip(mix / max(1, self.count ** .5), -32768, 32767).astype("<i2").tobytes()


class Player(QDialog):
    def __init__(self, parent, project, tracks):
        super().__init__(parent)
        self.setWindowTitle("Stemulate · Clip player")
        self.resize(780, 420)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.feed)
        self.resources = ExitStack()
        self.sink = None
        self.status = QLabel("Select clips and press Play, or launch a whole row.")
        self.status.setWordWrap(True)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        play = QPushButton("Play selected")
        play.clicked.connect(self.play)
        stop = QPushButton("Stop")
        stop.clicked.connect(self.stop)
        controls.addWidget(play)
        controls.addWidget(stop)
        controls.addWidget(self.status, 1)
        layout.addLayout(controls)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        grid = QGridLayout(panel)
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        rows = list(scenes(project, tracks))
        instruments = [name for name in STEMS if any(name in clips for _, clips in rows)]
        palette = colors(parent.theme.currentText())
        for col, name in enumerate(instruments, 1):
            label = QLabel(name.capitalize())
            label.setStyleSheet("font-weight: bold; color: " + palette["stems"][name])
            grid.addWidget(label, 0, col)
        self.clips = {}
        for row, (title, clips) in enumerate(rows, 1):
            launch = QPushButton("▶ " + title)
            launch.clicked.connect(lambda checked=False, index=row: self.launch(index))
            grid.addWidget(launch, row, 0)
            for col, name in enumerate(instruments, 1):
                if name in clips:
                    path = clips[name]
                    button = QPushButton("MIDI" if path.suffix.lower() == ".mid" else path.suffix[1:].upper())
                    button.setToolTip(f"{title} · {name} · {path.name}")
                    button.setObjectName("stemLayout")
                    button.setCheckable(True)
                    button.clicked.connect(lambda checked, item=button: self.select(item, checked))
                    self.clips[button] = (row, name, path)
                    grid.addWidget(button, row, col)
        grid.setRowStretch(len(rows)+1, 1)
        self.finished.connect(self.stop)

    def select(self, item, checked):
        if checked:
            for button, (_, name, _) in self.clips.items():
                if button != item and name == self.clips[item][1]:
                    button.setChecked(False)

    def launch(self, row):
        for button, (index, _, _) in self.clips.items():
            button.setChecked(index == row)
        self.play()

    def play(self):
        self.stop()
        paths = [path for button, (_, _, path) in self.clips.items() if button.isChecked()]
        if not paths:
            self.status.setText("Select a clip first.")
            return
        try:
            self.mixer = Mixer(paths, self.resources)
            device = QMediaDevices.defaultAudioOutput()
            fmt = QAudioFormat()
            fmt.setChannelCount(2)
            fmt.setSampleRate(self.mixer.rate)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if device.isNull() or not device.isFormatSupported(fmt):
                raise ValueError("No compatible audio output available.")
            self.sink = QAudioSink(device, fmt, self)
            self.output = self.sink.start()
            if self.output is None:
                raise ValueError("Could not start audio output.")
            self.pending = b""
            self.status.setText("Playing · MIDI uses a simple tone preview" if self.mixer.notes else "Playing")
            self.timer.start(15)
            self.feed()
        except (OSError, ValueError, RuntimeError, wave.Error, EOFError) as exc:
            self.stop()
            self.status.setText(str(exc))

    def feed(self):
        try:
            if self.sink.error() not in (QAudio.Error.NoError, QAudio.Error.UnderrunError):
                raise ValueError("Audio playback stopped.")
            if not self.pending and self.mixer.position == self.mixer.length:
                if self.sink.state() == QAudio.State.IdleState:
                    self.stop()
                return
            if not self.pending:
                self.pending = self.mixer.read(min(4096, self.sink.bytesFree() // 4))
            if self.pending:
                count = self.output.write(self.pending)
                if count < 0:
                    raise ValueError("Audio output failed.")
                self.pending = self.pending[count:]
        except (OSError, ValueError, wave.Error) as exc:
            self.stop()
            self.status.setText(str(exc))

    def stop(self):
        self.timer.stop()
        if self.sink is not None:
            self.sink.reset()
            self.sink.deleteLater()
            self.sink = None
        self.resources.close()
        self.status.setText("Stopped")
