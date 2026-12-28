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
    def __init__(self, on_event):
        self.on_event = on_event
        self.positions = [10, 20, 30, 40, 50, 60]
        self.sent = []
    def connect(self, host, user):
        self.on_event({'type': 'ready', 'positions': self.positions.copy()})
    def read_positions(self):
        self.on_event({'type': 'positions', 'positions': self.positions.copy()})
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


class ManualControlGuiTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, value in [('DATA', Path(folder.name)), ('Transport', NoHardware)]:
            patcher = patch.object(app, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.root = tk.Tk()
        self.ui = app.App(self.root)
        self.addCleanup(self.ui.close)
        self.root.geometry('1280x760')
        self.root.update()

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        controls = list(descendants(self.ui.controls))
        self.scale = next(w for w in controls if isinstance(w, ttk.Scale))
        self.buttons = {w.cget('text'): w for w in controls
                        if isinstance(w, (ttk.Radiobutton, ttk.Button, tk.Button))}
        self.sent = self.ui.transport.sent

    def wait_for(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.005)
        self.assertTrue(condition())

    def pointer(self, event, value):
        x, y = self.scale.coords(value)
        self.scale.event_generate(event, x=x, y=y)
        self.root.update()

    def arm(self):
        self.ui.connect_btn.invoke()
        self.wait_for(lambda: self.ui.gate.connected)
        self.ui.arm_check.invoke()
        self.wait_for(lambda: self.ui.gate.armed)
        self.assertEqual(self.sent, [])

    def test_default_drag_sends_each_new_target_while_mouse_is_held(self):
        self.arm()
        self.assertTrue(self.buttons['实时控制'].instate(['selected']))
        # Loading an editor frame may leave other sliders at unsent values.
        self.ui.set_sliders([self.scale.get()] + [95] * 5)
        self.pointer('<ButtonPress-1>', self.scale.get())
        for value in (35, 70):
            self.pointer('<B1-Motion>', value)
            target = self.scale.get()
            self.assertAlmostEqual(target, value, delta=1)
            self.wait_for(lambda: self.sent and abs(self.sent[-1][0] - target) < .001)
        self.pointer('<ButtonRelease-1>', 70)
        self.assertTrue(all(pose[1:] == self.ui.transport.positions[1:] for pose in self.sent))

        self.buttons['手势预览'].invoke()
        sent_before = self.sent.copy()
        self.pointer('<ButtonPress-1>', self.scale.get())
        self.pointer('<B1-Motion>', 90)
        self.pointer('<ButtonRelease-1>', 90)
        preview = self.scale.get()
        self.assertAlmostEqual(preview, 90, delta=1)
        self.wait_for(lambda: abs(self.ui.hand_view.pose[0] - preview) < .001)
        self.assertEqual(self.sent, sent_before)
        self.buttons['应用当前姿态'].invoke()
        self.wait_for(lambda: abs(self.sent[-1][0] - preview) < .001)

    def test_preview_chosen_before_arming_survives_until_explicit_mode_change(self):
        self.buttons['手势预览'].invoke()
        self.pointer('<ButtonPress-1>', self.scale.get())
        self.pointer('<B1-Motion>', 80)
        self.pointer('<ButtonRelease-1>', 80)
        draft = self.ui.slider_pose()
        self.assertAlmostEqual(draft[0], 80, delta=1)
        self.arm()
        self.assertTrue(self.buttons['手势预览'].instate(['selected']))
        self.assertEqual(self.ui.slider_pose(), draft)
        self.assertEqual(self.ui.gate.target, self.ui.transport.positions)
        self.buttons['实时控制'].invoke()
        self.assertEqual(self.ui.slider_pose(), self.ui.transport.positions)
        tick = self.ui.gate.last_tick
        self.wait_for(lambda: self.ui.gate.last_tick != tick)
        self.assertEqual(self.sent, [])
