"""Temporal identity and view changes: no camera or robot needed."""
import unittest
from types import SimpleNamespace as NS
import numpy as np

from vision import RightHandTracker, Mapper, extract_metrics
from test_vision import hand


def result(label='Right',score=.95,offset=0):
    points=hand()
    image=[NS(x=float(.5+x*3+offset),y=float(.7-y*3)) for x,y,z in points]
    return NS(handedness=[[NS(category_name=label,score=score)]],
              hand_world_landmarks=[points],hand_landmarks=[image])


class ContinuityTests(unittest.TestCase):
    def test_initial_left_is_never_acquired(self):
        self.assertIsNone(RightHandTracker().select(result('Left'),0))

    def test_two_right_hands_cannot_start_or_reacquire_by_confidence(self):
        tracker=RightHandTracker()
        pair=result(score=.98,offset=-.2)
        other=result(score=.78,offset=.2)
        pair.handedness+=other.handedness
        pair.hand_world_landmarks+=other.hand_world_landmarks
        pair.hand_landmarks+=other.hand_landmarks
        self.assertIsNone(tracker.select(pair,0.))
        self.assertTrue(tracker.ambiguous)
        self.assertIsNotNone(tracker.select(other,.03))
        self.assertFalse(tracker.ambiguous)
        self.assertEqual(tracker.select(pair,.06)[0],1)
        self.assertIsNone(tracker.select(pair,1.))
        self.assertTrue(tracker.ambiguous)

    def test_back_view_lower_confidence_and_brief_label_flip_keep_identity(self):
        tracker=RightHandTracker()
        self.assertEqual(tracker.select(result(),0)[0],0)
        self.assertEqual(tracker.select(result(score=.55,offset=.01),.033)[0],0)
        self.assertEqual(tracker.select(result('Left',offset=.02),.066)[0],0)
        self.assertEqual(tracker.select(result(score=.65,offset=.03),.1)[0],0)

    def test_persistent_left_or_spatial_jump_does_not_inherit_right(self):
        tracker=RightHandTracker();tracker.select(result(),0)
        self.assertIsNone(tracker.select(result(offset=.4),.033))
        self.assertIsNone(tracker.select(result('Left'),.4))
        self.assertIsNone(tracker.select(result('Left'),2))
        self.assertIsNone(tracker.select(result(score=.6),2.1))
        self.assertIsNotNone(tracker.select(result(),2.2))

    def test_crossing_hands_is_ambiguous(self):
        tracker=RightHandTracker();tracker.select(result(),0)
        a,b=result(offset=.01),result('Left',offset=-.01)
        a.handedness+=b.handedness
        a.hand_world_landmarks+=b.hand_world_landmarks
        a.hand_landmarks+=b.hand_landmarks
        self.assertIsNone(tracker.select(a,.03))

    def test_palm_back_and_side_rotation_keep_same_joint_metrics(self):
        points=hand(thumb_angle=80,thumb_flex=35,thumb_ip=25,finger_flex=40)
        expected=extract_metrics(points)
        for angle in (np.pi/2,np.pi,3*np.pi/2):
            c,s=np.cos(angle),np.sin(angle)
            rotation=np.array([[c,0,s],[0,1,0],[-s,0,c]])
            np.testing.assert_allclose(extract_metrics(points@rotation.T),expected,atol=1e-6)

    def test_unobservable_thumb_axis_does_not_discard_visible_fingers(self):
        points=hand(finger_flex=40)
        points[2]=points[1]+[0,0,.028]
        points[3]=points[2]+[0,0,.025]
        points[4]=points[3]+[0,0,.02]
        quality={}
        metrics=extract_metrics(points,previous_opposition=42,diagnostics=quality)
        self.assertEqual(metrics[0],42)
        self.assertTrue(all(v>30 for v in metrics[2:]))
        self.assertFalse(quality['calibration_valid'])

    def test_slow_motion_below_old_deadband_still_progresses(self):
        mapper=Mapper()
        baseline=mapper.DEFAULT_OPEN.copy()
        mapper.map(baseline,0)
        values=[]
        for i in range(1,21):
            raw=baseline.copy();raw[2]+=.01*i
            values.append(mapper.map(raw,i*.033)[2])
        self.assertGreater(values[-1],.05)
        self.assertGreater(len(set(values)),15)


if __name__=='__main__':unittest.main()
