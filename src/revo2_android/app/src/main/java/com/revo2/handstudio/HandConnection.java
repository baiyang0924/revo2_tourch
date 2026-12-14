package com.revo2.handstudio;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import com.jcraft.jsch.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Base64;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** Activity-owned foreground control session. Callbacks always run on the main looper. */
public final class HandConnection {
    public enum State { OFFLINE, CONNECTING, CONNECTED, ALIGNING, ARMED }
    public interface TrustDecision { void answer(boolean trust); }
    public interface Listener {
        void onState(State state, String message, double[] alignedPose);
        void onHostKey(String host, String sha256, TrustDecision decision);
    }
    private final Context app;
    private final SharedPreferences pins;
    private final Listener listener;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile Run active;
    private static final class Run {
        final SshBridge bridge = new SshBridge();
        BridgeController control;
        volatile String trustError;
    }

    public HandConnection(Context context, Listener listener) {
        app = context.getApplicationContext();
        pins = app.getSharedPreferences("ssh_host_keys", Context.MODE_PRIVATE);
        this.listener = listener;
    }
    public State state() {
        Run run = active;
        return run == null ? State.OFFLINE : run.control.state();
    }
    public long roundTripMs() {
        Run run=active;
        return run==null ? -1 : run.control.roundTripMs(SshBridge.now());
    }
    public void connect(String host, int port, String user, String password, byte[] privateKey) {
        if (active != null) return;
        String address = host == null ? "" : host.trim().toLowerCase(Locale.ROOT);
        if (address.startsWith("[") && address.endsWith("]")) address = address.substring(1, address.length()-1);
        String login = user == null ? "" : user.trim();
        if (!address.matches("[a-z0-9:][a-z0-9.:-]{0,252}") || port<1 || port>65535 ||
                !login.matches("[a-zA-Z_][a-zA-Z0-9_-]{0,63}")) {
            listener.onState(State.OFFLINE, "请检查机器人地址、SSH 端口和用户名", null);
            return;
        }
        if (privateKey != null && (privateKey.length == 0 || privateKey.length > 65536)) {
            listener.onState(State.OFFLINE, "请选择不超过 64 KB 的 SSH 私钥", null);
            return;
        }
        String hostName = address;
        Run run = new Run();
        run.control = new BridgeController((state, message, pose, delivery) -> main.post(() -> {
            if (active == run && delivery.consume()) listener.onState(state, message, pose);
        }), SshBridge.now());
        active = run;
        byte[] secret = (password == null ? "" : password).getBytes(StandardCharsets.UTF_8);
        byte[] key = privateKey == null ? null : privateKey.clone();
        listener.onState(State.CONNECTING, "正在连接机器人", null);
        new Thread(() -> {
            String result = "已断开连接";
            try (InputStream asset = app.getAssets().open("robot_bridge.py")) {
                ByteArrayOutputStream source = new ByteArrayOutputStream();
                byte[] buffer = new byte[4096];
                for (int n; (n = asset.read(buffer)) >= 0;) source.write(buffer, 0, n);
                if (active == run) run.bridge.run(hostName, port, login, secret, key,
                    new PinnedHost(run, hostName, port), source.toByteArray(), run.control);
            } catch (Exception failure) {
                result = run.trustError != null ? run.trustError : explain(failure);
            } finally {
                Arrays.fill(secret, (byte)0);
                if (key != null) Arrays.fill(key, (byte)0);
                run.control.close();
                final String message = result;
                main.post(() -> {
                    if (active == run) {
                        active = null;
                        listener.onState(State.OFFLINE, message, null);
                    }
                });
            }
        }, "hand-ssh").start();
    }
    public void disconnect() {
        Run run = active;
        if (run == null) return;
        active = null;
        run.control.close();
        run.bridge.cancel(); // SSH EOF immediately drops every pending robot-side target.
        listener.onState(State.OFFLINE, "已断开，保持最后下发的姿态", null);
    }
    public void arm() { Run run = active; if (run != null) run.control.arm(SshBridge.now()); }
    public void disarm() { Run run = active; if (run != null) run.control.disarm(); }
    public void hold() { Run run = active; if (run != null) run.control.hold(SshBridge.now()); }
    public void holdIfMoving() { Run run = active; if (run != null) run.control.holdIfMoving(SshBridge.now()); }
    public void setAxis(int axis, double percent) {
        Run run = active; if (run != null) run.control.setAxis(axis, percent, SshBridge.now());
    }
    public void setPose(double[] pose) {
        Run run = active; if (run != null) run.control.setPose(pose, SshBridge.now());
    }
    public void touch() { Run run = active; if (run != null) run.control.touch(SshBridge.now()); }

