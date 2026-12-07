import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from motion import Frame, Gesture, Library, OPEN_POSE, Playback, Recorder, builtin_gestures


def gesture(pose, duration=1.0, key="user.test"):
    return Gesture(key, "测试手势", "我的手势", "", [Frame(pose, duration)])


class GestureValidationTests(unittest.TestCase):
    def test_invalid_motor_values_are_rejected(self):
        for invalid in [[0] * 5, [0] * 7, [-1] * 6, [101] * 6,
                        [float("nan")] * 6, [float("inf")] * 6, [True] * 6,
                        ["30"] * 6, None]:
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    Frame(invalid, 1)

    def test_invalid_times_are_rejected(self):
        for invalid in [-1, 301, float("nan"), float("inf"), True, "1"]:
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    Frame(OPEN_POSE, invalid)

    def test_builtins_include_static_and_long_demonstrations(self):
        actions = builtin_gestures()
        self.assertGreaterEqual(sum(g.is_static for g in actions), 10)
        self.assertGreaterEqual(sum(not g.is_static for g in actions), 8)
        self.assertEqual(len({g.id for g in actions}), len(actions))
        for action in actions:
            self.assertEqual(Gesture.from_dict(action.to_dict()), action)
        wave = next(g for g in actions if g.id == "builtin.wave")
        playback = Playback()
        playback.start(wave, OPEN_POSE, 0)
        self.assertGreaterEqual(playback.duration, 6)
        self.assertLessEqual(playback.duration, 8.01)


