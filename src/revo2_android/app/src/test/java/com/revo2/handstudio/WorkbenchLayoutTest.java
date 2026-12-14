package com.revo2.handstudio;

import android.app.AlertDialog;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowAlertDialog;
import org.robolectric.util.ReflectionHelpers;

import static org.junit.Assert.*;
import static org.mockito.Mockito.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=34, qualifiers="zh-rCN-w360dp-h760dp")
public class WorkbenchLayoutTest {
    private ActivityController<MainActivity> controller;
    private MainActivity app;
    private WorkbenchLayout layout;

    @Before public void start() {
        controller=Robolectric.buildActivity(MainActivity.class).setup();
        app=controller.get();
        layout=ReflectionHelpers.getField(app,"workspace");
    }

    @After public void close() { controller.pause().stop().destroy(); }

    private static View find(View view,String label) {
        if(label.contentEquals(String.valueOf(view.getContentDescription())) ||
                (view instanceof TextView && label.contentEquals(((TextView)view).getText())))return view;
        if(view instanceof ViewGroup){
            ViewGroup parent=(ViewGroup)view;
            for(int i=0;i<parent.getChildCount();i++){
                View child=find(parent.getChildAt(i),label);
                if(child!=null)return child;
            }
        }
        return null;
    }

    private View visible(String label){
        View view=find(layout,label);
        assertNotNull(label,view);
        assertTrue(label,view.isShown());
        return view;
    }

    private void size(int width,int height){
        int w=app.style.dp(width), h=app.style.dp(height);
        layout.measure(View.MeasureSpec.makeMeasureSpec(w,View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(h,View.MeasureSpec.EXACTLY));
        layout.layout(0,0,w,h);
    }

    @Test public void switchingPreservesArmedPoseWithoutSendingCommands(){
        HandConnection fake=mock(HandConnection.class);
        when(fake.state()).thenReturn(HandConnection.State.ARMED);
        app.connection=fake;
        app.onState(HandConnection.State.ARMED,"",new double[]{10,20,30,40,50,60});
        size(1024,768);
        assertTrue(visible("自动").isSelected());
        assertTrue(layout.split);
        SeekBar index=(SeekBar)visible("食指目标百分比");
        clearInvocations(fake);
        visible("手机版").performClick();
        size(1024,768);
        assertFalse(layout.rail);
        assertFalse(layout.split);
        assertEquals(LinearLayout.HORIZONTAL,layout.nav.getOrientation());
        assertEquals(app.style.dp(600),layout.mainScroll.getWidth());
        assertTrue(visible("手机版").isSelected());
        assertSame(index,visible("食指目标百分比"));
        size(320,640);
        visible("平板版").performClick();
        size(320,640);
        assertTrue(layout.rail);
        assertFalse(layout.split);
        assertEquals(LinearLayout.VERTICAL,layout.nav.getOrientation());
        assertTrue(visible("平板版").getWidth()>=app.style.dp(48));
        assertTrue(visible("停止 / 保持").getWidth()>=app.style.dp(48));
        size(680,360);
        assertTrue(layout.split);
        assertTrue(layout.sideScroll.getLeft()>=layout.mainScroll.getRight());
        assertSame(index,visible("食指目标百分比"));
        assertEquals(30,index.getProgress());
        visible("自动").performClick();
        assertFalse(layout.split);
        size(360,680);
        assertFalse(layout.rail);
        verify(fake,never()).setPose(any());
        verify(fake,never()).setAxis(anyInt(),anyDouble());
        verify(fake,never()).hold();
        verify(fake,never()).disconnect();
    }

    @Test public void selectionPersistsAndTheEditorRespectsPhoneModeOnWideScreens(){
        visible("手机版").performClick();
        controller.recreate();
        app=controller.get();
        layout=ReflectionHelpers.getField(app,"workspace");
        size(1280,800);
        assertTrue(visible("手机版").isSelected());
        assertFalse(layout.split);
        visible("用当前姿态新建手势").performClick();
        AlertDialog dialog=ShadowAlertDialog.getLatestAlertDialog();
        View name=find(dialog.getWindow().getDecorView(),"手势名称");
        LinearLayout editor=(LinearLayout)name.getParent().getParent().getParent();
        editor.measure(View.MeasureSpec.makeMeasureSpec(app.style.dp(900),View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(app.style.dp(600),View.MeasureSpec.AT_MOST));
        assertEquals(LinearLayout.VERTICAL,editor.getOrientation());
        dialog.dismiss();
    }

    @Test public void switchingKeepsGestureSelectionAndCamera(){
        size(1024,768);
        visible("手势").performClick();
        String name=app.book.builtin.stream().filter(g->g.frames.size()==1).findFirst().get().name;
        View tile=visible(name);
        while(!tile.isClickable())tile=(View)tile.getParent();
        tile.performClick();
        View preview=visible("预览完整手势");
        visible("手机版").performClick();
        size(1024,768);
        assertFalse(layout.mainScroll.isShown());
        assertSame(preview,visible("预览完整手势"));
        visible("平板版").performClick();
        size(1024,768);
        assertTrue(layout.mainScroll.isShown());
        assertTrue(tile.isSelected());
        assertSame(preview,visible("预览完整手势"));
        visible("视觉").performClick();
        VisionPanel panel=ReflectionHelpers.getField(app,"vision");
        TeachingCamera camera=mock(TeachingCamera.class);
        ReflectionHelpers.setField(panel,"camera",camera);
        visible("手机版").performClick();
        visible("平板版").performClick();
        assertSame(panel,ReflectionHelpers.getField(app,"vision"));
        verify(camera,never()).stop();
    }
}
