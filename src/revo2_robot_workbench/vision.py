"""Local webcam -> six Revo II percentages. This module never talks to a robot.

Public order is COMMAND order: thumb Aux/opposition, thumb Flex, index, middle,
ring, pinky. It is intentionally different from the old ROS feedback ordering.

MediaPipe is loaded lazily when CameraWorker.start() is requested. Tasks >=0.10.5
expects UNMIRRORED input for anatomical handedness (opposite to Legacy Hands).
Only the preview is mirrored, together with its landmark overlay.

Sources: https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker/python
         https://github.com/google-ai-edge/mediapipe/commit/ed0c8d8
"""

from __future__ import annotations

import json
import math
import queue
import threading
import time
from pathlib import Path
from typing import Sequence

import numpy as np

from camera_devices import CameraDevice, open_selected_camera

CHANNELS = ("thumb_opposition", "thumb_flex", "index", "middle", "ring", "pinky")
DEFAULT_MODEL = Path(__file__).resolve().parent / "models" / "hand_landmarker.task"
CONNECTIONS = ((0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7),
               (7, 8), (5, 9), (9, 10), (10, 11), (11, 12), (9, 13),
               (13, 14), (14, 15), (15, 16), (13, 17), (0, 17),
               (17, 18), (18, 19), (19, 20))


def _unit(v: np.ndarray) -> np.ndarray:
    length = float(np.linalg.norm(v))
    if length < 1e-7:
        raise ValueError("手部关键点重叠，等待重新识别")
    return v / length


def _angle(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(float(np.clip(np.dot(_unit(a), _unit(b)), -1, 1))))


def _angle_delta(value: float, origin: float) -> float:
    return (value - origin + 180.0) % 360.0 - 180.0


def _smoothstep(value: float, start: float, end: float) -> float:
    t = min(1., max(0., (value - start) / (end - start)))
    return t * t * (3 - 2 * t)


def extract_metrics(world_landmarks, previous_opposition=None, diagnostics=None) -> list[float]:
    """Extract six angles, using world coordinates, not image pixel distances.

    The raw opposition angle remains compatible with stored CMC->MCP anchors.
    Diagnostics also describe thumb extension relative to the palm. Thumb
    flex uses MCP/IP joint angles, so rotating a straight thumb sideways does
    not bend the flex motor. Finger MCP flex is projected onto the palm-normal
    plane; ordinary finger spreading does not count as flexion.
    """
    if len(world_landmarks) != 21:
        raise ValueError("需要21个手部关键点")
    if hasattr(world_landmarks[0], "x"):
        points = np.array([(p.x, p.y, p.z) for p in world_landmarks], dtype=float)
    else:
        points = np.asarray(world_landmarks, dtype=float)
    if points.shape != (21, 3) or not np.isfinite(points).all():
        raise ValueError("手部关键点数据无效")
    width = float(np.linalg.norm(points[5] - points[17]))
    if not 0.015 <= width <= 0.20:
        raise ValueError("手掌尺寸估计异常，保持手掌完整可见")
    for start, end in CONNECTIONS:
        length = float(np.linalg.norm(points[end] - points[start]))
        # Wrist-to-knuckle is a palm diagonal, not a single finger phalanx.
        # Its model-estimated length can exceed 2.5 x the MCP width.
        maximum = 4.5 if start == 0 else 2.5
        if not width * 0.025 < length < width * maximum:
            raise ValueError("手部关键点不稳定，保持末态")
    forward = _unit(points[[5, 9, 13, 17]].mean(axis=0) - points[0])
    radial = points[5] - points[17]
    radial = _unit(radial - np.dot(radial, forward) * forward)
    normal = _unit(np.cross(radial, forward))
    base = _unit(points[2] - points[1])
    projected_length = math.hypot(float(np.dot(base, forward)), float(np.dot(base, radial)))
    if diagnostics is not None:
        diagnostics['calibration_valid'] = projected_length >= .20
        # A short thumb base can point along the fingers even when the tip
        # reaches well outside the palm. Measure that reach in palm widths,
        # independent of camera rotation, hand size and the other fingers.
        reach = float(np.dot(points[4] - points[5], radial)) / width
        path = np.linalg.norm(np.diff(points[1:5], axis=0), axis=1).sum()
        extension = float(np.linalg.norm(points[4] - points[1]) / path)
        diagnostics['thumb'] = (reach, extension) if projected_length >= .20 else None
    if projected_length < 0.20 and previous_opposition is None:
        raise ValueError("拇指基段被遮挡或接近掌面法线，请调整手掌朝向")
    opposition = math.degrees(math.atan2(float(np.dot(base, forward)), float(np.dot(base, radial))))
    if projected_length < 0.20:
        # Only this axis is unobservable; do not discard four visible fingers.
        opposition = float(previous_opposition)
    thumb_flex = 0.55 * _angle(points[2] - points[1], points[3] - points[2])
    thumb_flex += 0.45 * _angle(points[3] - points[2], points[4] - points[3])
    metrics = [opposition, thumb_flex]
    for mcp in (5, 9, 13, 17):
        proximal = _unit(points[mcp + 1] - points[mcp])
        mcp_flex = math.degrees(math.atan2(abs(float(np.dot(proximal, normal))),
                                         float(np.dot(proximal, forward))))
        pip = _angle(points[mcp + 1] - points[mcp], points[mcp + 2] - points[mcp + 1])
        dip = _angle(points[mcp + 2] - points[mcp + 1], points[mcp + 3] - points[mcp + 2])
        metrics.append(0.35 * mcp_flex + 0.45 * pip + 0.20 * dip)
    return [float(v) for v in metrics]


