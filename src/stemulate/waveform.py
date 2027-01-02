"""Synchronized overview of supplied stems and editable, named clip ranges."""
from pathlib import Path
import tempfile
import wave

import numpy as np
from PySide6.QtCore import Qt, QThread, Signal, QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QSlider, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .appearance import colors
from .domain import STEMS
from .sections import inspect_stems, selected_sections


def overview(project):
    """Read bounded blocks and retain only a min/max envelope for each stem."""
    with tempfile.TemporaryDirectory(prefix="stemulate-waveforms-") as folder:
        source = project / "stems" if (project / "stems").is_dir() else project
        if any((source / f"{name}.mp3").is_file() for name in STEMS):
            from .models import normalize
            for name in STEMS:
                path = source / f"{name}.mp3"
                if path.is_file():
                    normalize(path, Path(folder) / f"{name}.wav")
            project = Path(folder)
        stems = inspect_stems(project)
        first = next(iter(stems.values()))
        stride = max(1, (first.frames + 32767) // 32768)
        peaks = {}
        for name, stem in stems.items():
            blocks = []
            with wave.open(str(stem.path), "rb") as wav:
                while data := wav.readframes(stride * 256):
                    samples = np.frombuffer(data, dtype="<i2")
                    step = stride * stem.channels
                    if len(samples) % step:
                        samples = np.pad(samples, (0, -len(samples) % step))
                    samples = samples.reshape(-1, step)
                    blocks.append(np.column_stack((samples.min(axis=1), samples.max(axis=1))))
            peaks[name] = np.concatenate(blocks).astype(np.float32) / 32768
        return first.frames, first.rate, peaks


class Reader(QThread):
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, parent, project):
        super().__init__(parent)
        self.project = project

    def run(self):
        try:
            self.loaded.emit(overview(self.project))
        except (OSError, ValueError, RuntimeError, wave.Error, EOFError) as exc:
            self.failed.emit(str(exc))


class Timeline(QWidget):
    selected = Signal(float, float)

    def __init__(self, palette):
        super().__init__()
        self.palette = palette
        self.peaks = {}
        self.ranges = []
        self.selection = None
        self.origin = None
        self.duration = 0
        self.setMinimumHeight(170)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def time_at(self, event):
        return max(0, min(self.duration, event.position().x() * self.duration / self.width()))

    def mousePressEvent(self, event):
        if self.duration and event.button() == Qt.MouseButton.LeftButton:
            self.origin = self.time_at(event)

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            self.selection = sorted((self.origin, self.time_at(event)))
            self.update()

    def mouseReleaseEvent(self, event):
        if self.origin is not None:
            start, end = sorted((self.origin, self.time_at(event)))
            self.origin = None
            if end > start:
                self.selected.emit(start, end)

    def paintEvent(self, event):
        if not self.peaks:
            return
        painter = QPainter(self)
        c = self.palette
        painter.fillRect(event.rect(), QColor(c["field"]))
        scale = self.width() / self.duration
        height = (self.height() - 24) / len(self.peaks)
        for row, (name, data) in enumerate(self.peaks.items()):
            middle = 24 + (row + .5) * height
            painter.setPen(QPen(QColor(c["stems"][name]), 1))
            x0, x1 = max(0, event.rect().left()), min(self.width(), event.rect().right() + 1)
            edges = np.linspace(x0, x1, x1-x0+1) * len(data) / self.width()
            for x, (left, right) in enumerate(zip(edges, edges[1:]), x0):
                part = data[int(left):max(int(left)+1, int(right))]
                if part.size:
                    lo, hi = part[:, 0].min(), part[:, 1].max()
                    painter.drawLine(x, round(middle-hi*height*.45), x, round(middle-lo*height*.45))
        for item in self.ranges:
            x = item["start_seconds"] * scale
            width = item["end_seconds"] * scale - x
            painter.fillRect(QRectF(x, 0, width, 24), QColor(c["wash"]))
            painter.setPen(QColor(c["text"]))
            painter.drawText(QRectF(x+4, 0, max(0, width-8), 24), Qt.AlignmentFlag.AlignVCenter, item["name"])
        if self.selection:
            start, end = self.selection
            shade = QColor(c["accent"])
            shade.setAlpha(65)
            painter.fillRect(QRectF(start * scale, 0, (end-start) * scale, self.height()), shade)
            painter.setPen(QColor(c["accent"]))
            for point in (start, end):
                painter.drawLine(round(point * scale), 0, round(point * scale), self.height())


