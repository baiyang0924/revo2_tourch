package com.revo2.handstudio;

import org.junit.Test;
import static org.junit.Assert.*;
import java.util.Arrays;

public class VisionMapperTest {
    private static double[][] hand(double thumb, double flex, double finger) {
        double[][] p = new double[21][3];
        for (int digit = 0; digit < 4; digit++) {
            int start = 5 + 4*digit;
            p[start] = new double[]{.03 - .02*digit, .08, 0};
            for (int j = 0; j < 3; j++) {
                double angle = Math.toRadians(finger * new double[]{1, 2, 2.5}[j]);
                double length = new double[]{.035,.025,.020}[j];
                double[] a = p[start+j];
                p[start+j+1] = new double[]{a[0], a[1]+length*Math.cos(angle), a[2]+length*Math.sin(angle)};
            }
        }
        p[1] = new double[]{.025,.025,0};
        for (int j = 0; j < 3; j++) {
            double angle = Math.toRadians(j * flex);
            double length = new double[]{.028,.025,.020}[j];
            double[] a = p[j+1];
            p[j+2] = new double[]{a[0]+length*Math.cos(angle)*Math.cos(Math.toRadians(thumb)),
                a[1]+length*Math.cos(angle)*Math.sin(Math.toRadians(thumb)), a[2]+length*Math.sin(angle)};
        }
        return p;
    }

    @Test public void lateralThumbAndFlexionRemainIndependentAcrossLensOrientations() {
        double[][] points = hand(95,30,40);
        double[] angles = VisionMapper.measure(points, Double.NaN).angles;
        assertEquals(95, angles[0], .001);
        assertEquals(30, angles[1], .001);
        for (int i = 2; i < 6; i++) assertEquals(36, angles[i], .001);
        for (double[] p : points) {
            double x = p[0], y = p[1], z = p[2];
            p[0] = z+.4; p[1] = x-.6; p[2] = -y+.2;
        }
        assertArrayEquals(angles, VisionMapper.measure(points, Double.NaN).angles, .001);
    }

    @Test public void occludedThumbHoldsOnlyItsOwnAxis() {
        double[][] p = hand(50,30,40);
        p[2] = new double[]{p[1][0],p[1][1],p[1][2]+.028};
        assertThrows(IllegalArgumentException.class, () -> VisionMapper.measure(p, Double.NaN));
        VisionMapper.Reading reading = VisionMapper.measure(p, 87);
        assertEquals(87, reading.angles[0], 0);
        assertFalse(reading.canCalibrate);
        assertTrue(reading.angles[3] > 0);
    }

    @Test public void capturesThreeAnchorsAndRateLimitsAcrossLostFrames() {
        VisionMapper m = new VisionMapper();
        double[] open = {175,3,3,3,3,3}, closed = {175,73,83,83,83,83}, thumb = {-145,3,3,3,3,3};
        m.calibrate(0, open);
        assertThrows(IllegalArgumentException.class, () -> m.calibrate(1, open));
        m.calibrate(1, closed);
        m.calibrate(2, thumb);
        assertTrue(m.calibrated());
        assertArrayEquals(new float[6], m.map(open, 500), .001f);
        float[] limited = m.map(closed, 5000);
        for (int i = 1; i < 6; i++) assertEquals(22, limited[i], .001f);
        m.reset();
        assertArrayEquals(new float[]{100,0,0,0,0,0}, m.map(thumb,7000), .001f);
        double[] circular = VisionMapper.median(Arrays.asList(
                new double[]{179,0,0,0,0,0}, new double[]{-179,0,0,0,0,0}));
        assertEquals(180, Math.abs(circular[0]), .001);
    }

    @Test public void dampsStationaryJitterAndOneBadFingerWithoutSlowingOtherFingers() {
        VisionMapper m = new VisionMapper();
        double[] raw = {35,5,47.5,47.5,47.5,47.5};
        m.map(raw, 0);
        for (int i = 1; i <= 30; i++) {
            raw[2] = 47.5 + (i % 2 == 0 ? -1.7 : 1.7);
            assertEquals(50, m.map(raw, 33 * i)[2], .6);
        }
        raw[2] = 90; // sudden isolated jump from 50% to 100%
        raw[3] = 60; // deliberate 15% motion of another finger
        float[] first = m.map(raw, 1023);
        assertTrue(first[2] < 53);
        assertTrue(first[3] > 56);
        // Sustained input gets the full speed budget on subsequent samples.
        assertEquals(33 * VisionMapper.MAX_PER_MS, m.map(raw, 1056)[2] - first[2], .001);
    }

    @Test public void slowCaptureDoesNotFeedASecondSlewLimiterIntoMotion() {
        VisionMapper m = new VisionMapper();
        m.startAt(new float[6], 0);
        double[] closed = {35,5,90,90,90,90};
        assertEquals(22, m.map(closed, 200)[2], .001);
        assertTrue(m.followTarget()[2] > 95);
        m.map(closed, 400);
        assertTrue(m.followTarget()[2] > 99);
        m.map(new double[]{35,5,5,5,5,5}, 600);
        assertTrue(m.followTarget()[2] < 5);
    }
}
