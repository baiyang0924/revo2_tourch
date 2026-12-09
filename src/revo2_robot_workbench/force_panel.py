"""Desktop five-finger tactile display. Motor commands belong to the robot bridge."""
import math
import time
import tkinter as tk
from tkinter import ttk


class ForcePanel:
    fingers = ('拇指','食指','中指','无名指','小指')

    def __init__(self, app, page, rail, ui):
        self.app = app
        self.received = None
        self.limit = None
        self.values = [tk.StringVar(value='—') for _ in self.fingers]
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
        self.bars = []
        summary = tk.Frame(rail,bg=rail.cget('bg'))
        summary.pack(fill='x',padx=18,pady=(12,0))
        ui.label(summary,'指尖力  /  N',10,ui.FG,True).pack(anchor='w')
        for i,name in enumerate(self.fingers):
            row=tk.Frame(readings,bg=ui.PANEL)
            row.pack(fill='x',padx=12,pady=3)
            ui.label(row,name,10).pack(side='left')
            tk.Label(row,textvariable=self.values[i],width=9,anchor='e',bg=ui.PANEL,fg=ui.ACCENT).pack(side='right')
            bar=ttk.Progressbar(row,maximum=25)
            bar.pack(side='left',fill='x',expand=True,padx=12)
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

    def submit(self, command, value=None):
        if command == 'enable_touch' and self.app.gate.armed:
            self.result.set('请先关闭电机输出，再启用传感器。')
        elif self.app.transport.configure_touch(command,value):
            self.result.set('已提交，等待机器人确认。')
        else:
            self.result.set('请先连接机器人并停止动作，然后重试。')

    def reset(self, message='连接机器人后读取触觉数据'):
        self.received=None
        self.limit=None
        self.status.set(message)
        self.active.set('握力限制未启用')
        self.result.set('')
        self.draw([None]*5)
        for button in (self.apply,self.clear,self.enable):
            button.configure(state='disabled')

    def draw(self, forces):
        for var,bar,value in zip(self.values,self.bars,forces):
            text='—' if value is None else f'{value:.2f}'
            if var.get()!=text:
                var.set(text)
                bar.configure(value=0 if value is None else value)

    def update(self,event):
        if event['type']=='touch_setting':
            self.result.set(('机器人已接收配置。' if event.get('ok') else
                             '设置未应用。请停止动作并确认五指读数有效后重试。'))
            return
        forces=event.get('forces')
        if (event.get('unit')!='N' or not isinstance(forces,list) or len(forces)!=5 or
            any(v is not None and (type(v) not in (float,int) or not math.isfinite(v) or v<0) for v in forces)):
            forces=[None]*5
        self.received=event.get('received',time.monotonic())
        self.draw(forces)
        variant={1:'电容式 · 指尖法向力',2:'压阻式 · 各指感应区合力'}.get(event.get('vendor'),'触觉模块')
        self.status.set(f'{variant}（N）　{event.get("note","")}')
        self.limit=event.get('limit')
        blocked=event.get('blocked',[])
        held=[name for name,axes in zip(self.fingers,((0,1),(2,),(3,),(4,),(5,)))
              if any(i<len(blocked) and blocked[i] for i in axes)]
        label='握力限制未启用' if self.limit is None else f'每指上限已设为 {self.limit:.1f} N'
        self.active.set(label+('　已限制闭合：'+'、'.join(held) if held else ''))
        self.apply.configure(state='normal' if None not in forces else 'disabled')
        self.clear.configure(state='normal' if self.limit is not None else 'disabled')
        self.enable.configure(state='normal' if event.get('needs_enable') else 'disabled')
        self.expire()

    def expire(self):
        if self.received is not None and time.monotonic()-self.received>.45:
            self.received=None
            self.draw([None]*5)
            self.apply.configure(state='disabled')
            self.status.set('触觉数据已过期，等待新采样')
