package com.revo2.handstudio;

import org.junit.Test;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.FutureTask;
import static org.junit.Assert.*;

public class RobotSetupTest {
    private JSONObject profile() throws Exception {
        return new JSONObject().put("type",RobotSetup.TYPE).put("host","192.0.2.8").put("port",2222).put("user","operator");
    }
    @Test public void readsAFileWithoutStartingAuthentication() throws Exception {
        RobotSetup.Profile p=RobotSetup.read(new ByteArrayInputStream(profile().toString().getBytes(StandardCharsets.UTF_8)));
        assertEquals("192.0.2.8",p.host);assertEquals(2222,p.port);assertEquals("operator",p.user);
        assertThrows(Exception.class,()->RobotSetup.read(new ByteArrayInputStream(new byte[4097])));
        assertThrows(Exception.class,()->RobotSetup.parse(profile().put("port",0).toString(),null));
        assertThrows(Exception.class,()->RobotSetup.parse(profile().put("user","bad account").toString(),null));
        assertThrows(Exception.class,()->RobotSetup.parse(profile().put("port",22.7).toString(),null));
        assertThrows(Exception.class,()->RobotSetup.parse(profile().put("port","22").toString(),null));
    }
    @Test public void discoversOnlyRepliesForThisQueryAndDeduplicates() throws Exception {
        InetAddress local=InetAddress.getByName("127.0.0.1");
        try(DatagramSocket server=new DatagramSocket(0,local);DatagramSocket phone=new DatagramSocket(0,local)){
            server.setSoTimeout(2000);
            FutureTask<Void> responder=new FutureTask<>(()->{
                byte[] data=new byte[256];DatagramPacket req=new DatagramPacket(data,data.length);
                server.receive(req);String line=new String(data,0,req.getLength(),StandardCharsets.US_ASCII);
                assertTrue(line.matches("REVO2-CONFIG/1 [a-f0-9]{32}"));
                String nonce=line.substring(line.indexOf(' ')+1);
                for(String token:new String[]{"unrelated",nonce,nonce}){
                    byte[] payload=profile().put("nonce",token).put("code","0123").toString().getBytes(StandardCharsets.UTF_8);
                    server.send(new DatagramPacket(payload,payload.length,req.getSocketAddress()));
                }
                return null;
            });
            new Thread(responder).start();
            List<RobotSetup.Profile> found=RobotSetup.query(phone,Collections.singleton(local),server.getLocalPort(),450);
            responder.get();assertEquals(1,found.size());assertEquals("0123",found.get(0).code);
            assertTrue(RobotSetup.query(phone,Collections.singleton(local),server.getLocalPort(),220).isEmpty());
        }
    }
}