class PlaybackTests(unittest.TestCase):
    def test_fist_holds_after_completion_without_reset(self):
        fist = next(g for g in builtin_gestures() if g.id == "builtin.fist")
        playback = Playback()
        playback.start(fist, OPEN_POSE, 0)
        final = playback.tick(playback.duration)
        self.assertEqual(final, fist.frames[-1].pose)
        self.assertFalse(playback.running)
        self.assertEqual(playback.progress, 1)
        self.assertIsNone(playback.tick(100))
        self.assertEqual(playback.current_pose, fist.frames[-1].pose)
        self.assertGreater(playback.current_pose[2], 70)

    def test_interpolation_and_rate_limit(self):
        playback = Playback(max_rate=50)
        playback.start(gesture([100] * 6, 0.1), OPEN_POSE, 0, speed=2)
        # A smooth start/stop peaks at 1.5 times its mean speed, so the old
        # distance/rate duration alone did not enforce a peak speed limit.
        self.assertEqual(playback.duration, 3)
        self.assertEqual(playback.tick(0.75), (15.625,) * 6)
        self.assertEqual(playback.tick(1.5), (50.0,) * 6)
        self.assertEqual(playback.tick(3.0), (100.0,) * 6)

    def test_start_cancels_old_playback(self):
        playback = Playback()
        playback.start(gesture([60] * 6), OPEN_POSE, 0)
        intermediate = playback.tick(0.5)
        playback.start(gesture([0] * 6, key="user.new"), intermediate, 0.5)
        self.assertEqual(playback.tick(1.5), OPEN_POSE)
        self.assertIsNone(playback.tick(4))
        self.assertEqual(playback.current_pose, OPEN_POSE)

    def test_stop_holds_last_target(self):
        playback = Playback()
        playback.start(gesture([60] * 6), OPEN_POSE, 0)
        intermediate = playback.tick(0.5)
        self.assertEqual(playback.stop(), intermediate)
        self.assertFalse(playback.running)
        self.assertIsNone(playback.tick(100))
        self.assertEqual(playback.current_pose, intermediate)

    def test_pause_does_not_consume_trajectory_time(self):
        playback = Playback()
        playback.start(gesture([60] * 6), OPEN_POSE, 0)
        intermediate = playback.tick(0.5)
        self.assertEqual(playback.pause(), intermediate)
        self.assertIsNone(playback.tick(20))
        playback.resume(20)
        self.assertEqual(playback.tick(20.25), (50.625,) * 6)
        self.assertEqual(playback.tick(20.5), (60.0,) * 6)

    def test_playlist_and_zero_duration_anchors_end_at_last_target(self):
        action = Gesture("user.a", "连续动作", "录制", "", [
            Frame(OPEN_POSE, 0), Frame([60] * 6, 1), Frame([60] * 6, 0.5)])
        second = gesture([30] * 6, 1)
        playback = Playback()
        playback.start([action, second], OPEN_POSE, 0)
        self.assertEqual(playback.tick(1.25), (60.0,) * 6)
        self.assertEqual(playback.tick(2), (45.0,) * 6)
        self.assertEqual(playback.tick(2.5), (30.0,) * 6)
        self.assertFalse(playback.running)

    def test_backward_clock_does_not_rewind(self):
        playback = Playback()
        playback.start(gesture([60] * 6), OPEN_POSE, 10)
        previous = playback.tick(10.5)
        self.assertEqual(playback.tick(9), previous)
        self.assertEqual(playback.tick(11), (60.0,) * 6)

    def test_invalid_start_leaves_current_trajectory_intact(self):
        playback = Playback()
        playback.start(gesture([60] * 6), OPEN_POSE, 0)
        playback.tick(0.5)
        with self.assertRaises(ValueError):
            playback.start([], OPEN_POSE, 0.5)
        self.assertTrue(playback.running)
        self.assertEqual(playback.tick(1), (60.0,) * 6)

    def test_dense_samples_have_continuous_nonzero_velocity_at_knots(self):
        action = Gesture("user.dense", "连续采样", "录制", "", [
            Frame([value] * 6, 0.02) for value in range(1, 51)])
        playback = Playback()
        playback.start(action, OPEN_POSE, 0)
        epsilon = 0.00001
        before = playback.tick(0.5 - epsilon)[2]
        knot = playback.tick(0.5)[2]
        after = playback.tick(0.5 + epsilon)[2]
        velocity_left = (knot - before) / epsilon
        velocity_right = (after - knot) / epsilon
        self.assertAlmostEqual(velocity_left, 50, places=3)
        self.assertAlmostEqual(velocity_right, velocity_left, places=3)

    def test_start_and_end_are_smooth_and_holds_stay_exact(self):
        action = Gesture("user.hold", "带停顿", "测试", "", [
            Frame([60] * 6, 1), Frame([60] * 6, 0.6), Frame([20] * 6, 1)])
        playback = Playback()
        playback.start(action, OPEN_POSE, 0)
        epsilon = 0.0001
        self.assertLess(playback.tick(epsilon)[2] / epsilon, 0.1)
        pre_hold = playback.tick(1 - epsilon)[2]
        self.assertLess((60 - pre_hold) / epsilon, 0.1)
        self.assertEqual(playback.tick(1.3), (60.0,) * 6)
        self.assertEqual(playback.tick(1.6), (60.0,) * 6)
        pre_end = playback.tick(2.6 - epsilon)[2]
        self.assertLess((pre_end - 20) / epsilon, 0.1)
        self.assertEqual(playback.tick(2.6), (20.0,) * 6)

    def test_nonuniform_trajectory_does_not_overshoot_and_respects_peak_rate(self):
        action = Gesture("user.varied", "非均匀采样", "测试", "", [
            Frame([10] * 6, 0.3), Frame([90] * 6, 0.02),
            Frame([92] * 6, 0.5), Frame([5] * 6, 0),
            Frame([5] * 6, 0.2), Frame([25] * 6, 0.05)])
        for speed in [0.5, 1, 4, 10]:
            with self.subTest(speed=speed):
                playback = Playback(max_rate=80)
                playback.start(action, OPEN_POSE, 0, speed)
                step = playback.duration / 10000
                previous = OPEN_POSE
                for sample in range(1, 10001):
                    current = playback.tick(sample * step)
                    self.assertGreaterEqual(min(current), 0)
                    self.assertLessEqual(max(current), 92)
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(current, previous)) / step, 80.0001)
                    previous = current
                self.assertEqual(previous, (25.0,) * 6)

    def test_zero_duration_same_pose_finishes_without_dividing_by_zero(self):
        playback = Playback()
        playback.start(gesture(OPEN_POSE, 0), OPEN_POSE, 0)
        self.assertEqual(playback.tick(0), OPEN_POSE)
        self.assertFalse(playback.running)


