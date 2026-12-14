package com.revo2.handstudio;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Date;
import java.util.List;
import java.util.Locale;

public final class MainActivity extends Activity implements HandConnection.Listener {
    private static final String[] TABS={"控制","手势","视觉","设备"};
    private static final String[] TITLES={"动作控制","手势库","视觉示教","设备连接"};
    StudioStyle style;
    HandConnection connection;
    GestureBook book;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final double[] pose=new double[6], target=new double[6];
    private WorkbenchLayout workspace;
    private LinearLayout header,nav,content,tools;
    private TextView status,notice,playingLabel;
    private Button motor,reset,apply,liveButton,previewButton,hold,runGesture,toggleRecord;
    private HandDiagram hand, compactHand;
    private StudioStyle.ModelStage modelStage;
    private View selectedTile;
    private TextView product;
    private AxisControls axes;
    private ScrollView scroll;
    private VisionPanel vision;
    private DevicePanel device;
    private AlertDialog trust,resetDialog;
    private static final GestureBook.Gesture RESET=new GestureBook.Gesture("reset","复位灵巧手",
            java.util.Collections.singletonList(new GestureBook.Frame(new double[6],1.6)),false);
    private int speedPercent=100;
    private int tab,filter;
    private boolean live=true,foreground,interactive,handlingAlignment;
    private String connectionMessage="尚未连接机器人", activityMessage="";
    private HandConnection.State state=HandConnection.State.OFFLINE;
    private GestureBook.Gesture detail;
    private GestureBook.Player playback;
    private long playStart,lastBeat,lastUiTick;
    private final ArrayList<GestureBook.Frame> recorded=new ArrayList<>();
    private long recordingStart=-1,lastFrame;
    private final Runnable tick=new Runnable(){
        @Override public void run(){
            if(!interactive)return;
            long now=SystemClock.elapsedRealtime();
            if(playback!=null && playback.hardware && lastUiTick>0 && now-lastUiTick>300){
                cancelPlayback(true);
                setPlaying("控制画面响应中断，动作已停止。");
            }
            lastUiTick=now;
            if(now-lastBeat>=80){connection.touch();lastBeat=now;}
            if(playback!=null){
                GestureBook.Player active=playback;
                if(active.hardware && connection.state()!=HandConnection.State.ARMED){
                    cancelPlayback(false);
                }else{
                    double elapsed=(now-playStart)/1000.0;
                    active.sample(elapsed,pose);
                    if(active.hardware){connection.setPose(pose.clone());copy(pose,target);}
                    redraw();
                    if(active.finished()){
                        playback=null;
                        if(active.gesture==RESET)activityMessage="复位目标已下发";
                        setPlaying(active.hardware?"动作下发完毕":"预览结束");
                        refreshActions();
                    }
                }
            }
            if(recordingStart>=0 && now-recordingStart>=120000) finishRecording();
            main.postDelayed(this,playback==null?75:20);
        }
    };

    @Override protected void onCreate(Bundle saved){
        super.onCreate(saved);
        style=new StudioStyle(this);
        getWindow().setStatusBarColor(style.paper);
        getWindow().setNavigationBarColor(style.card);
        if(!style.dark) getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        connection=new HandConnection(this,this);
        try{book=new GestureBook(this);}
        catch(Exception e){activityMessage="手势库读取失败，请检查应用数据。";}
        if(saved!=null){
            double[] prior=saved.getDoubleArray("draft");
            if(prior!=null && prior.length==6)copy(prior,pose);
            live=saved.getBoolean("live",true);
            tab=Math.max(0,Math.min(3,saved.getInt("tab")));
            filter=saved.getInt("filter",0);
            speedPercent=Math.max(25,Math.min(200,saved.getInt("speed",100)));
        }
        header=style.row();style.padding(header,16,2);header.setBackgroundColor(style.card);
        LinearLayout identity=style.row();style.expand(header,identity);
        product=style.text("REVO 2  /  右手",14,style.secondary,true);
        product.setLetterSpacing(.055f);product.setSingleLine();
        product.setEllipsize(android.text.TextUtils.TruncateAt.END);identity.addView(product);
        compactHand=new HandDiagram(this,false);
        style.surface(compactHand,StudioStyle.STAGE,9,false);
        identity.addView(compactHand,new LinearLayout.LayoutParams(style.dp(58),style.dp(44)));
        compactHand.setVisibility(View.GONE);
        status=style.text("",15,style.accent,true);status.setGravity(Gravity.CENTER);
        status.setMinHeight(style.dp(48));style.padding(status,8,2);
        status.setOnClickListener(v->navigate(3));status.setFocusable(true);
        header.addView(status);
        hold=style.button("停止 / 保持",this::stopAll);
        hold.setMinimumWidth(style.dp(100));header.addView(hold);
        workspace=new WorkbenchLayout(style,header);
        nav=workspace.nav;scroll=workspace.mainScroll;
        content=workspace.primary;tools=workspace.secondary;
        workspace.onPresentationChanged=this::updatePresentation;
        setContentView(workspace);
        scroll.setOnScrollChangeListener((View v,int x,int y,int oldX,int oldY)->updateCompactHand(y));
        buildPage();
    }

