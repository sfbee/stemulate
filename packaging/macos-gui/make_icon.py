"""Draw an original exploding-waveform brand mark; optional Pillow build tool."""
from pathlib import Path
import math
import random
from PIL import Image, ImageDraw, ImageFilter

N=1024
root=Path(__file__).resolve().parents[2]
assets=root/"src/stemulate/assets"
assets.mkdir(exist_ok=True)
rng=random.Random(18)
# Low-key midnight gradient, with an illuminated origin in the center.
im=Image.new("RGBA",(N,N),(0,0,0,0))
bg=Image.new("RGBA",(N,N))
px=bg.load()
for y in range(N):
    for x in range(N):
        t=max(0.,1-math.hypot((x-370)/750,(y-405)/690))
        u=max(0.,1-math.hypot((x-750)/550,(y-430)/650))
        px[x,y]=(int(12+13*t+14*u),int(20+23*t+5*u),int(39+30*t+30*u),255)
mask=Image.new("L",(N,N),0)
ImageDraw.Draw(mask).rounded_rectangle((60,60,964,964),radius=204,fill=255)
im.paste(bg,(0,0),mask)
d=ImageDraw.Draw(im)
d.rounded_rectangle((61,61,963,963),radius=204,outline="#33435D",width=3)
# Coherent waveform on the left: strong silhouette and a luminous pulse.
bars=[(178,53),(224,105),(270,190),(316,274),(362,170),(408,95)]
palette=["#6EE7E3","#57DCCD","#58E2CC","#72F2D8","#70DFE1","#8CE1F3"]
glow=Image.new("RGBA",(N,N),(0,0,0,0))
gd=ImageDraw.Draw(glow)
for (x,h),c in zip(bars,palette):
    gd.rounded_rectangle((x-15,512-h,x+15,512+h),radius=12,fill=c)
glow=glow.filter(ImageFilter.GaussianBlur(25))
im.alpha_composite(glow)
d=ImageDraw.Draw(im)
for (x,h),c in zip(bars,palette):
    d.rounded_rectangle((x-15,512-h,x+15,512+h),radius=14,fill=c)
# The last wave crest breaks apart into larger, irregular shards.
# Color journeys from aqua through blue, violet, and coral.
shards=[
(454,440,64,36,-21,"#76ECDC"),(459,558,66,38,20,"#68DBE4"),
(495,370,61,31,-45,"#7AD5FF"),(504,646,69,31,44,"#6CDFF1"),
(510,510,58,40,9,"#A5F2E2"),(556,442,59,29,-26,"#91BAFF"),
(561,570,54,31,34,"#8BB1FF"),(575,310,49,29,-44,"#9C99FF"),
(584,702,50,24,37,"#A49BFF"),(615,505,46,32,-14,"#BCA5FF"),
(645,397,39,28,-32,"#C1ADFF"),(652,622,46,29,26,"#DD9CEE"),
(676,273,42,23,-38,"#D0B2FF"),(691,754,37,20,29,"#F0A8D7"),
(711,485,42,26,-12,"#E2B5F7"),(739,355,32,19,-28,"#F1B07D"),
(752,648,34,24,31,"#F1ADBE"),(798,537,35,18,18,"#F7C684"),
(813,300,22,15,-30,"#FDBD82"),(838,716,24,13,28,"#F6ACE0"),
(831,420,20,14,8,"#F4BB9A"),(870,589,19,11,14,"#F9C98D")]
def shard_points(x,y,a,b,angle):
    theta=math.radians(angle)
    pts=[(-a*.55,-b*.44),(a*.32,-b*.55),(a*.55,b*.19),(a*.06,b*.55),(-a*.44,b*.30)]
    return [(x+u*math.cos(theta)-v*math.sin(theta),y+u*math.sin(theta)+v*math.cos(theta)) for u,v in pts]
# Soft luminous underscoring of the explosion; crisp larger shapes above it.
g=Image.new("RGBA",(N,N),(0,0,0,0));draw=ImageDraw.Draw(g)
for x,y,a,b,ang,c in shards:draw.polygon(shard_points(x,y,a,b,ang),fill=c)
im.alpha_composite(g.filter(ImageFilter.GaussianBlur(22)))
d=ImageDraw.Draw(im)
for x,y,a,b,ang,c in shards:
    d.polygon(shard_points(x,y,a,b,ang),fill=c)
# Only a handful of tiny fragments, kept within the icon's safe area.
for x,y,r,c in [(526,276,7,"#77D8FF"),(540,744,7,"#83DCFF"),(647,317,7,"#C2B2FF"),(735,252,6,"#D2B7FF"),(780,450,7,"#FFC38B"),(792,770,6,"#EDABE0"),(868,490,5,"#FFC78F"),(707,591,5,"#E5A8EB")]:
    d.polygon([(x-r,y-r),(x+r,y),(x,y+r)],fill=c)
# Clamp glow to the rounded tile boundary without altering the illustration.
im.putalpha(mask)
im.save(assets/"stemulate.png")
im.save(Path(__file__).with_name("setup.icns"),format="ICNS")
print(assets/"stemulate.png")
