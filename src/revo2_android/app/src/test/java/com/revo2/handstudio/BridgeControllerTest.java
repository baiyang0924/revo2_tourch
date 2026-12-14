package com.revo2.handstudio;

import com.revo2.handstudio.HandConnection.State;
import org.json.*;
import org.junit.Test;
import java.io.IOException;
import static org.junit.Assert.*;

public class BridgeControllerTest {
    private double[] observed;
    private final BridgeController gate = new BridgeController((state,msg,pose,delivery) -> {
        if (delivery.consume()) observed = pose;
    }, 0);
    private JSONObject feedback(String type) throws Exception {
        return new JSONObject().put("type", type).put("unit", "percent")
            .put("axis_order", new JSONArray("[\"thumbAux\",\"thumbFlex\",\"index\",\"middle\",\"ring\",\"pinky\"]"))
            .put("positions", new JSONArray("[11,22,33,44,55,66]"));
    }
    private JSONObject ready() throws Exception {
        return feedback("ready").put("protocol", 1).put("bus", 6).put("device_id",127).put("control_mode","position_time");
    }
    private long begin() throws Exception {
        gate.arm(1);
        JSONObject stop = gate.next(2);
        assertEquals("stop", stop.getString("command"));
        return stop.getLong("recovery_id");
    }
    private void arm() throws Exception {
        gate.receive(ready(),0);
        gate.receive(feedback("positions").put("recovery_id",begin()),3);
        assertEquals(State.ARMED,gate.state());
    }
    @Test public void roundTripUsesOnlyFirstMatchingAckAndExpires() throws Exception {
        arm();
        assertEquals(-1,gate.roundTripMs(10));
        gate.setAxis(2,46,10);
        JSONObject pose=gate.next(11);
        gate.sending(pose,12);
        JSONObject ack=new JSONObject().put("type","ack").put("command","set_pose")
                .put("id",pose.getLong("id")).put("published_count",1);
        gate.receive(ack,42);
        gate.receive(ack.put("published_count",2),62);
        assertEquals(30,gate.roundTripMs(63));
        JSONObject rejected=gate.next(65);
        gate.sending(rejected,65);
        gate.receive(ack.put("id",rejected.getLong("id")).put("rejected","stale_target"),68);
        assertEquals(30,gate.roundTripMs(69));
        gate.disarm();
        gate.next(70);
        JSONObject ping=gate.next(830);
        gate.sending(ping,830);
        gate.receive(new JSONObject().put("type","ack").put("command","ping").put("id",ping.getLong("id")),840);
        assertEquals(25,gate.roundTripMs(841));
        assertEquals(-1,gate.roundTripMs(3340));
        assertEquals(State.CONNECTED,gate.state());
    }

