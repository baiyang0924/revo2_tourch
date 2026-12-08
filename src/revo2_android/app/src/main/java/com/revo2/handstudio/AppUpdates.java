package com.revo2.handstudio;

import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.util.Locale;
import java.util.concurrent.CancellationException;
import java.util.concurrent.atomic.AtomicBoolean;

/** One application-owned transfer; cards may be detached while navigating or while in Settings. */
final class AppUpdates {
    static final int INSTALL_PERMISSION = 2533;
    private enum Phase { IDLE, CHECKING, AVAILABLE, DOWNLOADING, VERIFYING, READY }
    private static AppUpdates instance;
    private final Context app;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final SharedPreferences prefs;
    private final File directory;
    private Phase phase = Phase.IDLE;
    private String message = "当前版本 " + BuildConfig.VERSION_NAME;
    private UpdateSource.Release release;
    private Card card;
    private AtomicBoolean cancel;
    private boolean installOnResume;
    private long bytes;

    private AppUpdates(Context ctx) {
        app = ctx.getApplicationContext();
        directory = new File(app.getFilesDir(),"updates");
        prefs = app.getSharedPreferences("app_updates",Context.MODE_PRIVATE);
        try {
            UpdateSource.Release saved = new UpdateSource.Release(prefs.getString("release",""));
            if (saved.code > BuildConfig.VERSION_CODE) release = saved;
        } catch (Exception ignored) { /* No previous update. */ }
        if (release == null) {
            prefs.edit().remove("release").apply();
            clearOtherFiles();
        } else {
            available();
            if (apk().isFile()) transfer(false);
        }
    }

    static void add(MainActivity activity, LinearLayout parent) {
        if (instance == null) instance = new AppUpdates(activity);
        activity.style.add(parent,new Card(activity,instance),14);
    }

    private File file(String suffix) { return new File(directory,release.digest+suffix); }
    private File apk() { return file(".apk"); }
    private void clearOtherFiles() {
        File[] old = directory.listFiles();
        if (old == null) return;
        for (File f : old) {
            if (f.getName().matches("[0-9a-f]{64}\\.(apk|part)") &&
                    (release == null || (!f.equals(apk()) && !f.equals(file(".part"))))) f.delete();
        }
    }
    private void available() {
        phase = Phase.AVAILABLE;
        bytes = file(".part").length();
        message = String.format(Locale.CHINA,"发现 %s · %.1f MB",release.version,release.size/1048576d);
    }
    private void render() { if (card != null) card.render(); }

    private void check() {
        if (phase == Phase.CHECKING || phase == Phase.DOWNLOADING || phase == Phase.VERIFYING) return;
        Phase previous = phase;
        phase = Phase.CHECKING;
        message = "正在检查新版本…";
        render();
        new Thread(() -> {
            try {
                UpdateSource.Release found = UpdateSource.check(BuildConfig.VERSION_CODE);
                main.post(() -> {
                    if (release != null && found.code < release.code) {
                        phase = previous;
                        message = "已找到的较新版本 " + release.version + " 仍可安装。";
                    } else if (found.code <= BuildConfig.VERSION_CODE) {
                        phase = Phase.IDLE;
                        message = "当前版本 " + BuildConfig.VERSION_NAME + " 已是最新。";
                    } else {
                        boolean wasReady = previous == Phase.READY && release != null && release.digest.equals(found.digest);
                        release = found;
                        prefs.edit().putString("release",found.manifest).apply();
                        clearOtherFiles();
                        available();
                        if (wasReady) ready();
                    }
                    render();
                });
            } catch (Exception e) {
                main.post(() -> { phase=previous; message="无法连接更新线路，请检查互联网连接后重试。"; render(); });
            }
        },"update-check").start();
    }

    private void ready() {
        phase = Phase.READY;
        bytes = release.size;
        message = release.version + " 已下载，签名校验通过。";
    }

    private void transfer(boolean installAfter) {
        if (release == null || phase == Phase.DOWNLOADING || phase == Phase.VERIFYING) return;
        final UpdateSource.Release target = release;
        final File part = file(".part"), complete = apk();
        final boolean cached = complete.isFile();
        final AtomicBoolean stop = new AtomicBoolean();
        cancel = stop;
        phase = cached ? Phase.VERIFYING : Phase.DOWNLOADING;
        message = cached ? "正在校验已下载的安装包…" : "正在连接下载线路…";
        bytes = cached ? target.size : part.length();
        render();
        new Thread(() -> {
            try {
                if (!directory.isDirectory() && !directory.mkdirs()) throw new IOException("无法创建更新目录，请检查可用空间。");
                if (cached) {
                    if (complete.length() != target.size || !UpdateSource.digest(complete).equals(target.digest))
                        throw new IOException("缓存校验失败，请重新下载。");
                } else {
                    UpdateSource.download(target,part,new UpdateSource.Transfer() {
                        private int lastRoute = -1;
                        private long lastReport;
                        public boolean cancelled() { return stop.get(); }
                        public void progress(long n, int route) {
                            long now = SystemClock.elapsedRealtime();
                            if (route == lastRoute && now-lastReport < 200 && n != target.size) return;
                            lastRoute=route; lastReport=now;
                            main.post(() -> {
                                if (cancel != stop || stop.get()) return;
                                bytes=n;
                                message=String.format(Locale.CHINA,"线路 %d · %.1f / %.1f MB",route+1,n/1048576d,target.size/1048576d);
                                render();
                            });
                        }
                    }, UpdateSource::open);
                    if (stop.get()) throw new CancellationException();
                    main.post(() -> { phase=Phase.VERIFYING; message="正在核对安装包签名…"; render(); });
                }
                if (!cached) Files.move(part.toPath(),complete.toPath(),StandardCopyOption.REPLACE_EXISTING);
                ApkInstall.verify(app,complete,target);
                if (stop.get()) throw new CancellationException();
                main.post(() -> {
                    cancel=null; ready(); render();
                    if (card != null && card.activity.canShowUpdateInstaller()) {
                        if (installAfter) card.install(); else resumed(card.activity);
                    }
                });
            } catch (Exception e) {
                if (complete.isFile()) complete.delete();
                main.post(() -> {
                    cancel=null; available();
                    message=stop.get() ? "已暂停，下载进度已保存。" :
                            (e instanceof IOException && e.getMessage()!=null ? e.getMessage() : "更新失败，请重试。");
                    render();
                });
            }
        },"update-apk").start();
    }