    private static void copy(double[] from,double[] to){System.arraycopy(from,0,to,0,6);}

    private void navigate(int next){
        if(next==tab && !(tab==1 && detail!=null))return;
        if(vision!=null){vision.stop();finishRecording();}
        cancelPlayback(true);
        if(next==1)connection.holdIfMoving();
        if(device!=null)device.leave();
        tab=next;detail=null;activityMessage="";
        if(tab==0 && live && connection.state()==HandConnection.State.ARMED)copy(target,pose);
        buildPage();
    }

    private void buildPage(){
        hand=null;modelStage=null;axes=null;motor=null;apply=null;notice=null;playingLabel=null;
        liveButton=null;previewButton=null;runGesture=null;vision=null;device=null;toggleRecord=null;
        selectedTile=null;content.removeAllViews();tools.removeAllViews();
        workspace.show(TITLES[tab],tab==1,detail!=null);
        switch(tab){
            case 0:buildControls();break;
            case 1:buildLibrary();showGestureDetail();break;
            case 2:buildVision();break;
            default:device=new DevicePanel(this,tools);style.add(content,device.view,12);
        }
        nav.removeAllViews();
        for(int i=0;i<TABS.length;i++){
            final int destination=i;
            LinearLayout item=style.column();item.setGravity(Gravity.CENTER);
            item.setMinimumHeight(style.dp(62));style.padding(item,1,4);
            int color=i==tab?style.accent:style.secondary;
            FrameLayout glyph=new FrameLayout(this);
            style.surface(glyph,i==tab?style.tint:style.card,14,false);
            glyph.addView(new NavIcon(this,i,color),new FrameLayout.LayoutParams(style.dp(22),style.dp(22),Gravity.CENTER));
            item.addView(glyph,new LinearLayout.LayoutParams(style.dp(54),style.dp(29)));
            TextView label=style.text(TABS[i],13,color,i==tab);label.setGravity(Gravity.CENTER);item.addView(label);
            item.setContentDescription(TABS[i]);item.setSelected(i==tab);item.setFocusable(true);
            style.surface(item,style.card,12,true);
            item.setOnClickListener(v->navigate(destination));
            nav.addView(item);workspace.sizeNavItem(item);
        }
        refreshActions();scroll.scrollTo(0,0);workspace.sideScroll.scrollTo(0,0);updatePresentation();
    }

    private void updatePresentation(){
        product.setText(workspace.rail && !workspace.compactRail?"灵巧手工作台  /  REVO 2 右手":"REVO 2  /  右手");
        if(modelStage!=null)modelStage.expand(workspace.split);
        if(vision!=null)vision.expandPreview(workspace.split);
        updateCompactHand(scroll.getScrollY());
    }

    private void stage(LinearLayout parent,String caption){
        hand=new HandDiagram(this,true);hand.pose(pose);
        modelStage=style.modelStage(caption,"Revo 2  /  右手",hand);
        modelStage.expand(workspace.split);
        style.add(parent,modelStage,12);
    }

