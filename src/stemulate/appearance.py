"""Shared visual identity for the desktop; no inference dependencies."""
from pathlib import Path
from PySide6.QtGui import QColor, QIcon, QPalette

ICON_PATH=Path(__file__).parent/"assets"/"stemulate.png"
DARK_STEMS={"drums":"#ffc27d","bass":"#b4e28d","guitar":"#75e6d4","piano":"#9dc2ff","vocals":"#e8afea","other":"#b9c7db"}
LIGHT_STEMS={"drums":"#994b06","bass":"#426b20","guitar":"#087568","piano":"#285fa8","vocals":"#91408e","other":"#4c657d"}
THEMES={
 "Midnight":dict(bg="#101722",panel="#192331",field="#111b28",border="#34445a",text="#e9f0f8",
                 tooltip="#ffe28a",tooltip_text="#211a0b",tooltip_border="#d6a637",
                 secondary="#aabbd0",disabled="#8796a9",accent="#64e1d0",onaccent="#12272a",hover="#8aeee0",
                 wash="#243449",selection="#344e69",link="#8cd7ff",progress="#276b79",
                 filled="#86e8c9",error="#ff9fa1",warning="#ffcc90",stems=DARK_STEMS),
 "Daybreak":dict(bg="#edf2f7",panel="#f9fbfe",field="#ffffff",border="#c2cfdd",text="#1c2b3e",
                 tooltip="#273568",tooltip_text="#ffffff",tooltip_border="#18234b",
                 secondary="#425870",disabled="#617387",accent="#08776c",onaccent="#ffffff",hover="#09675e",
                 wash="#e2ebf3",selection="#c7e2ec",link="#135e9c",progress="#a8ddd5",
                 filled="#196e55",error="#a12330",warning="#894800",stems=LIGHT_STEMS),
 "Sepia":dict(bg="#efe2cb",panel="#f8eedc",field="#fff9ed",border="#bba386",text="#39291e",
              tooltip="#4c3021",tooltip_text="#fff5df",tooltip_border="#301e14",
              secondary="#68513d",disabled="#85725e",accent="#86421f",onaccent="#fff9ed",hover="#713516",
              wash="#ead9bd",selection="#e9c28c",link="#765029",progress="#dbb47d",
              filled="#4b6337",error="#a02e26",warning="#804400",stems=LIGHT_STEMS)
}
def app_icon():
    return QIcon(str(ICON_PATH))

def colors(theme):
    return THEMES.get(theme,THEMES["Midnight"])

def stylesheet(theme):
    c=colors(theme)
    s=f"""
    QMainWindow, QDialog {{ background: {c['bg']}; }}
    QWidget {{ color: {c['text']}; }}
    QLabel#brandTitle {{ font-size: 27px; font-weight: 700; color: {c['text']}; }}
    QLabel#brandSubtitle, QLabel#mutedText {{ color: {c['secondary']}; }}
    QLabel#tuningsTitle {{ font-weight: 700; color: {c['accent']}; }}
    QFrame#tuningsSeparator {{ background: {c['border']}; border: 0; max-height: 1px; }}
    QLabel#jobStatus {{ color: {c['accent']}; font-weight: 600; }}
    QLabel#albumPreview {{ color: {c['link']}; }}
    QGroupBox {{ background: {c['panel']}; border: 1px solid {c['border']};
        border-radius: 8px; margin-top: 13px; padding: 8px 9px 5px; font-weight: 600; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 11px; padding: 0 5px;
        color: {c['accent']}; background: {c['bg']}; }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background-color: {c['field']};
        border: 1px solid {c['border']}; border-radius: 5px; padding: 2px 6px;
        selection-background-color: {c['selection']}; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border: 1px solid {c['accent']}; }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        background: {c['panel']}; color: {c['disabled']}; }}
    QPushButton {{ background: {c['wash']}; color: {c['text']};
        border: 1px solid {c['border']}; border-radius: 6px; padding: 5px 9px; }}
    QPushButton:hover {{ border-color: {c['accent']}; }}
    QPushButton:pressed {{ background: {c['selection']}; }}
    QPushButton#stemLayout:checked {{ background: {c['accent']}; color: {c['onaccent']};
        border-color: {c['accent']}; font-weight: 600; }}
    QPushButton:disabled {{ color: {c['disabled']}; background: {c['panel']}; border-color: {c['border']}; }}
    QPushButton#primaryAction {{ background: {c['accent']}; color: {c['onaccent']};
        border-color: {c['accent']}; font-weight: 700; padding: 6px 13px; }}
    QPushButton#primaryAction:hover {{ background: {c['hover']}; }}
    QPushButton#primaryAction:disabled {{ background: {c['wash']}; color: {c['disabled']}; border-color: {c['border']}; }}
    QPushButton#pauseAction:enabled {{ color: {c['warning']}; }}
    QCheckBox {{ spacing: 6px; }}
    QCheckBox:disabled {{ color: {c['disabled']}; }}
    QProgressBar {{ background: {c['field']}; border: 1px solid {c['border']};
        border-radius: 6px; text-align: center; color: {c['text']}; min-height: 24px; }}
    QProgressBar::chunk {{ background-color: {c['progress']}; border-radius: 5px; }}
    QTableWidget, QTextBrowser {{ background: {c['field']}; border: 1px solid {c['border']};
        border-radius: 6px; alternate-background-color: {c['panel']}; }}
    QTableWidget {{ gridline-color: {c['border']}; selection-background-color: {c['selection']}; }}
    QHeaderView::section {{ background: {c['wash']}; color: {c['secondary']};
        padding: 5px; border: 0; border-bottom: 1px solid {c['border']}; font-weight: 600; }}
    QTableCornerButton::section {{ background: {c['wash']}; border: 0; }}
    QToolTip {{ background: {c['tooltip']}; border: 1px solid {c['tooltip_border']};
        color: {c['tooltip_text']}; padding: 7px 10px; }}
    """
    for name,hue in c["stems"].items():
        s+=f'QCheckBox[stem="{name}"]:enabled {{ color: {hue}; font-weight: 600; }}\n'
    return s

def apply_theme(app,theme):
    c=colors(theme);p=QPalette()
    roles={"Window":"bg","WindowText":"text","Base":"field","AlternateBase":"panel",
           "ToolTipBase":"tooltip","ToolTipText":"tooltip_text","Text":"text","Button":"wash","ButtonText":"text",
           "BrightText":"error","Highlight":"selection","HighlightedText":"text","Link":"link",
           "LinkVisited":"secondary","PlaceholderText":"secondary","Mid":"border","Dark":"border"}
    for role,key in roles.items():
        p.setColor(getattr(QPalette.ColorRole,role),QColor(c[key]))
    for role in (QPalette.ColorRole.Text,QPalette.ColorRole.WindowText,QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled,role,QColor(c["disabled"]))
    app.setPalette(p)
    app.setStyleSheet(stylesheet(theme))
