"""No hardware writes: protocol/session tests use an in-memory right hand."""
import io
import json
import math
import struct
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import robot_bridge as bridge
import transport


class FakeHand:
    unit_mode = 0
    raw_positions = [0] * 6

    def __init__(self):
        self.positions = [0.0] * 6
        self.writes = []
        self.velocities = []
        self.write_times = []
        self.reads = 0
        self.closed = False

    def start(self):
        return self.read_positions()

    def read_positions(self):
        self.reads += 1
        return self.positions[:]

    def set_pose(self, pose, velocities):
        self.writes.append(pose[:])
        self.velocities.append(velocities[:])
        self.write_times.append(time.monotonic())
        self.positions = pose[:]

    def close(self):
        self.closed = True


class SessionTests(unittest.TestCase):
    def test_feedback_units_and_thumb_order(self):
        self.assertEqual(bridge.feedback_to_pose([100, 200, 300, 400, 500, 600], 0),
                         [20, 10, 30, 40, 50, 60])
        pose = bridge.feedback_to_pose([0, 121, 0, 0, 0, 0], 1, [0] * 6,
                                       [60, 89, 81, 81, 81, 81])
        self.assertAlmostEqual(pose[0], 121 / 8.9)
        self.assertEqual(pose[1:], [0] * 5)
        with self.assertRaises(RuntimeError):
            bridge.feedback_to_pose([0] * 6, 1)
        with self.assertRaises(RuntimeError):
            bridge.feedback_to_pose([0] * 6, 2)

    def test_connect_read_stop_close_are_motion_free(self):
        hand, events = FakeHand(), []
        session = bridge.Session(hand, events.append)
        session.start()
        session.handle({"command": "read_positions"})
        session.handle({"command": "stop"})
        session.handle({"command": "close"})
        self.assertEqual(hand.writes, [])
        self.assertTrue(session.closed)
        self.assertEqual(events[0]["type"], "ready")

    def create_session(self):
        self.now = 0.0
        hand, events = FakeHand(), []
        session = bridge.Session(hand, events.append, clock=lambda: self.now)
        session.start()
        return session, hand, events

    def advance(self, session, count=1, refresh=None, version=1):
        for _ in range(count):
            self.now += bridge.TICK_INTERVAL
            if refresh is not None:
                session.handle({"command": "set_pose", "pose": refresh, "version": version})
            session.tick()

    def test_speed_acceleration_bounded_and_final_pose_retained(self):
        session, hand, events = self.create_session()
        self.advance(session, 100, [100] * 6)
        self.assertEqual(hand.writes[-1], [100] * 6)
        self.assertTrue(events[-1]["reached"])
        previous, velocity = [0] * 6, [0] * 6
        for pose, speeds in zip(hand.writes, hand.velocities):
            self.assertLessEqual(max(abs(a-b) for a, b in zip(previous, pose)),
                                 bridge.MAX_SLEW_PER_SECOND * bridge.TICK_INTERVAL + 1e-8)
            self.assertLessEqual(max(abs(a-b) for a, b in zip(velocity, speeds)),
                                 bridge.MAX_ACCELERATION * bridge.TICK_INTERVAL + 1e-8)
            previous, velocity = pose, speeds
        count = len(hand.writes)
        session.handle({"command": "stop"})
        self.advance(session, 10)
        session.handle({"command": "close"})
        self.assertEqual(len(hand.writes), count)
        self.assertEqual(hand.positions, [100] * 6)

    def test_network_delivery_never_writes_and_clock_fills_network_jitter(self):
        session, hand, _ = self.create_session()
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 1})
        self.assertEqual(hand.writes, [])
        for i in range(1, 11):
            # Deliberately irregular target arrivals; motor writes stay 50 Hz.
            if i in (2, 5, 9):
                session.handle({"command": "set_pose", "pose": [100] * 6, "version": i})
            self.advance(session)
            self.assertEqual(len(hand.writes), i)
        self.assertTrue(all(b[0] > a[0] for a, b in zip(hand.writes, hand.writes[1:])))

    def test_absolute_clock_keeps_phase_and_reports_measured_rate(self):
        session,hand,events=self.create_session()
        for i in range(1,101):
            self.now=i*.02+(.001 if i%2 else 0)
            session.handle({'command':'set_pose','pose':[i*.2]*6,'version':i})
            session.tick()
        self.assertEqual(len(hand.writes),100)
        reports=[e for e in events if e['type']=='timing']
        self.assertTrue(reports)
        self.assertAlmostEqual(reports[-1]['hz'],50,delta=.1)
        self.assertLess(reports[-1]['max_gap_ms'],21.01)

    def test_endpoint_retry_after_feedback_keeps_the_hand_idle(self):
        session, hand, events = self.create_session()
        pose = {"command": "set_pose", "version": 8, "pose": [0] * 6}
        session.handle(pose)
        self.advance(session)
        self.assertTrue(events[-1]["reached"])
        hand.positions = [4] * 6  # Actual feedback can differ from the final setpoint.
        session.handle({"command": "read_positions"})
        self.advance(session)
        count = len(hand.writes)
        self.now += bridge.SOURCE_TIMEOUT + .1
        session.handle(pose, received_at=0)
        self.advance(session, 25)
        self.assertTrue(events[-1]["reached"])
        self.assertIsNone(session.target)
        self.assertEqual(len(hand.writes), count)
        self.assertEqual(hand.positions, [4] * 6)
        self.assertFalse(any(e["type"] == "motion_stopped" for e in events))

    def test_delayed_tick_never_catches_up_in_a_burst_or_large_step(self):
        session, hand, _ = self.create_session()
        session.handle({"command": "set_pose", "pose": [100] * 6})
        self.now = .12
        session.tick()
        self.assertEqual(len(hand.writes), 1)
        self.assertAlmostEqual(hand.writes[-1][0], .64)
        session.tick()
        self.now += .01
        session.tick()
        self.assertEqual(len(hand.writes), 1)
        self.now += .01
        session.tick()
        self.assertEqual(len(hand.writes), 2)

    def test_source_timeout_cancels_and_ping_cannot_renew_it(self):
        session, hand, events = self.create_session()
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 10})
        for _ in range(20):
            session.handle({"command": "ping"})
            self.advance(session)
        count, held = len(hand.writes), hand.positions[:]
        self.assertGreater(count, 0)
        self.assertLess(held[0], 100)
        self.assertTrue(any(e.get("reason") == "source_timeout" for e in events))
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 10})
        self.advance(session, 10)
        self.assertEqual(len(hand.writes), count)
        self.assertEqual(hand.positions, held)
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 11})
        self.advance(session)
        self.assertEqual(len(hand.writes), count)  # in-flight newer frame of the same expired action
        session.handle({"command": "stop", "id": 15, "recovery_id": 12})
        session.handle({"command": "read_positions", "id": 16})  # must not replace recovery read
        self.advance(session)
        self.assertEqual(events[-1]["positions"], held)
        self.assertEqual(events[-1]["recovery_id"], 12)
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 11})
        self.advance(session)
        self.assertEqual(len(hand.writes), count)
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 13})
        self.advance(session)
        self.assertGreater(len(hand.writes), count)

    def test_stop_and_eof_discard_unfinished_motion_without_reset(self):
        for command in ("stop", "close", "EOF"):
            session, hand, _ = self.create_session()
            self.advance(session, 5, [100] * 6)
            held, count = hand.positions[:], len(hand.writes)
            if command == "EOF":
                pending, quit_event = queue.Queue(), threading.Event()
                pending.put((self.now, {"command": "set_pose", "pose": [0] * 6, "version": 2}))
                quit_event.set()
                bridge.run_session(session, pending, quit_event)
            else:
                session.handle({"command": command})
            self.advance(session, 30)
            self.assertEqual(hand.positions, held)
            self.assertEqual(len(hand.writes), count)
            self.assertIsNone(session.target)

    def test_read_is_deferred_and_idle_motion_start_has_no_hidden_read(self):
        session, hand, _ = self.create_session()
        self.advance(session, 2, [100] * 6)
        session.handle({"command": "read_positions", "id": 12})
        self.advance(session, 2, [100] * 6)
        self.assertEqual(hand.reads, 1)
        session.handle({"command": "stop"})
        self.now += 10
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 2})
        session.tick()
        self.assertEqual(hand.reads, 1)
        self.assertLess(hand.writes[-1][0], 15)

    def test_reject_invalid_unapproved_and_stale_commands(self):
        session, hand, events = self.create_session()
        for pose in ([0] * 5, [float("nan")] * 6, [101] * 6, [True] * 6):
            with self.assertRaises(ValueError):
                session.handle({"command": "set_pose", "pose": pose})
        for command in ("calibrate", "open", "set_bus", "write_register"):
            with self.assertRaises(ValueError):
                session.handle({"command": command})
        self.now = 1
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 5}, received_at=0)
        session.tick()
        self.assertEqual(hand.writes, [])
        self.assertEqual(events[-1]["rejected"], "stale_target")
        session.handle({"command": "stop"})
        session.handle({"command": "set_pose", "pose": [25] * 6, "version": 6})
        session.handle({"command": "set_pose", "pose": [100] * 6, "version": 5})
        self.assertEqual(session.target, [25] * 6)

    def test_sine_following_preserves_velocity_between_targets(self):
        follower = bridge.SmoothFollower([50] * 6)
        previous_velocity = [0] * 6
        positions = []
        for tick in range(300):
            target = 50 + 40 * math.sin(tick * .02 * 2 * math.pi / 1.6)
            pose, velocity, _ = follower.step([target] * 6)
            self.assertLessEqual(max(abs(v-p) for v, p in zip(velocity, previous_velocity)), 32.00001)
            previous_velocity = velocity
            positions.append(pose[0])
        # Fast enough to retain > 90% of the source wave amplitude after warmup.
        self.assertGreater(max(positions[100:]) - min(positions[100:]), 72)


