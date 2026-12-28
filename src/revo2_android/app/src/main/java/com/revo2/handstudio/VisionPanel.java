package com.revo2.handstudio;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.Paint;
import androidx.camera.view.PreviewView;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.graphics.ImageFormat;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import org.json.JSONArray;
import org.json.JSONException;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Local camera preview and optional personal calibration and explicit right-hand following. */
public final class VisionPanel extends LinearLayout {
    public static final int CAMERA_REQUEST = 5731;

    public interface Listener {
        /** Camera observations only, including when recording a gesture. */
        void onPose(float[] pose, boolean following);
        default double[] followBaseline() { return null; }
        default void onFollowStep(float[] pose) {}
        default long roundTripMs() { return -1; }
        boolean canFollow();
        default boolean isAligning() { return false; }
        void onHold();
        default void onCameraClosed() {}
    }

    private static final class Lens {
        final String id, label;
        Lens(String id, String label) { this.id = id; this.label = label; }
    }

    private static final class Sample {
        final long time;
        final double[] angles;
        Sample(long time, double[] angles) { this.time = time; this.angles = angles; }
    }

    private final Activity activity;
    private final Listener listener;
    private final StudioStyle s;
    private final SharedPreferences preferences;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final VisionMapper mapper = new VisionMapper();
    private final VisionMotion motion = new VisionMotion();
    private final VisionStats stats = new VisionStats();
    private final Runnable refreshStats = this::showStats;
    private final Runnable move = this::moveOneStep;
    private final ArrayDeque<Sample> recent = new ArrayDeque<>();
    private final ArrayList<Lens> lenses = new ArrayList<>();
    static final long TRACK_TIMEOUT_MS = VisionMotion.TRACK_TIMEOUT_MS;
    private static final long CONFIRM_WINDOW_MS = 600;
    private static final long MAX_SILENCE_MS = 650;
    static final long OUTLINE_HOLD_MS = 750;
    static final long FOLLOW_WAIT_MS = 5000;
    static final long RECOVERY_MS = 3000;
    private enum Mode { PREVIEW, WAITING, FOLLOWING, RECOVERING }
    private final PreviewView picture;
    private final FrameLayout stage;
    private final Landmarks overlay;
    private final Runnable clearOverlay, fadeOverlay;

    void updateOverlay(float[] points, long time) {
        long age = SystemClock.elapsedRealtime() - time;
        if (points == null || time < overlay.measuredAt || age < 0 || age >= OUTLINE_HOLD_MS) return;
        overlay.show(points, time);
        main.removeCallbacks(fadeOverlay);
        if (age < TRACK_TIMEOUT_MS) main.postDelayed(fadeOverlay, TRACK_TIMEOUT_MS - age);
        main.removeCallbacks(clearOverlay);
        main.postDelayed(clearOverlay, OUTLINE_HOLD_MS - age);
    }