class DemonstrationTests(unittest.TestCase):
    def setUp(self):
        self.actions = {item.id: item for item in builtin_gestures()}

    def test_wave_is_four_overlapping_cycles_with_forward_or_reverse_phase(self):
        for key, order in [("wave", [2, 3, 4, 5]), ("reverse_wave", [5, 4, 3, 2])]:
            with self.subTest(key=key):
                action = self.actions[f"builtin.{key}"]
                self.assertEqual(len(action.frames), 321)
                self.assertAlmostEqual(action.duration, 6.9)
                self.assertTrue(all(abs(frame.duration - 0.02) < 1e-9 for frame in action.frames[1:]))
                # Inspect a complete, full-amplitude middle cycle; neighboring
                # peaks travel in order, separated by roughly 0.267 seconds.
                samples = [(index * 0.02, frame.pose) for index, frame in enumerate(action.frames)
                           if 2 <= index * 0.02 <= 3.4]
                peaks = [max(samples, key=lambda row: row[1][axis]) for axis in order]
                self.assertTrue(all(59 < peak[1][axis] <= 60 for axis, peak in zip(order, peaks)))
                for earlier, later in zip(peaks, peaks[1:]):
                    self.assertAlmostEqual(later[0] - earlier[0], 1.6 / 6, delta=0.021)
                self.assertTrue(any(sum(value > 35 for value in frame.pose[2:]) >= 2
                                    for frame in action.frames))
                self.assertEqual(action.frames[-1].pose, OPEN_POSE)

    def test_wave_playback_is_continuous_at_dense_knots_and_keeps_final_pose(self):
        playback = Playback()
        playback.start(self.actions["builtin.wave"], OPEN_POSE, 0)
        self.assertAlmostEqual(playback.duration, 6.9)
        epsilon = 0.00001
        before = playback.tick(2.5 - epsilon)[2]
        knot = playback.tick(2.5)[2]
        after = playback.tick(2.5 + epsilon)[2]
        self.assertGreater(abs((knot - before) / epsilon), 100)
        self.assertAlmostEqual((knot - before) / epsilon, (after - knot) / epsilon, delta=0.02)
        self.assertEqual(playback.tick(playback.duration), OPEN_POSE)
        self.assertIsNone(playback.tick(20))
        self.assertEqual(playback.current_pose, OPEN_POSE)

    def test_all_demo_keeps_each_actions_independent_timing(self):
        # A fast, sharply reversing action must not stretch the wave alongside
        # it in the playlist. Match the entry pose, then compare total time and
        # the actual wave trajectory at corresponding timestamps.
        wave = self.actions["builtin.wave"]
        fast = Gesture("user.fast", "快速反向", "测试", "", [
            Frame(OPEN_POSE, 0.01), Frame([100] * 6, 0.01), Frame(OPEN_POSE, 0.01)])
        wave_player, fast_player, all_player = [Playback(max_rate=150) for _ in range(3)]
        wave_player.start(wave, OPEN_POSE, 0)
        fast_player.start(fast, OPEN_POSE, 0)
        all_player.start([fast, wave], OPEN_POSE, 0)
        self.assertAlmostEqual(all_player.duration, fast_player.duration + wave_player.duration)
        for sample in range(101):
            time = wave_player.duration * sample / 100
            expected = wave_player.tick(time)
            actual = all_player.tick(fast_player.duration + time)
            for a, b in zip(expected, actual):
                self.assertAlmostEqual(a, b, places=8)

    def test_wave_entry_from_a_fist_does_not_slow_the_wave_body(self):
        wave = self.actions["builtin.wave"]
        open_player, fist_player = [Playback(max_rate=150) for _ in range(2)]
        open_player.start(wave, OPEN_POSE, 0)
        fist_player.start(wave, [80] * 6, 0)
        # Zero-velocity positioning at 150%/s needs 0.8 s from an 80% fist;
        # the normal open-pose entry holds for 0.5 s. Only that 0.3 s differs.
        self.assertAlmostEqual(fist_player.duration - open_player.duration, 0.3)
        body_duration = open_player.duration - 0.5
        for sample in range(101):
            time = body_duration * sample / 100
            expected = open_player.tick(0.5 + time)
            actual = fist_player.tick(0.8 + time)
            for a, b in zip(expected, actual):
                self.assertAlmostEqual(a, b, places=8)

    def test_numbers_start_with_index_and_close_middle_before_index(self):
        up = self.actions["builtin.countup"]
        down = self.actions["builtin.countdown"]
        self.assertEqual(up.frames[2].pose, self.actions["builtin.point"].frames[0].pose)
        self.assertEqual(up.frames[2].pose[2], 0)
        self.assertGreater(up.frames[2].pose[3], 70)
        self.assertEqual(up.frames[4].pose[2:4], (0, 0))
        self.assertEqual(down.frames[-4].pose[2], 0)
        self.assertGreater(down.frames[-4].pose[3], 70)
        self.assertEqual(down.frames[-1].pose, self.actions["builtin.fist"].frames[0].pose)

    def test_builtins_never_leave_only_the_middle_finger_extended(self):
        playback = Playback()
        playback.start(list(self.actions.values()), OPEN_POSE, 0)
        steps = round(playback.duration / 0.01)
        for sample in range(steps + 1):
            pose = playback.tick(playback.duration * sample / steps)
            isolated_middle = pose[3] < 18 and min(pose[2], pose[4], pose[5]) > 55
            self.assertFalse(isolated_middle, f"{playback.label}: {pose}")

    def test_user_pose_remains_freely_editable(self):
        custom_pose = (0, 0, 80, 0, 80, 80)
        playback = Playback()
        playback.start(gesture(custom_pose), OPEN_POSE, 0)
        self.assertEqual(playback.tick(playback.duration), custom_pose)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "data" / "gestures.json"

    def test_save_reload_edit_delete(self):
        library = Library(self.path)
        action = gesture([23] * 6)
        library.save(action)
        loaded = Library(self.path)
        self.assertIsNone(loaded.error)
        self.assertEqual(loaded.get(action.id), action)
        action.name = "修改名称"
        action.frames[0] = Frame([42] * 6, 2)
        loaded.save(action)
        self.assertEqual(Library(self.path).get(action.id), action)
        loaded.delete(action.id)
        with self.assertRaises(KeyError):
            Library(self.path).get(action.id)

    def test_builtin_override_can_be_reset(self):
        library = Library(self.path)
        original = library.get("builtin.fist")
        edited = library.get("builtin.fist")
        edited.name = "我的握拳"
        library.save(edited)
        self.assertTrue(library.is_overridden(edited.id))
        self.assertEqual(Library(self.path).get(edited.id).name, "我的握拳")
        library.reset(edited.id)
        self.assertEqual(library.get(edited.id), original)
        self.assertFalse(library.is_overridden(edited.id))
        with self.assertRaises(ValueError):
            library.delete(original.id)

    def test_returned_objects_do_not_mutate_library(self):
        library = Library(self.path)
        action = library.get("builtin.fist")
        action.name = "错误改名"
        action.frames.clear()
        self.assertNotEqual(library.get(action.id).name, action.name)
        self.assertEqual(len(library.get(action.id).frames), 1)

    def test_broken_json_preserved_and_saving_blocked(self):
        self.path.parent.mkdir(parents=True)
        broken = b'{"schema_version": 1, incomplete'
        self.path.write_bytes(broken)
        library = Library(self.path)
        self.assertIsNotNone(library.error)
        self.assertGreater(len(library.gestures()), 0)
        with self.assertRaises(RuntimeError):
            library.save(gesture([10] * 6))
        self.assertEqual(self.path.read_bytes(), broken)

    def test_invalid_schema_duplicate_id_and_nan_preserved(self):
        self.path.parent.mkdir(parents=True)
        valid = gesture([10] * 6).to_dict()
        invalid_pose = gesture([10] * 6).to_dict()
        invalid_pose["frames"][0]["pose"][1] = float("nan")
        documents = [
            {"schema_version": 42, "gestures": []},
            {"schema_version": True, "gestures": []},
            {"schema_version": 1, "gestures": [valid, valid]},
            {"schema_version": 1, "gestures": [invalid_pose]},
            {"schema_version": 1, "gestures": "not a list"},
        ]
        for document in documents:
            with self.subTest(document=document):
                text = json.dumps(document)
                self.path.write_text(text, encoding="utf-8")
                library = Library(self.path)
                self.assertIsNotNone(library.error)
                with self.assertRaises(RuntimeError):
                    library.save(gesture([5] * 6))
                self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_atomic_replace_failure_keeps_original_and_memory(self):
        library = Library(self.path)
        original = gesture([10] * 6)
        library.save(original)
        old_bytes = self.path.read_bytes()
        with mock.patch("motion.os.replace", side_effect=OSError("模拟磁盘错误")):
            with self.assertRaises(OSError):
                library.save(gesture([50] * 6))
        self.assertEqual(self.path.read_bytes(), old_bytes)
        self.assertEqual(library.get(original.id), original)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])


