"""Named camera selection for the desktop workbench."""
from collections import defaultdict
import queue
import threading
from tkinter import ttk

import camera_devices


def _enumerate(result):
    # Device discovery can wait on a driver. Only the Tk thread updates widgets.
    try:
        result.put((camera_devices.list_cameras(), None))
    except Exception as exc:
        result.put(([], str(exc) or type(exc).__name__))


def _camera_labels(devices):
    keys_by_name = defaultdict(list)
    labels = {}
    for device in devices:
        keys_by_name[device.name].append(device.key)
        labels[device.key] = device.name
    used = set(keys_by_name)
    for name, keys in keys_by_name.items():
        if len(keys) < 2:
            continue
        # The same webcam keeps its suffix if the system reorders its indices.
        suffix = 0
        for key in sorted(keys):
            while True:
                suffix += 1
                label = f'{name}（{suffix}）'
                if label not in used:
                    break
            used.add(label)
            labels[key] = label
    return [labels[device.key] for device in devices]


class CameraPicker:
    def __init__(self, parent, settings, changed):
        self._changed = changed
        self._key = settings.get('camera_key')
        try:
            self._index = int(settings.get('camera', 0))
        except (TypeError, ValueError, OverflowError):
            self._index = 0
        self._devices = []
        self._loading = False
        self._locked = False
        self._poll_job = None
        self.combo = ttk.Combobox(parent, width=26, state='disabled')
        self.combo.set('等待读取摄像头')
        self.combo.pack(side='left', padx=(6, 4))
        self.combo.bind('<<ComboboxSelected>>', self._choose)
        self.combo.bind('<Destroy>', self._cancel_poll)
        self.refresh_button = ttk.Button(parent, text='刷新', width=5, command=self.refresh)
        self.refresh_button.pack(side='left', padx=(0, 5))

    @property
    def loading(self):
        return self._loading

    @property
    def selected(self):
        index = self.combo.current()
        if not self._loading and 0 <= index < len(self._devices):
            return self._devices[index]
        return None

    def settings_fields(self):
        fields = {'camera': self._index}
        if self._key:
            fields['camera_key'] = self._key
        return fields

    def remember_selection(self):
        device = self.selected
        if device is not None:
            self._key, self._index = device.key, device.index

    def _choose(self, event):
        self.remember_selection()
        self._changed(f'已选择「{self.combo.get()}」，可直接开始模仿，或单独开启摄像头预览。')

    def set_locked(self, locked):
        self._locked = locked
        enabled = not (locked or self._loading)
        self.combo.configure(state='readonly' if enabled and self._devices else 'disabled')
        self.refresh_button.configure(state='normal' if enabled else 'disabled')

    def refresh(self, *, keep_status=False):
        if self._locked or self._loading:
            return
        self._loading = True
        self._devices = []
        self.combo.configure(values=())
        self.combo.set('正在查找摄像头…')
        self.set_locked(False)
        self._changed(None if keep_status else '正在读取系统摄像头列表…')
        result = queue.SimpleQueue()
        threading.Thread(target=_enumerate, args=(result,), name='camera-discovery', daemon=True).start()
        self._poll(result, keep_status)

    def _poll(self, result, keep_status):
        try:
            devices, error = result.get_nowait()
        except queue.Empty:
            self._poll_job = self.combo.after(40, self._poll, result, keep_status)
            return
        self._poll_job = None
        self._loading = False
        self._devices = devices
        if devices:
            self.combo.configure(values=_camera_labels(devices))
            if self._key:
                match = next((i for i, d in enumerate(devices) if d.key == self._key), None)
            else:
                match = next((i for i, d in enumerate(devices) if d.index == self._index), None)
            self.combo.current(match if match is not None else 0)
            # If a saved device was unplugged, retain its identity for reconnect.
            # Explicit selection or opening the fallback replaces the preference.
            if match is not None or not self._key:
                self.remember_selection()
                message = f'已选择「{self.combo.get()}」，可直接开始模仿，或单独开启摄像头预览。'
            else:
                message = f'上次选择的摄像头未连接，当前选中「{self.combo.get()}」。'
        elif error:
            self.combo.set('无法读取摄像头列表')
            message = f'摄像头列表读取失败，可点击“刷新”重试。{error}'
        else:
            self.combo.set('未检测到摄像头')
            message = '连接摄像头后，点击“刷新”。'
        self.set_locked(False)
        self._changed(None if keep_status else message)

    def _cancel_poll(self, event):
        if self._poll_job is not None:
            self.combo.after_cancel(self._poll_job)
            self._poll_job = None
