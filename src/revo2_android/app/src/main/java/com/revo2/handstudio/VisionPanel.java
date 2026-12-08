package com.revo2.handstudio;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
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
import android.widget.ImageView;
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

/** Local camera preview and explicit opt-in to calibrated right-hand following. */
public final class VisionPanel extends LinearLayout {
    public static final int CAMERA_REQUEST = 5731;

    public interface Listener {
        void onPose(float[] pose, boolean following);
        boolean canFollow();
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
    private final ArrayDeque<Sample> recent = new ArrayDeque<>();
    private final ArrayList<Lens> lenses = new ArrayList<>();
    private final ImageView picture;
    private final TextView placeholder, status, calibrationHint;
    private final Button lensButton, cameraButton, followButton, calibrationButton;
    private String selectedId;
    private TeachingCamera camera;
    private boolean following;
    private int generation, stable;
    private long lastGood, lastSample;

    public VisionPanel(Activity activity, Listener listener) {
        super(activity);
        this.activity = activity;
        this.listener = listener;
        s = new StudioStyle(activity);
        preferences = activity.getSharedPreferences("teaching_camera", Context.MODE_PRIVATE);
        selectedId = preferences.getString("lens", "");
        loadCalibration();
        setOrientation(VERTICAL);

        FrameLayout stage = new FrameLayout(activity);
        s.surface(stage, StudioStyle.STAGE, 20, false);
        stage.setClipToOutline(true);
        HandDiagram guide = new HandDiagram(activity,true);
        guide.pose(new double[]{22,8,6,10,19,27});
        FrameLayout.LayoutParams guideSize = new FrameLayout.LayoutParams(s.dp(124),s.dp(124),Gravity.CENTER);
        guideSize.bottomMargin=s.dp(32);
        stage.addView(guide,guideSize);
        picture = new ImageView(activity);
        picture.setScaleType(ImageView.ScaleType.FIT_CENTER);
        picture.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        stage.addView(picture, -1, -1);
        placeholder = s.text("摄像头已关闭", 19, 0xffe8edff, true);
        placeholder.setGravity(Gravity.CENTER);
        FrameLayout.LayoutParams caption=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM);
        caption.bottomMargin=s.dp(18);stage.addView(placeholder,caption);
        picture.setBackgroundColor(StudioStyle.STAGE);
        picture.setVisibility(INVISIBLE);
        addView(stage, new LayoutParams(LayoutParams.MATCH_PARENT, s.dp(228)));

        LinearLayout devices = s.card();
        s.add(this, devices, 10);
        TextView cameraTitle = s.text("手机摄像头", 18, s.ink, true);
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

        LinearLayout teaching = s.card();
        s.add(this, teaching, 10);
        s.add(teaching, s.text("右手校准", 18, s.ink, true), 0);
        calibrationHint = s.text("", 15, s.secondary, false);
        s.add(teaching, calibrationHint, 5);
        calibrationButton = s.button("", this::calibrate);
        s.add(teaching, calibrationButton, 9);
        followButton = s.button("开始跟随", this::toggleFollow);
        s.add(teaching, followButton, 8);
        refreshLenses();
        setControlState();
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
        calibrationHint.setText(mapper.calibrated() ? "三步校准已完成。进入实时控制并启用电机后，可开启跟随。" : hints[step]);
        calibrationButton.setText(mapper.calibrated() ? "重新校准" : actions[step]);
        calibrationButton.setEnabled(live);
        s.paintButton(calibrationButton, false);
        followButton.setText(following ? "停止跟随" : "开始跟随");
        followButton.setEnabled(live && mapper.calibrated());
        s.paintButton(followButton, following || (live && mapper.calibrated()));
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
        camera = new TeachingCamera(activity, new TeachingCamera.Output() {
            @Override public void frame(Bitmap frame, boolean mirror, VisionMapper.Reading reading, long time) {
                if (epoch != generation) return;
                picture.setScaleX(mirror ? -1 : 1);
                picture.setImageBitmap(frame);
                picture.setVisibility(VISIBLE);
                placeholder.setVisibility(GONE);
                onReading(reading, time);
            }
            @Override public void error(String message) {
                if (epoch != generation) return;
                stop();
                status.setText(message);
            }
        });
        camera.start(lens.id);
        status.setText("正在启动本机右手识别…");
        setControlState();
    }

    private void onReading(VisionMapper.Reading reading, long time) {
        long now = SystemClock.elapsedRealtime();
        if (time - lastSample > 350) { stable = 0; recent.clear(); }
        lastSample = time;
        if (reading == null || now - time > 350) {
            stable = 0;
            recent.clear();
            if (!following) status.setText("等待右手，请让五指和手腕完整入镜。");
            return;
        }
        stable++;
        if (stable < 3) return;
        lastGood = time;
        main.removeCallbacks(lostTrack);
        if (following) main.postDelayed(lostTrack, Math.max(1, 350 - (now - time)));
        if (reading.canCalibrate) {
            recent.addLast(new Sample(time, reading.angles));
            while (recent.size() > 12 || recent.peekFirst().time < time - 600) recent.removeFirst();
        } else recent.clear();
        if (following && !listener.canFollow()) cancelFollow();
        status.setText(following ? "正在跟随右手" : "已识别右手 · 预览中");
        listener.onPose(mapper.map(reading.angles, time), following);
    }

    private final Runnable lostTrack = this::holdOnTrackLoss;

    private void holdOnTrackLoss() {
        if (following) {
            cancelFollow();
            status.setText("右手追踪中断，已保持当前目标。重新识别后可再次开始跟随。");
        }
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
        if (following) { cancelFollow(); return; }
        if (!listener.canFollow()) { explain("请先在控制页启用电机，并切换到实时控制。"); return; }
        if (!mapper.calibrated() || stable < 3 || SystemClock.elapsedRealtime() - lastGood > 300) {
            explain("请先完成校准，并让右手稳定出现在画面中。"); return;
        }
        following = true;
        main.removeCallbacks(lostTrack);
        main.postDelayed(lostTrack, Math.max(1, 350 - (SystemClock.elapsedRealtime() - lastGood)));
        setControlState();
        status.setText("正在跟随右手");
    }

    public void cancelFollow() {
        main.removeCallbacks(lostTrack);
        if (!following) return;
        following = false;
        setControlState();
        status.setText("已停止跟随");
        listener.onHold();
    }

    public boolean isCameraOpen() { return camera != null; }

    public void stop() {
        generation++;
        cancelFollow();
        boolean wasOpen = camera != null;
        if (wasOpen) { camera.stop(); camera = null; }
        mapper.reset();
        recent.clear();
        stable = 0; lastGood = 0; lastSample = 0;
        picture.setImageDrawable(null);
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
