"""Offline rendering lifecycle and control-event isolation checks."""
import queue
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import patch
from hand_view import HandView
from official_view import fit_hand
from PIL import Image,ImageDraw,ImageChops

def pump(root,predicate,timeout=5):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        root.update()
        if predicate():return True
        time.sleep(.002)
    return False

class RendererLifecycle(unittest.TestCase):
    def test_view_fitting_smooths_without_cropping_or_rescaling(self):
        previous=None
        for left in (10,30,90,170,250,170,90,30,10):
            src=Image.new('RGB',(600,600),'#eaf0f5')
            ImageDraw.Draw(src).rectangle((left,110,left+260,450),fill='#303236')
            fitted,previous=fit_hand(src,previous)
            bg=Image.new('RGB',fitted.size,'#eaf0f5')
            bbox=ImageChops.difference(fitted,bg).getbbox()
            self.assertEqual(fitted.size,(460,460))
            self.assertIsNotNone(bbox)
            self.assertGreaterEqual(bbox[0],5)
            self.assertGreaterEqual(bbox[1],5)
            self.assertLessEqual(bbox[2],455)
            self.assertLessEqual(bbox[3],455)

    def test_close_immediately_then_worker_releases(self):
        root=tk.Tk();root.withdraw();v=HandView(root,width=480,height=360);v.pack()
        root.deiconify();root.update();worker=v._worker
        root.destroy();worker.join(timeout=5)
        self.assertFalse(worker.is_alive(),'model thread failed to exit')

    def test_closed_after_render_releases_and_cancels_callbacks(self):
        root=tk.Tk();root.withdraw();v=HandView(root,width=480,height=360);v.pack();root.deiconify()
        self.assertTrue(pump(root,lambda:bool(v.find_withtag('scene'))))
        self.assertFalse(v._renderer_failed,'official renderer unavailable')
        worker=v._worker;root.destroy();worker.join(timeout=5)
        self.assertFalse(worker.is_alive(),'GL context thread failed to exit')

    def test_failure_fallback_is_visible_after_subsequent_redraw(self):
        def fail(requests,results,stop):
            results.put((0,None,'deliberate test failure',None))
            return threading.Thread(target=lambda:None)
        with patch('official_view.create_worker',side_effect=fail):
            root=tk.Tk();root.withdraw();v=HandView(root,width=480,height=360);v.pack();root.deiconify()
            self.assertTrue(pump(root,lambda:v._renderer_failed))
            for action in (lambda:None,lambda:v.set_view(70,4)):
                action();root.update()
                alltext=' '.join(v.itemcget(item,'text') for item in v.find_withtag('scene') if v.type(item)=='text')
                self.assertIn('官方模型加载失败',alltext)
            root.destroy()

    def test_latest_frame_eventually_presented_after_rapid_changes(self):
        root=tk.Tk();root.withdraw();v=HandView(root,width=480,height=360);v.pack();root.deiconify();root.update()
        for i in range(90):
            v.yaw=float(i);v.pose=[i%100]*6;v._render();root.update()
        last=v._seq
        self.assertTrue(pump(root,lambda:v._presented_seq==last,timeout=6))
        self.assertEqual(v._seq,last);self.assertFalse(v._renderer_failed)
        worker=v._worker;root.destroy();worker.join(timeout=5);self.assertFalse(worker.is_alive())

if __name__=='__main__':unittest.main(verbosity=2)
