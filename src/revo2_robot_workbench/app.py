from __future__ import annotations

import json
import math
import os
from pathlib import Path
import queue
import threading
import time
import traceback
from collections import deque
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog

from camera_picker import CameraPicker
from control import OutputGate, valid_pose
from motion import Frame, Gesture, Library, Playback, Recorder
from keyframe_table import KeyframeTable
from transport import Transport
from vision_stream import LatestVisionEvents, VisionRates

HERE = Path(__file__).resolve().parent
VERSION = '2026.12.28.1'
DATA = HERE / 'data'
BG = '#edf2f6'
PANEL = '#ffffff'
CARD = '#f5f8fb'
EDGE = '#dce5ed'
FG = '#172b3b'
MUTED = '#526a7d'
ACCENT = '#1767a8'
BLUE = '#1767a8'
AXES = ['拇指 · 横向内收', '拇指 · 关节弯曲', '食指', '中指', '无名指', '小指']
POWER_ICON = """#define power_width 20
#define power_height 20
static unsigned char power_bits[] = {
    0x00,0x00,0x00, 0x00,0x06,0x00, 0x40,0x26,0x00, 0x60,0x66,0x00,
    0x70,0xe6,0x00, 0x38,0xc6,0x01, 0x1c,0x86,0x03, 0x1c,0x86,0x03,
    0x0c,0x06,0x03, 0x0c,0x06,0x03, 0x0c,0x06,0x03, 0x0c,0x00,0x03,
    0x1c,0x80,0x03, 0x1c,0x80,0x03, 0x38,0xc0,0x01, 0xf0,0xf0,0x00,
    0xe0,0x7f,0x00, 0xc0,0x3f,0x00, 0x00,0x00,0x00, 0x00,0x00,0x00 };
"""


def label(parent, text='', size=10, color=FG, bold=False, **kw):
    return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=color,
                    font=('Microsoft YaHei UI', size, 'bold' if bold else 'normal'), **kw)


def button(parent, text, command, kind='normal', **kw):
    bg, fg = (ACCENT, '#ffffff') if kind == 'primary' else (('#f9e9e8', '#8e2928') if kind == 'stop' else (EDGE, FG))
    padx = kw.pop('padx', 14)
    pady = kw.pop('pady', 9)
    return tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                     activebackground='#bdd6e9', activeforeground=FG, relief='flat', bd=0,
                     cursor='hand2', padx=padx, pady=pady, font=('Microsoft YaHei UI', 10), **kw)


class HandView(tk.Canvas):
    """Articulated target illustration; geometry is not a measured robot model."""
    def __init__(self, master, **kw):
        super().__init__(master, bg=PANEL, highlightthickness=0, **kw)
        self.pose = [0] * 6
        self.bind('<Configure>', lambda e: self.draw(self.pose))

    def draw(self, pose):
        self.pose = list(pose)
        self.delete('scene')
        w,h=max(1,self.winfo_width()),max(1,self.winfo_height())
        scale=min(w/460,h/390)
        ox,oy=(w-460*scale)/2,(h-390*scale)/2
        def coords(points):
            return [v for x,y in points for v in (ox+x*scale,oy+y*scale)]
        def poly(points,fill,outline=''):
            self.create_polygon(*coords(points),fill=fill,outline=outline,width=max(1,scale),joinstyle='round',tags='scene')
        def stroke(points,color,width):
            self.create_line(*coords(points),fill=color,width=max(1,width*scale),capstyle='round',joinstyle='round',tags='scene')
        def oval(x,y,rx,ry,fill,outline=''):
            self.create_oval(ox+(x-rx)*scale,oy+(y-ry)*scale,ox+(x+rx)*scale,oy+(y+ry)*scale,fill=fill,outline=outline,width=max(1,scale),tags='scene')
        def txt(x,y,text,color=MUTED,size=9):
            self.create_text(ox+x*scale,oy+y*scale,text=text,fill=color,font=('Microsoft YaHei UI',max(8,int(size*scale))),tags='scene')
        # Soft workshop backdrop and a grounded palm silhouette make the joint
        # movement easier to read without implying measured joint geometry.
        oval(233,350,116,15,'#edf2f5')
        for yy in range(62,350,38):
            for xx in range(65,410,38): oval(xx,yy,1,1,'#e6edf2')
        poly([(174,250),(290,250),(305,315),(289,347),(191,347),(170,317)],'#bac9d3')
        poly([(182,250),(287,250),(297,319),(282,337),(193,337),(180,317)],'#e8eef2','#a9bbc7')
        stroke([(211,334),(211,347),(270,347),(270,334)],'#879ca9',3)
        poly([(152,192),(171,163),(294,158),(321,190),(313,268),(288,300),(197,307),(163,278)],'#b7c6cf','#8fa4b1')
        poly([(159,188),(176,169),(290,165),(313,190),(304,261),(281,290),(198,297),(170,273)],'#edf3f6','#b5c6d0')
        poly([(179,193),(190,182),(279,179),(294,194),(287,251),(270,271),(205,276),(185,260)],'#f9fbfc','#d5e0e6')
        for px,py in [(180,184),(293,181),(185,270),(282,265)]:
            oval(px,py,3.2,3.2,'#879dab');oval(px,py,1,1,'#dce7ec')
        txt(237,227,'REVO 2',color='#7d929f',size=10)
        txt(237,246,'目标姿态',color='#718997',size=9)
        # A segmented shell and visible pivots replace the old line stick hand.
        def finger(points,width):
            stroke(points,'#8fa5b1',width+4)
            stroke(points,'#c3d0d8',width)
            for i in range(len(points)-1):
                a,b=points[i],points[i+1]
                stroke([a,b],'#edf3f6',max(4,width-7))
                stroke([(a[0]-width*.18,a[1]),(b[0]-width*.18,b[1])],'#ffffff',max(1,width*.10))
            for px,py in points[:-1]:
                oval(px,py,width*.27,width*.27,'#8198a6','#eef3f5')
                oval(px,py,width*.105,width*.105,'#dfe9ee')
            oval(points[-1][0],points[-1][1],width*.26,width*.22,'#d9e6ed','#a9bbc6')
        for i,(x,y,length,width,spread) in enumerate([(183,177,110,22,-.10),(220,166,139,24,-.025),(257,164,126,23,.035),(292,175,102,21,.105)]):
            bend=max(0,min(100,float(pose[i+2])))/100
            points=[(x,y)]
            for j in range(3):
                angle=bend*(.48+j*.56)*1.25
                length_j=length*([.39,.34,.27][j])
                # Project the out-of-plane bend into an oblique view. The
                # projection intentionally shows a change in silhouette as
                # well as foreshortening; it is illustrative, not calibrated.
                x+=spread*length_j+.12*length_j*math.sin(angle)
                y-=length_j*(math.cos(angle)-.80*math.sin(angle))
                points.append((x,y))
            finger(points,width)
        aux,flex=[max(0,min(100,float(v)))/100 for v in pose[:2]]
        angle=-1.05+aux*.75
        x,y=166,244;points=[(x,y)]
        for j,length in enumerate([46,37,28]):
            a=angle+flex*j*.42
            x+=math.sin(a)*length;y-=math.cos(a)*length
            points.append((x,y))
        finger(points,23)
        txt(232,374,'姿态示意  ·  不代表实际位置',color='#526a7d',size=9)


