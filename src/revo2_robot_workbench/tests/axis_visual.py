"""Offline visual check of each independent axis at 0, 50 and 100."""
import tkinter as tk
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
root=tk.Tk();root.title('六轴姿态离线核验');root.configure(bg=app.BG)
for axis,name in enumerate(app.AXES):
    tk.Label(root,text=name,bg=app.BG,fg=app.FG,font=('Microsoft YaHei UI',10)).grid(row=axis,column=0,padx=8)
    for j,value in enumerate((0,50,100)):
        frame=tk.Frame(root,bg=app.PANEL);frame.grid(row=axis,column=j+1,padx=3,pady=2)
        tk.Label(frame,text=str(value)+'%',bg=app.PANEL,fg=app.MUTED).pack()
        view=app.HandView(frame,width=180,height=125);view.pack()
        pose=[0]*6;pose[axis]=value;view.pose=pose
root.after(90000,root.destroy);root.mainloop()
