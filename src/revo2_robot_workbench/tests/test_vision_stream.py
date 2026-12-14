"""Synthetic vision inputs only. No camera or device I/O."""
import queue
import unittest

import numpy as np

from vision import Mapper
from vision_stream import LatestVisionEvents, VisionRates


class VisionStreamTests(unittest.TestCase):
    def test_slow_consumer_keeps_latest_pair_and_error_wins(self):
        events = LatestVisionEvents()
        for i in range(100):
            for kind in ("pose", "frame"):
                events.put_nowait({"type":kind, "timestamp":i})
        self.assertEqual(events.qsize(), 2)
        self.assertEqual(events.get_nowait(), {"type":"pose", "timestamp":99})
        self.assertEqual(events.get_nowait(), {"type":"frame", "timestamp":99})
        events.put_nowait({"type":"pose"})
        events.put_nowait({"type":"status", "tracking":False})
        self.assertEqual(events.get_nowait()["type"], "status")
        with self.assertRaises(queue.Empty):
            events.get_nowait()
        events.put_nowait({"type":"frame"})
        events.put_nowait({"type":"error"})
        events.put_nowait({"type":"status"})
        self.assertEqual(events.get_nowait()["type"], "error")

    def test_diagnostics_expire_during_stalls_and_when_disarmed(self):
        rates = VisionRates()
        rates.frame({"timestamp":10., "fps":30., "inference_ms":17.3})
        rates.output({"hz":49.8}, 10.)
        text, stale = rates.describe(10.04, True)
        self.assertFalse(stale)
        for field in ("30.0 帧/秒", "推理 17 ms", "帧龄 40 ms", "49.8 Hz"):
            self.assertIn(field, text)
        self.assertNotIn("49.8", rates.describe(10.1, False)[0])
        text, stale = rates.describe(12.5, True)
        self.assertTrue(stale)
        self.assertNotIn("49.8", text)
        self.assertNotIn("30.0", text)

    def test_faster_motion_and_less_rest_noise_on_different_axes(self):
        fixed, adaptive = Mapper(smooth_seconds=.065), Mapper()
        history = [[], []]
        for i in range(20):
            target = np.array([12., 18., i*4., 45.+.75*(-1)**i, 10., 20.])
            raw = Mapper.DEFAULT_OPEN + Mapper.DEFAULT_SPAN * target / 100.
            for buf, mapper in zip(history, (fixed, adaptive)):
                buf.append(mapper.map(raw, i/30))
        baseline, result = (np.array(buf) for buf in history)
        self.assertLess(abs(target[2] - result[-1, 2]), abs(target[2] - baseline[-1, 2]))
        self.assertLess(np.std(result[8:, 3]), np.std(baseline[8:, 3]))
        self.assertLessEqual(np.max(np.abs(np.diff(result, axis=0))), adaptive.max_speed/30 + .001)
        adaptive.reset_filter()
        self.assertEqual(adaptive.map(Mapper.DEFAULT_OPEN, 10.), [0.]*6)
