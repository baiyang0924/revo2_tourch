"""Depth-aware schematic target pose. No device geometry or feedback implied.

Six values are target percentages: thumb auxiliary, thumb flex, index, middle,
ring and little.  Drag to orbit. This module does not access hardware.
"""
from __future__ import annotations

import math
import queue
import threading
import time
import tkinter as tk
from PIL import Image, ImageDraw, ImageTk

BACKGROUND = '#f2f5f7'
INK = '#18334a'
MUTED = '#61798a'
SHELL = (185, 190, 194)       # anodised silver finger links
PALM = (32, 35, 40)           # black palm and flexible thumb housing
PLATE = (172, 178, 182)       # metallic back shell
JOINT = (29, 32, 35)
TRIM = (55, 59, 63)


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _rgb(c):
    return '#%02x%02x%02x' % tuple(int(_clamp(v, 0, 255)) for v in c)


def _shade(c, factor):
    return _rgb(tuple(v * factor for v in c))


def _project(point, yaw, pitch, w, h):
    x, y, z = point
    a, b = math.radians(yaw), math.radians(pitch)
    xx = math.cos(a)*x - math.sin(a)*z
    depth = math.sin(a)*x + math.cos(a)*z
    yy = math.cos(b)*(y-2.2) - math.sin(b)*depth
    depth = math.sin(b)*(y-2.2) + math.cos(b)*depth
    scale = min(w/7.4, h/8.6) * (8.5/(8.5-depth*.09))
    return (w*.50 + xx*scale, h*.53 - yy*scale, depth)


