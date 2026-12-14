package com.revo2.handstudio;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.IOException;
import static com.revo2.handstudio.HandConnection.State;

/** The Android side of the robot_bridge.py JSONL protocol. All times are monotonic milliseconds. */
final class BridgeController {
    interface Delivery { boolean consume(); }
    interface Observer { void changed(State state, String message, double[] aligned, Delivery delivery); }
    private static final String[] AXES = {"thumbAux", "thumbFlex", "index", "middle", "ring", "pinky"};
    private final Observer observer;
    // Match the first bridge response to each actual SSH write. One pose id
    // can appear in many servo ticks. Later ticks are not new RTT samples.
    private final long[] sentId=new long[128], sentAt=new long[128];
    private double meanRtt=-1;
    private long lastSample;
    private State state = State.CONNECTING;
    private double[] target;
    private boolean moving, stopPending, baselineDelivered;
    private long revision;
    private long version, cancelledVersion, alignment, sequence, deadline, lastTouch, lastWrite = -1000, lastPose = -100;

    BridgeController(Observer observer, long now) {
        this.observer = observer;
        deadline = now + 12000;
    }

    synchronized State state() { return state == State.ARMED && !baselineDelivered ? State.ALIGNING : state; }
    synchronized long roundTripMs(long now) {
        return state==State.OFFLINE || now-lastSample>=2500 ? -1 : Math.round(meanRtt);
    }
    synchronized void sending(JSONObject packet, long now) {
        String cmd=packet.optString("command");
        if(!"set_pose".equals(cmd) && !"ping".equals(cmd))return;
        long id=packet.optLong("id",-1);
        if(id<=0)return;
        int index=(int)(id%sentId.length);
        sentId[index]=id;
        sentAt[index]=now;
    }
    private void sampleResponse(JSONObject packet, long now) {
        long id=packet.optLong("id",-1);
        if(id<=0)return;
        int index=(int)(id%sentId.length);
        if(sentId[index]!=id)return;
        sentId[index]=0;
        long elapsed=now-sentAt[index];
        if(elapsed<0 || elapsed>=2500 || packet.has("rejected"))return;
        if(!"ping".equals(packet.optString("command")) &&
                !("set_pose".equals(packet.optString("command")) && packet.has("published_count")))return;
        meanRtt=meanRtt<0 || now-lastSample>=2500 ? elapsed : meanRtt+.25*(elapsed-meanRtt);
        lastSample=now;
    }
    synchronized void waitForReady(long now) { deadline = now + 12000; }
    private void change(State next, String message, double[] pose) {
        state = next;
        baselineDelivered = false;
        long update = ++revision;
        observer.changed(next, message, pose == null ? null : pose.clone(), () -> consume(next, update));
    }
    private synchronized boolean consume(State next, long update) {
        // A fresh physical baseline only releases output after the foreground
        // consumer invalidates its old trajectory. Disarm invalidates queued deliveries.
        if (update != revision || state != next) return false;
        baselineDelivered = true;
        return true;
    }
    private void align(long now, String message) {
        stopPending = true;
        moving = false;
        alignment = ++version;
        cancelledVersion = alignment;
        deadline = now + 10000;
        change(State.ALIGNING, message, null);
    }
    synchronized void arm(long now) {
        if (state == State.CONNECTED) align(now, "正在读取手指位置");
    }
    synchronized void hold(long now) {
        if (state == State.ARMED) align(now, "已停止发送，正在读取位置");
    }
    synchronized void holdIfMoving(long now) {
        if (moving) hold(now);
    }
    synchronized void disarm() {
        if (state != State.ARMED && state != State.ALIGNING) return;
        alignment = 0;
        moving = false;
        stopPending = true;
        cancelledVersion = ++version;
        change(State.CONNECTED, "电机输出已关闭", null);
    }
    synchronized void close() {
        moving = false;
        stopPending = false;
        state = State.OFFLINE;
    }
    private boolean leaseValid(long now) {
        if (state == State.ARMED && moving && now - lastTouch > 300) {
            align(now, "控制输入暂停，正在对齐位置");
        }
        return state() == State.ARMED;
    }
    synchronized void touch(long now) {
        leaseValid(now);
        lastTouch = now;
    }
    static boolean valid(double v) { return Double.isFinite(v) && v >= 0 && v <= 100; }
    synchronized void setAxis(int axis, double value, long now) {
        if (axis < 0 || axis >= AXES.length || !valid(value) || !leaseValid(now)) return;
        if (target[axis] == value) return;
        target[axis] = value;
        moving = true;
        version++;
        lastTouch = now;
    }
    synchronized void setPose(double[] values, long now) {
        if (values == null || values.length != AXES.length || !leaseValid(now)) return;
        for (double value : values) if (!valid(value)) return;
        if (java.util.Arrays.equals(target, values)) return;
        target = values.clone();
        moving = true;
        version++;
        lastTouch = now;
    }
    synchronized JSONObject next(long now) throws JSONException, IOException {
        if ((state == State.CONNECTING || state == State.ALIGNING) && now >= deadline)
            throw new IOException("读取灵巧手位置超时，请检查设备后重新连接");
        if (state == State.OFFLINE || state == State.CONNECTING) return null;
        leaseValid(now);
        JSONObject packet = new JSONObject();
        if (stopPending) {
            stopPending = false;
            packet.put("command", "stop");
            if (alignment != 0) packet.put("recovery_id", alignment);
        } else if (moving && now - lastPose >= 20) {
            lastPose = now;
            JSONArray pose = new JSONArray();
            for (double value : target) pose.put(value);
            packet.put("command", "set_pose").put("pose", pose).put("version", version);
        } else if (now - lastWrite >= 750) {
            packet.put("command", "ping");
        } else return null;
        lastWrite = now;
        return packet.put("id", ++sequence);
    }
    // A stop or new input may cross a writer that has just built a packet.
    synchronized boolean current(JSONObject packet) {
        return state != State.OFFLINE && (!"set_pose".equals(packet.optString("command")) ||
            (moving && state == State.ARMED && packet.optLong("version") == version));
    }
    private static double[] feedback(JSONObject message) throws JSONException, IOException {
        JSONArray order = message.getJSONArray("axis_order"), values = message.getJSONArray("positions");
        if (!"percent".equals(message.optString("unit")) || order.length()!=6 || values.length()!=6)
            throw new IOException("灵巧手反馈的轴数或单位不匹配");
        double[] result = new double[6];
        for (int i=0; i<6; i++) {
            Object value = values.get(i);
            if (!AXES[i].equals(order.getString(i)) || !(value instanceof Number) ||
                    !valid(((Number)value).doubleValue())) throw new IOException("灵巧手六轴位置无效");
            result[i] = ((Number)value).doubleValue();
        }
        return result;
    }
    synchronized void receive(JSONObject message, long now) throws IOException, JSONException {
        if (state == State.OFFLINE) return;
        switch (message.optString("type")) {
            case "ready":
                if (state != State.CONNECTING || message.optInt("protocol") != 1 || message.optInt("bus") != 6 ||
                        message.optInt("device_id") != 127 || !"position_time".equals(message.optString("control_mode")))
                    throw new IOException("机器人适配器版本或右手地址不匹配");
                target = feedback(message);
                change(State.CONNECTED, "已连接，电机输出已关闭", target);
                break;
            case "positions":
                if (state == State.ALIGNING && message.optLong("recovery_id", -1) == alignment) {
                    target = feedback(message);
                    alignment = 0;
                    lastTouch = now;
                    change(State.ARMED, "已对齐当前位置，电机输出已启用", target);
                }
                break;
            case "ack":
                sampleResponse(message,now);
                if ("set_pose".equals(message.optString("command")) && message.optBoolean("reached") &&
                        message.optLong("version", -1) == version) moving = false;
                break;
            case "motion_stopped":
                long stopped = message.getLong("version");
                if (stopped < 0 || stopped > version) throw new IOException("机器人响应的控制序号无效");
                if (state == State.ARMED && stopped > cancelledVersion) align(now, "已保持最后姿态，正在读取位置");
                break;
            case "error":
                String reason = message.optString("message").toLowerCase(java.util.Locale.ROOT);
                if(reason.contains("no hardware subscriber"))
                    throw new IOException("已登录机器人，但右手 CAN FD 驱动未就绪。请检查机器人运行状态后重连。");
                if(reason.contains("no valid right-hand response"))
                    throw new IOException("机器人已连接，但右手位置读取超时。请检查右手供电和总线连接。");
                throw new IOException(reason.contains("another") || reason.contains("lock") ||
                    reason.contains("resource temporarily unavailable")
                    ? "灵巧手正被其他工作台使用，请先断开原有连接" : "机器人适配器报错，请检查右手驱动与 ROS 环境");
            default: // Timing reports are informational.
        }
    }
}
