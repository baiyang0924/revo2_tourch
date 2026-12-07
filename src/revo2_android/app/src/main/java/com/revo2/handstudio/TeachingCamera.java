package com.revo2.handstudio;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.hardware.camera2.*;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Size;

import com.google.mediapipe.framework.image.BitmapImageBuilder;
import com.google.mediapipe.framework.image.MPImage;
import com.google.mediapipe.tasks.components.containers.Category;
import com.google.mediapipe.tasks.components.containers.Landmark;
import com.google.mediapipe.tasks.components.containers.NormalizedLandmark;
import com.google.mediapipe.tasks.core.BaseOptions;
import com.google.mediapipe.tasks.vision.core.RunningMode;
import com.google.mediapipe.tasks.vision.handlandmarker.HandLandmarker;
import com.google.mediapipe.tasks.vision.handlandmarker.HandLandmarkerResult;

import java.nio.ByteBuffer;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;

/** One explicitly opened camera. A single YUV stream feeds an upright preview and inference. */
final class TeachingCamera {
    interface Output {
        void frame(Bitmap bitmap, boolean mirror, VisionMapper.Reading reading, long time);
        void error(String message);
    }

    private final Activity activity;
    private final Output output;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final HandlerThread thread = new HandlerThread("hand-camera");
    private final Handler io;
    private final AtomicBoolean pendingFrame = new AtomicBoolean();
    private final Paint joint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final byte[][] planes = new byte[3][];
    private volatile boolean closed;
    private CameraDevice device;
    private CameraCaptureSession capture;
    private ImageReader reader;
    private HandLandmarker detector;
    private boolean awaitingOpen;
    private boolean front;
    private int sensorAngle;
    private long previousTime;
    private double opposition = Double.NaN;
    private int[] pixels;
    private Bitmap rgb;

    TeachingCamera(Activity activity, Output output) {
        this.activity = activity;
        this.output = output;
        thread.start();
        io = new Handler(thread.getLooper());
    }

    void start(String id) {
        io.post(() -> {
            if (closed) return;
            try {
                CameraManager cameras = (CameraManager) activity.getSystemService(Context.CAMERA_SERVICE);
                CameraCharacteristics c = cameras.getCameraCharacteristics(id);
                front = Integer.valueOf(CameraCharacteristics.LENS_FACING_FRONT).equals(c.get(CameraCharacteristics.LENS_FACING));
                Integer orientation = c.get(CameraCharacteristics.SENSOR_ORIENTATION);
                sensorAngle = orientation == null ? 0 : orientation;
                StreamConfigurationMap streams = c.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
                Size size = chooseSize(streams == null ? null : streams.getOutputSizes(ImageFormat.YUV_420_888));
                BaseOptions base = BaseOptions.builder().setModelAssetPath("hand_landmarker.task").build();
                detector = HandLandmarker.createFromOptions(activity, HandLandmarker.HandLandmarkerOptions.builder()
                        .setBaseOptions(base).setRunningMode(RunningMode.VIDEO).setNumHands(2).build());
                if (closed) return;
                reader = ImageReader.newInstance(size.getWidth(), size.getHeight(), ImageFormat.YUV_420_888, 3);
                reader.setOnImageAvailableListener(this::process, io);
                if (activity.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED)
                    throw new SecurityException();
                awaitingOpen = true;
                try {
                    cameras.openCamera(id, cameraState, io);
                } catch (Exception e) {
                    awaitingOpen = false;
                    throw e;
                }
            } catch (SecurityException e) {
                fail("请在系统应用权限中允许使用相机");
            } catch (CameraAccessException | IllegalArgumentException e) {
                fail("摄像头暂不可用，请关闭其他相机应用后重试");
            } catch (RuntimeException | LinkageError e) {
                fail("手部识别模型未能启动，请检查安装包或重新开启镜头");
            }
        });
    }

    private static Size chooseSize(Size[] sizes) {
        if (sizes == null || sizes.length == 0) throw new IllegalArgumentException("缺少 YUV 数据流");
        Size best = sizes[0];
        double bestScore = Double.POSITIVE_INFINITY;
        for (Size s : sizes) {
            double area = (double) s.getWidth() * s.getHeight();
            double score = Math.abs(Math.log(area / (640 * 480.)))
                    + .25 * Math.abs((double) s.getWidth() / s.getHeight() - 4./3);
            if (score < bestScore) { bestScore = score; best = s; }
        }
        return best;
    }

    private final CameraDevice.StateCallback cameraState = new CameraDevice.StateCallback() {
        @Override public void onOpened(CameraDevice opened) {
            awaitingOpen = false;
            if (closed) { opened.close(); release(); return; }
            device = opened;
            try {
                opened.createCaptureSession(Collections.singletonList(reader.getSurface()), new CameraCaptureSession.StateCallback() {
                    @Override public void onConfigured(CameraCaptureSession session) {
                        if (closed) { session.close(); return; }
                        capture = session;
                        try {
                            CaptureRequest.Builder request = opened.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                            request.addTarget(reader.getSurface());
                            session.setRepeatingRequest(request.build(), null, io);
                        } catch (CameraAccessException | IllegalStateException e) { fail("摄像头采集已中断"); }
                    }
                    @Override public void onConfigureFailed(CameraCaptureSession session) {
                        session.close(); fail("此镜头无法提供预览，请选择其他镜头");
                    }
                }, io);
            } catch (CameraAccessException | RuntimeException e) { fail("无法启动所选镜头"); }
        }
        @Override public void onDisconnected(CameraDevice d) { unavailable(d, "摄像头已断开"); }
        @Override public void onError(CameraDevice d, int error) { unavailable(d, "摄像头忙碌或不可用，请重新开启"); }
    };