class ProtocolTests(unittest.TestCase):
    limits = ([0] * 6, [60, 89, 81, 81, 81, 81], [145, 160, 130, 130, 130, 130])

    def test_time_control_retains_axis_units_and_allows_slow_sub_degree_steps(self):
        words=bridge.position_time_words([50,25,12.3,20,0,100],1,*self.limits[:2])
        self.assertEqual(words[::2],[150,445,100,162,0,810])
        self.assertEqual(words[1::2],[40]*6)
        words=bridge.position_time_words([12.34,56.78,30.25,40.36,50.47,60.58],0,*self.limits[:2])
        self.assertEqual(words[::2],[568,123,302,404,505,606])
        for invalid in (0,2001,True,20.1):
            with self.assertRaises(ValueError):
                bridge.position_time_words([0]*6,1,*self.limits[:2],duration_ms=invalid)

    def test_normalized_encoding_preserves_tenths_and_swaps_only_thumb_axes(self):
        words = bridge.position_velocity_words([12.34, 56.78, 30.25, 40.36, 50.47, 60.58],
                                                [10, -20, 30, -40, 50, -60], 0, *self.limits)
        self.assertEqual(words[::2], [568, 123, 302, 404, 505, 606])
        self.assertTrue(all(1 <= v <= 1000 for v in words[1::2]))
        self.assertEqual(words[1], round(20 * 1.15 * .6 / 145 * 1000))

    def test_actual_robot_physical_mode_uses_range_and_degrees_per_second(self):
        words = bridge.position_velocity_words([50, 25, 12.3, 20, 0, 100], [20] * 6,
                                                1, *self.limits)
        self.assertEqual(words[::2], [150, 445, 100, 162, 0, 810])
        self.assertEqual(words[1::2], [14, 20, 19, 19, 19, 19])
        slow = bridge.position_velocity_words([0] * 6, [0] * 6, 1, *self.limits)
        self.assertTrue(all(v >= 1 for v in slow[1::2]))
        fast = bridge.position_velocity_words([100] * 6, [1000] * 6, 1, *self.limits)
        self.assertEqual(fast[1::2], self.limits[2])

    def test_adapter_writes_only_documented_position_time_right_hand_frame(self):
        class Protocol:
            @staticmethod
            def build_modbus_frame(device, function, payload):
                self.assertEqual((device, function), (127, 0x10))
                return payload
            @staticmethod
            def pack_canfd(device, master, payload):
                self.assertEqual((device, master), (127, 0))
                return payload
        class Ros:
            bus, device_id = 6, 127
            def send_frame(self, frame):
                self.frame = frame
        hand = bridge.HandAdapter()
        hand.protocol, hand.ros, hand.unit_mode = Protocol(), Ros(), 1
        hand.minimum, hand.maximum, hand.max_speed = self.limits
        hand.set_pose([50] * 6, [20] * 6)
        self.assertEqual(struct.unpack(">HHB", hand.ros.frame[:5]), (1010, 12, 24))
        self.assertEqual(struct.unpack('>12H',hand.ros.frame[5:])[1::2],(40,)*6)
        self.assertEqual(len(hand.ros.frame), 29)
        hand.ros.bus = 5
        with self.assertRaises(RuntimeError):
            hand.set_pose([50] * 6, [20] * 6)

    def test_write_replies_are_drained_and_valid_hardware_rejection_is_not_hidden(self):
        hand = bridge.HandAdapter()
        hand.protocol = SimpleNamespace(unpack_canfd_id=lambda _: (127, 1, 5),
                                        crc16_modbus=lambda _: 0x1234)
        def message(data, bus=6):
            return SimpleNamespace(bus=bus, frame=SimpleNamespace(can_id=1, data=data))
        wrong_bus = message(bytes([127, 0x90, 2, 0x34, 0x12]), bus=5)
        bad_crc = message(bytes([127, 0x90, 2, 0, 0]))
        hand.ros = SimpleNamespace(_lock=threading.Lock(), _rx_frames=[wrong_bus, bad_crc])
        hand.check_responses()
        self.assertEqual(hand.ros._rx_frames, [])
        hand.ros._rx_frames.append(message(bytes([127, 0x90, 2, 0x34, 0x12])))
        with self.assertRaisesRegex(RuntimeError, "position/time.*exception 2"):
            hand.check_responses()
        self.assertEqual(hand.ros._rx_frames, [])


