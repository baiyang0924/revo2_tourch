"""Camera selection through the real Tk controls, with simulated devices."""
from contextlib import ExitStack
import json
from pathlib import Path
import queue
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import app
import camera_devices
from camera_devices import CameraDevice
from vision import CameraWorker


class CameraSelectionTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        directory = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        self.settings = directory / 'settings.json'
        scope.enter_context(patch.object(app, 'DATA', directory))
        self.hand = scope.enter_context(patch.object(app, 'Transport', autospec=True)).return_value
        self.enumerate = scope.enter_context(patch.object(camera_devices, 'list_cameras'))
        self.worker_type = scope.enter_context(patch('vision.CameraWorker', autospec=True))
        self.error_dialog = scope.enter_context(patch('tkinter.messagebox.showerror'))
        self.root = tk.Tk()
        self.root.withdraw()

    def open_page(self, cameras, settings=None):
        if settings is not None:
            self.settings.write_text(json.dumps(settings), encoding='utf-8')
        self.enumerate.return_value = cameras
        # Device discovery has its own widget timer. Keep the unrelated
        # robot-control loop idle for the lifetime of this simulated session.
        with patch.object(self.root, 'after', return_value=None):
            self.ui = app.App(self.root)
        self.addCleanup(self.ui.close)
        self.addCleanup(self.error_dialog.assert_not_called)
        self.picker = self.ui.camera_picker
        self.ui.show_page('视觉手套')
        self.wait_for(lambda: self.enumerate.called and
                      str(self.picker.refresh_button['state']) != 'disabled')

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.root.update()
            if condition():
                return
            time.sleep(.005)
        self.fail('Camera controls did not reach the expected state')

    def labels(self):
        return tuple(self.picker.combo['values'])

    def test_single_camera_shows_its_name_and_never_opens_during_discovery(self):
        camera = CameraDevice('builtin', 'Integrated Webcam', 0)
        self.open_page([camera], {'camera': 9})
        self.wait_for(lambda: self.picker.selected == camera)
        self.assertEqual(self.labels(), (camera.name,))
        self.assertEqual(self.picker.combo.get(), camera.name)
        self.assertTrue(self.picker.combo.instate(['readonly']))
        self.assertNotEqual(str(self.ui.cam_button['state']), 'disabled')
        self.worker_type.assert_not_called()
        self.hand.set_pose.assert_not_called()

    def test_enumeration_error_empty_list_and_hotplug_can_recover(self):
        self.enumerate.side_effect = OSError('device service unavailable')
        self.open_page([])
        self.assertIsNone(self.picker.selected)
        self.assertFalse(self.labels())
        self.assertEqual(str(self.ui.cam_button['state']), 'disabled')
        self.ui.cam_button.invoke()
        self.worker_type.assert_not_called()

        self.enumerate.side_effect = None
        self.enumerate.return_value = []
        self.picker.refresh_button.invoke()
        self.wait_for(lambda: self.enumerate.call_count >= 2 and
                      str(self.picker.refresh_button['state']) != 'disabled')
        self.assertIsNone(self.picker.selected)
        self.assertFalse(self.labels())
        self.assertEqual(str(self.ui.cam_button['state']), 'disabled')

        external = CameraDevice('usb', 'USB Webcam', 0)
        self.enumerate.return_value = [external]
        self.picker.refresh_button.invoke()
        self.wait_for(lambda: self.picker.selected == external)
        self.assertEqual(self.labels(), (external.name,))
        self.assertNotEqual(str(self.ui.cam_button['state']), 'disabled')
        self.worker_type.assert_not_called()

    def test_same_name_selection_survives_reorder_and_opens_the_selected_device(self):
        first = CameraDevice('port-a', 'USB Webcam', 0)
        second = CameraDevice('port-b', 'USB Webcam', 1)
        self.open_page([first, second], {'camera': 0})
        self.wait_for(lambda: self.picker.selected == first)
        labels = self.labels()
        self.assertEqual(len(set(labels)), 2)
        self.assertTrue(all('USB Webcam' in label for label in labels))
        self.picker.combo.current(1)
        self.picker.combo.event_generate('<<ComboboxSelected>>')
        self.wait_for(lambda: self.picker.selected == second)
        selected_label = self.picker.combo.get()

        moved = CameraDevice(second.key, second.name, 0)
        self.enumerate.return_value = [moved, CameraDevice(first.key, first.name, 1)]
        self.picker.refresh_button.invoke()
        self.wait_for(lambda: self.picker.selected == moved)
        self.assertEqual(self.picker.combo.get(), selected_label)
        self.assertEqual(self.labels(), (selected_label, labels[0]))
        self.worker_type.assert_not_called()
        worker = self.worker_type.return_value
        worker.running = True
        self.ui.cam_button.invoke()
        self.assertEqual(self.worker_type.call_args.kwargs['camera_device'], moved)
        worker.start.assert_called_once()
        self.assertTrue(self.picker.combo.instate(['disabled']))
        self.assertEqual(str(self.picker.refresh_button['state']), 'disabled')
        self.assertEqual(json.loads(self.settings.read_text(encoding='utf-8'))['camera_key'], moved.key)

        stop_called = threading.Event()
        worker.stop.side_effect = stop_called.set
        self.ui.cam_button.invoke()
        self.assertTrue(stop_called.wait(1))
        self.assertTrue(self.picker.combo.instate(['disabled']))
        worker.running = False
        self.wait_for(lambda: self.ui.worker is None and self.picker.combo.instate(['readonly']))
        self.assertNotEqual(str(self.picker.refresh_button['state']), 'disabled')
        self.hand.set_pose.assert_not_called()

    def test_saved_key_takes_precedence_over_obsolete_numeric_index(self):
        cameras = [CameraDevice('laptop', 'Integrated Camera', 0),
                   CameraDevice('usb', 'External Camera', 1)]
        self.open_page(cameras, {'camera': 0, 'camera_key': 'usb'})
        self.wait_for(lambda: self.picker.selected == cameras[1])
        self.assertEqual(self.picker.combo.get(), 'External Camera')

    def test_existing_numeric_preference_selects_a_listed_camera(self):
        cameras = [CameraDevice('laptop', 'Integrated Camera', 0),
                   CameraDevice('usb', 'External Camera', 1)]
        self.open_page(cameras, {'camera': 1})
        self.wait_for(lambda: self.picker.selected == cameras[1])

    def test_worker_error_refreshes_disconnected_device_and_preserves_reason(self):
        camera = CameraDevice('usb', 'External Camera', 0)
        self.open_page([camera])
        self.worker_type.return_value.running = False
        self.ui.cam_button.invoke()
        self.enumerate.return_value = []
        reason = '所选摄像头已拔出'
        self.ui.handle_vision({'type': 'error', 'message': reason})
        self.wait_for(lambda: self.ui.worker is None and self.enumerate.call_count >= 2 and
                      str(self.picker.refresh_button['state']) != 'disabled')
        self.assertEqual(str(self.ui.vision_status['text']), reason)
        self.assertEqual(str(self.ui.cam_button['state']), 'disabled')
        self.assertFalse(self.labels())


