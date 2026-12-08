package com.revo2.handstudio;

import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.EOFException;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Locale;
import java.util.concurrent.CancellationException;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** All routes address the same public release. The manifest cannot supply executable URLs. */
final class UpdateSource {
    static final String REPO = "baiyang0924/revo2_tourch";
    static final String[] ROUTES = {"https://ghfast.top/", "https://gh-proxy.com/", ""};
    private static final String CHANNEL = "https://raw.githubusercontent.com/" + REPO + "/android-updates/latest.json";
    private static final Pattern RANGE = Pattern.compile("bytes (\\d+)-(\\d+)/(\\d+)");
    private static final int BUFFER = 64 * 1024;

    static final class Release {
        final String version, digest, manifest;
        final int code;
        final long size;
        Release(String json) throws Exception {
            manifest = json;
            JSONObject m = new JSONObject(json);
            if (!"com.revo2.handstudio".equals(m.get("package")) || !(m.get("versionCode") instanceof Integer)
                    || (!(m.get("size") instanceof Integer) && !(m.get("size") instanceof Long))) throw new IOException("版本信息无效");
            version = m.getString("version");
            code = m.getInt("versionCode");
            size = m.getLong("size");
            digest = m.getString("sha256");
            if (!version.matches("[0-9]{1,6}\\.[0-9]{1,6}\\.[0-9]{1,6}") || code < 1 ||
                    size <= 0 || size > 256L * 1024 * 1024 || !digest.matches("[0-9a-f]{64}"))
                throw new IOException("版本信息无效");
        }
        String apkUrl() {
            return "https://github.com/" + REPO + "/releases/download/android-v" + version
                    + "/Revo2-HandStudio-" + version + ".apk";
        }

    }

    static HttpURLConnection open(String address, long offset) throws IOException {
        URL url = new URL(address);
        for (int hop = 0; hop < 8; hop++) {
            if (!"https".equals(url.getProtocol()) || url.getUserInfo() != null) throw new IOException("下载地址无效");
            HttpURLConnection c = (HttpURLConnection)url.openConnection();
            c.setConnectTimeout(5000);
            c.setReadTimeout(12000);
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setRequestProperty("User-Agent","Revo2-HandStudio-Android");
            c.setRequestProperty("Accept-Encoding","identity");
            if (offset > 0) c.setRequestProperty("Range","bytes="+offset+"-");
            try {
                int code = c.getResponseCode();
                if (code != 301 && code != 302 && code != 303 && code != 307 && code != 308) return c;
                String next = c.getHeaderField("Location");
                if (next == null) throw new IOException("下载地址无效");
                url = new URL(url,next);
            } catch (IOException e) { c.disconnect(); throw e; }
            c.disconnect();
        }
        throw new IOException("重定向次数过多");
    }

    static Release check(int installed) throws Exception {
        Exception failure = null;
        Release latest = null;
        for (String route : ROUTES) {
            if (route.isEmpty() && latest != null) return latest;
            HttpURLConnection c = null;
            try {
                c = open(route + CHANNEL + "?t=" + System.currentTimeMillis()/60000,0);
                if (c.getResponseCode() != 200) throw new IOException("无法读取版本信息");
                try (InputStream in = c.getInputStream(); ByteArrayOutputStream buf = new ByteArrayOutputStream()) {
                    byte[] block = new byte[2048];
                    int n;
                    while ((n = in.read(block)) != -1) {
                        if (buf.size()+n > 8192) throw new IOException("版本信息过大");
                        buf.write(block,0,n);
                    }
                    Release release = new Release(new String(buf.toByteArray(),StandardCharsets.UTF_8));
                    if (release.code > installed) return release;
                    if (latest == null || release.code > latest.code) latest = release;
                }
            } catch (Exception e) { failure = e; }
            finally { if (c != null) c.disconnect(); }
        }
        if (latest != null) return latest;
        throw new IOException("更新线路暂时不可用，请检查互联网连接后重试。",failure);
    }

    interface Connection { HttpURLConnection open(String url,long offset) throws IOException; }
    interface Transfer {
        boolean cancelled();
        void progress(long bytes, int route);
    }

    static void download(Release release, File part, Transfer transfer, Connection network) throws IOException {
        IOException failure = null;
        for (int route = 0; route < ROUTES.length; route++) {
            checkCancelled(transfer);
            boolean resumed = part.length() > 0;
            try {
                while (true) {
                    while (part.length() < release.size) {
                        long offset = part.length();
                        transfer.progress(offset,route);
                        HttpURLConnection c = network.open(ROUTES[route]+release.apkUrl(),offset);
                        try { receive(c,part,release.size,offset,route,transfer); }
                        finally { c.disconnect(); }
                    }
                    checkCancelled(transfer);
                    if (part.length() == release.size && digest(part).equals(release.digest)) return;
                    if (!part.delete()) throw new IOException("无法重新创建下载文件");
                    // A corrupt prefix cached from another route must not poison a clean retry.
                    if (!resumed) throw new IOException("安装包摘要不匹配");
                    resumed = false;
                }
            } catch (IOException e) { failure = e; }
        }
        throw new IOException("下载中断，可继续下载或更换网络后重试。",failure);
    }

    private static void receive(HttpURLConnection c, File part, long size, long offset,
                                int route, Transfer transfer) throws IOException {
        int status = c.getResponseCode();
        long end = size;
        if (status == HttpURLConnection.HTTP_PARTIAL) {
            Matcher range = RANGE.matcher(String.valueOf(c.getHeaderField("Content-Range")));
            if (!range.matches() || !range.group(1).equals(Long.toString(offset)) ||
                    !range.group(3).equals(Long.toString(size))) throw new IOException("续传位置无效");
            try { end = Long.parseLong(range.group(2))+1; }
            catch (NumberFormatException e) { throw new IOException("续传长度无效",e); }
            if (end <= offset || end > size) throw new IOException("续传长度无效");
        } else if (status == HttpURLConnection.HTTP_OK) {
            offset = 0;
        } else throw new IOException("下载线路返回 " + status);
        checkCancelled(transfer);
        try (InputStream input = c.getInputStream(); FileOutputStream out = new FileOutputStream(part,offset>0)) {
            byte[] block = new byte[BUFFER];
            long at = offset;
            int n;
            while ((n = input.read(block)) != -1) {
                checkCancelled(transfer);
                if (at+n > end) throw new IOException("安装包大小不匹配");
                out.write(block,0,n);
                at += n;
                transfer.progress(at,route);
            }
            if (at != end) throw new EOFException("下载中断");
        }
    }

    private static void checkCancelled(Transfer transfer) {
        if (transfer.cancelled()) throw new CancellationException();
    }

    static String digest(File file) throws IOException {
        try (InputStream in = new FileInputStream(file)) {
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            byte[] block = new byte[BUFFER];
            int n;
            while ((n = in.read(block)) != -1) hash.update(block,0,n);
            StringBuilder text = new StringBuilder(64);
            for (byte b : hash.digest()) text.append(String.format(Locale.ROOT,"%02x",b & 255));
            return text.toString();
        } catch (java.security.NoSuchAlgorithmException e) { throw new AssertionError(e); }
    }
}