class OutputPipe:
    def __init__(self):
        self.lines = queue.Queue()

    def __iter__(self):
        while True:
            line = self.lines.get()
            if line is None:
                return
            yield line


class InputPipe:
    def __init__(self, process):
        self.process = process

    def write(self, text):
        message = json.loads(text)
        if self.process.block_write and message["command"] == "set_pose":
            self.process.write_blocked.set()
            self.process.done.wait(5)
            raise BrokenPipeError("simulated blocked SSH pipe")
        if self.process.done.is_set():
            raise BrokenPipeError()
        if self.process.drop_poses and message["command"] == "set_pose":
            return
        self.process.inbox.put((time.monotonic(), message))

    def flush(self):
        pass

    def close(self):
        self.process.quit_event.set()


class FakeProcess:
    def __init__(self):
        self.stdout = OutputPipe()
        self.stderr = io.StringIO("")
        self.inbox = queue.Queue()
        self.done = threading.Event()
        self.quit_event = threading.Event()
        self.hand = FakeHand()
        self.returncode = None
        self.block_write = False
        self.drop_poses = False
        self.write_blocked = threading.Event()
        self.stdin = InputPipe(self)
        threading.Thread(target=self.server, daemon=True).start()

    def server(self):
        def emit(event):
            self.stdout.lines.put(json.dumps(event) + "\n")
        session = bridge.Session(self.hand, emit)
        session.start()
        bridge.run_session(session, self.inbox, self.quit_event)
        self.returncode = 0
        self.hand.close()
        self.done.set()
        self.stdout.lines.put(None)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired("fake ssh", timeout)
        return self.returncode

    def kill(self):
        self.returncode = -9
        self.done.set()
        self.quit_event.set()
        self.stdout.lines.put(None)