class RecorderTests(unittest.TestCase):
    def test_recording_clock_jitter_does_not_reduce_sampling_to_twenty_five_hz(self):
        recorder=Recorder()
        recorder.start([0]*6,0)
        for i in range(1,101):
            recorder.sample([i*.1]*6,i*.02+(.001 if i%2 else 0))
        self.assertEqual(recorder.frame_count,101)
        self.assertAlmostEqual(recorder.frames[-1].pose[0],10)

    def test_real_time_durations_and_last_pose_are_preserved(self):
        recorder = Recorder()
        recorder.start(OPEN_POSE, 10)
        recorder.sample([20] * 6, 10.25)
        recorder.sample([40] * 6, 10.75)
        recorded = recorder.finish("我的录制", 11)
        self.assertFalse(recorder.active)
        self.assertEqual([f.duration for f in recorded.frames], [0, 0.25, 0.5, 0.25])
        self.assertEqual(recorded.frames[-1].pose, (40.0,) * 6)
        self.assertEqual(recorded.duration, 1)
        playback = Playback()
        playback.start(recorded, OPEN_POSE, 0)
        self.assertEqual(playback.tick(playback.duration), (40.0,) * 6)

    def test_latest_throttled_sample_included_when_finished(self):
        recorder = Recorder(min_interval=0.1)
        recorder.start(OPEN_POSE, 0)
        self.assertFalse(recorder.sample([20] * 6, 0.02))
        recorded = recorder.finish("短动作", 0.03)
        self.assertEqual(recorded.frames[-1].pose, (20.0,) * 6)
        self.assertAlmostEqual(recorded.duration, 0.03)

    def test_stationary_recording_is_kept_and_cancel_discards(self):
        recorder = Recorder()
        recorder.start([30] * 6, 0)
        recorded = recorder.finish("保持动作", 2)
        self.assertEqual(recorded.duration, 2)
        self.assertTrue(all(f.pose == (30.0,) * 6 for f in recorded.frames))
        recorder.start(OPEN_POSE, 4)
        recorder.cancel()
        self.assertFalse(recorder.recording)
        self.assertEqual(recorder.frames, [])
        with self.assertRaises(RuntimeError):
            recorder.finish("已取消", 5)

    def test_invalid_sample_does_not_advance_recording(self):
        recorder = Recorder()
        recorder.start(OPEN_POSE, 10)
        with self.assertRaises(ValueError):
            recorder.sample([float("nan")] * 6, 11)
        with self.assertRaises(ValueError):
            recorder.sample([10] * 6, 9)
        self.assertEqual(recorder.frame_count, 1)
        self.assertEqual(recorder.finish("正常结束", 11).frames[-1].pose, OPEN_POSE)

    def test_sampling_limit_reserves_space_for_final_save(self):
        recorder = Recorder()
        with mock.patch("motion.MAX_FRAMES", 4):
            recorder.start(OPEN_POSE, 0)
            recorder.sample([10] * 6, 0.1)
            recorder.sample([20] * 6, 0.2)
            with self.assertRaises(ValueError):
                recorder.sample([30] * 6, 0.3)
            recorded = recorder.finish("达到上限仍能保存", 0.4)
            self.assertEqual(len(recorded.frames), 4)
            self.assertEqual(recorded.frames[-1].pose, (30.0,) * 6)
            self.assertAlmostEqual(recorded.duration, 0.4)


if __name__ == "__main__":
    unittest.main()
