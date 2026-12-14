"""Exercise actual Tk controls with an isolated clock, camera and transport."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

import app
from camera_devices import CameraDevice


class QuickFollowTests(unittest.TestCase):
    def setUp(self):
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        folder = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        ctx.enter_context(patch.object(app, 'DATA', folder))
        self.transport = ctx.enter_context(patch.object(app, 'Transport', autospec=True)).return_value
        self.worker = ctx.enter_context(patch('vision.CameraWorker', autospec=True)).return_value
        self.worker.running = True
        ctx.enter_context(patch('camera_devices.list_cameras', return_value=[]))
        ctx.enter_context(patch('camera_picker.CameraPicker.refresh'))
        dialog = ctx.enter_context(patch('tkinter.messagebox.showerror'))
        self.clock = ctx.enter_context(patch('app.time.monotonic', return_value=100.))
        root = tk.Tk()
        root.withdraw()
        ctx.enter_context(patch.object(root, 'after', return_value=None))
        self.ui = app.App(root)
        self.addCleanup(dialog.assert_not_called)
        self.addCleanup(self.ui.close)
        self.ui.show_page('视觉手套')
        picker = self.ui.camera_picker
        picker._devices = [CameraDevice('test', '模拟相机', 0)]
        picker.combo.configure(values=['模拟相机'])
        picker.combo.current(0)
        picker.set_locked(False)
        self.ui.camera_choices_changed(None)

    def pose(self, **changes):
        self.clock.return_value += .02
        event = dict(type='pose', timestamp=self.clock.return_value, pose=[64]*6, raw=[56]*6,
                     calibration_valid=True, trusted_right=True, confidence=.98)
        self.ui.handle_vision(dict(event, **changes))

    def start(self):
        self.ui.follow_button.invoke()
        self.assertTrue(self.ui.follow_pending)
        self.assertFalse(self.ui.following)
        self.assertEqual(self.ui.follow_button['text'], '取消等待')

    def check_cancelled(self):
        self.pose()
        self.assertFalse(self.ui.follow_pending)
        self.assertFalse(self.ui.following)
        self.assertEqual(self.ui.follow_button['text'], '开始模仿')
        self.assertEqual(self.ui.gate.owner, '保持')
        self.assertEqual(self.ui.gate.current, self.ui.gate.target)
        self.transport.set_pose.assert_not_called()

    def test_one_click_without_calibration_only_trusted_fresh_pose_can_start(self):
        self.start()
        self.worker.start.assert_called_once()
        self.assertFalse(self.ui.mapper.calibrated)
        self.assertIn('默认参数', self.ui.calibration_hint['text'])
        self.pose(timestamp=99.99)
        self.pose(trusted_right=False)
        self.pose(calibration_valid=False)
        self.assertTrue(self.ui.follow_pending)
        self.assertEqual(self.ui.gate.owner, '保持')
        self.pose()
        self.assertTrue(self.ui.following)
        self.assertFalse(self.ui.follow_pending)
        self.assertEqual(self.ui.gate.target, [64]*6)
        self.ui.tick()
        self.assertGreater(self.ui.gate.current[0], 0)
        self.assertFalse(self.ui.gate.armed)
        self.transport.connect.assert_not_called()
        self.transport.read_positions.assert_not_called()
        self.transport.set_pose.assert_not_called()
        self.ui.follow_button.invoke()
        self.check_cancelled()

    def test_bad_profile_falls_back_without_overwriting_user_file(self):
        path = app.DATA / 'calibration.json'
        path.write_text('incomplete', encoding='utf-8')
        self.start()
        self.pose()
        self.assertTrue(self.ui.following)
        self.assertFalse(self.ui.mapper.calibrated)
        self.assertEqual(path.read_text(encoding='utf-8'), 'incomplete')

    def test_existing_preview_and_optional_calibration(self):
        self.ui.cam_button.invoke()
        self.pose(raw=[35, 5, 5, 5, 5, 5])
        self.ui.calibration_buttons['open'].invoke()
        self.assertIn('个人与默认参数', self.ui.calibration_hint['text'])
        self.start()
        self.pose(raw=[50, 75, 85, 85, 85, 85])
        self.assertTrue(self.ui.following)
        self.ui.calibration_buttons['fist'].invoke()
        self.assertFalse(self.ui.following)
        self.pose(raw=[105, 5, 5, 5, 5, 5])
        self.ui.calibration_buttons['thumb_in'].invoke()
        self.assertTrue(self.ui.mapper.calibrated)
        self.assertIn('个人参数', self.ui.calibration_hint['text'])
        self.start()
        self.pose()
        self.assertTrue(self.ui.following)
        self.worker.start.assert_called_once()

    def test_discovery_completes_after_click(self):
        self.ui.camera_picker._loading = True
        self.start()
        self.worker.start.assert_not_called()
        self.ui.camera_picker._loading = False
        self.ui.tick()
        self.worker.start.assert_called_once()
        self.pose()
        self.assertTrue(self.ui.following)

    def test_cancel_before_device_discovery_never_opens_camera(self):
        self.ui.camera_picker._loading = True
        self.start()
        self.ui.follow_button.invoke()
        self.ui.camera_picker._loading = False
        self.ui.tick()
        self.worker.start.assert_not_called()
        self.check_cancelled()

    def test_no_camera_and_start_failure_do_not_retry(self):
        picker = self.ui.camera_picker
        picker.combo.set('')
        self.ui.follow_button.invoke()
        self.assertFalse(self.ui.follow_pending)
        picker.combo.current(0)
        self.ui.tick()
        self.worker.start.assert_not_called()
        self.worker.start.side_effect = OSError('模拟启动失败')
        self.ui.follow_button.invoke()
        self.assertIn('失败', self.ui.vision_status['text'])
        self.ui.tick()
        self.worker.start.assert_called_once()
        self.check_cancelled()

    def test_timeout_with_and_without_queued_pose(self):
        self.start()
        self.clock.return_value += 15
        self.ui.tick()
        self.assertIn('超时', self.ui.vision_status['text'])
        self.check_cancelled()
        self.start()
        self.clock.return_value += 15
        self.check_cancelled()

    def test_stop_change_page_disconnect_and_manual_control_invalidate_wait(self):
        for operation in (self.ui.stop, self.ui.disconnect, self.ui._hold_for_manual_input,
                          lambda: self.ui.show_page('手势编辑')):
            self.start()
            operation()
            self.ui.show_page('视觉手套')
            self.check_cancelled()

    def test_page_change_also_stops_active_follow(self):
        self.start()
        self.pose()
        self.ui.show_page('舞台演示')
        self.assertTrue(self.ui._camera_stopping)
        self.ui.show_page('视觉手套')
        self.check_cancelled()

    def test_user_started_preview_survives_stopping_follow(self):
        self.ui.cam_button.invoke()
        self.start()
        self.pose()
        self.ui.show_page('舞台演示')
        self.assertFalse(self.ui._camera_stopping)
        self.worker.stop.assert_not_called()
        self.check_cancelled()

    def test_camera_close_and_error_clear_request(self):
        self.start()
        self.worker.running = False
        self.ui.cam_button.invoke()
        self.assertIsNone(self.ui.worker)
        self.worker.running = True
        self.ui.cam_button.invoke()
        self.check_cancelled()
        self.start()
        self.worker.running = False
        self.ui.handle_vision(dict(type='error', message='模拟相机错误'))
        self.assertIsNone(self.ui.worker)
        self.assertIn('错误', self.ui.vision_status['text'])
        self.check_cancelled()

    def test_connected_without_output_never_enables_motors(self):
        gate = self.ui.gate
        gate.simulation = False
        gate.connected = True
        gate.synchronize([20]*6)
        self.ui.follow_button.invoke()
        self.worker.start.assert_not_called()
        self.assertFalse(gate.armed)
        self.check_cancelled()
        gate.arm(True)
        self.start()
        gate.arm(False)
        self.check_cancelled()
        gate.arm(True)
        self.check_cancelled()
        self.start()
        self.ui.handle_transport(dict(type='motion_stopped', applied=[25]*6))
        self.check_cancelled()
        self.start()
        self.ui.handle_transport(dict(type='disconnected'))
        self.check_cancelled()
        self.transport.connect.assert_not_called()
        self.transport.read_positions.assert_not_called()

    def test_recording_is_cancelable_and_begins_only_at_first_trusted_pose(self):
        self.ui.record_button.invoke()
        self.assertFalse(self.ui.recording)
        self.assertTrue(self.ui.follow_pending)
        self.ui.record_button.invoke()
        self.check_cancelled()
        self.ui.record_button.invoke()
        self.pose(trusted_right=False)
        self.assertFalse(self.ui.recording)
        self.pose()
        self.assertTrue(self.ui.recording)
        self.assertTrue(self.ui.following)
