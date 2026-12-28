"""Controller regressions with fake Tk widgets and no camera/network access."""
from collections import deque
import json
from pathlib import Path
import queue
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as app_module
from app import App
from control import OutputGate
from motion import Frame, Gesture, Library, Playback, Recorder


class AppStateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.data_patch = mock.patch.object(app_module, "DATA", self.data)
        self.data_patch.start()
        self.addCleanup(self.data_patch.stop)
        self.clock_patch = mock.patch("app.time.monotonic", return_value=100.0)
        self.clock = self.clock_patch.start()
        self.addCleanup(self.clock_patch.stop)

        # Deliberately bypass App.__init__: no Tk, Transport, camera, or robot.
        self.app = App.__new__(App)
        self.app.root = mock.Mock()
        self.app.active_page = '舞台演示'
        self.app.transport = mock.Mock()
        self.app.transport.recovery_id = None
        self.app.transport.finish_recovery.return_value = True
        self.app.gate = OutputGate(self.app.transport.set_pose, rate=60)
        self.app.gate.simulation = False
        self.app.gate.connected = True
        self.app.gate.synchronize([24] * 6)
        self.app.gate.arm(True)
        self.app.player = Playback(max_rate=60)
        self.app.recorder = Recorder()
        self.app.library = Library(self.data / "gestures.json")
        self.app.recording = False
        self.app.pending_record = None
        self.app.record_started = 100.0
        self.app.following = False
        self.app.was_playing = False
        self.app._previewing_gesture = False
        self.app._prepared_gesture = None
        self.app.closing = False
        self.app.worker = None
        self.app._camera_stopping = False
        self.app.mapper = None
        self.app.latest_vision = 100.0
        self.app.latest_raw = None
        self.app.raw_history = deque(maxlen=20)
        self.app.events = queue.Queue()
        self.app.vision_events = queue.Queue()
        self.app.progress = {"value": 0.0}
        self.app.record_name = SimpleNamespace(get=lambda: "测试录制")
        self.app.speed = SimpleNamespace(get=lambda: 1.0)
        self.app.armed = mock.Mock()
        self.app.live = SimpleNamespace(get=lambda: False)
        self.app._active_live = False
        self.app.arm_pending = False
        for name in ("follow_button", "record_button", "play_label", "hand_view",
                     "mode_text", "connect_btn", "arm_check", "actual_text",
                     "vision_status", "cam_button", "camera_label", "manual_hint", "apply_button"):
            setattr(self.app, name, mock.Mock())
        for name in ("log", "refresh_library", "set_sliders", "_save_settings"):
            setattr(self.app, name, mock.Mock())
        self.app._write_error = mock.Mock(side_effect=AssertionError("Unexpected tick exception"))

    def _action(self, target=80, duration=1.0):
        return Gesture("user.test", "回归测试动作", "测试", "", [Frame([target] * 6, duration)])

    def _start_recording(self):
        self.app.following = True
        self.app.recording = True
        self.app.recorder.start(self.app.gate.current, 100.0)
        self.app.recorder.sample([30] * 6, 100.2)
        self.app.gate.current = [42.0] * 6
        self.app.gate.set_target([80] * 6, "视觉模仿")
        self.clock.return_value = 100.4

    def _failing_save(self):
        def fail_after_stop(gesture):
            self.assertFalse(self.app.player.running)
            self.assertFalse(self.app.following)
            self.assertEqual(self.app.gate.target, self.app.gate.current)
            self.app.transport.stop.assert_called()
            raise OSError("模拟磁盘已满")
        self.app.library.save = mock.Mock(side_effect=fail_after_stop)

    def test_stop_still_holds_when_recording_save_fails(self):
        self._start_recording()
        self._failing_save()
        self.app.stop()
        self.assertFalse(self.app.recording)
        self.assertFalse(self.app.following)
        self.assertEqual(self.app.gate.target, [42.0] * 6)
        self.assertIsNotNone(self.app.pending_record)
        self.assertEqual(self.app.pending_record.frames[-1].pose, (42.0,) * 6)
        before = self.app.gate.current.copy()
        self.app.gate.tick(101)
        self.assertEqual(self.app.gate.current, before)
        self.app.transport.set_pose.assert_not_called()
        recovery = json.loads((self.data / "recording_recovery.json").read_text(encoding="utf-8"))
        self.assertEqual(recovery["frames"][-1]["pose"], [42.0] * 6)
        self.app.play_label.configure.assert_called_with(text="已停止 · 保持最后发出的目标")

    def test_close_still_disconnects_and_destroys_window_on_save_failure(self):
        self._start_recording()
        self._failing_save()
        self.app.close()
        self.assertTrue(self.app.closing)
        self.assertFalse(self.app.gate.connected)
        self.assertFalse(self.app.gate.armed)
        self.assertEqual(self.app.gate.target, [42.0] * 6)
        self.app.transport.close.assert_called_once()
        self.app.root.destroy.assert_called_once()
        self.assertIsNotNone(self.app.pending_record)
        self.assertTrue((self.data / "recording_recovery.json").is_file())

    def test_disconnect_completes_even_when_recording_save_fails(self):
        self._start_recording()
        self._failing_save()
        self.app.disconnect()
        self.assertFalse(self.app.gate.connected)
        self.assertFalse(self.app.gate.armed)
        self.assertTrue(self.app.gate.simulation)
        self.assertEqual(self.app.gate.target, [42.0] * 6)
        self.app.transport.close.assert_called_once()
        self.assertIsNotNone(self.app.pending_record)

    def test_switch_to_vision_cancels_old_target_before_first_camera_pose(self):
        self.app.active_page = '视觉手套'
        self.app.player.start(self._action(), self.app.gate.current, 100.0)
        self.app.was_playing = True
        self.app.gate.set_target([80] * 6, "动作播放")
        self.app.worker = SimpleNamespace(running=True)
        self.app.mapper = SimpleNamespace(calibrated=True)
        self.clock.return_value = 100.1
        self.app.toggle_follow()
        self.assertTrue(self.app.follow_pending)
        self.assertFalse(self.app.following)
        self.assertFalse(self.app.player.running)
        self.assertFalse(self.app.was_playing)
        self.assertEqual(self.app.gate.target, [24.0] * 6)
        self.app.gate.tick(100.2)
        self.assertEqual(self.app.gate.current, [24.0] * 6)
        self.app.transport.set_pose.assert_not_called()
        self.app.handle_vision({"type": "pose", "pose": [50] * 6, "raw": [10] * 6,
                                "timestamp": 100.1, "confidence": 0.95, "trusted_right": True})
        self.assertTrue(self.app.following)
        self.assertFalse(self.app.follow_pending)
        self.assertEqual(self.app.gate.target, [50.0] * 6)
        self.assertEqual(self.app.gate.owner, "视觉模仿")

    def test_stale_future_and_pre_start_frames_do_not_drive_output(self):
        self.app.active_page = '视觉手套'
        self.app.worker = SimpleNamespace(running=True)
        self.app.mapper = SimpleNamespace(calibrated=True)
        self.clock.return_value = 100.1
        self.app.toggle_follow()
        self.app.handle_vision({"type":"pose", "timestamp":100.09, "pose":[80]*6, "raw":[12]*6, "trusted_right":True})
        self.assertEqual(self.app.gate.target, [24.]*6)
        self.clock.return_value = 100.31
        for stamp in (99.96, 100.03, 100.1, 100.5, float("nan")):
            self.app.handle_vision({"type":"pose", "timestamp":stamp, "pose":[80]*6, "raw":[12]*6, "trusted_right":True})
        self.assertEqual(self.app.gate.target, [24.]*6)
        self.app.handle_vision({"type":"pose", "timestamp":100.3, "pose":[35]*6, "raw":[12]*6, "trusted_right":True})
        self.app.handle_vision({"type":"pose", "timestamp":100.2, "pose":[80]*6, "raw":[12]*6})
        self.assertEqual(self.app.gate.target, [35.]*6)

    def test_output_precedes_camera_preview_work(self):
        order = []
        self.app.vision_events.put_nowait({"type":"frame"})
        self.app.handle_vision = lambda event:order.append("preview")
        self.app.gate.tick = lambda now:order.append("control")
        self.app.tick()
        self.assertEqual(order, ["control", "preview"])

    def test_switch_to_manual_cancels_old_trajectory(self):
        self.app.player.start(self._action(), self.app.gate.current, 100.0)
        self.app.was_playing = True
        self.app.gate.set_target([80] * 6, "动作播放")
        self.app.slider_pose = mock.Mock(return_value=[35] * 6)
        self.app.apply_sliders()
        self.assertFalse(self.app.player.running)
        self.assertFalse(self.app.was_playing)
        self.assertEqual(self.app.gate.target, [35.0] * 6)
        self.app.transport.stop.assert_called()
        self.clock.return_value = 100.1
        self.app.tick()
        self.assertEqual(self.app.gate.target, [35.0] * 6)
        self.assertEqual(self.app.gate.owner, "手动调节")

    def _setup_manual_mode(self, live=False):
        self.app.live=SimpleNamespace(get=lambda:live)
        self.app._updating_sliders=False
        self.app._manual_preview=False
        self.app.slider_labels=[mock.Mock() for _ in range(6)]
        self.app.slider_pose=mock.Mock(return_value=[60.0]*6)
        self.app.set_sliders.side_effect=lambda pose:setattr(self.app.slider_pose,'return_value',list(pose))

    def test_preview_drag_changes_model_without_sending_until_apply(self):
        self._setup_manual_mode()
        self.app.on_slider(2,60)
        self.assertEqual(self.app.gate.target,[24.0]*6)
        self.app.tick()
        self.app.hand_view.draw.assert_called_with([60.0]*6)
        self.app.transport.set_pose.assert_not_called()
        self.app.apply_sliders()
        self.clock.return_value=100.1
        self.app.tick()
        self.app.transport.set_pose.assert_called()

    def test_live_drag_sends_and_eventually_reaches_final_sample(self):
        self._setup_manual_mode(True)
        self.app.on_slider(2,60)
        self.app.slider_pose.return_value=[73.0]*6
        self.app.on_slider(2,73)
        for i in range(1,61):
            self.clock.return_value=100+i*.025
            self.app.tick()
        expected=[24.0,24.0,73.0,24.0,24.0,24.0]
        self.assertEqual(self.app.gate.target,expected)
        self.assertEqual(self.app.gate.current,expected)
        self.assertEqual(self.app.transport.set_pose.call_args.args[0],expected)
        self.app.hand_view.draw.assert_called_with(expected)

    def test_mode_switch_never_sends_edited_preview_and_cancel_live(self):
        self._setup_manual_mode()
        self.app.on_slider(2,60)
        self.app.live=SimpleNamespace(get=lambda:True)
        self.app.change_manual_mode()
        self.assertEqual(self.app.gate.target,[24.0]*6)
        self.app.set_sliders.assert_called_with([24.0]*6)
        self.app.transport.set_pose.assert_not_called()
        self.app.on_slider(2,60)
        self.assertEqual(self.app.gate.target,[24.0,24.0,60.0,24.0,24.0,24.0])
        self.app.live=SimpleNamespace(get=lambda:False)
        self.app.change_manual_mode()
        self.assertEqual(self.app.gate.target,self.app.gate.current)
        self.app.transport.stop.assert_called_once()

    def test_live_drag_without_enabled_output_only_previews(self):
        self._setup_manual_mode(True)
        self.app.gate.arm(False)
        self.app.on_slider(2,60)
        self.app.tick()
        self.app.hand_view.draw.assert_called_with([60.0]*6)
        self.app.transport.set_pose.assert_not_called()
        self.assertEqual(self.app.gate.target,[24.0]*6)

    def test_arming_keeps_prepared_preview_without_sending_it(self):
        self._setup_manual_mode()
        self.app.gate.arm(False)
        self.app.on_slider(2,60)
        self.app.arm_pending=True
        self.app.handle_transport({'type':'positions','positions':[25]*6})
        self.app.set_sliders.assert_not_called()
        self.assertTrue(self.app.gate.armed)
        self.assertEqual(self.app.gate.target,[25.0]*6)
        self.app.transport.set_pose.assert_not_called()
        self.app.apply_sliders()
        self.assertEqual(self.app.gate.target,[60.0]*6)

    def test_live_arm_replaces_stale_preview_with_measured_positions(self):
        self._setup_manual_mode(True)
        self.app.gate.arm(False)
        self.app.on_slider(2,60)
        self.app.arm_pending=True
        self.app.handle_transport({'type':'positions','positions':[25]*6})
        self.app.set_sliders.assert_called_with([25]*6)
        self.assertFalse(self.app._manual_preview)
        self.assertEqual(self.app.gate.target,[25.0]*6)
        self.app.transport.set_pose.assert_not_called()

    def test_preview_edit_cancels_in_progress_reset(self):
        self._setup_manual_mode()
        self.app.gate.set_target([0]*6,'复位张开')
        self.app.on_slider(2,60)
        self.assertEqual(self.app.gate.target,self.app.gate.current)
        self.app.transport.stop.assert_called_once()

    def test_cancel_does_not_report_natural_completion(self):
        self.app.play(self._action())
        self.clock.return_value = 100.4
        self.app.tick()
        previous_progress = self.app.progress["value"]
        self.assertGreater(previous_progress, 0)
        self.assertLess(previous_progress, 1)
        self.app.stop()
        held = self.app.gate.current.copy()
        self.app.play_label.configure.reset_mock()
        self.clock.return_value = 101.5
        self.app.tick()
        self.assertEqual(self.app.progress["value"], previous_progress)
        self.app.play_label.configure.assert_not_called()
        self.assertEqual(self.app.gate.current, held)
        self.assertEqual(self.app.gate.target, held)

    def test_natural_completion_keeps_terminal_pose_and_reports_finished(self):
        target = [70.0] * 6
        self.app.play(self._action(target=70))
        # Advance in realistic GUI ticks so the downstream limiter can follow.
        for i in range(1, 61):
            self.clock.return_value = 100 + i * 0.033
            self.app.tick()
        self.assertFalse(self.app.player.running)
        self.assertFalse(self.app.was_playing)
        self.assertEqual(self.app.progress["value"], 1)
        self.app.play_label.configure.assert_called_with(text="演示结束 · 保持最后姿态")
        self.assertEqual(self.app.gate.target, target)
        self.assertEqual(self.app.gate.current, target)
        calls_before = self.app.transport.set_pose.call_count
        self.clock.return_value = 105
        self.app.tick()
        self.assertEqual(self.app.gate.current, target)
        self.assertEqual(self.app.transport.set_pose.call_count, calls_before)

    def test_finished_recording_includes_last_issued_pose_and_real_timing(self):
        self._start_recording()
        self.app.finish_record()
        self.assertFalse(self.app.recording)
        self.assertIsNone(self.app.pending_record)
        saved = [g for g in self.app.library.gestures() if g.category == "录制动作"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].frames[-1].pose, (42.0,) * 6)
        self.assertAlmostEqual(saved[0].duration, 0.4)
        player = Playback()
        player.start(saved[0], [24] * 6, 0)
        self.assertEqual(player.tick(player.duration), (42.0,) * 6)
        self.assertIsNone(player.tick(10))
        self.assertEqual(player.current_pose, (42.0,) * 6)

    def test_failed_recording_can_be_saved_again_without_rerecording(self):
        self._start_recording()
        original_save = self.app.library.save
        self.app.library.save = mock.Mock(side_effect=OSError("暂时无法写入"))
        self.app.finish_record()
        pending = self.app.pending_record
        self.assertIsNotNone(pending)
        self.app.library.save = original_save
        self.clock.return_value = 110
        self.app.toggle_record()
        self.assertIsNone(self.app.pending_record)
        self.assertFalse(self.app.recording)
        self.assertEqual(self.app.library.get(pending.id), pending)
        self.assertAlmostEqual(pending.duration, 0.4)

    def test_stale_hand_tracking_cancels_following_and_preserves_final_record_pose(self):
        self._start_recording()
        self.app.latest_vision = 96.0
        self.app.tick()
        self.assertFalse(self.app.following)
        self.assertFalse(self.app.recording)
        self.assertEqual(self.app.gate.current, [42.0] * 6)
        self.assertEqual(self.app.gate.target, [42.0] * 6)
        saved = [g for g in self.app.library.gestures() if g.category == "录制动作"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].frames[-1].pose, (42.0,) * 6)
        self.app.transport.stop.assert_called()

    def test_short_loss_holds_without_disconnect_or_ending_recording(self):
        self._start_recording()
        self.app.latest_vision=99.5
        self.app.tick()
        self.assertTrue(self.app.following)
        self.assertTrue(self.app.recording)
        self.assertTrue(self.app.gate.armed)
        self.assertTrue(self.app._vision_waiting)
        self.assertEqual(self.app.gate.target,self.app.gate.current)
        self.app.transport.stop.assert_called_once()
        self.app.transport.close.assert_not_called()
        self.clock.return_value=100.5
        self.app.tick()
        self.app.transport.stop.assert_called_once()

    def test_short_loss_recovery_blends_from_hold_then_reaches_new_pose(self):
        self.app.worker=SimpleNamespace(running=True)
        self.app.following=True
        self.app.latest_vision=99.5
        self.app.tick()
        held=self.app.gate.current[:]
        def pose(stamp):
            self.clock.return_value=stamp
            self.app.handle_vision({'type':'pose','pose':[80]*6,'raw':[20]*6,'timestamp':stamp})
        pose(100.05)
        self.assertTrue(self.app.following)
        self.assertFalse(self.app._vision_waiting)
        self.assertEqual(self.app.gate.target,held)
        pose(100.2)
        self.assertTrue(all(a<b<80 for a,b in zip(held,self.app.gate.target)))
        pose(100.5)
        self.assertEqual(self.app.gate.target,[80]*6)
        self.assertIsNone(self.app._vision_resume)

    def test_late_recovery_cannot_bypass_timeout_before_watchdog_tick(self):
        self.app.worker=SimpleNamespace(running=True)
        self.app.following=True
        self.app.latest_vision=96
        self.app.handle_vision({'type':'pose','pose':[80]*6,'raw':[20]*6,'timestamp':100})
        self.assertFalse(self.app.following)
        self.assertEqual(self.app.gate.target,[24]*6)

    def test_bridge_timeout_holds_last_published_pose_until_a_fresh_drag(self):
        self.app.live = SimpleNamespace(get=lambda: True)
        self.app._updating_sliders = False
        self.app.slider_labels = [mock.Mock() for _ in range(6)]
        self.app.slider_pose = mock.Mock(return_value=[80] * 6)
        self.app.play(self._action())
        self.app.gate.set_target([80] * 6, '动作播放')
        held = [29, 36, 31.5, 22, 17, 33]
        expired = {'type': 'motion_stopped', 'reason': 'source_timeout',
                   'version': 7, 'recovery_id': 2, 'applied': held}
        self.app.transport.recovery_id = 2
        self.app.handle_transport(expired)
        self.assertTrue(self.app.gate.connected)
        self.assertTrue(self.app.gate.armed)
        self.assertNotIn(mock.call(False), self.app.armed.set.call_args_list)
        self.assertFalse(self.app.player.running)
        self.assertEqual(self.app.gate.current, held)
        self.assertEqual(self.app.gate.target, held)
        self.clock.return_value = 101.0
        self.app.tick()
        self.app.transport.set_pose.assert_not_called()

        measured = [27, 35, 33, 21, 18, 31]
        readback = {'type': 'positions', 'recovery_id': 2, 'positions': measured}
        self.app.handle_transport(readback)
        self.app.transport.finish_recovery.assert_called_once_with(2)
        self.app.transport.recovery_id = None
        self.assertEqual(self.app.gate.current, measured)
        self.assertEqual(self.app.gate.target, measured)
        self.app.transport.set_pose.assert_not_called()
        self.app.on_slider(2, 65)
        self.clock.return_value = 101.1
        self.app.tick()
        target = measured.copy()
        target[2] = 65
        self.assertEqual(self.app.gate.target, target)
        sent = self.app.transport.set_pose.call_args.args[0]
        self.assertGreater(sent[2], measured[2])
        self.assertEqual(sent[:2] + sent[3:], measured[:2] + measured[3:])
        self.app.handle_transport(expired)
        self.app.handle_transport(readback)
        self.app.handle_transport(dict(expired, recovery_id=1))
        self.app.handle_transport(dict(readback, recovery_id=1))
        self.assertEqual(self.app.gate.target, target)
        self.assertEqual(self.app.gate.current, sent)

    def test_ui_timeout_preserves_recording_and_only_resumes_from_fresh_camera_frames(self):
        self._start_recording()
        self.app.worker = SimpleNamespace(running=True)
        self.app.latest_vision = 100.4
        held = self.app.gate.current.copy()

        def camera_frame(now, captured_at):
            self.clock.return_value = now
            self.app.handle_vision({'type': 'pose', 'pose': [78] * 6, 'raw': [18] * 6,
                                    'timestamp': captured_at})
            self.app.tick()

        self.app.transport.recovery_id = 3
        self.app.handle_transport({'type': 'motion_stopped', 'reason': 'ui_timeout',
                                   'recovery_id': 3})
        self.assertTrue(self.app.gate.connected)
        self.assertTrue(self.app.gate.armed)
        self.assertTrue(self.app.following)
        self.assertTrue(self.app.recording)
        camera_frame(100.45, 100.44)
        self.assertEqual(self.app.gate.current, held)
        self.assertEqual(self.app.gate.target, held)
        measured = [41] * 6
        self.clock.return_value = 100.5
        self.app.handle_transport({'type': 'positions', 'recovery_id': 3, 'positions': measured})
        self.app.transport.recovery_id = None
        # This recent frame was queued before readback completed.
        camera_frame(100.53, 100.49)
        self.assertEqual(self.app.gate.target, measured)
        camera_frame(100.55, 100.55)
        self.assertEqual(self.app.gate.current, measured)
        self.app.transport.set_pose.assert_not_called()
        camera_frame(100.68, 100.68)
        self.assertTrue(all(41 < value < 78 for value in self.app.gate.target))
        self.app.transport.set_pose.assert_called()
        camera_frame(100.94, 100.94)
        self.assertEqual(self.app.gate.target, [78] * 6)
        self.assertTrue(self.app.following)
        self.assertTrue(self.app.recording)

    def test_late_timeout_keeps_manually_disabled_output_off(self):
        self.app.transport.recovery_id = 7
        self.app.handle_transport({'type': 'motion_stopped', 'reason': 'source_timeout',
                                   'recovery_id': 7, 'applied': [31.5] * 6})
        self.app.armed.get.return_value = False
        self.app.toggle_arm()
        self.assertFalse(self.app.gate.armed)
        self.assertEqual(self.app.gate.recovery_id, 7)
        self.app.handle_transport({'type': 'motion_stopped', 'reason': 'source_timeout',
                                   'recovery_id': 7, 'applied': [31.5] * 6})
        self.app.handle_transport({'type': 'positions', 'recovery_id': 7, 'positions': [32] * 6})
        self.app.transport.finish_recovery.assert_called_once_with(7)
        self.app.transport.recovery_id = None
        self.assertIsNone(self.app.gate.recovery_id)
        self.assertEqual(self.app.gate.target, [32] * 6)
        self.assertTrue(self.app.gate.connected)
        self.assertFalse(self.app.gate.armed)
        self.app.tick()
        self.app.transport.set_pose.assert_not_called()

    def test_legacy_timeout_without_readback_id_holds_without_replaying(self):
        self.app.gate.set_target([75] * 6, '手动调节')
        self.app.handle_transport({'type': 'motion_stopped', 'reason': 'ui_timeout'})
        self.app.tick()
        self.assertTrue(self.app.gate.armed)
        self.assertEqual(self.app.gate.target, [24] * 6)
        self.app.transport.set_pose.assert_not_called()

    def test_late_timeout_after_connection_or_hardware_failure_cannot_enable_output(self):
        for kind in ('error', 'disconnected'):
            with self.subTest(kind=kind):
                self.app.handle_transport({'type': 'ready', 'positions': [24] * 6})
                self.app.gate.arm(True)
                self.app.transport.recovery_id = 8
                self.app.handle_transport({'type': 'motion_stopped', 'reason': 'ui_timeout',
                                           'recovery_id': 8})
                self.app.handle_transport({'type': kind, 'message': '设备连接异常'})
                self.app.transport.recovery_id = None
                readback = {'type': 'positions', 'recovery_id': 8, 'positions': [31] * 6}
                self.app.handle_transport(readback)
                self.assertFalse(self.app.gate.connected)
                self.assertFalse(self.app.gate.armed)
                self.app.handle_transport({'type': 'ready', 'positions': [13] * 6})
                self.app.handle_transport(readback)
                self.assertEqual(self.app.gate.current, [13] * 6)
                self.assertFalse(self.app.gate.armed)
                self.app.tick()
                self.app.transport.set_pose.assert_not_called()

    def test_repeated_manual_drag_does_not_restart_motion_source(self):
        self.app.slider_pose=mock.Mock(return_value=[60]*6)
        self.app.gate.set_target([55]*6,'手动调节')
        with mock.patch.object(self.app,'clear_source',wraps=self.app.clear_source) as reset:
            self.app.apply_sliders()
            self.app.slider_pose.return_value=[63]*6
            self.app.apply_sliders()
            reset.assert_not_called()
        self.assertEqual(self.app.gate.target,[63]*6)

    def test_last_pose_reaches_sliders_between_preview_redraws(self):
        self.app.play(self._action(target=70))
        end=100+self.app.player.duration
        self.app._last_draw=end
        self.clock.return_value=end
        self.app.tick()
        self.app.set_sliders.assert_called_with((70.0,)*6)


if __name__ == "__main__":
    unittest.main()
