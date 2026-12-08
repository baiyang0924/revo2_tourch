package com.revo2.handstudio;

import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.text.InputType;
import android.view.View;
import android.widget.*;
import java.io.*;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

final class DevicePanel {
    static final int PICK_KEY=2531, PICK_PROFILE=2532;
    private final MainActivity activity;
    private final StudioStyle s;
    private final SharedPreferences prefs;
    final LinearLayout view;
    private final LinearLayout setup, login, advanced;
    private final Button discover,openFile,manual,connect,key;
    private final TextView hint,summary,sourceNote,status;
    private final EditText host,port,user,secret;
    private byte[] keyBytes;
    private Thread search;
    private int generation;
    private boolean configured,editing;
    private HandConnection.State previous;
    private String previousMessage;

    DevicePanel(MainActivity activity,LinearLayout tools){
        this.activity=activity;s=activity.style;
        prefs=activity.getSharedPreferences("endpoint",Context.MODE_PRIVATE);
        view=s.column();
        HandDiagram image=new HandDiagram(activity,true);image.pose(new double[]{20,12,3,7,18,32});
        s.add(view,s.modelStage("Revo 2","右手  /  六轴",image),0);
        setup=s.card();
        s.add(setup,s.text("配置机器人",20,s.ink,true),0);
        hint=s.text("将本机和电脑接入同一 Wi-Fi，在桌面工作台的设备页点「分享给手机」。",15,s.secondary,false);
        s.add(setup,hint,6);
        discover=s.button("一键配置",this::find);s.add(setup,discover,14);
        openFile=s.button("导入配置文件",()->pick(PICK_PROFILE));s.add(setup,openFile,6);
        login=s.card();s.add(view,login,12);

        summary=s.text("",16,s.ink,true);s.add(login,summary,0);
        sourceNote=s.text("",14,s.secondary,false);s.add(login,sourceNote,2);
        advanced=s.column();s.add(login,advanced,0);
        host=field(advanced,"机器人地址","IP 地址或主机名",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI,prefs.getString("host",""));
        user=field(advanced,"机器人账号","桌面工作台使用的账号",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS,prefs.getString("user",""));
        port=field(advanced,"端口","22",InputType.TYPE_CLASS_NUMBER,prefs.getString("port","22"));
        secret=field(login,"登录密码","输入机器人的登录密码",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD,"");
        secret.setAutofillHints(View.AUTOFILL_HINT_PASSWORD); secret.setSaveEnabled(false);
        key=s.button("使用登录密钥",()->{if(keyBytes!=null)eraseKey();else pick(PICK_KEY);});s.add(login,key,4);
        connect=s.button("连接并读取",this::connect);s.add(login,connect,8);
        manual=s.button("手动设置",()->{
            editing=!editing;
            secret.setText("");eraseKey();
            if(!editing){
                host.setText(prefs.getString("host",""));user.setText(prefs.getString("user",""));
                port.setText(prefs.getString("port","22"));
            }
            layout();
        });
        status=s.text("",15,s.secondary,false);status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        s.add(view,status,8);
        s.add(view,setup,14);s.add(view,manual,10);
        LinearLayout help=s.card();
        s.add(help,s.text("连接凭据",19,s.ink,true),0);
        s.add(help,s.text("电脑使用 Windows 已配置的 SSH 登录方式。一键配置会填入地址、账号和端口。在本机连接时，请输入机器人密码或选择已获授权的登录密钥。",15,s.secondary,false),8);
        s.add(tools,help,12);
        AppUpdates.add(activity,tools);
        configured=prefs.getBoolean("configured",false);
        if(configured)hint.setText("已载入上次的设备配置。更换机器人时可重新查找。");
        layout();
    }

    private void setStatus(String message){
        status.setText(message);
        status.setVisibility(message==null || message.isEmpty()?View.GONE:View.VISIBLE);
    }

    private void layout(){
        boolean offline=activity.connection.state()==HandConnection.State.OFFLINE;
        boolean showLogin=configured||editing||!offline;
        login.setVisibility(showLogin?View.VISIBLE:View.GONE);
        advanced.setVisibility(editing?View.VISIBLE:View.GONE);
        summary.setText(editing?"手动连接":user.getText()+" @ "+host.getText());
        sourceNote.setVisibility(sourceNote.length()>0 && !editing?View.VISIBLE:View.GONE);
        manual.setText(editing?"收起手动设置":"手动设置");
        setup.setVisibility(offline?View.VISIBLE:View.GONE);manual.setVisibility(offline?View.VISIBLE:View.GONE);
        status.setVisibility(status.length()==0?View.GONE:View.VISIBLE);
        boolean idle=offline && search==null;
        discover.setEnabled(idle);openFile.setEnabled(idle);manual.setEnabled(idle);
        s.paintButton(discover,!configured);
        secret.setEnabled(idle);key.setEnabled(idle);
        for(EditText v:new EditText[]{host,user,port})v.setEnabled(idle);
        connect.setEnabled(!offline || (idle && showLogin));s.paintButton(connect,offline);
        secret.setVisibility(offline?View.VISIBLE:View.GONE);
        ((View)secret.getTag()).setVisibility(offline?View.VISIBLE:View.GONE);
        key.setVisibility(offline?View.VISIBLE:View.GONE);
    }

    private EditText field(LinearLayout parent,String title,String placeholder,int type,String value){
        TextView label=s.text(title,14,s.secondary,true);s.add(parent,label,10);
        EditText input=new EditText(activity);input.setId(View.generateViewId());label.setLabelFor(input.getId());
        input.setTag(label);input.setSingleLine();input.setInputType(type);input.setTextColor(s.ink);
        input.setHintTextColor(s.secondary);input.setHint(placeholder);input.setText(value);
        input.setMinimumHeight(s.dp(48));input.setBackground(s.shape(s.paper,10));s.padding(input,12,5);
        s.add(parent,input,5);return input;
    }