    private static final class Landmarks extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private float[] points;
        private long measuredAt;
        Landmarks(Context context) {
            super(context);
            paint.setColor(0xffffc662);
            paint.setStrokeWidth(context.getResources().getDisplayMetrics().density * 1.6f);
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }
        void show(float[] points, long time) {
            this.points = points;
            measuredAt = time;
            invalidate();
        }
        @Override protected void onSizeChanged(int w, int h, int oldw, int oldh) {
            // A previously projected hand belongs to the old viewport.
            points = null;
        }
        @Override protected void onDraw(Canvas canvas) {
            if (points == null) return;
            long age = SystemClock.elapsedRealtime() - measuredAt;
            if (age >= OUTLINE_HOLD_MS) return;
            if (age < TRACK_TIMEOUT_MS) {
                paint.setAlpha(255);
            } else {
                paint.setAlpha((int)(255 * (OUTLINE_HOLD_MS-age) / (OUTLINE_HOLD_MS-TRACK_TIMEOUT_MS)));
                postInvalidateOnAnimation();
            }
            for (int i = 1; i < 21; i++) {
                int parent = i % 4 == 1 ? 0 : i - 1;
                float x = points[i*2], y = points[i*2+1];
                canvas.drawLine(points[parent*2], points[parent*2+1], x, y, paint);
                canvas.drawCircle(x, y, paint.getStrokeWidth(), paint);
            }
        }
    }
    private final TextView placeholder, status, calibrationHint, timing;
    private final Button lensButton, cameraButton, followButton, calibrationButton;
    private String selectedId;
    private TeachingCamera camera;
    private Mode mode = Mode.PREVIEW;
    private int generation, validFrames;
    private long lastGood = -1, lastSample = -1, lastArrival, silenceLimit, lastCommandAt, requestedAt, waitUntil;
    private long lastStepAt;
    private double[] recoveryBaseline;

    public VisionPanel(Activity activity, Listener listener) {
        this(activity,listener,null);
    }

    VisionPanel(Activity activity, Listener listener, LinearLayout controlsPane) {
        super(activity);
        this.activity = activity;
        this.listener = listener;
        s = new StudioStyle(activity);
        preferences = activity.getSharedPreferences("teaching_camera", Context.MODE_PRIVATE);
        selectedId = preferences.getString("lens", "");
        loadCalibration();
        setOrientation(VERTICAL);

        stage = new FrameLayout(activity);
        s.surface(stage, StudioStyle.STAGE, 20, false);
        stage.setClipToOutline(true);
        HandDiagram guide = new HandDiagram(activity,true);
        guide.pose(new double[]{22,8,6,10,19,27});
        FrameLayout.LayoutParams guideSize = new FrameLayout.LayoutParams(s.dp(124),s.dp(124),Gravity.CENTER);
        guideSize.bottomMargin=s.dp(32);
        stage.addView(guide,guideSize);
        picture = new PreviewView(activity);
        picture.setImplementationMode(PreviewView.ImplementationMode.COMPATIBLE);
        picture.setScaleType(PreviewView.ScaleType.FIT_CENTER);
        picture.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        stage.addView(picture, -1, -1);
        overlay = new Landmarks(activity);
        clearOverlay = () -> overlay.show(null, 0);
        fadeOverlay = overlay::invalidate;
        stage.addView(overlay, -1, -1);
        placeholder = s.text("摄像头已关闭", 19, 0xffe8edff, true);
        placeholder.setGravity(Gravity.CENTER);
        FrameLayout.LayoutParams caption=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM);
        caption.bottomMargin=s.dp(18);stage.addView(placeholder,caption);
        picture.setBackgroundColor(StudioStyle.STAGE);
        picture.setVisibility(INVISIBLE);
        addView(stage, new LayoutParams(LayoutParams.MATCH_PARENT, s.dp(228)));

        LinearLayout devices = s.card();
        LinearLayout settings = controlsPane == null ? this : controlsPane;
        s.add(settings, devices, 10);
        TextView cameraTitle = s.text("本机摄像头", 18, s.ink, true);
        s.add(devices, cameraTitle, 0);
        LinearLayout controls = s.row();
        s.add(devices, controls, 8);
        lensButton = s.button("选择镜头", this::chooseLens);
        s.expand(controls, lensButton);
        View gap = new View(activity);
        controls.addView(gap, s.dp(8), 1);
        cameraButton = s.button("开启摄像头", this::toggleCamera);
        s.expand(controls, cameraButton);
        status = s.text("开启摄像头后，将右手完整放入画面。图像仅在本机处理。", 14, s.secondary, false);
        s.add(devices, status, 10);

        followButton = s.button("开始跟随", this::toggleFollow);
        s.add(devices, followButton, 8);
        timing = s.text("", 13, s.secondary, false);
        timing.setVisibility(GONE);
        s.add(devices, timing, 8);
        LinearLayout teaching = s.card();
        s.add(settings, teaching, 10);
        s.add(teaching, s.text("个人校准（可选）", 18, s.ink, true), 0);
        calibrationHint = s.text("", 15, s.secondary, false);
        s.add(teaching, calibrationHint, 5);
        calibrationButton = s.button("", this::calibrate);
        s.add(teaching, calibrationButton, 9);
        refreshLenses();
        setControlState();
    }

    void expandPreview(boolean wide) {
        stage.setLayoutParams(new LayoutParams(LayoutParams.MATCH_PARENT,s.dp(wide?360:228)));
    }

    private void showStats() {
        if (camera == null) return;
        timing.setText(stats.report(SystemClock.elapsedRealtime(), listener.roundTripMs()));
        main.postDelayed(refreshStats, 1000);
    }

    private void setControlState() {
        boolean live = camera != null;
        cameraButton.setText(live ? "关闭摄像头" : "开启摄像头");
        cameraButton.setEnabled(live || !lenses.isEmpty() || !permitted());
        Lens selected = selected();
        lensButton.setText(selected == null ? "查找镜头" : selected.label);
        lensButton.setContentDescription(selected == null ? "重新查找可用镜头" : "选择镜头，" + selected.label);
        s.paintButton(cameraButton, !live);
        s.paintButton(lensButton, false);
        int step = mapper.anchors[0] == null ? 0 : mapper.anchors[1] == null ? 1 : 2;
        String[] hints = {"1 / 3　自然张开五指，拇指向外展开。", "2 / 3　握拳，同时弯曲拇指和其余四指。",
                "3 / 3　保持拇指伸直，向掌心横收。"};
        String[] actions = {"采集张开姿态", "采集握拳姿态", "采集拇指横收"};
        calibrationHint.setText(mapper.calibrated() ? "已使用你的三步校准。" : "当前使用默认手型。"+hints[step]);
        calibrationButton.setText(mapper.calibrated() ? "重新校准" : actions[step]);
        calibrationButton.setEnabled(live);
        s.paintButton(calibrationButton, false);
        followButton.setText(mode == Mode.PREVIEW ? "开始跟随" : mode == Mode.WAITING ? "取消等待" : "停止跟随");
        followButton.setEnabled(live);
        s.paintButton(followButton, live);
    }

    private boolean permitted() {
        return activity.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;
    }

    private Lens selected() {
        for (Lens lens : lenses) if (lens.id.equals(selectedId)) return lens;
        return null;
    }

    private void refreshLenses() {
        lenses.clear();
        try {
            CameraManager manager = (CameraManager) activity.getSystemService(Context.CAMERA_SERVICE);
            Map<String, Integer> totals = new HashMap<>();
            List<Lens> found = new ArrayList<>();
            for (String id : manager.getCameraIdList()) {
                CameraCharacteristics c = manager.getCameraCharacteristics(id);
                StreamConfigurationMap streams = c.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
                if (streams != null && !streams.isOutputSupportedFor(ImageFormat.YUV_420_888)) continue;
                Integer facing = c.get(CameraCharacteristics.LENS_FACING);
                String name = Integer.valueOf(CameraCharacteristics.LENS_FACING_FRONT).equals(facing)
                        ? "前置摄像头" : Integer.valueOf(CameraCharacteristics.LENS_FACING_BACK).equals(facing)
                        ? "后置摄像头" : "外接摄像头";
                found.add(new Lens(id, name));
                totals.put(name, totals.containsKey(name) ? totals.get(name) + 1 : 1);
            }
            for (Lens lens : found) lenses.add(totals.get(lens.label) == 1 ? lens :
                    new Lens(lens.id, lens.label + " · " + lens.id));
            if (selected() == null && !lenses.isEmpty()) {
                selectedId = lenses.get(0).id;
                for (Lens lens : lenses) if (lens.label.startsWith("前置")) { selectedId = lens.id; break; }
            }
            if (lenses.isEmpty() && permitted()) status.setText("手机没有报告可用镜头。");
        } catch (Exception e) { status.setText("无法读取镜头列表，请检查系统相机权限。"); }
    }

    private void chooseLens() {
        refreshLenses();
        setControlState();
        if (lenses.isEmpty()) return;
        String[] labels = new String[lenses.size()];
        int current = 0;
        for (int i = 0; i < lenses.size(); i++) {
            labels[i] = lenses.get(i).label;
            if (lenses.get(i).id.equals(selectedId)) current = i;
        }
        new AlertDialog.Builder(activity).setTitle("选择摄像头")
                .setSingleChoiceItems(labels, current, (dialog, which) -> {
                    Lens lens = lenses.get(which);
                    dialog.dismiss();
                    if (lens.id.equals(selectedId)) return;
                    boolean reopen = camera != null;
                    stop();
                    selectedId = lens.id;
                    preferences.edit().putString("lens", selectedId).apply();
                    setControlState();
                    if (reopen) openCamera();
                }).setNegativeButton("取消", null).show();
    }

    private void toggleCamera() {
        if (camera != null) { stop(); return; }
        if (!permitted()) {
            activity.requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA_REQUEST);
            return;
        }
        openCamera();
    }

    public void onPermissionResult(int code, int[] grants) {
        if (code != CAMERA_REQUEST || !isShown() || !isAttachedToWindow()) return;
        if (grants.length != 0 && grants[0] == PackageManager.PERMISSION_GRANTED) openCamera();
        else status.setText("需要相机权限才能显示画面。可在系统设置的应用权限中开启。");
    }

    private void openCamera() {
        if (camera != null || !permitted()) return;
        String requested = selectedId;
        refreshLenses();
        if (!requested.isEmpty() && !requested.equals(selectedId)) {
            status.setText("原镜头已断开，请确认镜头后再次开启。");
            setControlState();
            return;
        }
        Lens lens = selected();
        if (lens == null) { setControlState(); return; }
        int epoch = ++generation;
        placeholder.setText("正在开启" + lens.label);
        placeholder.setVisibility(VISIBLE);
        picture.setVisibility(VISIBLE);
        camera = new TeachingCamera(activity, picture, new TeachingCamera.Output() {
            @Override public void previewReady() {
                if (epoch == generation) {
                    placeholder.setVisibility(GONE);
                    if (validFrames == 0 && mode == Mode.PREVIEW) status.setText("摄像头已开启，等待右手入镜。");
                }
            }
            @Override public void orientationChanged() {
                if (epoch != generation) return;
                clearOverlay.run();
                discardMotion();
                recent.clear();
            }
            @Override public void reading(VisionMapper.Reading reading, float[] points, PreviewGeometry geometry,
                                          VisionStats.Frame frame) {
                if (epoch != generation) return;
                long now = SystemClock.elapsedRealtime(), time = frame.capturedAt;
                stats.received(frame, reading != null && time > lastSample && time <= now
                        && now - time < TRACK_TIMEOUT_MS, now);
                onReading(reading, time, points != null);
                if (points != null && geometry.mapToPreview(points, overlay.getWidth(), overlay.getHeight())) {
                    updateOverlay(points, time);
                }
            }
            @Override public void error(String message) {
                if (epoch != generation) return;
                stop();
                status.setText(message);
            }
        });
        stats.start(SystemClock.elapsedRealtime());
        timing.setText("正在测量识别耗时…");
        timing.setVisibility(VISIBLE);
        main.postDelayed(refreshStats, 1000);
        camera.start(lens.id);
        status.setText("正在启动本机右手识别…");
        setControlState();
    }

    // A press and a camera callback both reconcile deadlines before using this state.
    // This also handles a delayed main thread receiving a frame before its timeout callback.
    private void recover(long now) {
        if (mode != Mode.FOLLOWING) return;
        discardMotion();
        mode = Mode.RECOVERING;
        requestedAt = now;
        validFrames = 0;
        recent.clear();
        waitUntil = lastCommandAt + RECOVERY_MS;
        main.postDelayed(endWait, Math.max(0, waitUntil - now));
        status.setText("已保持姿态，3 秒内重新识别右手会自动继续。");
    }

    void onOutputAlignment(double[] baseline) {
        long now = SystemClock.elapsedRealtime();
        recover(now);
        if (mode != Mode.RECOVERING && mode != Mode.WAITING) return;
        // Only frames captured after the new physical baseline may restart motion.
        requestedAt = now;
        validFrames = 0;
        recent.clear();
        recoveryBaseline = baseline == null ? null : baseline.clone();
        expire(now);
    }

    private void expire(long now) {
        if (validFrames > 0 && now - lastArrival >= silenceLimit) {
            validFrames = 0;
            recent.clear();
            if (mode == Mode.FOLLOWING) {
                recover(now);
                listener.onHold();
            } else if (mode == Mode.WAITING) {
                status.setText("正在等待新的右手姿态，识别恢复后开始跟随。");
            } else if (mode == Mode.PREVIEW) {
                status.setText("等待右手，请让手掌和手腕完整入镜。");
            }
        }
        if ((mode == Mode.WAITING || mode == Mode.RECOVERING) && now >= waitUntil) {
            boolean lost = mode == Mode.RECOVERING;
            cancelFollow();
            status.setText(lost ? "右手跟随未能在 3 秒内恢复，已停止。可再次点开始跟随。" :
                    "等待已结束。右手入镜后可再次点开始跟随。");
        }
    }

    private final Runnable checkDeadline = () -> expire(SystemClock.elapsedRealtime());
    private final Runnable endWait = () -> expire(SystemClock.elapsedRealtime());

    private void discardMotion() {
        main.removeCallbacks(move);
        motion.discard();
    }

    private void moveOneStep() {
        long now = SystemClock.elapsedRealtime();
        expire(now);
        if (camera == null || mode != Mode.FOLLOWING) return;
        if (!listener.canFollow()) {
            if (listener.isAligning()) recover(now);
            else cancelFollow();
            return;
        }
        float[] sample = motion.step(now);
        if (sample != null) {
            lastStepAt = now;
            listener.onFollowStep(sample);
            stats.submitted(lastGood, SystemClock.elapsedRealtime());
        }
        if (motion.pending()) main.postDelayed(move, VisionMotion.TICK_MS);
    }

    void onReading(VisionMapper.Reading reading, long time, boolean visibleHand) {
        if (camera == null) return;
        long now = SystemClock.elapsedRealtime();
        expire(now);
        if (time <= lastSample || time > now) return;
        lastSample = time;
        if (mode != Mode.PREVIEW && !listener.canFollow()) {
            if (listener.isAligning()) {
                recover(now);
                return;
            }
            cancelFollow();
        }
        if ((mode == Mode.RECOVERING || mode == Mode.WAITING) && time < requestedAt) return;
        if (reading == null || now - time >= TRACK_TIMEOUT_MS) {
            discardMotion();
            if (mode == Mode.RECOVERING) validFrames = 0;
            if (mode == Mode.PREVIEW && validFrames == 0 && visibleHand)
                status.setText(reading == null ? "正在确认关节姿态，请让手掌和手腕完整入镜。" : "姿态数据延迟，正在等待新画面。");
            else if (mode == Mode.PREVIEW && validFrames == 0 && lastGood < 0)
                status.setText("等待右手，请让手掌和手腕完整入镜。");
            recent.clear();
            return;
        }
        validFrames = validFrames > 0 && time-lastGood < CONFIRM_WINDOW_MS ? 2 : 1;
        // Measure cadence separately from capture age. A slow camera can still deliver fresh poses.
        long interval = Math.max(time - lastGood, now - lastArrival);
        silenceLimit = validFrames == 1 ? CONFIRM_WINDOW_MS :
                Math.max(TRACK_TIMEOUT_MS, Math.min(MAX_SILENCE_MS, interval + 100));
        lastGood = time;
        lastArrival = now;
        main.removeCallbacks(checkDeadline);
        main.postDelayed(checkDeadline, silenceLimit);
        if (validFrames < 2) {
            discardMotion();
            if (mode == Mode.PREVIEW) status.setText("正在确认右手…");
            return;
        }
        if (reading.canCalibrate) {
            recent.addLast(new Sample(time, reading.angles));
            while (recent.size() > 12 || recent.peekFirst().time < time - 600) recent.removeFirst();
        } else recent.clear();
        if (mode == Mode.WAITING || mode == Mode.RECOVERING) {
            float[] baseline = motion.start(recoveryBaseline != null ? recoveryBaseline : listener.followBaseline());
            recoveryBaseline = null;
            beginFollow();
            if (baseline != null) {
                mapper.startAt(baseline, time - interval);
                lastStepAt = now;
                listener.onFollowStep(baseline);
            }
        }
        boolean following = mode == Mode.FOLLOWING;
        if (following) lastCommandAt = time;
        String message = following ? "正在跟随右手" : "已识别右手 · 预览中";
        if (mode != Mode.WAITING && !message.contentEquals(status.getText())) status.setText(message);
        float[] pose = mapper.map(reading, time);
        if (following) {
            // New detections replace the goal without restarting the output clock.
            boolean scheduled = motion.pending();
            if (!motion.offer(mapper.followTarget(), interval, time, now)) main.removeCallbacks(move);
            else if (!scheduled) {
                long wait = lastStepAt + VisionMotion.TICK_MS - now;
                if (wait > 0) main.postDelayed(move, wait);
                else moveOneStep();
            }
        }
        listener.onPose(pose, following);
    }

    private void calibrate() {
        if (mapper.calibrated()) {
            new AlertDialog.Builder(activity).setTitle("重新校准右手？")
                    .setMessage("重新采集张开、握拳和拇指横收三个姿态。")
                    .setNegativeButton("取消", null)
                    .setPositiveButton("重新校准", (d, w) -> {
                        cancelFollow();
                        java.util.Arrays.fill(mapper.anchors, null);
                        mapper.reset(); recent.clear(); saveCalibration(); setControlState();
                    }).show();
            return;
        }
        cancelFollow();
        int step = mapper.anchors[0] == null ? 0 : mapper.anchors[1] == null ? 1 : 2;
        if (recent.size() < 3 || SystemClock.elapsedRealtime() - recent.peekLast().time > 300) {
            explain("请让右手完整入镜，保持当前姿态片刻后再采样。"); return;
        }
        List<double[]> values = new ArrayList<>();
        for (Sample sample : recent) values.add(sample.angles);
        try {
            mapper.calibrate(step, VisionMapper.median(values));
            recent.clear();
            saveCalibration();
            setControlState();
            explain(step == 2 ? "右手校准完成" : "已采集，请进行下一步");
        } catch (IllegalArgumentException e) { explain(e.getMessage()); }
    }

    private void toggleFollow() {
        if (mode != Mode.PREVIEW) { cancelFollow(); return; }
        if (camera == null) { explain("请先开启摄像头。"); return; }
        if (!listener.canFollow()) { explain("请先在控制页启用电机，并切换到实时控制。"); return; }
        long now = SystemClock.elapsedRealtime();
        expire(now);
        mode = Mode.WAITING;
        requestedAt = now;
        waitUntil = now + FOLLOW_WAIT_MS;
        main.postDelayed(endWait, FOLLOW_WAIT_MS);
        setControlState();
        status.setText(validFrames >= 2 ? "已识别右手，收到下一帧姿态后开始跟随。" :
                "等待右手入镜，5 秒内识别到后开始跟随。");
    }

    private void beginFollow() {
        main.removeCallbacks(endWait);
        mode = Mode.FOLLOWING;
        setControlState();
        status.setText("正在跟随右手");
    }

    public void cancelFollow() {
        if (mode == Mode.PREVIEW) return;
        discardMotion();
        boolean wasFollowing = mode == Mode.FOLLOWING;
        boolean waiting = mode == Mode.WAITING;
        mode = Mode.PREVIEW;
        recoveryBaseline = null;
        main.removeCallbacks(endWait);
        setControlState();
        status.setText(waiting ? "已取消等待" : "已停止跟随");
        if (wasFollowing) listener.onHold();
    }

    public boolean isCameraOpen() { return camera != null; }

    public void stop() {
        generation++;
        cancelFollow();
        boolean wasOpen = camera != null;
        if (wasOpen) { camera.stop(); camera = null; }
        mapper.reset();
        recent.clear();
        validFrames = 0; lastGood = -1; lastSample = -1;
        main.removeCallbacks(checkDeadline);
        main.removeCallbacks(refreshStats);
        timing.setVisibility(GONE);
        timing.setText("");
        main.removeCallbacks(fadeOverlay);
        main.removeCallbacks(clearOverlay);
        clearOverlay.run();
        picture.setVisibility(INVISIBLE);
        placeholder.setText("摄像头已关闭");
        placeholder.setVisibility(VISIBLE);
        status.setText("开启摄像头后，将右手完整放入画面。图像仅在本机处理。");
        setControlState();
        if (wasOpen) listener.onCameraClosed();
    }

    @Override protected void onDetachedFromWindow() {
        stop();
        super.onDetachedFromWindow();
    }

    private void explain(String message) {
        status.setText(message);
        Toast.makeText(activity, message, Toast.LENGTH_SHORT).show();
    }

    private void saveCalibration() {
        JSONArray all = new JSONArray();
        try {
            for (double[] anchor : mapper.anchors) {
                if (anchor == null) break;
                JSONArray row = new JSONArray();
                for (double value : anchor) row.put(value);
                all.put(row);
            }
            preferences.edit().putString("calibration.v1", all.toString()).apply();
        } catch (JSONException e) { explain("无法保存校准数据"); }
    }

    private void loadCalibration() {
        try {
            JSONArray all = new JSONArray(preferences.getString("calibration.v1", "[]"));
            for (int step = 0; step < all.length(); step++) {
                JSONArray row = all.getJSONArray(step);
                if (row.length() != 6) throw new JSONException("axes");
                double[] sample = new double[6];
                for (int i = 0; i < 6; i++) sample[i] = row.getDouble(i);
                mapper.calibrate(step, sample);
            }
        } catch (JSONException | IllegalArgumentException e) { java.util.Arrays.fill(mapper.anchors, null); }
    }
}
