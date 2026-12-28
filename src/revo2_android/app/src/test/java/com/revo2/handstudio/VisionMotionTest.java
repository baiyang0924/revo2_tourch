package com.revo2.handstudio;

import org.junit.Test;
import static org.junit.Assert.*;

public class VisionMotionTest {
    private static final float[] CLOSED = {100,100,100,100,100,100};

    @Test public void slowFramesProduceEvenBoundedCommandsAndNoExtrapolation() {
        VisionMotion motion = new VisionMotion();
        motion.start(new double[6]);
        assertTrue(motion.offer(CLOSED, 200, 1000, 1030));
        for (int tick = 1; tick <= 5; tick++)
            assertEquals(tick * 4.4, motion.step(1030 + 20 * tick)[2], .001);
        assertFalse(motion.pending());
        assertNull(motion.step(1150));
        assertTrue(motion.offer(CLOSED, 500, 1500, 1530));
        for (int tick = 1; tick <= 5; tick++)
            assertEquals(22 + tick * 4.4, motion.step(1530 + 20 * tick)[2], .001);
        assertNull(motion.step(1650));
        assertNull(motion.step(1750));
    }

    @Test public void fiveFpsCanUseFullSpeedOnlyForCorroboratedMotion() {
        VisionMotion motion = new VisionMotion();
        motion.start(new double[6]);
        assertTrue(motion.offer(CLOSED, 200, 0, 40));
        for (int tick = 1; tick <= 5; tick++)
            assertEquals(tick * 4.4, motion.step(40 + 20 * tick)[2], .001);
        assertFalse(motion.pending());
        assertTrue(motion.offer(CLOSED, 200, 200, 240));
        for (int tick = 1; tick <= 10; tick++)
            assertEquals(22 + tick * 4.4, motion.step(240 + 20 * tick)[2], .001);
        assertFalse(motion.pending());
        motion.discard(); // one missed detection must revoke confirmation
        assertTrue(motion.offer(CLOSED, 200, 400, 440));
        for (int tick = 1; tick <= 5; tick++)
            assertEquals(66 + tick * 4.4, motion.step(440 + 20 * tick)[2], .001);
        assertFalse(motion.pending());
    }

    @Test public void aSlowFrameDoesNotStretchASmallMovementAcrossTheWholeInterval() {
        VisionMotion motion = new VisionMotion();
        motion.start(new double[6]);
        motion.offer(new float[]{0,0,7,90,0,0}, 200, 0, 0);
        assertEquals(3.5, motion.step(20)[2], .001);
        assertEquals(7, motion.step(40)[2], .001);
        assertEquals(7, motion.step(60)[2], .001);
        assertTrue(motion.pending()); // the other finger is still moving
    }

    @Test public void thirtyFpsCanFinishASmallCorrectionBeforeTheNextFrame() {
        VisionMotion motion = new VisionMotion();
        motion.start(new double[6]);
        assertTrue(motion.offer(new float[]{0,0,3,0,0,0}, 33, 0, 0));
        assertEquals(3, motion.step(20)[2], .001);
        assertFalse(motion.pending());
        assertTrue(motion.offer(new float[6], 40, 40, 40));
        assertEquals(1.5, motion.step(60)[2], .001);
        assertEquals(0, motion.step(80)[2], .001);
    }

    @Test public void aRestingNeighbourRetainsBothSmoothingTicksAtThirtyFps() {
        VisionMotion motion = new VisionMotion();
        motion.start(new double[6]);
        assertTrue(motion.offer(new float[]{0,0,3,.5f,0,0}, 33, 0, 0));
        assertArrayEquals(new float[]{0,0,3,.25f,0,0}, motion.step(20), .001f);
        assertArrayEquals(new float[]{0,0,3,.5f,0,0}, motion.step(40), .001f);
    }

    @Test public void aMidMoveReversalCannotContinueTowardsTheOldCameraGoal() {
        VisionMotion motion = new VisionMotion();
        VisionMapper mapper = new VisionMapper();
        mapper.startAt(motion.start(new double[6]), 0);
        double[] close = {35,5,90,90,90,90};
        mapper.map(close, 100);
        motion.offer(mapper.followTarget(), 100, 100, 100);
        motion.step(120);
        assertEquals(6.6, motion.step(140)[2], .001); // isolated outlier is attenuated
        mapper.map(close, 200);
        motion.offer(mapper.followTarget(), 100, 200, 200);
        float previous = motion.step(220)[2];
        assertTrue(previous > 6.6 && previous < 20);
        mapper.map(new double[]{35,5,5,5,5,5}, 300);
        motion.offer(mapper.followTarget(), 100, 300, 300);
        assertTrue(motion.step(320)[2] < previous);
    }

    @Test public void reversalStartsFromLastOutputAndAnInvalidReplacementCancelsPendingSteps() {
        VisionMotion motion = new VisionMotion();
        assertFalse(motion.offer(CLOSED, 100, 0, 0));
        assertNull(motion.start(new double[]{0,Double.NaN,0,0,0,0}));
        assertFalse(motion.offer(CLOSED, 100, 0, 0));
        motion.start(new double[6]);
        motion.offer(CLOSED, 200, 0, 0);
        assertEquals(4.4, motion.step(20)[2], .001);
        motion.offer(new float[6], 40, 40, 40);
        assertEquals(2.2, motion.step(60)[2], .001);
        assertFalse(motion.offer(new float[]{1,2,3,4,5,101}, 20, 65, 65));
        assertNull(motion.step(80));
    }

    @Test public void stalledThreadCannotCatchUpOrAdvanceOnExpiredCaptures() {
        VisionMotion motion = new VisionMotion();
        motion.start(new double[6]);
        motion.offer(CLOSED, 200, 0, 0);
        assertEquals(4.4, motion.step(80)[2], .001);
        assertNull(motion.step(120));
        assertTrue(motion.offer(CLOSED, 100, 150, 450));
        assertNotNull(motion.step(470));
        assertNull(motion.step(500));
        assertFalse(motion.offer(CLOSED, 100, 550, 900));
    }
}