class _Scene:
    def __init__(self, yaw, pitch, w, h):
        self.yaw, self.pitch, self.w, self.h = yaw, pitch, w, h
        self.faces = []

    def face(self, points, color, outline='#9aafbc', factor=1):
        v = [_project(p, self.yaw, self.pitch, self.w, self.h) for p in points]
        self.faces.append((sum(p[2] for p in v)/len(v), [(p[0],p[1]) for p in v], _shade(color, factor), outline))

    def prism(self, outline, z0, z1, color):
        self.face([(x,y,z0) for x,y in outline], color, factor=.72)
        for i,(x,y) in enumerate(outline):
            x2,y2=outline[(i+1)%len(outline)]
            self.face([(x,y,z0),(x2,y2,z0),(x2,y2,z1),(x,y,z1)], color,
                      factor=.75+(.09 if x2>x else 0))
        self.face([(x,y,z1) for x,y in outline], color, factor=1.04)

    def segment(self, origin, theta, length, rx, rz, color=SHELL, tip=False):
        """Elliptical metal link, dark hinge and palm-side finger pad."""
        x,y,z=origin; a=math.radians(theta)
        sy,sz=math.cos(a),math.sin(a)
        # A black joint collar separates each swept metallic casing. Rounded
        # elliptical cross-sections keep the shape readable in oblique views.
        rings=[]; count=12
        stations=[(0,.67),(.08,.96),(.19,1),(.72,.95),(.9,.88),(1,.65)]
        for at,k in stations:
            ring=[]
            for i in range(count):
                t=2*math.pi*i/count;ux,uz=math.cos(t),math.sin(t)
                ring.append((x+rx*k*ux, y+length*at*sy-rz*k*uz*sz,
                             z+length*at*sz+rz*k*uz*sy))
            rings.append(ring)
        self.face(rings[0][::-1], JOINT, outline='#292d30',factor=.8)
        for j in range(len(rings)-1):
            for i in range(count):
                k=(i+1)%count;t=2*math.pi*(i+.5)/count
                base=JOINT if j==0 else color
                # The dark rubber finger pad occupies the front half of the distal link.
                if tip and j>=2 and math.sin(t)>.12: base=(38,40,42)
                f=.82+.18*math.cos(t-.7)
                self.face([rings[j][i],rings[j][k],rings[j+1][k],rings[j+1][i]],base,
                          outline=_shade(base,f),factor=f)
        self.face(rings[-1],(54,56,57) if tip else color,outline='#60676a',factor=.85)
        return (x,y+length*sy,z+length*sz)

    def oval(self,cx,cy,rx,ry,z,color,outline=None,steps=20):
        pts=[(cx+rx*math.cos(2*math.pi*i/steps),cy+ry*math.sin(2*math.pi*i/steps),z) for i in range(steps)]
        self.face(pts,color,outline=outline or _shade(color,.84))

    def palm_body(self):
        """Contoured palm with a black grip surface and an arched silver back."""
        sections=[(.12,.79),(.32,1.05),(.62,1.27),(1.2,1.34),(1.9,1.33),(2.58,1.23),(2.91,1.10),(3.12,.94)]
        count=20; rings=[]
        for y,width in sections:
            ring=[]
            for i in range(count):
                t=2*math.pi*i/count
                x=width*math.cos(t)
                # The black palm surface is shallower than the domed metallic back.
                z=(.49 if math.sin(t)>=0 else .61)*math.sin(t)
                ring.append((x,y,z))
            rings.append(ring)
        for j in range(len(rings)-1):
            for i in range(count):
                k=(i+1)%count;t=2*math.pi*(i+.5)/count
                front=math.sin(t)>0
                base=PALM if front else PLATE
                f=(.88+.12*math.cos(t-.3)) if front else (.86+.20*math.cos(t-3.8))
                self.face([rings[j][i],rings[j][k],rings[j+1][k],rings[j+1][i]],base,
                          outline=_shade(base,f),factor=f)
        self.face(rings[0][::-1],PALM,outline='#34383b');self.face(rings[-1],PALM,outline='#34383b')

    def bellows(self,origin,angle,length):
        """Dark concentric cuff at thumb base, like the photographed soft boot."""
        x,y,z=origin;dx,dy=math.sin(angle),math.cos(angle)
        side=(dy,-dx,0)
        core=[]
        for at,rx,rz in [(0,.39,.33),(.18,.39,.32),(.40,.30,.26),(.48,.27,.23)]:
            core.append([(x+dx*at+side[0]*rx*math.cos(2*math.pi*i/12),y+dy*at+side[1]*rx*math.cos(2*math.pi*i/12),z+rz*math.sin(2*math.pi*i/12)) for i in range(12)])
        for a,b in zip(core,core[1:]):
            for i in range(12):
                k=(i+1)%12;self.face([a[i],a[k],b[k],b[i]],(36,38,40),outline='#292c2e',factor=.83+.16*math.sin(i*math.pi/6))
        for j in range(5):
            at=j*.10; center=(x+dx*at,y+dy*at,z)
            rx=.42-j*.028; rz=.34-j*.018
            rings=[]
            for offset,k in [(-.025,.85),(0,1),(.025,.85)]:
                points=[]
                for i in range(12):
                    t=2*math.pi*i/12;points.append((center[0]+dx*offset+side[0]*rx*k*math.cos(t),center[1]+dy*offset+side[1]*rx*k*math.cos(t),z+rz*k*math.sin(t)))
                rings.append(points)
            for a,b in zip(rings,rings[1:]):
                for i in range(12):
                    k=(i+1)%12;self.face([a[i],a[k],b[k],b[i]],(44,46,48),outline='#292c2e',factor=.9+.15*math.sin(i*math.pi/6))

    def disk(self, center, theta, radius, color, facing=1):
        # A circular pivot drawn on the exposed palm-facing side.
        x,y,z=center; a=math.radians(theta)
        pts=[]
        for i in range(12):
            t=2*math.pi*i/12
            pts.append((x+radius*math.cos(t), y+radius*math.sin(t)*math.cos(a)-facing*.005*math.sin(a),
                        z+radius*math.sin(t)*math.sin(a)+facing*.005*math.cos(a)))
        self.face(pts,color,outline='#637f91')

    def build(self, pose):
        # Approximate proportions and materials from user photos, not a measured CAD.
        self.prism([(-.82,-.5),(.82,-.5),(.94,-.22),(.92,.14),(-.92,.14),(-.94,-.22)],-.40,.40,(150,154,158))
        self.prism([(-.86,-.25),(.86,-.25),(.90,-.12),(-.90,-.12)],-.42,.42,(37,40,43))
        self.palm_body()
        # Non-functional green accent on back, based on the photograph. It is
        # deliberately not connected to the application's status indicators.
        self.oval(0,.78,.25,.25,-.61,(20,23,25),'#111416')
        self.oval(0,.78,.185,.185,-.62,(57,194,107),'#2a914b')
        self.oval(0,.78,.135,.135,-.63,(21,25,25),'#18201d')
        # The front is darker; narrow ridges evoke the photographed rubber grip.
        for j in range(6):
            y=.65+j*.24;z=.50
            self.face([(-.80,y,z),(.70,y+.12,z),(.70,y+.16,z),(-.80,y+.04,z)],(48,50,53),outline='#303235')
        for i,(x,base,length,width) in enumerate([(-.93,2.94,1.83,.19),(-.31,3.00,2.12,.205),(.31,3.00,1.98,.19),(.90,2.89,1.62,.17)]):
            bend=_clamp(float(pose[i+2]),0,100)/100
            pos=(x,base,0.03)
            # Joint gaps and dark tip pads remain visible as fingers curl.
            for j,part in enumerate((.46,.32,.22)):
                theta=bend*(55,94,121)[j]
                start=pos
                pos=self.segment(pos,theta,length*part,width*(1-.08*j),.205*(1-.08*j),tip=j==2)
                if j in (1,2):
                    # Small flush fastener on the silver back of the fingertip.
                    a=math.radians(theta);at=length*part*.53;depth=.205*(1-.08*j)
                    cx,cy,cz=start[0],start[1]+at*math.cos(a)+depth*math.sin(a),start[2]+at*math.sin(a)-depth*math.cos(a)
                    points=[]
                    for k in range(10):
                        t=2*math.pi*k/10;rad=.047
                        points.append((cx+rad*math.cos(t),cy+rad*math.sin(t)*math.cos(a),cz+rad*math.sin(t)*math.sin(a)))
                    self.face(points,(54,57,59),outline='#52585a')
        # Thumb: auxiliary swings across palm; flex curls independently toward palm side.
        aux,flex=(_clamp(float(q),0,100)/100 for q in pose[:2])
        # Model the thumb slightly in front of the palm-facing surface: this
        # prevents the independent adduction axis from disappearing behind it.
        x,y,z=-1.16,1.10,.53
        ang=math.radians(-62+94*aux)
        self.bellows((x,y,z),ang,.48)
        x+=math.sin(ang)*.42;y+=math.cos(ang)*.42
        for j,length in enumerate((.74,.60,.40)):
            bend=math.radians(flex*(25,62,96)[j]); dx=math.sin(ang)*math.cos(bend)*length
            dy=math.cos(ang)*math.cos(bend)*length; dz=math.sin(bend)*length
            self.thumb_segment((x,y,z),ang,bend,length,.25*(1-.1*j),.22,tip=j==2)
            x,y,z=x+dx,y+dy,z+dz

    def thumb_segment(self, origin, angle, bend, length, rx, rz, tip=False):
        x,y,z=origin; ax,ay=math.sin(angle),math.cos(angle)
        u=(ay,-ax,0); v=(-ax*math.sin(bend),-ay*math.sin(bend),math.cos(bend)); direction=(ax*math.cos(bend),ay*math.cos(bend),math.sin(bend))
        ring_shape=[(-.70,-1),(.70,-1),(1,-.70),(1,.70),(.70,1),(-.70,1),(-1,.70),(-1,-.70)]
        rings=[]
        for at,k in [(0,.78),(.10,1),(.90,.90),(1,.68)]:
            rings.append([(x+direction[0]*length*at+rx*k*ux*u[0]+rz*k*uz*v[0], y+direction[1]*length*at+rx*k*ux*u[1]+rz*k*uz*v[1], z+direction[2]*length*at+rz*k*uz*v[2]) for ux,uz in ring_shape])
        self.face(rings[0][::-1],JOINT,outline='#292d30',factor=.74)
        for j in range(3):
            for i in range(8):
                k=(i+1)%8;base=JOINT if j==0 else ((38,40,42) if tip and i in (2,3,4) else SHELL)
                self.face([rings[j][i],rings[j][k],rings[j+1][k],rings[j+1][i]],base,outline=_shade(base,.82),factor=[.70,.78,.91,1.02,1.08,1,.87,.75][i]*(.9 if j!=1 else 1))
        self.face(rings[-1],JOINT if tip else SHELL,factor=1.08)

    def sorted_faces(self):
        return sorted(self.faces,key=lambda x:x[0])


