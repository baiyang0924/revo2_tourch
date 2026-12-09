"""Desktop five-finger tactile display. Motor commands belong to the robot bridge."""
import math
import time
import tkinter as tk
from tkinter import messagebox, ttk


class ForcePanel:
    fingers = ('拇指','食指','中指','无名指','小指')

    def __init__(self, app, page, rail, ui):
        self.app = app
        self.received = None
        self.limit = None
        self.calibrating = False
        self.calibration_pending = False
        self.calibration_target = None
        self.eligible = []
        self.values = [tk.StringVar(value='—') for _ in self.fingers]
        self.details = [tk.StringVar(value='等待读取') for _ in self.fingers]
        self.calibrate_buttons = []
        self.status = tk.StringVar(value='连接机器人后读取触觉数据')
        self.active = tk.StringVar(value='握力限制未启用')
        self.result = tk.StringVar()
        self.request = tk.DoubleVar(value=1)
        self.draft = tk.StringVar(value='1.0 N')
        self.page = page
        ui.label(page,'握力与触觉',17,ui.FG,True).pack(anchor='w')
        ui.label(page,'五指接触力',13,ui.FG,True).pack(anchor='w',pady=(15,2))
        tk.Label(page,textvariable=self.status,bg=ui.BG,fg=ui.MUTED,anchor='w').pack(fill='x')
        readings = tk.Frame(page,bg=ui.PANEL)
        readings.pack(fill='x',pady=8)
        readings.columnconfigure(1,weight=1)
        self.bars = []
        summary = tk.Frame(rail,bg=rail.cget('bg'))
        summary.pack(fill='x',padx=18,pady=(12,0))
        ui.label(summary,'指尖力  /  N',10,ui.FG,True).pack(anchor='w')
        for i,name in enumerate(self.fingers):
            ui.label(readings,name,10).grid(row=i,column=0,sticky='w',padx=10,pady=4)
            action = ttk.Button(readings,text='空载校准',width=9,command=lambda finger=i:self.calibrate(finger))
            action.grid(row=i,column=4,padx=(0,10))
            action.grid_remove()
            action.state(['disabled'])
            self.calibrate_buttons.append(action)
            tk.Label(readings,textvariable=self.details[i],anchor='w',bg=ui.PANEL,fg=ui.MUTED).grid(row=i,column=3,sticky='w',padx=8)
            tk.Label(readings,textvariable=self.values[i],width=7,anchor='e',bg=ui.PANEL,fg=ui.ACCENT).grid(row=i,column=2)
            bar=ttk.Progressbar(readings,maximum=25)
            bar.grid(row=i,column=1,sticky='ew',padx=4)
            self.bars.append(bar)
            line=tk.Frame(summary,bg=summary.cget('bg'))
            line.pack(fill='x')
            ui.label(line,name,9,ui.MUTED).pack(side='left')
            tk.Label(line,textvariable=self.values[i],bg=line.cget('bg'),fg=ui.ACCENT).pack(side='right')

        ui.label(page,'每指抓握上限',13,ui.FG,True).pack(anchor='w',pady=(12,3))
        ui.label(page,'闭合达到上限时，该指保持目标。向张开方向拖动可释放。',10,ui.MUTED).pack(anchor='w')
        setting=tk.Frame(page,bg=ui.BG)
        setting.pack(fill='x',pady=6)
        ttk.Scale(setting,from_=.1,to=25,variable=self.request,
                  command=lambda value:self.draft.set(f'{float(value):.1f} N')).pack(side='left',fill='x',expand=True)
        tk.Label(setting,textvariable=self.draft,width=8,bg=ui.BG,fg=ui.ACCENT).pack(side='right')
        actions=tk.Frame(page,bg=ui.BG)
        actions.pack(fill='x')
        self.apply=ui.button(actions,'应用上限',lambda:self.submit('grip_limit',round(self.request.get(),1)),'primary')
        self.clear=ui.button(actions,'关闭限制',lambda:self.submit('grip_limit'))
        self.enable=ui.button(actions,'开启触觉测量',lambda:self.submit('enable_touch'))
        for button in (self.apply,self.clear,self.enable):
            button.pack(side='left',padx=(0,6))
            button.configure(state='disabled')
        tk.Label(page,textvariable=self.active,bg=ui.BG,fg=ui.FG,anchor='w').pack(fill='x',pady=(8,0))
        tk.Label(page,textvariable=self.result,bg=ui.BG,fg=ui.MUTED,anchor='w').pack(fill='x')

    def set_calibrating(self, busy):
        if busy != self.calibrating:
            self.calibrating = busy
            self.app.refresh_arm_button()

    def calibration_allowed(self, finger):
        return (finger in self.eligible and not self.calibrating and not self.app.gate.armed
                and not self.app.arm_pending and self.app.gate.recovery_id is None
                and self.received is not None and time.monotonic()-self.received <= .45)

    def calibrate(self, finger):
        if not self.calibration_allowed(finger):
            return
        name = self.fingers[finger]
        if not messagebox.askyesno(f'校准{name}', f'请移开物体和靠近{name}的手。确认{name}完全没有受力，'
                                   '仍显示“触发超时”吗？\n\n确认后校准这一指，请继续保持空载至少两秒。',
                                   parent=self.page, default=messagebox.NO):
            return
        if self.calibration_allowed(finger) and self.app.transport.configure_touch('calibrate_touch',finger=finger):
            self.calibration_pending = True
            self.calibration_target = finger
            self.set_calibrating(True)
            self.result.set(f'已请求校准{name}，请保持空载并等待复测。')
        else:
            self.result.set('状态已变化，请根据最新读数重试。')

    def submit(self, command, value=None):
        if command == 'enable_touch' and (self.app.gate.armed or self.app.arm_pending):
            self.result.set('请先关闭电机输出，再启用传感器。')
        elif self.app.transport.configure_touch(command,value):
            self.result.set('已提交，等待机器人确认。')
        else:
            self.result.set('请先连接机器人并停止动作，然后重试。')

    def reset(self, message='连接机器人后读取触觉数据'):
        self.received=None
        self.limit=None
        self.eligible=[]
        self.calibration_pending=False
        self.calibration_target=None
        self.set_calibrating(False)
        self.status.set(message)
        self.active.set('握力限制未启用')
        self.result.set('')
        self.draw([None]*5)
        for detail, button in zip(self.details,self.calibrate_buttons):
            detail.set('等待读取')
            button.state(['disabled'])
            button.grid_remove()
        self.enable.configure(text='开启触觉测量')
        self.clear.configure(text='关闭限制')
        for button in (self.apply,self.clear,self.enable):
            button.configure(state='disabled')

    def draw(self, forces, trusted=None):
        for i,(var,bar,value) in enumerate(zip(self.values,self.bars,forces)):
            text='—' if value is None else f'{value:.2f}'
            if value is not None and trusted is not None and trusted[i] is None:
                text += '*'
            if var.get()!=text:
                var.set(text)
                bar.configure(value=0 if value is None else value)

    def update(self,event):
        if event['type']=='touch_setting':
            if event.get('command') == 'calibrate_touch':
                self.calibration_pending = False
                self.set_calibrating(bool(event.get('ok')))
                if not event.get('ok'):
                    self.calibration_target = None
                self.result.set('请保持指尖空载，等待读数恢复。' if event.get('ok') else
                                '校准未开始。请停止动作，确认该指空载且仍报告触发超时。')
            else:
                self.result.set('机器人已接收配置。' if event.get('ok') else
                                '设置未应用。请停止当前动作，检查传感器状态后重试。')
            return
        def readings(values):
            if event.get('unit')!='N' or not isinstance(values,list) or len(values)!=5:
                return [None]*5
            return [v if type(v) in (float,int) and math.isfinite(v) and v >= 0 else None for v in values]
        forces=readings(event.get('forces'))
        display=readings(event.get('display_forces',forces))
        self.received=event.get('received',time.monotonic())
        self.set_calibrating(self.calibration_pending or bool(event.get('calibrating')))
        self.eligible=event.get('calibration_fingers',[])
        self.draw(display,forces)
        states=event.get('finger_status',[])
        for i,(detail,button) in enumerate(zip(self.details,self.calibrate_buttons)):
            detail.set(states[i] if i<len(states) else '等待读取')
            if i in self.eligible:
                button.grid()
                button.state(['!disabled'] if self.calibration_allowed(i) else ['disabled'])
            else:
                button.grid_remove()
                button.state(['disabled'])
        finger = self.calibration_target
        if finger is not None and not self.calibrating and display[finger] is not None:
            self.result.set(f'{self.fingers[finger]}复测结果：{self.details[finger].get()}。')
            self.calibration_target = None
        elif finger is not None and self.calibrating and '未获确认' in event.get('note',''):
            self.result.set('设备未确认校准，正在重新读取。')
        variant={1:'电容式 · 指尖法向力',2:'压阻式 · 各指感应区合力'}.get(event.get('vendor'),'触觉模块')
        status=f'{variant}（N）　{event.get("note","")}'
        if any(raw is not None and good is None for raw,good in zip(display,forces)):
            status += '　* 为报警指的参考读数'
        self.status.set(status)
        self.limit=event.get('limit')
        blocked=event.get('blocked',[])
        held=[name for name,axes in zip(self.fingers,((0,1),(2,),(3,),(4,),(5,)))
              if any(i<len(blocked) and blocked[i] for i in axes)]
        label='握力限制未启用' if self.limit is None else f'每指上限已设为 {self.limit:.1f} N'
        if held:
            label += '　已限制闭合：'+'、'.join(held)
        if all(v is None for v in forces):
            label += '　等待至少一指有效反馈后可应用上限。'
        elif None in forces:
            label += '　启用上限后，反馈异常的手指只能向张开方向调节。'
        if self.eligible:
            label += '\n空载后仍有触发超时，可关闭电机输出，点击对应手指的“空载校准”。'
        self.active.set(label)
        self.apply.configure(state='normal' if any(v is not None for v in forces) else 'disabled')
        self.clear.configure(text='关闭限制' if self.limit is not None else '限制未启用',
                             state='normal' if self.limit is not None else 'disabled')
        needs_enable=bool(event.get('needs_enable'))
        on = event.get('switches') == [True]*5 and not needs_enable
        self.enable.configure(text='触觉测量已开启' if on else '开启触觉测量',
                              state='normal' if needs_enable else 'disabled')
        self.expire()

    def expire(self):
        if self.received is not None and time.monotonic()-self.received>.45:
            self.received=None
            self.draw([None]*5)
            self.eligible=[]
            for detail, button in zip(self.details,self.calibrate_buttons):
                detail.set('等待新数据')
                button.state(['disabled'])
            self.enable.configure(state='disabled')
            self.apply.configure(state='disabled')
            self.status.set('触觉数据已过期，等待新采样')
