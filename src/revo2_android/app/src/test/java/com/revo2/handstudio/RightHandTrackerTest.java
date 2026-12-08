package com.revo2.handstudio;

import com.google.mediapipe.tasks.components.containers.Category;
import com.google.mediapipe.tasks.components.containers.NormalizedLandmark;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import org.junit.Test;
import static org.junit.Assert.*;

public class RightHandTrackerTest {
    private final RightHandTracker tracker = new RightHandTracker();
    private List<NormalizedLandmark> palm(float x) {
        List<NormalizedLandmark> result = new ArrayList<>();
        for (int i=0;i<21;i++) result.add(NormalizedLandmark.create(x+i*.01f,.4f,0));
        return result;
    }
    private List<Category> label(String side,float score) {
        return Collections.singletonList(Category.create(score,0,side,side));
    }
    private int select(String side,float score,float x,long time) {
        return tracker.select(Collections.singletonList(label(side,score)),Collections.singletonList(palm(x)),time);
    }
    @Test public void confidenceDipsOnlyBridgeAnExistingNearbyRightHand() {
        assertEquals(-1,select("Right",.63f,.2f,100));
        assertEquals(0,select("Right",.90f,.2f,120));
        assertEquals(0,select("Right",.63f,.21f,220));
        assertEquals(-1,select("Left",.98f,.22f,250));
        assertEquals(-1,select("Right",.68f,.71f,260));
        assertEquals(0,select("Right",.53f,.22f,700));
        assertEquals(0,select("Right",.62f,.23f,1000));
        assertEquals(-1,select("Left",.93f,.23f,1300));
        assertEquals(-1,select("Right",.68f,.22f,1810));
        assertEquals(0,select("Right",.91f,.22f,1840));
    }
    @Test public void ambiguousHandsCannotAcquireOrTakeOver() {
        List<List<Category>> labels = Arrays.asList(label("Right",.9f),label("Right",.92f));
        List<List<NormalizedLandmark>> hands = Arrays.asList(palm(.20f),palm(.22f));
        assertEquals(-1,tracker.select(labels,hands,100));
        assertEquals(0,select("Right",.9f,.20f,120));
        assertEquals(-1,tracker.select(labels,hands,150));
    }
}
