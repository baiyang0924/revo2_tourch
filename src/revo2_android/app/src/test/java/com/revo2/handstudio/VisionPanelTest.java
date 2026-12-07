package com.revo2.handstudio;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ListView;
import org.junit.Test;
import org.junit.runner.RunWith;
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
