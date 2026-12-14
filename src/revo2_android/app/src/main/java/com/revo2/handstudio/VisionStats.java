package com.revo2.handstudio;

import java.util.Locale;

/** One-second main-thread summaries. No camera frames or pose data are stored. */
final class VisionStats {
    static final class Frame {
        final long capturedAt, startedAt, inferenceMs;
        final boolean sensorClock;

        Frame(long capture, long analysis, long inference, boolean comparableClock) {
            capturedAt = capture;
            sensorClock = comparableClock;
            // An estimated sensor offset is adequate for rejecting queued frames, but
            // would underestimate absolute latency. Report the shorter known interval.
            startedAt = comparableClock ? capture : analysis;
            inferenceMs = inference;
        }
    }

    private Frame latest;
    private long windowStart, frames, valid, targets, modelMs, recognitionMs, targetMs;
    private boolean sensorClock;

    void start(long now) {
        latest = null;
        sensorClock = false;
        resetWindow(now);
    }

    private void resetWindow(long now) {
        windowStart = now;
        frames = valid = targets = modelMs = recognitionMs = targetMs = 0;
    }

    void received(Frame frame, boolean usable, long now) {
        sensorClock = frame.sensorClock;
        frames++;
        modelMs += frame.inferenceMs;
        latest = usable ? frame : null;
        if (usable) {
            valid++;
            recognitionMs += now - frame.startedAt;
        }
    }

    void submitted(long capture, long now) {
        if (latest == null || capture != latest.capturedAt) return;
        targets++;
        targetMs += now - latest.startedAt;
        latest = null; // don't count further interpolated steps from this observation
    }

    private String mean(long total, long count) {
        return count == 0 ? "—" : Math.round(total / (double)count) + " ms";
    }

    String report(long now, long roundTripMs) {
        String origin = sensorClock ? "采集" : "分析开始";
        double fps = valid * 1000. / Math.max(1, now - windowStart);
        String result = String.format(Locale.ROOT, "有效右手 %.1f 帧/秒  ·  推理 %s", fps, mean(modelMs, frames))
                + "\n" + origin + "至识别 " + mean(recognitionMs, valid)
                + "\n" + origin + "至手机首次提交目标 " + mean(targetMs, targets)
                + "\n桥接往返 " + (roundTripMs < 0 ? "—" : roundTripMs + " ms") + "  ·  不含机械响应";
        resetWindow(now);
        return result;
    }
}
