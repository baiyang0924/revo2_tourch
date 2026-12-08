package com.revo2.handstudio;

import android.content.Context;
import android.net.*;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

final class RobotSetup {
    static final String TYPE="studio.revo2.endpoint.v1";
    static final int PORT=41952;

    static final class Profile {
        final String host,user,code;
        final int port;
        Profile(String host,int port,String user,String code){
            this.host=host.trim();this.user=user.trim();this.port=port;this.code=code;
            if(!this.host.matches("[A-Za-z0-9][A-Za-z0-9.:-]{0,252}") ||
                    !this.user.matches("[A-Za-z_][A-Za-z0-9_-]{0,63}") || port<1 || port>65535)
                throw new IllegalArgumentException("配置中的地址、账号或端口无效");
        }
        String address(){return user+" @ "+host+"  ·  "+port;}
    }

    static Profile parse(String text,String nonce) throws Exception {
        if(text.length()>4096)throw new IOException("配置文件过大");
        JSONObject v=new JSONObject(text);
        if(!TYPE.equals(v.opt("type")) || !(v.opt("host") instanceof String) ||
                !(v.opt("user") instanceof String) || !(v.opt("port") instanceof Integer))throw new IOException("请选择桌面工作台导出的 .revo 文件");
        String code="";
        if(nonce!=null){
            code=v.getString("code");
            if(!nonce.equals(v.getString("nonce")) || !code.matches("[0-9]{4}"))throw new IOException("配置响应无效");
        }
        return new Profile(v.getString("host"),v.getInt("port"),v.getString("user"),code);
    }

    static Profile read(InputStream in) throws Exception {
        if(in==null)throw new IOException("配置文件不可读");
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        byte[] chunk=new byte[512];
        for(int n;(n=in.read(chunk))!=-1;){
            if(bytes.size()+n>4096)throw new IOException("请选择桌面工作台的配置文件");
            bytes.write(chunk,0,n);
        }
        return parse(new String(bytes.toByteArray(),StandardCharsets.UTF_8),null);
    }

    static List<Profile> discover(Context context) throws IOException {
        ConnectivityManager cm=(ConnectivityManager)context.getSystemService(Context.CONNECTIVITY_SERVICE);
        Network lan=null;
        for(Network n:cm.getAllNetworks()){
            NetworkCapabilities cap=cm.getNetworkCapabilities(n);
            if(cap!=null && (cap.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
                    cap.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))){lan=n;break;}
        }
        if(lan==null)throw new IOException("请让手机连接与工作台相同的 Wi-Fi，再点一键配置。");
        Set<InetAddress> addresses=new LinkedHashSet<>();
        addresses.add(InetAddress.getByName("255.255.255.255"));
        LinkProperties links=cm.getLinkProperties(lan);
        if(links!=null && links.getInterfaceName()!=null){
            NetworkInterface nic=NetworkInterface.getByName(links.getInterfaceName());
            if(nic!=null) for(InterfaceAddress a:nic.getInterfaceAddresses()){
                if(a.getBroadcast()!=null)addresses.add(a.getBroadcast());
            }
        }
        try(DatagramSocket socket=new DatagramSocket()){
            lan.bindSocket(socket);
            return query(socket,addresses,PORT,1800);
        }
    }

    static List<Profile> query(DatagramSocket sock,Set<InetAddress> addresses,int port,long duration) throws IOException {
        String nonce=UUID.randomUUID().toString().replace("-","");
        byte[] query=("REVO2-CONFIG/1 "+nonce).getBytes(StandardCharsets.US_ASCII);
        Map<String,Profile> found=new LinkedHashMap<>();
        sock.setBroadcast(true);sock.setSoTimeout(190);
        long start=now(), next=start;
        byte[] buf=new byte[4096];
        while(now()-start<duration && !Thread.currentThread().isInterrupted()){
            long now=now();
            if(now>=next){
                boolean sent=false;
                for(InetAddress group:addresses){
                    try{sock.send(new DatagramPacket(query,query.length,group,port));sent=true;}
                    catch(IOException ignored){/* A network may reject limited broadcasts. */}
                }
                if(!sent)throw new IOException("此 Wi-Fi 无法发现设备，可以导入配置文件。");
                next=now+650;
            }
            DatagramPacket packet=new DatagramPacket(buf,buf.length);
            try{sock.receive(packet);}catch(SocketTimeoutException e){continue;}
            try{
                Profile p=parse(new String(buf,0,packet.getLength(),StandardCharsets.UTF_8),nonce);
                if(found.size()<16)found.put(p.address()+"/"+p.code,p);
            }catch(Exception ignored){/* Unrelated LAN traffic. */}
        }
        return new ArrayList<>(found.values());
    }
    private static long now(){return java.util.concurrent.TimeUnit.NANOSECONDS.toMillis(System.nanoTime());}
}
