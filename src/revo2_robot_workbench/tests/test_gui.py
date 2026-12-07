"""Native Tk startup/layout smoke test. Never connects or opens the camera."""
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
import app


class NullTransport:
    def __init__(self,**kw):self.sent=[]
    def close(self):pass
    def stop(self):pass
    def set_pose(self,pose):self.sent.append(pose)


class GUIBuildTest(unittest.TestCase):
    @patch('camera_devices.list_cameras', new=lambda: [])
    def test_native_gui_all_pages_and_editor(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app,'DATA',Path(folder)), patch.object(app,'Transport',NullTransport):
            root=tk.Tk();root.withdraw()
            ui=app.App(root)
            try:
                for name in ui.pages:
                    ui.show_page(name);root.update_idletasks()
                before=len(ui.library.gestures())
                ui.set_sliders([10,20,30,40,50,60])
                ui.add_frame();ui.edit_name.set('离线界面测试');ui.save_editor(False)
                self.assertEqual(len(ui.library.gestures()),before+1)
                self.assertFalse(ui.transport.sent)
                self.assertFalse(ui.gate.armed)
                self.assertIsNone(ui.worker)
            finally:ui.close()


if __name__=='__main__':unittest.main()
