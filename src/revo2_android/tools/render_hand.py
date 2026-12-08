"""Bake the desktop Revo 2 mesh into compact mobile pose layers. Run with Python, MuJoCo, Pillow and NumPy."""
import json
import math
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image


def main():
    project = Path(__file__).resolve().parents[1]
    mesh_dir = project.parent / 'revo2_robot_workbench/assets/revo2'
    out = project / 'app/src/main/assets/hand'
    out.mkdir(exist_ok=True)
    model = mujoco.MjModel.from_xml_string((mesh_dir / 'revo2_right.xml').read_text('utf8'),
                                           {p.name: p.read_bytes() for p in mesh_dir.glob('*.stl')})
    parts = ['base', 'pinky', 'ring', 'middle', 'index', 'thumb']
    groups = []
    for i in range(model.ngeom):
        name = model.geom(i).name
        groups.append(next((k for k, part in enumerate(parts) if part in name and '_visual_' in name), -1))
        material = (0.17, 0.19, 0.26) if ('touch_link' in name or 'metacarpal' in name or
                    'base_visual_link' in model.mesh(model.geom_dataid[i]).name) else (.77, .80, .88)
        model.geom_rgba[i] = [*material, 1]
    model.vis.headlight.ambient[:] = [.43, .43, .47]
    model.vis.headlight.diffuse[:] = [.64, .64, .64]
    model.vis.headlight.specular[:] = [.15, .15, .15]
    camera = mujoco.MjvCamera()
    camera.lookat[:] = [.12, 0, .20]
    camera.distance = .335
    camera.azimuth, camera.elevation = 247, -16
    az, el = map(math.radians, (camera.azimuth, camera.elevation))
    rotate = 90 - math.degrees(math.atan2(math.sin(el)*math.cos(az), math.sin(az)))
    renderer = mujoco.Renderer(model, 480, 480)
    data = mujoco.MjData(model)
    opt = mujoco.MjvOption()
    opt.geomgroup[:] = 0
    opt.geomgroup[0] = 1
    sheets, records = [], []
    x = y = row_height = 0
    sheet = Image.new('RGBA', (1024, 1024))
    limits = dict(pinky=1.332, ring=1.3522, middle=1.3362, index=1.41, thumb=1.0472)
    ratios = dict(pinky=1.271, ring=1.252, middle=1.267, index=1.131, thumb=1.0945)
    for group, part in enumerate(parts):
        model.geom_group[:] = [0 if index == group else 5 for index in groups]
        for sample in range(1 if part == 'base' else 121 if part == 'thumb' else 21):
            data.qpos[:] = 0
            if part != 'base':
                frac = (sample % 11)/10 if part == 'thumb' else sample/20
                bend = limits[part]*frac
                for joint, value in (('proximal', bend), ('distal', bend*ratios[part])):
                    data.joint(f'revo2_right_{part}_{joint}_joint').qpos[:] = value
                if part == 'thumb':
                    data.joint('revo2_right_thumb_metacarpal_joint').qpos[:] = 1.55334*(sample//11)/10
            mujoco.mj_forward(model,data)
            renderer.update_scene(data,camera=camera,scene_option=opt)
            rgb = renderer.render()
            # The offscreen background is black; all exposed mesh materials are brighter.
            rgba = Image.fromarray(np.dstack((rgb, np.where(rgb.max(axis=2)>2,255,0).astype('uint8'))))
            rgba = rgba.rotate(rotate,resample=Image.Resampling.BICUBIC).resize((330,330),Image.Resampling.LANCZOS)
            bounds = rgba.getbbox()
            tile = rgba.crop(bounds)
            w,h = tile.size
            if x+w+2>1024:
                x=0; y+=row_height+2; row_height=0
            if y+h+2>1024:
                sheets.append(sheet); sheet=Image.new('RGBA',(1024,1024)); x=y=row_height=0
            sheet.paste(tile,(x,y))
            records.append([len(sheets),x,y,w,h,bounds[0],bounds[1]])
            x+=w+2;row_height=max(h,row_height)
    sheets.append(sheet)
    for i, atlas in enumerate(sheets):
        atlas.crop((0,0,1024,atlas.getbbox()[3]+1)).save(out/f'layer{i}.png',optimize=True)
    (out/'layers.json').write_text(json.dumps(records,separators=(',',':')),encoding='utf8')
    (out/'LICENSE').write_bytes((mesh_dir/'LICENSE').read_bytes())
    renderer.close()


if __name__ == '__main__':
    main()