class WaveformEditor(QDialog):
    def __init__(self, parent, project, ranges):
        super().__init__(parent)
        self.project = project
        self.ranges = list(ranges)
        self.setWindowTitle("Waveform selections")
        self.resize(980, 670)
        layout = QVBoxLayout(self)
        self.status = QLabel("Reading stems…")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.panel = QWidget()
        layout.addWidget(self.panel, 1)
        area = QVBoxLayout(self.panel)
        self.timeline = Timeline(colors(parent.parent().theme.currentText()))
        self.timeline.selected.connect(self.select_range)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.timeline)
        self.labels = QVBoxLayout()
        self.labels.setContentsMargins(0, 24, 0, 0)
        tracks = QHBoxLayout()
        tracks.addLayout(self.labels)
        tracks.addWidget(self.scroll, 1)
        area.addLayout(tracks, 2)
        row = QHBoxLayout()
        row.addWidget(QLabel("Zoom"))
        zoom = QSlider(Qt.Orientation.Horizontal)
        zoom.setRange(1, 32)
        zoom.valueChanged.connect(lambda value: self.timeline.setMinimumWidth(self.scroll.viewport().width() * value))
        row.addWidget(zoom)
        self.start = QDoubleSpinBox()
        self.end = QDoubleSpinBox()
        for title, field in (("Start", self.start), ("End", self.end)):
            field.setDecimals(6)
            field.setSuffix(" s")
            field.valueChanged.connect(self.update_selection)
            row.addWidget(QLabel(title))
            row.addWidget(field)
        area.addLayout(row)
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Section name")
        row.addWidget(self.name)
        self.parts = {}
        self.part_row = row
        area.addLayout(row)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Section", "Start (s)", "End (s)", "Instruments"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellClicked.connect(self.edit)
        area.addWidget(self.table, 1)
        row = QHBoxLayout()
        for label, callback in (("Add selection", self.add), ("Update selected", self.replace), ("Remove", self.remove)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            row.addWidget(button)
        area.addLayout(row)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.panel.setEnabled(False)
        self.buttons.setEnabled(False)
        self.reader = Reader(self, project)
        self.reader.loaded.connect(self.loaded)
        self.reader.failed.connect(self.status.setText)
        self.reader.finished.connect(self.ready)
        self.reader.start()

    def ready(self):
        self.buttons.setEnabled(True)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.ranges) and bool(self.timeline.peaks))

    def loaded(self, result):
        self.frames, self.rate, peaks = result
        self.timeline.duration = self.frames / self.rate
        self.timeline.peaks = peaks
        self.timeline.setMinimumHeight(24 + 52 * len(peaks))
        self.timeline.update()
        self.panel.setEnabled(True)
        for field in (self.start, self.end):
            field.setMaximum(self.timeline.duration)
        for name in peaks:
            label = QLabel(name.capitalize())
            label.setStyleSheet(f"color: {self.timeline.palette['stems'][name]}")
            self.labels.addWidget(label, 1)
            box = QCheckBox(name.capitalize())
            box.setProperty("stem", name)
            box.setChecked(True)
            self.parts[name] = box
            self.part_row.addWidget(box)
        self.refresh()
        self.status.setText("Drag across the waveforms. Name the range, choose its instruments and click Add selection.")

    def select_range(self, start, end):
        self.start.setValue(start)
        self.end.setValue(end)
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self.name.setText(f"Section {len(self.ranges)+1:02d}")
        for box in self.parts.values():
            box.setChecked(True)

    def update_selection(self):
        self.timeline.selection = sorted((self.start.value(), self.end.value()))
        self.timeline.update()

    def edit(self, row, column):
        self.table.selectRow(row)
        item = self.ranges[row]
        self.name.setText(item["name"])
        self.start.setValue(item["start_seconds"])
        self.end.setValue(item["end_seconds"])
        for name, box in self.parts.items():
            box.setChecked(name in item["instruments"])

    def add(self, row=None):
        names = [name for name, box in self.parts.items() if box.isChecked()]
        if not names:
            self.status.setText("Select at least one instrument.")
            return
        item = dict(name=self.name.text().strip(), start_seconds=self.start.value(),
                    end_seconds=self.end.value(), instruments=names)
        updated = list(self.ranges)
        if row is None:
            updated.append(item)
        else:
            updated[row] = item
        try:
            selected_sections(updated, self.frames, self.rate)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.ranges = sorted(updated, key=lambda value: value["start_seconds"])
        self.refresh()
        self.table.selectRow(self.ranges.index(item))
        self.status.setText("Drag another range, or select a row to adjust it.")

    def replace(self):
        if self.table.currentRow() >= 0:
            self.add(self.table.currentRow())

    def remove(self):
        if self.table.currentRow() >= 0:
            self.ranges.pop(self.table.currentRow())
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
            self.refresh()

    def refresh(self):
        self.timeline.ranges = self.ranges
        self.timeline.update()
        self.table.setRowCount(len(self.ranges))
        for row, item in enumerate(self.ranges):
            for col, value in enumerate((item["name"], f'{item["start_seconds"]:.6f}',
                                        f'{item["end_seconds"]:.6f}', ", ".join(item["instruments"]))):
                self.table.setItem(row, col, QTableWidgetItem(value))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.ranges))

    def reject(self):
        if not self.reader.isRunning():
            super().reject()
