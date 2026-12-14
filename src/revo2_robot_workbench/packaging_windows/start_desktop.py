"""Portable desktop entry point. No robot, network or camera on launch."""
from pathlib import Path
import os
import sys
import traceback

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.executable).resolve().parent
DATA = ROOT / 'data'
VERIFY = sys.argv[1:] == ['--verify-package']


def verify_package():
    """Exercise the installed assets in-process. No calls to actual devices."""
    import hashlib
    import cv2
    import cv2_enumerate_cameras
    import mediapipe as mp
    import mujoco
    import numpy as np
    import tkinter as tk
    from PIL import ImageTk
    import app
    from vision import DEFAULT_MODEL
    from vision_stream import LatestVisionEvents
    if any(not Path(p).resolve().is_relative_to(ROOT / '_runtime') for p in sys.path):
        raise RuntimeError(f'Unexpected module path: {sys.path!r}')
    data = DEFAULT_MODEL.read_bytes()
    if hashlib.sha256(data).hexdigest() != 'fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1':
        raise ValueError('手部识别模型校验失败')
    opts = mp.tasks.vision.HandLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=data),
        running_mode=mp.tasks.vision.RunningMode.VIDEO, num_hands=2)
    with mp.tasks.vision.HandLandmarker.create_from_options(opts) as detector:
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.zeros((240, 320, 3), dtype=np.uint8))
        detector.detect_for_video(image, 1)
    geom = HERE / 'assets' / 'revo2'
    model = mujoco.MjModel.from_xml_string((geom / 'revo2_right.xml').read_text(encoding='utf-8'),
                                          {p.name: p.read_bytes() for p in geom.glob('*.stl')})
    root = tk.Tk()
    root.withdraw()
    try:
        root.iconbitmap(str(HERE / 'hand_studio.ico'))
        root.update_idletasks()
    finally:
        root.destroy()
    if not (HERE / 'robot_bridge.py').is_file() or model.ngeom < 1:
        raise RuntimeError('缺少工作台资源')


if __name__ == '__main__':
    try:
        if sys.stdout is None:
            sys.stdout = open(os.devnull, 'w', encoding='utf-8')
        if sys.stderr is None:
            sys.stderr = open(os.devnull, 'w', encoding='utf-8')
        if VERIFY:
            verify_package()
        else:
            import app
            app.DATA = DATA
            app.main()
    except Exception:
        DATA.mkdir(exist_ok=True)
        (DATA / 'portable_startup_error.log').write_text(traceback.format_exc(), encoding='utf-8')
        raise SystemExit(1)
