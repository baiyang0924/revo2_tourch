"""Compact-size smoke checks with the robot transport replaced by a fake."""
from pathlib import Path
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch
import app

class NoHardware:
    def __init__(self, **kwargs): self.sent=[]
    def set_pose(self,pose): self.sent.append(pose)
    def touch(self): pass
    def stop(self): pass
    def close(self): pass

class LayoutTest(unittest.TestCase):
    def wait_frame(self,root,view,timeout=8):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            root.update()
            if hasattr(view,'_photo') and view._pending is None and view._drawn_pose==view.pose and (getattr(view,'_renderer_failed',False) or getattr(view,'_presented_seq',0)==view._seq):
                return
            time.sleep(.02)
        self.fail('model preview did not present the current pose')
    def test_connection_error_persists_only_safe_category_in_active_data(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app,'DATA',Path(folder)), patch.object(app,'Transport',NoHardware):
            root=tk.Tk();ui=app.App(root)
            try:
                root.update()
                ui.handle_transport({'type':'error','message':'Permission denied for secret-user at /private/key'})
                persisted=(Path(folder)/'connection_errors.log').read_text(encoding='utf-8')
                self.assertIn('SSH认证失败',persisted)
                self.assertNotIn('secret-user',persisted)
                self.assertNotIn('/private/key',persisted)
                self.assertFalse(ui.gate.armed)
                self.assertIn('SSH认证失败',ui.status.cget('text'))
                self.assertNotIn('secret-user',ui.status.cget('text'))
                ui.handle_transport({'type':'disconnected','message':'连接已关闭'})
                self.assertIn('SSH认证失败',ui.status.cget('text'))
                self.assertIn('SSH认证失败',ui.mode_text.cget('text'))
            finally:ui.close()

    def test_view_changes_never_change_or_send_a_target(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app,'DATA',Path(folder)), patch.object(app,'Transport',NoHardware):
            root=tk.Tk();ui=app.App(root)
            try:
                root.geometry('1280x760');root.update()
                self.assertFalse(ui.live.get())
                original=list(ui.gate.target);owner=ui.gate.owner
                def widgets(widget):
                    yield widget
                    for child in widget.winfo_children():yield from widgets(child)
                buttons={w.cget('text'):w for w in widgets(ui.pages['舞台演示']) if isinstance(w,tk.Button)}
                for name,expected in [('斜视',(36,18)),('掌心',(0,0)),('侧视',(88,8)),('重置',(36,18))]:
                    buttons[name].invoke()
                    self.assertEqual((ui.hand_view.yaw,ui.hand_view.pitch),expected)
                    self.assertEqual(ui.gate.target,original)
                    self.assertEqual(ui.gate.owner,owner)
                    self.assertFalse(ui.transport.sent)
                from types import SimpleNamespace
                ui.hand_view._start_drag(SimpleNamespace(x=10,y=10))
                ui.hand_view._drag_motion(SimpleNamespace(x=90,y=35))
                ui.hand_view._end_drag(SimpleNamespace(x=90,y=35))
                self.assertNotEqual((ui.hand_view.yaw,ui.hand_view.pitch),(36,18))
                self.assertEqual(ui.gate.target,original)
                self.assertFalse(ui.transport.sent)
            finally:ui.close()

    def test_actual_scale_and_mode_widgets_drive_preview_and_live(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app,'DATA',Path(folder)), patch.object(app,'Transport',NoHardware):
            root=tk.Tk();ui=app.App(root)
            try:
                root.geometry('1280x760');root.update()
                ui.gate.simulation=False;ui.gate.connected=True
                ui.gate.synchronize([0]*6);ui.gate.arm(True)
                scale=next(w for w in ui.controls.winfo_children() if isinstance(w,ttk.Scale))
                modes=next(w for w in ui.controls.winfo_children() if any(isinstance(c,ttk.Radiobutton) for c in w.winfo_children()))
                radio={w.cget('text'):w for w in modes.winfo_children()}
                scale.set(55);root.update()
                ui._next_draw=0
                deadline=time.monotonic()+.5
                while ui.hand_view.pose[0]!=55 and time.monotonic()<deadline:
                    root.update();time.sleep(.01)
                self.assertAlmostEqual(ui.hand_view.pose[0],55)
                self.assertFalse(ui.transport.sent)
                radio['实时控制'].invoke();root.update()
                self.assertFalse(ui.transport.sent)
                ui.set_sliders([30]*6);root.update()
                self.assertEqual(ui.gate.target,[0]*6)
                self.assertFalse(ui.transport.sent)
                scale.set(70);root.update()
                self.assertAlmostEqual(ui.gate.target[0],70)
                self.assertEqual(ui.gate.target[1:],[0.0]*5)
                self.assertEqual(ui.slider_pose()[1:],[0.0]*5)
                ui.gate.tick(time.monotonic()+.1)
                self.assertTrue(ui.transport.sent)
            finally:ui.close()

    def test_compact_windows_expose_target_illustration_and_actions(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app,'DATA',Path(folder)), patch.object(app,'Transport',NoHardware):
            root=tk.Tk(); ui=app.App(root)
            try:
                root.geometry('1280x760');root.update_idletasks()
                self.assertGreater(ui.hand_view.winfo_width(),200)
                self.assertGreater(ui.hand_view.winfo_height(),120)
                self.assertGreater(ui.actual_text.winfo_height(),15)
                self.assertTrue(ui.actual_text.winfo_ismapped())
                self.assertLessEqual(ui.actual_text.winfo_rooty()+ui.actual_text.winfo_height(),root.winfo_rooty()+root.winfo_height())
                self.wait_frame(root,ui.hand_view)
                self.assertTrue(any(ui.hand_view.type(item)=='image' for item in ui.hand_view.find_withtag('scene')))
                ui.set_sliders([50,60,70,80,90,100]);ui.hand_view.draw(ui.slider_pose())
                self.assertEqual(ui.hand_view.pose,[50,60,70,80,90,100])
                self.assertFalse(ui.transport.sent)
            finally:ui.close()

    def test_every_axis_changes_drawing_independently(self):
        root=tk.Tk(); view=app.HandView(root,width=460,height=390);view.pack();root.update_idletasks()
        try:
            def geometry(pose):
                view.draw(pose)
                # The official model loads and renders asynchronously; process
                # the UI queue until the frame for this pose is presented.
                root.update()
                self.wait_frame(root,view)
                from PIL import ImageTk
                import hashlib
                return hashlib.sha256(ImageTk.getimage(view._photo).tobytes()).digest()
            baseline=geometry([0]*6)
            for axis in range(6):
                mid=[0]*6;high=[0]*6;mid[axis]=50;high[axis]=100
                midway=geometry(mid);end=geometry(high)
                self.assertNotEqual(midway,baseline,axis)
                self.assertNotEqual(end,midway,axis)
        finally:root.destroy()