class CameraCaptureTests(unittest.TestCase):
    def setUp(self):
        import cv2
        import mediapipe as mp
        scope = ExitStack()
        self.addCleanup(scope.close)
        directory = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        model = directory / 'mock.task'
        model.write_bytes(b'mock model; detector is patched')
        self.events = queue.Queue()
        self.device = CameraDevice('port-b', 'USB Webcam', 1)
        self.worker = CameraWorker(self.events, camera_device=self.device, model_path=model)
        self.enumerate = scope.enter_context(patch.object(camera_devices, '_enumerate_backend'))
        self.open = scope.enter_context(patch.object(cv2, 'VideoCapture'))
        self.backend = cv2.CAP_MSMF
        scope.enter_context(patch.object(mp.tasks.vision.HandLandmarker, 'create_from_options',
                                         return_value=Mock()))

    def run_worker(self):
        self.worker._run()
        events = []
        while not self.events.empty():
            events.append(self.events.get_nowait())
        return [event['message'] for event in events if event['type'] == 'error']

    def test_opens_stable_device_at_new_index_and_releases_it(self):
        self.enumerate.return_value = [CameraDevice(self.device.key, self.device.name, 0),
                                       CameraDevice('port-a', self.device.name, 1)]
        capture = self.open.return_value
        capture.isOpened.return_value = True

        def end_capture():
            self.worker.stop()
            return False, None

        capture.read.side_effect = end_capture
        self.assertEqual(self.run_worker(), [])
        self.enumerate.assert_called_once_with('MSMF')
        self.open.assert_called_once_with(0, self.backend)
        capture.release.assert_called_once()

    def test_removed_device_cannot_open_a_replacement_at_the_same_index(self):
        self.enumerate.return_value = [CameraDevice('port-a', self.device.name, self.device.index)]
        self.assertTrue(self.run_worker())
        self.open.assert_not_called()

    def test_unavailable_device_is_released_without_trying_a_different_backend(self):
        self.enumerate.return_value = [self.device]
        capture = self.open.return_value
        capture.isOpened.return_value = False
        self.assertTrue(self.run_worker())
        self.open.assert_called_once_with(self.device.index, self.backend)
        capture.release.assert_called_once()


class CameraEnumerationTests(unittest.TestCase):
    def test_prefers_one_catalog_and_uses_directshow_if_primary_catalog_is_empty(self):
        first = [CameraDevice('mf-device', 'Laptop Webcam', 0)]
        fallback = [CameraDevice('dshow-device', 'Laptop Webcam', 0, 'DSHOW')]
        with patch.object(camera_devices, '_enumerate_backend', return_value=first) as enumerate_backend:
            self.assertEqual(camera_devices.list_cameras(), first)
            enumerate_backend.assert_called_once_with('MSMF')
        with patch.object(camera_devices, '_enumerate_backend', side_effect=[[], fallback]) as enumerate_backend:
            self.assertEqual(camera_devices.list_cameras(), fallback)
            self.assertEqual([call.args for call in enumerate_backend.call_args_list], [('MSMF',), ('DSHOW',)])
