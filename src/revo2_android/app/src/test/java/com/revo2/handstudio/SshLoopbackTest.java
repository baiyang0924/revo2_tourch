package com.revo2.handstudio;

import com.jcraft.jsch.JSch;
import org.junit.Assume;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import static org.junit.Assert.*;

/** Optional full-stack test. Set REVO_TEST_PYTHON to a Python with paramiko and cryptography. */
public class SshLoopbackTest {
    @Rule public TemporaryFolder temporary = new TemporaryFolder();

    @Test public void passwordAndRsaHost() throws Exception { exercise("password"); }
    @Test public void encryptedOpenSshEd25519IdentityAndHost() throws Exception { exercise("ed25519"); }

    private static Path adapter() throws FileNotFoundException {
        Path p = Paths.get("").toAbsolutePath();
        while (p != null) {
            Path source = p.resolve("revo2_robot_workbench/robot_bridge.py");
            if (Files.isRegularFile(source)) return source;
            p = p.getParent();
        }
        throw new FileNotFoundException("revo2_robot_workbench/robot_bridge.py");
    }
    private static void await(BridgeController gate, HandConnection.State state,
                              AtomicReference<Throwable> failure) throws Exception {
        long end = SshBridge.now() + 18000;
        while (gate.state() != state && SshBridge.now() < end) {
            if (failure.get() != null) throw new AssertionError(failure.get());
            Thread.sleep(10);
        }
        assertEquals(state, gate.state());
    }
    private void exercise(String mode) throws Exception {
        String python = System.getenv("REVO_TEST_PYTHON");
        Assume.assumeTrue("Set REVO_TEST_PYTHON to enable the localhost SSH peer", python != null && !python.isEmpty());
        Path folder = temporary.getRoot().toPath(), script = folder.resolve("server.py"), source = adapter();
        try (InputStream in = getClass().getResourceAsStream("/ssh_robot_double.py")) {
            assertNotNull(in);
            Files.copy(in, script);
        }
        Path log = folder.resolve("peer.log"), portFile = folder.resolve("port");
        Process peer = new ProcessBuilder(python, "-B", script.toString(), folder.toString(), source.toString(), mode)
                .redirectErrorStream(true).redirectOutput(log.toFile()).start();
        SshBridge bridge = new SshBridge();
        BridgeController gate = new BridgeController((state,msg,pose,delivery) -> delivery.consume(), SshBridge.now());
        AtomicReference<Throwable> failure = new AtomicReference<>();
        Thread io = null;
        try {
            long end = SshBridge.now() + 15000;
            while (!Files.exists(portFile) && peer.isAlive() && SshBridge.now() < end) Thread.sleep(10);
            assertTrue(new String(Files.readAllBytes(log),StandardCharsets.UTF_8),Files.exists(portFile));
            int port = Integer.parseInt(new String(Files.readAllBytes(portFile),StandardCharsets.US_ASCII));
            byte[] identity = mode.equals("ed25519") ? Files.readAllBytes(folder.resolve("identity")) : null;
            JSch trust = new JSch();
            trust.setKnownHosts(folder.resolve("known_hosts").toString());
            io = new Thread(() -> {
                try {
                    bridge.run("127.0.0.1", port, "tester", "test-only".getBytes(StandardCharsets.US_ASCII),
                            identity, trust.getHostKeyRepository(), Files.readAllBytes(source), gate);
                } catch (Throwable e) { failure.set(e); }
            });
            io.start();
            await(gate, HandConnection.State.CONNECTED, failure);
            gate.arm(SshBridge.now());
            await(gate, HandConnection.State.ARMED, failure);
            gate.setAxis(2,54,SshBridge.now());
            for (int i=0; i<35; i++) { gate.touch(SshBridge.now()); Thread.sleep(30); }
            gate.hold(SshBridge.now());
            await(gate, HandConnection.State.ARMED, failure);
            gate.disarm();
            bridge.cancel();
            assertTrue(peer.waitFor(6,TimeUnit.SECONDS));
            assertEquals(new String(Files.readAllBytes(log),StandardCharsets.UTF_8),0,peer.exitValue());
        } finally {
            gate.close();
            bridge.cancel();
            if (io != null) io.join(3000);
            if (peer.isAlive()) peer.destroyForcibly().waitFor(3,TimeUnit.SECONDS);
        }
    }
}
