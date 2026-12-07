#!/usr/bin/env python3
"""Robot-local JSONL adapter; stdin EOF/stop/exit never open the hand.

Only right-hand bus 6 / device 127 is exposed. The existing, verified
~/grasp/hand_canfd.py supplies the CAN-FD encoder and ROS message plumbing.
No demo code, automatic calibration, firmware setting or body control is used.

Protocol reference: https://www.brainco-hz.com/docs/revolimb-hand/revo2/modbus_pro.html
The application uses Aux,Flex,index,middle,ring,pinky. Register 1010 position /
time pairs and feedback both use Flex,Aux,index,middle,ring,pinky; swap only
the two thumb axes at the register boundary.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import queue
import signal
import struct
import sys
import threading
import time

AXIS_ORDER = ["thumbAux", "thumbFlex", "index", "middle", "ring", "pinky"]
BUS, DEVICE = 6, 127
PROTOCOL = 1
MAX_SLEW_PER_SECOND = 250.0
MAX_ACCELERATION = 1600.0
TICK_INTERVAL = 0.02
MOVE_DURATION_MS = 40
SOURCE_TIMEOUT = 0.30
SERVO_RESPONSE = 22.0
MIN_SPEED_PERCENT_PER_SECOND = 4.0
IDLE_TIMEOUT = 4.0


def validate_pose(pose):
    if not isinstance(pose, (list, tuple)) or len(pose) != 6:
        raise ValueError("pose requires six values in Aux,Flex,index,middle,ring,pinky order")
    result = []
    for value in pose:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("pose values must be finite numbers from 0 to 100")
        value = float(value)
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError("pose values must be finite numbers from 0 to 100")
        result.append(value)
    return result


def feedback_to_pose(raw, unit_mode, minimum=None, maximum=None):
    """Never guess units, silently change register 937, or confuse the thumbs."""
    if len(raw) != 6 or any(not isinstance(v, int) or not 0 <= v <= 65535 for v in raw):
        raise RuntimeError("Hand returned invalid positions")
    if unit_mode == 0:
        values = [v / 10.0 for v in raw]
    elif unit_mode == 1:
        if minimum is None or maximum is None or len(minimum) != 6 or len(maximum) != 6:
            raise RuntimeError("Physical-unit feedback requires hardware minimum/maximum angles")
        if any(hi <= lo for lo, hi in zip(minimum, maximum)):
            raise RuntimeError("Invalid hardware angle limits")
        # Feedback 2000 is deci-degrees; limit registers 946/952 are degrees.
        values = [(v / 10.0 - lo) * 100.0 / (hi - lo)
                  for v, lo, hi in zip(raw, minimum, maximum)]
    else:
        raise RuntimeError("Unsupported hand unit mode")
    if any(not math.isfinite(v) or not -2 <= v <= 102 for v in values):
        raise RuntimeError("Hand position outside configured limits")
    values = [max(0.0, min(100.0, v)) for v in values]
    return [values[1], values[0], *values[2:]]


def position_velocity_words(pose, velocities, unit_mode, minimum, maximum, max_speed):
    """Encode documented 1022 registers, without changing the hand's unit mode.

    The application uses Aux,Flex; the uint16 register table uses Flex,Aux.
    Limits and maximum speeds are always degrees / degrees per second.
    A small 4%/s speed floor avoids a zero-speed endpoint; it is a tuning value,
    not a claimed hardware optimum. Negative motion still uses positive speed.
    """
    pose = validate_pose(pose)
    if len(velocities) != 6 or any(not math.isfinite(v) for v in velocities):
        raise ValueError("Expected six finite axis velocities")
    if unit_mode not in (0, 1) or any(len(v) != 6 for v in (minimum, maximum, max_speed)):
        raise ValueError("Invalid hardware unit or limits")
    words = []
    for register_axis, application_axis in enumerate((1, 0, 2, 3, 4, 5)):
        lo, hi, speed_limit = minimum[register_axis], maximum[register_axis], max_speed[register_axis]
        if hi <= lo or speed_limit <= 0:
            raise ValueError("Invalid hardware axis range or speed")
        value = pose[application_axis]
        # Slight headroom accommodates CAN delivery and position quantization.
        velocity = max(MIN_SPEED_PERCENT_PER_SECOND, abs(velocities[application_axis]) * 1.15)
        degrees_per_second = min(speed_limit, velocity * (hi - lo) / 100.0)
        if unit_mode == 0:
            position_word = round(value * 10.0)
            speed_word = max(1, min(1000, round(degrees_per_second * 1000.0 / speed_limit)))
        else:
            position_word = round((lo + value * (hi - lo) / 100.0) * 10.0)
            speed_word = max(1, min(speed_limit, round(degrees_per_second)))
        words.extend((position_word, speed_word))
    return words


def position_time_words(pose, unit_mode, minimum, maximum, duration_ms=MOVE_DURATION_MS):
    """1010: independent uint16 position / milliseconds pairs.

    A rolling 40 ms movement window, refreshed every 20 ms, delegates small
    steps to the motor's timed controller. It avoids integer deg/s rounding
    and the old 4%/s speed floor. Firmware still quantizes positions to 0.1°.
    """
    pose = validate_pose(pose)
    if unit_mode not in (0, 1) or len(minimum) != 6 or len(maximum) != 6:
        raise ValueError("Invalid hardware units or limits")
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or not 1 <= duration_ms <= 2000:
        raise ValueError("Movement duration must be 1..2000 milliseconds")
    words = []
    for register_axis, axis in enumerate((1, 0, 2, 3, 4, 5)):
        lo, hi = minimum[register_axis], maximum[register_axis]
        if not math.isfinite(lo) or not math.isfinite(hi) or hi <= lo:
            raise ValueError("Invalid hardware position limits")
        position = pose[axis] * 10 if unit_mode == 0 else (lo + pose[axis] * (hi-lo) / 100) * 10
        words.extend((round(position), duration_ms))
    return words


class SmoothFollower:
    """Continuous-velocity, acceleration-limited critically damped follower.

    Target updates do not reset velocity. Each call advances one fixed 20 ms
    interval, so a delayed network packet cannot create a large catch-up step.
    """

    def __init__(self, position):
        self.position = validate_pose(position)
        self.velocity = [0.0] * 6

    def hold(self):
        self.velocity = [0.0] * 6

    def step(self, target):
        target = validate_pose(target)
        for i, goal in enumerate(target):
            position, velocity = self.position[i], self.velocity[i]
            acceleration = SERVO_RESPONSE ** 2 * (goal - position) - 2 * SERVO_RESPONSE * velocity
            acceleration = max(-MAX_ACCELERATION, min(MAX_ACCELERATION, acceleration))
            velocity = max(-MAX_SLEW_PER_SECOND, min(MAX_SLEW_PER_SECOND,
                                                    velocity + acceleration * TICK_INTERVAL))
            next_position = position + velocity * TICK_INTERVAL
            # Never drive beyond an axis's physical normalized range.
            if next_position < 0 or next_position > 100:
                next_position = max(0.0, min(100.0, next_position))
                velocity = 0.0
            self.position[i], self.velocity[i] = next_position, velocity
        reached = all(abs(a - b) < 0.02 and abs(v) < 1.0
                      for a, b, v in zip(self.position, target, self.velocity))
        if reached:
            self.position = target[:]
            self.hold()
        return self.position[:], self.velocity[:], reached


class HandAdapter:
    """A deliberately small whitelist over the deployed CAN-FD module."""

    def __init__(self):
        self.ros = None
        self.protocol = None
        self.unit_mode = None
        self.raw_positions = None
        self.minimum = None
        self.maximum = None
        self.max_speed = None

    def start(self):
        sys.path.insert(0, str(Path.home() / "grasp"))
        import hand_canfd
        self.protocol = hand_canfd
        self.ros = hand_canfd.HandCanfdROS(bus=BUS, device_id=DEVICE,
                                          node_name="hand_workbench_right")
        self.ros.start()
        deadline = time.monotonic() + 3
        while self.ros._pub.get_subscription_count() == 0 and time.monotonic() < deadline:
            time.sleep(0.05)
        if self.ros._pub.get_subscription_count() == 0:
            raise RuntimeError("No hardware subscriber on /canfd_packet/tx (ROS domain 22)")
        hand_type = self._read(0x03, 901, 1)[0]
        if hand_type != 1:
            raise RuntimeError("bus6/id127 did not identify itself as a right hand")
        self.unit_mode = self._read(0x03, 937, 1)[0]
        self.minimum = self._read(0x03, 946, 6)
        self.maximum = self._read(0x03, 952, 6)
        self.max_speed = self._read(0x03, 958, 6)
        if self.unit_mode not in (0, 1) or any(hi <= lo for lo, hi in zip(self.minimum, self.maximum)) or any(v <= 0 for v in self.max_speed):
            raise RuntimeError("Invalid hardware unit, position limits or maximum speeds")
        return self.read_positions()

    def _read(self, function, address, count):
        if (function, address, count) not in {(0x03, 901, 1), (0x03, 937, 1),
                                               (0x03, 946, 6), (0x03, 952, 6), (0x03, 958, 6), (0x04, 2000, 6)}:
            raise ValueError("Register read outside whitelist")
        p = self.protocol
        packet = p.pack_canfd(DEVICE, 0, p.build_modbus_frame(
            DEVICE, function, struct.pack(">HH", address, count)))
        for attempt in range(3):
            # Clear BEFORE publishing. The original wait_response clears after
            # publishing and can discard a fast hardware response.
            with self.ros._lock:
                self.ros._rx_frames.clear()
            self.ros.send_frame(packet)
            deadline = time.monotonic() + 0.65
            while time.monotonic() < deadline:
                with self.ros._lock:
                    messages = self.ros._rx_frames[:]
                    self.ros._rx_frames.clear()
                for msg in messages:
                    dev, master, length = p.unpack_canfd_id(msg.frame.can_id)
                    # This robot's verified hand replies with master byte 1
                    # to a master-0 request (captured read-only on 2026-10-19).
                    if msg.bus != BUS or dev != DEVICE or master not in (0, 1) or not 5 <= length <= 64:
                        continue
                    data = bytes(msg.frame.data[:length])
                    if len(data) != length or data[0] != DEVICE:
                        continue
                    if p.crc16_modbus(data[:-2]) != int.from_bytes(data[-2:], "little"):
                        continue
                    if data[1] == 0x90:
                        raise RuntimeError("Hand rejected position/time command with Modbus exception %d" % data[2])
                    if data[1] == function | 0x80:
                        raise RuntimeError("Hand rejected read with Modbus exception %d" % data[2])
                    if data[1] != function or data[2] != count * 2 or length != 5 + count * 2:
                        continue
                    return list(struct.unpack(">%dH" % count, data[3:-2]))
                time.sleep(0.008)
        raise TimeoutError("No valid right-hand response for register %d" % address)

    def read_positions(self):
        # Other software might change the unit mode while we are connected.
        self.unit_mode = self._read(0x03, 937, 1)[0]
        self.raw_positions = self._read(0x04, 2000, 6)
        return feedback_to_pose(self.raw_positions, self.unit_mode, self.minimum, self.maximum)

    def set_pose(self, pose, velocities):
        values = validate_pose(pose)
        if self.ros.bus != BUS or self.ros.device_id != DEVICE:
            raise RuntimeError("Right-hand bus/device whitelist violated")
        words = position_time_words(values, self.unit_mode, self.minimum, self.maximum)
        # Official 1010..1021; same thumb order as 1022. No unit-mode write.
        payload = struct.pack(">HHB", 1010, 12, 24) + struct.pack(">12H", *words)
        frame = self.protocol.build_modbus_frame(DEVICE, 0x10, payload)
        self.ros.send_frame(self.protocol.pack_canfd(DEVICE, 0, frame))

    def check_responses(self):
        """Drain write replies without blocking the output clock.

        The deployed ROS module keeps an unbounded receive list. Polling also
        during idle avoids retaining replies from the final published target.
        Explicit hardware rejection is surfaced; absence of an exception still
        does not claim that a commanded position has physically been reached.
        """
        with self.ros._lock:
            messages = self.ros._rx_frames[:]
            self.ros._rx_frames.clear()
        p = self.protocol
        for msg in messages:
            device, master, length = p.unpack_canfd_id(msg.frame.can_id)
            if msg.bus != BUS or device != DEVICE or master not in (0, 1) or not 5 <= length <= 64:
                continue
            data = bytes(msg.frame.data[:length])
            if len(data) != length or data[0] != DEVICE:
                continue
            if p.crc16_modbus(data[:-2]) != int.from_bytes(data[-2:], "little"):
                continue
            if data[1] == 0x90:
                raise RuntimeError("Hand rejected position/time command with Modbus exception %d" % data[2])

    def close(self):
        if self.ros is not None:
            self.ros.stop()  # Destroys ROS node only. No motion command.


class Session:
    """Latest target + robot-local 50 Hz clock; no autonomous gesture queue.

    A target lease is renewed only by set_pose, never by ping. Stop, EOF, close,
    a stale source or a failed tick discard the target and velocity immediately.
    Holding means preserving the last published command, not powering motors off.
    """

    def __init__(self, hand, emit, clock=time.monotonic):
        self.hand = hand
        self.emit = emit
        self.clock = clock
        self.applied = None
        self.follower = None
        self.last_command = clock()
        self.last_source = None
        self.next_tick = clock() + TICK_INTERVAL
        self.target = None
        self.target_id = None
        self.target_version = -1
        self.cancelled_version = -1
        self.awaiting_stop = False
        self.pending_read = None
        self.closed = False
        self.published = 0
        self.write_times = []
        self.last_timing_report = 0.0
        self.last_write_time = None

    def start(self):
        self.applied = validate_pose(self.hand.start())
        self.follower = SmoothFollower(self.applied)
        self.next_tick = self.clock() + TICK_INTERVAL
        self.emit({"type": "ready", "protocol": PROTOCOL, "bus": BUS, "device_id": DEVICE,
                   "positions": self.applied[:], "axis_order": AXIS_ORDER, "unit": "percent",
                   "unit_mode": getattr(self.hand, "unit_mode", 0),
                   "raw_positions": getattr(self.hand, "raw_positions", None),
                   "control_mode": "position_time", "output_hz": 1 / TICK_INTERVAL,
                   "movement_ms": MOVE_DURATION_MS,
                   "max_slew_per_second": MAX_SLEW_PER_SECOND,
                   "max_acceleration": MAX_ACCELERATION, "source_timeout": SOURCE_TIMEOUT})

    def cancel(self, reason=None):
        self.cancelled_version = max(self.cancelled_version, self.target_version)
        self.target = None
        self.last_source = None
        if self.follower is not None:
            self.follower.hold()
        if reason is not None:
            # Newer version numbers already in the SSH pipe can still belong
            # to the expired trajectory. Wait for the client's stop barrier.
            self.awaiting_stop = True
            self.emit({"type": "motion_stopped", "reason": reason,
                       "version": self.cancelled_version, "applied": self.applied[:],
                       "message": "Target source expired; holding last published position"})

    def _read_positions(self, request_id, recovery_id):
        positions = validate_pose(self.hand.read_positions())
        feedback = {"type": "positions", "positions": positions, "id": request_id,
                    "axis_order": AXIS_ORDER, "unit": "percent"}
        if recovery_id is not None:
            feedback["recovery_id"] = recovery_id
        # Feedback refresh is explicitly requested, not inserted every two idle
        # seconds or at motion start. Blocking CAN reads never interrupt motion.
        self.applied = positions[:]
        self.follower = SmoothFollower(positions)
        self.next_tick = self.clock() + TICK_INTERVAL
        self.emit(feedback)

    def handle(self, message, received_at=None):
        if not isinstance(message, dict):
            raise ValueError("Expected JSON object")
        command = message.get("command")
        request_id = message.get("id")
        if command not in {"set_pose", "read_positions", "stop", "ping", "close"}:
            raise ValueError("Unknown command")
        now = self.clock()
        self.last_command = now
        if self.closed:
            return
        if command == "close":
            self.cancel()
            self.closed = True
        elif command == "read_positions":
            if self.pending_read is None:
                self.pending_read = (request_id, None)
            self.emit({"type": "ack", "command": command, "id": request_id,
                       "deferred": True})
            return
        elif command == "stop":
            self.cancel()
            self.awaiting_stop = False
            recovery_id = message.get("recovery_id")
            if recovery_id is not None:
                if isinstance(recovery_id, bool) or not isinstance(recovery_id, int) or recovery_id < 0:
                    raise ValueError("Invalid recovery identifier")
                self.cancelled_version = max(self.cancelled_version, recovery_id)
                self.pending_read = (request_id, recovery_id)
            elif self.pending_read is None or self.pending_read[1] is None:
                self.pending_read = None
        elif command == "set_pose":
            target = validate_pose(message.get("pose"))
            version = message.get("version", request_id if isinstance(request_id, int) else 0)
            if isinstance(version, bool) or not isinstance(version, int) or version < 0:
                raise ValueError("Target version must be a nonnegative integer")
            received_at = now if received_at is None else received_at
            if self.target is not None and now - self.last_source > SOURCE_TIMEOUT:
                self.cancel("source_timeout")
            completed = self.target is None and version == self.target_version
            reading_hold = self.pending_read is not None and self.pending_read[1] is not None
            stale = self.awaiting_stop or reading_hold or version <= self.cancelled_version or version < self.target_version
            if not stale and not completed and now - received_at > SOURCE_TIMEOUT:
                self.target_version = version
                self.cancel("source_timeout")
                stale = True
            if stale:
                self.emit({"type": "ack", "command": command, "id": request_id,
                           "version": version, "rejected": "stale_target", "reached": False,
                           "target": target, "applied": self.applied[:]})
                return
            if completed:
                # An endpoint ACK can cross a retry on the wire. The hand is
                # already holding this version; do not start another lease.
                self.emit({"type": "ack", "command": command, "id": request_id,
                           "version": version, "reached": True, "target": target,
                           "applied": self.applied[:]})
                return
            self.target, self.target_id, self.target_version = target, request_id, version
            self.last_source = received_at
            # No CAN write here: network timing and 50 Hz motor timing are separate.
            return
        self.emit({"type": "ack", "command": command, "id": request_id})

    def tick(self):
        now = self.clock()
        if self.closed:
            return
        if hasattr(self.hand, "check_responses"):
            self.hand.check_responses()
        if self.target is not None and now - self.last_source > SOURCE_TIMEOUT:
            self.cancel("source_timeout")
        if self.target is None:
            self.write_times.clear()
            if self.pending_read is not None:
                request, self.pending_read = self.pending_read, None
                self._read_positions(*request)
            self.next_tick = now + TICK_INTERVAL
            return
        if now + 1e-9 < self.next_tick:
            return
        if self.last_write_time is not None and now-self.last_write_time < TICK_INTERVAL*.5-1e-9:
            self.next_tick = self.last_write_time + TICK_INTERVAL
            return
        # Skip missed clock ticks. Never publish a burst to catch up after a pause.
        self.next_tick += TICK_INTERVAL
        # Preserve clock phase under ordinary scheduler jitter; after a real
        # missed period start a fresh period, with no burst of catch-up writes.
        if self.next_tick <= now + 1e-9:
            self.next_tick = now + TICK_INTERVAL
        target = self.target[:]
        position, velocities, reached = self.follower.step(target)
        self.hand.set_pose(position, velocities)
        self.last_write_time = now
        self.applied = position
        self.published += 1
        self.write_times.append(now)
        self.write_times = self.write_times[-100:]
        if now-self.last_timing_report >= 1 and len(self.write_times) >= 10:
            gaps = [b-a for a,b in zip(self.write_times,self.write_times[1:])]
            self.emit({"type":"timing", "hz":len(gaps)/sum(gaps),
                       "max_gap_ms":max(gaps)*1000, "samples":len(gaps)})
            self.last_timing_report = now
        self.emit({"type": "ack", "command": "set_pose", "id": self.target_id,
                   "version": self.target_version, "target": target, "applied": position[:],
                   "velocity": velocities, "reached": reached, "published_count": self.published,
                   "meaning": "published_to_CAN_not_motion_confirmation"})
        if reached:
            self.target = None
            self.last_source = None


def acquire_lock():
    import fcntl
    directory = Path.home() / ".hand_workbench"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = (directory / "right_hand.lock").open("a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RuntimeError("Another Hand Workbench client owns the right hand; disconnect it first")
    return handle


def run_session(session, messages, quit_event):
    """One clock owns all writes; EOF wins over every pending target."""
    try:
        while not quit_event.is_set() and not session.closed:
            timeout = max(0.0, min(TICK_INTERVAL, session.next_tick - session.clock()))
            try:
                received_at, message = messages.get(timeout=timeout)
            except queue.Empty:
                message = None
            if quit_event.is_set():
                break
            if message is not None:
                session.handle(message, received_at)
                # Coalesce queued frames before the next motor tick. Preserve
                # control order, but never replay a backlog as a motion burst.
                for _ in range(63):
                    if quit_event.is_set() or session.closed:
                        break
                    try:
                        received_at, message = messages.get_nowait()
                    except queue.Empty:
                        break
                    session.handle(message, received_at)
            if quit_event.is_set() or session.closed:
                break
            session.tick()
            if session.clock() - session.last_command > IDLE_TIMEOUT:
                raise TimeoutError("Client heartbeat expired; holding last commanded target")
    finally:
        session.cancel()


def main():
    def emit(event):
        print(json.dumps(event, ensure_ascii=True, allow_nan=False), flush=True)

    lock = None
    hand = None
    quit_event = threading.Event()
    messages = queue.Queue(maxsize=64)

    def read_stdin():
        try:
            for line in sys.stdin:
                if len(line) > 4096:
                    raise ValueError("Oversize command")
                messages.put((time.monotonic(), json.loads(line)), timeout=0.5)
        except Exception:
            pass
        finally:
            quit_event.set()  # EOF makes main drop all unprocessed targets.

    try:
        lock = acquire_lock()
        hand = HandAdapter()
        session = Session(hand, emit)
        signal.signal(signal.SIGTERM, lambda *_: quit_event.set())
        signal.signal(signal.SIGINT, lambda *_: quit_event.set())
        session.start()
        threading.Thread(target=read_stdin, daemon=True).start()
        run_session(session, messages, quit_event)
    except Exception as exc:
        emit({"type": "error", "message": str(exc)})
        return 1
    finally:
        if hand is not None:
            hand.close()
        if lock is not None:
            lock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
