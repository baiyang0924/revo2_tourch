package com.revo2.handstudio;

import java.util.Arrays;
import java.util.List;

/** Palm-local joint angles in desktop command order: lateral thumb, flexion, four fingers. */
final class VisionMapper {
    private static final int[] BASES = {5, 9, 13, 17};
    private static final double[] DEFAULT_OPEN = {35, 5, 5, 5, 5, 5};
    private static final double[] DEFAULT_SPAN = {70, 75, 85, 85, 85, 85};
    static final double MAX_PER_MS = .22;
    final double[][] anchors = new double[3][];
    private float[] filtered;
    private final float[] observed = new float[6];
    private final double[] previousTarget = new double[6];
    private final double[] velocity = new double[6];
    private long previousMs;

    static final class Reading {
        final double[] angles;
        final boolean canCalibrate;
        // Keep the original six angles for existing calibration profiles.
        private final double thumbGain;

        Reading(double[] angles, boolean canCalibrate) {
            this(angles, canCalibrate, 1.);
        }

        private Reading(double[] angles, boolean canCalibrate, double thumbGain) {
            this.angles = angles;
            this.canCalibrate = canCalibrate;
            this.thumbGain = thumbGain;
        }
    }

    private static double[] difference(double[] a, double[] b) {
        return new double[]{a[0] - b[0], a[1] - b[1], a[2] - b[2]};
    }

    private static double dot(double[] a, double[] b) {
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    }

    private static double length(double[] v) {
        return Math.sqrt(dot(v, v));
    }

    private static double[] unit(double[] v) {
        double length = length(v);
        if (!(length > 1e-7)) throw new IllegalArgumentException("关键点重叠");
        return new double[]{v[0] / length, v[1] / length, v[2] / length};
    }

    private static double angle(double[] a, double[] b) {
        return Math.toDegrees(Math.acos(Math.max(-1, Math.min(1, dot(unit(a), unit(b))))));
    }

    private static double clamp01(double value) {
        return Math.max(0, Math.min(1, value));
    }

    private static double smoothStep(double value, double start, double end) {
        double t = clamp01((value - start) / (end - start));
        return t * t * (3 - 2 * t);
    }

    static Reading measure(double[][] p, double previousOpposition) {
        if (p.length != 21) throw new IllegalArgumentException("需要完整右手");
        for (double[] point : p) {
            if (point.length != 3) throw new IllegalArgumentException("关键点无效");
            for (double v : point) if (!Double.isFinite(v)) throw new IllegalArgumentException("关键点无效");
        }
        double[] radial = difference(p[5], p[17]);
        double width = length(radial);
        if (width < .015 || width > .20) throw new IllegalArgumentException("手掌未完整入镜");
        for (int i = 1; i < 21; i++) {
            boolean base = i % 4 == 1;
            double[] bone = difference(p[i], p[base ? 0 : i - 1]);
            double length = length(bone);
            if (length <= width * .025 || length >= width * (base ? 4.5 : 2.5))
                throw new IllegalArgumentException("关键点不稳定");
        }
        double[] forward = new double[3];
        for (int i : BASES) for (int j = 0; j < 3; j++) forward[j] += (p[i][j] - p[0][j]) / 4;
        forward = unit(forward);
        double projected = dot(radial, forward);
        for (int j = 0; j < 3; j++) radial[j] -= projected * forward[j];
        radial = unit(radial);
        double[] normal = unit(new double[]{radial[1]*forward[2]-radial[2]*forward[1],
                radial[2]*forward[0]-radial[0]*forward[2], radial[0]*forward[1]-radial[1]*forward[0]});
        double[] first = difference(p[2], p[1]);
        double[] base = unit(first);
        double f = dot(base, forward), r = dot(base, radial);
        boolean clearThumb = Math.hypot(f, r) >= .20;
        if (!clearThumb && !Double.isFinite(previousOpposition))
            throw new IllegalArgumentException("拇指基部被遮挡");
        double[] out = new double[6];
        out[0] = clearThumb ? Math.toDegrees(Math.atan2(f, r)) : previousOpposition;
        double[] middle = difference(p[3],p[2]);
        double[] tip = difference(p[4], p[3]);
        out[1] = .55 * angle(base, middle) + .45 * angle(middle, tip);
        // Match the desktop mapper: only a straight thumb reaching outside the
        // palm suppresses both motors. A bent or tucked thumb remains active.
        double thumbGain = 1;
        if (clearThumb) {
            double reach = dot(difference(p[4], p[5]), radial) / width;
            double extension = length(difference(p[4], p[1])) / (length(first) + length(middle) + length(tip));
            thumbGain -= smoothStep(reach, .10, .40) * smoothStep(extension, .89, .96);
        }
        for (int k = 0; k < 4; k++) {
            int i = BASES[k];
            double[] a = unit(difference(p[i+1], p[i]));
            double[] b = difference(p[i+2], p[i+1]);
            double mcp = Math.toDegrees(Math.atan2(Math.abs(dot(a, normal)), dot(a, forward)));
            out[k+2] = .35 * mcp + .45 * angle(a,b) + .20 * angle(b,difference(p[i+3],p[i+2]));
        }
        return new Reading(out, clearThumb, thumbGain);
    }

