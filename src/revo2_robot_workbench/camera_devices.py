"""Enumerate Windows capture devices without opening a camera or reading frames."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CameraDevice:
    key: str
    name: str
    index: int
    backend: str = 'MSMF'


def _enumerate_backend(backend: str) -> list[CameraDevice]:
    import cv2
    try:
        from cv2_enumerate_cameras import enumerate_cameras
    except ImportError as exc:
        raise RuntimeError('请运行 install_dependencies.bat 安装摄像头枚举组件') from exc

    api = getattr(cv2, 'CAP_' + backend)
    if not cv2.videoio_registry.hasBackend(api):
        return []
    devices = []
    for camera in enumerate_cameras(api):
        name = (camera.name or '').strip()
        # Physical devices supply a path independent of display name and order.
        # Some legacy software sources expose only a DirectShow friendly name.
        path = (camera.path or '').strip()
        identity = 'path:' + path.casefold() if path else 'name:' + name.casefold()
        devices.append(CameraDevice(f'{backend}:{identity}', name or '未命名摄像头',
                                    camera.index, backend))
    return devices


def list_cameras() -> list[CameraDevice]:
    """Prefer Windows Media Foundation; use DirectShow for older cameras."""
    errors = []
    for backend in ('MSMF', 'DSHOW'):
        try:
            devices = _enumerate_backend(backend)
        except (ImportError, OSError, RuntimeError, NotImplementedError) as exc:
            errors.append(exc)
            continue
        if devices:
            return devices
    if errors:
        raise RuntimeError(f'读取摄像头列表失败：{errors[0]}') from errors[0]
    return []


def open_selected_camera(device: CameraDevice):
    """Re-resolve the saved identity using the same backend before opening it."""
    import cv2

    matches = [camera for camera in _enumerate_backend(device.backend) if camera.key == device.key]
    if not matches:
        raise RuntimeError(f'找不到「{device.name}」，请刷新摄像头列表后重新选择')
    if len(matches) > 1:
        raise RuntimeError(f'驱动未提供可区分的「{device.name}」设备标识，请仅保留一个同名设备后刷新')
    camera = matches[0]
    capture = cv2.VideoCapture(camera.index, getattr(cv2, 'CAP_' + camera.backend))
    if not capture.isOpened():
        capture.release()
        raise RuntimeError(f'无法打开「{camera.name}」，请检查 Windows 相机权限及设备是否被占用')
    return capture