    private static String explain(Exception failure) {
        if (failure instanceof UnknownHostException || failure instanceof ConnectException || failure instanceof SocketTimeoutException)
            return "无法连接机器人，请检查局域网、地址和 SSH 端口";
        if (failure instanceof JSchException) {
            String text = String.valueOf(failure.getMessage()).toLowerCase(Locale.ROOT);
            if (text.contains("auth") || text.contains("privatekey") || text.contains("private key"))
                return "SSH 认证失败，请检查用户名、密码或私钥口令";
            if (text.contains("negotiation") || text.contains("algorithm"))
                return "SSH 加密算法不兼容，请检查机器人 SSH 配置";
            return "SSH 连接失败，请检查网络和机器人 SSH 服务";
        }
        if (failure instanceof IOException && failure.getMessage() != null &&
                failure.getMessage().matches("^[\\p{IsHan}].*")) return failure.getMessage();
        return "机器人连接中断或协议无效，请检查适配器后重试";
    }

    private final class PinnedHost implements HostKeyRepository {
        private final Run run;
        private final String endpoint;
        PinnedHost(Run run, String host, int port) {
            this.run = run;
            this.endpoint = "[" + host + "]:" + port;
        }
        @Override public int check(String host, byte[] key) {
            try {
                String saved = pins.getString(endpoint, null);
                if (saved != null) {
                    if (MessageDigest.isEqual(Base64.getDecoder().decode(saved), key)) return OK;
                    run.trustError = "SSH 主机指纹已改变，连接已中止，请核实机器人身份";
                    return CHANGED;
                }
                String fingerprint = "SHA256:" + Base64.getEncoder().withoutPadding().encodeToString(
                    MessageDigest.getInstance("SHA-256").digest(key));
                CountDownLatch response = new CountDownLatch(1);
                boolean[] approved = {false};
                main.post(() -> {
                    if (active == run) listener.onHostKey(endpoint, fingerprint, trust -> {
                        if (response.getCount() != 0) {
                            approved[0] = trust;
                            response.countDown();
                        }
                    });
                });
                long end = SshBridge.now() + 60000;
                while (active == run && SshBridge.now() < end && !response.await(150, TimeUnit.MILLISECONDS)) { }
                if (active != run || response.getCount() != 0 || !approved[0]) {
                    run.trustError = "未确认主机指纹，连接已取消";
                    return NOT_INCLUDED;
                }
                if (!pins.edit().putString(endpoint, Base64.getEncoder().encodeToString(key)).commit()) {
                    run.trustError = "无法保存 SSH 主机指纹";
                    return NOT_INCLUDED;
                }
                return OK;
            } catch (Exception ignored) {
                run.trustError = "无法验证 SSH 主机指纹";
                return NOT_INCLUDED;
            }
        }
        @Override public HostKey[] getHostKey(String host, String type) {
            String saved = pins.getString(endpoint, null);
            if (saved != null) {
                try {
                    HostKey key = new HostKey(host == null ? endpoint : host, Base64.getDecoder().decode(saved));
                    if (type == null || key.getType().equals(type)) return new HostKey[]{key};
                } catch (Exception ignored) { }
            }
            return new HostKey[0];
        }
        @Override public HostKey[] getHostKey() { return getHostKey(null, null); }
        @Override public String getKnownHostsRepositoryID() { return "Hand Studio"; }
        @Override public void add(HostKey hostKey, UserInfo userInfo) { }
        @Override public void remove(String host, String type) { }
        @Override public void remove(String host, String type, byte[] key) { }
    }
}
