package com.revo2.handstudio;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class BuiltinGesturesTest {
    @Test public void packagedDemosStayWithinTheirMotionEnvelope() throws Exception {
        GestureBook book = new GestureBook(RuntimeEnvironment.getApplication());
        double[] limits = {52, 72, 80, 80, 80, 80};
        Set<String> ids = new HashSet<>(), names = new HashSet<>();
        int poses = 0, sequences = 0;
        for (GestureBook.Gesture g : book.builtin) {
            assertFalse(g.custom);
            assertTrue(g.id, g.id.startsWith("builtin.") && ids.add(g.id));
            assertTrue(g.name, names.add(g.name));
            if (g.frames.size() == 1) poses++;
            else sequences++;
            double[] previous = null;
            for (GestureBook.Frame f : g.frames) {
                assertTrue(g.id, f.seconds >= .02);
                for (int axis = 0; axis < limits.length; axis++) {
                    assertTrue(g.id, f.pose[axis] <= limits[axis]);
                    if (previous != null) {
                        // Nominal rate between authored frames, before playback speed scaling.
                        double delta = Math.abs(f.pose[axis] - previous[axis]);
                        assertTrue(g.id, delta <= 200 * f.seconds + 1e-6);
                    }
                }
                previous = f.pose;
            }
        }
        assertTrue(poses >= 18);
        assertTrue(sequences >= 22);
    }

    @Test public void demosDifferEvenAfterIgnoringTimingAndRepeatedHolds() throws Exception {
        GestureBook book = new GestureBook(RuntimeEnvironment.getApplication());
        Set<List<List<Long>>> seen = new HashSet<>();
        for (GestureBook.Gesture g : book.builtin) {
            List<List<Long>> sequence = new ArrayList<>();
            for (GestureBook.Frame f : g.frames) {
                // Match the thumb and finger steps visible in HandDiagram.
                List<Long> pose = new ArrayList<>();
                for (int i = 0; i < 6; i++) pose.add(Math.round(f.pose[i] / (i < 2 ? 10 : 5)));
                if (sequence.isEmpty() || !pose.equals(sequence.get(sequence.size() - 1))) sequence.add(pose);
            }
            if (g.frames.size() > 1) assertTrue(g.id, sequence.size() > 1);
            assertTrue(g.id, seen.add(sequence));
        }
    }
}
