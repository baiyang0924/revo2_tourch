package com.revo2.handstudio;

import org.junit.Test;
import static org.junit.Assert.*;

public class VisionMotionTest {
    private static final float[] CLOSED = {100,100,100,100,100,100};

    @Test public void slowFramesProduceEvenBoundedCommandsAndNoExtrapolation() {
        VisionMotion motion = new VisionMotion();
        motion.start(new double[6]);
        assertTrue(motion.offer(CLOSED, 100, 1000, 1030));
        for (int tick = 1; tick <= 5; tick++)
            assertEquals(tick * 4.4, motion.step(1030 + 20 * tick)[2], .001);
        assertFalse(motion.pending());
        assertNull(motion.step(1150));
        assertTrue(motion.offer(CLOSED, 500, 1500, 1530));
        for (int tick = 1; tick <= 10; tick++)
            assertEquals(22 + tick * 2.2, motion.step(1530 + 20 * tick)[2], .001);
        assertNull(motion.step(1750));
    }

    @Test public void reversalStartsFromLastOutputAndAnInvalidReplacementCancelsPendingSteps() {
        VisionMotion motion = new VisionMotion();
        assertFalse(motion.offer(CLOSED, 100, 0, 0));
        assertNull(motion.start(new double[]{0,Double.NaN,0,0,0,0}));
        assertFalse(motion.offer(CLOSED, 100, 0, 0));
        motion.start(new double[6]);
        motion.offer(CLOSED, 100, 0, 0);
        assertEquals(4.4, motion.step(20)[2], .001);
        motion.offer(new float[6], 40, 40, 40);
        assertEquals(2.2, motion.step(60)[2], .001);
        assertFalse(motion.offer(new float[]{1,2,3,4,5,101}, 20, 65, 65));
        assertNull(motion.step(80));
    }

    @Test public void stalledThreadCannotCatchUpOrAdvanceOnExpiredCaptures() {
        VisionMotion motion = new VisionMotion();
        motion.start(new double[6]);
        motion.offer(CLOSED, 100, 0, 0);
        assertEquals(4.4, motion.step(80)[2], .001);
        assertNull(motion.step(120));
        assertTrue(motion.offer(CLOSED, 100, 150, 450));
        assertNotNull(motion.step(470));
        assertNull(motion.step(500));
        assertFalse(motion.offer(CLOSED, 100, 550, 900));
    }
}
