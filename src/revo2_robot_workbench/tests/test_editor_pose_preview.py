"""Native Tk editor controls with a simulated hand and real preview widgets."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

import app


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class EditorPosePreviewTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        folder = scope.enter_context(tempfile.TemporaryDirectory())
        scope.enter_context(patch.object(app, 'DATA', Path(folder)))
        transport = scope.enter_context(patch.object(app, 'Transport', autospec=True))
        self.hand = transport.return_value
        self.hand.recovery_id = None
        self.root = tk.Tk()
        # Step the controller explicitly so repeated GUI tests do not compete
        # with the 100 Hz timer. Tk still dispatches real widget and idle events.
        with patch.object(self.root, 'after', return_value=None):
            self.ui = app.App(self.root)
        self.addCleanup(self.ui.close)
        self.root.geometry('1280x760')
        self.root.update()
        self.measured = [11, 22, 33, 44, 55, 66]
        self.ui.handle_transport({'type': 'ready', 'positions': self.measured})
        self.ui.arm_check.invoke()
        self.ui.handle_transport({'type': 'positions', 'positions': self.measured})
        self.ui.nav_buttons['手势编辑'].invoke()
        self.root.update()
        self.editor_view = self.ui.hand_view
        self.scales = [w for w in descendants(self.ui.controls) if isinstance(w, ttk.Scale)]

    def button(self, parent, text):
        for widget in descendants(parent):
            if isinstance(widget, (tk.Button, ttk.Radiobutton)) and text in widget.cget('text'):
                return widget
        self.fail(f'未找到控件 {text}')

    def wait_for_pose(self, view, pose):
        deadline = time.monotonic() + 2
        while list(view.pose) != pose and time.monotonic() < deadline:
            self.root.update()
            with patch.object(self.root, 'after', return_value=None):
                self.ui.tick()
            time.sleep(.005)
        self.assertEqual(list(view.pose), pose)

    def assert_inside(self, widget, host):
        self.assertTrue(widget.winfo_viewable())
        x = widget.winfo_rootx() - host.winfo_rootx()
        y = widget.winfo_rooty() - host.winfo_rooty()
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(x + widget.winfo_width(), host.winfo_width())
        self.assertLessEqual(y + widget.winfo_height(), host.winfo_height())

    def test_resizing_and_page_switches_keep_both_previews_visible_on_their_page(self):
        editor = self.ui.pages['手势编辑']
        for size in ('1280x760', '1440x900', '1280x760'):
            self.root.geometry(size)
            self.ui.nav_buttons['手势编辑'].invoke()
            self.root.update()
            self.assert_inside(self.ui.editor_preview_host, editor)
            self.assert_inside(self.editor_view, self.ui.editor_preview_host)
            self.assertGreater(self.editor_view.winfo_width(), 100)
            self.assertGreater(self.editor_view.winfo_height(), 90)
            self.assert_inside(self.ui.timeline, editor)
            self.ui.nav_buttons['舞台演示'].invoke()
            self.root.update()
            self.assert_inside(self.ui.hand_view, self.ui.pages['舞台演示'])
            self.assertFalse(self.ui.editor_preview_host.winfo_viewable())
            self.wait_for_pose(self.ui.hand_view, self.measured)
        self.hand.set_pose.assert_not_called()

    def test_live_editor_shows_slider_target_ahead_of_limited_output(self):
        self.assertTrue(self.ui.live.get())
        self.ui.gate.rate = 10   # Keep the intermediate setpoint distinct from the editor target.
        self.scales[2].set(91)
        expected = self.measured.copy()
        expected[2] = 91
        self.assertEqual(self.ui.slider_pose(), expected)
        self.wait_for_pose(self.editor_view, expected)
        self.assertEqual(self.ui.gate.actual, self.measured)
        self.assertLess(self.ui.gate.current[2], 91)
        self.hand.set_pose.assert_called()

    def test_adding_selecting_replacing_moving_and_removing_frames_only_previews(self):
        self.button(self.ui.controls, '手势预览').invoke()
        editor = self.ui.pages['手势编辑']
        first = [15, 30, 45, 60, 75, 90]
        second = [12, 19, 26, 33, 40, 47]
        replacement = [85, 70, 55, 40, 25, 10]

        def edit(pose):
            for scale, value in zip(self.scales, pose):
                scale.set(value)
            self.wait_for_pose(self.editor_view, pose)

        def expect(rows, selected):
            self.root.update()
            self.assertEqual([list(frame.pose) for frame in self.ui.edit_frames], rows)
            tree = self.ui.timeline
            values = [[float(val) for val in tree.item(row, 'values')[1:]]
                      for row in tree.get_children()]
            self.assertEqual(values, rows)
            self.assertEqual(tree.selection(), (str(selected),))
            self.assertTrue(tree.item(str(selected), 'image'))
            self.assertEqual(self.ui.slider_pose(), rows[selected])
            self.wait_for_pose(self.editor_view, rows[selected])
            self.assertEqual(self.ui.gate.target, self.measured)
            self.hand.set_pose.assert_not_called()

        edit(first)
        self.button(editor, '添加').invoke()
        expect([first], 0)
        edit(second)
        self.button(editor, '添加').invoke()
        expect([first, second], 1)
        self.ui.timeline.selection_set('0')
        expect([first, second], 0)
        edit(replacement)
        self.button(editor, '替换').invoke()
        expect([replacement, second], 0)
        self.button(editor, '↓').invoke()
        expect([second, replacement], 1)
        self.button(editor, '移除').invoke()
        expect([second], 0)