    private void buildControls(){
        stage(content,"目标手型");
        motor=style.button("",this::toggleMotor);style.add(content,motor,10);
        reset=style.button("复位灵巧手",this::requestReset);style.add(content,reset,7);
        LinearLayout selector=style.row();style.surface(selector,style.tint,13,false);style.padding(selector,3,3);
        liveButton=style.button("实时控制",()->setLive(true));
        previewButton=style.button("手势预览",()->setLive(false));
        style.expand(selector,liveButton);style.expand(selector,previewButton);style.add(content,selector,12);
        apply=style.button("应用到灵巧手",this::applyDraft);style.add(content,apply,7);
        notice=style.text("",15,style.secondary,false);style.add(content,notice,7);
        axes=new AxisControls(style,pose,(axis,value)->{
            boolean interrupting=playback!=null && playback.hardware;
            if(playback!=null)cancelPlayback(true);
            pose[axis]=value;hand.pose(pose);compactHand.pose(pose);
            if(live && !interrupting && connection.state()==HandConnection.State.ARMED){
                target[axis]=value;connection.setAxis(axis,value);
            }
        });
        style.add(tools,axes.view,12);
        Button save=style.button("用当前姿态新建手势",()->edit(null));style.add(tools,save,10);
    }

    private void requestReset(){
        if(!interactive || tab!=0 || resetDialog!=null || playback!=null)return;
        if(connection.state()!=HandConnection.State.ARMED){
            if(connection.state()==HandConnection.State.ALIGNING || connection.state()==HandConnection.State.CONNECTING)return;
            Arrays.fill(pose,0);
            redraw();
            activityMessage="预览已张开。要复位实物，请先连接并启用电机。";
            refreshActions();
            return;
        }
        connection.holdIfMoving();
        resetDialog=new AlertDialog.Builder(this).setTitle("复位灵巧手")
                .setMessage("右手将用 1.6 秒逐步张开，六轴目标回到 0%。请确认手中没有物品，周围没有遮挡。")
                .setNegativeButton("取消",null)
                .setPositiveButton("确认张开",(d,w)->{
                    if(!interactive || tab!=0 || d!=resetDialog || connection.state()!=HandConnection.State.ARMED)return;
                    activityMessage="正在复位，可点顶部「停止 / 保持」中断";
                    beginPlayback(RESET,target,true);
                }).show();
        resetDialog.setOnDismissListener(d->{if(d==resetDialog)resetDialog=null;});
        resetDialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(connection.state()==HandConnection.State.ARMED);
    }

    private void toggleMotor(){
        switch(connection.state()){
            case ARMED:case ALIGNING:
                cancelPlayback(false);connection.disarm();break;
            case CONNECTED:connection.arm();break;
            default:navigate(3);
        }
    }

    private void setLive(boolean next){
        if(live==next)return;
        live=next;cancelPlayback(false);
        if(connection.state()==HandConnection.State.ARMED)connection.hold();
        if(next && state==HandConnection.State.ARMED){copy(target,pose);redraw();}
        activityMessage="";refreshActions();
    }

    private void applyDraft(){
        if(live || connection.state()!=HandConnection.State.ARMED)return;
        copy(pose,target);connection.setPose(target);
        activityMessage="已发送当前六轴目标";refreshActions();
    }

