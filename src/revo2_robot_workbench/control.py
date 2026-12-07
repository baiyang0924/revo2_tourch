"""One output owner for preview, playback and vision; no I/O at import time."""
from __future__ import annotations
import math
from typing import Callable


def valid_pose(values):
    if len(values) != 6:
        raise ValueError("姿态必须包含六个电机值")
    result = [float(x) for x in values]
    if any(not math.isfinite(x) or x < 0 or x > 100 for x in result):
        raise ValueError("电机值必须在 0–100 之间")
    return result


class OutputGate:
    """Latest target wins. Arming never replays preview commands.

    `current` is the last issued setpoint, NOT a hardware measurement.
    Stop discards pending trajectories; it is not a certified hardware E-stop.
    """
    def __init__(self, send: Callable, rate=220.0, interval=0.02):
        self.send = send
        self.rate = rate
        self.interval = interval
        self.current = [0.0] * 6
        self.target = self.current.copy()
        self.actual = None
        self.simulation = True
        self.connected = False
        self.armed = False
        self.recovery_id = None
        self.owner = "保持"
        self.last_tick = None
        self.last_send = None
        self.next_send = None

    def synchronize(self, actual):
        self.actual = valid_pose(actual)
        if not self.armed:
            self.current = self.actual.copy()
            self.target = self.current.copy()

    def arm(self, enabled):
        if enabled and (self.simulation or not self.connected or self.actual is None):
            raise RuntimeError("请先连接机器人并成功读取六轴位置")
        self.stop()
        self.armed = bool(enabled)
        if enabled:
            self.current = self.actual.copy()
            self.target = self.actual.copy()
        self.last_tick = None
        self.last_send = None
        self.next_send = None

    def set_target(self, pose, owner):
        if self.recovery_id is not None:
            return
        self.target = valid_pose(pose)
        self.owner = owner

    def hold_for_readback(self, recovery_id, applied):
        """Keep the operator's output setting but discard the interrupted trajectory."""
        if applied is not None:
            self.current = valid_pose(applied)
        self.stop()
        self.recovery_id = recovery_id

    def align_to_readback(self, positions):
        self.actual = valid_pose(positions)
        self.current = self.actual.copy()
        self.stop()
        self.last_tick = self.last_send = self.next_send = None
        self.recovery_id = None

    def stop(self):
        self.target = self.current.copy()
        self.owner = "保持"

    def disconnect(self):
        self.stop()
        self.recovery_id = None
        self.armed = False
        self.connected = False
        self.actual = None

    def tick(self, now):
        if not math.isfinite(now):
            raise ValueError('控制时间必须是有限数值')
        if self.last_tick is not None and now < self.last_tick:
            return False
        self.last_tick = now
        elapsed = self.interval if self.last_send is None else now - self.last_send
        # Deadlines, not "20 ms since the previous callback". Tk callbacks
        # straddling a deadline by 1 ms must not turn 50 Hz into 25 Hz.
        if self.next_send is not None and now + .0015 < self.next_send:
            return False
        if self.last_send is not None and elapsed < self.interval * .5:
            return False
        # Dispatch fractional positions at 50 Hz. After a scheduler stall, do
        # not catch up by jumping through all the missed trajectory positions.
        step = self.rate * min(0.04, max(0.0, elapsed))
        if self.recovery_id is not None or (not self.simulation and not self.armed):
            return False
        next_pose = [a + max(-step, min(step, b - a)) for a, b in zip(self.current, self.target)]
        if all(abs(a - b) < 0.001 for a, b in zip(next_pose, self.current)):
            return False
        if not self.simulation:
            self.send(next_pose)
        self.current = next_pose
        self.last_send = now
        deadline = now if self.next_send is None else self.next_send
        self.next_send = deadline + self.interval
        if self.next_send <= now:
            self.next_send = now + self.interval
        return True
