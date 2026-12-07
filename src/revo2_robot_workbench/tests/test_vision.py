import json
import math
import queue
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from vision import CHANNELS, CameraWorker, Mapper, extract_metrics, select_right_hand


def hand(thumb_angle=35, thumb_flex=0, thumb_ip=0, finger_flex=0):
    """Synthetic metric hand in metres with independently articulated thumb."""
    points = np.zeros((21, 3))
    for x, start in zip((.03, .01, -.01, -.03), (5, 9, 13, 17)):
        points[start] = [x, .08, 0]
        for length, joint, factor in zip((.035, .025, .02), range(start + 1, start + 4), (1, 2, 2.5)):
            angle = math.radians(finger_flex * factor)
            points[joint] = points[joint - 1] + [0, length * math.cos(angle), length * math.sin(angle)]
    angle = math.radians(thumb_angle)
    base = np.array([math.cos(angle), math.sin(angle), 0.0])
    normal = np.array([0.0, 0.0, 1.0])
    points[1] = [.025, .025, 0]
    points[2] = points[1] + .028 * base
    for length, joint, flex in ((.025, 3, thumb_flex), (.02, 4, thumb_flex + thumb_ip)):
        bend = math.radians(flex)
        points[joint] = points[joint - 1] + length * (math.cos(bend) * base + math.sin(bend) * normal)
    return points


class ExtractorTests(unittest.TestCase):
    def test_command_order_is_aux_before_flex(self):
        self.assertEqual(CHANNELS[:2], ("thumb_opposition", "thumb_flex"))

    def test_straight_thumb_stays_straight_while_moving_sideways(self):
        opened = extract_metrics(hand(thumb_angle=35))
        sideways = extract_metrics(hand(thumb_angle=110))
        self.assertAlmostEqual(opened[0], 35, places=6)
        self.assertAlmostEqual(sideways[0], 110, places=6)
        self.assertLess(opened[1], .001)
        self.assertLess(sideways[1], .001)
        self.assertTrue(np.allclose(opened[2:], sideways[2:]))

    def test_bending_thumb_does_not_change_opposition(self):
        opened = extract_metrics(hand())
        bent = extract_metrics(hand(thumb_flex=55, thumb_ip=40))
        self.assertAlmostEqual(opened[0], bent[0], places=6)
        self.assertAlmostEqual(bent[1], .55 * 55 + .45 * 40, places=6)

    def test_four_fingers_flex(self):
        metrics = extract_metrics(hand(finger_flex=60))
        self.assertTrue(all(value > 50 for value in metrics[2:]))
        self.assertLess(metrics[1], .001)

    def test_rotation_translation_scale_and_mirror_invariance(self):
        points = hand(thumb_angle=85, thumb_flex=45, thumb_ip=30, finger_flex=45)
        expected = extract_metrics(points)
        angle = 1.15
        rotation = np.array([[math.cos(angle), 0, math.sin(angle)], [0, 1, 0],
                             [-math.sin(angle), 0, math.cos(angle)]])
        moved = points @ rotation.T * 1.3 + [.3, -.2, 2.0]
        self.assertTrue(np.allclose(expected, extract_metrics(moved), atol=1e-5))
        mirrored = points * [-1, 1, 1]
        self.assertTrue(np.allclose(expected, extract_metrics(mirrored), atol=1e-5))

    def test_invalid_geometry_rejected(self):
        with self.assertRaises(ValueError):
            extract_metrics(np.zeros((21, 3)))
        points = hand()
        points[8] = [float("nan"), 0, 0]
        with self.assertRaises(ValueError):
            extract_metrics(points)

    def test_palm_diagonal_can_be_longer_than_finger_bone(self):
        points = hand()
        points[5:, 1] += .08
        self.assertEqual(len(extract_metrics(points)), 6)


