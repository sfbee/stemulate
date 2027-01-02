"""Exercise bundled icon, color themes and persisted appearance offscreen."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import QTimer
from PySide6.QtGui import QPalette, QColor
from stemulate.gui import main
from stemulate.appearance import app_icon, colors, ICON_PATH

def ready(window, app):
    assert ICON_PATH.is_file()
    assert not app_icon().isNull()
    assert not window.windowIcon().isNull()
    assert window.theme.currentText()=="Midnight"
    source,output=window.source.text(),window.output.text()
    for theme in ("Daybreak","Sepia","Midnight","Daybreak"):
        assert window.theme.findText(theme) >= 0
        window.theme.setCurrentText(theme)
        app.processEvents()
        assert app.palette().color(QPalette.ColorRole.Window)==QColor(colors(theme)["bg"])
        assert window.preferences.value("appearance")==theme
        assert not window.grab().isNull()
    assert window.source.text()==source and window.output.text()==output
    window.theme.setCurrentText("Midnight")
    window.preferences.sync()
    print("Bundled icon, all themes, preference and render verified.")
    QTimer.singleShot(0, app.quit)

assert main(on_ready=ready)==0
