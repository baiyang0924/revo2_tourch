package com.revo2.handstudio;

import android.app.Activity;
import android.content.Context;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.display.DisplayManager;
import android.view.Display;
import android.graphics.Bitmap;
import android.graphics.Matrix;
import android.graphics.RectF;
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
import androidx.lifecycle.Lifecycle;
import androidx.lifecycle.LifecycleOwner;
import androidx.lifecycle.LifecycleRegistry;

import com.google.common.util.concurrent.ListenableFuture;
import com.google.mediapipe.framework.image.BitmapImageBuilder;
import com.google.mediapipe.framework.image.MPImage;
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
import java.util.concurrent.atomic.AtomicReference;

/** The camera feeds the viewfinder directly. Only the newest available image is analyzed. */
final class TeachingCamera implements LifecycleOwner {
    interface Output {
        void previewReady();
        void reading(VisionMapper.Reading sample, float[] points, PreviewGeometry geometry, VisionStats.Frame frame);
        void orientationChanged();
        void error(String message);
    }

    private final Activity activity;
    private final PreviewView view;
    private final Output output;
    private final LifecycleRegistry lifecycle = new LifecycleRegistry(this);
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final AtomicReference<Runnable> newestResult = new AtomicReference<>();
    private volatile boolean mirrorPreview;
    private long rotatedAt = -1;
    private final DisplayManager displays;
    private final DisplayManager.DisplayListener rotationListener = new DisplayManager.DisplayListener() {
        @Override public void onDisplayAdded(int id) {}
        @Override public void onDisplayRemoved(int id) {}
        @Override public void onDisplayChanged(int id) {
            Display display = view.getDisplay();
            if (!closed && display != null && display.getDisplayId() == id && preview != null && analysis != null
                    && analysis.getTargetRotation() != display.getRotation()) {
                rotatedAt = SystemClock.elapsedRealtime();
                output.orientationChanged();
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
    private final RightHandTracker tracker = new RightHandTracker();
    private double opposition = Double.NaN;
    private long lastMeasurement = -1;
    private long clockOffset = Long.MAX_VALUE;
    private long lastModelTime = -1;

    TeachingCamera(Activity activity, PreviewView view, Output output) {
        this.activity = activity;
        this.view = view;
        this.output = output;
        displays = (DisplayManager) activity.getSystemService(Context.DISPLAY_SERVICE);
    }

    @Override public Lifecycle getLifecycle() { return lifecycle; }

    void start(String id) {
        // Load the model on the same worker as inference, in parallel with CameraX
        // startup. No frame is held open to initialize the detector.
        worker.execute(this::prepareDetector);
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

    private void prepareDetector() {
        if (closed) return;
        try {
            BaseOptions base = BaseOptions.builder().setModelAssetPath("hand_landmarker.task").build();
            detector = HandLandmarker.createFromOptions(activity, HandLandmarker.HandLandmarkerOptions.builder()
                    .setBaseOptions(base).setRunningMode(RunningMode.VIDEO).setNumHands(2).build());
        } catch (RuntimeException | LinkageError e) {
            main.post(() -> { if (!closed) fail("手部识别未能运行，请重新开启镜头。"); });
        }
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
            mirrorPreview = info.getLensFacing() == CameraSelector.LENS_FACING_FRONT;
            Integer source = Camera2CameraInfo.from(info).getCameraCharacteristic(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE);
            sensorUsesElapsedTime = Integer.valueOf(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME).equals(source);
            int rotation = view.getDisplay().getRotation();
            preview = new Preview.Builder().setTargetRotation(rotation).build();
            preview.setSurfaceProvider(view.getSurfaceProvider());
            analysis = new ImageAnalysis.Builder().setTargetRotation(rotation)
                    .setTargetResolution(new Size(480, 360))
                    .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
                    .setOutputImageRotationEnabled(true)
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
            if (closed || detector == null) return;
            long now = SystemClock.elapsedRealtime();
            long sensorMs = frame.getImageInfo().getTimestamp() / 1_000_000;
            // Some Camera2 devices use a different monotonic origin. Preserve elapsed frame age.
            clockOffset = Math.min(clockOffset, now - sensorMs);
            long time = Math.min(now, sensorUsesElapsedTime ? sensorMs : sensorMs + clockOffset);
            if (now - time >= VisionPanel.TRACK_TIMEOUT_MS || sensorMs <= lastModelTime) return;
            Bitmap source = frame.toBitmap();
            int rotation = frame.getImageInfo().getRotationDegrees();
            Bitmap upright = source;
            // CameraX normally delivers upright RGBA in a single native pass.
            // Honor a residual transform if a camera still supplies one.
            if (rotation != 0) {
                Matrix rotate = new Matrix();
                rotate.setRotate(rotation);
                upright = Bitmap.createBitmap(source, 0, 0, source.getWidth(), source.getHeight(), rotate, false);
                if (source != upright) source.recycle();
            }
            VisionMapper.Reading reading = null;
            float[] points = null;
            VisionStats.Frame timing;
            int w = upright.getWidth(), h = upright.getHeight();
            try (MPImage input = new BitmapImageBuilder(upright).build()) {
                long before = SystemClock.elapsedRealtime();
                if (closed || before - time >= VisionPanel.TRACK_TIMEOUT_MS) return;
                lastModelTime = sensorMs;
                HandLandmarkerResult result = detector.detectForVideo(input, sensorMs);
                timing = new VisionStats.Frame(time, now, SystemClock.elapsedRealtime() - before, sensorUsesElapsedTime);
                int index = tracker.select(result.handedness(), result.landmarks(), time);
                if (index >= 0) {
                    List<NormalizedLandmark> imagePoints = result.landmarks().get(index);
                    points = new float[42];
                    for (int i = 0; i < 21; i++) {
                        NormalizedLandmark point = imagePoints.get(i);
                        points[2*i] = point.x()*w;
                        points[2*i+1] = point.y()*h;
                    }
                    if (index < result.worldLandmarks().size() && result.worldLandmarks().get(index).size() == 21) {
                        double[][] xyz = new double[21][3];
                        List<Landmark> world = result.worldLandmarks().get(index);
                        for (int i = 0; i < xyz.length; i++) {
                            Landmark point = world.get(i);
                            xyz[i][0] = point.x(); xyz[i][1] = point.y(); xyz[i][2] = point.z();
                        }
                        if (time - lastMeasurement >= VisionPanel.TRACK_TIMEOUT_MS) opposition = Double.NaN;
                        try {
                            reading = VisionMapper.measure(xyz, opposition);
                            opposition = reading.angles[0];
                            lastMeasurement = time;
                        } catch (IllegalArgumentException ignored) { /* Still display the visible 2D landmarks. */ }
                    }
                }
            }
            final VisionMapper.Reading sample = reading;
            final float[] landmarks = points;
            final PreviewGeometry geometry = points == null ? null : new PreviewGeometry(
                    new RectF(frame.getCropRect()), frame.getWidth(), frame.getHeight(), rotation, mirrorPreview);
            // CameraX limits the input queue. Also coalesce completed detections when
            // the UI is busy, so it cannot replay a backlog of older hand movements.
            if (newestResult.getAndSet(() -> {
                if (time > rotatedAt) output.reading(sample, landmarks, geometry, timing);
            }) == null) {
                main.post(() -> {
                    Runnable result = newestResult.getAndSet(null);
                    if (!closed && result != null) result.run();
                });
            }
        } catch (RuntimeException | LinkageError e) {
            main.post(() -> { if (!closed) fail("手部识别未能运行，请重新开启镜头。"); });
        } finally { frame.close(); }
    }

    private void fail(String message) {
        if (closed) return;
        stop();
        output.error(message);
    }

    void stop() {
        if (closed) return;
        closed = true;
        newestResult.set(null);
        displays.unregisterDisplayListener(rotationListener);
        lifecycle.setCurrentState(Lifecycle.State.DESTROYED);
        if (analysis != null) analysis.clearAnalyzer();
        if (provider != null && preview != null && analysis != null) provider.unbind(preview, analysis);
        worker.execute(() -> { if (detector != null) detector.close(); });
        worker.shutdown();
    }
}