class App:
    def __init__(self, root):
        self.root = root
        DATA.mkdir(exist_ok=True)
        self.events = queue.Queue()
        self.vision_events = LatestVisionEvents()
        self.vision_rates = VisionRates()
        self._next_rates = 0.
        self.settings = self._load_settings()
        self.library = Library(DATA / 'gestures.json')
        # This hand reports 130 deg/s over 81 deg travel for the four fingers
        # (~160%/s). Keep the trajectory below that physical capability.
        self.player = Playback(max_rate=150)
        self.recorder = Recorder()
        self.recording = False
        self.pending_record = None
        self.raw_history = deque(maxlen=30)
        self.record_started = 0.0
        self.transport = Transport(on_event=self.events.put)
        self.gate = OutputGate(self.transport.set_pose)
        self.worker = None
        self._camera_stopping = False
        self._follow_opened_camera = False
        self.mapper = None
        self.latest_raw = None
        self.latest_vision = 0.0
        self.tracking = False
        self.following = False
        self._follow_deadline = None
        self._record_on_follow = False
        self._vision_waiting = False
        self._vision_resume = None
        self.arm_pending = False
        self.closing = False
        self.edit_frames = []
        self.edit_id = None
        self._updating_sliders = False
        self._manual_preview = False
        self.was_playing = False
        self._previewing_gesture = False
        # Keep the complete preview, including unsaved drafts, past its last tick.
        self._prepared_gesture = None
        self._preview_selection = ()
        self._next_tick = time.monotonic()
        self._last_draw = 0.0
        self.pages = {}
        self.nav_buttons = {}
        # Stable density on high-DPI laptops; do not let a point-size scale make
        # the six-axis controls larger than the available desktop.
        root.tk.call('tk', 'scaling', 1.25)
        root.title(f'灵巧手工作台 · 控制与示教  {VERSION}')
        root.configure(bg=BG)
        width = min(1450, root.winfo_screenwidth()-70)
        height = min(930, root.winfo_screenheight()-90)
        root.geometry(f'{width}x{height}+25+25')
        root.minsize(min(1280, width), min(760, height))
        try: root.iconbitmap(str(HERE / 'hand_studio.ico'))
        except tk.TclError: pass
        self._styles()
        self._build()
        self.refresh_library()
        self.show_page('舞台演示')
        self.log('已进入离线预览。点击“开始模仿”可开启摄像头，实机连接和电机需手动启用。')
        if self.library.error: self.log(str(self.library.error))
        recovery=DATA/'recording_recovery.json'
        if recovery.exists():
            try:
                candidate=Gesture.from_dict(json.loads(recovery.read_text(encoding='utf-8')))
                if not any(g.id==candidate.id for g in self.library.gestures()):
                    self.pending_record=candidate;self.record_button.configure(text='重试保存录制')
                    self.log('发现未保存的录制，可在视觉手套页点击“重试保存录制”。')
            except (OSError,ValueError):self.log('录制恢复文件无法读取，原文件已保留。')
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind('<Escape>', lambda e: self.stop())
        root.report_callback_exception = self.callback_error
        self._tick_after = root.after(40, self.tick)

    def _styles(self):
        s = ttk.Style()
        s.theme_use('clam')
        s.configure('.', background=PANEL, foreground=FG, fieldbackground=CARD, font=('Microsoft YaHei UI',10))
        s.configure('Treeview', background=PANEL, foreground=FG, fieldbackground=PANEL, rowheight=35, borderwidth=0)
        s.configure('Treeview.Heading', background=CARD, foreground=MUTED, relief='flat')
        s.map('Treeview', background=[('selected','#dcebf8')], foreground=[('selected','#164d79')])
        s.configure('TEntry', padding=6, insertcolor=FG)
        s.configure('TCombobox', padding=5, arrowcolor=FG)
        s.map('TCombobox', fieldbackground=[('readonly',CARD)], foreground=[('readonly',FG)])
        s.configure('Horizontal.TScale', background=PANEL, troughcolor=BG)
        s.configure('Horizontal.TProgressbar', background=ACCENT, troughcolor=BG, borderwidth=0)
        s.configure('TCheckbutton', background=PANEL, foreground=FG)
        s.map('TCheckbutton',background=[('active',PANEL)])
        s.configure('TSpinbox', arrowsize=16, fieldbackground=CARD)

    def _build(self):
        top = tk.Frame(self.root,bg=BG)
        top.pack(fill='x',padx=24,pady=(16,12))
        brand=tk.Frame(top,bg=BG); brand.pack(side='left')
        label(brand,'灵巧手工作台',21,FG,True).pack(anchor='w')
        label(brand,'HAND STUDIO  /  控制与示教',9,MUTED).pack(anchor='w',pady=(2,0))
        label(top,'右手  ·  动作编排  ·  视觉示教',10,MUTED).pack(side='left',padx=24,anchor='s',pady=4)
        self.mode_text=label(top,'●  离线预览',11,ACCENT,True); self.mode_text.pack(side='right',padx=8)

        strip=tk.Frame(self.root,bg=PANEL); strip.pack(fill='x',padx=24,pady=(0,14))
        self.host=tk.StringVar(value=self.settings.get('host','192.0.2.1'))
        self.user=tk.StringVar(value=self.settings.get('user','bxi'))
        label(strip,'机器人',10,MUTED).pack(side='left',padx=(14,7))
        ttk.Entry(strip,textvariable=self.host,width=17).pack(side='left',pady=12)
        self.connect_btn=button(strip,'连接 / 只读检查',self.connect);self.connect_btn.pack(side='left',padx=8)
        button(strip,'断开',self.disconnect).pack(side='left',padx=(0,10))
        self._build_arm_button(strip).pack(side='left',padx=10)
        button(strip,'复位张开',self.reset).pack(side='right',padx=(8,14))
        button(strip,'■  停止 / 保持',self.stop,'stop').pack(side='right',padx=4)

        body=tk.Frame(self.root,bg=BG);body.pack(fill='both',expand=True,padx=24)
        side=tk.Frame(body,bg=BG,width=145);side.pack(side='left',fill='y',padx=(0,16));side.pack_propagate(False)
        for i,name in enumerate(['舞台演示','手势编辑','视觉手套','连接与说明']):
            b=button(side,name,lambda n=name:self.show_page(n),anchor='w')
            b.pack(fill='x',pady=(0,8));self.nav_buttons[name]=b
        label(side,'动作结束后保持\n最后一个目标姿态',10,MUTED,justify='left').pack(anchor='w',pady=(22,8))
        label(side,'ESC  停止发送',10,BLUE).pack(anchor='w')
        label(side,'本机计算视觉\n录制仅保存动作参数',9,MUTED,justify='left').pack(side='bottom',anchor='w',pady=14)
        self.content=tk.Frame(body,bg=BG);self.content.pack(side='left',fill='both',expand=True)
        self.controls=tk.Frame(body,bg=PANEL,width=275);self.controls.pack(side='right',fill='y',padx=(16,0));self.controls.pack_propagate(False)
        self._build_controls()
        for name in self.nav_buttons:
            self.pages[name]=tk.Frame(self.content,bg=BG)
        self._build_stage(self.pages['舞台演示'])
        self._build_editor(self.pages['手势编辑'])
        self._build_vision(self.pages['视觉手套'])
        self._build_connection(self.pages['连接与说明'])
        bottom=tk.Frame(self.root,bg=BG);bottom.pack(fill='x',padx=24,pady=(8,12))
        self.status=label(bottom,'准备就绪',9,MUTED,anchor='w');self.status.pack(side='left',fill='x',expand=True)
        label(bottom,'保持目标 ≠ 硬件急停  ·  命令值与实际位置分别显示',9,MUTED).pack(side='right')
        # Reserve the safety/status footer before the flexible body shrinks.
        bottom.pack_configure(before=body,side='bottom')

    def _build_controls(self):
        label(self.controls,'六轴实时调节',14,FG,True).pack(anchor='w',padx=16,pady=(10,2))
        label(self.controls,'0 = 张开 / 外展    100 = 弯曲 / 内收',9,MUTED).pack(anchor='w',padx=16,pady=(0,5))
        self._build_manual_modes()
        self.slider_vars=[];self.slider_labels=[]
        for i,name in enumerate(AXES):
            row=tk.Frame(self.controls,bg=PANEL);row.pack(fill='x',padx=16,pady=(3,0))
            label(row,f'{i+1:02d}  {name}',10,BLUE if i<2 else FG).pack(side='left')
            value=label(row,'0%',10,ACCENT);value.pack(side='right');self.slider_labels.append(value)
            var=tk.DoubleVar(value=0);self.slider_vars.append(var)
            ttk.Scale(self.controls,from_=0,to=100,variable=var,command=lambda v,j=i:self.on_slider(j,v)).pack(fill='x',padx=16,pady=(2,2))
        self.apply_button=button(self.controls,'应用当前姿态',self.apply_current,'primary')
        self.apply_button.pack(fill='x',padx=16,pady=4)
        self.refresh_manual_controls()
        button(self.controls,'保存为新手势',self.save_snapshot).pack(fill='x',padx=16,pady=3)
        self.actual_text=label(self.controls,'实际位置：未连接\n单位：%，并非力或扭矩',9,MUTED,wraplength=240,justify='left')
        self.actual_text.pack(anchor='w',padx=16,pady=6)

    def _build_stage(self,page):
        label(page,'动作工作区',17,FG,True).pack(anchor='w',pady=(0,4))
        label(page,'选择手势并预览，连接设备后可执行动作。',10,MUTED).pack(anchor='w',pady=(0,14))
        area=tk.Frame(page,bg=BG);area.pack(fill='both',expand=True)
        bank=tk.Frame(area,bg=PANEL,width=230);bank.pack(side='left',fill='y',padx=(0,12));bank.pack_propagate(False)
        label(bank,'手势库',13,FG,True).pack(anchor='w',padx=14,pady=(14,9))
        self.search=tk.StringVar();self.search.trace_add('write',lambda *a:self.refresh_library())
        ttk.Entry(bank,textvariable=self.search).pack(fill='x',padx=12,pady=(0,9))
        self.category=tk.StringVar(value='全部')
        self.categories=ttk.Combobox(bank,textvariable=self.category,values=['全部'],state='readonly')
        self.categories.pack(fill='x',padx=12,pady=(0,9));self.categories.bind('<<ComboboxSelected>>',lambda e:self.refresh_library())
        self._build_gesture_buttons(bank)
        list_frame=tk.Frame(bank,bg=PANEL);list_frame.pack(fill='both',expand=True,padx=7,pady=(0,10))
        self.gesture_tree=ttk.Treeview(list_frame,show='tree',selectmode='browse')
        scroll=ttk.Scrollbar(list_frame,orient='vertical',command=self.gesture_tree.yview)
        scroll.pack(side='right',fill='y');self.gesture_tree.configure(yscrollcommand=scroll.set)
        self.gesture_tree.pack(side='left',fill='both',expand=True)
        self.gesture_tree.bind('<<TreeviewSelect>>',self.select_gesture)
        right=tk.Frame(area,bg=PANEL);right.pack(side='left',fill='both',expand=True)
        self.selected_title=label(right,'选择一个动作',15,FG,True);self.selected_title.pack(anchor='w',padx=18,pady=(15,4))
        self.selected_desc=label(right,'',10,MUTED,wraplength=400,justify='left');self.selected_desc.pack(anchor='w',padx=18)
        self.hand_view=HandView(right,height=330);self.hand_view.pack(fill='both',expand=True,padx=4)
        label(right,'六轴指令示意 · 非实际位置反馈',9,MUTED).pack(pady=(0,8))
        self.play_label=label(right,'待命 · 保持当前目标',10,ACCENT);self.play_label.pack(anchor='w',padx=18,pady=(0,6))
        self.progress=ttk.Progressbar(right,maximum=1);self.progress.pack(fill='x',padx=18,pady=(0,14))
        actions=tk.Frame(page,bg=BG);actions.pack(fill='x',pady=(14,0))
        self.frame_button=button(actions,'仅应用当前帧',self.apply_sliders)
        self.frame_button.pack(side='left',padx=(0,8))
        button(actions,'整库连播',self.play_all).pack(side='left',padx=(0,8))
        button(actions,'编辑选中',self.load_editor).pack(side='left')
        self.speed=tk.DoubleVar(value=1.0)
        ttk.Combobox(actions,textvariable=self.speed,values=[.5,.75,1.0,1.25,1.5],width=5,state='readonly').pack(side='right')
        label(actions,'速度 ×',10,MUTED).pack(side='right',padx=7)
        actions.pack_configure(before=area,side='bottom')

    def _build_editor(self,page):
        label(page,'手势与动作编排',18,FG,True).pack(anchor='w')
        label(page,'调节右侧滑块 → 添加关键帧 → 设置过渡时间 → 保存。',10,MUTED).pack(anchor='w',pady=(4,16))
        card=tk.Frame(page,bg=PANEL);card.pack(fill='both',expand=True)
        row=tk.Frame(card,bg=PANEL);row.pack(fill='x',padx=16,pady=16)
        label(row,'动作名称').pack(side='left',padx=(0,10))
        self.edit_name=tk.StringVar(value='我的新手势')
        ttk.Entry(row,textvariable=self.edit_name).pack(side='left',fill='x',expand=True)
        self.edit_duration=tk.DoubleVar(value=1.0)
        label(row,'过渡秒数',10,MUTED).pack(side='left',padx=8)
        ttk.Spinbox(row,from_=.1,to=30,increment=.1,textvariable=self.edit_duration,width=6).pack(side='left')
        timeline_frame=tk.Frame(card,bg=PANEL);timeline_frame.pack(fill='both',expand=True,padx=16,pady=(0,12))
        self.timeline=KeyframeTable(timeline_frame,height=10)
        self.timeline.bind('<<TreeviewSelect>>',self.frame_select)
        row=tk.Frame(card,bg=PANEL);row.pack(fill='x',padx=16,pady=(0,8))
        for title,fn in [('＋ 添加滑块姿态',self.add_frame),('替换选中帧',self.replace_frame),('移除帧',self.remove_frame),('↑',lambda:self.move_frame(-1)),('↓',lambda:self.move_frame(1))]:
            button(row,title,fn,padx=8).pack(side='left',padx=(0,6))
        label(card,'选帧后可调整滑条并应用当前姿态。预演草稿后可执行完整手势。',9,MUTED,wraplength=650,justify='left').pack(anchor='w',padx=16,pady=(0,14))
        row=tk.Frame(page,bg=BG);row.pack(fill='x',pady=(14,0))
        for title,fn,kind in [('另存新动作',lambda:self.save_editor(False),'primary'),('保存修改',lambda:self.save_editor(True),'normal'),('预演草稿',self.preview_editor,'normal'),('新建',self.new_editor,'normal'),('删除自定义动作',self.delete_gesture,'normal')]:
            button(row,title,fn,kind,padx=10).pack(side='left',padx=(0,6))
        row.pack_configure(before=card,side='bottom')

    def _build_vision(self,page):
        label(page,'视觉手套 · 右手示教',18,FG,True).pack(anchor='w')
        label(page,'点“开始模仿”自动开启摄像头。请让一只右手完整入镜，标定可选。',10,MUTED).pack(anchor='w',pady=(4,12))
        card=tk.Frame(page,bg=PANEL);card.pack(fill='both',expand=True)
        row=tk.Frame(card,bg=PANEL);row.pack(fill='x',padx=14,pady=12)
        label(row,'摄像头').pack(side='left')
        self.camera_picker=CameraPicker(row,self.settings,self.camera_choices_changed)
        self.cam_button=button(row,'开启摄像头',self.toggle_camera,state='disabled');self.cam_button.pack(side='left',padx=6)
        self.follow_button=button(row,'开始模仿',self.toggle_follow,'primary');self.follow_button.pack(side='left',padx=6)
        self.camera_label=label(card,'CAMERA OFF\n\n开启摄像头后，将右手完整放入画面。\n掌心或手背均可尝试；保持光线均匀、关节可见。',14,MUTED,justify='center')
        self.camera_label.pack(fill='both',expand=True,padx=14,pady=5)
        self.vision_status=label(card,'尚未开启摄像头',10,BLUE);self.vision_status.pack(anchor='w',padx=16,pady=8)
        self.vision_rate=label(card,'',9,MUTED)
        self.vision_rate.pack(anchor='w',padx=16,pady=(0,6))
        row=tk.Frame(card,bg=PANEL);row.pack(fill='x',padx=14,pady=(0,10))
        for text,key in [('① 张开基准','open'),('② 握拳 / 竖弯','fist'),('③ 拇指伸直横收','thumb_in')]:
            button(row,text,lambda n=key:self.calibrate(n),padx=9).pack(side='left',padx=(0,6))
        label(card,'校准时暂停模仿。③ 保持拇指关节伸直，只向掌心横收。',9,MUTED,wraplength=620,justify='left').pack(anchor='w',padx=16,pady=(0,12))
        row=tk.Frame(page,bg=BG);row.pack(fill='x',pady=(12,0))
        self.record_name=tk.StringVar(value='我的右手示教')
        ttk.Entry(row,textvariable=self.record_name,width=22).pack(side='left',fill='x',expand=True,padx=(0,8))
        self.record_button=button(row,'●  开始录制',self.toggle_record,'stop');self.record_button.pack(side='left')
        note=label(page,'录制保存六轴控制目标与时间，可在手势库重复演示。最长 120 秒。',9,MUTED,wraplength=700,justify='left')
        note.pack(anchor='w',pady=(8,0))
        note.pack_configure(before=card,side='bottom')
        row.pack_configure(before=card,side='bottom')

    def _build_connection(self,page):
        label(page,'连接与使用说明',18,FG,True).pack(anchor='w',pady=(0,14))
        card=tk.Frame(page,bg=PANEL);card.pack(fill='x')
        row=tk.Frame(card,bg=PANEL);row.pack(fill='x',padx=16,pady=14)
        label(row,'SSH 用户名').pack(side='left',padx=(0,8));ttk.Entry(row,textvariable=self.user,width=13).pack(side='left')
        button(row,'读取实际位置',self.read_positions).pack(side='left',padx=12)
        button(row,'打开数据目录',lambda:os.startfile(str(DATA))).pack(side='left')
        from phone_setup import show_phone_setup
        button(row,'分享给手机',lambda:show_phone_setup(self)).pack(side='left',padx=6)
        instructions=('1. 笔记本连接机器人所在网络，填入 IP，点击“连接并读取”。\n'
                      '2. 启用电机后，点“执行选中手势”可直接播放整段。手动调节可切到“手势预览”，再点“应用当前姿态”。\n'
                      '3. 视觉示教：点击“开始模仿”，让一只右手完整入镜。可选三步标定。\n'
                      '4. 录制结束自动加入手势库；可进入编辑页调整关键帧。\n\n'
                      '连接路径：Windows → SSH → 机器人自身的 CANFD 驱动 → 右手。\n'
                      '机器人需要已有 ~/grasp/hand_canfd.py 及运行中的硬件栈。\n'
                      '停止、断开或退出均不发送张手命令。复位张开是单独动作。\n'
                      '停止发送不会切断电机电源；手仍可能完成最后一个目标。\n'
                      '短暂丢手先保持，3 秒内重新识别自动续接；更久则停止模仿。')
        label(card,instructions,10,MUTED,justify='left',wraplength=690).pack(anchor='w',padx=16,pady=(0,16))
        self.output_rate=label(card,'实测命令输出：等待动作（与相机帧率、电机内部频率不同）',9,BLUE)
        self.output_rate.pack(anchor='w',padx=16,pady=(0,12))
        label(page,'运行日志',12,FG,True).pack(anchor='w',pady=(14,8))
        self.logbox=tk.Text(page,bg=PANEL,fg=MUTED,insertbackground=FG,relief='flat',font=('Consolas',10),height=8,wrap='word',state='disabled')
        self.logbox.pack(fill='both',expand=True)

    def _load_settings(self):
        try:
            values=json.loads((DATA/'settings.json').read_text(encoding='utf-8'))
            return values if isinstance(values,dict) else {}
        except (OSError, ValueError): return {}

    def _save_settings(self):
        values={'host':self.host.get().strip(),'user':self.user.get().strip(),**self.camera_picker.settings_fields()}
        p=DATA/'settings.json';tmp=p.with_suffix('.tmp')
        tmp.write_text(json.dumps(values,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(p)

    def show_page(self,name):
        if name != '舞台演示': self.cancel_gesture_preview()
        self.leave_vision(name)
        self.active_page=name
        for n,p in self.pages.items():
            p.pack_forget();self.nav_buttons[n].configure(bg=EDGE if n==name else BG,fg=ACCENT if n==name else MUTED)
        self.pages[name].pack(fill='both',expand=True)
        if name=='视觉手套':self.camera_picker.refresh()

    def log(self,msg):
        if not hasattr(self,'logbox'): return
        text=f'{time.strftime("%H:%M:%S")}  {msg}'
        self.logbox.configure(state='normal');self.logbox.insert('end',text+'\n')
        if int(self.logbox.index('end-1c').split('.')[0])>300: self.logbox.delete('1.0','50.0')
        self.logbox.see('end');self.logbox.configure(state='disabled');self.status.configure(text=msg[:110])

    def focus_search(self):
        if self.active_page == '舞台演示':
            self.search_entry.focus_set()
            self.search_entry.selection_range(0, 'end')
            return 'break'

    def clear_search(self):
        self.category.set('全部')
        self.search.set('')
        self.focus_search()

    def refresh_library(self):
        if not hasattr(self,'gesture_tree'): return
        selected=self.gesture_tree.selection()
        for item in self.gesture_tree.get_children(): self.gesture_tree.delete(item)
        gestures=self.library.gestures()
        self.categories.configure(values=['全部']+sorted({g.category for g in gestures}))
        for g in gestures:
            if self.search.get().strip().lower() not in (g.name+' '+g.description).lower(): continue
            if self.category.get() not in ('全部',g.category): continue
            mark='◇' if len(g.frames)==1 else '≈'
            self.gesture_tree.insert('', 'end',iid=g.id,text=f'{mark}  {g.name}')
        rows=self.gesture_tree.get_children()
        if hasattr(self,'library_count'):
            self.library_count.configure(text=f'{len(rows)} / {len(gestures)}')
        if rows:
            item=selected[0] if selected and selected[0] in rows else rows[0]
            self.gesture_tree.selection_set(item)
        self.select_gesture()

    def selected(self):
        sel=self.gesture_tree.selection()
        return self.library.get(sel[0]) if sel else None

    def _build_gesture_buttons(self, bank):
        self.execute_button=button(bank,'执行选中手势',self.play_selected,'primary',pady=7,state='disabled')
        self.execute_button.pack(side='bottom',fill='x',padx=10,pady=(0,10))
        self.preview_button=button(bank,'预览选中手势',self.preview_selected,pady=7)
        self.preview_button.pack(side='bottom',fill='x',padx=10,pady=(0,6))

    def select_gesture(self,event=None):
        if self._prepared_gesture and self.gesture_tree.selection() != self._preview_selection:
            self.cancel_gesture_preview()
        g=self.selected()
        self.preview_button.configure(state='normal' if g else 'disabled')
        self.refresh_manual_controls()
        if g:
            self.selected_title.configure(text=g.name)
            self.selected_desc.configure(text=f'{g.description}\n{len(g.frames)} 帧 · 编排 {sum(f.duration for f in g.frames):.1f} 秒 · 播放自动限速')
        else:
            self.selected_title.configure(text='没有匹配的手势')
            self.selected_desc.configure(text='请修改关键字或点击“清空”恢复全部手势。')

    def set_sliders(self,pose):
        self._updating_sliders=True
        for i,x in enumerate(pose):
            self.slider_vars[i].set(x);self.slider_labels[i].configure(text=f'{x:.0f}%')
        self._updating_sliders=False

    def slider_pose(self): return [v.get() for v in self.slider_vars]

    def _build_manual_modes(self):
        self.live = tk.BooleanVar(value=True)
        self._active_live = True
        modes = tk.Frame(self.controls, bg=PANEL)
        modes.pack(fill='x', padx=14, pady=(3, 1))
        for title, live in [('实时控制', True), ('手势预览', False)]:
            ttk.Radiobutton(modes, text=title, variable=self.live, value=live,
                            command=self.change_manual_mode).pack(side='left', padx=(0, 8))
        self.manual_hint = label(self.controls, size=9, color=MUTED)
        self.manual_hint.pack(anchor='w', padx=14, pady=(0, 2))

    @staticmethod
    def _set_action_enabled(widget, enabled):
        widget.configure(state='normal' if enabled else 'disabled',
                         bg=ACCENT if enabled else EDGE, disabledforeground=MUTED,
                         cursor='hand2' if enabled else 'arrow')

    def refresh_manual_controls(self):
        live = self.live.get()
        ready = self.gate.armed and self.gate.recovery_id is None
        gesture = self._prepared_gesture
        playing = self.player.running and not self._previewing_gesture
        if hasattr(self, 'execute_button'):
            selected = bool(self.gesture_tree.selection())
            self._set_action_enabled(self.execute_button, ready and selected)
            self.frame_button.configure(state='normal' if ready and gesture and not playing else 'disabled')
        text = f'执行完整手势 · {len(gesture.frames)} 帧' if gesture else '应用当前姿态'
        self.apply_button.configure(text=text)
        self._set_action_enabled(self.apply_button, ready and not live and not playing)
        if self.gate.recovery_id is not None:
            hint = '正在对齐位置，稍后可继续控制' if live else '可继续预览，位置对齐后可应用'
        elif live:
            hint = '拖动滑条即发送实机目标' if self.gate.armed else '启用电机后，拖动即可控制'
        elif playing:
            hint = '手势执行中，按 Esc 停止'
        elif gesture:
            hint = ('从头执行' if ready else '启用后可执行') + f'「{gesture.name[:10]}」'
        else:
            hint = '拖动只预览，应用后发送当前姿态' if ready else '拖动可预览，启用电机后可应用'
        self.manual_hint.configure(text=hint)

    def cancel_gesture_preview(self):
        if self._prepared_gesture is None:
            return
        if self._previewing_gesture:
            self.clear_source()
        else:
            self._prepared_gesture = None
            self.refresh_manual_controls()

    def _hold_for_manual_input(self):
        if self._prepared_gesture or self.player.running or self.following or self.follow_pending or self.recording or self.gate.owner != '保持':
            self.clear_source(cancel_target=True)

    def on_slider(self,index,value):
        if self._updating_sliders:
            return
        if self.live.get() and self.gate.recovery_id is not None:
            self.set_sliders(self.gate.current)
            return
        value = float(value)
        self.slider_labels[index].configure(text=f'{value:.0f}%')
        self._manual_preview = True
        live_output = self.live.get() and self.gate.armed
        if not live_output or self.gate.owner != '手动调节':
            self._hold_for_manual_input()
        if live_output:
            # Keep untouched axes at their accepted targets, even if the
            # editor loaded a different pose. The gate streams the latest
            # sample at its normal rate while the pointer is still down.
            pose = self.gate.target.copy()
            pose[index] = value
            self.gate.set_target(pose, '手动调节')
            self.set_sliders(pose)
            self.gate.tick(time.monotonic())

    def change_manual_mode(self):
        # Merely selecting live never sends an edited preview. Leaving live
        # cancels its pending trajectory, including any bridge-side queue.
        if self.live.get() == self._active_live:
            return
        self._active_live = self.live.get()
        self._hold_for_manual_input()
        self.refresh_manual_controls()
        if self.live.get() and self.gate.connected and self.gate.actual is not None:
            self.set_sliders(self.gate.current if self.gate.armed else self.gate.actual)
            self._manual_preview=False
        self.log(self.manual_hint.cget('text'))

    def can_command(self):
        if self.gate.recovery_id is not None:
            self.log('正在读取保持位置，请在对齐后操作。')
            return False
        if not self.gate.simulation and not self.gate.armed:
            self.log('已连接但尚未启用电机；可编辑滑块，启用后再应用姿态。')
            return False
        return True

    def clear_source(self,finish_record=True,*,cancel_target=False,keep_preview=False):
        playing_hardware=self.player.running and not self._previewing_gesture
        active=playing_hardware or self.following or self.recording or (cancel_target and self.gate.owner!='保持')
        vision_active=self.following or self.follow_pending
        self._follow_deadline=None
        self._record_on_follow=False
        if self.player.running and self._previewing_gesture:
            self.play_label.configure(text='模型预览已停止')
        self.player.stop();self.following=False;self.was_playing=False;self.gate.stop()
        self._previewing_gesture=False
        if not keep_preview:
            self._prepared_gesture = None
        self._vision_waiting=False;self._vision_resume=None
        if active and self.gate.connected:self.transport.stop()
        self.refresh_manual_controls()
        self.follow_button.configure(text='开始模仿')
        if vision_active:
            self.vision_status.configure(text='已停止模仿' + (' · 仅预览' if self.worker else ''))
            if not self.recording and self.pending_record is None:
                self.record_button.configure(text='●  开始录制')
        if finish_record and self.recording: self.finish_record()

    def apply_current(self):
        if not self.gate.armed or self.live.get() or not self.can_command():
            return
        if self._prepared_gesture:
            self.play(self._prepared_gesture)
        else:
            self.apply_sliders()

    def apply_sliders(self):
        if not self.can_command(): return
        pose=self.slider_pose()
        if self._prepared_gesture or self.player.running or self.following or self.follow_pending or self.recording:self.clear_source()
        self.gate.set_target(pose,'手动调节')

    def play(self,gestures):
        if not self.can_command(): return
        self.clear_source(cancel_target=True, keep_preview=gestures is self._prepared_gesture)
        self._manual_preview=False
        self.player.start(gestures,self.gate.current,time.monotonic(),speed=float(self.speed.get()))
        self.was_playing=True
        self.progress['value']=0
        self.refresh_manual_controls()
        self.log(f'从头执行「{self.player.label}」，结束后保持最后姿态。')

    def play_selected(self):
        gesture = self.selected()
        if gesture and self.gate.armed: self.play(gesture)

    def preview_selected(self):
        gesture = self.selected()
        if gesture:
            self.preview_gesture(gesture)

    def play_all(self):
        self.play(self.library.gestures())

    def stop(self):
        self.clear_source();self.gate.stop()
        if self.gate.connected: self.transport.stop()
        if getattr(self,'live',None) is not None and self.live.get():
            self.set_sliders(self.gate.current);self._manual_preview=False
        self.play_label.configure(text='已停止 · 保持最后发出的目标')
        self.log('已取消动作与模仿，保持最后目标；未发送复位命令。')

    def reset(self):
        if self.can_command():
            self.clear_source();self.gate.set_target([0]*6,'复位张开');self.set_sliders([0]*6)
            self.log('执行复位张开。')

    def save_snapshot(self):
        pose=self.slider_pose()
        name=simpledialog.askstring('保存新手势','手势名称：',parent=self.root)
        if name and name.strip():
            g=Gesture('user_'+str(time.time_ns()),name.strip(),'自定义手势','从六轴滑块保存的姿态',[Frame(pose,1.5)])
            self.library.save(g);self.refresh_library();self.log(f'已保存：{name.strip()}')

    def load_editor(self):
        g=self.selected()
        if not g: return
        self.edit_id=g.id;self.edit_name.set(g.name);self.edit_frames=[Frame(list(f.pose),f.duration) for f in g.frames]
        self.render_timeline();self.show_page('手势编辑')

    def new_editor(self):
        self.edit_id=None;self.edit_frames=[];self.edit_name.set('我的新手势');self.render_timeline()

    def render_timeline(self,selection=None):
        self.timeline.set_frames(self.edit_frames,selection)

    def frame_select(self,event=None):
        rows=self.timeline.selection()
        if rows:
            self.clear_source(cancel_target=True)
            self._manual_preview=True
            f=self.edit_frames[int(rows[0])];self.set_sliders(f.pose);self.edit_duration.set(f.duration)

    def add_frame(self):
        self.edit_frames.append(Frame(self.slider_pose(),float(self.edit_duration.get())));self.render_timeline(len(self.edit_frames)-1)

    def replace_frame(self):
        rows=self.timeline.selection()
        if rows:
            i=int(rows[0]);self.edit_frames[i]=Frame(self.slider_pose(),float(self.edit_duration.get()));self.render_timeline(i)

    def remove_frame(self):
        rows=self.timeline.selection()
        if rows:
            i=int(rows[0]);self.edit_frames.pop(i);self.render_timeline(min(i,len(self.edit_frames)-1))

    def move_frame(self,delta):
        rows=self.timeline.selection()
        if rows:
            i=int(rows[0]);j=i+delta
            if 0<=j<len(self.edit_frames):self.edit_frames[i],self.edit_frames[j]=self.edit_frames[j],self.edit_frames[i];self.render_timeline(j)

    def draft(self,overwrite=False):
        name=self.edit_name.get().strip()
        if not name:raise ValueError('请输入动作名称')
        frames=self.edit_frames or [Frame(self.slider_pose(),float(self.edit_duration.get()))]
        return Gesture(self.edit_id if overwrite and self.edit_id else 'user_'+str(time.time_ns()),name,'自定义动作' if len(frames)>1 else '自定义手势','在动作编辑器中创建',frames)

    def save_editor(self,overwrite):
        g=self.draft(overwrite);self.library.save(g);self.edit_id=g.id;self.refresh_library();self.log(f'已保存动作：{g.name}')

    def preview_editor(self):
        self.preview_gesture(self.draft())

    def preview_gesture(self,gesture):
        start_pose=self.slider_pose()
        if self.live.get():
            self.live.set(False)
            self.change_manual_mode()
        else:
            self.clear_source(cancel_target=True)
        self.player.start(gesture,start_pose,time.monotonic(),speed=float(self.speed.get()))
        self._previewing_gesture=True
        self._prepared_gesture=gesture
        self._preview_selection=self.gesture_tree.selection()
        self._manual_preview=True
        self.was_playing=True
        self.show_page('舞台演示')
        self.refresh_manual_controls()
        self.progress['value']=0
        self.play_label.configure(text=f'模型预览 · {gesture.name}')
        self.log(f'正在模型上预览「{gesture.name}」。')

    def delete_gesture(self):
        if self.edit_id:
            self.library.delete(self.edit_id);self.new_editor();self.refresh_library();self.log('已删除所编辑的自定义动作。')

    def _build_arm_button(self, parent):
        self.armed = tk.BooleanVar(value=False)
        power_icon = tk.BitmapImage(master=parent, data=POWER_ICON)
        self.arm_check = tk.Checkbutton(
            parent, variable=self.armed, command=self.toggle_arm, indicatoron=False,
            image=power_icon, compound='left', width=144, height=32, padx=7, pady=5,
            bd=1, relief='flat', offrelief='flat',
            font=('Microsoft YaHei UI', 10, 'bold'), takefocus=True,
            highlightthickness=2, highlightcolor=BLUE, highlightbackground=PANEL,
        )
        self.arm_check.power_icon = power_icon

        def activate(event):
            event.widget.invoke()
            return 'break'

        self.arm_check.bind('<Return>', activate)
        self.arm_check.bind('<KP_Enter>', activate)
        self.refresh_arm_button()
        return self.arm_check

    def refresh_arm_button(self):
        aligning = self.gate.recovery_id is not None
        self.armed.set(self.gate.armed)
        if not self.gate.connected:
            text, bg, fg = '电机离线', EDGE, MUTED
        elif aligning:
            text = '对齐中 · 关闭电机' if self.gate.armed else '位置对齐中…'
            bg, fg = '#ffedc2', '#644009'
        elif self.arm_pending:
            text, bg, fg = '读取位置中…', '#ffedc2', '#644009'
        elif self.gate.armed:
            text, bg, fg = '已启用 · 关闭电机', '#15634e', '#ffffff'
        elif getattr(getattr(self, 'force_panel', None), 'calibrating', False):
            text, bg, fg = '指尖校准中…', '#ffedc2', '#644009'
        else:
            text, bg, fg = '启用电机', ACCENT, '#ffffff'
        enabled = self.gate.connected and not self.arm_pending and (not aligning or self.gate.armed)
        if not self.gate.armed and getattr(getattr(self, 'force_panel', None), 'calibrating', False):
            enabled = False
        self.arm_check.power_icon.configure(foreground=fg)
        self.arm_check.configure(
            text=text, state='normal' if enabled else 'disabled',
            bg=bg, fg=fg, selectcolor=bg, disabledforeground=fg,
            activebackground=bg, activeforeground=fg, cursor='hand2' if enabled else 'arrow',
        )

    def connect(self):
        self.disconnect(silent=True);self.gate.simulation=False
        self.arm_check.configure(text='正在连接…')
        self.mode_text.configure(text='●  正在连接',fg=BLUE);self.connect_btn.configure(state='disabled')
        try:
            self._save_settings();self.transport.connect(self.host.get().strip(),self.user.get().strip())
        except (ValueError,OSError) as exc:
            self.disconnect(silent=True);self.log(f'连接未启动：{exc}');return
        self.log('正在直连机器人并进行只读位置检查…')

    def disconnect(self,silent=False):
        self.vision_rates = VisionRates()
        self.clear_source(keep_preview=silent and self.gate.simulation);self.gate.disconnect();self.gate.simulation=True
        self.armed.set(False);self.arm_pending=False;self.transport.close()
        self.mode_text.configure(text='●  离线预览',fg=ACCENT);self.connect_btn.configure(state='normal')
        self.refresh_arm_button()
        self.actual_text.configure(text='实际位置：未连接\n单位：%，并非力或扭矩')
        self.refresh_manual_controls()
        if not silent:self.log('已断开，返回离线预览；未发送张手命令。')

    def toggle_arm(self):
        enabled = self.armed.get()
        self.armed.set(False)
        if self.arm_pending or not self.gate.connected:
            return
        if enabled:
            if self.gate.recovery_id is not None or getattr(getattr(self, 'force_panel', None), 'calibrating', False):
                return
            self.clear_source(keep_preview=True)
            self.arm_pending = True
            self.refresh_arm_button()
            self.transport.read_positions()
            self.log('正在读取当前位置，随后启用电机。')
            return
        self.gate.arm(False)
        self.transport.stop()
        self.update_mode()
        self.clear_source()
        self.log('实机电机输出已关闭。')

    def update_mode(self):
        self.refresh_arm_button()
        text='●  实机已启用' if self.gate.armed else ('●  实机已连接 · 输出关闭' if self.gate.connected else '●  离线预览')
        if self.gate.connected and self.gate.recovery_id is not None:
            text = '●  实机已连接 · 位置对齐中'
        self.mode_text.configure(text=text,fg='#9b481e' if self.gate.armed else ACCENT)
        self.refresh_manual_controls()

    def read_positions(self):
        if self.gate.connected:self.transport.read_positions()
        else:self.log('请先连接机器人。')

    def handle_transport(self,event):
        kind=event.get('type')
        if kind in ('ready','positions'):
            pose=event.get('positions')
            recovery_id=event.get('recovery_id')
            if recovery_id is not None:
                if (not self.gate.connected or self.gate.recovery_id != recovery_id or pose is None
                        or not self.transport.finish_recovery(recovery_id)):
                    return
                self.gate.align_to_readback(pose)
                if self.live.get():
                    self.set_sliders(pose)
                    self._manual_preview=False
                if self.following:
                    self._vision_frame_after=time.monotonic()
                if self.arm_pending:
                    self.transport.read_positions()
                if self.gate.armed:
                    self.log('保持位置已对齐，电机仍已启用，可以继续控制。')
            if kind=='ready':
                self.gate.connected=True;self.gate.simulation=False
                self.connect_btn.configure(state='normal')
            if pose is not None:
                self.gate.synchronize(pose)
                self.actual_text.configure(text='最近读取（非实时）\n'+'  '.join(f'{x:.1f}' for x in pose)+'\n顺序：横向 / 弯曲 / 食 / 中 / 无 / 小')
                # Readback anchors the output gate, but must not discard a
                # pose the user deliberately prepared in the preview.
                if not self.gate.armed and (not getattr(self,'_manual_preview',False) or (getattr(self,'live',None) is not None and self.live.get())):
                    self.set_sliders(pose);self._manual_preview=False
            if self.arm_pending and pose is not None and recovery_id is None and self.gate.recovery_id is None:
                self.arm_pending=False;self.gate.arm(True);self.armed.set(True)
                self.log('电机输出已启用，当前位置保持不动；等待你的控制命令。')
            self.update_mode()
            if kind=='ready':
                mode='位置＋时间 · 50 Hz 连续输出' if event.get('control_mode')=='position_time' else '位置＋速度控制'
                self.log(f'右手只读检查通过；{mode}。尚未启用电机输出。')
        elif kind=='timing':
            self.vision_rates.output(event,time.monotonic())
            self.output_rate.configure(text=f'实测命令输出：{event["hz"]:.1f} Hz  ·  最近最大间隔 {event["max_gap_ms"]:.1f} ms')
        elif kind=='motion_stopped':
            self.hold_interrupted_motion(event)
        elif kind in ('error','disconnected'):
            self.vision_rates = VisionRates()
            self.clear_source();self.gate.disconnect();self.armed.set(False);self.arm_pending=False
            self.connect_btn.configure(state='normal');self.refresh_arm_button()
            self.mode_text.configure(text='●  连接异常 · 输出关闭',fg='#9b342d')
            self.refresh_manual_controls()
            self.log(str(event.get('message',kind)))
        elif kind=='status':self.log(event.get('message',''))

    def hold_interrupted_motion(self, event):
        if not self.gate.connected:
            return
        recovery_id = event.get('recovery_id')
        if recovery_id is not None:
            if self.transport.recovery_id != recovery_id or self.gate.recovery_id == recovery_id:
                return
        elif not self.gate.armed or self.gate.recovery_id is not None:
            return
        self.gate.hold_for_readback(recovery_id, event.get('applied'))
        if self.follow_pending:
            self.clear_source()
        if self.player.running and not self._previewing_gesture:
            self.player.stop()
            self.was_playing=False
            self.play_label.configure(text='动作已暂停，可重新执行')
        if self.following:
            self._vision_waiting=True
            self._vision_resume=None
            self._vision_frame_after=time.monotonic()
            self.follow_button.configure(text='停止模仿（等待新画面）')
        if self.live.get() and self.gate.armed:
            self.set_sliders(self.gate.current)
            self._manual_preview=False
        self.update_mode()
        if self.gate.armed:
            self.log('控制输入短暂中断，保持当前姿态，正在对齐位置。' if recovery_id is not None
                     else '控制输入短暂中断，电机仍已启用，等待新的控制输入。')

    def camera_choices_changed(self, message):
        self.cam_button.configure(state='normal' if self.camera_picker.selected else 'disabled')
        if message:
            self.vision_status.configure(text=message)

    def toggle_camera(self, *, for_follow=False):
        if self._camera_stopping:
            return
        if self.worker is not None:
            self.stop_camera()
            return

        device = self.camera_picker.selected
        if device is None:
            return
        from vision import Mapper, CameraWorker
        if self.mapper is None:
            profile = DATA/'calibration.json'
            try:
                self.mapper = Mapper(path=profile)
            except (OSError, ValueError, TypeError, AttributeError):
                self.mapper = Mapper()
                self.mapper.path = profile
                self.log('个人标定无法读取，本次使用默认参数。原文件保留至下次手动标定。')
        self.mapper.reset_filter()
        self.refresh_calibration()
        self.vision_events = LatestVisionEvents()
        self.vision_rates = VisionRates()
        self.latest_vision = 0
        self._vision_frame_after = time.monotonic()
        self.latest_raw = None
        self.raw_history.clear()
        worker = CameraWorker(events=self.vision_events, mapper=self.mapper, camera_device=device)
        worker.start()
        self.worker = worker
        self._follow_opened_camera = for_follow
        self.camera_picker.remember_selection()
        self.camera_picker.set_locked(True)
        self.cam_button.configure(text='关闭摄像头')
        self.vision_status.configure(text=f'正在开启 {device.name}…')
        self._save_settings()

    def stop_camera(self, error=None):
        self.clear_source()
        self._release_camera(error)

    def _release_camera(self, error=None):
        worker = self.worker
        self._camera_stopping = True
        self._follow_opened_camera = False
        self.vision_rates = VisionRates()
        self.camera_image = None
        self.latest_vision = 0
        self.latest_raw = None
        self.raw_history.clear()
        self.cam_button.configure(text='正在关闭', state='disabled')
        self.camera_label.configure(image='', text='摄像头已关闭')
        self.vision_status.configure(text=error or '正在释放摄像头')
        if error:
            self.log(error)
        else:
            threading.Thread(target=worker.stop, daemon=True).start()
        self.finish_camera_stop(worker, error)

    def finish_camera_stop(self, worker, error=None):
        if self.closing or self.worker is not worker:
            return
        if worker.running:
            self._camera_stop_job = self.root.after(100, lambda: self.finish_camera_stop(worker, error))
            return
        self._camera_stop_job = None
        self.worker = None
        self._camera_stopping = False
        self.camera_picker.set_locked(False)
        self.cam_button.configure(text='开启摄像头')
        self.camera_choices_changed(error or '摄像头已关闭')
        if error:
            self.camera_picker.refresh(keep_status=True)

    @property
    def follow_pending(self):
        return getattr(self, '_follow_deadline', None) is not None

    def leave_vision(self, name):
        if name == '视觉手套':
            return
        if self.follow_pending or self.following:
            self.clear_source()
            self.log('离开视觉示教，已取消模仿并保持目标。')
        # Only release a camera automatically opened by the one-click action.
        # A separate preview and any newer manual target belong to the user.
        if self.worker and self._follow_opened_camera:
            self._release_camera()

    def toggle_follow(self):
        if self.following or self.follow_pending:
            self.clear_source()
            self.log('已取消模仿并保持目标。')
            return
        if self.closing or self.active_page != '视觉手套' or not self.can_command():
            return
        if self._camera_stopping:
            self.log('正在释放摄像头，关闭后可重新开始。')
            return
        self.clear_source(cancel_target=True)
        self._follow_simulation = self.gate.simulation
        self._vision_frame_after = time.monotonic()
        self._follow_deadline = self._vision_frame_after + 15.
        self.follow_button.configure(text='取消等待')
        self.vision_status.configure(text='等待右手完整入镜 · 15 秒内未识别会取消模仿')
        self.log('等待一只右手稳定入镜，15 秒内未识别会取消模仿。')
        self._check_follow_request()

    def _check_follow_request(self):
        """Wait for discovery on the UI loop. Never schedule a delayed activation."""
        if not self.follow_pending:
            return
        if time.monotonic() >= self._follow_deadline:
            reason = '等待右手超时，已取消模仿。请检查画面后重新开始。'
        elif (self.closing or self.active_page != '视觉手套' or self._camera_stopping
              or self.gate.recovery_id is not None or self._follow_simulation != self.gate.simulation
              or (not self.gate.simulation and not (self.gate.connected and self.gate.armed))):
            reason = '控制状态变化，已取消模仿。'
        elif self.worker is not None:
            if self.worker.running:
                return
            reason = '摄像头已停止，已取消模仿。'
        elif self.camera_picker.loading:
            return
        elif self.camera_picker.selected is None:
            reason = '未找到摄像头，已取消模仿。请连接摄像头并刷新列表。'
        else:
            try:
                self.toggle_camera(for_follow=True)
                return
            except Exception as exc:
                reason = f'摄像头启动失败，已取消模仿。{exc}'
        self.clear_source()
        self.vision_status.configure(text=reason)
        self.log(reason)

    def _start_on_right_hand(self, event):
        self._check_follow_request()
        if (not self.follow_pending or event['timestamp'] < self._vision_frame_after
                or not event.get('trusted_right') or self.latest_raw is None):
            return
        self._follow_deadline = None
        self.following = True
        self.follow_button.configure(text='停止模仿')
        mode = '离线模仿' if self.gate.simulation else '实机模仿'
        self.log(f'{mode}已开始。短暂丢手保持姿态，3 秒内恢复可平滑续接。')
        if self._record_on_follow:
            self._record_on_follow = False
            self.toggle_record()

    def refresh_calibration(self):
        if not hasattr(self,'calibration_buttons'):return
        samples=self.mapper.samples
        for key,btn in self.calibration_buttons.items():
            btn.configure(bg='#e3f5ec' if key in samples else EDGE,fg='#15634e' if key in samples else FG)
        if self.mapper.calibrated:
            tip='点击①会停止模仿并重新标定。'
        elif 'open' not in samples:
            tip='如需标定，请伸直五指后点①。标定会停止模仿。'
        elif 'fist' not in samples:
            tip='请弯曲拇指和其余四指，再点②。'
        else:
            tip='请将拇指伸直并向掌心横收，再点③。'
        mode = '个人参数' if self.mapper.calibrated else ('个人与默认参数' if samples else '默认参数')
        self.calibration_hint.configure(text=f'{mode}  ·  可选标定 {len(samples)}/3  ·  {tip}')

    def calibrate(self,name):
        if self.follow_pending:
            self.clear_source()
        if self.mapper is None or self.latest_raw is None or time.monotonic()-self.latest_vision>.5:
            self.log('当前没有新鲜的右手识别数据，请将右手放入画面。');return
        self.clear_source();self.gate.stop()
        samples=[raw for stamp,raw in self.raw_history if time.monotonic()-stamp<.35]
        self.mapper.calibrate(name,samples or self.latest_raw);self.mapper.save()
        self.raw_history.clear()
        self.latest_raw=None
        self.refresh_calibration()
        self.log({'open':'张开基准已保存','fist':'弯曲终点已保存','thumb_in':'拇指横收终点已保存'}[name])

    def toggle_record(self):
        if self.pending_record is not None:self.finish_record();return
        if self.recording:self.finish_record();return
        if self.follow_pending and self._record_on_follow:
            self.toggle_follow()
            return
        if not 1<=len(self.record_name.get().strip())<=120:self.log('录制名称请输入 1–120 个字符。');return
        if not self.following:
            if not self.follow_pending:self.toggle_follow()
            if self.follow_pending:
                self._record_on_follow=True
                self.record_button.configure(text='取消录制与模仿')
            return
        now=time.monotonic();self.recorder.start(self.gate.current,now);self.record_started=now;self.recording=True
        self.record_button.configure(text='■  停止并保存');self.log('开始录制六轴动作参数。')

    def finish_record(self):
        if not self.recording and self.pending_record is None:return
        try:
            if self.recording:
                now=time.monotonic();self.recorder.sample(self.gate.current,now)
                self.pending_record=self.recorder.finish((self.record_name.get().strip() or '右手示教')[:120],now)
                self.recording=False
            if self.pending_record:
                self.library.save(self.pending_record)
                name=self.pending_record.name;self.pending_record=None
                self.refresh_library();self.log(f'录制已加入手势库：{name}')
            self.record_button.configure(text='●  开始录制')
        except Exception as exc:
            self.recording=False
            self.record_button.configure(text='重试保存录制')
            self.log(f'录制暂存内存，保存失败：{exc}。修复后点击重试保存。')
            try:
                if self.pending_record:(DATA/'recording_recovery.json').write_text(json.dumps(self.pending_record.to_dict(),ensure_ascii=False),encoding='utf-8')
            except OSError:pass

    def handle_vision(self,event):
        if self.worker is None or self._camera_stopping:return
        kind=event.get('type')
        if kind=='frame':
            self.vision_rates.frame(event)
            if not self.camera_label.winfo_ismapped():
                return
            try:
                from PIL import Image,ImageTk
                im=Image.fromarray(event['rgb'])
                im.thumbnail((max(320,self.camera_label.winfo_width()),max(180,self.camera_label.winfo_height())))
                self.camera_image=ImageTk.PhotoImage(im);self.camera_label.configure(image=self.camera_image,text='')
            except Exception as e:self.log(f'画面显示失败：{e}')
        elif kind=='pose':
            timestamp=event.get('timestamp')
            if (timestamp is None or not math.isfinite(timestamp) or timestamp <= self.latest_vision
                    or not 0 <= time.monotonic()-timestamp <= .18):return
            if not self.worker.running:
                return
            # A returning frame must not bypass the long-loss limit merely
            # because queue draining happens before the watchdog below.
            if self.following and timestamp-self.latest_vision>=3.0:
                self.clear_source();self.log('右手离开超过 3 秒，已结束模仿；点击开始模仿可重新进入。')
            self.latest_vision=timestamp;self.tracking=True
            self.latest_raw=event['raw'] if event.get('calibration_valid',True) else None
            if self.latest_raw is not None:self.raw_history.append((timestamp,list(self.latest_raw)))
            if self.follow_pending:
                self._start_on_right_hand(event)
                if not self.following:
                    if self.follow_pending:
                        self.vision_status.configure(text='等待清晰右手 · 请让整只右手和拇指入镜')
                    return
            state = ('离线模仿' if self.gate.simulation else '实机模仿') if self.following else '仅预览'
            self.vision_status.configure(text='右手连续追踪  ·  '+state+
                                         ('' if self.latest_raw is not None else ' · 拇指横向暂时保持'))
            if self.following:
                if self.gate.recovery_id is not None or timestamp < getattr(self,'_vision_frame_after',0.0):
                    return
                if getattr(self,'_vision_waiting',False):
                    self._vision_waiting=False
                    self._vision_resume=(timestamp,self.gate.current[:])
                    self.follow_button.configure(text='停止模仿');self.log('右手已重新识别，正在平滑续接。')
                pose=list(event['pose'])
                resume=getattr(self,'_vision_resume',None)
                if resume is not None:
                    u=min(1.0,max(0.0,(timestamp-resume[0])/.35))
                    blend=u*u*(3-2*u)
                    pose=[a+(b-a)*blend for a,b in zip(resume[1],pose)]
                    if u>=1:self._vision_resume=None
                self.gate.set_target(pose,'视觉模仿');self.set_sliders(pose)
        elif kind=='status':
            self.vision_status.configure(text=event.get('message',''))
        elif kind=='error':
            self.stop_camera(event.get('message') or '摄像头错误')

    def tick(self):
        if self.closing:return
        try:
            for _ in range(80):
                try:self.handle_transport(self.events.get_nowait())
                except queue.Empty:break
            latest_frame=None
            for _ in range(12):
                try:event=self.vision_events.get_nowait()
                except queue.Empty:break
                if event.get('type')=='frame':latest_frame=event
                else:self.handle_vision(event)
            self._check_follow_request()
            now=time.monotonic()
            if self.following and now-self.latest_vision>=3.0:
                self.clear_source()
                self.log('右手离开超过 3 秒，已结束模仿。点击“开始模仿”可重新进入。')
            elif self.following and now-self.latest_vision>.18 and not getattr(self,'_vision_waiting',False):
                self.gate.stop()
                if self.gate.connected:self.transport.stop()
                self._vision_waiting=True;self._vision_resume=None
                self.follow_button.configure(text='停止模仿（等待右手）')
                self.vision_status.configure(text='短暂丢手 · 保持姿态，等待右手回到画面')
            if self.gate.armed:self.transport.touch()
            pose=self.player.tick(now)
            preview_only=self._previewing_gesture
            if pose is not None:
                if not preview_only:self.gate.set_target(pose,'动作播放')
                # The last sample must reach the editor even when it lands
                # between two lower-frequency preview redraws.
                if not self.player.running:self.set_sliders(pose)
            if self.player.running:
                title='模型预览 · '+self.player.label if preview_only else self.player.label
                self.play_label.configure(text=title);self.progress['value']=self.player.progress
            elif self.was_playing:
                self.was_playing=False;self.progress['value']=1
                self._previewing_gesture=False
                self.refresh_manual_controls()
                self.play_label.configure(text='预览结束 · '+self.player.label if preview_only else '演示结束 · 保持最后姿态')
            changed=self.gate.tick(now)
            # Dispatch the latest command before doing any PIL/Tk video work.
            if latest_frame is not None:self.handle_vision(latest_frame)
            if self.active_page=='视觉手套' and now>=self._next_rates:
                text,stale=self.vision_rates.describe(time.monotonic(), self.gate.armed)
                self.vision_rate.configure(text=text,fg='#9b481e' if stale else BLUE)
                self._next_rates=now+.25
            if self.recording:
                self.recorder.sample(self.gate.current,now)
                elapsed=now-self.record_started;self.record_button.configure(text=f'■  保存  {elapsed:.1f}s')
                if elapsed>=120:self.finish_record()
            if now+.001>=getattr(self,'_next_draw',0.0):
                if pose is not None:self.set_sliders(pose)
                if self.hand_view.winfo_ismapped():
                    editing = self.active_page == '手势编辑'
                    preview=self.slider_pose() if editing or (getattr(self,'_manual_preview',False) and not self.following) else self.gate.current
                    self.hand_view.draw(preview)
                self._last_draw=now
                self._next_draw=getattr(self,'_next_draw',now)+.02
                if self._next_draw<=now:self._next_draw=now+.02
        except Exception as exc:
            self.clear_source();self.gate.stop();self.log(f'操作已停止：{type(exc).__name__}: {exc}')
            self._write_error(exc)
        # Absolute deadlines avoid adding rendering/queue work to every period.
        end=time.monotonic()
        self._next_tick=getattr(self,'_next_tick',end)+.01
        if self._next_tick<=end:self._next_tick=end+.01
        self._tick_after=self.root.after(max(1,math.ceil((self._next_tick-end)*1000)),self.tick)

    def _write_error(self,exc):
        with (DATA/'errors.log').open('a',encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S')+'\n'+''.join(traceback.format_exception(type(exc),exc,exc.__traceback__))+'\n')

    def callback_error(self,typ,value,tb):
        self._write_error(value);self.log(str(value));messagebox.showerror('操作未完成',str(value),parent=self.root)

    def close(self):
        if self.closing:return
        if getattr(self,'_tick_after',None):
            try:self.root.after_cancel(self._tick_after)
            except tk.TclError:pass
        self.clear_source();self.gate.stop();self.gate.disconnect();self.transport.close()
        self.closing=True
        if getattr(self, '_camera_stop_job', None) is not None:
            self.root.after_cancel(self._camera_stop_job)
        if self.worker:threading.Thread(target=self.worker.stop,daemon=True).start()
        try:self._save_settings()
        except OSError:pass
        self.root.destroy()


from hand_view import HandView
import ui_shell
ui_shell.install(__import__(__name__))

def main():
    high_resolution_timer=False
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:pass
    try:
        high_resolution_timer=ctypes.windll.winmm.timeBeginPeriod(1)==0
    except Exception:pass
    root=tk.Tk()
    try:
        App(root);root.mainloop()
    except Exception as exc:
        DATA.mkdir(exist_ok=True)
        (DATA/'startup_error.log').write_text(traceback.format_exc(),encoding='utf-8')
        messagebox.showerror('灵巧手工作台启动失败',f'{exc}\n详情：{DATA / "startup_error.log"}')
        raise
    finally:
        if high_resolution_timer:ctypes.windll.winmm.timeEndPeriod(1)


if __name__=='__main__':main()
