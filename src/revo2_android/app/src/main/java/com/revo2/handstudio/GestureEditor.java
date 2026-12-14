package com.revo2.handstudio;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.Color;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.*;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

final class GestureEditor {
    private final MainActivity activity;
    private final StudioStyle s;
    private final WorkbenchLayout.Mode layoutMode;
    private final ArrayList<GestureBook.Frame> frames=new ArrayList<>();
    private final double[] pose;
    private final String id;
    private final EditText name, duration;
    private final HandDiagram image;
    private final Spinner picker;
    private final AxisControls axes;
    private final TextView feedback;
    private final Button replace,remove;
    private final AlertDialog dialog;
    private final BaseAdapter adapter;

    GestureEditor(MainActivity host, GestureBook.Gesture original, double[] current) {
        activity=host; s=host.style; pose=current.clone();
        layoutMode=WorkbenchLayout.Mode.read(host);
        id=original!=null && original.custom ? original.id : null;
        if(original!=null) frames.addAll(original.frames);
        LinearLayout box=s.column(); s.padding(box,16,8);
        ScrollView scroll=new ScrollView(host); scroll.addView(box);
        image=new HandDiagram(host,true);
        LinearLayout editor=new LinearLayout(host){
            @Override protected void onMeasure(int width,int height){
                int splitAt=layoutMode==WorkbenchLayout.Mode.TABLET?540:620;
                boolean split=layoutMode!=WorkbenchLayout.Mode.PHONE &&
                        MeasureSpec.getSize(width)>=s.dp(splitAt*Math.max(1,getResources().getConfiguration().fontScale));
                int previewHeight=Math.max(s.dp(52),Math.min(s.dp(130),MeasureSpec.getSize(height)/5));
                if((getOrientation()==HORIZONTAL)!=split || image.getLayoutParams().height!=(split?-1:previewHeight)){
                    setOrientation(split?HORIZONTAL:VERTICAL);
                    LayoutParams diagram=split?new LayoutParams(0,-1,.8f):new LayoutParams(-1,previewHeight);
                    diagram.setMargins(s.dp(16),0,s.dp(split?0:16),0);
                    image.setLayoutParams(diagram);
                    scroll.setLayoutParams(split?new LayoutParams(0,-2,1):new LayoutParams(-1,-2));
                }
                super.onMeasure(width,height);
            }
        };
        editor.setOrientation(LinearLayout.VERTICAL);
        dialog=new AlertDialog.Builder(host).setTitle(original==null?"新建手势":"编辑手势")
                .setView(editor).setNegativeButton("取消",null).setPositiveButton("保存",null).create();
        name=new EditText(host);
        name.setSingleLine(); name.setHint("手势名称"); name.setContentDescription("手势名称");
        if(original!=null) name.setText(original.name+(original.custom?"":" · 副本"));
        s.add(box,name,0);
        s.surface(image,StudioStyle.STAGE,14,false); image.setClipToOutline(true); image.pose(pose);
        LinearLayout.LayoutParams diagramSize=new LinearLayout.LayoutParams(-1,s.dp(110));
        diagramSize.setMargins(s.dp(16),0,s.dp(16),0);
        editor.addView(image,diagramSize);
        editor.addView(scroll,new LinearLayout.LayoutParams(-1,-2));
        picker=new Spinner(host,Spinner.MODE_DROPDOWN);
        picker.setContentDescription("选择要编辑的关键帧");
        picker.setMinimumHeight(s.dp(48)); s.add(box,picker,4);
        adapter=new BaseAdapter(){
            public int getCount(){return frames.size();}
            public Object getItem(int index){return frames.get(index);}
            public long getItemId(int index){return index;}
            public View getView(int index, View reuse, ViewGroup parent){
                LinearLayout row=reuse instanceof LinearLayout?(LinearLayout)reuse:s.row();
                if(row.getChildCount()==0){
                    HandDiagram thumb=new HandDiagram(host,false);
                    s.surface(thumb,StudioStyle.STAGE,6,false);
                    row.addView(thumb,new LinearLayout.LayoutParams(s.dp(44),s.dp(44)));
                    TextView t=s.text("",15,s.ink,false); s.padding(t,8,2); row.addView(t);
                }
                ((HandDiagram)row.getChildAt(0)).pose(frames.get(index).pose);
                ((TextView)row.getChildAt(1)).setText(String.format(Locale.CHINA,"第 %d 帧  ·  %.2f 秒",index+1,frames.get(index).seconds));
                return row;
            }
        };
        picker.setAdapter(adapter);
        LinearLayout timing=s.row(); s.expand(timing,s.text("过渡时间（秒）",15,s.ink,false));
        duration=new EditText(host); duration.setSingleLine(); duration.setEms(4);
        duration.setContentDescription("过渡秒数");
        duration.setInputType(InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_FLAG_DECIMAL);
        duration.setText("1.0"); timing.addView(duration); s.add(box,timing,4);
        feedback=s.text("",14,s.danger,false); feedback.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        s.add(box,feedback,1);
        Button add=s.button("添加当前姿态",()->writeFrame(false));
        replace=s.button("替换选中帧",()->writeFrame(true));
        remove=s.button("移除选中帧",()->{
            int i=picker.getSelectedItemPosition();
            if(i>=0 && i<frames.size()){
                frames.remove(i);
                updateList(Math.min(i,frames.size()-1));
            }
        });
        LinearLayout tools=s.row(); s.expand(tools,add); s.expand(tools,replace); s.add(box,tools,2);
        s.add(box,remove,4);
        axes=new AxisControls(s,pose,(axis,value)->{pose[axis]=value;image.pose(pose);});
        s.add(box,axes.view,10);
        picker.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener(){
            public void onItemSelected(AdapterView<?> parent, View view,int position,long itemId){ select(position); }
            public void onNothingSelected(AdapterView<?> parent){}
        });
        updateList(0);
        box.setFocusableInTouchMode(true);box.requestFocus();
        dialog.show();
        View window=host.findViewById(android.R.id.content);
        View.OnLayoutChangeListener resize=(v,l,t,r,b,ol,ot,or,ob)->{
            if(r-l!=or-ol)sizeWindow(r-l);
        };
        sizeWindow(window.getWidth());
        window.addOnLayoutChangeListener(resize);
        dialog.setOnDismissListener(d->window.removeOnLayoutChangeListener(resize));
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> save());
    }

    private void sizeWindow(int width){
        if(width<=0)return;
        int maxWidth=layoutMode==WorkbenchLayout.Mode.PHONE?560:980;
        int dialogWidth=width>=s.dp(600)?Math.min(s.dp(maxWidth),width-s.dp(48)):ViewGroup.LayoutParams.WRAP_CONTENT;
        dialog.getWindow().setLayout(dialogWidth,ViewGroup.LayoutParams.WRAP_CONTENT);
    }

    private void select(int i) {
        if(i<0 || i>=frames.size()) return;
        GestureBook.Frame frame=frames.get(i);
        System.arraycopy(frame.pose,0,pose,0,6);
        image.pose(pose); axes.set(pose);
        duration.setText(String.format(Locale.ROOT,"%.2f",frame.seconds));
    }

    private void updateList(int position) {
        adapter.notifyDataSetChanged();
        replace.setEnabled(!frames.isEmpty()); remove.setEnabled(!frames.isEmpty());
        picker.setVisibility(frames.isEmpty()?View.GONE:View.VISIBLE);
        if(!frames.isEmpty()){ picker.setSelection(position,false);select(position); }
    }

    private GestureBook.Frame currentFrame() {
        double secs;
        try { secs=Double.parseDouble(duration.getText().toString().trim().replace(',','.')); }
        catch(NumberFormatException e){throw new IllegalArgumentException("请输入 0 到 300 秒的过渡时间");}
        return new GestureBook.Frame(pose,secs);
    }

    private void writeFrame(boolean replacing){
        try{
            GestureBook.Frame frame=currentFrame();
            int i=picker.getSelectedItemPosition();
            if(replacing){ if(i<0 || i>=frames.size())return; frames.set(i,frame); }
            else {i=frames.size(); frames.add(frame);}
            feedback.setText(""); updateList(i);
        }catch(IllegalArgumentException e){feedback.setText(e.getMessage());}
    }

    private void save(){
        try{
            List<GestureBook.Frame> saved=frames.isEmpty()?java.util.Collections.singletonList(currentFrame()):frames;
            activity.book.save(id,name.getText().toString(),saved);
            dialog.dismiss(); activity.showSaved();
        }catch(Exception e){feedback.setText(e.getMessage());}
    }
}
