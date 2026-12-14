package com.revo2.handstudio;

import android.content.Context;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/** Reflows the current page without detaching its camera, rebuilding its inputs or opening a connection. */
final class WorkbenchLayout extends LinearLayout {
    enum Mode {
        AUTO("自动"), PHONE("手机版"), TABLET("平板版");
        final String label;
        Mode(String text) { label=text; }

        static Mode read(Context context) {
            String saved=context.getSharedPreferences("workbench",Context.MODE_PRIVATE).getString("layout","");
            for(Mode mode:values())if(mode.name().equals(saved))return mode;
            return AUTO;
        }
    }

    final LinearLayout primary, secondary, nav;
    final ScrollView mainScroll, sideScroll;
    private final StudioStyle s;
    private final LinearLayout body, stack;
    private final ScrollView navScroll;
    private final Heading heading;
    private Mode mode;
    private boolean library, selected;
    boolean rail, split, compactRail;
    private int lastWidth = -1;
    private int railWidth;
    private float lastFontScale;
    Runnable onPresentationChanged;

    WorkbenchLayout(StudioStyle style, View header) {
        super(style.context);
        s=style;
        mode=Mode.read(getContext());
        heading=new Heading();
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

    void show(String title, boolean isLibrary, boolean hasSelection) {
        heading.title.setText(title);
        library=isLibrary;
        selected=hasSelection;
        placePanes();
    }

    private void select(Mode next) {
        if(mode==next)return;
        mode=next;
        getContext().getSharedPreferences("workbench",Context.MODE_PRIVATE).edit().putString("layout",mode.name()).apply();
        heading.refresh();
        int width=lastWidth;
        lastWidth=-1;
        sizeFor(width);
        if(mode==Mode.TABLET && !split)
            Toast.makeText(getContext(),"已启用侧边导航，横屏或加宽窗口可显示双栏",Toast.LENGTH_SHORT).show();
    }

    /** Keep the switch beside the page title when it fits, and clear of the stop button. */
    private final class Heading extends LinearLayout {
        final TextView title=s.text("",26,s.ink,true);
        final LinearLayout choices=s.row();

        Heading() {
            super(WorkbenchLayout.this.getContext());
            setGravity(Gravity.CENTER_VERTICAL);
            s.surface(choices,s.tint,13,false);
            s.padding(choices,3,3);
            for(Mode option:Mode.values()){
                Button b=s.button(option.label,()->select(option));
                b.setTextSize(14);
                b.setContentDescription("界面布局："+option.label);
                s.expand(choices,b);
            }
            addView(title);
            addView(choices);
            refresh();
        }

        void refresh(){
            for(int i=0;i<choices.getChildCount();i++){
                Button b=(Button)choices.getChildAt(i);
                boolean active=i==mode.ordinal();
                s.segment(b,active);
                if(active)b.setTextColor(s.accent);
            }
        }

        @Override protected void onMeasure(int width,int height){
            int choiceWidth=s.dp(180*Math.max(1,getResources().getConfiguration().fontScale));
            float titleWidth=title.getPaint().measureText(title.getText().toString());
            boolean inline=MeasureSpec.getSize(width)>=titleWidth+s.dp(8)+choiceWidth;
            int orientation=inline?HORIZONTAL:VERTICAL;
            int target=inline?choiceWidth:LayoutParams.MATCH_PARENT;
            if(getOrientation()!=orientation || choices.getLayoutParams().width!=target){
                setOrientation(orientation);
                title.setLayoutParams(inline?new LayoutParams(0,-2,1):new LayoutParams(-1,-2));
                LayoutParams params=new LayoutParams(target,-2);
                if(!inline)params.topMargin=s.dp(6);
                choices.setLayoutParams(params);
            }
            super.onMeasure(width,height);
        }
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
        rail=mode==Mode.TABLET || (mode==Mode.AUTO && width>=s.dp(600));
        compactRail=rail && width<s.dp(760);
        railWidth=rail?s.dp(compactRail?60:84):0;
        int splitAt=mode==Mode.TABLET?640:760;
        split=rail && width>=s.dp(splitAt*Math.max(1,Math.min(1.5f,fontScale)));
        body.setOrientation(rail?HORIZONTAL:VERTICAL);
        body.setGravity(Gravity.TOP|Gravity.CENTER_HORIZONTAL);
        nav.setOrientation(rail?VERTICAL:HORIZONTAL);
        if(body.indexOfChild(navScroll)!=(rail?0:body.getChildCount()-1)){
            body.removeView(navScroll);
            body.addView(navScroll,rail?0:body.getChildCount());
        }
        navScroll.setLayoutParams(rail?new LayoutParams(railWidth,-1):new LayoutParams(-1,-2));
        s.padding(nav,rail?(compactRail?2:5):0,rail?12:0);
        for(int i=0;i<nav.getChildCount();i++) sizeNavItem(nav.getChildAt(i));
        int inset=compactRail?8:rail?20:16;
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
        boolean detailOnly=library && selected && !split;
        LinearLayout host=detailOnly?secondary:primary;
        if(heading.getParent()!=host){
            if(heading.getParent()!=null)((ViewGroup)heading.getParent()).removeView(heading);
            host.addView(heading,0,new LayoutParams(-1,-2));
        }
        mainScroll.setVisibility(detailOnly?GONE:VISIBLE);
        sideScroll.setVisibility(split || (library && selected)?VISIBLE:GONE);
        int column=mode==Mode.PHONE?Math.min(lastWidth,s.dp(600)):-1;
        LayoutParams fill=rail?new LayoutParams(0,-1,1):new LayoutParams(column,0,1);
        mainScroll.setLayoutParams(fill);
        int sideWidth=Math.min(s.dp(460),Math.max(s.dp(compactRail?270:290),Math.round((lastWidth-railWidth)*.38f)));
        sideScroll.setLayoutParams(split?new LayoutParams(sideWidth,-1):new LayoutParams(fill));
        sideScroll.setBackgroundColor(split?s.card:s.paper);
    }
}
