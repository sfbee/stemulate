"""Render the Qt animation without audio and check timer/phase lifecycle."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication, QStackedWidget, QWidget
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from stemulate.preloader import SignalPreloader

app=QApplication([])
stack=QStackedWidget()
placeholder=QWidget()
widget=SignalPreloader()
stack.addWidget(placeholder)
stack.addWidget(widget)
stack.resize(960,254)
stack.show()
widget.begin()
widget.start()
assert not widget.timer.isActive()
stack.setCurrentWidget(widget)
app.processEvents()
assert widget.timer.isActive()
widget.advance("Separating instruments on CPU")
QTest.qWait(110)
assert widget.canvas.motion_time > 0
image=widget.grab()
assert not image.isNull()
widget.stop()
assert not widget.timer.isActive()
t=widget.canvas.motion_time
widget.advance("Transcribing bass")
QTest.qWait(100)
assert widget.canvas.motion_time==t and widget.state.active=="bass"
widget.start()
assert widget.timer.isActive()
widget.advance("Completed bass")
assert widget.state.completed=={"bass"}
hits=[]
widget.canvas.activated.connect(hits.append)
scale=min(widget.canvas.width()/960,widget.canvas.height()/212)
x=(widget.canvas.width()-960*scale)/2+400*scale
y=(widget.canvas.height()-212*scale)/2+(110-1.5*27)*scale
QTest.mouseDClick(widget.canvas,Qt.MouseButton.LeftButton,pos=QPoint(round(x),round(y)))
assert hits==["bass"],hits
# Pending drums must not activate.
y=(widget.canvas.height()-212*scale)/2+(110-2.5*27)*scale
QTest.mouseDClick(widget.canvas,Qt.MouseButton.LeftButton,pos=QPoint(round(x),round(y)))
assert hits==["bass"]
widget.begin()
assert not widget.state.completed
stack.setCurrentWidget(placeholder)
app.processEvents()
assert not widget.timer.isActive()
stack.setCurrentWidget(widget)
assert widget.timer.isActive()
widget.stop()
assert not widget.timer.isActive()
stack.close()
print("Preloader renders, pauses, follows stages, resets, and stops on hide/completion.")