    private void buildLibrary(){
        if(book==null){style.add(content,style.text(activityMessage,16,style.danger,false),12);return;}
        LinearLayout tabs=style.row();style.surface(tabs,style.tint,13,false);style.padding(tabs,3,3);
        String[] names={"静态手势","连续动作","我的手势"};
        for(int i=0;i<3;i++){
            final int next=i;
            Button b=style.button(names[i],()->{cancelPlayback(true);filter=next;detail=null;buildPage();});
            style.segment(b,i==filter);style.expand(tabs,b);
        }
        style.add(content,tabs,12);
        style.add(content,style.button("＋ 新建手势",()->edit(null)),8);
        List<GestureBook.Gesture> list=filter==2?book.custom:book.builtin;
        if(list.isEmpty())style.add(content,style.text("还没有保存手势。可以从当前手型开始，也可以录制一次示教。",16,style.secondary,false),16);
        LinearLayout pair=null;int column=0;
        boolean single=getResources().getConfiguration().fontScale>1.4f || getResources().getConfiguration().screenWidthDp<340;
        for(GestureBook.Gesture g:list){
            if(filter!=2 && (g.frames.size()==1)!=(filter==0))continue;
            if(column==0){pair=style.row();pair.setGravity(Gravity.TOP);style.add(content,pair,10);}
            LinearLayout row=style.column();style.surface(row,style.card,16,true);style.padding(row,10,10);
            HandDiagram thumb=new HandDiagram(this,false);
            style.surface(thumb,style.dark?0xff282f4b:0xffe4e8f6,10,false);
            thumb.pose(g.frames.get(g.frames.size()==1?0:g.frames.size()/2).pose);
            row.addView(thumb,new LinearLayout.LayoutParams(-1,style.dp(88)));
            style.add(row,style.text(g.name,16,style.ink,true),8);
            style.add(row,style.text(frameInfo(g),13,style.secondary,false),2);
            row.setFocusable(true);row.setContentDescription(g.name+"，"+frameInfo(g)+"，查看手势");
            if(detail==g)selectTile(row);
            row.setOnClickListener(v->{
                selectTile(v);
                cancelPlayback(true);
                detail=g;showGestureDetail();refreshActions();
            });
            LinearLayout.LayoutParams tile=new LinearLayout.LayoutParams(0,-2,1);
            if(column==1)tile.leftMargin=style.dp(8);pair.addView(row,tile);
            column=single?0:1-column;
        }
        if(column==1 && pair!=null)style.expand(pair,new View(this));
    }

    private void selectTile(View tile){
        if(selectedTile!=null){
            selectedTile.setSelected(false);
            style.surface(selectedTile,style.card,16,true);
        }
        selectedTile=tile;
        tile.setSelected(true);
        style.surface(tile,style.tint,16,true);
    }

    private String frameInfo(GestureBook.Gesture g){
        return String.format(Locale.CHINA,"%d 帧  ·  %.1f 秒",g.frames.size(),g.seconds);
    }

    private void showGestureDetail(){
        tools.removeAllViews();runGesture=null;playingLabel=null;hand=null;modelStage=null;
        workspace.show(TITLES[tab],true,detail!=null);
        workspace.sideScroll.scrollTo(0,0);
        if(detail==null){
            style.add(tools,style.text("手势预览",21,style.ink,true),8);
            style.add(tools,style.text("点选手势，查看手型并预览完整动作。",15,style.secondary,false),8);
            return;
        }
        style.add(tools,style.text(detail.name,24,style.ink,true),4);
        if(!detail.description.isEmpty())style.add(tools,style.text(detail.description,15,style.secondary,false),3);
        stage(tools,"手势预览");
        hand.pose(detail.frames.get(0).pose);
        addSpeedControl();
        playingLabel=style.text(speedInfo(),14,style.secondary,false);style.add(tools,playingLabel,2);
        double[] previewFrom=pose.clone();
        Button preview=style.button("预览完整手势",()->beginPlayback(detail,previewFrom,false));
        style.paintButton(preview,true);style.add(tools,preview,8);
        runGesture=style.button("在灵巧手上执行",()->beginPlayback(detail,target,true));style.add(tools,runGesture,8);
        style.add(tools,style.button("停止播放",()->{
            if(playback!=null)cancelPlayback(true);
            else if(connection.state()==HandConnection.State.ARMED)connection.hold();
            setPlaying("已停止播放");
        }),6);
        style.add(tools,style.button(detail.custom?"编辑关键帧":"编辑为新手势",()->edit(detail)),8);
        style.add(tools,style.button("返回手势库",()->navigate(1)),6);
    }