class _SchematicHandView(tk.Canvas):
    """Interactive articulated perspective view of *target*, never sensor feedback."""
    def __init__(self, master, **kw):
        kw.setdefault('bg', BACKGROUND);kw.setdefault('highlightthickness',0)
        super().__init__(master, **kw)
        self.pose=[0.0]*6;self.yaw=36.0;self.pitch=18.0;self._last=0.;self._drag=None
        self._drawn_pose=None;self._pending=None
        self.bind('<Configure>',self._on_resize)
        self.bind('<ButtonPress-1>',self._start_drag)
        self.bind('<B1-Motion>',self._drag_motion)
        self.bind('<ButtonRelease-1>',self._end_drag)
        self.bind('<Double-Button-1>',self._reset)
    def _on_resize(self,event):self._render()
    def _start_drag(self,event):self._drag=(event.x,event.y,self.yaw,self.pitch)
    def _drag_motion(self,event):
        if self._drag:
            x,y,yaw,pitch=self._drag;self.yaw=(yaw+(event.x-x)*.45+180)%360-180
            self.pitch=_clamp(pitch+(event.y-y)*.35,-55,55);self._render()
    def _end_drag(self,event):self._drag=None
    def _reset(self,event=None):self.yaw,self.pitch=36.,18.;self._render()
    def set_view(self,yaw=36.,pitch=18.):self.yaw,self.pitch=float(yaw),_clamp(float(pitch),-55,55);self._render()
    def draw(self,pose):
        if len(pose)!=6:return
        new=[_clamp(float(v),0,100) for v in pose]
        self.pose=new
        if new==self._drawn_pose and self.find_withtag('scene'):return
        # Preview is deliberately capped below the command loop's rate; its
        # drawing workload must not pretend to be device-control timing.
        interval=1/15
        now=time.monotonic()
        if now-self._last>=interval:self._render()
        elif self._pending is None:
            self._pending=self.after(max(1,int((interval-(now-self._last))*1000)),self._run_pending)
    def _run_pending(self):
        self._pending=None
        self._render()
    def _cancel_pending(self):
        # A resize or pointer event can draw before the scheduled callback.
        # Cancel the Tcl timer before losing its handle on render or destroy.
        if self._pending is not None:
            self.after_cancel(self._pending)
            self._pending=None
    def _render(self):
        self._cancel_pending()
        w,h=self.winfo_width(),self.winfo_height()
        if w<20 or h<20:return
        self._last=time.monotonic();self._drawn_pose=list(self.pose);self.delete('scene')
        # Drawing hundreds of per-face Tk objects blocks the GUI thread for
        # tens of milliseconds. Rasterize the scene to one image instead.
        frame=Image.new('RGB',(w,h),BACKGROUND);painter=ImageDraw.Draw(frame)
        painter.ellipse((w*.29,h*.84,w*.71,h*.89),fill='#dce5ea')
        scene=_Scene(self.yaw,self.pitch,w,h);scene.build(self.pose)
        for _,pts,fill,outline in scene.sorted_faces():
            painter.polygon(pts,fill=fill,outline=outline)
        self._photo=ImageTk.PhotoImage(frame,master=self)
        self.create_image(0,0,anchor='nw',image=self._photo,tags='scene')
        self.create_text(18,17,anchor='nw',text='目标姿态 · 三维示意',fill=INK,font=('Microsoft YaHei UI',10,'bold'),tags='scene')
        side='掌心侧' if math.cos(math.radians(self.yaw)) >= 0 else '手背侧'
        self.create_text(18,39,anchor='nw',text=f'当前视角：{side}  ·  拖动旋转  ·  双击复位',fill=MUTED,font=('Microsoft YaHei UI',9),tags='scene')
        self.create_text(w/2,h-18,anchor='s',text='示意模型，不代表设备实时位置',fill=MUTED,font=('Microsoft YaHei UI',9),tags='scene')


