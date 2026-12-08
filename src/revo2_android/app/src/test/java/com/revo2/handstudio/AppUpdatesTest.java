package com.revo2.handstudio;

import org.json.JSONObject;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import java.io.*;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.concurrent.CancellationException;
import static org.junit.Assert.*;

public class AppUpdatesTest {
    @Rule public final TemporaryFolder tmp = new TemporaryFolder();
    private final byte[] payload = {20,21,22,23,24,25,26,27,28,29};
    private UpdateSource.Release sample() throws Exception {
        File original=tmp.newFile(); Files.write(original.toPath(),payload);
        return new UpdateSource.Release(new JSONObject().put("package","com.revo2.handstudio")
                .put("version","1.4.0").put("versionCode",6).put("size",payload.length)
                .put("sha256",UpdateSource.digest(original)).toString());
    }
    private static HttpURLConnection reply(int status, String range, byte[] data) throws IOException {
        return new HttpURLConnection(new URL("https://example.org")) {
            public int getResponseCode() { return status; }
            public String getHeaderField(String key) { return "Content-Range".equals(key) ? range : null; }
            public InputStream getInputStream() { return new ByteArrayInputStream(data); }
            public void connect() {}
            public void disconnect() {}
            public boolean usingProxy() { return false; }
        };
    }
    private static class Progress implements UpdateSource.Transfer {
        boolean paused;
        public boolean cancelled() { return paused; }
        public void progress(long bytes, int route) {}
    }
    @Test public void manifestPinsPackageAndDerivesItsReleaseUrl() throws Exception {
        UpdateSource.Release r=sample();
        assertEquals(r.digest,new UpdateSource.Release(r.manifest).digest);
        assertEquals("https://github.com/baiyang0924/revo2_tourch/releases/download/android-v1.4.0/Revo2-HandStudio-1.4.0.apk",r.apkUrl());
        for (String[] pair : new String[][]{{"version","../bad"},{"package","another.app"},{"sha256","invalid"},{"versionCode","6"}}) {
            String bad=new JSONObject(r.manifest).put(pair[0],pair[1]).toString();
            assertThrows(Exception.class,() -> new UpdateSource.Release(bad));
        }
    }
    @Test public void interruptFirstMirrorAndResumeUsingSecondMirrorWithoutGithubAccess() throws Exception {
        File part=tmp.newFile();
        int[] calls={0};
        UpdateSource.download(sample(),part,new Progress(),(url,at) -> {
            if (++calls[0]==1) {
                assertEquals(0,at); assertTrue(url.startsWith(UpdateSource.ROUTES[0]));
                return reply(200,null,Arrays.copyOf(payload,4));
            }
            assertEquals(4,at); assertTrue(url.startsWith(UpdateSource.ROUTES[1]));
            return reply(206,"bytes 4-9/10",Arrays.copyOfRange(payload,4,10));
        });
        assertEquals(2,calls[0]);
        assertArrayEquals(payload,Files.readAllBytes(part.toPath()));
    }
    @Test public void invalidRangeIsRejectedAndFullReplyReplacesPartial() throws Exception {
        File part=tmp.newFile(); Files.write(part.toPath(),Arrays.copyOf(payload,3));
        int[] calls={0};
        UpdateSource.download(sample(),part,new Progress(),(url,at) -> ++calls[0]==1
                ? reply(206,"bytes 0-9/10",payload) : reply(200,null,payload));
        assertEquals(2,calls[0]); assertArrayEquals(payload,Files.readAllBytes(part.toPath()));
    }
    @Test public void corruptDownloadCannotBecomeAnInstallableFile() throws Exception {
        File part=tmp.newFile(); UpdateSource.Release r=sample();
        assertThrows(IOException.class,() -> UpdateSource.download(r,part,new Progress(),
                (url,at) -> reply(200,null,new byte[payload.length])));
        assertFalse(part.exists());
    }
    @Test public void badPrefixRestartsSameRouteAndPauseCanResume() throws Exception {
        File part=tmp.newFile(); Files.write(part.toPath(),new byte[3]);
        Progress paused=new Progress(); paused.paused=true;
        UpdateSource.Release r=sample();
        assertThrows(CancellationException.class,() -> UpdateSource.download(r,part,paused,
                (url,at) -> {throw new AssertionError("paused download contacted a server");}));
        assertEquals(3,part.length());
        int[] calls={0};
        UpdateSource.download(r,part,new Progress(),(url,at) -> {
            assertTrue(url.startsWith(UpdateSource.ROUTES[0]));
            return ++calls[0]==1 ? reply(206,"bytes 3-9/10",Arrays.copyOfRange(payload,3,10)) : reply(200,null,payload);
        });
        assertArrayEquals(payload,Files.readAllBytes(part.toPath())); assertEquals(2,calls[0]);
    }
}
