import math
import hashlib
import queue
import threading
import time
import tkinter as tk
import unittest
from hand_view import _Scene, _project, HandView
from official_view import create_worker

class HandViewTests(unittest.TestCase):
    def test_all_six_axes_affect_geometry(self):
        base=_Scene(36,18,500,500);base.build([0]*6)
        for axis in range(6):
            pose=[0]*6;pose[axis]=100
            scene=_Scene(36,18,500,500);scene.build(pose)
            self.assertNotEqual(scene.faces,base.faces, f'axis {axis} did not affect model')
            self.assertTrue(all(math.isfinite(v) for face in scene.faces for p in face[1] for v in p))
    def test_3d_depth_changes_screen_with_view(self):
        a=_project((0,3,0),78,0,500,500);b=_project((0,3,1),78,0,500,500)
        self.assertGreater(abs(a[0]-b[0]),30)
    def test_full_bend_reaches_palm_side(self):
        s=_Scene(78,0,500,500)
        a=(0,3,0);b=s.segment(a,90,1,.2,.2)
        self.assertGreater(b[2],a[2]);self.assertAlmostEqual(b[1],a[1])
    def test_tk_draws_latest_target_even_when_throttled(self):
        root=tk.Tk();root.withdraw();v=HandView(root,width=500,height=500);v.pack()
        self.addCleanup(root.destroy)
        root.deiconify();root.update();v.draw([0]*6);v.draw([0,0,100,0,0,0])
        deadline=time.monotonic()+4
        # The first scene can still be the initial, open pose.
        while time.monotonic()<deadline:
            root.update();time.sleep(.01)
            if v._drawn_pose==v.pose and (v._renderer_failed or v._presented_seq==v._seq):
                break
        self.assertEqual(v.pose,v._drawn_pose)
        if not v._renderer_failed:self.assertEqual(v._presented_seq,v._seq)
        self.assertTrue(v.find_withtag('scene'))

    def test_official_model_each_target_axis_changes_preview(self):
        requests=queue.Queue(1);results=queue.Queue(1);stopped=threading.Event()
        worker=create_worker(requests,results,stopped)
        try:
            poses=[[0]*6]+[[100 if i==j else 0 for i in range(6)] for j in range(6)]
            hashes=[]
            for index,pose in enumerate(poses):
                requests.put((index+1,pose,36,18))
                seq,frame,error,_=results.get(timeout=12)
                if error:self.skipTest('official graphics unavailable: '+error)
                self.assertEqual(seq,index+1)
                hashes.append(hashlib.sha256(frame.tobytes()).hexdigest())
            for i,digest in enumerate(hashes[1:]):
                self.assertNotEqual(digest,hashes[0],f'official axis {i} did not affect view')
        finally:
            stopped.set();worker.join(timeout=3)

if __name__=='__main__':unittest.main()
