package com.revo2.handstudio;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Looper;
import android.os.SystemClock;
import org.robolectric.util.ReflectionHelpers;
import java.time.Duration;
import static org.mockito.Mockito.*;
import android.content.Context;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ListView;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.mockito.ArgumentCaptor;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowAlertDialog;
import org.robolectric.shadows.ShadowCameraCharacteristics;
import static org.robolectric.Shadows.shadowOf;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class VisionPanelTest {
    private void lens(Activity app, String id, int side) {
        CameraManager cameras = (CameraManager) app.getSystemService(Context.CAMERA_SERVICE);
        CameraCharacteristics c = ShadowCameraCharacteristics.newCameraCharacteristics();
        shadowOf(c).set(CameraCharacteristics.LENS_FACING, side);
        shadowOf(cameras).addCamera(id, c);
    }

    private Button button(View v, String text) {
        if (v instanceof Button && text.contentEquals(((Button) v).getText())) return (Button)v;
        if (v instanceof ViewGroup) {
            ViewGroup group = (ViewGroup)v;
            for (int i = 0; i < group.getChildCount(); i++) {
                Button match = button(group.getChildAt(i), text);
                if (match != null) return match;
            }
        }
        return null;
    }

    private static final double[] OPEN = {35,5,5,5,5,5}, FIST = {40,78,86,86,86,86}, THUMB = {101,5,5,5,5,5};

    private VisionPanel openPanel(Activity a, VisionPanel.Listener listener) {
        VisionPanel panel = new VisionPanel(a,listener);
        a.setContentView(panel);
        ReflectionHelpers.setField(panel, "camera", mock(TeachingCamera.class));
        ReflectionHelpers.callInstanceMethod(panel, "setControlState");
        return panel;
    }

    private void samples(VisionPanel panel, double[] angles) {
        for(int i=0;i<6;i++) {
            shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(20));
            panel.onReading(new VisionMapper.Reading(angles,true), SystemClock.elapsedRealtime(),true);
        }
    }

    @Test public void interpolatesBetweenCapturesWithoutRecordingSyntheticFramesAndDropsPendingMotion() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        when(listener.followBaseline()).thenReturn(new double[6]);
        VisionPanel panel = openPanel(a, listener);
        samples(panel, OPEN);
        clearInvocations(listener);
        button(panel,"开始跟随").performClick();
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(100));
        double[] small = {35,5,22,5,5,5};
        panel.onReading(new VisionMapper.Reading(small,true), SystemClock.elapsedRealtime(),true);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(80));
        ArgumentCaptor<float[]> output = ArgumentCaptor.forClass(float[].class);
        verify(listener, times(5)).onFollowStep(output.capture());
        verify(listener, times(1)).onPose(any(float[].class),eq(true));
        float previous = -1;
        for (float[] pose : output.getAllValues()) {
            assertTrue(pose[2] > previous && pose[2] - previous <= 4.401);
            previous = pose[2];
        }
        clearInvocations(listener);
        panel.onReading(null, SystemClock.elapsedRealtime(), false);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(100));
        verify(listener, never()).onFollowStep(any());
        panel.onReading(new VisionMapper.Reading(FIST,true), SystemClock.elapsedRealtime(),true);
        verify(listener).onFollowStep(any()); // after idle, a fresh result can start immediately
        clearInvocations(listener);
        button(panel,"停止跟随").performClick();
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(500));
        verify(listener, never()).onFollowStep(any());
        verify(listener).onHold();
        panel.stop();
    }

    @Test public void openThumbCorrectionReachesBothRecordingAndFollowOutput() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        when(listener.followBaseline()).thenReturn(new double[6]);
        VisionPanel panel = openPanel(a, listener);
        button(panel, "开始跟随").performClick();
        VisionMapper.Reading reading = VisionMapper.measure(VisionMapperTest.hand(65,0,50), Double.NaN);
        assertTrue(reading.angles[0] > 60); // The base angle alone would cause false opposition.
        for (int i = 0; i < 8; i++) {
            shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(33));
            panel.onReading(reading, SystemClock.elapsedRealtime(), true);
        }
        ArgumentCaptor<float[]> poses = ArgumentCaptor.forClass(float[].class);
        ArgumentCaptor<float[]> steps = ArgumentCaptor.forClass(float[].class);
        verify(listener, atLeastOnce()).onPose(poses.capture(), eq(true));
        verify(listener, atLeastOnce()).onFollowStep(steps.capture());
        assertTrue(poses.getValue()[2] > 10);
        assertTrue(steps.getValue()[2] > 10);
        for (float[] pose : poses.getAllValues()) assertEquals(0, pose[0], 0);
        for (float[] step : steps.getAllValues()) assertEquals(0, step[0], 0);
        panel.stop();
    }

    @Test public void briefLossHoldsOnceAndTwoFreshFramesResumeWithoutAnotherTap() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        assertTrue(button(panel,"开始跟随").isEnabled());
        samples(panel,OPEN);
        button(panel,"开始跟随").performClick();
        samples(panel,FIST);
        verify(listener,atLeastOnce()).onPose(any(float[].class),eq(true));
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(VisionPanel.TRACK_TIMEOUT_MS+10));
        verify(listener).onHold();
        assertNotNull(button(panel,"停止跟随"));
        assertTrue(status(panel).contains("已保持"));
        clearInvocations(listener);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(170));
        long now = SystemClock.elapsedRealtime();
        panel.onReading(new VisionMapper.Reading(FIST,true),now-400,true);
        panel.onReading(new VisionMapper.Reading(OPEN,true),now,true);
        verify(listener,never()).onPose(any(float[].class),eq(true));
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(30));
        panel.onReading(new VisionMapper.Reading(OPEN,true),SystemClock.elapsedRealtime(),true);
        verify(listener).onPose(any(float[].class),eq(true));
        verify(listener,never()).onHold();
        assertTrue(status(panel).contains("正在跟随"));
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(800));
        samples(panel,FIST);
        verify(listener).onHold();
        assertTrue(status(panel).contains("正在跟随"));
        panel.stop();
    }

    @Test public void regularFreshButDelayedInferenceDoesNotRepeatedlyTriggerAHold() {
        checkCadence(240,200);
    }

    @Test public void freshFramesAtTwoPerSecondKeepFollowingUntilTheStreamActuallyStops() {
        checkCadence(500,90);
    }

    private void checkCadence(long interval,long latency) {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        button(panel,"开始跟随").performClick();
        for (int frame=0; frame<12; frame++) {
            shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(interval));
            panel.onReading(new VisionMapper.Reading(FIST,true),SystemClock.elapsedRealtime()-latency,true);
        }
        verify(listener,times(11)).onPose(any(float[].class),eq(true));
        verify(listener,never()).onHold();
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(660));
        verify(listener).onHold();
        assertNotNull(button(panel,"停止跟随"));
        panel.stop();
    }

    @Test public void savedCalibrationSurvivesReopeningAndMissingTrackingHasItsOwnMessage() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        samples(panel,OPEN);button(panel,"采集张开姿态").performClick();
        samples(panel,FIST);button(panel,"采集握拳姿态").performClick();
        samples(panel,THUMB);button(panel,"采集拇指横收").performClick();
        assertNotNull(button(panel,"重新校准"));
        panel.stop();
        panel = openPanel(a,listener);
        assertNotNull(button(panel,"重新校准"));
        button(panel,"开始跟随").performClick();
        assertNotNull(button(panel,"取消等待"));
        samples(panel,OPEN);
        assertNotNull(button(panel,"停止跟随"));
        panel.stop();
    }

    private String status(VisionPanel panel) {
        android.widget.TextView label = ReflectionHelpers.getField(panel, "status");
        return label.getText().toString();
    }

    @Test public void readySurvivesAnIsolatedMissAndStartsOnTheNextFreshPose() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        samples(panel, OPEN);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(35));
        panel.onReading(null, SystemClock.elapsedRealtime(),false);
        assertTrue(status(panel).contains("已识别右手"));
        button(panel,"开始跟随").performClick();
        assertNotNull(button(panel,"取消等待"));
        verify(listener,never()).onPose(any(float[].class),eq(true));
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(35));
        panel.onReading(new VisionMapper.Reading(FIST,true),SystemClock.elapsedRealtime(),true);
        verify(listener,times(1)).onPose(any(float[].class),eq(true));
        panel.stop();
    }

    @Test public void silenceExpiresThePreviewAndOneTapWaitsForFreshTracking() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        samples(panel, OPEN);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(VisionPanel.TRACK_TIMEOUT_MS+1));
        assertFalse(status(panel).contains("已识别右手"));
        button(panel,"开始跟随").performClick();
        assertNotNull(button(panel,"取消等待"));
        verify(listener,never()).onPose(any(float[].class),eq(true));
        samples(panel,OPEN);
        assertNotNull(button(panel,"停止跟随"));
        verify(listener,atLeastOnce()).onPose(any(float[].class),eq(true));
        panel.stop();
    }

    @Test public void waitingCanBeCancelledAndCannotStartAfterItsDeadlineOrDisarm() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        button(panel,"开始跟随").performClick();
        button(panel,"取消等待").performClick();
        samples(panel, OPEN);
        button(panel,"开始跟随").performClick();
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(VisionPanel.FOLLOW_WAIT_MS+1));
        assertNotNull(button(panel,"开始跟随"));
        samples(panel, OPEN);
        button(panel,"开始跟随").performClick();
        when(listener.canFollow()).thenReturn(false);
        samples(panel, FIST);
        assertNotNull(button(panel,"开始跟随"));
        verify(listener,never()).onPose(any(float[].class),eq(true));
        verify(listener,never()).onHold();
        panel.stop();
    }

    @Test public void aPressNeedsANewCaptureAndAProlongedLossRequiresAnotherPress() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        samples(panel, OPEN);
        long last = SystemClock.elapsedRealtime();
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(320));
        button(panel,"开始跟随").performClick();
        panel.onReading(new VisionMapper.Reading(FIST,true),last+10,true);
        verify(listener,never()).onPose(any(float[].class),eq(true));
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(80));
        assertFalse(status(panel).contains("已识别右手"));
        samples(panel, FIST);
        assertNotNull(button(panel,"停止跟随"));
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(3001));
        assertTrue(status(panel).contains("已停止"));
        verify(listener).onHold();
        clearInvocations(listener);
        samples(panel, OPEN);
        assertNotNull(button(panel,"开始跟随"));
        verify(listener,never()).onPose(any(float[].class),eq(true));
        panel.stop();
    }

    @Test public void aManualStopDuringRecoveryCannotRearmFromCameraFrames() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        button(panel,"开始跟随").performClick();
        samples(panel,FIST);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(500));
        button(panel,"停止跟随").performClick();
        clearInvocations(listener);
        samples(panel,OPEN);
        assertNotNull(button(panel,"开始跟随"));
        verify(listener,never()).onPose(any(float[].class),eq(true));
        panel.stop();
    }

    @Test public void theOutlineBridgesDroppedFramesAndExpiresIndependentlyOfMotorCommands() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        VisionPanel.Listener listener = mock(VisionPanel.Listener.class);
        when(listener.canFollow()).thenReturn(true);
        VisionPanel panel = openPanel(a,listener);
        samples(panel,OPEN);
        button(panel,"开始跟随").performClick();
        samples(panel,FIST);
        long now = SystemClock.elapsedRealtime();
        float[] points = new float[42];
        Object overlay = ReflectionHelpers.getField(panel, "overlay");
        panel.updateOverlay(points,now);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(80));
        panel.updateOverlay(null,now+80);
        panel.onReading(null,now+80,false);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(VisionPanel.TRACK_TIMEOUT_MS));
        assertSame(points,ReflectionHelpers.getField(overlay,"points"));
        verify(listener).onHold();
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(VisionPanel.OUTLINE_HOLD_MS));
        assertNull(ReflectionHelpers.getField(overlay,"points"));
        panel.updateOverlay(points,SystemClock.elapsedRealtime());
        panel.stop();
        assertNull(ReflectionHelpers.getField(overlay,"points"));
    }

    @Test public void pickerContainsOnlyAvailableLensesAndSelectionDoesNotStartCapture() {
        Activity a = Robolectric.buildActivity(Activity.class).setup().get();
        lens(a, "rear", CameraCharacteristics.LENS_FACING_BACK);
        VisionPanel.Listener idle = new VisionPanel.Listener() {
            public void onPose(float[] pose, boolean follow) { fail("No input while camera is closed"); }
            public boolean canFollow() { return false; }
            public void onHold() { fail("No active output before following"); }
        };
        VisionPanel panel = new VisionPanel(a, idle);
        a.setContentView(panel);
        button(panel,"后置摄像头").performClick();
        AlertDialog dialog = ShadowAlertDialog.getLatestAlertDialog();
        assertEquals(1, dialog.getListView().getAdapter().getCount());
        dialog.dismiss();
        lens(a, "front", CameraCharacteristics.LENS_FACING_FRONT);
        button(panel,"后置摄像头").performClick();
        dialog = ShadowAlertDialog.getLatestAlertDialog();
        ListView list = dialog.getListView();
        assertEquals(2, list.getAdapter().getCount());
        int front = "前置摄像头".contentEquals((String)list.getAdapter().getItem(0)) ? 0 : 1;
        list.performItemClick(null, front, front);
        assertNotNull(button(panel, "前置摄像头"));
        assertNotNull(button(panel, "开启摄像头"));
        panel.stop();
        VisionPanel reopened = new VisionPanel(a, idle);
        assertNotNull(button(reopened, "前置摄像头"));
    }
}