    private void unavailable(CameraDevice d, String message) {
        awaitingOpen = false;
        d.close();
        if (closed) release(); else fail(message);
    }

    private void process(ImageReader source) {
        if (closed) return;
        try (Image image = source.acquireLatestImage()) {
            long now = SystemClock.elapsedRealtime();
            if (image == null || now - previousTime < 65 || pendingFrame.get()) return;
            previousTime = now;
            int rotation = activity.getWindowManager().getDefaultDisplay().getRotation() * 90;
            int degrees = (sensorAngle + (front ? rotation : -rotation) + 360) % 360;
            Bitmap upright = convert(image, degrees);
            // MediaPipe recycles its Bitmap when the MPImage closes. The view
            // owns a separate mutable frame with room for its landmark overlay.
            Bitmap preview = upright.copy(Bitmap.Config.ARGB_8888, true);
            VisionMapper.Reading reading = null;
            // Inference always sees the original hand. Only the front preview is mirrored.
            try (MPImage input = new BitmapImageBuilder(upright).build()) {
                HandLandmarkerResult result = detector.detectForVideo(input, now);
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
                        drawLandmarks(preview, result.landmarks().get(index));
                    } catch (IllegalArgumentException ignored) { /* Occlusion is a missing observation. */ }
                }
                if (reading == null) opposition = Double.NaN;
            }
            final VisionMapper.Reading sample = reading;
            pendingFrame.set(true);
            main.post(() -> {
                try { if (!closed) output.frame(preview, front, sample, now); }
                finally { pendingFrame.set(false); }
            });
        } catch (RuntimeException | LinkageError e) { if (!closed) fail("画面处理失败，请重新开启镜头"); }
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

    private void drawLandmarks(Bitmap frame, List<NormalizedLandmark> points) {
        Canvas canvas = new Canvas(frame);
        joint.setColor(Color.rgb(112, 239, 190));
        joint.setStrokeWidth(2.5f);
        float w = frame.getWidth(), h = frame.getHeight();
        for (int i = 1; i < 21; i++) {
            int parent = i % 4 == 1 ? 0 : i - 1;
            NormalizedLandmark a = points.get(parent), b = points.get(i);
            canvas.drawLine(a.x()*w, a.y()*h, b.x()*w, b.y()*h, joint);
            canvas.drawCircle(b.x()*w, b.y()*h, 2.8f, joint);
        }
    }

    private Bitmap convert(Image image, int degrees) {
        int w = image.getWidth(), h = image.getHeight();
        Image.Plane[] p = image.getPlanes();
        for (int i = 0; i < 3; i++) {
            ByteBuffer buf = p[i].getBuffer();
            int bytes = buf.remaining();
            if (planes[i] == null || planes[i].length < bytes) planes[i] = new byte[bytes];
            buf.get(planes[i], 0, bytes);
        }
        if (pixels == null) {
            pixels = new int[w*h];
            rgb = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        }
        int ys = p[0].getRowStride(), us = p[1].getRowStride(), vs = p[2].getRowStride();
        int yp = p[0].getPixelStride(), up = p[1].getPixelStride(), vp = p[2].getPixelStride();
        for (int row = 0; row < h; row++) {
            int y0 = row*ys, u0 = (row/2)*us, v0 = (row/2)*vs;
            for (int x = 0; x < w; x++) {
                int y = Math.max(0, (planes[0][y0+x*yp] & 255)-16)*298;
                int u = (planes[1][u0+(x/2)*up] & 255)-128, v = (planes[2][v0+(x/2)*vp] & 255)-128;
                pixels[row*w+x] = Color.rgb(clamp((y+409*v+128)>>8), clamp((y-100*u-208*v+128)>>8),
                        clamp((y+516*u+128)>>8));
            }
        }
        rgb.setPixels(pixels, 0, w, 0, 0, w, h);
        boolean sideways = degrees == 90 || degrees == 270;
        Bitmap out = Bitmap.createBitmap(sideways ? h : w, sideways ? w : h, Bitmap.Config.ARGB_8888);
        Matrix transform = new Matrix();
        transform.setRotate(degrees, w/2f, h/2f);
        transform.postTranslate((out.getWidth()-w)/2f, (out.getHeight()-h)/2f);
        new Canvas(out).drawBitmap(rgb, transform, null);
        return out;
    }

    private static int clamp(int n) { return Math.max(0, Math.min(n, 255)); }

    private void fail(String message) {
        if (closed) return;
        closed = true;
        release();
        main.post(() -> output.error(message));
    }

    void stop() {
        if (closed) return;
        closed = true;
        io.post(this::release);
    }

    private void release() {
        if (capture != null) { capture.close(); capture = null; }
        if (device != null) { device.close(); device = null; }
        if (reader != null) { reader.close(); reader = null; }
        if (detector != null) { detector.close(); detector = null; }
        if (!awaitingOpen) thread.quitSafely();
    }
}