    private void addSpeedControl(){
        LinearLayout row=style.row();
        TextView label=style.text("",16,style.ink,true);
        style.expand(row,label);
        SeekBar slider=new SeekBar(this);
        slider.setContentDescription("播放速度百分比");
        slider.setMin(25);slider.setMax(200);
        slider.setProgress(speedPercent);slider.setKeyProgressIncrement(5);
        slider.setThumbTintList(ColorStateList.valueOf(style.accent));
        slider.setProgressTintList(ColorStateList.valueOf(style.accent));
        Button normal=style.button("原速",()->slider.setProgress(100));
        row.addView(normal);
        style.add(tools,row,10);
        tools.addView(slider,new LinearLayout.LayoutParams(-1,style.dp(48)));
        Runnable update=()->{
            label.setText(String.format(Locale.CHINA,"播放速度  %.2f×",speedPercent/100.0));
            if(playingLabel!=null && playback==null)playingLabel.setText(speedInfo());
        };
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            public void onStartTrackingTouch(SeekBar b){}
            public void onStopTrackingTouch(SeekBar b){}
            public void onProgressChanged(SeekBar b,int progress,boolean user){
                // Snap to 5% increments so common rates are easy to hit on a phone.
                speedPercent=((progress+2)/5)*5;
                if(progress!=speedPercent){b.setProgress(speedPercent);return;}
                if(playback!=null && playback.gesture==detail)
                    playback.setRate((SystemClock.elapsedRealtime()-playStart)/1000.0,speedPercent/100.0);
                update.run();
            }
        });
        update.run();
    }

    private String speedInfo(){
        return String.format(Locale.CHINA,"%d 帧  ·  %.1f 秒  ·  预览与实机共用倍速",detail.frames.size(),detail.seconds*100/speedPercent);
    }

    private void beginPlayback(GestureBook.Gesture gesture,double[] from,boolean hardware){
        if(!interactive || gesture==null || (hardware && connection.state()!=HandConnection.State.ARMED))return;
        if(!hardware)connection.holdIfMoving();
        playback=new GestureBook.Player(gesture,from,hardware);
        if(gesture!=RESET)playback.setRate(0,speedPercent/100.0);
        playStart=lastUiTick=SystemClock.elapsedRealtime();setPlaying(hardware?"正在执行":"正在预览");
        main.removeCallbacks(tick);if(interactive)main.post(tick);refreshActions();
    }

    private void cancelPlayback(boolean stopHardware){
        boolean wasMoving=playback!=null && playback.hardware;
        if(playback!=null && playback.gesture==RESET)activityMessage="复位已中断";
        playback=null;
        if(stopHardware && wasMoving && connection.state()==HandConnection.State.ARMED)connection.hold();
        if(wasMoving)setPlaying("动作已停止");
    }

    private void setPlaying(String message){if(playingLabel!=null)playingLabel.setText(message);}
    private void edit(GestureBook.Gesture gesture){
        if(book==null)return;
        cancelPlayback(true);connection.holdIfMoving();new GestureEditor(this,gesture,pose);
    }
    void showSaved(){detail=null;filter=2;tab=1;buildPage();Toast.makeText(this,"已保存到我的手势",Toast.LENGTH_SHORT).show();}

    private void buildVision(){
        vision=new VisionPanel(this,new VisionPanel.Listener(){
            public boolean canFollow(){return interactive && tab==2 && live && connection.state()==HandConnection.State.ARMED;}
            public boolean isAligning(){return interactive && tab==2 && live && connection.state()==HandConnection.State.ALIGNING;}
            public void onHold(){if(!handlingAlignment && connection.state()==HandConnection.State.ARMED)connection.hold();}
            public void onCameraClosed(){finishRecording();}
            public double[] followBaseline(){return target.clone();}
            public long roundTripMs(){return connection.roundTripMs();}
            public void onFollowStep(float[] sample){
                if(!foreground || !canFollow() || sample==null || sample.length!=6)return;
                for(float x:sample)if(!Float.isFinite(x)||x<0||x>100)return;
                for(int i=0;i<6;i++)target[i]=sample[i];
                connection.setPose(target.clone());
            }
            public void onPose(float[] sample,boolean following){
                if(!foreground || tab!=2 || sample==null || sample.length!=6)return;
                for(float x:sample)if(!Float.isFinite(x)||x<0||x>100)return;
                for(int i=0;i<6;i++)pose[i]=sample[i];
                long now=SystemClock.elapsedRealtime();
                if(recordingStart>=0 && (recorded.isEmpty()||now-lastFrame>=100)){
                    double gap=Math.max(.02,(now-lastFrame)/1000.0);
                    if(recorded.isEmpty())gap=.35;
                    else if(gap>.35){
                        recorded.add(new GestureBook.Frame(recorded.get(recorded.size()-1).pose,gap-.1));
                        gap=.1;
                    }
                    recorded.add(new GestureBook.Frame(pose,gap));
                    lastFrame=now;
                }
            }
        },tools);
        style.add(content,vision,12);
        toggleRecord=style.button("录制手势",()->{
            if(recordingStart>=0){finishRecording();return;}
            if(book==null)return;
            if(!vision.isCameraOpen()){
                Toast.makeText(this,"请先开启摄像头",Toast.LENGTH_SHORT).show();return;
            }
            recordingStart=lastFrame=SystemClock.elapsedRealtime();recorded.clear();
            toggleRecord.setText("结束并保存录制");
        });
        style.add(tools,toggleRecord,10);
    }

    private void finishRecording(){
        if(recordingStart<0)return;
        recordingStart=-1;
        if(toggleRecord!=null)toggleRecord.setText("录制手势");
        if(recorded.isEmpty()){Toast.makeText(this,"录制期间未识别到有效手型",Toast.LENGTH_SHORT).show();return;}
        double tail=Math.min(120,(SystemClock.elapsedRealtime()-lastFrame)/1000.0);
        if(tail>.12)recorded.add(new GestureBook.Frame(recorded.get(recorded.size()-1).pose,tail));
        String name="示教 "+new SimpleDateFormat("MM-dd HH:mm:ss",Locale.CHINA).format(new Date());
        try{
            book.save(null,name,recorded);Toast.makeText(this,"已保存到我的手势",Toast.LENGTH_SHORT).show();
        }catch(Exception e){Toast.makeText(this,"保存失败："+e.getMessage(),Toast.LENGTH_LONG).show();}
        recorded.clear();
    }

    private void stopAll(){
        cancelPlayback(false);
        if(vision!=null)vision.cancelFollow();
        if(connection.state()==HandConnection.State.ARMED)connection.hold();
        if(connection.state()==HandConnection.State.ALIGNING)activityMessage="正在读取设备位置";
        setPlaying("已停止");refreshActions();
    }

    private void redraw(){
        if(hand!=null)hand.pose(pose);
        if(compactHand!=null && compactHand.getVisibility()==View.VISIBLE)compactHand.pose(pose);
        if(axes!=null)axes.set(pose);
    }

    private void updateCompactHand(int offset){
        boolean show=!workspace.split && tab==0 && offset>=style.dp(155);
        product.setVisibility(show?View.GONE:View.VISIBLE);
        compactHand.setVisibility(show?View.VISIBLE:View.GONE);
        if(show)compactHand.pose(pose);
    }

    @Override public void onState(HandConnection.State next,String message,double[] aligned){
        if(isDestroyed())return;
        state=next;connectionMessage=message;activityMessage="";
        if(next!=HandConnection.State.ARMED || aligned!=null){
            if(playback!=null && playback.hardware)cancelPlayback(false);
            handlingAlignment=true;
            try{
                if(vision!=null){
                    if(next==HandConnection.State.ALIGNING || next==HandConnection.State.ARMED)
                        vision.onOutputAlignment(aligned);
                    else vision.cancelFollow();
                }
            }
            finally{handlingAlignment=false;}
        }
        if(aligned!=null){
            copy(aligned,target);
            if(live && tab==0 && playback==null){copy(aligned,pose);redraw();}
        }
        if(next==HandConnection.State.OFFLINE && trust!=null){trust.dismiss();trust=null;}
        if(resetDialog!=null){
            if(next==HandConnection.State.ARMED || next==HandConnection.State.ALIGNING)
                resetDialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(next==HandConnection.State.ARMED);
            else resetDialog.dismiss();
        }
        refreshActions();
    }

    private void refreshActions(){
        if(status==null)return;
        boolean armed=state==HandConnection.State.ARMED, aligning=state==HandConnection.State.ALIGNING;
        String label;
        switch(state){
            case CONNECTING:label="连接中";break;
            case CONNECTED:label="已连接";break;
            case ALIGNING:label="正在对齐";break;
            case ARMED:label="电机已启用";break;
            default:label="离线";
        }
        status.setTextColor(state==HandConnection.State.OFFLINE?style.secondary:style.accent);
        status.setText("●  "+label);status.setContentDescription("设备状态："+label+"，查看连接");
        hold.setVisibility(armed||aligning?View.VISIBLE:View.GONE);
        if(device!=null)device.update(state,connectionMessage);
        if(motor!=null){
            String action=armed?"已启用 · 关闭电机":aligning?"对齐中 · 关闭电机":
                    state==HandConnection.State.CONNECTED?"启用电机":state==HandConnection.State.CONNECTING?"正在连接机器人":"连接机器人";
            motor.setText(action);style.paintButton(motor,true);
            reset.setEnabled(!aligning && state!=HandConnection.State.CONNECTING && playback==null);
            style.paintButton(reset,false);
            style.segment(liveButton,live);style.segment(previewButton,!live);
            apply.setVisibility(live?View.GONE:View.VISIBLE);apply.setEnabled(armed && playback==null);style.paintButton(apply,false);
            notice.setText(!activityMessage.isEmpty()?activityMessage:
                    !live?"拖动只预览手型，点应用后发送。":
                    armed?"拖动滑条即可控制对应手指。":
                    aligning?"正在同步六轴位置。":"当前可预览手型，启用电机后可实时控制。");
        }
        if(runGesture!=null){
            runGesture.setEnabled(armed);runGesture.setText(armed?"在灵巧手上执行":"启用电机后可执行");
            style.paintButton(runGesture,false);
        }
    }

    @Override public void onHostKey(String host,String sha256,HandConnection.TrustDecision decision){
        if(!foreground || isFinishing()){decision.answer(false);return;}
        trust=new AlertDialog.Builder(this).setTitle("确认机器人身份")
                .setMessage(host+"\n\n"+sha256+"\n\n请与机器人的 SSH 主机指纹核对。")
                .setPositiveButton("指纹一致，连接",(d,w)->decision.answer(true))
                .setNegativeButton("取消",(d,w)->decision.answer(false))
                .setOnCancelListener(d->decision.answer(false)).show();
    }

    boolean canShowUpdateInstaller(){return interactive && tab==3 && !isFinishing() && !isDestroyed();}

    @Override protected void onStart(){super.onStart();foreground=true;}
    @Override protected void onResume(){
        super.onResume();interactive=true;AppUpdates.resumed(this);lastUiTick=SystemClock.elapsedRealtime();main.post(tick);
    }
    @Override protected void onPause(){
        interactive=false;main.removeCallbacks(tick);
        if(resetDialog!=null){resetDialog.dismiss();resetDialog=null;}
        if(playback!=null && playback.hardware)cancelPlayback(true);
        if(vision!=null)vision.cancelFollow();
        connection.holdIfMoving();
        super.onPause();
    }
    @Override protected void onStop(){
        if(device!=null)device.cancelSearch();
        foreground=false;main.removeCallbacks(tick);cancelPlayback(false);
        if(vision!=null)vision.stop();finishRecording();
        if(connection.state()!=HandConnection.State.OFFLINE)connection.disconnect();
        super.onStop();
    }
    @Override protected void onDestroy(){if(device!=null)device.leave();super.onDestroy();}
    @Override protected void onSaveInstanceState(Bundle out){
        super.onSaveInstanceState(out);out.putDoubleArray("draft",pose.clone());out.putBoolean("live",live);
        out.putInt("tab",tab);out.putInt("filter",filter);
        out.putInt("speed",speedPercent);
    }
    @Override public void onBackPressed(){
        if(tab==1 && detail!=null){navigate(1);return;}
        if(tab!=0){navigate(0);return;}super.onBackPressed();
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] result){
        super.onRequestPermissionsResult(code,permissions,result);
        if(vision!=null)vision.onPermissionResult(code,result);
    }
    @Override protected void onActivityResult(int code,int result,Intent data){
        super.onActivityResult(code,result,data);
        if(code==AppUpdates.INSTALL_PERMISSION)AppUpdates.permissionReturned(this);
        if(code==DevicePanel.PICK_KEY && result==RESULT_OK && data!=null && device!=null)device.readKey(data.getData());
        if(code==DevicePanel.PICK_PROFILE && result==RESULT_OK && data!=null && device!=null)device.readProfile(data.getData());
    }
}
