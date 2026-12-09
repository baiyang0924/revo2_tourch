"""Nonblocking Windows -> robot SSH transport, without an Ubuntu intermediary.

All callbacks are executed on worker threads. Pass queue.put as on_event and
consume it on the GUI thread. Successful connect emits ready only after real
right-hand feedback. Connect, stop and close never send an open/reset command.
"""
from __future__ import annotations

from collections import deque
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import shlex
import subprocess
import threading
import time

DEFAULT_HOST = "192.0.2.1"
DEFAULT_USER = "bxi"
AXIS_ORDER = ["thumbAux", "thumbFlex", "index", "middle", "ring", "pinky"]
SEND_INTERVAL = 0.02
SOURCE_TIMEOUT = 0.30
ROS_SETUP = """set +u
source /opt/ros/humble/setup.bash
source /opt/bxi/bxi_ros2_pkg/setup.bash
export ROS_DOMAIN_ID=22
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export CYCLONEDDS_URI='<CycloneDDS><Domain Id="any"><General><Interfaces><NetworkInterface name="lo" multicast="true"/></Interfaces><AllowMulticast>true</AllowMulticast></General></Domain></CycloneDDS>'
export PYTHONIOENCODING=utf-8
"""


def validate_pose(pose):
    if not isinstance(pose, (list, tuple)) or len(pose) != 6:
        raise ValueError("需要六个百分比：拇指横向、拇指屈伸、食指、中指、无名指、小指")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or
           not math.isfinite(v) or not 0 <= v <= 100 for v in pose):
        raise ValueError("电机百分比必须是 0–100 之间的有限数值")
    return [float(v) for v in pose]


def ssh_command(host, user):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}", host):
        raise ValueError("机器人地址格式不正确")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", user):
        raise ValueError("SSH 用户名格式不正确")
    return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=2",
            "-o", "ServerAliveCountMax=2", f"{user}@{host}"]


