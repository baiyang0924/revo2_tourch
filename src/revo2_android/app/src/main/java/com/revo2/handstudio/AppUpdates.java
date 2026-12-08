package com.revo2.handstudio;

import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import javax.net.ssl.HttpsURLConnection;

final class AppUpdates {
    static final String REPO = "baiyang0924/revo2_tourch";
    static final String RELEASES = "https://github.com/" + REPO + "/releases";
    private static final Pattern TAG = Pattern.compile("android-v([0-9]{1,6}\\.[0-9]{1,6}\\.[0-9]{1,6})");
    private static final int PAGE_SIZE = 20;

    static final class Release {
        final String version, apk;
        Release(String version, String apk) { this.version = version; this.apk = apk; }
    }

    static int compare(String a, String b) {
        String[] lhs = a.split("\\."), rhs = b.split("\\.");
        for (int i = 0; i < 3; i++) {
            int order = Integer.compare(Integer.parseInt(lhs[i]), Integer.parseInt(rhs[i]));
            if (order != 0) return order;
        }
        return 0;
    }

    static Release latestOnPage(JSONArray page) {
        Release latest = null;
        for (int i = 0; i < page.length(); i++) {
            JSONObject item = page.optJSONObject(i);
            if (item == null || item.optBoolean("draft") || item.optBoolean("prerelease")) continue;
            String tag = item.optString("tag_name");
            Matcher match = TAG.matcher(tag);
            if (!match.matches()) continue;
            String version = match.group(1);
            String filename = "Revo2-HandStudio-" + version + ".apk";
            String url = RELEASES + "/download/" + tag + "/" + filename;
            JSONArray assets = item.optJSONArray("assets");
            if (assets == null) continue;
            for (int k = 0; k < assets.length(); k++) {
                JSONObject asset = assets.optJSONObject(k);
                if (asset != null && filename.equals(asset.optString("name")) &&
                        "uploaded".equals(asset.optString("state")) && asset.optLong("size") > 0 &&
                        url.equals(asset.optString("browser_download_url")) &&
                        (latest == null || compare(version, latest.version) > 0)) latest = new Release(version, url);
            }
        }
        return latest;
    }

    private static Release check() throws Exception {
        for (int page = 1; ; page++) {
            URL url = new URL("https://api.github.com/repos/" + REPO + "/releases?per_page=" + PAGE_SIZE + "&page=" + page);
            HttpsURLConnection conn = (HttpsURLConnection) url.openConnection();
            try {
                conn.setRequestProperty("Accept", "application/vnd.github+json");
                conn.setRequestProperty("User-Agent", "Revo2-HandStudio-Android");
                conn.setUseCaches(false);
                conn.setConnectTimeout(7000);
                conn.setReadTimeout(7000);
                if (conn.getResponseCode() != 200) throw new IOException("GitHub 暂时不可用");
                StringBuilder json = new StringBuilder();
                try (BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                    char[] buf = new char[8192];
                    int n;
                    while ((n = reader.read(buf)) != -1) {
                        if (json.length() + n > 2000000) throw new IOException("版本信息过大");
                        json.append(buf, 0, n);
                    }
                }
                JSONArray entries = new JSONArray(json.toString());
                Release release = latestOnPage(entries);
                if (release != null || entries.length() < PAGE_SIZE) return release;
            } finally { conn.disconnect(); }
        }
    }

    static void add(MainActivity app, LinearLayout parent) {
        StudioStyle s = app.style;
        LinearLayout card = s.card();
        s.add(parent, card, 14);
        s.add(card, s.text("应用更新", 18, s.ink, true), 0);
        String version = BuildConfig.VERSION_NAME;
        TextView result = s.text("当前版本 " + version, 14, s.secondary, false);
        result.setAccessibilityLiveRegion(android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE);
        s.add(card, result, 4);
        Button check = s.button("检查更新", () -> {});
        s.add(card, check, 8);
        check.setOnClickListener(v -> {
            check.setEnabled(false);
            result.setText("正在检查 GitHub 上的安卓版本…");
            new Thread(() -> {
                Release found = null;
                boolean failed = false;
                try { found = check(); } catch (Exception e) { failed = true; }
                final Release release = found;
                final boolean unavailable = failed;
                app.runOnUiThread(() -> {
                    if (app.isDestroyed() || app.isFinishing() || !card.isAttachedToWindow()) return;
                    check.setEnabled(true);
                    if (unavailable) {
                        result.setText("无法检查更新，请确认手机可以访问互联网。");
                        new AlertDialog.Builder(app).setTitle("暂时无法连接 GitHub")
                                .setMessage("机器人 Wi-Fi 可能没有互联网。也可以在浏览器查看发布页。")
                                .setPositiveButton("查看发布页", (d,w) -> browse(app, RELEASES, result))
                                .setNegativeButton("关闭", null).show();
                    } else if (release == null) {
                        result.setText("GitHub 暂无可下载的安卓正式版。");
                    } else if (compare(release.version, version) <= 0) {
                        result.setText("当前版本 " + version + " 已是最新。");
                    } else {
                        result.setText("可更新到 " + release.version);
                        new AlertDialog.Builder(app).setTitle("发现新版本 " + release.version)
                                .setMessage("从 GitHub 下载新版安装包，下载完成后点开即可覆盖安装。")
                                .setPositiveButton("下载更新", (d,w) -> browse(app, release.apk, result))
                                .setNegativeButton("稍后", null).show();
                    }
                });
            }, "android-release-check").start();
        });
    }

    private static void browse(MainActivity app, String url, TextView result) {
        try { app.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))); }
        catch (ActivityNotFoundException e) { result.setText("请用浏览器打开 " + url); result.setTextIsSelectable(true); }
    }
}
