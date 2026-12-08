package com.revo2.handstudio;

import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.ScrollView;

/** Reflows the current page without detaching its camera, rebuilding its inputs or opening a connection. */
final class WorkbenchLayout extends LinearLayout {
    final LinearLayout primary, secondary, nav;
    final ScrollView mainScroll, sideScroll;
    private final StudioStyle s;
    private final LinearLayout body, stack;
    private final ScrollView navScroll;
    private boolean library, selected;
    boolean rail, split;
    private int lastWidth = -1;
    private float lastFontScale;
    Runnable onPresentationChanged;

    WorkbenchLayout(StudioStyle style, View header) {
        super(style.context);
        s=style;
        setOrientation(VERTICAL);
        setBackgroundColor(s.paper);
        setFocusableInTouchMode(true);
        addView(header,new LayoutParams(-1,-2));
        body=s.row();
        addView(body,new LayoutParams(-1,0,1));
        nav=s.row();
        navScroll=new ScrollView(getContext());
        navScroll.setBackgroundColor(s.card);
        navScroll.setVerticalScrollBarEnabled(false);
        navScroll.addView(nav);
        mainScroll=new ScrollView(getContext());
        mainScroll.setFillViewport(true);
        stack=s.column();
        mainScroll.addView(stack);
        primary=s.column();
        stack.addView(primary,new LayoutParams(-1,-2));
        secondary=s.column();
        sideScroll=new ScrollView(getContext());
        body.addView(mainScroll);
        body.addView(sideScroll);
        body.addView(navScroll);
        sizeFor(s.dp(getResources().getConfiguration().screenWidthDp));
    }

    void show(boolean isLibrary, boolean hasSelection) {
        library=isLibrary;
        selected=hasSelection;
        placePanes();
    }

    @Override protected void onMeasure(int width, int height) {
        sizeFor(MeasureSpec.getSize(width));
        super.onMeasure(width,height);
    }

    private void sizeFor(int width) {
        float fontScale=getResources().getConfiguration().fontScale;
        if(width==lastWidth && fontScale==lastFontScale)return;
        lastWidth=width;
        lastFontScale=fontScale;
        rail=width>=s.dp(600);
        split=width>=s.dp(760*Math.max(1,Math.min(1.5f,fontScale)));
        body.setOrientation(rail?HORIZONTAL:VERTICAL);
        body.setGravity(Gravity.TOP);
        nav.setOrientation(rail?VERTICAL:HORIZONTAL);
        if(body.indexOfChild(navScroll)!=(rail?0:body.getChildCount()-1)){
            body.removeView(navScroll);
            body.addView(navScroll,rail?0:body.getChildCount());
        }
        navScroll.setLayoutParams(rail?new LayoutParams(s.dp(84),-1):new LayoutParams(-1,-2));
        s.padding(nav,rail?5:0,rail?12:0);
        for(int i=0;i<nav.getChildCount();i++) sizeNavItem(nav.getChildAt(i));
        int inset=rail?20:16;
        s.padding(primary,inset,8);
        s.padding(secondary,split?14:inset,8);
        placePanes();
        if(onPresentationChanged!=null)onPresentationChanged.run();
    }

    void sizeNavItem(View item) {
        item.setLayoutParams(rail?new LayoutParams(-1,-2):new LayoutParams(0,-2,1));
    }

    private void placePanes() {
        boolean separate=split || library;
        ViewGroup parent=separate?sideScroll:stack;
        if(secondary.getParent()!=parent){
            if(secondary.getParent()!=null)((ViewGroup)secondary.getParent()).removeView(secondary);
            parent.addView(secondary);
        }
        mainScroll.setVisibility(library && selected && !split?GONE:VISIBLE);
        sideScroll.setVisibility(split || (library && selected)?VISIBLE:GONE);
        LayoutParams fill=rail?new LayoutParams(0,-1,1):new LayoutParams(-1,0,1);
        mainScroll.setLayoutParams(fill);
        int sideWidth=Math.min(s.dp(460),Math.max(s.dp(290),Math.round((lastWidth-s.dp(84))*.38f)));
        sideScroll.setLayoutParams(split?new LayoutParams(sideWidth,-1):new LayoutParams(fill));
        sideScroll.setBackgroundColor(split?s.card:s.paper);
    }
}
