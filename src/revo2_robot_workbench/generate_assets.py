"""Render the application icon from the supplied Revo 2 visual meshes (offline)."""
from pathlib import Path
import math
from xml.etree import ElementTree as ET

import mujoco
import numpy as np
from PIL import Image, ImageFilter, ImageDraw

HERE = Path(__file__).resolve().parent
ASSETS = HERE / 'assets' / 'revo2'
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def unit(v):
    return v / np.linalg.norm(v)


def render(yaw=-11, roll=-13, tilt=-7, size=1850):
    # In the supplied hand frame +X points towards the fingers and +Y out of the palm.
    a, b, t = np.radians([yaw, roll, tilt])
    z = np.array([math.sin(t), math.cos(t)*math.cos(a), math.cos(t)*math.sin(a)])
    right = unit(np.cross([1., 0., 0.], z))
    up = np.cross(z, right)
    x = math.cos(b)*right + math.sin(b)*up
    y = math.cos(b)*up - math.sin(b)*right
    center = [.119, 0., .22]
    def vec(v):
        return ' '.join(map(str, v))

    tree = ET.parse(ASSETS / 'revo2_right.xml')
    world = tree.find('worldbody')
    visual = tree.find('visual')
    visual.find('global').attrib.update(offwidth=str(size), offheight=str(size))
    ET.SubElement(visual, 'quality', offsamples='4', shadowsize='2048')
    cam = ET.SubElement(world, 'camera', name='icon', pos=vec(center + z*1.2),
                        xyaxes=vec([*x, *y]), fovy='12.4')
    world.remove(world.find('light'))
    for offset, color, shine in [
            (-x+y+z, '.64 .64 .64', '.28 .28 .28'),
            (x-y*.15+z*.55, '.24 .27 .39', '.12 .13 .20'),
            (x+y-z*.85, '.55 .67 .94', '.44 .49 .65')]:
        ET.SubElement(world, 'light', pos=vec(center + offset*.3), dir=vec(-unit(offset)),
                      type='directional', diffuse=color, specular=shine)
    model = mujoco.MjModel.from_xml_string(ET.tostring(tree.getroot(), encoding='unicode'),
                                           {f.name:f.read_bytes() for f in ASSETS.glob('*.stl')})
    head = model.vis.headlight
    head.ambient[:] = [.31, .32, .36]
    head.diffuse[:] = [.175, .175, .185]
    head.specular[:] = [.08, .08, .08]
    for i in range(model.ngeom):
        mesh = model.mesh(model.geom_dataid[i]).name
        dark = any(s in mesh for s in ('touch_link', 'metacarpal', 'base_visual_link'))
        model.geom_rgba[i] = [.095, .105, .14, 1] if dark else [.74, .76, .80, 1]
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    with mujoco.Renderer(model, size, size) as renderer:
        renderer.update_scene(data, camera=cam.get('name'))
        rgb = renderer.render()
        renderer.enable_segmentation_rendering()
        mask = renderer.render()[:, :, 0] != -1
    hand = Image.fromarray(rgb)
    hand.putalpha(Image.fromarray(mask))
    return hand.crop(hand.getbbox())


def icon(hand, size=1024):
    # Optical centering and a soft contact shadow keep the small Windows sizes readable.
    scale = size*.866 / max(hand.size)
    hand = hand.resize(tuple(round(n*scale) for n in hand.size), Image.Resampling.LANCZOS)
    coord = ((size-hand.width)//2, round((size-hand.height)/2-size*.008))
    y, x = np.mgrid[:size, :size] / size
    ramp = np.exp(-1.25*((x-.10)**2 + (y-.03)**2))
    color = [24, 30, 95] + ramp[..., None]*[59, 92, 159]
    color += np.exp(-6*((x-1)**2+(y-1)**2))[..., None]*[44, 9, 59]
    tile = Image.fromarray(color.astype('uint8')).convert('RGBA')
    shadow = Image.new('L', tile.size)
    shadow.paste(hand.getchannel('A'), (coord[0], coord[1]+size//45))
    tile.paste((6, 9, 48), mask=shadow.filter(ImageFilter.GaussianBlur(size*.024)).point(lambda v:v*.67))
    tile.alpha_composite(hand, coord)
    mask = Image.new('L', tile.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size-1, size-1), radius=size*.218, fill=255)
    tile.putalpha(mask)
    return tile.resize((256,256), Image.Resampling.LANCZOS)


if __name__ == '__main__':
    tile = icon(render())
    tile.save(HERE/'hand_studio.png')
    tile.save(HERE/'hand_studio.ico', sizes=[(n,n) for n in SIZES])
