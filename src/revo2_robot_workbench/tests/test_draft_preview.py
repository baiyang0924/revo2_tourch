"""Exercise library and editor previews through real Tk controls with a fake hand."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import app
from motion import Frame, Gesture


class DraftPreviewTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        folder = scope.enter_context(tempfile.TemporaryDirectory())
        scope.enter_context(patch.object(app, 'DATA', Path(folder)))
        self.hand = Mock()
        scope.enter_context(patch.object(app, 'Transport', return_value=self.hand))
        self.clock = scope.enter_context(patch.object(app.time, 'monotonic', return_value=100.0))
        root = tk.Tk()
        root.withdraw()
        # Drive each GUI tick explicitly using the test clock.
        scope.enter_context(patch.object(root, 'after', return_value=None))
        self.ui = app.App(root)
        self.addCleanup(self.ui.close)
        # Let ttk finish its queued theme notification before destroying Tk.
        root.update_idletasks()
        view = self.ui.hand_view
        self.draw = scope.enter_context(patch.object(view, 'draw'))
        scope.enter_context(patch.object(view, 'winfo_ismapped', return_value=True))

        self.held = [20.0] * 6
        self.ui.handle_transport({'type': 'ready', 'positions': self.held})
        self.ui.armed.set(True)
        self.ui.toggle_arm()
        self.ui.handle_transport({'type': 'positions', 'positions': self.held})
        self.ui.edit_frames = [Frame([70] * 6, 1), Frame([40] * 6, 1)]

    def tick(self, seconds):
        self.clock.return_value = 100.0 + seconds
        self.ui.tick()

    def test_explicit_single_frame_during_draft_uses_the_displayed_frame(self):
        self.ui.preview_editor()
        self.assertFalse(self.ui.live.get())
        self.tick(.5)
        visible = self.ui.slider_pose()
        self.assertTrue(20 < visible[0] < 70)
        self.draw.assert_called_with(visible)
        self.assertEqual(self.ui.gate.target, self.held)
        self.hand.set_pose.assert_not_called()

        self.stage_button('仅应用当前帧').invoke()
        self.tick(2.5)
        self.assertFalse(self.ui.player.running)
        self.assertEqual(self.ui.gate.target, visible)
        self.hand.set_pose.assert_called()

    def test_draft_finishes_on_model_without_sending_either_keyframe(self):
        self.ui.preview_editor()
        self.tick(1)
        self.assertEqual(self.ui.slider_pose(), [70] * 6)
        self.tick(2)
        self.tick(3)
        self.assertFalse(self.ui.player.running)
        self.assertEqual(self.ui.slider_pose(), [40] * 6)
        self.draw.assert_called_with([40] * 6)
        self.assertEqual(self.ui.gate.current, self.held)
        self.hand.set_pose.assert_not_called()

    def test_selecting_keyframe_cancels_an_older_target_and_only_updates_model(self):
        self.ui.gate.set_target([90] * 6, '手动调节')
        self.ui.render_timeline()
        self.ui.timeline.selection_set('0')
        self.ui.frame_select()
        self.tick(.1)
        self.assertEqual(self.ui.gate.target, self.held)
        self.assertEqual(self.ui.slider_pose(), [70] * 6)
        self.draw.assert_called_with([70] * 6)
        self.hand.stop.assert_called()
        self.hand.set_pose.assert_not_called()

    def test_switch_to_live_cancels_draft_and_explicit_playback_still_moves(self):
        self.ui.preview_editor()
        self.tick(.5)
        self.ui.live.set(True)
        self.ui.change_manual_mode()
        self.tick(2.5)
        self.assertFalse(self.ui.player.running)
        self.assertEqual(self.ui.slider_pose(), self.held)
        self.hand.set_pose.assert_not_called()
        self.ui.play(self.ui.draft())
        self.tick(3)
        self.assertEqual(self.ui.gate.owner, '动作播放')
        self.hand.set_pose.assert_called()

    def select_library_gesture(self, poses):
        gesture = Gesture('user_test', '手势库预览测试', '自定义动作', '',
                          [Frame(pose, 1) for pose in poses])
        self.ui.library.save(gesture)
        self.ui.refresh_library()
        self.ui.gesture_tree.selection_set(gesture.id)
        self.ui.root.update()
        self.assertEqual(self.ui.selected_title.cget('text'), gesture.name)

    def stage_button(self, label):
        widgets = [self.ui.pages['舞台演示']]
        while widgets:
            widget = widgets.pop()
            if isinstance(widget, tk.Button) and label in widget.cget('text'):
                return widget
            widgets.extend(widget.winfo_children())
        self.fail(f'未找到手势库按钮 {label}')

    def run_motion(self, start, seconds):
        for index in range(1, round(seconds * 50) + 1):
            self.tick(start + index / 50)

    def test_direct_execution_needs_no_preview_and_preserves_speed_and_middle_frame(self):
        self.select_library_gesture([self.held, [60]*6, self.held])
        self.ui.speed.set(.5)
        self.assertTrue(self.ui.live.get())
        self.hand.set_pose.assert_not_called()
        self.stage_button('执行选中手势').invoke()
        self.assertAlmostEqual(self.ui.player.duration, 6)
        self.run_motion(0, 4)
        self.assertEqual(self.hand.set_pose.call_args.args[0], [60]*6)
        self.run_motion(4, 2)
        self.assertEqual(self.hand.set_pose.call_args.args[0], self.held)
        self.assertFalse(self.ui.player.running)

    def test_apply_mid_preview_starts_at_hardware_target_and_replays_whole_gesture(self):
        self.select_library_gesture([[60]*6, [35]*6])
        self.ui.preview_button.invoke()
        self.tick(.5)
        self.assertEqual(self.ui.slider_pose(), [40]*6)
        self.hand.set_pose.assert_not_called()
        self.assertIn('执行完整手势', self.ui.apply_button.cget('text'))
        self.ui.apply_button.invoke()
        self.assertEqual(list(self.ui.player.current_pose), self.held)
        self.assertEqual(self.ui.progress['value'], 0)
        self.assertEqual(self.ui.apply_button.cget('state'), 'disabled')
        self.run_motion(.5, 1)
        self.assertEqual(self.hand.set_pose.call_args.args[0], [60]*6)
        self.run_motion(1.5, 1)
        self.assertEqual(self.hand.set_pose.call_args.args[0], [35]*6)
        self.assertFalse(self.ui.player.running)
        self.assertEqual(self.ui.apply_button.cget('state'), 'normal')

    def test_finished_preview_survives_arming_but_never_moves_until_apply(self):
        self.ui.arm_check.invoke()
        self.select_library_gesture([[70]*6, self.held])
        self.ui.preview_button.invoke()
        self.tick(2)
        self.assertFalse(self.ui.player.running)
        self.assertEqual(self.ui.execute_button.cget('state'), 'disabled')
        self.assertEqual(self.ui.apply_button.cget('state'), 'disabled')
        self.ui.arm_check.invoke()
        self.ui.handle_transport({'type':'positions', 'positions':[25]*6})
        self.tick(2.1)
        self.hand.set_pose.assert_not_called()
        self.ui.apply_button.invoke()
        self.assertEqual(list(self.ui.player.current_pose), [25]*6)
        self.run_motion(2.1, 1)
        self.assertEqual(self.hand.set_pose.call_args.args[0], [70]*6)
        self.run_motion(3.1, 1)
        self.assertEqual(self.hand.set_pose.call_args.args[0], self.held)

    def test_finished_draft_applies_the_previewed_sequence_not_the_library_selection(self):
        self.select_library_gesture([[60]*6, [30]*6])
        self.ui.preview_editor()
        self.tick(2)
        self.hand.set_pose.assert_not_called()
        self.ui.apply_button.invoke()
        self.run_motion(2, 1)
        self.assertEqual(self.hand.set_pose.call_args.args[0], [70]*6)
        self.run_motion(3, 1)
        self.assertEqual(self.hand.set_pose.call_args.args[0], [40]*6)

    def test_slider_edit_discards_finished_preview_and_applies_only_edited_pose(self):
        self.select_library_gesture([[70]*6, self.held])
        self.ui.preview_button.invoke()
        self.tick(2)
        self.ui.slider_vars[2].set(32)
        self.ui.on_slider(2, '32')
        self.assertEqual(self.ui.apply_button.cget('text'), '应用当前姿态')
        self.ui.apply_button.invoke()
        self.run_motion(2, .5)
        self.assertFalse(self.ui.player.running)
        self.assertEqual(self.ui.gate.current, [20,20,32,20,20,20])
        self.assertEqual(self.ui.gate.owner, '手动调节')

    def test_selection_loss_stop_and_readback_cannot_replay_stale_gestures(self):
        self.select_library_gesture([[70]*6, self.held])
        self.ui.preview_button.invoke()
        self.tick(.5)
        self.ui.search.set('没有匹配的手势')
        self.assertFalse(self.ui.player.running)
        self.assertEqual(self.ui.execute_button.cget('state'), 'disabled')
        self.assertEqual(self.ui.apply_button.cget('text'), '应用当前姿态')
        self.ui.clear_search()
        self.ui.gesture_tree.selection_set('user_test')
        self.ui.preview_button.invoke()
        self.ui.apply_button.invoke()
        self.run_motion(.5, .5)
        self.ui.stop()
        self.hand.set_pose.reset_mock()
        self.run_motion(1, 2)
        self.hand.set_pose.assert_not_called()
        self.assertFalse(self.ui.player.running)
        self.assertEqual(self.ui.apply_button.cget('text'), '应用当前姿态')
        self.ui.preview_button.invoke()
        self.hand.recovery_id = 1
        self.ui.handle_transport({'type':'motion_stopped', 'recovery_id':1})
        for button in [self.ui.execute_button, self.ui.apply_button, self.ui.frame_button]:
            self.assertEqual(button.cget('state'), 'disabled')
            button.invoke()
        self.ui.handle_transport({'type':'positions', 'positions':[31]*6, 'recovery_id':1})
        self.tick(6)
        self.hand.set_pose.assert_not_called()

    def test_library_preview_plays_all_frames_locally_then_execute_sends_both(self):
        self.ui.root.geometry('1280x760')
        self.ui.root.deiconify()
        self.ui.root.update()
        for name in ('预览选中手势', '执行选中'):
            button = self.stage_button(name)
            self.assertTrue(button.winfo_viewable(), name)
            self.assertGreaterEqual(button.winfo_height(), 20, name)
        first = [52, 38, 44, 25, 61, 17]
        last = [24, 61, 37, 48, 22, 31]
        self.select_library_gesture([first, last])
        self.hand.set_pose.assert_not_called()
        self.stage_button('预览选中手势').invoke()
        self.tick(.5)
        self.assertTrue(self.held[0] < self.ui.slider_pose()[0] < first[0])
        self.draw.assert_called_with(self.ui.slider_pose())
        self.tick(1)
        self.draw.assert_called_with(first)
        self.tick(2)
        self.draw.assert_called_with(last)
        self.assertEqual(self.ui.slider_pose(), last)
        self.assertEqual(self.ui.gate.current, self.held)
        self.assertEqual(self.ui.gate.target, self.held)
        self.hand.set_pose.assert_not_called()

        self.stage_button('执行选中').invoke()
        for index in range(1, 101):
            self.tick(2 + index / 50)
            if index == 50:
                self.assertEqual(self.hand.set_pose.call_args.args[0], first)
        self.assertEqual(self.hand.set_pose.call_args.args[0], last)
        self.assertFalse(self.ui.player.running)

    def test_single_library_pose_previews_with_output_disabled_and_disconnected(self):
        pose = [25, 39, 60, 42, 31, 13]
        self.select_library_gesture([pose])
        self.ui.arm_check.invoke()
        self.assertFalse(self.ui.gate.armed)
        self.assertTrue(self.ui.gate.connected)
        for connected, time_offset in [(True, 0), (False, 2)]:
            with self.subTest(connected=connected):
                if not connected:
                    self.ui.disconnect()
                    self.ui.set_sliders(self.held)
                self.assertEqual(self.ui.gate.connected, connected)
                self.stage_button('预览选中手势').invoke()
                self.tick(time_offset + .5)
                self.draw.assert_called_with(self.ui.slider_pose())
                self.tick(time_offset + 2)
                self.draw.assert_called_with(pose)
                self.assertEqual(self.ui.slider_pose(), pose)
                self.assertEqual(self.ui.gate.target, self.held)
                self.hand.set_pose.assert_not_called()
