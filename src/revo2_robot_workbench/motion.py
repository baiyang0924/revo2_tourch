"""Validated six-axis gestures, local storage, playback and timed recording.

All motor targets are percentages. Axis order is thumb opposition, thumb flexion,
index, middle, ring, little. Frame.duration is the transition time FROM the
previous pose TO that frame's pose. A repeated pose is an explicit hold.
Playback never appends an open/reset frame and performs no hardware I/O.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import tempfile
import uuid
from typing import Iterable, Sequence


AXIS_NAMES = ("拇指横向", "拇指弯曲", "食指", "中指", "无名指", "小指")
OPEN_POSE = (0.0,) * 6
SCHEMA_VERSION = 1
MAX_FRAMES = 20000
MAX_DURATION = 3600.0


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}必须为数字")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name}必须为有限数字")
    return value


def validate_pose(values: Sequence[float]) -> tuple[float, ...]:
    if not isinstance(values, (tuple, list)) or len(values) != 6:
        raise ValueError("姿态必须包含六个电机值")
    result = tuple(_number(value, "电机值") for value in values)
    if any(value < 0 or value > 100 for value in result):
        raise ValueError("电机值必须在 0–100 之间")
    return result


def _text(value: object, name: str, limit: int, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{name}必须为不超过 {limit} 字的文字")
    if not allow_empty and not value.strip():
        raise ValueError(f"{name}不能为空")
    return value


@dataclass
class Frame:
    pose: Sequence[float]
    duration: float

    def __post_init__(self) -> None:
        self.pose = validate_pose(self.pose)
        self.duration = _number(self.duration, "帧时长")
        if not 0 <= self.duration <= 300:
            raise ValueError("每帧时长必须在 0–300 秒之间")


@dataclass
class Gesture:
    id: str
    name: str
    category: str
    description: str
    frames: list[Frame]

    def __post_init__(self) -> None:
        self.id = _text(self.id, "手势编号", 128)
        self.name = _text(self.name, "手势名称", 120)
        self.category = _text(self.category, "手势分类", 80)
        self.description = _text(self.description, "手势说明", 4000, True)
        if not isinstance(self.frames, (list, tuple)) or not 1 <= len(self.frames) <= MAX_FRAMES:
            raise ValueError(f"动作必须包含 1–{MAX_FRAMES} 帧")
        if any(not isinstance(frame, Frame) for frame in self.frames):
            raise ValueError("动作帧格式不正确")
        # Revalidate even if a caller has edited an existing dataclass in place.
        self.frames = [Frame(frame.pose, frame.duration) for frame in self.frames]
        if self.duration > MAX_DURATION:
            raise ValueError("单个动作总时长不能超过一小时")

    @property
    def duration(self) -> float:
        return sum(frame.duration for frame in self.frames)

    @property
    def is_static(self) -> bool:
        return len(self.frames) == 1

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "category": self.category,
            "description": self.description,
            "frames": [{"pose": list(frame.pose), "duration": frame.duration} for frame in self.frames],
        }

    @classmethod
    def from_dict(cls, data: dict) -> Gesture:
        if not isinstance(data, dict) or set(data) != {"id", "name", "category", "description", "frames"}:
            raise ValueError("手势字段缺失或包含未知字段")
        rows = data["frames"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_FRAMES:
            raise ValueError("动作帧数量不正确")
        frames = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"pose", "duration"}:
                raise ValueError("动作帧字段不正确")
            frames.append(Frame(row["pose"], row["duration"]))
        return cls(data["id"], data["name"], data["category"], data["description"], frames)


def builtin_gestures() -> list[Gesture]:
    """Conservative demonstration targets; users calibrate to their own hand."""
    static_rows = [
        ("open", "舒展 · 张开", [0, 0, 0, 0, 0, 0], "张开六轴；也可使用界面的复位按钮。"),
        ("fist", "力量 · 握拳保持", [38, 72, 80, 80, 80, 80], "缓慢合拢后保持握拳，结束时不会自动张开。"),
        ("half_fist", "半握 · 待命", [20, 35, 42, 42, 42, 42], "轻微弯曲，保持自然半握姿态。"),
        ("point", "数字一 · 食指", [30, 60, 0, 78, 78, 78], "伸出食指表示一，其他手指弯曲。"),
        ("victory", "数字二 · V 字", [30, 58, 0, 0, 78, 78], "食指和中指伸直表示二，保持 V 字手势。"),
        ("three", "数字 · 三", [30, 58, 0, 0, 0, 78], "伸出食指、中指和无名指。"),
        ("four", "数字 · 四", [35, 65, 0, 0, 0, 0], "拇指内收，四指伸直。"),
        ("thumb_up", "认可 · 赞", [0, 0, 78, 78, 78, 78], "拇指两轴舒展，其他四指弯曲。"),
        ("rock", "舞台 · 摇滚", [28, 55, 0, 78, 78, 0], "食指与小指伸直。"),
        ("six", "数字 · 六", [0, 0, 78, 78, 78, 0], "拇指和小指舒展。"),
        ("pinch", "精巧 · 捏合预备", [52, 42, 52, 10, 10, 10], "拇指与食指接近的展示姿态，接触位置需要按实机校准。"),
        ("cup", "承托 · 杯形", [30, 28, 35, 42, 46, 50], "各指渐进弯曲，形成弧形承托姿态。"),
    ]
    gestures = [Gesture(f"builtin.{key}", name, "静态手势", description,
                        [Frame(pose, 1.6)]) for key, name, pose, description in static_rows]
    static = {key: tuple(pose) for key, _, pose, _ in static_rows}

    def add(key: str, name: str, description: str, frames: list[Frame]) -> None:
        gestures.append(Gesture(f"builtin.{key}", name, "连续演示", description, frames))

    def wave(reverse: bool = False) -> list[Frame]:
        # Samples belong to one continuous curve: adjacent fingers overlap,
        # rather than stopping at a series of isolated single-finger poses.
        period, total, interval, ramp = 1.6, 6.4, 0.02, 0.8
        frames = [Frame(OPEN_POSE, 0.5)]
        order = [5, 4, 3, 2] if reverse else [2, 3, 4, 5]

        def envelope(value: float) -> float:
            value = max(0.0, min(1.0, value))
            return value ** 3 * (10 + value * (-15 + 6 * value))

        for sample in range(1, round(total / interval) + 1):
            time = sample * interval
            strength = envelope(time / ramp) * envelope((total - time) / ramp)
            pose = [10 * strength, 8 * strength, 0, 0, 0, 0]
            for offset, axis in enumerate(order):
                phase_time = time - offset * period / 6
                if phase_time > 0:
                    pose[axis] = 30 * strength * (1 - math.cos(2 * math.pi * phase_time / period))
            frames.append(Frame(pose, interval))
        return frames

    add("wave", "流光 · 逐指波浪", "从食指起连续传递四轮波浪，1.6 秒一轮；相邻手指交叠运动，柔和起落后保持舒展。", wave())
    add("reverse_wave", "回响 · 反向波浪", "从小指到食指连续传递四轮波浪，1.6 秒一轮；相邻手指交叠运动。", wave(True))

    piano = [Frame([10, 10, 22, 22, 22, 22], 0.8)]
    for axis in [2, 4, 3, 5, 3, 2, 5, 4, 2, 3, 4, 5]:
        pose = [10, 10, 22, 22, 22, 22]
        pose[axis] = 56
        piano.extend([Frame(pose, 0.32), Frame([10, 10, 22, 22, 22, 22], 0.24)])
    add("piano", "指尖 · 空中钢琴", "交错点按四指，模拟钢琴演奏；结束保持轻弯准备位。", piano)

    breathing = [Frame(OPEN_POSE, 0.6)]
    for _ in range(3):
        breathing.extend([Frame([28, 48, 62, 62, 62, 62], 1.3),
                          Frame([28, 48, 62, 62, 62, 62], 0.25),
                          Frame([6, 8, 8, 8, 8, 8], 1.3)])
    add("breathing", "呼吸 · 柔和握合", "三轮舒缓握合与舒展，结束保持微弯。", breathing)

    cascade = [Frame(OPEN_POSE, 0.7)]
    pose = [0, 0, 0, 0, 0, 0]
    for axis in [5, 4, 3, 2, 1, 0]:
        pose[axis] = 32 if axis == 0 else 65
        cascade.append(Frame(pose.copy(), 0.65))
    cascade.append(Frame(pose.copy(), 0.7))
    for axis in [0, 1, 2, 3, 4, 5]:
        pose[axis] = 0
        cascade.append(Frame(pose.copy(), 0.65))
    add("cascade", "机械韵律 · 逐轴卷收", "小指先卷收、食指最后卷收；展开时先食指再中指，展示各轴独立运动。", cascade)

    taps = [Frame([15, 10, 8, 8, 8, 8], 0.6)]
    for axis in [2, 3, 4, 5]:
        for _ in range(2):
            pose = [15, 10, 8, 8, 8, 8]
            pose[axis] = 52
            taps.extend([Frame(pose, 0.45), Frame([15, 10, 8, 8, 8, 8], 0.45)])
    add("finger_taps", "点名 · 逐指双击", "每根手指连续点按两次；终点保持轻弯姿态。", taps)

    countup = [Frame(static["fist"], 0.8), Frame(static["fist"], 0.25)]
    for key in ["point", "victory", "three", "four", "open"]:
        countup.extend([Frame(static[key], 0.65), Frame(static[key], 0.6)])
    add("countup", "数数 · 一到五", "握拳准备，先伸食指表示一，再依次加入中指、无名指、小指和拇指；最终张开保持。", countup)

    countdown = []
    for key in ["open", "four", "three", "victory", "point", "fist"]:
        countdown.extend([Frame(static[key], 1.0), Frame(static[key], 0.7)])
    add("countdown", "倒计时 · 五到零", "依次展示五、四、三、二、一、零；二到一先收中指，食指最后收回，最终握拳保持。", countdown)

    thumb_base = [0, 0, 22, 22, 22, 22]
    thumb = [Frame(thumb_base, 0.8)]
    # Sample continuous curves rather than a handful of out/back corners.
    # The two solo pulses explain the axes, then an overlapping orbit shows
    # coordinated motion. C2 envelopes start and finish at rest.
    for axis in (0, 1):
        for sample in range(1, 101):
            phase = sample / 100
            pose = thumb_base[:]
            pose[axis] = (48 if axis == 0 else 58) * math.sin(math.pi * phase) ** 2
            thumb.append(Frame(pose, .02))
    for sample in range(1, 241):
        t = sample * .02
        u = min(1.0, t / .6, (4.8-t) / .6)
        envelope = u*u*u*(10 + u*(-15 + 6*u))
        phase = 2*math.pi*t/2.4
        aux = 24 * (1-math.cos(phase)) * envelope
        flex = 29 * (1-math.cos(phase-math.pi/2)) * envelope
        thumb.append(Frame([aux, flex, *thumb_base[2:]], .02))
    add("thumb_dual", "灵巧核心 · 拇指双轴", "横收、竖弯各做一轮连续舒展，再以两轮交叠环绕展示双轴协同，最后保持。", thumb)

    finale = []
    for key in ["open", "victory", "thumb_up", "rock", "point", "fist"]:
        finale.extend([Frame(static[key], 1.3), Frame(static[key], 0.65)])
    add("finale", "舞台谢幕 · 手势联奏", "张开、胜利、赞、摇滚、指引、握拳，最后握拳保持。", finale)
    return gestures


class Library:
    """User changes are atomically stored separately from built-in gestures.

    Invalid existing JSON is preserved: reading still provides built-ins, but
    writing is blocked and error explains why. Fix/move the file then reload().
    """
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._builtins = {gesture.id: gesture for gesture in builtin_gestures()}
        self._custom: dict[str, Gesture] = {}
        self.error: str | None = None
        self.reload()

    def reload(self) -> None:
        self.error = None
        self._custom = {}
        if not self.path.exists():
            return
        try:
            if self.path.stat().st_size > 32 * 1024 * 1024:
                raise ValueError("手势库文件超过 32 MB")
            document = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if not isinstance(document, dict) or set(document) != {"schema_version", "gestures"}:
                raise ValueError("手势库结构不正确")
            if type(document["schema_version"]) is not int or document["schema_version"] != SCHEMA_VERSION:
                raise ValueError("不支持的手势库版本")
            rows = document["gestures"]
            if not isinstance(rows, list) or len(rows) > 1000:
                raise ValueError("手势列表格式或数量不正确")
            loaded = {}
            for row in rows:
                gesture = Gesture.from_dict(row)
                if gesture.id in loaded:
                    raise ValueError("手势库包含重复编号")
                loaded[gesture.id] = gesture
            self._custom = loaded
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            self.error = f"手势库读取失败，原文件已保留，暂不能保存：{exc}"

    def gestures(self) -> list[Gesture]:
        merged = dict(self._builtins)
        merged.update(self._custom)
        return deepcopy(list(merged.values()))

    def get(self, gesture_id: str) -> Gesture:
        if gesture_id in self._custom:
            return deepcopy(self._custom[gesture_id])
        return deepcopy(self._builtins[gesture_id])

    def is_builtin(self, gesture_id: str) -> bool:
        return gesture_id in self._builtins

    def is_overridden(self, gesture_id: str) -> bool:
        return gesture_id in self._builtins and gesture_id in self._custom

    def save(self, gesture: Gesture) -> None:
        if not isinstance(gesture, Gesture):
            raise ValueError("只能保存有效的手势")
        validated = Gesture.from_dict(gesture.to_dict())
        custom = dict(self._custom)
        custom[validated.id] = validated
        if len(custom) > 1000:
            raise ValueError("自定义手势数量不能超过 1000")
        self._write(custom)

    def delete(self, gesture_id: str) -> None:
        if gesture_id not in self._custom:
            if gesture_id in self._builtins:
                raise ValueError("内置手势不能删除；可另存副本或覆盖后恢复默认")
            raise KeyError(gesture_id)
        custom = dict(self._custom)
        del custom[gesture_id]
        self._write(custom)

    def reset(self, gesture_id: str) -> None:
        if gesture_id not in self._builtins:
            raise ValueError("仅内置手势可恢复默认")
        if gesture_id in self._custom:
            self.delete(gesture_id)

    def _write(self, custom: dict[str, Gesture]) -> None:
        if self.error:
            raise RuntimeError(self.error)
        document = {"schema_version": SCHEMA_VERSION,
                    "gestures": [gesture.to_dict() for gesture in custom.values()]}
        data = json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False)
        if len(data.encode("utf-8")) > 32 * 1024 * 1024:
            raise ValueError("手势库超过 32 MB，请减少录制动作数量")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                             prefix=f".{self.path.name}.", suffix=".tmp",
                                             dir=self.path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            self._custom = deepcopy(custom)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()


class Playback:
    """One synchronous trajectory owner, driven by the GUI's monotonic clock.

    Starting another action cancels the old trajectory. Tick returns the exact
    terminal target once and then None. Stop/pause hold the last issued target.
    Shape-preserving cubic interpolation has continuous velocity between
    samples and stops at holds/trajectory boundaries. The analytic peak speed
    scales each action independently; its initial positioning move is also
    separate, so an earlier action cannot slow down a wave's cadence.
    max_rate is a peak, not an average. A downstream transport may impose a
    stricter rate limit.
    """
    def __init__(self, max_rate: float = 200.0):
        self.max_rate = _number(max_rate, "播放速度上限")
        if self.max_rate <= 0:
            raise ValueError("播放速度上限必须大于零")
        self.current_pose = OPEN_POSE
        self.running = False
        self.paused = False
        self.progress = 0.0
        self.label = "保持"
        self._segments: list[tuple[tuple, tuple, float, str, tuple, tuple]] = []
        self._index = 0
        self._elapsed = 0.0
        self._segment_elapsed = 0.0
        self._total = 0.0
        self._last_time = 0.0

    @property
    def duration(self) -> float:
        return self._total

    def start(self, gestures: Gesture | Iterable[Gesture], current_pose: Sequence[float],
              now: float, speed: float = 1.0) -> None:
        pose = validate_pose(current_pose)
        now = _number(now, "播放时间")
        speed = _number(speed, "播放速度")
        if not 0 < speed <= 10:
            raise ValueError("播放速度必须大于零且不超过十倍")
        selection = [gestures] if isinstance(gestures, Gesture) else list(gestures)
        if not selection:
            raise ValueError("请选择至少一个动作")
        segments = []
        boundaries = set()
        rate_groups = []
        source = pose
        for gesture in selection:
            if not isinstance(gesture, Gesture):
                raise ValueError("播放对象必须为手势")
            validated = Gesture.from_dict(gesture.to_dict())
            group_start = len(segments)
            for frame_index, frame in enumerate(validated.frames):
                duration = max(frame.duration / speed,
                               max(abs(a - b) for a, b in zip(source, frame.pose)) / self.max_rate)
                # An equal-pose, zero-time anchor carries no trajectory time.
                # A changed zero-time pose still receives a rate-limited move.
                if duration > 0:
                    segments.append((source, frame.pose, duration, validated.name))
                source = frame.pose
                if frame_index == 0 and len(segments) > group_start:
                    # Positioning at the first frame precedes the recorded or
                    # generated motion. Limit it independently, so entering a
                    # wave from a fist does not stretch all four wave cycles.
                    rate_groups.append((group_start, len(segments)))
                    boundaries.add(len(segments))
                    group_start = len(segments)
            if len(segments) > group_start:
                rate_groups.append((group_start, len(segments)))
            boundaries.add(len(segments))
        if not segments:
            segments = [(pose, pose, 0.0, selection[-1].name)]
            rate_groups = [(0, 1)]
        velocities = [[0.0] * 6 for _ in range(len(segments) + 1)]
        for index in range(1, len(segments)):
            if index in boundaries:
                continue
            left, right = segments[index - 1], segments[index]
            left_time, right_time = left[2], right[2]
            for axis in range(6):
                left_slope = (left[1][axis] - left[0][axis]) / left_time
                right_slope = (right[1][axis] - right[0][axis]) / right_time
                if left_slope * right_slope > 0:
                    # Nonuniform PCHIP weighted harmonic mean. Extrema and
                    # explicit holds retain zero slopes, without overshoot.
                    weight_left = 2 * right_time + left_time
                    weight_right = right_time + 2 * left_time
                    velocities[index][axis] = (weight_left + weight_right) / (
                        weight_left / left_slope + weight_right / right_slope)

        peak_rates = [0.0] * len(segments)
        for index, (start, end, duration, _) in enumerate(segments):
            if duration == 0:
                continue
            for axis in range(6):
                delta = end[axis] - start[axis]
                m0 = velocities[index][axis] * duration
                m1 = velocities[index + 1][axis] * duration
                cubic = -2 * delta + m0 + m1
                quadratic = 3 * delta - 2 * m0 - m1
                candidates = [0.0, 1.0]
                if abs(cubic) > 1e-12:
                    extremum = -quadratic / (3 * cubic)
                    if 0 < extremum < 1:
                        candidates.append(extremum)
                peak_rates[index] = max(peak_rates[index], *(abs(
                    (3 * cubic * u + 2 * quadratic) * u + m0
                ) / duration for u in candidates))
        scales = [1.0] * len(segments)
        for start, end in rate_groups:
            scale = max(1.0, max(peak_rates[start:end]) / self.max_rate)
            scales[start:end] = [scale] * (end - start)
        self._segments = [
            (start, end, duration * scales[index], label,
             tuple(v / scales[index] for v in velocities[index]),
             tuple(v / scales[index] for v in velocities[index + 1]))
            for index, (start, end, duration, label) in enumerate(segments)
        ]
        self.current_pose = pose
        self._index = 0
        self._elapsed = self._segment_elapsed = 0.0
        self._total = sum(segment[2] for segment in self._segments)
        self._last_time = now
        self.running = True
        self.paused = False
        self.progress = 0.0
        self.label = segments[0][3]

    def tick(self, now: float) -> tuple[float, ...] | None:
        now = _number(now, "播放时间")
        if not self.running or self.paused:
            return None
        delta = max(0.0, now - self._last_time)
        self._last_time = max(now, self._last_time)
        self._elapsed += delta
        self._segment_elapsed += delta
        while self._index < len(self._segments):
            source, target, duration, label, velocity_start, velocity_end = self._segments[self._index]
            self.label = label
            if self._segment_elapsed + 1e-9 >= duration:
                self.current_pose = target
                self._segment_elapsed = max(0.0, self._segment_elapsed - duration)
                self._index += 1
                continue
            fraction = self._segment_elapsed / duration
            squared, cubed = fraction * fraction, fraction * fraction * fraction
            self.current_pose = tuple(
                # Clamp only floating-point roundoff to the segment range.
                min(max(a, b), max(min(a, b),
                    (2 * cubed - 3 * squared + 1) * a
                    + (cubed - 2 * squared + fraction) * duration * va
                    + (-2 * cubed + 3 * squared) * b
                    + (cubed - squared) * duration * vb))
                for a, b, va, vb in zip(source, target, velocity_start, velocity_end)
            )
            break
        self.progress = min(1.0, self._elapsed / self._total) if self._total else 1.0
        if self._index >= len(self._segments):
            self.running = False
            self.progress = 1.0
        return self.current_pose

    def stop(self) -> tuple[float, ...]:
        self.running = False
        self.paused = False
        self._segments = []
        self.label = "保持"
        return self.current_pose

    def pause(self) -> tuple[float, ...]:
        if self.running:
            self.paused = True
        return self.current_pose

    def resume(self, now: float) -> None:
        now = _number(now, "播放时间")
        if self.running and self.paused:
            self._last_time = now
            self.paused = False


class Recorder:
    """Record real sampled timing; no implicit reset or extra gesture at end."""
    def __init__(self, min_interval: float = 0.02):
        self.min_interval = _number(min_interval, "录制间隔")
        if not 0 <= self.min_interval <= 1:
            raise ValueError("录制间隔必须在 0–1 秒之间")
        self.active = False
        self.frames: list[Frame] = []
        self._start = self._last = 0.0
        self._latest_time = 0.0
        self._latest_pose = OPEN_POSE

    @property
    def recording(self) -> bool:
        return self.active

    @property
    def frame_count(self) -> int:
        return len(self.frames)

    def elapsed(self, now: float) -> float:
        return max(0.0, _number(now, "录制时间") - self._start) if self.active else sum(f.duration for f in self.frames)

    def start(self, pose: Sequence[float], now: float) -> None:
        pose = validate_pose(pose)
        now = _number(now, "录制时间")
        self._start = self._last = self._latest_time = now
        self._next_sample = now + self.min_interval
        self._latest_pose = pose
        self.frames = [Frame(pose, 0.0)]
        self.active = True

    def sample(self, pose: Sequence[float], now: float) -> bool:
        if not self.active:
            return False
        pose = validate_pose(pose)
        now = _number(now, "录制时间")
        if now < self._latest_time:
            raise ValueError("录制必须使用递增的单调时钟")
        if now - self._start > MAX_DURATION:
            raise ValueError("录制时长不能超过一小时，请结束并保存")
        self._latest_pose = pose
        self._latest_time = now
        if now + min(.0015, self.min_interval*.1) < self._next_sample:
            return False
        if now - self._last < self.min_interval*.5:
            return False
        # Reserve a final frame so reaching the sampling limit still permits
        # finish() to save the most recent pose and elapsed time.
        if len(self.frames) >= MAX_FRAMES - 1:
            raise ValueError("录制帧数达到上限，请结束并保存")
        self._append(pose, now)
        self._next_sample += self.min_interval
        if self._next_sample <= now:
            self._next_sample = now + self.min_interval
        return True

    def _append(self, pose: tuple, now: float) -> None:
        if len(self.frames) >= MAX_FRAMES:
            raise ValueError("录制帧数达到上限，请结束并保存")
        delta = now - self._last
        # Preserve long stationary gaps within the per-frame storage limit.
        while delta > 300:
            if len(self.frames) >= MAX_FRAMES - 1:
                raise ValueError("录制帧数达到上限，请结束并保存")
            self.frames.append(Frame(self.frames[-1].pose, 300))
            delta -= 300
        self.frames.append(Frame(pose, delta))
        self._last = now

    def finish(self, name: str, now: float, category: str = "录制动作") -> Gesture:
        if not self.active:
            raise RuntimeError("尚未开始录制")
        _text(name, "手势名称", 120)
        _text(category, "手势分类", 80)
        now = _number(now, "录制时间")
        if now < self._latest_time:
            raise ValueError("录制结束时间不能早于最后采样")
        if now - self._start > MAX_DURATION:
            now = self._start + MAX_DURATION
        if now > self._last:
            self._append(self._latest_pose, now)
        gesture = Gesture(f"user.{uuid.uuid4().hex}", name.strip(), category,
                          "视觉手套录制，保存六轴目标及真实时间间隔；播放结束保持最后姿态。",
                          self.frames)
        self.active = False
        return gesture

    def cancel(self) -> None:
        self.active = False
        self.frames = []
