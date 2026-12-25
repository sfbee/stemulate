"""Silent, lightweight Qt signal flow illustration; no audio analysis or playback."""
from math import sin
from time import monotonic
from PySide6.QtCore import QRectF, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy
from .domain import STEMS
from .visual_state import SignalFlowState

COLORS = {"drums": "#f3ae62", "bass": "#a4d97e", "guitar": "#63d7cc",
          "piano": "#85b3fa", "vocals": "#e3a5ef", "other": "#aebacc"}
BG = QColor("#111923")
PANEL = QColor("#192532")
MUTED = QColor("#8da1b5")
TEXT = QColor("#e6eff8")
DIM = QColor("#46586a")

def alpha(color, opacity):
    c = QColor(color)
    c.setAlphaF(opacity)
    return c

class SignalCanvas(QWidget):
    activated=Signal(str)
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setMinimumHeight(212)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Illustration of audio separation and transcription")
        self.motion_time = 0.0
        self.setMouseTracking(True)
        self.setToolTip("Double-click a completed instrument to reveal its processed stem.")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), BG)
        # Fixed diagram coordinates; aspect-fit without stretching text.
        scale = min(self.width()/960, self.height()/212)
        painter.translate((self.width()-960*scale)/2, (self.height()-212*scale)/2)
        painter.scale(scale, scale)
        self.draw_diagram(painter)
        painter.end()

    def lane_at(self,position):
        scale=min(self.width()/960,self.height()/212)
        if not scale:return None
        x=(position.x()-(self.width()-960*scale)/2)/scale
        y=(position.y()-(self.height()-212*scale)/2)/scale
        if not 278<=x<=611:return None
        rows=self.state.lanes
        gap=27.0 if len(rows)>=5 else 34.0
        for i,name in enumerate(rows):
            center=110+(i-(len(rows)-1)/2)*gap
            if abs(y-center)<=11 and name in self.state.completed:return name
        return None

    def mouseMoveEvent(self,event):
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.lane_at(event.position())
                       else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self,event):
        name=self.lane_at(event.position())
        if name and event.button()==Qt.MouseButton.LeftButton:
            self.activated.emit(name)
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    @staticmethod
    def text(p, x, y, text, color=TEXT, size=12, bold=False):
        font = QFont()
        font.setPixelSize(size)
        font.setBold(bold)
        p.setFont(font)
        p.setPen(color)
        p.drawText(QPointF(x,y), text)

    @staticmethod
    def line(p, x1,y1,x2,y2,color,width=1):
        p.setPen(QPen(color,width,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x1,y1), QPointF(x2,y2))

    @staticmethod
    def box(p, rect, fill, border=None, radius=8):
        p.setBrush(fill)
        p.setPen(QPen(border,1) if border else Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(*rect),radius,radius)
        p.setBrush(Qt.BrushStyle.NoBrush)

    @staticmethod
    def path(p, points, color, width=1.5):
        x,y, c1x,c1y,c2x,c2y, ex,ey = points
        curve=QPainterPath(QPointF(x,y))
        curve.cubicTo(QPointF(c1x,c1y), QPointF(c2x,c2y), QPointF(ex,ey))
        p.setPen(QPen(color,width,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(curve)
        return curve

    def particle(self,p,curve,color,offset=0):
        fraction=(self.motion_time*.34+offset)%1
        pt=curve.pointAtPercent(fraction)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha(color,.19))
        p.drawEllipse(pt,6,6)
        p.setBrush(color)
        p.drawEllipse(pt,2.6,2.6)
        p.setBrush(Qt.BrushStyle.NoBrush)

    def draw_diagram(self,p):
        state=self.state
        phase=state.phase
        flowing=phase=="separate"
        transcribing=phase=="transcribe"
        exporting=phase=="export"
        mix=QColor("#79b6f5")
        # Column headings label the meaning of the visual components.
        self.text(p,18,22,"INPUT STEMS" if state.supplied else "MIXED AUDIO",MUTED,11,True)
        self.text(p,282,22,"INSTRUMENT STEMS",MUTED,11,True)
        self.text(p,800,22,"EXPORT",MUTED,11,True)
        # Mixed audio is only an illustrative cluster of bars. There is no PCM.
        self.box(p,(16,67,146,86),PANEL,DIM)
        for i in range(27):
            x=26+i*4.6
            envelope=.22+.78*abs(sin(i*.24+.5)*sin(i*.63+1.2))
            pulse=1+.12*sin(self.motion_time*4+i*.3) if phase in ("prepare","separate") else 1
            h=(4+29*envelope)*pulse
            self.line(p,x,110-h,x,110+h,alpha(mix,.42+.5*envelope),2.4)
        self.line(p,162,110,194,110,mix if flowing else DIM,2)
        # Branch point uses a simple ring rather than pretending to show an algorithm.
        p.setPen(QPen(mix if flowing else DIM,2));p.setBrush(BG)
        p.drawEllipse(QPointF(197,110),7,7);p.setBrush(Qt.BrushStyle.NoBrush)
        rows=state.lanes
        count=len(rows)
        gap=27.0 if count>=5 else 34.0
        for i,name in enumerate(rows):
            y=110+(i-(count-1)/2)*gap
            color=QColor(COLORS[name])
            selected=name in state.selected
            active=state.active==name and transcribing
            complete=name in state.completed
            emphasis=active or complete
            bright=flowing or emphasis
            track_color=alpha(color, .95 if bright else .42 if selected else .18)
            curve=self.path(p,(204,110,237,110,238,y,274,y),track_color,1.8 if bright else 1.1)
            if flowing:self.particle(p,curve,color,i*.17)
            self.box(p,(278,y-11,333,22),PANEL,alpha(color,.8 if active or complete else .23 if selected else .11),5)
            self.box(p,(285,y-6,4,12),track_color,radius=2)
            self.text(p,298,y+4,name.capitalize(),TEXT if selected or active else MUTED,12,active)
            # Abstract signal glyphs, not note data; colored only when involved.
            for j in range(32):
                x=390+j*6.2
                h=2+5*abs(sin(j*.51+i*1.4)*sin(j*.22+i))
                opacity=.75 if emphasis else .30 if selected else .12
                self.line(p,x,y-h,x,y+h,alpha(color,opacity),1.7)
            if active:
                x=390+(self.motion_time*.55%1)*192
                self.box(p,(x-6,y-9,12,18),alpha(color,.14),radius=3)
                self.line(p,x,y-8,x,y+8,color,1.1)
            if complete:
                self.text(p,593,y+4,"↗",color,13,True)
            out=self.path(p,(615,y,669,y,717,110,765,110),
                          alpha(color,.77 if complete or active else .12),1.4)
            if active or (exporting and complete):
                self.particle(p,out,color,i*.19)
        self.box(p,(770,70,174,80),PANEL, QColor("#5bc7c2") if exporting else DIM)
        icon_color=QColor("#66d4bf") if exporting or phase=="complete" else MUTED
        for index, (label,desc) in enumerate((("MIDI","individual + multitrack"),("TAB","guitar / bass"))):
            y=91+index*32
            self.box(p,(780,y-10,43,22),alpha(icon_color,.12),alpha(icon_color,.4),4)
            self.text(p,786,y+4,label,icon_color,11,True)
            self.text(p,830,y+4,desc,TEXT,10)
        if exporting:
            self.line(p,783,144,783+146*(self.motion_time*.45%1),144,icon_color,1.4)

class SignalPreloader(QWidget):
    """Runs a 20 fps timer only while shown during an active transcription."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.state=SignalFlowState()
        self.canvas=SignalCanvas(self.state,self)
        self.timer=QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.tick)
        self.running=False
        self.last_tick=0.0
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(4)
        layout.addWidget(self.canvas,1)
        footer=QHBoxLayout()
        caption=QLabel("Double-click a completed instrument to reveal its WAV. Signal flow is illustrative.")
        caption.setWordWrap(True)
        footer.addWidget(caption,1)
        layout.addLayout(footer)

    def begin(self, lanes=STEMS, selected=STEMS, supplied=False):
        self.state.begin(lanes,selected,supplied)
        self.canvas.motion_time=0.0
        self.canvas.update()

    def advance(self, stage):
        self.state.advance(stage)
        self.canvas.update()

    def start(self):
        self.running=True
        self.sync_timer()

    def stop(self):
        self.running=False
        self.sync_timer()

    def sync_timer(self):
        if self.running and self.isVisible():
            self.last_tick=monotonic()
            self.timer.start()
        else:
            self.timer.stop()

    def tick(self):
        now=monotonic()
        self.canvas.motion_time+=min(.15,max(0,now-self.last_tick))
        self.last_tick=now
        self.canvas.update()

    def showEvent(self,event):
        super().showEvent(event)
        self.sync_timer()

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)
