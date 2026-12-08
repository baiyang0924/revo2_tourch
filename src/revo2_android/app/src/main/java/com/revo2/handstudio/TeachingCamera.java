package com.revo2.handstudio;

import android.app.Activity;
import android.content.Context;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.display.DisplayManager;
import android.view.Display;
import android.graphics.Bitmap;
import android.graphics.Matrix;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Size;

import androidx.camera.camera2.interop.Camera2CameraInfo;
import androidx.camera.core.Camera;
import androidx.camera.core.CameraInfo;
import androidx.camera.core.CameraSelector;
import androidx.camera.core.CameraState;
import androidx.camera.core.ImageAnalysis;
import androidx.camera.core.ImageProxy;
import androidx.camera.core.Preview;
import androidx.camera.core.UseCaseGroup;
import androidx.camera.core.ViewPort;
import androidx.camera.lifecycle.ProcessCameraProvider;
import androidx.camera.view.PreviewView;
import androidx.camera.view.transform.ImageProxyTransformFactory;
import androidx.camera.view.transform.OutputTransform;
import androidx.lifecycle.Lifecycle;
import androidx.lifecycle.LifecycleOwner;
import androidx.lifecycle.LifecycleRegistry;

import com.google.common.util.concurrent.ListenableFuture;
import com.google.mediapipe.framework.image.BitmapImageBuilder;
import com.google.mediapipe.framework.image.MPImage;
import com.google.mediapipe.tasks.components.containers.Category;
import com.google.mediapipe.tasks.components.containers.Landmark;
import com.google.mediapipe.tasks.components.containers.NormalizedLandmark;
import com.google.mediapipe.tasks.core.BaseOptions;
import com.google.mediapipe.tasks.vision.core.RunningMode;
import com.google.mediapipe.tasks.vision.handlandmarker.HandLandmarker;
import com.google.mediapipe.tasks.vision.handlandmarker.HandLandmarkerResult;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The camera feeds the viewfinder directly. Only the newest available image is analyzed. */
final class TeachingCamera implements LifecycleOwner {
    interface Output {
        void previewReady();
        void reading(VisionMapper.Reading sample, float[] points, OutputTransform coordinates, long time);
        void error(String message);
    }

    private final Activity activity;
    private final PreviewView view;
    private final Output output;
    private final LifecycleRegistry lifecycle = new LifecycleRegistry(this);
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ImageProxyTransformFactory coordinates = new ImageProxyTransformFactory();
    private final DisplayManager displays;
    private final DisplayManager.DisplayListener rotationListener = new DisplayManager.DisplayListener() {
        @Override public void onDisplayAdded(int id) {}
        @Override public void onDisplayRemoved(int id) {}
        @Override public void onDisplayChanged(int id) {
            Display display = view.getDisplay();
            if (display != null && display.getDisplayId() == id && preview != null && analysis != null) {
                preview.setTargetRotation(display.getRotation());
                analysis.setTargetRotation(display.getRotation());
            }
        }
    };
    private volatile boolean sensorUsesElapsedTime;
    private ProcessCameraProvider provider;
    private Preview preview;
    private ImageAnalysis analysis;
    private volatile boolean closed;
    // Detector, timing and thumb history belong exclusively to the analysis thread.
    private HandLandmarker detector;
    private double opposition = Double.NaN;
    private long clockOffset = Long.MAX_VALUE;
    private long lastModelTime = -1;

    TeachingCamera(Activity activity, PreviewView view, Output output) {
        this.activity = activity;
        this.view = view;
        this.output = output;
        displays = (DisplayManager) activity.getSystemService(Context.DISPLAY_SERVICE);
        coordinates.setUsingRotationDegrees(true);
        // Landmarks refer to the full, rotated input bitmap, before viewport cropping.
        coordinates.setUsingCropRect(false);
    }

    @Override public Lifecycle getLifecycle() { return lifecycle; }

    void start(String id) {
        lifecycle.setCurrentState(Lifecycle.State.RESUMED);
        displays.registerDisplayListener(rotationListener, main);
        view.getPreviewStreamState().observe(this, stream -> {
            if (!closed && stream == PreviewView.StreamState.STREAMING) output.previewReady();
        });
        ListenableFuture<ProcessCameraProvider> future = ProcessCameraProvider.getInstance(activity);
        future.addListener(() -> {
            if (closed) return;
            try {
                provider = future.get();
                view.post(() -> { if (!closed) bind(id); });
            } catch (Exception e) { fail("无法启动手机摄像头，请检查相机权限。"); }
        }, main::post);
    }