class Transport:
    def __init__(self, on_event=None):
        self.events = queue.Queue()
        self.on_event = on_event
        self._mutex = threading.RLock()
        self._thread = None
        self._halt = threading.Event()
        self._wake = threading.Event()
        self._ready = False
        self._pose = None
        self._controls = deque()
        self._process = None
        self._sequence = 0
        self._last_rx = 0.0
        self._stderr = deque(maxlen=10)
        self._pose_version = 0
        self._cancelled_version = -1
        self._recovery_id = None
        self._recovery_positions_ready = False
        self._connect_request = 0
        self._generation = 0
        self._source_touched = 0.0
        self._last_error = None

    @property
    def recovery_id(self):
        with self._mutex:
            return self._recovery_id

    def finish_recovery(self, recovery_id):
        """The GUI consumed this stop and aligned its gate with measured feedback."""
        with self._mutex:
            if (not self.connected or self._recovery_id != recovery_id
                    or not self._recovery_positions_ready):
                return False
            self._recovery_id = None
            self._recovery_positions_ready = False
            return True

    @property
    def connected(self):
        with self._mutex:
            return self._ready and not self._halt.is_set()

    def _emit(self, event):
        # Preserve the concrete bridge/SSH error when cleanup later emits
        # ``disconnected``. Otherwise the final generic cleanup status masks
        # the diagnostic and the UI cannot explain why connection failed.
        if event.get("type") == "error":
            with self._mutex:
                self._last_error = str(event.get("message") or "连接失败")
        if self.on_event is None:
            self.events.put(event)
        else:
            try:
                self.on_event(event)
            except Exception:
                # An application callback must not kill connection cleanup.
                self.events.put({"type": "error", "message": "事件回调处理失败"})

    def connect(self, host=DEFAULT_HOST, user=DEFAULT_USER):
        base = ssh_command(host.strip(), user.strip())
        with self._mutex:
            self._connect_request += 1
            request = self._connect_request
            previous = self._thread
            if previous and previous.is_alive():
                self._request_close_locked()
                self._wake.set()
                threading.Thread(target=self._reconnect, args=(previous, request, base),
                                 daemon=True).start()
                return
            self._start_locked(base)

    def _reconnect(self, previous, request, base):
        previous.join()
        with self._mutex:
            if request == self._connect_request:
                self._start_locked(base)

    def _start_locked(self, base):
        self._generation += 1
        self._recovery_id = None
        self._recovery_positions_ready = False
        self._halt = threading.Event()
        self._wake = threading.Event()
        self._ready = False
        self._pose = None
        self._controls.clear()
        self._stderr.clear()
        self._last_error = None
        self._thread = threading.Thread(target=self._run, args=(base, self._generation), daemon=True,
                                        name="HandWorkbenchSSH")
        self._thread.start()

    def _begin_recovery_locked(self, reason, version, applied=None):
        if self._recovery_id is not None or version <= self._cancelled_version:
            return
        # Versions span connections. This barrier invalidates every target
        # issued before the pause, including frames still in the SSH pipe.
        self._pose = None
        self._pose_version += 1
        self._cancelled_version = self._recovery_id = self._pose_version
        self._recovery_positions_ready = False
        self._discard_controls_locked()
        event = {"type": "motion_stopped", "reason": reason, "version": version,
                 "recovery_id": self._recovery_id, "message": "运动输入超时，已停止旧动作并正在读取六轴位置"}
        if applied is not None:
            event["applied"] = applied
        self._controls.append(("stop", event))
        self._wake.set()

    def _check_source_locked(self, now):
        if self._pose is not None and now - self._source_touched > SOURCE_TIMEOUT:
            self._begin_recovery_locked("ui_timeout", self._pose_version)

    def set_pose(self, pose):
        values = validate_pose(pose)
        with self._mutex:
            if not self.connected:
                self._emit({"type": "error", "message": "尚未完成机器人只读连接，未发送动作"})
                return
            now = time.monotonic()
            self._check_source_locked(now)
            if self._recovery_id is not None:
                return
            # Latest wins. Never queue a camera's stale poses behind network I/O.
            self._pose = values
            self._pose_version += 1
            self._source_touched = now
        self._wake.set()

    def touch(self):
        """GUI-thread liveness lease; background SSH pings cannot renew it."""
        with self._mutex:
            now = time.monotonic()
            self._check_source_locked(now)
            self._source_touched = now

    def read_positions(self):
        self._control("read_positions")

    def configure_touch(self, command, newtons=None, *, finger=None):
        if command not in ('grip_limit','enable_touch','calibrate_touch'):
            raise ValueError('无效触觉操作')
        if command == 'calibrate_touch' and (type(finger) is not int or finger not in range(5)):
            raise ValueError('无效的校准手指')
        data = {'newtons':newtons} if command == 'grip_limit' else {}
        if command == 'calibrate_touch':
            data = {'finger':finger}
        with self._mutex:
            if not self.connected or self._recovery_id is not None or self._pose is not None:
                return False
            self._controls.append((command, data))
        self._wake.set()
        return True

    def _discard_controls_locked(self):
        cancelled = [cmd for cmd, _ in self._controls if cmd in ('grip_limit','enable_touch','calibrate_touch')]
        self._controls.clear()
        for cmd in cancelled:
            self._emit(dict(type='touch_setting', command=cmd, ok=False))

    def stop(self):
        with self._mutex:
            if self._recovery_id is not None:
                # Already holding. Keep the only pending read that can release
                # this barrier, even if the operator switches mode or disarms.
                return
            self._pose = None
            self._pose_version += 1
            self._cancelled_version = self._pose_version
            self._discard_controls_locked()
            if self.connected:
                self._controls.appendleft(("stop", None))
        self._wake.set()

    def close(self):
        with self._mutex:
            self._connect_request += 1  # Cancel any queued reconnect request.
            self._request_close_locked()
        self._wake.set()

    def _request_close_locked(self):
        self._pose = None
        self._pose_version += 1
        self._cancelled_version = self._pose_version
        self._recovery_id = None
        self._recovery_positions_ready = False
        self._ready = False
        self._controls.clear()
        self._halt.set()
        process = self._process
        if process is not None:
            # Never wait for a blocked pipe or SSH cleanup on the UI thread.
            threading.Thread(target=self._force_close, args=(process,), daemon=True).start()

    @staticmethod
    def _force_close(process):
        try:
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            process.kill()
        except Exception:
            pass

    def _control(self, command):
        with self._mutex:
            if not self.connected:
                self._emit({"type": "error", "message": "机器人尚未连接"})
                return
            if self._recovery_id is not None:
                return
            if (command, None) not in self._controls:
                self._controls.append((command, None))
        self._wake.set()

    def _send(self, process, command, **data):
        self._sequence += 1
        packet = {"command": command, "id": self._sequence, **data}
        process.stdin.write(json.dumps(packet, ensure_ascii=True, allow_nan=False) + "\n")
        process.stdin.flush()

    def _reader(self, process, generation, halt, wake):
        try:
            for line in process.stdout:
                if generation != self._generation or halt.is_set():
                    return
                if len(line) > 32768:
                    raise ValueError("机器人返回数据过长")
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    self._emit({"type": "log", "message": line.strip()[:500]})
                    continue
                if not isinstance(event, dict):
                    continue
                self._last_rx = time.monotonic()
                if event.get('type') == 'touch':
                    event['received'] = self._last_rx
                if event.get("type") in {"ready", "positions"}:
                    event["positions"] = validate_pose(event.get("positions"))
                    if event.get("axis_order") != AXIS_ORDER:
                        raise ValueError("机器人六轴顺序与客户端不匹配")
                if event.get("type") == "ready":
                    if (event.get("protocol"), event.get("bus"), event.get("device_id")) != (1, 6, 127):
                        raise ValueError("机器人适配器协议或右手地址不匹配")
                    with self._mutex:
                        if generation != self._generation or halt.is_set():
                            return
                        self._ready = True
                elif event.get("type") == "positions" and event.get("recovery_id") is not None:
                    with self._mutex:
                        if event["recovery_id"] != self._recovery_id or self._recovery_positions_ready:
                            continue
                        self._recovery_positions_ready = True
                elif event.get("type") == "ack" and event.get("command") == "set_pose" and event.get("reached"):
                    with self._mutex:
                        if self._pose_version == event.get("version") and self._pose == event.get("target"):
                            self._pose = None
                elif event.get("type") == "motion_stopped":
                    with self._mutex:
                        if generation != self._generation or halt.is_set():
                            return
                        version = event["version"]
                        if isinstance(version, bool) or not isinstance(version, int) or not 0 <= version <= self._pose_version:
                            raise ValueError("机器人返回了无效的停止版本")
                        applied = event.get("applied")
                        if applied is not None:
                            applied = validate_pose(applied)
                        self._begin_recovery_locked(event["reason"], version, applied)
                    continue
                elif event.get("type") == "error":
                    halt.set()
                self._emit(event)
                wake.set()
        except Exception as exc:
            if generation == self._generation and not halt.is_set():
                self._emit({"type": "error", "message": str(exc)})
        finally:
            halt.set()
            wake.set()

    def _stderr_reader(self, process):
        for line in process.stderr:
            if line.strip():
                self._stderr.append(line.strip()[:700])

    def _run(self, base, generation):
        halt, wake = self._halt, self._wake
        process = None
        readers = []
        reason = "连接已关闭；保持最后下发姿态"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        try:
            self._emit({"type": "connecting", "message": "直连机器人，准备独立适配器并只读检查右手"})
            source = Path(__file__).with_name("robot_bridge.py").read_bytes()
            digest = hashlib.sha256(source).hexdigest()[:16]
            remote_path = f".hand_workbench/bridge_{digest}.py"
            # Content-addressed deployment avoids touching the user's old demo.
            # All remote paths are constants or a SHA256 digest, never user text.
            deploy = ("umask 077; mkdir -p ~/.hand_workbench && "
                      "stage=$(mktemp ~/.hand_workbench/deploy.XXXXXXXX) && "
                      'cat > "$stage" && mv -f "$stage" ~/' + remote_path)
            result = subprocess.run(base + [deploy], input=source, capture_output=True,
                                    timeout=15, env=env, creationflags=creationflags)
            if result.returncode:
                detail = result.stderr.decode("utf-8", "replace").strip()
                raise RuntimeError("SSH 连接/部署失败：" + (detail or str(result.returncode)))
            if halt.is_set():
                return
            command = ROS_SETUP + "exec python3 -u ~/" + remote_path + " --touch"
            process = subprocess.Popen(base + ["bash -c " + shlex.quote(command)],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                       errors="replace", bufsize=1, env=env,
                                       creationflags=creationflags)
            self._process = process
            self._last_rx = time.monotonic()
            readers = [threading.Thread(target=self._reader, args=(process, generation, halt, wake), daemon=True),
                       threading.Thread(target=self._stderr_reader, args=(process,), daemon=True)]
            for reader in readers:
                reader.start()
            started = time.monotonic()
            next_send = 0.0
            last_ping = 0.0
            while not halt.is_set() and process.poll() is None:
                now = time.monotonic()
                if not self.connected and now - started > 12:
                    raise TimeoutError("机器人只读连接超时；未发送动作")
                if self.connected and now - self._last_rx > 5:
                    raise TimeoutError("机器人心跳失联；已停止发送新目标")
                command = None
                pose = None
                pose_version = None
                recovery_event = None
                with self._mutex:
                    self._check_source_locked(now)
                    if self.connected and self._controls:
                        command, recovery_event = self._controls.popleft()
                    elif self.connected and self._pose is not None and now >= next_send:
                        command, pose = "set_pose", self._pose[:]
                        pose_version = self._pose_version
                    elif self.connected and now - last_ping >= 0.75:
                        command = "ping"
                # Pipe writes can block: NEVER hold the GUI's state mutex here.
                # A target selected before stop/new input is discarded. A write
                # already in flight cannot be recalled; stop follows it in order.
                if command and not halt.is_set():
                    if pose is not None and pose_version != self._pose_version:
                        continue
                    data = {"pose": pose, "version": pose_version} if pose is not None else {}
                    if command in ('grip_limit','enable_touch','calibrate_touch'):
                        data = recovery_event
                    elif recovery_event is not None:
                        # Deliver the pause before sending its paired read;
                        # application callbacks run outside the state mutex.
                        self._emit(recovery_event)
                        data["recovery_id"] = recovery_event["recovery_id"]
                    self._send(process, command, **data)
                    if command == "set_pose":
                        next_send += SEND_INTERVAL
                        if next_send <= time.monotonic():
                            next_send = time.monotonic() + SEND_INTERVAL
                    last_ping = time.monotonic()
                # Absolute remaining interval avoids adding a second 20 ms
                # sleep to each frame. UI updates and acknowledgements wake it.
                remaining = (max(0.001, next_send - time.monotonic())
                             if self._pose is not None else SEND_INTERVAL)
                wake.wait(min(SEND_INTERVAL, remaining))
                wake.clear()
            if process.poll() not in (None, 0):
                detail = "\n".join(self._stderr)
                reason = "SSH 会话结束" + ("：" + detail if detail else "")
                self._emit({"type": "error", "message": reason})
        except Exception as exc:
            reason = str(exc)
            self._emit({"type": "error", "message": reason})
        finally:
            with self._mutex:
                self._ready = False
                self._pose = None
                self._recovery_id = None
                self._recovery_positions_ready = False
            if process is not None:
                try:
                    if process.poll() is None:
                        self._send(process, "close")
                    process.stdin.close()
                    process.wait(timeout=1.5)
                except Exception:
                    process.kill()
                    try:
                        process.wait(timeout=1)
                    except Exception:
                        pass
            self._process = None
            for reader in readers:
                reader.join(timeout=1)
            with self._mutex:
                if self._last_error:
                    reason = self._last_error
            self._emit({"type": "disconnected", "message": reason})
