"""Run regression tests with actual network, process and camera I/O blocked."""
import socket, subprocess, unittest, unittest.mock, sys
from pathlib import Path
import cv2, platform
platform.uname()
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
def blocked(*args,**kwargs):
    raise RuntimeError('External I/O blocked in offline test')
socket.socket.connect=blocked
socket.create_connection=blocked
subprocess.Popen=blocked
subprocess.run=blocked
cv2.VideoCapture=blocked
suite=unittest.defaultTestLoader.discover('tests',pattern='test_*.py')
result=unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(not result.wasSuccessful())
