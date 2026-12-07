"""Background-only renderer for the local Apache-2.0 BrainCo Revo2 meshes.

No networking or hardware. Percent inputs are only an illustrative mapping to
the official model's kinematic joint range, not a measured robot calibration.
"""
import math
import queue
import threading
from pathlib import Path

def fit_hand(frame, previous=None):
    """Fit the hand in a stable square without clipping its rendered geometry.

    The source offscreen frame is square and larger than the model. A fixed
    460px window makes the hand larger in the small Tk viewport without
    rescaling when fingers curl. Recenter smoothly on view changes, but move
    immediately if an extreme pose would leave the safe inset.
    """
    from PIL import Image, ImageChops
    w,h=frame.size
    background=Image.new('RGB',frame.size,frame.getpixel((0,0)))
    mask=ImageChops.difference(frame.convert('RGB'),background).convert('L').point(lambda p:255 if p>20 else 0)
    bounds=mask.getbbox()
    if bounds is None:return frame,previous
    x0,y0,x1,y1=bounds;margin=18
    size=min(w,h,max(460,x1-x0+2*margin,y1-y0+2*margin))
    tx=(x0+x1)/2;ty=(y0+y1)/2
    if previous is not None:
        px,py=previous
        tx=px+(tx-px)*.28;ty=py+(ty-py)*.28
    # Find a crop center that leaves the object inside with an inset whenever
    # the source dimensions permit it. Bound the crop to the source image.
    def choose(target,low_edge,high_edge,total):
        lower=max(size/2,high_edge+margin-size/2)
        upper=min(total-size/2,low_edge-margin+size/2)
        if lower>upper: return max(size/2,min(total-size/2,(low_edge+high_edge)/2))
        return max(lower,min(upper,target))
    cx=choose(tx,x0,x1,w);cy=choose(ty,y0,y1,h)
    left=round(cx-size/2);top=round(cy-size/2)
    return frame.crop((left,top,left+size,top+size)),(cx,cy)

def create_worker(requests, results, stop):
    def run():
        renderer=None
        try:
            import mujoco
            from PIL import Image
            path=Path(__file__).resolve().parent/'assets'/'revo2'
            assets={f.name:f.read_bytes() for f in path.glob('*.stl')}
            xml=(path/'revo2_right.xml').read_text(encoding='utf8')
            xml=xml.replace('<asset>','<asset><texture name="studio_sky" type="skybox" builtin="flat" rgb1="0.92 0.94 0.96" rgb2="0.92 0.94 0.96" width="16" height="16"/>',1)
            model=mujoco.MjModel.from_xml_string(xml,assets)
            if stop.is_set(): return
            data=mujoco.MjData(model)
            # The stock model is lit for a black simulation background.  A
            # diffuse headlight makes its silver and black parts distinguishable
            # in the small, light workbench viewport.
            model.vis.headlight.ambient[:]=[.36,.36,.36]
            model.vis.headlight.diffuse[:]=[.65,.65,.65]
            model.vis.headlight.specular[:]=[.16,.16,.16]
            # Materials identify exposed elastic pads and dark thumb gaiter;
            # metal shell follows the supplied photographs. They are a visual approximation.
            for i in range(model.ngeom):
                name=mujoco.mj_id2name(model,mujoco.mjtObj.mjOBJ_GEOM,i) or ''
                if '_visual_' not in name: continue
                mesh=mujoco.mj_id2name(model,mujoco.mjtObj.mjOBJ_MESH,model.geom_dataid[i]) or ''
                if 'touch_link' in name or 'thumb_metacarpal' in name or 'base_visual_link' in mesh:
                    model.geom_rgba[i]=[.12,.13,.14,1]
                else:
                    model.geom_rgba[i]=[.66,.69,.72,1]
            renderer=mujoco.Renderer(model,height=600,width=600)
            camera=mujoco.MjvCamera();camera.lookat[:]=[.12,0,.20];camera.distance=.34
            names=['thumb_metacarpal','thumb_proximal','index_proximal','middle_proximal','ring_proximal','pinky_proximal']
            maxs=[1.55334,1.0472,1.41,1.33620363062,1.35221246006,1.33199842644]
            active=[model.joint('revo2_right_'+n+'_joint').qposadr[0] for n in names]
            secondary=[model.joint('revo2_right_'+n+'_distal_joint').qposadr[0] for n in ['thumb','index','middle','ring','pinky']]
            ratios=[1.0945,1.131,1.267,1.252,1.271]
            crop_center=None
            while not stop.is_set():
                try: item=requests.get(timeout=.1)
                except queue.Empty: continue
                if item is None: break
                seq,pose,yaw,pitch=item
                # Coalesce rapidly changing targets before each frame.
                while True:
                    try: newer=requests.get_nowait()
                    except queue.Empty: break
                    if newer is None: stop.set(); break
                    seq,pose,yaw,pitch=newer
                for idx,v,limit in zip(active,pose,maxs): data.qpos[idx]=max(0,min(100,v))*limit/100
                for idx,src,ratio in zip(secondary,active[1:],ratios): data.qpos[idx]=data.qpos[src]*ratio
                mujoco.mj_forward(model,data)
                # yaw 0 sees palm, 180 sees back; independent of live hardware.
                az=270-yaw; el=-20+pitch*.25
                camera.azimuth=az;camera.elevation=el
                renderer.update_scene(data,camera=camera)
                frame=Image.fromarray(renderer.render())
                # Keep fingers pointing up as the orbit passes from front to back.
                ar=math.radians(az);er=math.radians(el)
                angle=math.degrees(math.atan2(math.sin(er)*math.cos(ar),math.sin(ar)))
                frame=frame.rotate(90-angle,resample=Image.Resampling.BICUBIC,fillcolor=(234,239,245))
                frame,crop_center=fit_hand(frame,crop_center)
                while not results.empty():
                    try:results.get_nowait()
                    except queue.Empty:break
                results.put((seq,frame,None,yaw))
        except BaseException as exc:
            try:results.put_nowait((0,None,f'{type(exc).__name__}: {exc}',None))
            except queue.Full:pass
        finally:
            if renderer is not None:
                try:renderer.close()
                except Exception:pass
    worker=threading.Thread(target=run,name='hand-view-renderer',daemon=True)
    worker.start()
    return worker