def wait_event(events, kind, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            event = events.get(timeout=.1)
            if event.get("type") == kind:
                return event
            if event.get("type") == "error":
                raise AssertionError(event)
        except queue.Empty:
            pass
    raise AssertionError("Missing event " + kind)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.processes = []
        def create(*args, **kwargs):
            process = FakeProcess()
            self.processes.append(process)
            return process
        self.run_patch = patch.object(transport.subprocess, "run", return_value=
                                      subprocess.CompletedProcess([], 0, b"", b""))
        self.popen_patch = patch.object(transport.subprocess, "Popen", side_effect=create)
        self.run_patch.start()
        self.popen_patch.start()
        self.events = queue.Queue()
        self.client = transport.Transport(self.events.put)

    def tearDown(self):
        self.client.close()
        if self.client._thread:
            self.client._thread.join(timeout=3)
        self.run_patch.stop()
        self.popen_patch.stop()

    def test_readonly_connect_and_complete_single_last_target(self):
        self.client.connect()
        wait_event(self.events, "ready")
        hand = self.processes[-1].hand
        self.assertEqual(hand.writes, [])
        # Only one user set_pose call; transport retries until full endpoint.
        self.client.set_pose([100] * 6)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and hand.positions != [100] * 6:
            self.client.touch()
            time.sleep(.02)
        self.assertEqual(hand.positions, [100] * 6)
        self.client.close()
        wait_event(self.events, "disconnected")
        self.assertEqual(hand.positions, [100] * 6)
        self.assertNotIn([0] * 6, hand.writes)

    def test_bridge_error_survives_disconnect_cleanup(self):
        self.client.connect()
        wait_event(self.events, "ready")
        self.processes[-1].stdout.lines.put(json.dumps({
            "type": "error", "message": "设备只读失败：测试原因"
        }) + "\n")
        deadline = time.monotonic() + 4
        disconnected = None
        while time.monotonic() < deadline:
            try:
                event = self.events.get(timeout=.1)
            except queue.Empty:
                continue
            if event.get("type") == "disconnected":
                disconnected = event
                break
        self.assertIsNotNone(disconnected)
        self.assertEqual(disconnected["message"], "设备只读失败：测试原因")

    def test_stop_cancels_latest_target_and_holds(self):
        self.client.connect()
        wait_event(self.events, "ready")
        hand = self.processes[-1].hand
        self.client.set_pose([100] * 6)
        time.sleep(.15)
        self.client.stop()
        time.sleep(.15)
        stopped = hand.positions[:]
        time.sleep(.2)
        self.assertEqual(hand.positions, stopped)
        self.assertGreater(stopped[0], 0)
        self.assertLess(stopped[0], 100)

    def test_background_sender_cannot_outlive_gui_liveness_lease(self):
        self.client.connect()
        wait_event(self.events, "ready")
        hand = self.processes[-1].hand
        self.client.set_pose([100] * 6)
        # Deliberately no GUI touch: transport ping must not finish this target.
        event = wait_event(self.events, "motion_stopped")
        self.assertEqual(event["reason"], "ui_timeout")
        time.sleep(.08)
        held = hand.positions[:]
        time.sleep(.35)
        self.assertEqual(hand.positions, held)
        self.assertGreater(held[0], 0)
        self.assertLess(held[0], 100)

    def test_expired_source_waits_for_gui_and_readback_before_fresh_motion(self):
        self.client.connect()
        wait_event(self.events, "ready")
        hand = self.processes[-1].hand
        self.client.set_pose([100] * 6)
        pause = wait_event(self.events, "motion_stopped")
        recovery_id = pause["recovery_id"]
        self.assertEqual(self.client.recovery_id, recovery_id)
        self.client.stop()  # Manual disarm must preserve the outstanding read.
        self.client.read_positions()
        self.client.set_pose([90] * 6)
        feedback = wait_event(self.events, "positions")
        held = feedback["positions"]
        self.assertEqual(feedback["recovery_id"], recovery_id)
        self.assertEqual(hand.positions, held)
        self.assertTrue(self.client.connected)
        self.assertFalse(self.client.finish_recovery(recovery_id - 1))
        self.client.set_pose([85] * 6)  # GUI has not consumed the matching feedback yet.
        self.assertIsNone(self.client._pose)
        self.assertTrue(self.client.finish_recovery(recovery_id))
        self.assertFalse(self.client.finish_recovery(recovery_id))
        self.assertIsNone(self.client.recovery_id)
        time.sleep(.08)
        self.assertEqual(hand.positions, held)
        writes = len(hand.writes)
        new_pose = held.copy()
        new_pose[2] += 3
        self.client.set_pose(new_pose)
        deadline = time.monotonic() + 1
        while hand.positions != new_pose and time.monotonic() < deadline:
            self.client.touch()
            time.sleep(.01)
        self.assertEqual(hand.positions, new_pose)
        self.assertTrue(all(p[:2] == held[:2] and p[3:] == held[3:] for p in hand.writes[writes:]))

    def test_bridge_timeout_drops_newer_buffered_versions_and_repeated_notifications(self):
        self.client.connect()
        wait_event(self.events, "ready")
        process = self.processes[-1]
        self.client.set_pose([100] * 6)
        wait_event(self.events, "ack")
        process.drop_poses = True
        deadline = time.monotonic() + 1.5
        while self.client.recovery_id is None and time.monotonic() < deadline:
            self.client.set_pose([95] * 6)
            time.sleep(.015)
        pause = wait_event(self.events, "motion_stopped")
        self.assertEqual(pause["reason"], "source_timeout")
        self.assertGreater(pause["recovery_id"], pause["version"] + 1)
        feedback = wait_event(self.events, "positions")
        self.assertEqual(feedback["recovery_id"], pause["recovery_id"])
        self.assertEqual(pause["applied"], feedback["positions"])
        process.drop_poses = False
        self.assertTrue(self.client.finish_recovery(feedback["recovery_id"]))
        process.stdout.lines.put(json.dumps({"type": "motion_stopped", "reason": "source_timeout",
                                             "version": pause["version"]}) + "\n")
        new_pose = feedback["positions"].copy()
        new_pose[0] += 2
        self.client.set_pose(new_pose)
        deadline = time.monotonic() + 1
        while process.hand.positions != new_pose and time.monotonic() < deadline:
            self.client.touch()
            time.sleep(.01)
        self.assertEqual(process.hand.positions, new_pose)
        self.assertIsNone(self.client.recovery_id)
        self.assertTrue(self.client.connected)

    def test_high_resolution_endpoint_ack_and_robot_clock_cadence(self):
        self.client.connect()
        ready = wait_event(self.events, "ready")
        self.assertEqual(ready["control_mode"], "position_time")
        self.assertEqual(ready['movement_ms'],40)
        hand = self.processes[-1].hand
        target = [43.25, 57.13, 61.72, 32.27, 45.87, 78.19]
        self.client.set_pose(target)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and hand.positions != target:
            self.client.touch()
            time.sleep(.02)
        self.assertEqual(hand.positions, target)
        self.assertGreater(len(hand.writes), 20)
        gaps = [b-a for a, b in zip(hand.write_times, hand.write_times[1:])]
        # Permit loaded CI scheduling, while rejecting the previous 65 ms gate.
        self.assertLess(sum(gaps) / len(gaps), .04)
        # Absolute scheduling compensates a late tick with a shorter following
        # interval; the anti-burst guard still enforces half a nominal period.
        self.assertGreaterEqual(min(gaps), .009)
        deadline = time.monotonic() + 1
        while self.client._pose is not None and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertIsNone(self.client._pose)

    def test_old_reader_cannot_halt_or_mutate_new_session(self):
        old_halt, old_wake = threading.Event(), threading.Event()
        self.client._generation = 2
        self.client._halt = threading.Event()
        self.client._ready = True
        class OldProcess:
            stdout = [json.dumps({"type": "error", "message": "old session"})]
        self.client._reader(OldProcess(), 1, old_halt, old_wake)
        self.assertTrue(self.client.connected)
        self.assertFalse(self.client._halt.is_set())
        self.assertTrue(old_halt.is_set())
        self.assertTrue(self.events.empty())

    def test_old_recovery_cannot_release_a_reconnected_hand(self):
        self.client.connect()
        wait_event(self.events, "ready")
        self.client.set_pose([100] * 6)
        old_id = wait_event(self.events, "motion_stopped")["recovery_id"]
        self.client.close()
        self.assertIsNone(self.client.recovery_id)
        self.client.connect()
        wait_event(self.events, "ready")
        self.client.set_pose([100] * 6)
        new_id = wait_event(self.events, "motion_stopped")["recovery_id"]
        new_feedback = wait_event(self.events, "positions")
        self.assertEqual(new_feedback["recovery_id"], new_id)
        self.assertGreater(new_id, old_id)
        self.assertFalse(self.client.finish_recovery(old_id))
        self.assertTrue(self.client.finish_recovery(new_id))

    def test_gui_calls_do_not_wait_for_blocked_pipe(self):
        self.client.connect()
        wait_event(self.events, "ready")
        process = self.processes[-1]
        process.block_write = True
        self.client.set_pose([50] * 6)
        self.assertTrue(process.write_blocked.wait(1))
        start = time.monotonic()
        self.client.set_pose([25] * 6)
        self.client.stop()
        self.client.close()
        self.assertLess(time.monotonic() - start, .15)
        self.assertTrue(process.done.wait(2))
        self.assertEqual(process.hand.writes, [])

    def test_close_then_immediate_connect_reconnects(self):
        self.client.connect()
        wait_event(self.events, "ready")
        self.client.close()
        self.client.connect()
        wait_event(self.events, "ready")
        self.assertEqual(len(self.processes), 2)
        self.assertTrue(self.client.connected)
        self.assertEqual(self.processes[0].hand.writes, [])
        self.assertEqual(self.processes[1].hand.writes, [])

    def test_ssh_arguments_cannot_inject_shell_commands(self):
        for host in ("-oProxyCommand=calc", "127.0.0.1;rm -rf /", "$(whoami)"):
            with self.assertRaises(ValueError):
                transport.ssh_command(host, "bxi")
        with self.assertRaises(ValueError):
            transport.ssh_command("127.0.0.1", "bxi;id")
        self.assertIn("BatchMode=yes", transport.ssh_command("192.0.2.1", "bxi"))


if __name__ == "__main__":
    unittest.main()