    private static double angleDelta(double a, double b) {
        return ((a - b + 540) % 360) - 180;
    }

    boolean calibrated() {
        return anchors[0] != null && anchors[1] != null && anchors[2] != null;
    }

    static double[] median(List<double[]> samples) {
        if (samples.isEmpty()) throw new IllegalArgumentException("请将右手稳定放在画面中");
        double[] values = new double[samples.size()], result = new double[6];
        double origin = samples.get(0)[0];
        for (int axis = 0; axis < 6; axis++) {
            for (int k = 0; k < values.length; k++) {
                double value = samples.get(k)[axis];
                values[k] = axis == 0 ? angleDelta(value, origin) : value;
            }
            Arrays.sort(values);
            result[axis] = (values[(values.length - 1)/2] + values[values.length/2]) / 2;
        }
        result[0] = angleDelta(origin + result[0], 0);
        return result;
    }

    void calibrate(int step, double[] sample) {
        if (step < 0 || step > 2 || sample.length != 6) throw new IllegalArgumentException("校准数据无效");
        for (double v : sample) if (!Double.isFinite(v)) throw new IllegalArgumentException("校准数据无效");
        if (step > 0 && anchors[0] == null) throw new IllegalArgumentException("请先校准张开手掌");
        if (step == 1) for (int i = 1; i < 6; i++)
            if (sample[i] - anchors[0][i] < 12) throw new IllegalArgumentException("请弯曲拇指和其余四指后再采样");
        if (step == 2 && Math.abs(angleDelta(sample[0], anchors[0][0])) < 12)
            throw new IllegalArgumentException("请伸直拇指，向掌心横收后再采样");
        if (step == 0) Arrays.fill(anchors, null);
        anchors[step] = sample.clone();
        reset();
    }

    void reset() {
        filtered = null;
        Arrays.fill(velocity, 0);
    }

    void startAt(float[] baseline, long ms) {
        filtered = baseline.clone();
        Arrays.fill(velocity, 0);
        for (int i = 0; i < 6; i++) previousTarget[i] = observed[i] = baseline[i];
        previousMs = ms;
    }

    // VisionMotion applies the physical slew limit on its output clock. Feeding the
    // already rate-limited recording back into it would limit travel twice at low fps.
    float[] followTarget() { return observed.clone(); }

    float[] map(double[] raw, long ms) {
        return map(new Reading(raw, true), ms);
    }

    float[] map(Reading reading, long ms) {
        double[] raw = reading.angles;
        boolean personal = calibrated();
        double[] low = personal ? anchors[0] : DEFAULT_OPEN;
        float[] pose = new float[6];
        long interval = ms - previousMs;
        double dt = Math.max(0, Math.min(100, interval));
        double speedAlpha = -Math.expm1(-dt / 60);
        for (int i = 0; i < 6; i++) {
            double span = DEFAULT_SPAN[i];
            if (i == 0 && personal) span = angleDelta(anchors[2][0], low[0]);
            if (i > 0 && personal) span = anchors[1][i] - low[i];
            double delta = i == 0 ? angleDelta(raw[i], low[i]) : raw[i] - low[i];
            double target = clamp01(delta / span);
            if (i < 2) {
                // Fade out open-end noise without rescaling full or reversed travel.
                double margin = Math.min(5 / Math.abs(span), .20);
                target *= clamp01((target - margin) / (2 * margin)) * reading.thumbGain;
            }
            target *= 100;
            // Reusing just the old base angle would undo the open-thumb correction.
            if (i == 0 && !reading.canCalibrate && filtered != null) target = previousTarget[0];
            if (filtered == null) pose[i] = observed[i] = (float) target;
            else {
                double error = target - observed[i];
                // Small alternating deviations are characteristic of landmark jitter.
                // Don't let an old filtered target drive the hand the wrong way when
                // the user reverses mid-motion. VisionMotion bounds the actual travel.
                double movement = target - previousTarget[i];
                double jump = Math.abs(movement);
                boolean jitter = jump <= 6 && error * (previousTarget[i] - observed[i]) < 0;
                double tauMs = jitter ? 240 : 20 + 110 / (1 + error * error / 12);
                // Track sustained movement per finger as on desktop. Never extrapolate
                // or carry a speed estimate through a gap in the camera stream.
                if (interval <= 0 || interval > 180) velocity[i] = 0;
                else {
                    boolean continuing = movement * velocity[i] > 0;
                    velocity[i] += speedAlpha * (movement * 1000 / dt - velocity[i]);
                    if (continuing && !jitter) {
                        double motion = clamp01((Math.abs(velocity[i]) - 8) / 58);
                        tauMs = Math.min(tauMs, 105 - 78 * motion);
                    }
                }
                double step = Math.abs(error) > 15 ? error : error * -Math.expm1(-dt / tauMs);
                observed[i] = (float)(observed[i] + step);
                double limit = MAX_PER_MS * dt;
                if (interval <= 150 && jump > 35 && Math.abs(previousTarget[i] - filtered[i]) < 5)
                    limit *= .3;
                double change = observed[i] - filtered[i];
                pose[i] = filtered[i] + (float)Math.max(-limit, Math.min(limit, change));
            }
            previousTarget[i] = target;
        }
        filtered = pose.clone();
        previousMs = ms;
        return pose;
    }
}
