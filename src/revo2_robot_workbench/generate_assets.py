"""Generate the code-native application icon; no image download required."""
from pathlib import Path
from PIL import Image, ImageDraw

p=Path(__file__).resolve().parent
im=Image.new('RGBA',(256,256),(12,20,35,255))
d=ImageDraw.Draw(im)
d.rounded_rectangle((8,8,248,248),radius=55,fill='#141f32',outline='#45e0ba',width=6)
d.rounded_rectangle((91,103,189,199),radius=30,fill='#20384a',outline='#45e0ba',width=7)
for x,top in [(98,57),(124,38),(150,49),(176,75)]:
    d.rounded_rectangle((x-9,top,x+9,132),radius=9,fill='#45e0ba')
    d.ellipse((x-5,105,x+5,115),fill='#141f32')
d.line([(97,172),(68,143),(55,116)],fill='#78b4ff',width=20)
d.ellipse((44,106,64,126),fill='#78b4ff')
d.rounded_rectangle((110,194,168,224),radius=9,fill='#45e0ba')
im.save(p/'hand_studio.ico',sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
im.save(p/'hand_studio.png')
