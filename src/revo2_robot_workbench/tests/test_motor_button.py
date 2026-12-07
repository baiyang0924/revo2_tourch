"""Exercise the motor-output control with native Tk events and a fake hand."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import app


class MotorButtonTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        folder = scope.enter_context(tempfile.TemporaryDirectory())
        scope.enter_context(patch.object(app, 'DATA', Path(folder)))
        self.hand = Mock()
        scope.enter_context(patch.object(app, 'Transport', return_value=self.hand))
        self.root = tk.Tk()
        self.root.attributes('-alpha', 0)
        scope.enter_context(patch.object(self.root, 'after'))
        self.ui = app.App(self.root)
        self.addCleanup(self.ui.close)
        self.root.minsize(1, 1)
        self.root.geometry('1024x650')
        self.root.update()
        self.button = self.ui.arm_check
        self.pose = [10, 20, 30, 40, 50, 60]

    def dispatch_key(self, sequence):
        # Use the installed keyboard binding without taking the operator's
        # Windows focus or racing another GUI test on the same desktop.
        binding = self.button.bind(sequence) or self.button.bind_class(self.button.winfo_class(), sequence)
        self.assertTrue(binding, sequence)
        self.button.bind('<<TestMotorKey>>', binding)
        self.button.event_generate('<<TestMotorKey>>')

    def test_button_face_and_keyboard_control_the_same_readback_gate(self):
        self.assertFalse(self.button.tk.getboolean(self.button.cget('indicatoron')))
        self.assertEqual(self.button.cget('text'), '电机离线')
        self.assertEqual(self.button.cget('state'), 'disabled')
        self.button.invoke()
        self.hand.read_positions.assert_not_called()
        self.ui.handle_transport({'type': 'ready', 'positions': self.pose})
        self.root.update_idletasks()
        self.assertEqual(self.button.cget('text'), '启用电机')
        self.assertGreaterEqual(self.button.winfo_height(), 44)
        self.assertGreaterEqual(self.button.winfo_width(), 110)
        self.assertEqual(self.button.cget('compound'), 'left')
        self.assertEqual(self.button.power_icon.width(), 20)
        self.assertEqual(self.button.power_icon.height(), 20)
        self.assertGreaterEqual(self.button.winfo_rootx(), self.root.winfo_rootx())
        right = self.button.winfo_rootx() + self.button.winfo_width()
        self.assertLessEqual(right, self.root.winfo_rootx() + self.root.winfo_width())
        stop = next(widget for widget in self.button.master.winfo_children()
                    if isinstance(widget, tk.Button) and '保持' in widget.cget('text'))
        self.assertGreaterEqual(stop.winfo_rootx(), right)
        self.assertLessEqual(stop.winfo_rootx() + stop.winfo_width(),
                             self.root.winfo_rootx() + self.root.winfo_width())
        # Click the button's far edge, away from the label and former checkbox.
        for event in ('<Enter>', '<ButtonPress-1>', '<ButtonRelease-1>'):
            self.button.event_generate(event, x=self.button.winfo_width()-6, y=9)
        self.assertFalse(self.ui.gate.armed)
        self.assertEqual(self.button.cget('text'), '读取位置中…')
        self.assertEqual(self.button.cget('state'), 'disabled')
        self.button.invoke()
        self.hand.read_positions.assert_called_once()
        self.ui.handle_transport({'type': 'positions', 'positions': self.pose})
        self.assertTrue(self.ui.gate.armed)
        self.assertEqual(self.button.cget('text'), '已启用 · 关闭电机')
        self.assertEqual(self.button.cget('state'), 'normal')
        self.assertTrue(self.button.tk.getboolean(self.button.cget('takefocus')))
        self.dispatch_key('<Return>')
        self.assertFalse(self.ui.gate.armed)
        self.hand.stop.assert_called()
        self.assertEqual(self.button.cget('text'), '启用电机')
        self.dispatch_key('<Key-space>')
        self.assertTrue(self.ui.arm_pending)
        self.assertEqual(self.hand.read_positions.call_count, 2)
        self.ui.disconnect()
        self.assertEqual(self.button.cget('state'), 'disabled')
        self.ui.handle_transport({'type': 'positions', 'positions': self.pose})
        self.assertFalse(self.ui.gate.armed)
        self.hand.set_pose.assert_not_called()

    def test_alignment_allows_closing_and_blocks_premature_rearming(self):
        self.ui.handle_transport({'type': 'ready', 'positions': self.pose})
        self.button.invoke()
        self.ui.handle_transport({'type': 'positions', 'positions': self.pose})
        self.hand.recovery_id = 3
        self.ui.handle_transport({'type': 'motion_stopped', 'reason': 'source_timeout',
                                  'recovery_id': 3, 'applied': self.pose})
        self.assertEqual(self.button.cget('text'), '对齐中 · 关闭电机')
        self.assertEqual(self.button.cget('state'), 'normal')
        self.button.invoke()
        self.assertFalse(self.ui.gate.armed)
        self.assertTrue(self.ui.gate.connected)
        self.assertEqual(self.button.cget('text'), '位置对齐中…')
        self.assertEqual(self.button.cget('state'), 'disabled')
        self.button.invoke()
        self.hand.read_positions.assert_called_once()
        self.hand.finish_recovery.return_value = True
        self.ui.handle_transport({'type': 'positions', 'recovery_id': 3, 'positions': self.pose})
        self.assertEqual(self.button.cget('text'), '启用电机')
        self.assertFalse(self.ui.gate.armed)
        self.hand.set_pose.assert_not_called()
