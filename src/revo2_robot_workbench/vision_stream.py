"""Camera handoff and local latency indicators. No camera, network or Tk access."""
import queue
import threading


class LatestVisionEvents:
    """One producer and one consumer. Keep one message of each kind, in time order."""

    def __init__(self):
        self._lock = threading.Lock()
        self._events = {}

    def put_nowait(self, event):
        kind = event["type"]
        with self._lock:
            if kind == "error":
                # Do not draw or act on stale data after a capture error.
                self._events.clear()
            elif kind == "status" and not event.get("tracking"):
                self._events.pop("pose", None)
            self._events.pop(kind, None)
            self._events[kind] = event

    def get_nowait(self):
        with self._lock:
            if not self._events:
                raise queue.Empty
            return self._events.pop(next(iter(self._events)))

    def qsize(self):
        with self._lock:
            return len(self._events)


class VisionRates:
    """Show host-side frame age and bridge writes separately, with freshness limits."""

    def __init__(self):
        self.frame_at = self.output_at = None
        self.fps = self.inference_ms = self.hz = 0.

    def frame(self, event):
        self.frame_at = event["timestamp"]
        self.fps = event.get("fps", 0.)
        self.inference_ms = event.get("inference_ms", 0.)

    def output(self, event, now):
        self.output_at = now
        self.hz = event["hz"]

    def describe(self, now, armed):
        age = None if self.frame_at is None else max(0., now - self.frame_at)
        stale = age is not None and age > .18
        rate = f"{self.fps:.1f}" if self.fps and not stale else "—"
        inference = f"{self.inference_ms:.0f}" if self.inference_ms and not stale else "—"
        age_ms = "—" if age is None else f"{age * 1000:.0f}" if age < 10 else "≥10000"
        output = "—"
        if armed and self.output_at is not None and 0 <= now - self.output_at < 2.:
            output = f"{self.hz:.1f}"
        return (f"识别 {rate} 帧/秒     推理 {inference} ms     帧龄 {age_ms} ms     实机写入 {output} Hz", stale)
