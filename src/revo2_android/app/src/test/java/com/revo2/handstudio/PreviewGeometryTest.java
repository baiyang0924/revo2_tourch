package com.revo2.handstudio;

import android.graphics.Matrix;
import android.graphics.Rect;
import android.graphics.RectF;
import android.util.Size;
import androidx.camera.core.SurfaceRequest;
import androidx.camera.view.PreviewView;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import org.robolectric.util.ReflectionHelpers;
import static org.robolectric.util.ReflectionHelpers.ClassParameter.from;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class PreviewGeometryTest {
    @Test public void nativeRotationAgreesWithCameraXPreviewForBothLensesAndAllOrientations() {
        // 960x720 preview, 480x360 analysis. CameraX has rotated the analysis
        // pixels and crop already, so ImageInfo reports zero residual rotation.
        RectF[] crops = {new RectF(20,40,420,240), new RectF(120,20,320,420),
                         new RectF(60,120,460,320), new RectF(40,60,240,460)};
        float[][] upright = {{80,100,320,170}, {260,80,190,320},
                             {400,260,160,190}, {100,400,170,160}};
        PreviewView view = new PreviewView(RuntimeEnvironment.getApplication());
        view.setImplementationMode(PreviewView.ImplementationMode.COMPATIBLE);
        view.setScaleType(PreviewView.ScaleType.FIT_CENTER);
        view.layout(0, 0, 432, 228);
        for (boolean front : new boolean[]{false, true}) {
            for (int i = 0; i < 4; i++) {
                SurfaceRequest.TransformationInfo info = SurfaceRequest.TransformationInfo.of(
                        new Rect(40,80,840,480), 90*i, 0, true, new Matrix(), front);
                Object preview = ReflectionHelpers.getField(view, "mPreviewTransform");
                ReflectionHelpers.callInstanceMethod(preview, "setTransformationInfo",
                        from(SurfaceRequest.TransformationInfo.class, info),
                        from(Size.class, new Size(960,720)), from(boolean.class, front));
                float[] expected = {160,200, 640,340};
                view.getSensorToViewTransform().mapPoints(expected);
                float[] actual = upright[i].clone();
                boolean portrait = i % 2 == 1;
                PreviewGeometry g = new PreviewGeometry(crops[i], portrait ? 360 : 480,
                        portrait ? 480 : 360, 0, front);
                assertTrue(g.mapToPreview(actual, view.getWidth(), view.getHeight()));
                assertArrayEquals("rotation=" + 90*i + " front=" + front, expected, actual, .01f);
            }
        }
    }

    @Test public void alreadyUprightPortraitFitsWithSideBarsAndOnlyFrontMirrors() {
        for (boolean front : new boolean[]{false, true}) {
            PreviewGeometry g = new PreviewGeometry(new RectF(0, 0, 360, 480), 360, 480, 0, front);
            float[] points = {0,0, 90,120, 180,240, 360,480};
            assertTrue(g.mapToPreview(points, 640, 320));
            assertArrayEquals(front ? new float[]{440,0, 380,80, 320,160, 200,320}
                                    : new float[]{200,0, 260,80, 320,160, 440,320}, points, .001f);
        }
    }

    @Test public void landscapeUsesSharedOffCenterCropAndTopAndBottomBars() {
        PreviewGeometry g = new PreviewGeometry(new RectF(20, 40, 420, 240), 480, 360, 0, false);
        float[] points = {20,40, 120,190, 420,240};
        assertTrue(g.mapToPreview(points, 300, 400));
        assertArrayEquals(new float[]{0,125, 75,237.5f, 300,275}, points, .001f);
    }

    @Test public void manualRotationOfBitmapAlsoRotatesCropButNeverRotatesLandmarksTwice() {
        // Asymmetric crop in the sensor buffer. Pass the detector's already-upright
        // top-left and bottom-right points for each rotation.
        RectF crop = new RectF(20, 40, 420, 240);
        float[][] corners = {{20,40,420,240}, {120,20,320,420},
                             {60,120,460,320}, {40,60,240,460}};
        for (int i = 0; i < 4; i++) {
            PreviewGeometry g = new PreviewGeometry(crop, 480, 360, 90*i, true);
            assertTrue(g.mapToPreview(corners[i], 400, 400));
            assertArrayEquals(i % 2 == 0 ? new float[]{400,100, 0,300}
                                         : new float[]{300,0, 100,400}, corners[i], .001f);
        }
    }

    @Test public void ignoresUnavailablePreviewOrCropDuringRelayout() {
        float[] points = {17,42};
        assertFalse(new PreviewGeometry(new RectF(), 480, 360, 0, true).mapToPreview(points, 360, 240));
        assertFalse(new PreviewGeometry(new RectF(0,0,480,360), 480, 360, 0, true)
                .mapToPreview(points, 0, 240));
        assertArrayEquals(new float[]{17,42}, points, 0);
    }
}
