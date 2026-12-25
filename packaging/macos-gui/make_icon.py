"""Optional design tool, Pillow only; the installer consumes the bundled icon."""
from PIL import Image, ImageDraw
from pathlib import Path
im=Image.new("RGBA",(1024,1024),(0,0,0,0))
d=ImageDraw.Draw(im)
d.rounded_rectangle((88,88,936,936),radius=190,fill="#111923",outline="#304559",width=12)
colors=["#f3ae62","#a4d97e","#63d7cc","#85b3fa","#e3a5ef","#aebacc"]
# Abstract signal lanes, not an audio or MIDI recording.
d.rounded_rectangle((169,418,344,606),radius=36,fill="#263b50")
for i,h in enumerate((26,56,90,56,78,32)):
 x=190+i*23;d.rounded_rectangle((x,512-h,x+10,512+h),radius=5,fill="#79b6f5")
for i,c in enumerate(colors):
 y=284+i*91
 d.line((344,512,432,512,500,y,565,y),fill=c,width=13,joint="curve")
 d.rounded_rectangle((565,y-31,854,y+31),radius=22,fill="#263646",outline=c,width=5)
 d.rounded_rectangle((585,y-15,602,y+15),radius=7,fill=c)
 for j,h in enumerate((9,19,13,23,10,20,14)):
  x=640+j*27;d.rounded_rectangle((x,y-h,x+9,y+h),radius=4,fill=c)
out=Path(__file__).with_name("setup.icns")
im.save(out,format="ICNS");print(out)
