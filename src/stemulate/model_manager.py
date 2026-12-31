"""Settings page for the official Demucs checkpoint cache."""
from PySide6.QtCore import QThread, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from .model_catalog import CATALOG, checkpoint_dir, download, status


class DownloadWorker(QThread):
    progress = Signal(int, int, object, object)
    result = Signal(str)

    def __init__(self, parent, name):
        super().__init__(parent)
        self.name = name

    def run(self):
        try:
            download(self.name, self.progress.emit, self.isInterruptionRequested)
        except Exception as exc:
            self.result.emit(str(exc))
        else:
            self.result.emit("")


class ModelManager(QWidget):
    def __init__(self, parent, selector):
        super().__init__(parent)
        self.selector = selector
        self.worker = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Demucs 4 models"))
        self.catalog = QComboBox()
        self.catalog.addItems(list(CATALOG))
        self.catalog.setCurrentText(selector.currentText())
        layout.addWidget(self.catalog)
        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.bar = QProgressBar()
        self.bar.hide()
        layout.addWidget(self.bar)
        row = QHBoxLayout()
        self.install = QPushButton("Download")
        self.install.clicked.connect(self.start)
        self.use = QPushButton("Use model")
        self.use.clicked.connect(self.select)
        self.cancel = QPushButton("Cancel download")
        self.cancel.clicked.connect(self.stop)
        self.cancel.hide()
        row.addWidget(self.install)
        row.addWidget(self.use)
        row.addWidget(self.cancel)
        layout.addLayout(row)
        layout.addStretch()
        folder = QPushButton("Open model folder")
        folder.setEnabled(checkpoint_dir().is_dir())
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(checkpoint_dir()))))
        self.folder = folder
        layout.addWidget(folder)
        for label, url in (("Demucs models on GitHub", "https://github.com/facebookresearch/demucs#available-models"),
                           ("Other model families on GitHub", "https://github.com/nomadkaraoke/python-audio-separator")):
            link = QLabel(f'<a href="{url}">{label}</a>')
            link.setOpenExternalLinks(True)
            layout.addWidget(link)
        self.catalog.currentTextChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        name = self.catalog.currentText()
        state = status(name)
        model = CATALOG[name]
        training = {
            "htdemucs": "MUSDB18-HQ + 800 songs", "htdemucs_ft": "MUSDB18-HQ + 800 songs",
            "hdemucs_mmi": "MUSDB + 800 songs", "mdx": "MUSDB18-HQ",
            "mdx_extra": "Additional data including the MUSDB test split",
        }.get(name.removesuffix("_q"), "Six-stem training mix unspecified")
        self.info.setText(f"{model.description} · {state}\n{len(model.signatures)} checkpoint(s) · {training}")
        self.message.setText("Install diffq in this Python environment to use quantized models."
                             if state == "Requires diffq" else "")
        self.install.setEnabled(state not in ("Installed", "Unavailable", "Requires diffq"))
        self.use.setEnabled(state == "Installed")
        self.folder.setEnabled(checkpoint_dir().is_dir())

    def select(self):
        name = self.catalog.currentText()
        if status(name) == "Installed":
            if self.selector.findText(name) < 0:
                self.selector.addItem(name)
            self.selector.setCurrentText(name)
            self.message.setText(f"{name} selected. Click Save to apply.")

    def start(self):
        if self.worker is not None:
            return
        self.worker = DownloadWorker(self, self.catalog.currentText())
        self.worker.progress.connect(self.update_progress)
        self.worker.result.connect(self.set_result)
        self.worker.finished.connect(self.finished)
        self.catalog.setEnabled(False)
        self.install.setEnabled(False)
        self.use.setEnabled(False)
        self.cancel.setEnabled(True)
        self.cancel.show()
        self.bar.setRange(0, 0)
        self.bar.show()
        self.message.setText("Connecting to the official Demucs checkpoint server…")
        self.worker.start()

    def stop(self):
        if self.worker:
            self.worker.requestInterruption()
            self.cancel.setEnabled(False)
            self.message.setText("Cancelling download…")

    def update_progress(self, index, count, received, total):
        self.bar.setRange(0, 100 if total else 0)
        if total:
            self.bar.setValue(round(100 * received / total))
        self.message.setText(f"Checkpoint {index} of {count} · {received / 1048576:.1f} MiB")

    def set_result(self, error):
        self.error = error

    def finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.catalog.setEnabled(True)
        self.cancel.hide()
        self.bar.hide()
        self.refresh()
        if self.error:
            self.message.setText(self.error)
        else:
            self.select()
