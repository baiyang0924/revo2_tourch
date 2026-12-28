package com.revo2.handstudio;

/** Resample irregular camera observations at the bridge's 20 ms cadence. Main thread only. */
final class VisionMotion {
    static final int TICK_MS = 20;
    static final long TRACK_TIMEOUT_MS = 350;
    private static final double MAX_STEP = VisionMapper.MAX_PER_MS * TICK_MS;
    private static final double SINGLE_FRAME_LIMIT = VisionMapper.MAX_PER_MS * 100;
    private static final int MAX_TICKS = 10;
    private final float[] position = new float[6], goal = new float[6], previous = new float[6];
    private final int[] steps = new int[6];
    private boolean aligned;
    private int remaining;
    private long deadline, previousCapture = -1;

    float[] start(double[] baseline) {
        discard();
        aligned = false;
        if (baseline == null || baseline.length != 6) return null;
        for (int i = 0; i < 6; i++) {
            if (!BridgeController.valid(baseline[i])) return null;
            position[i] = (float)baseline[i];
        }
        aligned = true;
        return position.clone();
    }

    void discard() {
        remaining = 0;
        previousCapture = -1;
    }

    boolean offer(float[] pose, long frameInterval, long capturedAt, long now) {
        long interval = capturedAt - previousCapture;
        boolean continuous = previousCapture >= 0 && interval > 0 && interval <= 300;
        discard();
        if (!aligned || pose == null || pose.length != 6 || capturedAt > now
                || now - capturedAt >= TRACK_TIMEOUT_MS - TICK_MS) return false;
        for (float value : pose) if (!BridgeController.valid(value)) return false;
        // Small movements settle within 40 ms, independent of slow camera cadence.
        // A sustained, corroborated target can use up to 200 ms of bounded steps.
        for (int i = 0; i < 6; i++) {
            double delta = pose[i] - position[i];
            double confirmed = continuous ? Math.signum(delta) * (previous[i] - position[i]) : 0;
            double travel = Math.min(MAX_TICKS * MAX_STEP, Math.max(SINGLE_FRAME_LIMIT, confirmed));
            // Cap a single abrupt jump from the last *emitted* position, not the
            // previous camera goal, which can be far ahead during a reversal.
            long gap = continuous ? interval : frameInterval;
            if (gap <= 150 && Math.abs(delta) > 35 && (!continuous || Math.abs(pose[i] - previous[i]) > 35))
                travel = .3 * VisionMapper.MAX_PER_MS * Math.min(100, Math.max(1, gap));
            goal[i] = (float)(position[i] + Math.max(-travel, Math.min(travel, delta)));
            previous[i] = pose[i];
            steps[i] = 0;
            if (Math.abs(delta) >= .1 || (delta != 0 && (pose[i] == 0 || pose[i] == 100))) {
                // At ~30 fps a new observation can replace the second tick. Keep
                // that smoothing for sub-percent jitter, not a moving neighbour.
                boolean micro = frameInterval >= 30 && Math.abs(delta) <= .6;
                int smoothTicks = frameInterval >= 2 * TICK_MS || micro ? 2 : 1;
                int needed = (int)Math.ceil(Math.abs(goal[i] - position[i]) / MAX_STEP);
                steps[i] = Math.min(MAX_TICKS, Math.max(smoothTicks, needed));
                remaining = Math.max(remaining, steps[i]);
            }
        }
        previousCapture = capturedAt;
        deadline = Math.min(capturedAt + TRACK_TIMEOUT_MS, now + (remaining + 1) * TICK_MS);
        return pending();
    }

    float[] step(long now) {
        if (now >= deadline) discard();
        if (remaining == 0) return null;
        for (int i = 0; i < 6; i++) {
            if (steps[i] == 0) continue;
            position[i] += (goal[i] - position[i]) / steps[i];
            steps[i]--;
        }
        remaining--;
        return position.clone();
    }

    boolean pending() { return remaining > 0; }
}
