package com.revo2.handstudio;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.text.InputType;
import android.view.View;
import android.widget.*;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.Arrays;

final class DevicePanel {
    static final int PICK_KEY=2531;
    private final MainActivity activity;
    private final StudioStyle s;
    private final SharedPreferences settings;
    private final EditText host,port,user,secret;
    private final Button connect,key;
    private final TextView status;
    private byte[] keyBytes;
    final LinearLayout view;

    DevicePanel(MainActivity hostActivity) {
        activity=hostActivity; s=activity.style;
        settings=activity.getSharedPreferences("endpoint",Context.MODE_PRIVATE);
        view=s.card();
        s.add(view,s.text("将手机接入机器人所在的局域网。",15,s.secondary,false),0);
        host=field("机器人地址","IP 地址或主机名",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI,"host","");
        port=field("SSH 端口","22",InputType.TYPE_CLASS_NUMBER,"port","22");
        user=field("SSH 用户名","机器人账户",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS,"user","");
        secret=field("密码或私钥口令","仅用于本次连接",InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD,null,"");
        secret.setSaveEnabled(false);
        key=s.button("选择 SSH 私钥（可选）",()->{
            if(keyBytes!=null){eraseKey();return;}
            Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
            activity.startActivityForResult(intent,PICK_KEY);
        });
        s.add(view,key,8);
        connect=s.button("连接并读取",()->{
            if(activity.connection.state()!=HandConnection.State.OFFLINE){activity.connection.disconnect();return;}
            int number;
            try{number=Integer.parseInt(port.getText().toString().trim());}
            catch(NumberFormatException e){port.setError("请输入 1–65535 的端口号");return;}
            String address=host.getText().toString().trim(), login=user.getText().toString().trim();
            if(address.isEmpty()){host.setError("请输入机器人地址");return;}
            if(login.isEmpty()){user.setError("请输入 SSH 用户名");return;}
            settings.edit().putString("host",address).putString("user",login).putString("port",String.valueOf(number)).apply();
            activity.connection.connect(address,number,login,secret.getText().toString(),keyBytes);
            secret.setText(""); eraseKey();
        });
        s.add(view,connect,12);
        status=s.text("",15,s.secondary,false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        s.add(view,status,10);
    }

    private EditText field(String label,String hint,int type,String pref,String fallback){
        TextView caption=s.text(label,15,s.ink,true);s.add(view,caption,12);
        EditText input=new EditText(activity);input.setId(View.generateViewId());caption.setLabelFor(input.getId());
        input.setSingleLine();input.setInputType(type);input.setTextColor(s.ink);
        input.setHintTextColor(s.secondary);input.setHint(hint);input.setMinimumHeight(s.dp(48));
        if(pref!=null)input.setText(settings.getString(pref,fallback));
        s.add(view,input,0);return input;
    }

    void update(HandConnection.State state,String message){
        status.setText(message);
        boolean offline=state==HandConnection.State.OFFLINE;
        for(View v:new View[]{host,port,user,secret,key})v.setEnabled(offline);
        connect.setText(offline?"连接并读取":state==HandConnection.State.CONNECTING?"取消连接":"断开连接");
        s.paintButton(connect,offline);
    }

    void readKey(Uri uri){
        if(uri==null)return;
        try(InputStream in=activity.getContentResolver().openInputStream(uri)){
            if(in==null)throw new IllegalArgumentException();
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            byte[] chunk=new byte[4096];
            for(int n;(n=in.read(chunk))!=-1;){
                if(bytes.size()+n>65536)throw new IllegalArgumentException();
                bytes.write(chunk,0,n);
            }
            if(bytes.size()==0)throw new IllegalArgumentException();
            eraseKey();
            keyBytes=bytes.toByteArray();key.setText("已选私钥 · 移除");
        }catch(Exception e){status.setText("无法读取私钥，请选择 1–64 KB 的密钥文件。");}
    }

    void eraseKey(){
        if(keyBytes!=null){Arrays.fill(keyBytes,(byte)0);keyBytes=null;}
        key.setText("选择 SSH 私钥（可选）");
    }
}