    private void find(){
        if(search!=null)return;
        final int epoch=++generation;
        setStatus("正在查找局域网里分享的机器人配置…");
        discover.setText("正在查找…");
        search=new Thread(()->{
            List<RobotSetup.Profile> found=Collections.emptyList();String error=null;
            try{found=RobotSetup.discover(activity.getApplicationContext());}
            catch(Exception ex){error=ex instanceof IOException?ex.getMessage():"无法访问局域网，请检查 Wi-Fi。";}
            final List<RobotSetup.Profile> results=found;final String problem=error;
            activity.runOnUiThread(()->{
                if(epoch!=generation || activity.isDestroyed())return;
                search=null;discover.setText("一键配置");layout();
                if(results.isEmpty()){
                    setStatus(problem==null?"未发现分享中的工作台。可在电脑上重新点「分享给手机」，或导入 .revo 配置文件。":problem);
                }else if(results.size()==1)accept(results.get(0));
                else{
                    String[] labels=new String[results.size()];
                    for(int i=0;i<labels.length;i++)labels[i]=results.get(i).address()+"  ·  "+results.get(i).code;
                    new AlertDialog.Builder(activity).setTitle("选择与电脑核对码一致的设备").setItems(labels,(d,i)->accept(results.get(i)))
                            .setNegativeButton("取消",null).show();
                }
            });
        },"revo-device-setup");search.start();layout();
    }

    private void accept(RobotSetup.Profile p){
        eraseKey();secret.setText("");
        host.setText(p.host);user.setText(p.user);port.setText(Integer.toString(p.port));
        configured=true;editing=false;saveProfile();
        sourceNote.setText(p.code.isEmpty()?"已从文件填入地址、账号和端口。":
                "请与电脑上的核对码比对："+p.code);
        hint.setText("需要更换机器人时，可重新查找或导入其他配置。");
        status.setTextColor(s.secondary);
        setStatus("请输入这台机器人的登录密码，或选择已授权的密钥。");layout();
    }

    private void pick(int request){
        Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
        activity.startActivityForResult(intent,request);
    }

    void readProfile(Uri uri){
        if(uri==null || activity.connection.state()!=HandConnection.State.OFFLINE)return;
        try(InputStream in=activity.getContentResolver().openInputStream(uri)){accept(RobotSetup.read(in));}
        catch(Exception e){setStatus("无法导入。请选择工作台导出的 .revo 配置文件。");}
    }

    private void saveProfile(){
        prefs.edit().putString("host",host.getText().toString().trim()).putString("user",user.getText().toString().trim())
                .putString("port",port.getText().toString().trim()).putBoolean("configured",true).apply();
    }

    private void connect(){
        if(activity.connection.state()!=HandConnection.State.OFFLINE){activity.connection.disconnect();return;}
        RobotSetup.Profile p;
        try{p=new RobotSetup.Profile(host.getText().toString(),Integer.parseInt(port.getText().toString().trim()),user.getText().toString(),"");}
        catch(IllegalArgumentException e){setStatus("请检查机器人地址、账号和端口。");return;}
        if(secret.length()==0 && keyBytes==null){secret.setError("请输入登录密码，或选择已授权的密钥");secret.requestFocus();return;}
        activity.connection.connect(p.host,p.port,p.user,secret.getText().toString(),keyBytes);
        secret.setText("");eraseKey();
    }

    void update(HandConnection.State state,String message){
        if(state==HandConnection.State.CONNECTED && previous==HandConnection.State.CONNECTING){configured=true;editing=false;saveProfile();}
        if(state!=previous || !java.util.Objects.equals(previousMessage,message)){
            if(message!=null && message.contains("认证失败")){
                setStatus("已找到机器人，登录未通过。请核对机器人账号和密码。电脑使用密钥登录时，请选择已授权的密钥。");
                status.setTextColor(s.danger);
            }else{
                setStatus(state==HandConnection.State.OFFLINE && "尚未连接机器人".equals(message)?"":message);
                status.setTextColor(s.secondary);
            }
        }
        previous=state;previousMessage=message;
        connect.setText(state==HandConnection.State.OFFLINE?"连接并读取":state==HandConnection.State.CONNECTING?"取消连接":"断开连接");layout();
    }

    void readKey(Uri uri){
        if(uri==null)return;
        try(InputStream in=activity.getContentResolver().openInputStream(uri)){
            if(in==null)throw new IOException();
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();byte[] chunk=new byte[4096];
            for(int n;(n=in.read(chunk))!=-1;){
                if(bytes.size()+n>65536)throw new IOException();bytes.write(chunk,0,n);
            }
            if(bytes.size()==0)throw new IOException();
            eraseKey();keyBytes=bytes.toByteArray();key.setText("已选密钥 · 移除");
            ((TextView)secret.getTag()).setText("密钥口令");secret.setHint("未加密的密钥可留空");secret.setText("");
        }catch(Exception e){setStatus("无法读取密钥，请选择 1–64 KB 的私钥文件。");}
    }

    void eraseKey(){
        if(keyBytes!=null){Arrays.fill(keyBytes,(byte)0);keyBytes=null;}
        key.setText("使用登录密钥");((TextView)secret.getTag()).setText("登录密码");secret.setHint("输入机器人的登录密码");
    }
    void cancelSearch(){
        generation++;if(search!=null){search.interrupt();search=null;discover.setText("一键配置");layout();setStatus("");}
    }
    void leave(){cancelSearch();eraseKey();secret.setText("");}
}
