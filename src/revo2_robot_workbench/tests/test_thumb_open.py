"""Exercise the same observation -> mapping path as CameraWorker without a camera."""
import unittest
import numpy as np

from test_vision import hand
from vision import Mapper, extract_metrics


def sample(mapper, points, t=0., previous=None):
    diagnostics = {}
    raw = extract_metrics(points, previous_opposition=previous, diagnostics=diagnostics)
    return mapper.map(raw, t, thumb=diagnostics['thumb'],
                      hold_opposition=not diagnostics['calibration_valid'])


def personal():
    m = Mapper()
    m.calibrate('open', [40, 12, 8, 8, 8, 8])
    m.calibrate('fist', [65, 38, 79, 80, 81, 78])
    m.calibrate('thumb_in', [75, 13, 8, 8, 8, 8])
    return m


class ThumbOpenTests(unittest.TestCase):
    def test_short_base_alone_must_not_close_an_outstretched_thumb(self):
        p = hand(thumb_angle=66)
        # The distal thumb extends farther out than the short noisy base.
        p[3] = p[2] + [.021, .015, .001]
        p[4] = p[3] + [.018, .012, .001]
        self.assertGreater(extract_metrics(p)[0], 60)
        for matrix in (np.eye(3), np.diag([-1, 1, 1]), np.array([[0,0,-1],[1,0,0],[0,-1,0]])):
            for m in (Mapper(), personal()):
                self.assertEqual(sample(m, (p @ matrix)*1.17 + [.2,.3,-.1])[:2], [0.,0.])

    def test_outward_thumb_with_bent_fingers_and_intentional_opposition(self):
        self.assertEqual(sample(personal(), hand(thumb_angle=64, finger_flex=65))[:2], [0.,0.])
        sideways = sample(personal(), hand(thumb_angle=110))
        self.assertEqual(sideways, [100.,0.,0.,0.,0.,0.])
        bent = sample(personal(), hand(thumb_angle=35, thumb_flex=55, thumb_ip=40))
        self.assertEqual(bent[:2], [0.,100.])
        self.assertGreater(sample(Mapper(), hand(thumb_angle=85))[0], 60)

    def test_continuous_return_to_zero_respects_speed_limit(self):
        m = personal()
        start = sample(m, hand(thumb_angle=107, thumb_flex=55, thumb_ip=37))
        self.assertEqual(start[:2], [100.,100.])
        frames = [start] + [sample(m, hand(thumb_angle=64), i/30.) for i in range(1, 81)]
        diff = np.diff(np.array(frames)[:, :2], axis=0)
        self.assertTrue(np.all(diff <= 0))
        self.assertLessEqual(-diff.min(), m.max_speed/30. + .001)
        self.assertTrue(all(v < .015 for v in frames[-1][:2]))

    def test_occlusion_does_not_reapply_the_uncorrected_angle(self):
        m = personal()
        self.assertEqual(sample(m, hand(thumb_angle=65))[0], 0.)
        p = hand(finger_flex=60)
        p[2:5] = p[1] + np.array([[0,0,.028],[0,0,.053],[0,0,.073]])
        pose = sample(m, p, .04, previous=65.)
        self.assertEqual(pose[0], 0.)
        self.assertGreater(pose[3], 0.)

    def test_small_jitter_near_personal_open_and_wrapped_median(self):
        m = personal()
        self.assertEqual(m.map([44,16,8,8,8,8])[:2], [0.,0.])
        m.calibrate('open', [[179, 5, 5, 5, 5, 5], [-179, 5, 5, 5, 5, 5]])
        self.assertEqual(abs(m.samples['open'][0]), 180.)
