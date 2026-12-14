package com.revo2.handstudio;

/** Resample irregular camera observations at the bridge's 20 ms cadence. Main thread only. */
final class VisionMotion {
    static final int TICK_MS = 20;
    static final long TRACK_TIMEOUT_MS = 350;
    private final float[] position = new float[6], goal = new float[6];
    private boolean aligned;
    private int remaining;
    private long deadline;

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

    void discard() { remaining = 0; }

    boolean offer(float[] pose, long frameInterval, long capturedAt, long now) {
        discard();
        if (!aligned || pose == null || pose.length != 6 || capturedAt > now) return false;
        // Replace any unfinished segment from its last emitted position. Never extrapolate.
        int ticks = (int)Math.max(1, Math.min(10, (frameInterval + TICK_MS / 2) / TICK_MS));
        deadline = Math.min(capturedAt + TRACK_TIMEOUT_MS, now + (ticks + 1) * TICK_MS);
        if (deadline <= now + TICK_MS) return false;
        double travel = VisionMapper.MAX_PER_MS * Math.min(100, ticks * TICK_MS);
        boolean changed = false;
        for (int i = 0; i < 6; i++) {
            if (!BridgeController.valid(pose[i])) return false;
            double delta = pose[i] - position[i];
            goal[i] = (float)(position[i] + Math.max(-travel, Math.min(travel, delta)));
            changed |= Math.abs(delta) >= .1 || (delta != 0 && (pose[i] == 0 || pose[i] == 100));
        }
        if (changed) remaining = ticks;
        return changed;
    }

    float[] step(long now) {
        if (now >= deadline) discard();
        if (remaining == 0) return null;
        for (int i = 0; i < 6; i++)
            position[i] += (goal[i] - position[i]) / remaining;
        remaining--;
        return position.clone();
    }

    boolean pending() { return remaining > 0; }
}
