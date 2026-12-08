package com.revo2.handstudio;

import com.google.mediapipe.tasks.components.containers.Category;
import com.google.mediapipe.tasks.components.containers.NormalizedLandmark;
import java.util.List;

/** Acquire a confident right hand; bridge brief confidence dips only on the same nearby palm. */
final class RightHandTracker {
    private static final int[] PALM = {0, 5, 9, 13, 17};
    private float x, y, span;
    private long lastConfident = -1, lastSeen = -1;

    int select(List<List<Category>> handedness, List<List<NormalizedLandmark>> hands, long time) {
        int selected = -1;
        float nextX = 0, nextY = 0, nextSpan = 0, nextScore = 0;
        boolean tracking = lastSeen >= 0 && time - lastSeen < VisionPanel.TRACK_TIMEOUT_MS;
        for (int i = 0; i < Math.min(handedness.size(), hands.size()); i++) {
            List<Category> labels = handedness.get(i);
            List<NormalizedLandmark> points = hands.get(i);
            if (labels.isEmpty() || points.size() != 21) continue;
            Category label = labels.get(0);
            float score = label.score();
            if (!"Right".equals(label.categoryName()) || !(score >= .55f)) continue;
            boolean valid = true;
            for (NormalizedLandmark p : points)
                valid &= p.x() >= -.08f && p.x() <= 1.08f && p.y() >= -.08f && p.y() <= 1.08f;
            if (!valid) continue;
            float cx = 0, cy = 0;
            for (int k : PALM) { cx += points.get(k).x(); cy += points.get(k).y(); }
            cx /= PALM.length;
            cy /= PALM.length;
            float size = Math.max(distance(points.get(5),points.get(17)),distance(points.get(0),points.get(9)));
            if (size < .025f) continue;
            if (tracking) {
                double radius = Math.max(.045, span*.65) + Math.min(.16, (time-lastSeen)*.0006);
                if (Math.hypot(cx-x,cy-y) > radius || size < .45*span || size > 2.2*span) continue;
            }
            if (score < .75f && (!tracking || time-lastConfident >= VisionPanel.TRACK_TIMEOUT_MS)) continue;
            if (selected >= 0) return -1;
            selected = i;
            nextX = cx; nextY = cy; nextSpan = size; nextScore = score;
        }
        if (selected >= 0) {
            x = nextX; y = nextY; span = nextSpan; lastSeen = time;
            if (nextScore >= .75f) lastConfident = time;
        }
        return selected;
    }

    private static float distance(NormalizedLandmark a, NormalizedLandmark b) {
        return (float)Math.hypot(a.x()-b.x(),a.y()-b.y());
    }
}
