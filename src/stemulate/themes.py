"""User palettes are partial TOML overrides of a built-in palette."""
from copy import deepcopy
from pathlib import Path
import re

try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib
    except ImportError:
        # Older installed Python 3.10 runtimes ship Tomli inside pip.
        from pip._vendor import tomli as tomllib

from PySide6.QtCore import Qt, QIODevice, QSaveFile
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QColorDialog, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QLineEdit, QMessageBox,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .appearance import THEMES, apply_theme

BUILTINS = deepcopy(THEMES)


def directory():
    return Path.home() / ".stemulate" / "themes"


def system_theme():
    scheme = QApplication.styleHints().colorScheme()
    return "Daybreak" if scheme == Qt.ColorScheme.Light else "Midnight"


def serialize(palette):
    lines = [f'{key} = "{value}"' for key, value in palette.items() if key != "stems"]
    lines += ["", "[stems]"]
    lines.extend(f'{key} = "{value}"' for key, value in palette["stems"].items())
    return "\n".join(lines) + "\n"


def save(name, palette):
    path = directory() / (name + ".toml")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = serialize(palette).encode()
    file = QSaveFile(str(path))
    if not file.open(QIODevice.OpenModeFlag.WriteOnly) or file.write(data) != len(data) or not file.commit():
        raise OSError(file.errorString())


def load_themes():
    errors = []
    palettes = deepcopy(BUILTINS)
    for name, palette in BUILTINS.items():
        try:
            if not (directory() / (name + ".toml")).exists():
                save(name, palette)
        except OSError as exc:
            errors.append(str(exc))
    for path in sorted(directory().glob("*.toml")):
        try:
            name = path.stem
            if name.startswith(".") or name.casefold() in ("custom", "system", "preview"):
                continue
            if path.stat().st_size > 65536:
                raise ValueError("Theme too large")
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            palette = deepcopy(BUILTINS[data.pop("base", name if name in BUILTINS else "Midnight")])
            stems = data.pop("stems", {})
            for values, target in ((data, palette), (stems, palette["stems"])):
                if not isinstance(values, dict):
                    raise ValueError("Expected a table")
                for key, value in values.items():
                    if key not in target or key == "stems" or not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                        raise ValueError(f"Invalid color or field {key}")
                    target[key] = value
            palettes[name] = palette
        except (OSError, ValueError, TypeError, KeyError) as exc:
            errors.append(f"{path.name} · {exc}")
    THEMES.clear()
    THEMES.update(palettes)
    return errors


class ThemeEditor(QDialog):
    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle("Custom theme")
        self.resize(440, 580)
        self.palette_values = deepcopy(THEMES[current])
        self.name = QLineEdit()
        self.name.setPlaceholderText("Theme name")
        layout = QVBoxLayout(self)
        layout.addWidget(self.name)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        form = QFormLayout(panel)
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        for key, value in self.palette_values.items():
            if key != "stems":
                self.add_color(form, self.palette_values, key)
        for key in self.palette_values["stems"]:
            self.add_color(form, self.palette_values["stems"], key)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.store)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def add_color(self, form, target, key):
        row = QHBoxLayout()
        edit = QLineEdit(target[key])
        edit.setMaxLength(7)
        edit.setToolTip("Enter a six-digit hex color.")
        picker = QPushButton("Pick…")
        picker.setToolTip("Choose a color with the color picker.")

        def update(value):
            if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                target[key] = value
                picker.setStyleSheet(f"border-left: 16px solid {value}")
                THEMES["Preview"] = self.palette_values
                apply_theme(QApplication.instance(), "Preview")

        def choose():
            color = QColorDialog.getColor(QColor(target[key]), self)
            if color.isValid():
                edit.setText(color.name())

        picker.setStyleSheet(f"border-left: 16px solid {target[key]}")
        picker.clicked.connect(choose)
        edit.textChanged.connect(update)
        row.addWidget(edit)
        row.addWidget(picker)
        form.addRow(key.replace("_", " ").title(), row)

    def store(self):
        name = self.name.text().strip()
        if (not re.fullmatch(r"[\w][\w -]{0,59}", name) or
                name.casefold() in {"custom", "preview", "system", "midnight", "daybreak", "sepia"}):
            QMessageBox.warning(self, "Theme name", "Choose a custom name using letters, numbers, spaces, hyphens or underscores.")
            return
        if (directory() / (name + ".toml")).exists():
            if QMessageBox.question(self, "Replace theme?", f"Replace {name}?") != QMessageBox.StandardButton.Yes:
                return
        try:
            save(name, self.palette_values)
        except OSError as exc:
            QMessageBox.warning(self, "Unable to save theme", str(exc))
            return
        self.accept()
