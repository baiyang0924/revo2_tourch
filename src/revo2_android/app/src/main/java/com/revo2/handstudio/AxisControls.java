package com.revo2.handstudio;

import android.content.res.ColorStateList;
import android.view.Gravity;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;

final class AxisControls {
    interface Listener { void change(int axis, int percent); }
    static final String[] NAMES={"拇指横向","拇指弯曲","食指","中指","无名指","小指"};
    final LinearLayout view;
    private final SeekBar[] sliders=new SeekBar[6];
    private final TextView[] values=new TextView[6];

    AxisControls(StudioStyle s,double[] initial,Listener listener) {
        view=s.card();
        s.add(view,s.text("六轴目标",19,s.ink,true),0);
        for(int i=0;i<6;i++){
            final int axis=i;
            LinearLayout row=s.row();
            TextView label=s.text(NAMES[i],16,s.ink,false);
            s.expand(row,label);
            values[i]=s.text("",15,s.secondary,true);
            values[i].setGravity(Gravity.END);
            row.addView(values[i]);
            s.add(view,row,i==0?12:6);
            SeekBar slider=new SeekBar(s.context);
            sliders[i]=slider;
            slider.setMax(100);
            slider.setContentDescription(NAMES[i]+"目标百分比");
            slider.setProgressTintList(ColorStateList.valueOf(s.accent));
            slider.setThumbTintList(ColorStateList.valueOf(s.accent));
            slider.setMinimumHeight(s.dp(48));
            slider.setPadding(s.dp(8),0,s.dp(8),0);
            view.addView(slider,new LinearLayout.LayoutParams(-1,s.dp(48)));
            slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
                public void onStartTrackingTouch(SeekBar b) {}
                public void onStopTrackingTouch(SeekBar b) {}
                public void onProgressChanged(SeekBar b,int progress,boolean user){
                    values[axis].setText(progress+"%");
                    if(user) listener.change(axis,progress);
                }
            });
            if(i<5) s.divider(view);
        }
        set(initial);
    }

    void set(double[] pose) {
        for(int i=0;i<6;i++){
            int n=(int)Math.round(pose[i]);
            if(sliders[i].getProgress()!=n) sliders[i].setProgress(n);
            else if(values[i].length()==0) values[i].setText(n+"%");
        }
    }
}