    @Test public void openingIsReadOnlyAndNewArmNeedsMatchingReadback() throws Exception {
        gate.setAxis(0,100,0);
        assertNull(gate.next(0));
        gate.receive(ready(),0);
        gate.setPose(new double[]{1,2,3,4,5,6},0);
        assertEquals("ping",gate.next(0).getString("command"));
        long first=begin();
        gate.disarm();
        long second=begin();
        gate.receive(feedback("positions").put("recovery_id", first),3);
        assertEquals(State.ALIGNING,gate.state());
        gate.receive(feedback("positions").put("recovery_id", second),4);
        assertArrayEquals(new double[]{11,22,33,44,55,66},observed,0);
        assertEquals(State.ARMED,gate.state());
        assertNull(gate.next(25));
    }
    @Test public void latestDragWinsAndOtherAxesStartAtReadback() throws Exception {
        arm();
        gate.setAxis(2,75,10);
        JSONObject older=gate.next(10);
        gate.setAxis(2,83.5,11);
        gate.setAxis(2,84.5,12);
        assertFalse(gate.current(older));
        assertNull(gate.next(29));
        JSONObject last=gate.next(30);
        JSONArray pose=last.getJSONArray("pose");
        assertEquals(new JSONArray("[11,22,84.5,44,55,66]").toString(),pose.toString());
        gate.receive(new JSONObject().put("type","ack").put("command","set_pose")
            .put("reached",true).put("version",older.getLong("version")),31);
        assertEquals(last.getLong("version"),gate.next(50).getLong("version"));
        gate.receive(new JSONObject().put("type","ack").put("command","set_pose")
            .put("reached",true).put("version",last.getLong("version")),51);
        assertEquals("ping",gate.next(802).getString("command"));
        assertEquals(State.ARMED,gate.state());
    }
    @Test public void uiStallOrBridgeTimeoutDropsEveryOldTarget() throws Exception {
        arm();
        gate.setAxis(3,96,20);
        JSONObject old=gate.next(22);
        gate.touch(322);
        assertFalse(gate.current(old));
        JSONObject barrier=gate.next(322);
        assertEquals(State.ALIGNING,gate.state());
        gate.setAxis(1,90,323);
        gate.receive(feedback("positions").put("recovery_id",barrier.getLong("recovery_id")),340);
        assertNull(gate.next(342));
        gate.receive(new JSONObject().put("type","motion_stopped").put("version",old.getLong("version")),343);
        assertEquals(State.ARMED,gate.state());
        gate.setAxis(4,75,345);
        JSONObject fresh=gate.next(345);
        gate.receive(new JSONObject().put("type","motion_stopped").put("version",fresh.getLong("version")),355);
        assertEquals(State.ALIGNING,gate.state());
        assertEquals("stop",gate.next(355).getString("command"));
    }
    @Test public void holdAndDisconnectInvalidateACommandAlreadyBuilt() throws Exception {
        arm();
        gate.setPose(new double[]{1,2,3,4,5,6},20);
        JSONObject old=gate.next(20);
        gate.hold(21);
        assertFalse(gate.current(old));
        gate.close();
        assertNull(gate.next(900));
        gate.receive(ready(),901);
        assertEquals(State.OFFLINE,gate.state());
    }
    @Test public void readbackCannotReleaseOutputUntilForegroundConsumesIt() throws Exception {
        java.util.ArrayList<BridgeController.Delivery> pending = new java.util.ArrayList<>();
        BridgeController delayed = new BridgeController((state,msg,pose,delivery) -> pending.add(delivery), 0);
        delayed.receive(ready(),0);
        delayed.arm(1);
        JSONObject barrier = delayed.next(2);
        delayed.receive(feedback("positions").put("recovery_id",barrier.getLong("recovery_id")),3);
        assertEquals(State.ALIGNING,delayed.state());
        delayed.setPose(new double[]{2,3,4,5,6,7},4);
        delayed.setAxis(4,77,4);
        assertNull(delayed.next(4));
        assertFalse(pending.get(1).consume());
        assertTrue(pending.get(2).consume());
        assertEquals(State.ARMED,delayed.state());
        assertNull(delayed.next(5));
        delayed.holdIfMoving(6);
        assertEquals(State.ARMED,delayed.state());
        delayed.setAxis(1,53,7);
        delayed.holdIfMoving(8);
        assertEquals("stop",delayed.next(9).getString("command"));
        assertEquals(State.ALIGNING,delayed.state());
        assertFalse(pending.get(2).consume());
    }
    @Test public void distinguishRobotDriverFromHandReadTimeout() {
        for(String[] scenario:new String[][]{
            {"No hardware subscriber on /canfd_packet/tx (ROS domain 22)","驱动未就绪"},
            {"No valid right-hand response for register 901","读取超时"}}){
            IOException error=assertThrows(IOException.class,()->gate.receive(
                    new JSONObject().put("type","error").put("message",scenario[0]),1));
            assertTrue(error.getMessage().contains(scenario[1]));
            assertEquals(State.CONNECTING,gate.state());
        }
    }

    @Test public void invalidHandshakeFailsBeforeMotion() throws Exception {
        try {gate.receive(ready().put("bus",9),0); fail();} catch (IOException expected) {}
        try {gate.receive(ready().put("positions",new JSONArray("[11,22,33,44,55,101]")),1); fail();}
        catch (IOException expected) {}
        assertEquals(State.CONNECTING,gate.state());
        try {gate.next(12000); fail();} catch (IOException expected) {}
    }
}
