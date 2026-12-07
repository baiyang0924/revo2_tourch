"""Offline thumbnail rendering and viewport regressions."""
import tkinter as tk
import unittest
from unittest.mock import patch

import keyframe_table
from motion import Frame


class ThumbnailTests(unittest.TestCase):
    def test_all_six_axes_change_the_hand_shape_independently(self):
        images = []
        for pose in [[0] * 6, [100] * 6] + [[100 if i == axis else 0 for i in range(6)] for axis in range(6)]:
            thumb = keyframe_table.pose_thumbnail(pose)
            self.assertIsNotNone(thumb.getbbox())
            images.append(thumb.tobytes())
        self.assertEqual(len(set(images)), 8)

    def test_long_table_only_renders_visible_rows_and_updates_after_reordering(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry('560x230+30000+30000')
        table = keyframe_table.KeyframeTable(root, height=5)
        frames = [Frame([i % 101, i // 101, 23.375, 37, 41, 53], .12) for i in range(5000)]
        with patch.object(keyframe_table, 'pose_thumbnail', wraps=keyframe_table.pose_thumbnail) as draw:
            table.set_frames(frames)
            root.update()
            self.assertGreater(draw.call_count, 0)
            self.assertLess(draw.call_count, 20)
            self.assertTrue(table.item('0', 'image'))
            self.assertFalse(table.item('4999', 'image'))

            table.yview_moveto(1)
            root.update()
            self.assertTrue(table.item('4999', 'image'))
            self.assertFalse(table.item('0', 'image'))
            self.assertLess(draw.call_count, 40)

            frames[200], frames[201] = frames[201], frames[200]
            table.set_frames(frames, selection=200)
            root.update()
            self.assertTrue(table.bbox('200'))
            self.assertEqual(table.selection(), ('200',))
            self.assertTrue(table.item('200', 'image'))
            self.assertEqual(float(table.item('200', 'values')[1]), frames[200].pose[0])
            self.assertEqual(frames[200].pose[2], 23.375)
            self.assertLess(draw.call_count, 60)

            frames[200] = Frame([95, 0, 0, 50, 0, 100], .9)
            old_image = table.item('200', 'image')
            table.set_frames(frames, selection=200)
            root.update()
            self.assertNotEqual(table.item('200', 'image'), old_image)
            self.assertEqual(float(table.item('200', 'values')[0]), .9)
            table.set_frames([])
            root.update()
            self.assertFalse(table.get_children())
            self.assertFalse(table._photos)