class HandView(_SchematicHandView):
    """Official-model preview rendered off the Tk control thread, with fallback."""
    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        from official_view import create_worker
        self._requests=queue.Queue(maxsize=1);self._results=queue.Queue(maxsize=1)
        self._stop_render=threading.Event();self._seq=0;self._presented_seq=0;self._renderer_failed=False
        self.create_text(18,18,anchor='nw',text='正在加载三维手部模型…',fill=MUTED,tags='loading')
        self._worker=create_worker(self._requests,self._results,self._stop_render)
        self.bind('<Destroy>',self._close_worker,add='+')
        self._poll_id=self.after(30,self._poll)

    def _close_worker(self,event):
        if event.widget is self:
            self._stop_render.set()
            for pending in (self._pending, self._poll_id):
                if pending:
                    try:self.after_cancel(pending)
                    except tk.TclError:pass

    def _render(self):
        self._cancel_pending()
        if self._renderer_failed:
            super()._render()
            self.create_text(18,60,anchor='nw',text='官方模型加载失败，已使用近似示意',fill='#9b5234',tags='scene')
            return
        w,h=self.winfo_width(),self.winfo_height()
        if w<20 or h<20:return
        self._last=time.monotonic()
        self._drawn_pose=list(self.pose);self._seq+=1
        request=(self._seq,list(self.pose),self.yaw,self.pitch)
        try:self._requests.get_nowait()
        except queue.Empty:pass
        try:self._requests.put_nowait(request)
        except queue.Full:pass

    def _poll(self):
        if not self.winfo_exists():return
        try:
            seq,frame,error,frame_yaw=self._results.get_nowait()
        except queue.Empty:pass
        else:
            if error:
                self._renderer_failed=True
                self.delete('loading')
                self._render()
            elif frame is not None and seq>self._presented_seq:
                w,h=self.winfo_width(),self.winfo_height()
                size=max(20,min(int(w*.84),int(h*.84)))
                frame=frame.resize((size,size),Image.Resampling.LANCZOS)
                self._photo=ImageTk.PhotoImage(frame,master=self)
                self.delete('scene');self.delete('loading')
                self.create_image(w/2,h*.52,anchor='center',image=self._photo,tags='scene')
                status='目标姿态 · Revo2 三维模型' if seq==self._seq else '目标预览 · 更新中'
                self.create_text(18,17,anchor='nw',text=status,fill=INK,font=('Microsoft YaHei UI',10,'bold'),tags='scene')
                # The view label follows the frame actually presented, not a
                # newer request that the renderer hasn't completed yet.
                side='掌心侧' if math.cos(math.radians(frame_yaw))>=0 else '手背侧'
                self.create_text(18,39,anchor='nw',text=f'当前视角：{side}  ·  拖动旋转  ·  双击复位',fill=MUTED,font=('Microsoft YaHei UI',9),tags='scene')
                self.create_text(w/2,h-18,anchor='s',text='目标示意，非设备实时反馈',fill=MUTED,font=('Microsoft YaHei UI',9),tags='scene')
                self._presented_seq=seq
        self._poll_id=self.after(30,self._poll)
