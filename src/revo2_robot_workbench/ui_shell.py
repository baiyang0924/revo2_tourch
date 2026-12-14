"""Windows workbench shell: operation hierarchy and clear state/target separation.

The controller, its safety gate and device protocol remain in app.py. This module
only creates native Tk widgets and binds the existing application actions.
"""
import tkinter as tk
from tkinter import ttk
import time
from force_panel import ForcePanel

def install(m):
    # The voice console's paper / ink / indigo vocabulary translated into
    # native Tk controls. Hardware safety and state labels remain explicit.
    m.BG='#fbfaf7';m.PANEL='#ffffff';m.CARD='#f6f5f0';m.EDGE='#eae7df'
    m.FG='#1e1e2a';m.MUTED='#55596b';m.ACCENT='#4053d6';m.BLUE='#4053d6'
    BG,PANEL,CARD,FG,MUTED,ACCENT,EDGE=m.BG,m.PANEL,m.CARD,m.FG,m.MUTED,m.ACCENT,m.EDGE
    nav='#f6f5f0';nav_text='#363644';muted_nav='#626579'
    def L(parent,text='',size=10,color=None,bold=False,**kw):
        return m.label(parent,text,size,FG if color is None else color,bold,**kw)
    B=m.button;App=m.App

    def build(self):
        self.root.configure(bg=BG)
        # A permanent navigation rail, followed by one adaptable workspace.
        shell=tk.Frame(self.root,bg=BG);shell.pack(fill='both',expand=True)
        rail=tk.Frame(shell,bg=nav,width=176,highlightbackground=EDGE,highlightthickness=1);rail.pack(side='left',fill='y');rail.pack_propagate(False)
        identity=tk.Frame(rail,bg=nav);identity.pack(fill='x',padx=18,pady=(24,26))
        from PIL import Image, ImageTk
        with Image.open(m.HERE/'hand_studio.png') as artwork:
            self.brand_icon=ImageTk.PhotoImage(artwork.resize((36,36),Image.Resampling.LANCZOS),master=self.root)
        tk.Label(identity,image=self.brand_icon,bg=nav,bd=0).pack(side='left',padx=(0,8))
        brand=tk.Frame(identity,bg=nav);brand.pack(side='left')
        L(brand,'灵巧手工作台',12,FG,True).pack(anchor='w')
        L(brand,'HAND STUDIO',8,muted_nav).pack(anchor='w',pady=(2,0))
        L(rail,'工作空间',9,muted_nav,True).pack(anchor='w',padx=18,pady=(0,7))
        for name,title in [('舞台演示','◈  动作工作台'),('手势编辑','▤  手势编辑'),('视觉手套','◎  视觉示教'),('握力与触觉','◉  握力与触觉'),('连接与说明','▣  设备与日志')]:
            b=tk.Button(rail,text=title,command=lambda n=name:self.show_page(n),anchor='w',bg=nav,fg=nav_text,activebackground='#ffffff',activeforeground=ACCENT,relief='flat',bd=0,padx=12,pady=9,cursor='hand2',font=('Microsoft YaHei UI',10),highlightthickness=1,highlightcolor=ACCENT)
            b.pack(fill='x',padx=9,pady=2);self.nav_buttons[name]=b
        foot=tk.Frame(rail,bg=nav);foot.pack(side='bottom',fill='x',padx=18,pady=22)
        L(foot,'ESC  停止发送',10,FG,True).pack(anchor='w')
        L(foot,'停止后保持最后目标\n不等同于硬件急停',9,muted_nav,justify='left').pack(anchor='w',pady=(7,0))

        main=tk.Frame(shell,bg=BG);main.pack(side='left',fill='both',expand=True)
        header=tk.Frame(main,bg=PANEL,highlightbackground=EDGE,highlightthickness=1);header.pack(fill='x')
        top=tk.Frame(header,bg=PANEL);top.pack(fill='x',padx=20,pady=(13,3))
        L(top,'控制与示教',13,FG,True).pack(side='left')
        L(top,f'REVO 2 右手   /   {m.VERSION}',9,MUTED).pack(side='left',padx=12)
        self.mode_text=L(top,'●  离线预览',11,ACCENT,True);self.mode_text.pack(side='right')
        L(top,'设备状态',10,MUTED).pack(side='right',padx=(0,10))
        bar=tk.Frame(header,bg=PANEL);bar.pack(fill='x',padx=20,pady=(2,12))
        self.host=tk.StringVar(value=self.settings.get('host','192.0.2.1'))
        self.user=tk.StringVar(value=self.settings.get('user','bxi'))
        L(bar,'机器人 IP',10,MUTED).pack(side='left',padx=(0,6))
        ttk.Entry(bar,textvariable=self.host,width=16).pack(side='left',padx=(0,6))
        self.connect_btn=B(bar,'连接并读取',self.connect);self.connect_btn.pack(side='left',padx=(0,5))
        B(bar,'断开',self.disconnect).pack(side='left')
        self._build_arm_button(bar).pack(side='left',padx=8)
        B(bar,'停止 / 保持',self.stop,'stop').pack(side='right',padx=(6,0))
        B(bar,'复位张开',self.reset).pack(side='right')
        footer=tk.Frame(main,bg=BG);footer.pack(side='bottom',fill='x',padx=20,pady=(5,9))
        self.status=L(footer,'准备就绪',9,MUTED,anchor='w');self.status.pack(side='left',fill='x',expand=True)
        self.source_text=L(footer,'控制来源：保持',9,MUTED);self.source_text.pack(side='right',padx=(10,18))
        L(footer,'停止发送不切断电源',9,MUTED).pack(side='right')
        body=tk.Frame(main,bg=BG);body.pack(fill='both',expand=True,padx=20,pady=(18,0))
        # Pack inspector first so controls stay accessible as width changes.
        self.controls=tk.Frame(body,bg=PANEL,width=265);self.controls.pack(side='right',fill='y',padx=(12,0));self.controls.pack_propagate(False)
        self._build_controls()
        self.content=tk.Frame(body,bg=BG);self.content.pack(side='left',fill='both',expand=True)
        for name in self.nav_buttons:self.pages[name]=tk.Frame(self.content,bg=BG)
        self._build_stage(self.pages['舞台演示']);self._build_editor(self.pages['手势编辑'])
        self._build_vision(self.pages['视觉手套']);self._build_connection(self.pages['连接与说明'])
        self.force_panel=ForcePanel(self,self.pages['握力与触觉'],rail,m)

    def show_page(self,name):
        self.leave_vision(name)
        for n,p in self.pages.items():
            p.pack_forget()
            self.nav_buttons[n].configure(bg='#ffffff' if n==name else nav,fg=ACCENT if n==name else nav_text)
        self.active_page = name
        self.pages[name].pack(fill='both',expand=True)
        if name=='视觉手套':self.camera_picker.refresh()
        self.hand_view.pack_forget()
        if name in ('舞台演示', '手势编辑'):
            host = self.editor_preview_host if name == '手势编辑' else self.stage_preview_host
            self.hand_view.pack(in_=host, fill='both', expand=True)
            if name == '手势编辑':
                self.hand_view.draw(self.slider_pose())

    def controls(self):
        top=tk.Frame(self.controls,bg=PANEL);top.pack(fill='x',padx=14,pady=(13,4))
        L(top,'六轴目标',14,FG,True).pack(anchor='w')
        L(top,'仅控制目标  /  0–100%',9,MUTED).pack(anchor='w',pady=(3,0))
        self._build_manual_modes()
        sep=tk.Frame(self.controls,bg=EDGE,height=1);sep.pack(fill='x',padx=14,pady=(4,4))
        self.slider_vars=[];self.slider_labels=[]
        for i,name in enumerate(m.AXES):
            row=tk.Frame(self.controls,bg=PANEL);row.pack(fill='x',padx=14,pady=(3,0))
            L(row,name,10,FG).pack(side='left');value=L(row,'0%',10,ACCENT,True);value.pack(side='right');self.slider_labels.append(value)
            var=tk.DoubleVar(value=0);self.slider_vars.append(var)
            ttk.Scale(self.controls,from_=0,to=100,variable=var,command=lambda v,j=i:self.on_slider(j,v)).pack(fill='x',padx=14,pady=(1,1))
        self.apply_button=B(self.controls,'应用手势',self.apply_sliders,'primary',pady=7)
        self.apply_button.pack(fill='x',padx=14,pady=(4,3))
        self.refresh_manual_controls()
        B(self.controls,'保存为新手势',self.save_snapshot,pady=7).pack(fill='x',padx=14,pady=(0,5))
        tk.Frame(self.controls,bg=EDGE,height=1).pack(fill='x',padx=14,pady=(3,6))
        L(self.controls,'设备位置 · 最近读取',11,FG,True).pack(anchor='w',padx=14)
        self.actual_text=L(self.controls,'实际位置：未连接\n单位：%，并非力或扭矩',9,MUTED,wraplength=232,justify='left')
        self.actual_text.pack(anchor='w',padx=14,pady=(4,4))

    def stage(self,page):
        heading=tk.Frame(page,bg=BG);heading.pack(fill='x',pady=(0,10))
        L(heading,'动作工作台',18,FG,True).pack(side='left')
        L(heading,'手势库 · 目标预览',10,MUTED).pack(side='left',padx=14,anchor='s',pady=3)
        area=tk.Frame(page,bg=BG);area.pack(fill='both',expand=True)
        # Place the model first in the user's reading order and the library
        # alongside it.  The viewport grows with the window; the library and
        # axis inspector retain a predictable, usable width.
        bank=tk.Frame(area,bg=PANEL,width=210,highlightbackground=EDGE,highlightthickness=1);bank.pack(side='right',fill='y',padx=(10,0));bank.pack_propagate(False)
        library_heading=tk.Frame(bank,bg=PANEL);library_heading.pack(fill='x',padx=12,pady=(10,4))
        L(library_heading,'手势库',13,FG,True).pack(side='left')
        self.library_count=L(library_heading,'',9,MUTED);self.library_count.pack(side='right')
        self.search=tk.StringVar();self.search.trace_add('write',lambda *a:self.refresh_library())
        search_row=tk.Frame(bank,bg=PANEL);search_row.pack(fill='x',padx=12,pady=(0,7))
        B(search_row,'清空',self.clear_search,padx=6,pady=4).pack(side='right',padx=(4,0))
        self.search_entry=ttk.Entry(search_row,textvariable=self.search)
        self.search_entry.pack(side='left',fill='x',expand=True)
        self.root.bind('<Control-f>',lambda event:self.focus_search())
        self.category=tk.StringVar(value='全部');self.categories=ttk.Combobox(bank,textvariable=self.category,values=['全部'],state='readonly')
        self.categories.pack(fill='x',padx=12,pady=(0,7));self.categories.bind('<<ComboboxSelected>>',lambda e:self.refresh_library())
        self.preview_button=B(bank,'预览选中手势',self.preview_selected,'primary',pady=7)
        self.preview_button.pack(side='bottom',fill='x',padx=10,pady=(0,10))
        lf=tk.Frame(bank,bg=PANEL);lf.pack(fill='both',expand=True,padx=8,pady=(0,10))
        self.gesture_tree=ttk.Treeview(lf,show='tree',selectmode='browse');sc=ttk.Scrollbar(lf,orient='vertical',command=self.gesture_tree.yview)
        sc.pack(side='right',fill='y');self.gesture_tree.configure(yscrollcommand=sc.set);self.gesture_tree.pack(side='left',fill='both',expand=True)
        self.gesture_tree.bind('<<TreeviewSelect>>',self.select_gesture)
        viewport=tk.Frame(area,bg=PANEL,highlightbackground=EDGE,highlightthickness=1);viewport.pack(side='left',fill='both',expand=True)
        h=tk.Frame(viewport,bg=PANEL);h.pack(fill='x',padx=16,pady=(14,3))
        self.selected_title=L(h,'选择一个动作',15,FG,True);self.selected_title.pack(side='left')
        L(h,'目标预览',10,ACCENT,True).pack(side='right')
        self.selected_desc=L(viewport,'',9,MUTED,wraplength=480,justify='left');self.selected_desc.pack(anchor='w',padx=16)
        views=tk.Frame(viewport,bg=PANEL);views.pack(fill='x',padx=16,pady=(6,2))
        L(views,'查看角度',9,MUTED).pack(side='left',padx=(0,7))
        for title,yaw,pitch in [('斜视',36,18),('掌心',0,0),('侧视',88,8),('重置',36,18)]:
            B(views,title,lambda y=yaw,p=pitch:self.hand_view.set_view(y,p),padx=7,pady=4).pack(side='left',padx=(0,4))
        actions=tk.Frame(viewport,bg=CARD);actions.pack(side='bottom',fill='x',padx=12,pady=(0,12))
        B(actions,'执行选中',self.play_selected,pady=8).pack(side='left',padx=(8,5),pady=8)
        B(actions,'执行全部',self.play_all,pady=8).pack(side='left',padx=(0,5),pady=8)
        B(actions,'编辑',self.load_editor,pady=8).pack(side='left',pady=8)
        self.speed=tk.DoubleVar(value=1.0)
        ttk.Combobox(actions,textvariable=self.speed,values=[.5,.75,1.0,1.25,1.5],width=4,state='readonly').pack(side='right',padx=(3,8))
        L(actions,'速度 ×',9,MUTED).pack(side='right')
        status=tk.Frame(viewport,bg=PANEL);status.pack(side='bottom',fill='x',padx=16,pady=(0,8))
        self.play_label=L(status,'待命 · 保持当前目标',10,ACCENT);self.play_label.pack(anchor='w')
        self.progress=ttk.Progressbar(status,maximum=1);self.progress.pack(fill='x',pady=(4,0))
        self.stage_preview_host=tk.Frame(viewport,bg=PANEL)
        self.stage_preview_host.pack(fill='both',expand=True,padx=4,pady=2)
        # Both pages display the same canvas and own a single renderer.
        self.hand_view=m.HandView(self.content,height=330)

    def editor(self,page):
        L(page,'手势编辑',17,FG,True).pack(anchor='w')
        L(page,'拖动滑条查看手型，再添加或替换关键帧。',10,MUTED).pack(anchor='w',pady=(3,10))
        footer=tk.Frame(page,bg=BG);footer.pack(side='bottom',fill='x',pady=(10,0))
        for title,fn,kind in [('另存新动作',lambda:self.save_editor(False),'primary'),('保存修改',lambda:self.save_editor(True),'normal'),('预演草稿',self.preview_editor,'normal'),('新建',self.new_editor,'normal'),('删除自定义动作',self.delete_gesture,'normal')]:
            B(footer,title,fn,kind,padx=8,pady=7).pack(side='left',padx=(0,5))
        card=tk.Frame(page,bg=PANEL);card.pack(fill='both',expand=True)
        row=tk.Frame(card,bg=PANEL);row.pack(fill='x',padx=14,pady=(12,8))
        L(row,'动作名称').pack(side='left',padx=(0,8));self.edit_name=tk.StringVar(value='我的新手势')
        ttk.Entry(row,textvariable=self.edit_name).pack(side='left',fill='x',expand=True)
        self.edit_duration=tk.DoubleVar(value=1.0);L(row,'过渡秒数',10,MUTED).pack(side='left',padx=8)
        ttk.Spinbox(row,from_=.1,to=30,increment=.1,textvariable=self.edit_duration,width=6).pack(side='left')
        help_text=L(card,'选帧可预览姿态。选择“手势预览”可先调整滑条，再点“应用手势”。',9,MUTED,justify='left')
        help_text.pack(side='bottom',anchor='w',padx=14,pady=(2,9))
        tools=tk.Frame(card,bg=PANEL);tools.pack(side='bottom',fill='x',padx=14,pady=(5,2))
        for title,fn in [('＋ 添加姿态',self.add_frame),('替换选中帧',self.replace_frame),('移除帧',self.remove_frame),('↑',lambda:self.move_frame(-1)),('↓',lambda:self.move_frame(1))]:
            B(tools,title,fn,padx=8,pady=7).pack(side='left',padx=(0,5))
        panes=tk.Frame(card,bg=PANEL)
        panes.pack(fill='both',expand=True,padx=14,pady=(0,4))
        panes.grid_propagate(False)
        lf=tk.Frame(panes,bg=PANEL)
        self.editor_preview_host=tk.Frame(panes,bg=PANEL)

        def arrange_panes(event):
            wide = event.width >= 800
            column = 1 if wide else 0
            if self.editor_preview_host.grid_info().get('column') == column:
                return
            # Give the joint columns the whole width on smaller displays.
            panes.columnconfigure(0,weight=3,uniform='columns')
            panes.columnconfigure(1,weight=2 if wide else 0,uniform='columns' if wide else '')
            panes.rowconfigure(0,weight=1,uniform='rows')
            panes.rowconfigure(1,weight=0 if wide else 1,uniform='' if wide else 'rows')
            lf.grid(row=0 if wide else 1,column=0,sticky='nsew')
            self.editor_preview_host.grid(row=0,column=column,sticky='nsew',
                                          padx=(8 if wide else 0,0),pady=(0,0 if wide else 6))

        panes.bind('<Configure>',arrange_panes)
        self.timeline=m.KeyframeTable(lf,height=8)
        self.timeline.bind('<<TreeviewSelect>>',self.frame_select)

    def vision(self,page):
        L(page,'视觉示教',17,FG,True).pack(anchor='w')
        L(page,'点“开始模仿”自动开启摄像头。请让一只右手完整入镜，离开本页会停止模仿。',10,MUTED).pack(anchor='w',pady=(3,10))
        note=L(page,'录制会同时开始模仿，只保存六轴目标与时间。帧龄从电脑读到图像时算起，不含网络和机械响应。',9,MUTED,justify='left');note.pack(side='bottom',anchor='w',pady=(5,0))
        record=tk.Frame(page,bg=BG);record.pack(side='bottom',fill='x',pady=(8,0))
        self.record_name=tk.StringVar(value='我的右手示教');ttk.Entry(record,textvariable=self.record_name,width=22).pack(side='left',fill='x',expand=True,padx=(0,7))
        self.record_button=B(record,'● 开始录制',self.toggle_record,'stop',pady=7);self.record_button.pack(side='left')
        card=tk.Frame(page,bg=PANEL);card.pack(fill='both',expand=True)
        row=tk.Frame(card,bg=PANEL);row.pack(fill='x',padx=14,pady=(10,5))
        L(row,'摄像头').pack(side='left')
        self.camera_picker=m.CameraPicker(row,self.settings,self.camera_choices_changed)
        self.cam_button=B(row,'开启摄像头',self.toggle_camera,pady=7,state='disabled');self.cam_button.pack(side='left',padx=(0,5))
        self.follow_button=B(row,'开始模仿',self.toggle_follow,'primary',pady=7);self.follow_button.pack(side='left')
        self.calibration_hint=L(card,'标定可选。开启后优先使用已保存的个人参数，未标定时使用默认参数。',9,MUTED,justify='left')
        self.calibration_hint.pack(side='bottom',anchor='w',padx=14,pady=(2,8))
        controls=tk.Frame(card,bg=PANEL);controls.pack(side='bottom',fill='x',padx=14,pady=3)
        self.calibration_buttons={}
        for title,key in [('① 张开基准','open'),('② 握拳 / 竖弯','fist'),('③ 拇指伸直横收','thumb_in')]:
            btn=B(controls,title,lambda n=key:self.calibrate(n),padx=8,pady=7)
            btn.pack(side='left',padx=(0,5))
            self.calibration_buttons[key]=btn
        self.vision_rate=L(card,self.vision_rates.describe(time.monotonic(),False)[0],10,ACCENT,True,
                           anchor='w',padx=10,pady=6)
        self.vision_rate.configure(bg='#eef0fd')
        self.vision_rate.pack(side='bottom',fill='x',padx=14,pady=(0,4))
        self.vision_status=L(card,'尚未开启摄像头',10,ACCENT);self.vision_status.pack(side='bottom',anchor='w',padx=14,pady=(0,3))
        self.camera_label=L(card,'摄像头未开启\n\n离线可预览模仿，实机动作需先手动启用电机。',13,MUTED,justify='center')
        self.camera_label.pack(fill='both',expand=True,padx=14,pady=3)

    # Keep a small privacy-preserving diagnostic trail in the active data
    # directory.  Never persist raw SSH stderr, usernames, IPs, key paths or
    # arbitrary remote strings.  The user sees a specific category and the
    # next step, without exposing SSH arguments, paths or user identifiers.
    original_transport=App.handle_transport
    def diagnostic_category(message):
        msg=str(message).lower()
        checks=(('host key verification failed','主机密钥校验失败','核对机器人身份与已保存的主机密钥'),
                ('remote host identification has changed','主机密钥发生变化','核对机器人身份与已保存的主机密钥'),
                ('permission denied','SSH认证失败','检查SSH账号和认证方式'),
                ('connection refused','SSH端口拒绝连接','检查机器人SSH服务和端口'),
                ('no route to host','网络不可达','检查电脑与机器人的网络连接'),
                ('network is unreachable','网络不可达','检查电脑与机器人的网络连接'),
                ('timed out','连接超时','检查机器人IP和网络'),('超时','连接超时','检查机器人IP、网络与设备状态'),
                ('another client','设备被其他会话占用','检查是否已有工作台连接'),
                ('已被占用','设备被其他会话占用','检查是否已有工作台连接'),
                ('被占用','设备被其他会话占用','检查是否已有工作台连接'),
                ('canfd','CAN FD设备或驱动异常','检查机器人端驱动与灵巧手供电'),
                ('ssh 连接/部署失败','SSH连接或适配器部署失败','检查SSH认证和机器人端环境'),
                ('ssh 会话结束','SSH会话异常结束','检查网络和机器人端环境'))
        return next(((label,advice) for token,label,advice in checks if token in msg),('连接或设备会话异常','检查网络、机器人端驱动和设备状态'))
    def handle_transport(self,event):
        kind=event.get('type')
        if kind in ('touch','touch_setting'):
            if self.gate.connected:self.force_panel.update(event)
            return
        if kind in ('connecting','ready','disconnected','error') and hasattr(self,'force_panel'):
            self.force_panel.reset('正在读取触觉型号' if kind=='ready' else '连接机器人后读取触觉数据')
        if kind in ('connecting','ready'):
            self._last_connection_diagnostic=None
        if kind=='error':
            category,advice=diagnostic_category(event.get('message',''))
            self._last_connection_diagnostic=(category,advice)
            try:
                m.DATA.mkdir(parents=True,exist_ok=True)
                with (m.DATA/'connection_errors.log').open('a',encoding='utf-8') as out:
                    out.write(time.strftime('%Y-%m-%d %H:%M:%S')+'  '+category+'\n')
            except OSError:
                pass  # A log failure must not interfere with stopping output.
            event=dict(event,message=category+'；'+advice+'。')
        elif kind=='disconnected' and getattr(self,'_last_connection_diagnostic',None):
            category,advice=self._last_connection_diagnostic
            event=dict(event,message=category+'；'+advice+'。')
        original_transport(self,event)
        if kind in ('error','disconnected') and getattr(self,'_last_connection_diagnostic',None):
            self.mode_text.configure(text='●  '+self._last_connection_diagnostic[0]+' · 输出关闭',fg='#9b342d')
    original_tick=App.tick
    def tick(self):
        if hasattr(self,'force_panel'):self.force_panel.expire()
        if not self.closing and hasattr(self,'source_text'):
            name='控制来源：'+str(self.gate.owner)
            if self.source_text.cget('text')!=name:self.source_text.configure(text=name)
        original_tick(self)
    App._build=build;App.show_page=show_page;App._build_controls=controls;App._build_stage=stage;App._build_editor=editor;App._build_vision=vision;App.tick=tick;App.handle_transport=handle_transport