def _six(values: Sequence[float]) -> np.ndarray:
    result = np.asarray(values, dtype=float)
    if result.ndim == 2 and result.shape[1] == 6 and result.shape[0] > 0:
        # Unwrap the opposition angle first: 179 and -179 are neighbours.
        origin = result[0, 0]
        offsets = _angle_delta(result[:, 0], origin)
        result = np.median(result, axis=0)
        result[0] = _angle_delta(origin + np.median(offsets), 0.)
    if result.shape != (6,) or not np.isfinite(result).all():
        raise ValueError("需要六个有效的手部角度")
    return result


class Mapper:
    """Thread-safe calibration + time-based smoothing; output 0=open,100=closed.

    Calibration names: open (all fingers straight), fist (flex all fingers),
    thumb_in (keep thumb straight and bring it sideways across the palm).
    Calling open starts a fresh three-step calibration. Calibration accepts
    one six-angle sample or a list of samples (median is used).
    """

    DEFAULT_OPEN = np.array([35, 5, 5, 5, 5, 5], dtype=float)
    DEFAULT_SPAN = np.array([70, 75, 85, 85, 85, 85], dtype=float)

    def __init__(self, path: str | Path | None = None, *, smooth_seconds: float | None = None,
                 max_speed: float = 220.0, deadband: float = .55):
        self.path = Path(path) if path is not None else None
        # An explicitly configured time constant retains fixed smoothing.
        self.smooth_seconds = None if smooth_seconds is None else max(0.0, float(smooth_seconds))
        self.max_speed = max(1.0, float(max_speed))
        self.deadband = max(0.0, float(deadband))
        self._lock = threading.RLock()
        self.samples: dict[str, list[float]] = {}
        self._filtered: np.ndarray | None = None
        self._previous: np.ndarray | None = None
        self._velocity = np.zeros(6)
        self._last_time: float | None = None
        if self.path is not None and self.path.exists():
            self.load()

    @property
    def calibrated(self) -> bool:
        with self._lock:
            return all(name in self.samples for name in ("open", "fist", "thumb_in"))

    def reset_filter(self) -> None:
        with self._lock:
            self._filtered = None
            self._previous = None
            self._velocity.fill(0)
            self._last_time = None

    def calibrate(self, name: str, raw: Sequence[float]) -> None:
        if name not in ("open", "fist", "thumb_in"):
            raise ValueError("校准类型必须是 open、fist 或 thumb_in")
        sample = _six(raw)
        with self._lock:
            if name == "open":
                self.samples = {"open": sample.tolist()}
            else:
                if "open" not in self.samples:
                    raise ValueError("请先完成“张开校准”")
                baseline = np.asarray(self.samples["open"])
                if name == "fist" and np.any(sample[1:] - baseline[1:] < 12):
                    raise ValueError("握拳幅度不足：请弯曲拇指和其余四指，保持手掌可见")
                if name == "thumb_in" and abs(_angle_delta(sample[0], baseline[0])) < 12:
                    raise ValueError("拇指横收幅度不足：保持拇指伸直，向掌心横向收拢")
                self.samples[name] = sample.tolist()
            self.reset_filter()

    def _target(self, raw: np.ndarray, thumb=None) -> np.ndarray:
        low = np.asarray(self.samples.get("open", self.DEFAULT_OPEN), dtype=float)
        span = self.DEFAULT_SPAN.copy()
        if "fist" in self.samples:
            span[1:] = np.asarray(self.samples["fist"])[1:] - low[1:]
        if "thumb_in" in self.samples:
            span[0] = _angle_delta(self.samples["thumb_in"][0], low[0])
        delta = raw - low
        delta[0] = _angle_delta(raw[0], low[0])
        target = np.clip(delta / span, 0., 1.)
        # The small angular range of personal thumb anchors amplifies jitter.
        # Remap only the open end, keeping full travel and reversed anchors.
        margin = np.minimum(5. / np.abs(span[:2]), .2)
        # Fade the correction out by the middle of the range. No rescaling
        # of deliberate mid-range or closed gestures.
        target[:2] *= np.clip((target[:2] - margin) / (2 * margin), 0., 1.)
        if thumb is not None:
            reach, extension = thumb
            # A straight thumb folded across the palm must still drive
            # opposition. A bent thumb outside the palm must still flex.
            outside = _smoothstep(reach, .10, .40)
            straight = _smoothstep(extension, .89, .96)
            target[:2] *= 1. - outside * straight
        return target * 100.

    def map(self, raw: Sequence[float], timestamp: float | None = None, *,
            thumb: tuple[float, float] | None = None, hold_opposition=False) -> list[float]:
        value = _six(raw)
        now = time.monotonic() if timestamp is None else float(timestamp)
        if not math.isfinite(now):
            raise ValueError("视觉时间戳无效")
        with self._lock:
            target = self._target(value, thumb)
            if hold_opposition and self._previous is not None:
                # Reapplying just the old CMC angle loses the open-hand correction.
                target[0] = self._previous[0]
            if self._filtered is None:
                self._filtered = target.copy()
            else:
                # A long tracking loss must not allow an abrupt jump on recovery.
                gap = now - self._last_time
                dt = min(.10, max(.001, gap))
                if self.smooth_seconds is None:
                    # Estimate motion per joint, never extrapolate the next position.
                    # Resting fingers stay quiet even when a neighbour moves fast.
                    if gap > .18 or gap <= 0:
                        self._velocity.fill(0)
                    else:
                        velocity = (target - self._previous) / dt
                        self._velocity += (1. - math.exp(-dt / .060)) * (velocity - self._velocity)
                    motion = np.clip((np.abs(self._velocity) - 8.) / 58., 0., 1.)
                    tau = .105 - .078 * motion
                    alpha = 1. - np.exp(-dt / tau)
                else:
                    alpha = 1.0 if self.smooth_seconds == 0 else 1.0 - math.exp(-dt / self.smooth_seconds)
                step = alpha * (target - self._filtered)
                step = np.clip(step, -self.max_speed * dt, self.max_speed * dt)
                # Soft noise attenuation, not a sticky dead zone that releases
                # in visible steps during slow deliberate motion.
                if self.deadband:
                    step *= .25 + .75 * np.minimum(1, np.abs(target-self._filtered) / self.deadband)
                self._filtered += step
            self._previous = target
            self._last_time = now
            return np.round(self._filtered, 3).tolist()

    def save(self, path: str | Path | None = None) -> None:
        dest = Path(path) if path is not None else self.path
        if dest is None:
            raise ValueError("尚未指定视觉校准文件路径")
        with self._lock:
            data = {"version": 1, "channels": list(CHANNELS), "samples": dict(self.samples)}
        dest.parent.mkdir(parents=True, exist_ok=True)
        temporary = dest.with_suffix(dest.suffix + ".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(dest)
        self.path = dest

    def load(self, path: str | Path | None = None) -> None:
        source = Path(path) if path is not None else self.path
        if source is None:
            raise ValueError("尚未指定视觉校准文件路径")
        data = json.loads(source.read_text(encoding="utf-8"))
        if data.get("version") != 1 or data.get("channels") != list(CHANNELS):
            raise ValueError("视觉校准文件版本或电机顺序不匹配")
        samples = data.get("samples")
        if not isinstance(samples, dict) or any(k not in ("open", "fist", "thumb_in") for k in samples):
            raise ValueError("视觉校准文件内容无效")
        # Validate in a separate instance so a malformed file cannot partly apply.
        checked = Mapper()
        for key in ("open", "fist", "thumb_in"):
            if key in samples:
                checked.calibrate(key, samples[key])
        with self._lock:
            self.samples = checked.samples
            self.path = source
            self.reset_filter()


def select_right_hand(result, confidence_threshold: float = .75) -> tuple[int, float] | None:
    """Select anatomical Right from a Tasks result on an UNMIRRORED image.

    Returned confidence is handedness classification confidence. Detection and
    hand-presence confidence are gated separately inside the MediaPipe task.
    """
    candidates = []
    for index, categories in enumerate(result.handedness):
        if index >= len(result.hand_world_landmarks) or index >= len(result.hand_landmarks):
            continue
        if not categories:
            continue
        category = max(categories, key=lambda item: item.score)
        if category.category_name == "Right" and category.score >= confidence_threshold:
            image_points = result.hand_landmarks[index]
            if len(image_points) != 21 or any(not (-.08 <= p.x <= 1.08 and -.08 <= p.y <= 1.08)
                                               for p in image_points):
                continue
            candidates.append((index, float(category.score)))
    return max(candidates, key=lambda candidate: candidate[1]) if candidates else None


class RightHandTracker:
    """Acquire a confident anatomical right; maintain spatial identity.

    Back-of-hand turns can lower or briefly flip the handedness label. A
    nearby existing track may bridge a label flip for 350 ms, never acquire
    a Left hand. Crossings/large teleports/long losses require reacquisition.
    Handedness confidence is not landmark accuracy.
    """
    def __init__(self, confidence=.75):
        self.confidence = confidence
        self.center = None
        self.width = None
        self.last_seen = None
        self.last_right = None
        self.ambiguous = False

    @staticmethod
    def geometry(points):
        if len(points) != 21:
            return None
        xy = np.array([(p.x, p.y) for p in points], dtype=float)
        if not np.isfinite(xy).all() or np.any(xy < -.08) or np.any(xy > 1.08):
            return None
        center = xy[[0, 5, 9, 13, 17]].mean(axis=0)
        # Use wrist-to-MCP length too: palm width collapses in side views.
        width = max(np.linalg.norm(xy[5]-xy[17]), np.linalg.norm(xy[9]-xy[0]))
        if width < .025:
            return None
        return center, float(width)

    def select(self, result, now):
        self.ambiguous = False
        active = self.center is not None and now-self.last_seen <= .8
        candidates = []
        for index, categories in enumerate(result.handedness):
            if not categories or index >= len(result.hand_landmarks) or index >= len(result.hand_world_landmarks):
                continue
            geometry = self.geometry(result.hand_landmarks[index])
            if geometry is None:
                continue
            center, width = geometry
            category = max(categories, key=lambda item: item.score)
            score = float(category.score)
            right = category.category_name == 'Right'
            if not math.isfinite(score):
                continue
            if active:
                distance = float(np.linalg.norm(center-self.center))
                radius = max(.045, self.width*.65) + min(.16, (now-self.last_seen)*.6)
                if distance > radius or not .45 <= width/self.width <= 2.2:
                    continue
                if not right and now-self.last_right > .35:
                    continue
                if right and score < .5:
                    continue
                candidates.append((distance, index, score, center, width, right))
            elif right and score >= self.confidence:
                candidates.append((-score, index, score, center, width, right))
        candidates.sort(key=lambda row: row[0])
        if not candidates:
            return None
        if len(candidates)>1 and (not active or candidates[1][0]-candidates[0][0] < .025):
            # Handedness confidence alone cannot identify which operator to follow.
            self.ambiguous = True
            return None
        _, index, score, self.center, self.width, right = candidates[0]
        self.last_seen = now
        if right:
            self.last_right = now
        return index, score


class CameraWorker:
    """Daemon camera thread. No camera is opened until start() is called.

    Events are dictionaries; see module API contract in the main application.
    No pose event is emitted while tracking is uncertain or lost. The UI owns
    robot control and must keep the last pose. Frames are bounded in the queue
    to prevent old video frames from piling up if the UI is busy.
    """

    def __init__(self, events: queue.Queue, mapper: Mapper | None = None,
                 camera_index: int = 0, model_path: str | Path | None = None,
                 mirror: bool = True, confidence_threshold: float = .75, *,
                 camera_device: CameraDevice | None = None):
        self.events = events
        self.mapper = mapper if mapper is not None else Mapper()
        self.camera_index = int(camera_index)
        self.camera_device = camera_device
        self.model_path = Path(model_path) if model_path else DEFAULT_MODEL
        self.mirror = bool(mirror)
        self.confidence_threshold = float(confidence_threshold)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: tuple[bool, str] | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._state = None
        self._thread = threading.Thread(target=self._run, name="right-hand-camera", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=max(0.0, timeout))

    def _emit(self, event: dict) -> None:
        if event["type"] in ("frame", "pose") and self.events.qsize() >= 10:
            return
        try:
            self.events.put_nowait(event)
        except queue.Full:
            # Give status/error transitions a chance in bounded queues.
            if event["type"] not in ("frame", "pose"):
                try:
                    self.events.get_nowait()
                    self.events.put_nowait(event)
                except (queue.Empty, queue.Full):
                    pass

    def _status(self, message: str, tracking: bool = False) -> None:
        state = (tracking, message)
        if state != self._state:
            self._state = state
            self._emit({"type": "status", "message": message, "tracking": tracking,
                        "timestamp": time.monotonic()})

    def _run(self) -> None:
        capture = None
        detector = None
        try:
            self._status("正在启动本机摄像头和右手识别…")
            if not self.model_path.is_file():
                raise FileNotFoundError(f"缺少手部识别模型：{self.model_path}")
            import cv2
            import mediapipe as mp

            options = mp.tasks.vision.HandLandmarkerOptions(
                # Passing bytes avoids native Windows non-ASCII path issues.
                base_options=mp.tasks.BaseOptions(model_asset_buffer=self.model_path.read_bytes()),
                running_mode=mp.tasks.vision.RunningMode.VIDEO,
                num_hands=2, min_hand_detection_confidence=.5,
                min_hand_presence_confidence=.5, min_tracking_confidence=.5)
            detector = mp.tasks.vision.HandLandmarker.create_from_options(options)
            if self._stop.is_set():
                return
            if self.camera_device is not None:
                capture = open_selected_camera(self.camera_device)
            else:
                # Preserve the index-based entry point for existing callers.
                capture = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
                if not capture.isOpened():
                    capture.release()
                    capture = cv2.VideoCapture(self.camera_index)
                if not capture.isOpened():
                    raise RuntimeError("无法打开摄像头，请检查 Windows 相机权限及设备是否被占用")
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            capture.set(cv2.CAP_PROP_FPS, 30)
            capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            last_timestamp = -1
            last_pose = None
            previous_raw = None
            tracker = RightHandTracker(self.confidence_threshold)
            frame_times = []
            stable = 0
            failures = 0
            self._status("摄像头已开启；请将右手完整放入画面")
            while not self._stop.is_set():
                frame_start = time.monotonic()
                ok, bgr = capture.read()
                stamp = time.monotonic()  # Earliest available host timestamp, before RGB conversion.
                if self._stop.is_set():
                    break
                if not ok:
                    failures += 1
                    stable = 0
                    self._status("摄像头未返回画面，保持末态")
                    if failures >= 15:
                        raise RuntimeError("摄像头连续读取失败，已停止视觉识别")
                    self._stop.wait(.06)
                    continue
                failures = 0
                # Tasks (unlike Legacy Hands) labels anatomical sides on raw
                # input; mirror the PREVIEW below, never the inference input.
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                timestamp_ms = max(last_timestamp + 1, int(stamp * 1000))
                last_timestamp = timestamp_ms
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                inference_start = time.monotonic()
                result = detector.detect_for_video(image, timestamp_ms)
                inference_ms = (time.monotonic() - inference_start) * 1000
                if self._stop.is_set():
                    break
                if tracker.last_seen is not None and stamp - tracker.last_seen > .8:
                    # A new operator must not inherit a previous operator's occluded thumb.
                    previous_raw = None
                    stable = 0
                candidate = tracker.select(result, stamp)
                tracking = False
                raw = None
                if candidate is not None:
                    index, confidence = candidate
                    try:
                        quality = {}
                        raw = extract_metrics(result.hand_world_landmarks[index],
                                              None if previous_raw is None else previous_raw[0], quality)
                        previous_raw = raw
                        stable += 1
                        if stable >= 3:
                            last_pose = self.mapper.map(raw, stamp, thumb=quality['thumb'],
                                                        hold_opposition=not quality['calibration_valid'])
                            tracking = True
                            self._status("右手追踪中 · 拇指横收与竖弯独立映射", True)
                            self._emit({"type": "pose", "pose": last_pose, "raw": raw,
                                        "confidence": confidence, "timestamp": stamp,
                                        "trusted_right": tracker.last_right == stamp and confidence >= tracker.confidence,
                                        "calibration_valid": quality['calibration_valid']})
                        else:
                            self._status("检测到右手，正在稳定识别；保持末态")
                    except ValueError as exc:
                        stable = 0
                        self._status(str(exc))
                elif tracker.ambiguous:
                    stable = 0
                    self._status("多只手难以区分 · 保持姿态，请只让一只右手入镜")
                else:
                    stable = max(0, stable-1)
                    self._status("右手暂时不可见 · 保持姿态，等待重新识别")
                if self.mirror:
                    rgb = cv2.flip(rgb, 1)
                if candidate is not None:
                    self._draw(cv2, rgb, result.hand_landmarks[candidate[0]], tracking,
                               mirrored=self.mirror)
                frame_times.append(stamp)
                frame_times = [t for t in frame_times if stamp-t <= 1.5]
                fps = ((len(frame_times)-1)/(stamp-frame_times[0]) if len(frame_times)>1 else 0)
                self._emit({"type": "frame", "rgb": rgb, "timestamp": stamp,
                            "inference_ms": inference_ms,
                            "pose": last_pose, "tracking": tracking, "fps": fps})
                # Camera/inference sets the real rate. Remove the old 20 fps
                # artificial cap; retain a short stop-aware wait for test inputs.
                self._stop.wait(max(0.0, 1/60 - (time.monotonic() - frame_start)))
        except Exception as exc:
            self._emit({"type": "error", "message": f"视觉手套：{exc}", "tracking": False,
                        "timestamp": time.monotonic()})
        finally:
            if capture is not None:
                capture.release()
            if detector is not None:
                detector.close()
            self._status("摄像头已关闭，保持末态")

    @staticmethod
    def _draw(cv2, rgb, landmarks, tracking: bool, mirrored: bool = False) -> None:
        height, width = rgb.shape[:2]
        points = [(width - 1 - int(p.x * width) if mirrored else int(p.x * width),
                   int(p.y * height)) for p in landmarks]
        color = (66, 218, 178) if tracking else (245, 189, 79)
        for start, end in CONNECTIONS:
            cv2.line(rgb, points[start], points[end], color, 2, cv2.LINE_AA)
        for index, point in enumerate(points):
            cv2.circle(rgb, point, 4 if index in (4, 8, 12, 16, 20) else 3,
                       (255, 245, 225), -1, cv2.LINE_AA)
        cv2.putText(rgb, "RIGHT HAND" if tracking else "STABILIZING", (16, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, .65, color, 2, cv2.LINE_AA)
