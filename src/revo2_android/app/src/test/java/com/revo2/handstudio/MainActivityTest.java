package com.revo2.handstudio;

import android.app.AlertDialog;
import android.os.Bundle;
import android.os.SystemClock;
import java.time.Duration;
import org.mockito.ArgumentCaptor;
import org.robolectric.util.ReflectionHelpers;
import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.EditText;
import android.widget.SeekBar;
import android.widget.TextView;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.Shadows;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowAlertDialog;

import static org.junit.Assert.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34, qualifiers = "zh-rCN-w360dp-h760dp")
public class MainActivityTest {
    private ActivityController<MainActivity> controller;
    private MainActivity app;
    private HandConnection connection;
    private View root;

    @Before public void start() {
        controller = Robolectric.buildActivity(MainActivity.class).setup();
        app = controller.get();
        root = app.getWindow().getDecorView();
        connection = mock(HandConnection.class);
        when(connection.state()).thenReturn(HandConnection.State.OFFLINE);
        app.connection = connection;
    }

    @After public void close() {
        controller.pause().stop().destroy();
    }

    private View find(View view, String label) {
        if (label.contentEquals(String.valueOf(view.getContentDescription()))) return view;
        if (view instanceof TextView && label.contentEquals(((TextView) view).getText())) return view;
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) view;
            for (int i = 0; i < group.getChildCount(); i++) {
                View child = find(group.getChildAt(i), label);
                if (child != null) return child;
            }
        }
        return null;
    }

    private View require(View container, String label) {
        View match = find(container, label);
        assertNotNull(label, match);
        return match;
    }

    private void setAxis(SeekBar slider, int value) {
        Bundle args = new Bundle();
        args.putFloat(AccessibilityNodeInfo.ACTION_ARGUMENT_PROGRESS_VALUE, value);
        assertTrue(slider.performAccessibilityAction(
                AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_PROGRESS.getId(), args));
    }

    private WorkbenchLayout resize(int width,int height){
        WorkbenchLayout layout=ReflectionHelpers.getField(app,"workspace");
        int w=app.style.dp(width),h=app.style.dp(height);
        layout.measure(View.MeasureSpec.makeMeasureSpec(w,View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(h,View.MeasureSpec.EXACTLY));
        layout.layout(0,0,w,h);
        return layout;
    }

    @Test public void tabletControlsReflowWithoutLosingDraftOrSendingMotorCommands(){
        WorkbenchLayout layout=resize(1280,800);
        assertTrue(layout.split);
        assertEquals(android.widget.LinearLayout.VERTICAL,layout.nav.getOrientation());
        assertTrue(layout.mainScroll.getRight()<=layout.sideScroll.getLeft());
        require(layout.primary,"手势预览").performClick();
        SeekBar index=(SeekBar)require(layout.secondary,"食指目标百分比");
        setAxis(index,61);
        resize(800,1200);
        assertTrue(layout.split);
        resize(640,940);
        assertTrue(layout.rail);
        assertFalse(layout.split);
        resize(412,850);
        assertFalse(layout.rail);
        assertSame(index,require(layout.mainScroll,"食指目标百分比"));
        resize(1280,800);
        assertEquals(61,index.getProgress());
        assertTrue(require(layout.primary,"手势预览").isSelected());
        verify(connection,never()).setAxis(anyInt(),anyDouble());
        verify(connection,never()).setPose(any());
    }

    @Test public void tabletGestureDetailAndLiveCameraSurviveWindowResizes(){
        WorkbenchLayout layout=resize(1280,800);
        require(root,"手势").performClick();
        GestureBook.Gesture first=app.book.builtin.stream().filter(g->g.frames.size()==1).findFirst().get();
        View tile=require(layout.primary,first.name);
        while(!tile.isClickable())tile=(View)tile.getParent();
        tile.performClick();
        assertTrue(tile.isSelected());
        assertTrue(require(layout.secondary,"预览完整手势").isShown());
        assertTrue(layout.mainScroll.isShown());
        resize(412,850);
        assertFalse(layout.mainScroll.isShown());
        assertTrue(require(layout.secondary,"预览完整手势").isShown());
        resize(1024,720);
        assertTrue(layout.mainScroll.isShown());
        require(root,"视觉").performClick();
        VisionPanel panel=ReflectionHelpers.getField(app,"vision");
        TeachingCamera camera=mock(TeachingCamera.class);
        ReflectionHelpers.setField(panel,"camera",camera);
        require(layout.secondary,"开始跟随");
        resize(412,850);
        resize(1120,720);
        assertSame(panel,ReflectionHelpers.getField(app,"vision"));
        verify(camera,never()).stop();
        require(root,"设备").performClick();
        verify(camera).stop();
        require(layout.secondary,"检查更新");
        require(layout.primary,"手动设置").performClick();
        EditText address=layout.primary.findViewById(require(layout.primary,"机器人地址").getLabelFor());
        address.setText("192.0.2.11");
        resize(420,850);
        assertEquals("192.0.2.11",address.getText().toString());
    }

    @Test public void tabletEditorShowsThePoseBesideItsControlsAndKeepsEditsWhenNarrowed(){
        resize(1280,800);
        require(root,"用当前姿态新建手势").performClick();
        AlertDialog dialog=ShadowAlertDialog.getLatestAlertDialog();
        View dialogRoot=dialog.getWindow().getDecorView();
        EditText name=(EditText)require(dialogRoot,"手势名称");
        android.widget.LinearLayout box=(android.widget.LinearLayout)name.getParent();
        android.widget.ScrollView inputs=(android.widget.ScrollView)box.getParent();
        android.widget.LinearLayout editor=(android.widget.LinearLayout)inputs.getParent();
        int height=View.MeasureSpec.makeMeasureSpec(app.style.dp(600),View.MeasureSpec.AT_MOST);
        editor.measure(View.MeasureSpec.makeMeasureSpec(app.style.dp(900),View.MeasureSpec.EXACTLY),height);
        assertEquals(android.widget.LinearLayout.HORIZONTAL,editor.getOrientation());
        assertTrue(editor.getChildAt(0).getMeasuredHeight()>=app.style.dp(200));
        name.setText("平板姿态");
        setAxis((SeekBar)require(editor,"中指目标百分比"),47);
        require(editor,"添加当前姿态").performClick();
        editor.measure(View.MeasureSpec.makeMeasureSpec(app.style.dp(400),View.MeasureSpec.EXACTLY),height);
        assertEquals(android.widget.LinearLayout.VERTICAL,editor.getOrientation());
        assertEquals("平板姿态",name.getText().toString());
        assertEquals(47,((SeekBar)require(editor,"中指目标百分比")).getProgress());
        dialog.dismiss();
    }

    @Test public void offlineHomeCanReachConnectionFormWithoutArming() {
        View connect = require(root, "连接机器人");
        assertTrue(connect.getMinimumHeight() >= app.style.dp(48));
        assertTrue(require(root, "实时控制").isSelected());
        assertEquals(View.GONE, require(root, "应用到灵巧手").getVisibility());
        assertTrue(connect.performClick());
        require(root, "设备连接");
        require(root, "连接并读取");
        assertTrue(require(root, "一键配置").isShown());
        assertFalse(require(root, "机器人地址").isShown());
        require(root, "手动设置").performClick();
        assertTrue(require(root, "机器人地址").isShown());
        require(root, "使用登录密钥");
        verify(connection, never()).arm();
    }

    @Test public void completedDownloadContinuesToInstallerAfterSourcePermission() throws Exception {
        // Robolectric creates a new filesDir per test while FileProvider caches the previous root.
        java.util.Map<?,?> roots=ReflectionHelpers.getStaticField(androidx.core.content.FileProvider.class,"sCache");
        roots.clear();
        ReflectionHelpers.setStaticField(AppUpdates.class,"instance",null);
        android.content.pm.PackageManager pm=app.getPackageManager();
        org.robolectric.shadows.ShadowPackageManager fake=Shadows.shadowOf(pm);
        int flags=android.content.pm.PackageManager.GET_PROVIDERS | android.content.pm.PackageManager.GET_META_DATA
                | android.content.pm.PackageManager.GET_ACTIVITIES | android.content.pm.PackageManager.GET_PERMISSIONS;
        android.content.pm.PackageInfo current=pm.getPackageInfo(app.getPackageName(),flags);
        current.signingInfo=new android.content.pm.SigningInfo();
        Shadows.shadowOf(current.signingInfo).setSignatures(new android.content.pm.Signature[]{
                new android.content.pm.Signature("0123")});
        fake.installPackage(current);
        java.io.File dir=new java.io.File(app.getFilesDir(),"updates");
        dir.mkdirs();
        java.io.File tmp=new java.io.File(dir,"fixture");
        java.nio.file.Files.write(tmp.toPath(),new byte[]{1,2,3});
        String digest=UpdateSource.digest(tmp);
        java.io.File part=new java.io.File(dir,digest+".part");
        java.nio.file.Files.move(tmp.toPath(),part.toPath());
        java.io.File apk=new java.io.File(dir,digest+".apk");
        android.content.pm.PackageInfo archive=new android.content.pm.PackageInfo();
        archive.packageName=app.getPackageName(); archive.versionName="2.0.0"; archive.versionCode=100;
        archive.signingInfo=current.signingInfo;
        fake.setPackageArchiveInfo(apk.getAbsolutePath(),archive);
        fake.setCanRequestPackageInstalls(false);
        String manifest=new org.json.JSONObject().put("package",archive.packageName)
                .put("version",archive.versionName).put("versionCode",100).put("size",3).put("sha256",digest).toString();
        app.getSharedPreferences("app_updates",0).edit().putString("release",manifest).commit();
        require(root,"连接机器人").performClick();
        require(root,"继续下载并更新").performClick();
        long deadline=System.nanoTime()+java.util.concurrent.TimeUnit.SECONDS.toNanos(5);
        AlertDialog prompt;
        do {
            Shadows.shadowOf(Looper.getMainLooper()).idle();
            prompt=ShadowAlertDialog.getLatestAlertDialog();
            if(prompt!=null && prompt.isShowing()) break;
            Thread.sleep(10);
        } while(System.nanoTime()<deadline);
        assertNotNull("Expected permission prompt after download and signature verification",prompt);
        assertTrue(apk.isFile());
        prompt.getButton(AlertDialog.BUTTON_POSITIVE).performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        org.robolectric.shadows.ShadowActivity.IntentForResult visit=Shadows.shadowOf(app).getNextStartedActivityForResult();
        assertNotNull("Settings activity was launched",visit);
        assertEquals(AppUpdates.INSTALL_PERMISSION,visit.requestCode);
        android.content.Intent settings=visit.intent;
        assertEquals(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,settings.getAction());
        fake.setCanRequestPackageInstalls(true);
        app.onActivityResult(AppUpdates.INSTALL_PERMISSION,android.app.Activity.RESULT_CANCELED,null);
        android.content.Intent installer=Shadows.shadowOf(app).getNextStartedActivity();
        assertNotNull(installer);
        assertEquals("content",installer.getData().getScheme());
        assertEquals("application/vnd.android.package-archive",installer.getType());
    }

    @Test public void importingAProfileFillsTheLoginAndWaitsForCredentials() throws Exception {
        require(root,"连接机器人").performClick();
        java.io.File file = new java.io.File(app.getCacheDir(),"sample.revo");
        String data = new org.json.JSONObject().put("type",RobotSetup.TYPE).put("host","192.0.2.8")
                .put("user","operator").put("port",2222).toString();
        java.nio.file.Files.write(file.toPath(),data.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        app.onActivityResult(DevicePanel.PICK_PROFILE,android.app.Activity.RESULT_OK,
                new android.content.Intent().setData(android.net.Uri.fromFile(file)));
        assertTrue(require(root,"operator @ 192.0.2.8").isShown());
        assertFalse(require(root,"机器人地址").isShown());
        require(root,"连接并读取").performClick();
        verify(connection,never()).connect(anyString(),anyInt(),anyString(),anyString(),nullable(byte[].class));
        EditText password = root.findViewById(require(root,"登录密码").getLabelFor());
        assertNotNull(password.getError());
        password.setText("test-only");
        require(root,"连接并读取").performClick();
        verify(connection).connect("192.0.2.8",2222,"operator","test-only",null);
        assertEquals(0,password.length());
        verify(connection,never()).arm();
    }

    @Test public void offlineResetOnlyUpdatesThePreviewAndNeverArms() {
        SeekBar index=(SeekBar)require(root,"食指目标百分比");
        setAxis(index,65);
        require(root,"复位灵巧手").performClick();
        assertEquals(0,index.getProgress());
        verify(connection,never()).arm();
        verify(connection,never()).setPose(any());
    }

    @Test public void physicalResetIsConfirmedGradualAndInterruptible(){
        when(connection.state()).thenReturn(HandConnection.State.ARMED);
        app.onState(HandConnection.State.ARMED,"",new double[]{5,10,64,30,20,10});
        require(root,"复位灵巧手").performClick();
        AlertDialog prompt=ShadowAlertDialog.getLatestAlertDialog();
        verify(connection,never()).setPose(any());
        prompt.getButton(AlertDialog.BUTTON_NEGATIVE).performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        verify(connection,never()).setPose(any());
        require(root,"复位灵巧手").performClick();
        ShadowAlertDialog.getLatestAlertDialog().getButton(AlertDialog.BUTTON_POSITIVE).performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(800));
        assertEquals(32,((SeekBar)require(root,"食指目标百分比")).getProgress(),1);
        require(root,"停止 / 保持").performClick();
        verify(connection).hold();
        clearInvocations(connection);
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(2));
        verify(connection,never()).setPose(any());
        require(root,"复位灵巧手").performClick();
        ShadowAlertDialog.getLatestAlertDialog().getButton(AlertDialog.BUTTON_POSITIVE).performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(1700));
        verify(connection).setPose(new double[6]);
        assertEquals(0,((SeekBar)require(root,"食指目标百分比")).getProgress());
    }

    @Test public void gestureSpeedAffectsPreviewAndPhysicalExecutionWithoutEditingFrames(){
        when(connection.state()).thenReturn(HandConnection.State.ARMED);
        app.onState(HandConnection.State.ARMED,"",new double[6]);
        require(root,"手势").performClick();
        GestureBook.Gesture fist=app.book.builtin.stream().filter(g->g.id.equals("builtin.fist")).findFirst().get();
        View tile=require(root,fist.name);
        while(!tile.isClickable())tile=(View)tile.getParent();
        tile.performClick();
        SeekBar rate=(SeekBar)require(root,"播放速度百分比");
        setAxis(rate,51);
        assertEquals(50,rate.getProgress());
        require(root,"播放速度  0.50×");
        require(root,"预览完整手势").performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(800));
        double[] pose=ReflectionHelpers.getField(app,"pose");
        assertEquals(20,pose[2],1);
        verify(connection,never()).setPose(any());
        setAxis(rate,200);
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(200));
        assertEquals(40,pose[2],1);
        require(root,"在灵巧手上执行").performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(400));
        ArgumentCaptor<double[]> sent=ArgumentCaptor.forClass(double[].class);
        verify(connection,atLeastOnce()).setPose(sent.capture());
        assertEquals(40,sent.getValue()[2],1);
        require(root,"原速").performClick();
        assertEquals(100,rate.getProgress());
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(400));
        assertEquals(60,pose[2],1);
        assertEquals(1.6,fist.seconds,0);
    }

    @Test public void liveAndPreviewRouteUserChangesToDifferentCommands() {
        when(connection.state()).thenReturn(HandConnection.State.ARMED);
        app.onState(HandConnection.State.ARMED, "测试设备", new double[]{1, 2, 3, 4, 5, 6});
        require(root,"已启用 · 关闭电机");
        SeekBar axis = (SeekBar) require(root, "食指目标百分比");
        setAxis(axis, 31);
        verify(connection).setAxis(2,31);
        require(root, "手势预览").performClick();
        assertTrue(require(root, "手势预览").isSelected());
        setAxis(axis, 36);
        verify(connection, never()).setAxis(2,36);
        verify(connection, never()).setPose(any(double[].class));
        require(root, "应用到灵巧手").performClick();
        verify(connection).setPose(new double[]{1,2,36,4,5,6});
        require(root, "已启用 · 关闭电机").performClick();
        verify(connection).disarm();
    }

    @Test public void editsAndPersistsOfflineGestureAndCanPreviewIt() throws Exception {
        require(root, "手势").performClick();
        require(root, "＋ 新建手势").performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        AlertDialog dialog = ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(dialog);
        View editor = dialog.getWindow().getDecorView();
        ((EditText)require(editor, "手势名称")).setText("张开测试");
        setAxis((SeekBar)require(editor, "食指目标百分比"), 62);
        require(editor, "添加当前姿态").performClick();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        GestureBook reopened = new GestureBook(app);
        assertEquals(1,reopened.custom.size());
        GestureBook.Gesture saved = reopened.custom.get(0);
        assertEquals("张开测试",saved.name);
        assertEquals(62, saved.frames.get(saved.frames.size()-1).pose[2], 0.0);
        View row = require(root, saved.name);
        while (!row.isClickable()) row = (View) row.getParent();
        assertTrue(row.performClick());
        setAxis((SeekBar)require(root,"播放速度百分比"),25);
        require(root,"预览完整手势").performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(1));
        require(root,"正在预览");
        verify(connection,never()).setPose(any(double[].class));
        assertFalse(require(root,"启用电机后可执行").isEnabled());
    }

    @Test public void continuousGestureCanChangeSpeedWhenSwitchingLayouts(){
        require(root,"手势").performClick();
        require(root,"连续动作").performClick();
        View tile=require(root,"小人 · 太空步");
        while(!tile.isClickable())tile=(View)tile.getParent();
        tile.performClick();
        require(root,"预览完整手势").performClick();
        require(root,"平板版").performClick();
        resize(1024,768);
        setAxis((SeekBar)require(root,"播放速度百分比"),150);
        require(root,"播放速度  1.50×");
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(4));
        require(root,"预览结束");
        verify(connection,never()).setPose(any());
    }

    @Test public void visionRecoversFromBridgeAlignmentUsingPhysicalPoseAndRejectsPreAlignmentFrames() {
        when(connection.state()).thenReturn(HandConnection.State.ARMED);
        app.onState(HandConnection.State.ARMED,"",new double[6]);
        require(root,"视觉").performClick();
        VisionPanel panel = ReflectionHelpers.getField(app,"vision");
        ReflectionHelpers.setField(panel,"camera",mock(TeachingCamera.class));
        ReflectionHelpers.callInstanceMethod(panel,"setControlState");
        require(root,"开始跟随").performClick();
        VisionMapper.Reading fist = new VisionMapper.Reading(new double[]{40,78,86,86,86,86},true);
        for(int i=0;i<3;i++){
            Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(40));
            panel.onReading(fist,SystemClock.elapsedRealtime(),true);
        }
        verify(connection,atLeastOnce()).setPose(any());
        clearInvocations(connection);
        when(connection.state()).thenReturn(HandConnection.State.ALIGNING);
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(40));
        // The bridge's state may change before its main-thread callback arrives.
        panel.onReading(fist,SystemClock.elapsedRealtime(),true);
        app.onState(HandConnection.State.ALIGNING,"",null);
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(400));
        double[] baseline = {11,12,13,14,15,16};
        when(connection.state()).thenReturn(HandConnection.State.ARMED);
        app.onState(HandConnection.State.ARMED,"",baseline);
        long now = SystemClock.elapsedRealtime();
        panel.onReading(fist,now-20,true);
        panel.onReading(fist,now+1,true); // future capture
        panel.onReading(fist,now,true);
        verify(connection,never()).setPose(any());
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(30));
        long firstCapture = SystemClock.elapsedRealtime();
        panel.onReading(fist,firstCapture,true);
        ArgumentCaptor<double[]> sent = ArgumentCaptor.forClass(double[].class);
        verify(connection).setPose(sent.capture());
        assertArrayEquals(baseline,sent.getValue(),.001);
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(30));
        long secondCapture = SystemClock.elapsedRealtime();
        panel.onReading(fist,secondCapture,true);
        verify(connection,times(2)).setPose(sent.capture());
        double increase = sent.getValue()[2] - baseline[2];
        assertTrue("index movement " + increase, increase > 0 && increase <= .22*(secondCapture-firstCapture)+.001);

        when(connection.state()).thenReturn(HandConnection.State.CONNECTED);
        app.onState(HandConnection.State.CONNECTED,"",null);
        when(connection.state()).thenReturn(HandConnection.State.ARMED);
        app.onState(HandConnection.State.ARMED,"",baseline);
        clearInvocations(connection);
        for(int i=0;i<3;i++){
            Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(30));
            panel.onReading(fist,SystemClock.elapsedRealtime(),true);
        }
        verify(connection,never()).setPose(any());
        require(root,"开始跟随");
    }

    @Test public void leavingForegroundDisconnectsAnArmedSession() {
        when(connection.state()).thenReturn(HandConnection.State.ARMED);
        app.onState(HandConnection.State.ARMED, "测试设备", new double[6]);
        controller.pause().stop();
        verify(connection).disconnect();
        when(connection.state()).thenReturn(HandConnection.State.OFFLINE);
        controller.restart().start().resume();
        verify(connection,never()).arm();
    }
}
