package com.revo2.handstudio;

import android.content.Context;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

final class StudioStyle {
    final Context context;
    final boolean dark;
    final int paper, card, ink, secondary, accent, tint, line, danger;
    static final int STAGE = 0xff1b2853;
    static final int SIGNAL = 0xffb9c8ff;
    static final int MATCH = -1, WRAP = -2;

    StudioStyle(Context context) {
        this.context = context;
        dark = (context.getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
        paper = dark ? 0xff10121b : 0xfff5f5fa;
        card = dark ? 0xff1d2030 : 0xffffffff;
        ink = dark ? 0xfff3f4ff : 0xff191d30;
        secondary = dark ? 0xffb3b8d0 : 0xff525b73;
        accent = dark ? 0xffb8c5ff : 0xff344fd1;
        tint = dark ? 0xff2d3353 : 0xffebedfc;
        line = dark ? 0xff3e435a : 0xffdce0ee;
        danger = dark ? 0xffffb7a4 : 0xff9a3c2b;
    }

    int dp(float value) {
        return Math.round(context.getResources().getDisplayMetrics().density * value);
    }

    LinearLayout column() {
        LinearLayout result = new LinearLayout(context);
        result.setOrientation(LinearLayout.VERTICAL);
        return result;
    }

    LinearLayout row() {
        LinearLayout result = new LinearLayout(context);
        result.setOrientation(LinearLayout.HORIZONTAL);
        result.setGravity(Gravity.CENTER_VERTICAL);
        return result;
    }

    void padding(View view, int x, int y) {
        view.setPadding(dp(x), dp(y), dp(x), dp(y));
    }

    void add(LinearLayout parent, View child, int top) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(MATCH, WRAP);
        lp.topMargin = dp(top);
        parent.addView(child, lp);
    }

    void expand(LinearLayout parent, View child) {
        parent.addView(child, new LinearLayout.LayoutParams(0, WRAP, 1));
    }

    TextView text(String value, float size, int color, boolean strong) {
        TextView text = new TextView(context);
        text.setText(value);
        text.setTextSize(size);
        text.setTextColor(color);
        if (strong) text.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return text;
    }

    GradientDrawable shape(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    void surface(View view, int color, int radius, boolean clickable) {
        GradientDrawable base = shape(color, radius);
        if (clickable) {
            view.setBackground(new RippleDrawable(ColorStateList.valueOf(0x33394fd7), base, null));
        } else view.setBackground(base);
    }

    LinearLayout card() {
        LinearLayout box = column();
        surface(box, card, 20, false);
        padding(box, 16, 14);
        return box;
    }

    ModelStage modelStage(String title,String note,HandDiagram hand) {
        return new ModelStage(title,note,hand);
    }

    final class ModelStage extends LinearLayout {
        private final LinearLayout words;
        private final HandDiagram diagram;
        ModelStage(String title,String note,HandDiagram hand){
            super(context);
            diagram=hand;
            GradientDrawable bg=new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                    new int[]{0xff172344,0xff2a3c7c,0xff445caa});
            bg.setCornerRadius(dp(22));setBackground(bg);setClipToOutline(true);
            setGravity(Gravity.CENTER_VERTICAL);padding(this,18,12);
            words=column();
            add(words,text(title,22,0xfffafaff,true),0);
            add(words,text(note,14,0xffd5dfff,false),5);
            addView(words);addView(hand);
            expand(false);
        }

        void expand(boolean wide){
            setOrientation(wide?VERTICAL:HORIZONTAL);
            words.setLayoutParams(wide?new LayoutParams(MATCH,WRAP):new LayoutParams(0,WRAP,.9f));
            diagram.setLayoutParams(wide?new LayoutParams(MATCH,dp(236)):new LayoutParams(0,dp(144),1.15f));
        }
    }

    void segment(Button b,boolean selected){
        b.setSelected(selected);b.setTextColor(selected?ink:secondary);
        surface(b,selected?card:tint,10,true);padding(b,4,5);
    }

    Button button(String label, Runnable action) {
        Button b = new Button(context);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setMinWidth(0);
        b.setMinimumWidth(0);
        b.setMinHeight(dp(48));
        b.setMinimumHeight(dp(48));
        b.setStateListAnimator(null);
        b.setText(label);
        paintButton(b, false);
        b.setOnClickListener(v -> action.run());
        return b;
    }

    void paintButton(Button b, boolean primary) {
        int foreground = primary ? (dark ? 0xff15204f : 0xffffffff) : ink;
        b.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled}, new int[]{}},
                new int[]{secondary, foreground}));
        surface(b, !b.isEnabled() ? line : primary ? accent : tint, 13, true);
        padding(b, 10, 6);
    }

    void divider(LinearLayout column) {
        View rule = new View(context);
        rule.setBackgroundColor(line);
        column.addView(rule, new LinearLayout.LayoutParams(MATCH, dp(1)));
    }
}