class CalibrationTests(unittest.TestCase):
    def calibrated_mapper(self):
        mapper = Mapper(smooth_seconds=0, max_speed=100000)
        mapper.calibrate("open", [35, 0, 0, 0, 0, 0])
        mapper.calibrate("fist", [70, 70, 85, 85, 85, 85])
        mapper.calibrate("thumb_in", [110, 0, 0, 0, 0, 0])
        return mapper

    def test_three_anchors_decouple_thumb_axes(self):
        mapper = self.calibrated_mapper()
        self.assertTrue(mapper.calibrated)
        self.assertEqual(mapper.map([35, 0, 0, 0, 0, 0], 1), [0.0] * 6)
        self.assertEqual(mapper.map([110, 0, 0, 0, 0, 0], 2), [100.0, 0, 0, 0, 0, 0])
        self.assertEqual(mapper.map([35, 70, 85, 85, 85, 85], 3), [0, 100.0, 100, 100, 100, 100])

    def test_neutral_calibration_removes_natural_thumb_bend(self):
        mapper = Mapper()
        mapper.calibrate("open", [42, 18, 3, 6, 4, 5])
        self.assertEqual(mapper.map([42, 18, 3, 6, 4, 5]), [0.0] * 6)

    def test_reverse_opposition_and_angle_wrap(self):
        mapper = Mapper(smooth_seconds=0)
        mapper.calibrate("open", [175, 0, 0, 0, 0, 0])
        mapper.calibrate("thumb_in", [-140, 0, 0, 0, 0, 0])
        self.assertEqual(mapper.map([-140, 0, 0, 0, 0, 0])[0], 100.0)
        mapper = Mapper()
        mapper.calibrate("open", [100, 0, 0, 0, 0, 0])
        mapper.calibrate("thumb_in", [25, 0, 0, 0, 0, 0])
        self.assertEqual(mapper.map([25, 0, 0, 0, 0, 0])[0], 100.0)

    def test_low_range_and_nonfinite_calibration_rejected(self):
        mapper = Mapper()
        with self.assertRaises(ValueError):
            mapper.calibrate("fist", [100] * 6)
        mapper.calibrate("open", [0] * 6)
        with self.assertRaises(ValueError):
            mapper.calibrate("fist", [3] * 6)
        with self.assertRaises(ValueError):
            mapper.calibrate("thumb_in", [float("nan")] * 6)

    def test_slew_limit_survives_long_tracking_loss(self):
        mapper = Mapper(smooth_seconds=0, max_speed=100)
        mapper.map(Mapper.DEFAULT_OPEN, timestamp=1.0)
        result = mapper.map(Mapper.DEFAULT_OPEN + Mapper.DEFAULT_SPAN, timestamp=20)
        self.assertEqual(result, [10.0] * 6)

    def test_json_roundtrip_and_schema_validation(self):
        mapper = self.calibrated_mapper()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "视觉校准.json"
            mapper.save(path)
            restored = Mapper(path)
            self.assertEqual(restored.samples, mapper.samples)
            self.assertTrue(restored.calibrated)
            data = json.loads(path.read_text(encoding="utf-8"))
            data["channels"][0], data["channels"][1] = data["channels"][1], data["channels"][0]
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                restored.load()
            self.assertEqual(restored.samples, mapper.samples)


class CameraContractTests(unittest.TestCase):
    def test_inference_is_unmirrored_but_preview_is_mirrored(self):
        import cv2
        import mediapipe as mp
        events = queue.Queue()
        model_dir = tempfile.TemporaryDirectory()
        self.addCleanup(model_dir.cleanup)
        model_path = Path(model_dir.name) / "mock.task"
        model_path.write_bytes(b"mock model; detector is patched")
        worker = CameraWorker(events, model_path=model_path, mirror=True)
        bgr = np.zeros((40, 60, 3), dtype=np.uint8)
        bgr[:, :20] = [0, 0, 255]
        bgr[:, 40:] = [255, 0, 0]
        capture = mock.Mock()
        capture.isOpened.return_value = True
        capture.read.return_value = (True, bgr)
        inferred = []

        def detect(image, timestamp):
            inferred.append(image.numpy_view().copy())
            return SimpleNamespace(handedness=[], hand_world_landmarks=[], hand_landmarks=[])

        detector = mock.Mock()
        detector.detect_for_video.side_effect = detect
        frame = None
        with mock.patch.object(cv2, "VideoCapture", return_value=capture), \
                mock.patch.object(mp.tasks.vision.HandLandmarker, "create_from_options", return_value=detector):
            worker.start()
            try:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    event = events.get(timeout=2)
                    if event["type"] == "frame":
                        frame = event
                        break
            finally:
                worker.stop()
        self.assertIsNotNone(frame)
        self.assertEqual(inferred[0][20, 0].tolist(), [255, 0, 0])
        self.assertEqual(frame["rgb"][20, 0].tolist(), [0, 0, 255])
        self.assertIsNone(frame["pose"])
        self.assertFalse(frame["tracking"])
        capture.release.assert_called_once()

    def test_only_confident_right_is_selected(self):
        landmarks = [SimpleNamespace(x=.5, y=.5) for _ in range(21)]
        result = SimpleNamespace(
            handedness=[[SimpleNamespace(category_name="Left", score=.99)],
                        [SimpleNamespace(category_name="Right", score=.74)]],
            hand_world_landmarks=[hand(), hand()], hand_landmarks=[landmarks, landmarks])
        self.assertIsNone(select_right_hand(result))
        result.handedness[1][0].score = .96
        self.assertEqual(select_right_hand(result), (1, .96))

    def test_missing_model_reports_error_without_opening_camera(self):
        events = queue.Queue()
        worker = CameraWorker(events, model_path="missing/hand.task")
        self.assertFalse(worker.running)
        worker.start()
        deadline = time.monotonic() + 2
        while worker.running and time.monotonic() < deadline:
            time.sleep(.01)
        worker.stop()
        emitted = []
        while not events.empty():
            emitted.append(events.get_nowait())
        self.assertTrue(any(event["type"] == "error" for event in emitted))
        self.assertFalse(any(event["type"] == "pose" for event in emitted))


if __name__ == "__main__":
    unittest.main()