    static void permissionReturned(MainActivity activity) {
        if (instance == null) return;
        instance.installOnResume = activity.getPackageManager().canRequestPackageInstalls();
        if (!instance.installOnResume) {
            instance.message = "安装包已保留，允许安装后可点「安装更新」。";
            instance.render();
        }
        resumed(activity);
    }
    static void resumed(MainActivity activity) {
        if (instance != null && instance.installOnResume && activity.canShowUpdateInstaller()
                && instance.card != null && instance.card.activity == activity && instance.phase == Phase.READY) {
            instance.installOnResume=false;
            instance.card.install();
        }
    }

    private static final class Card extends LinearLayout {
        final MainActivity activity;
        private final AppUpdates updates;
        private final TextView info;
        private final ProgressBar progress;
        private final Button action, secondary;

        Card(MainActivity owner, AppUpdates updates) {
            super(owner); activity=owner; this.updates=updates;
            StudioStyle s=owner.style;
            setOrientation(VERTICAL); s.surface(this,s.card,20,false); s.padding(this,16,14);
            s.add(this,s.text("应用更新",18,s.ink,true),0);
            info=s.text("",14,s.secondary,false); s.add(this,info,4);
            progress=new ProgressBar(owner,null,android.R.attr.progressBarStyleHorizontal);
            progress.setMax(100); s.add(this,progress,8);
            action=s.button("",this::act); s.add(this,action,8);
            secondary=s.button("",() -> {
                if (updates.phase == Phase.DOWNLOADING) {
                    updates.cancel.set(true); updates.message="正在暂停…"; render();
                } else updates.check();
            });
            s.add(this,secondary,4); render();
        }
        @Override protected void onAttachedToWindow() {
            super.onAttachedToWindow(); updates.card=this; render(); post(() -> resumed(activity));
        }
        @Override protected void onDetachedFromWindow() {
            if (updates.card==this) updates.card=null;
            super.onDetachedFromWindow();
        }
        private void act() {
            switch (updates.phase) {
                case AVAILABLE: updates.transfer(true); break;
                case READY: install(); break;
                case IDLE: updates.check(); break;
                default: break;
            }
        }
        private void render() {
            Phase phase=updates.phase;
            info.setText(updates.message);
            boolean download=phase==Phase.DOWNLOADING;
            progress.setVisibility(download ? VISIBLE : GONE);
            int percent=download?(int)Math.min(100,updates.bytes*100/updates.release.size):0;
            if (download) progress.setProgress(percent);
            String label;
            switch (phase) {
                case AVAILABLE: label=updates.bytes>0 ? "继续下载并更新" : "下载并更新"; break;
                case DOWNLOADING: label="正在下载 "+percent+"%"; break;
                case CHECKING: label="正在检查…"; break;
                case VERIFYING: label="正在校验…"; break;
                case READY: label="安装更新"; break;
                default: label="检查更新";
            }
            action.setText(label);
            action.setEnabled(phase==Phase.IDLE || phase==Phase.AVAILABLE || phase==Phase.READY);
            secondary.setVisibility(download || phase==Phase.READY || phase==Phase.AVAILABLE ? VISIBLE : GONE);
            secondary.setText(download ? "暂停下载" : "重新检查");
            secondary.setEnabled(!download || !updates.cancel.get());
        }

        private void install() {
            if (!activity.canShowUpdateInstaller() || updates.phase != Phase.READY) return;
            if (!updates.apk().isFile()) { updates.available(); render(); return; }
            try {
                if (activity.getPackageManager().canRequestPackageInstalls()) {
                    activity.startActivity(ApkInstall.intent(activity,updates.apk()));
                } else {
                    new AlertDialog.Builder(activity).setTitle("允许工作台安装更新")
                            .setMessage("在系统设置里允许此来源安装应用，返回后会继续安装已下载的版本。")
                            .setNegativeButton("稍后",null)
                            .setPositiveButton("去设置",(d,w) -> {
                                try { activity.startActivityForResult(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                        Uri.parse("package:"+activity.getPackageName())),INSTALL_PERMISSION); }
                                catch (ActivityNotFoundException | SecurityException e) { installError(); }
                            }).show();
                }
            } catch (ActivityNotFoundException | SecurityException e) { installError(); }
        }
        private void installError() {
            updates.message="请在系统设置中允许灵巧手工作台安装应用，再点「安装更新」。";
            render();
        }
    }
}
