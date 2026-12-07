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
    static final int STAGE = 0xff142f3a;
    static final int SIGNAL = 0xff8ce5d1;
    static final int MATCH = -1, WRAP = -2;

    StudioStyle(Context context) {
        this.context = context;
        dark = (context.getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
        paper = dark ? 0xff101a20 : 0xfff2f6f6;
        card = dark ? 0xff1b2a31 : 0xffffffff;
        ink = dark ? 0xffedf5f4 : 0xff132d36;
        secondary = dark ? 0xffafc5c8 : 0xff49616b;
        accent = dark ? 0xff9ce7d6 : 0xff006b60;
        tint = dark ? 0xff25413f : 0xffe0f1eb;
        line = dark ? 0xff384c54 : 0xffd5e1e1;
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
            view.setBackground(new RippleDrawable(ColorStateList.valueOf(0x332f9487), base, null));
        } else view.setBackground(base);
    }

    LinearLayout card() {
        LinearLayout box = column();
        surface(box, card, 20, false);
        padding(box, 16, 14);
        return box;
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
        int foreground = primary ? (dark ? 0xff07372e : 0xffffffff) : ink;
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