    private void bind(String id) {
        if (closed) return;
        ViewPort viewport = view.getViewPort();
        if (viewport == null) {
            view.addOnLayoutChangeListener(new android.view.View.OnLayoutChangeListener() {
                @Override public void onLayoutChange(android.view.View v, int l, int t, int r, int b,
                        int oldL, int oldT, int oldR, int oldB) {
                    if (view.getViewPort() != null) { view.removeOnLayoutChangeListener(this); bind(id); }
                }
            });
            return;
        }
        try {
            CameraSelector selected = new CameraSelector.Builder().addCameraFilter(candidates -> {
                List<CameraInfo> matches = new ArrayList<>();
                for (CameraInfo info : candidates)
                    if (id.equals(Camera2CameraInfo.from(info).getCameraId())) matches.add(info);
                return matches;
            }).build();
            CameraInfo info = selected.filter(provider.getAvailableCameraInfos()).get(0);
            Integer source = Camera2CameraInfo.from(info).getCameraCharacteristic(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE);
            sensorUsesElapsedTime = Integer.valueOf(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME).equals(source);
            int rotation = view.getDisplay().getRotation();
            preview = new Preview.Builder().setTargetRotation(rotation).build();
            preview.setSurfaceProvider(view.getSurfaceProvider());
            analysis = new ImageAnalysis.Builder().setTargetRotation(rotation)
                    .setTargetResolution(new Size(480, 360))
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build();
            analysis.setAnalyzer(worker, this::analyze);
            UseCaseGroup group = new UseCaseGroup.Builder().setViewPort(viewport)
                    .addUseCase(preview).addUseCase(analysis).build();
            Camera camera = provider.bindToLifecycle(this, selected, group);
            camera.getCameraInfo().getCameraState().observe(this, state -> {
                if (state.getError() != null && !closed) fail("摄像头不可用，请关闭其他相机应用或切换镜头。");
            });
        } catch (RuntimeException e) { fail("无法打开所选镜头，请检查相机权限或切换镜头。"); }
    }

    private void analyze(ImageProxy frame) {
        try {
            if (closed) return;
            long now = SystemClock.elapsedRealtime();
            long sensorMs = frame.getImageInfo().getTimestamp() / 1_000_000;
            // Some Camera2 devices use a different monotonic origin. Preserve elapsed frame age.
            clockOffset = Math.min(clockOffset, now - sensorMs);
            long time = sensorUsesElapsedTime ? sensorMs : sensorMs + clockOffset;
            if (now - time > VisionPanel.TRACK_TIMEOUT_MS || sensorMs <= lastModelTime) return;
            if (detector == null) {
                BaseOptions base = BaseOptions.builder().setModelAssetPath("hand_landmarker.task").build();
                detector = HandLandmarker.createFromOptions(activity, HandLandmarker.HandLandmarkerOptions.builder()
                        .setBaseOptions(base).setRunningMode(RunningMode.VIDEO).setNumHands(2).build());
            }
            if (closed || SystemClock.elapsedRealtime() - time > VisionPanel.TRACK_TIMEOUT_MS) return;
            OutputTransform transform = coordinates.getOutputTransform(frame);
            Bitmap source = frame.toBitmap();
            int rotation = frame.getImageInfo().getRotationDegrees();
            Bitmap upright = source;
            if (rotation != 0) {
                Matrix rotate = new Matrix();
                rotate.setRotate(rotation);
                upright = Bitmap.createBitmap(source, 0, 0, source.getWidth(), source.getHeight(), rotate, false);
                if (source != upright) source.recycle();
            }
            VisionMapper.Reading reading = null;
            float[] points = null;
            int w = upright.getWidth(), h = upright.getHeight();
            try (MPImage input = new BitmapImageBuilder(upright).build()) {
                lastModelTime = sensorMs;
                HandLandmarkerResult result = detector.detectForVideo(input, sensorMs);
                int index = singleRight(result);
                if (index >= 0) {
                    double[][] xyz = new double[21][3];
                    List<Landmark> world = result.worldLandmarks().get(index);
                    for (int i = 0; i < xyz.length; i++) {
                        Landmark p = world.get(i);
                        xyz[i][0] = p.x(); xyz[i][1] = p.y(); xyz[i][2] = p.z();
                    }
                    try {
                        reading = VisionMapper.measure(xyz, opposition);
                        opposition = reading.angles[0];
                        points = new float[42];
                        for (int i = 0; i < 21; i++) {
                            NormalizedLandmark p = result.landmarks().get(index).get(i);
                            points[2*i] = p.x()*w; points[2*i+1] = p.y()*h;
                        }
                    } catch (IllegalArgumentException ignored) { /* Treat occlusion as a missing observation. */ }
                }
            }
            if (reading == null) opposition = Double.NaN;
            final VisionMapper.Reading sample = reading;
            final float[] landmarks = points;
            main.post(() -> { if (!closed) output.reading(sample, landmarks, transform, time); });
        } catch (RuntimeException | LinkageError e) {
            main.post(() -> { if (!closed) fail("手部识别未能运行，请重新开启镜头。"); });
        } finally { frame.close(); }
    }

    private static int singleRight(HandLandmarkerResult result) {
        int index = -1;
        for (int i = 0; i < result.handedness().size(); i++) {
            List<Category> categories = result.handedness().get(i);
            if (categories.isEmpty()) continue;
            Category c = categories.get(0);
            if (!"Right".equals(c.categoryName()) || !(c.score() >= .75f)) continue;
            List<NormalizedLandmark> p = result.landmarks().get(i);
            if (p.size() != 21 || result.worldLandmarks().get(i).size() != 21) continue;
            boolean complete = true;
            for (NormalizedLandmark pt : p) complete &= pt.x() >= -.08f && pt.x() <= 1.08f
                    && pt.y() >= -.08f && pt.y() <= 1.08f;
            if (!complete) continue;
            if (index >= 0) return -1; // Two candidate right hands: do not guess the operator.
            index = i;
        }
        return index;
    }

    private void fail(String message) {
        if (closed) return;
        stop();
        output.error(message);
    }

    void stop() {
        if (closed) return;
        closed = true;
        displays.unregisterDisplayListener(rotationListener);
        lifecycle.setCurrentState(Lifecycle.State.DESTROYED);
        if (analysis != null) analysis.clearAnalyzer();
        if (provider != null && preview != null && analysis != null) provider.unbind(preview, analysis);
        worker.execute(() -> { if (detector != null) detector.close(); });
        worker.shutdown();
    }
}
