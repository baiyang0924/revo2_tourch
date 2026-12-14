package com.revo2.handstudio;

import com.jcraft.jsch.*;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Locale;
import java.util.concurrent.TimeUnit;

/** One authenticated SSH session deploys and runs the same right-hand adapter as the desktop. */
final class SshBridge {
    private final JSch client = new JSch();
    private volatile Session session;
    private volatile boolean cancelled;
    private static final String ENV = "source /opt/ros/humble/setup.bash && source /opt/bxi/bxi_ros2_pkg/setup.bash && " +
        "export ROS_DOMAIN_ID=22 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp PYTHONIOENCODING=utf-8 && " +
        "export CYCLONEDDS_URI='<CycloneDDS><Domain Id=\"any\"><General><Interfaces><NetworkInterface " +
        "name=\"lo\" multicast=\"true\"/></Interfaces><AllowMulticast>true</AllowMulticast></General></Domain></CycloneDDS>' && ";

    static long now() { return TimeUnit.NANOSECONDS.toMillis(System.nanoTime()); }
    void cancel() {
        cancelled = true;
        Session open = session;
        if (open != null) new Thread(open::disconnect, "hand-disconnect").start();
    }
    private void check() throws IOException {
        if (cancelled) throw new IOException("连接已关闭");
    }
    private static String path(byte[] source) throws Exception {
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(source);
        StringBuilder token = new StringBuilder();
        for (int i=0; i<8; i++) token.append(String.format(Locale.ROOT, "%02x", digest[i]));
        return "~/.hand_workbench/bridge_" + token + ".py";
    }
    private ChannelExec exec(String command) throws Exception {
        check();
        ChannelExec channel = (ChannelExec) session.openChannel("exec");
        channel.setCommand(command);
        return channel;
    }
    private void deploy(byte[] source, String remote) throws Exception {
        String script = "umask 077; mkdir -p ~/.hand_workbench && stage=$(mktemp ~/.hand_workbench/deploy.XXXXXXXX) && " +
            "trap 'rm -f \"$stage\"' EXIT && cat > \"$stage\" && mv -f \"$stage\" " + remote;
        ChannelExec channel = exec(script);
        try {
            channel.setInputStream(new ByteArrayInputStream(source));
            channel.connect(8000);
            long until = now() + 15000;
            while (!channel.isClosed() && now() < until) { check(); Thread.sleep(20); }
            if (!channel.isClosed() || channel.getExitStatus() != 0)
                throw new IOException("无法部署机器人适配器，请检查机器人账户的目录权限");
        } finally { channel.disconnect(); }
    }
    void run(String host, int port, String user, byte[] secret, byte[] key, HostKeyRepository trust,
             byte[] source, BridgeController protocol) throws Exception {
        try {
            client.setHostKeyRepository(trust);
            if (key != null) client.addIdentity("handstudio", key, null, secret.length == 0 ? null : secret);
            session = client.getSession(user, host, port);
            check();
            session.setConfig("StrictHostKeyChecking", "yes");
            session.setConfig("PreferredAuthentications", key == null ? "password" : "publickey");
            if (key == null) session.setPassword(secret);
            session.setServerAliveInterval(2000);
            session.setServerAliveCountMax(2);
            session.connect(10000);
            Arrays.fill(secret, (byte)0);
            if (key != null) Arrays.fill(key, (byte)0);
            String remote = path(source);
            deploy(source, remote);
            String script = ENV + "exec python3 -u " + remote;
            ChannelExec channel = exec("bash -c '" + script.replace("'", "'\\''") + "'");
            try (InputStream input = channel.getInputStream(); OutputStream output = channel.getOutputStream()) {
                channel.connect(8000);
                protocol.waitForReady(now());
                pump(channel, input, output, protocol);
            } finally { channel.disconnect(); }
        } finally {
            if (session != null) session.disconnect();
            client.removeAllIdentity();
            Arrays.fill(secret, (byte)0);
            if (key != null) Arrays.fill(key, (byte)0);
        }
    }
    private void pump(ChannelExec channel, InputStream input, OutputStream output, BridgeController protocol) throws Exception {
        byte[] chunk = new byte[4096];
        ByteArrayOutputStream line = new ByteArrayOutputStream();
        long lastReceived = now();
        while (!cancelled) {
            int available = input.available();
            if (available > 0) {
                int size = input.read(chunk, 0, Math.min(chunk.length, available));
                if (size < 0) break;
                for (int i=0; i<size; i++) {
                    if (chunk[i] != '\n') {
                        if (line.size() >= 32768) throw new IOException("机器人消息长度异常");
                        line.write(chunk[i]);
                    } else {
                        String text = new String(line.toByteArray(), StandardCharsets.UTF_8).trim();
                        line.reset();
                        // ROS setup may print a shell banner. Only JSON objects belong to the protocol.
                        if (text.startsWith("{")) {
                            protocol.receive(new JSONObject(text), now());
                            lastReceived = now();
                        }
                    }
                }
            } else if (channel.isClosed() || !session.isConnected()) break;
            long time = now();
            if (protocol.state() != HandConnection.State.CONNECTING && time - lastReceived > 5000)
                throw new IOException("机器人心跳超时，已关闭电机输出");
            JSONObject command = protocol.next(time);
            if (!cancelled && command != null) {
                byte[] lineBytes=(command+"\n").getBytes(StandardCharsets.UTF_8);
                if (cancelled || !protocol.current(command)) continue;
                protocol.sending(command,now());
                output.write(lineBytes);
                output.flush();
            }
            if (available <= chunk.length) Thread.sleep(5);
        }
        if (!cancelled) throw new IOException("机器人连接已中断，请检查网络及适配器");
    }
}
