package com.revo2.handstudio;

import android.graphics.Matrix;
import android.graphics.RectF;

/** The shared CameraX viewport expressed in pixels of the upright detector bitmap. */
final class PreviewGeometry {
    private final RectF crop;
    private final boolean mirror;

    PreviewGeometry(RectF viewport, int width, int height, int rotation, boolean mirror) {
        this.crop = new RectF(viewport);
        this.mirror = mirror;
        // CameraX normally rotates both the pixels and crop before analysis. Only
        // apply the residual rotation used by Bitmap.createBitmap, including its
        // translation of the rotated bitmap's top-left corner back to (0, 0).
        if (rotation != 0) {
            Matrix rotate = new Matrix();
            rotate.setRotate(rotation);
            RectF bounds = new RectF(0, 0, width, height);
            rotate.mapRect(bounds);
            rotate.mapRect(crop);
            crop.offset(-bounds.left, -bounds.top);
        }
    }

    // PreviewView uses FIT_CENTER. Both streams share a ViewPort, but the Preview
    // surface can still be in sensor orientation while this crop is already upright.
    boolean mapToPreview(float[] points, int width, int height) {
        if (width <= 0 || height <= 0 || crop.isEmpty()) return false;
        Matrix fit = new Matrix();
        fit.setRectToRect(crop, new RectF(0, 0, width, height), Matrix.ScaleToFit.CENTER);
        if (mirror) fit.postScale(-1, 1, width * .5f, height * .5f);
        fit.mapPoints(points);
        return true;
    }
}
