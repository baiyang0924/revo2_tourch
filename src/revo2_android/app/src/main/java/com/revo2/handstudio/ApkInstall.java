package com.revo2.handstudio;

import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import androidx.core.content.FileProvider;
import java.io.File;
import java.io.IOException;
import java.util.Arrays;
import java.util.HashSet;

final class ApkInstall {
    static void verify(Context app, File file, UpdateSource.Release release) throws Exception {
        int flags = Build.VERSION.SDK_INT >= 28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES;
        PackageManager pm = app.getPackageManager();
        PackageInfo installed = pm.getPackageInfo(app.getPackageName(),flags);
        PackageInfo archive = pm.getPackageArchiveInfo(file.getAbsolutePath(),flags);
        if (archive == null || !app.getPackageName().equals(archive.packageName) ||
                !release.version.equals(archive.versionName) || code(archive) != release.code ||
                code(archive) <= code(installed) || !sameSigners(signers(archive),signers(installed)))
            throw new IOException("安装包版本或签名与当前应用不匹配。");
    }

    private static long code(PackageInfo info) {
        return Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
    }

    private static Signature[] signers(PackageInfo info) {
        if (Build.VERSION.SDK_INT < 28) return info.signatures;
        return info.signingInfo == null ? null : info.signingInfo.getApkContentsSigners();
    }

    static boolean sameSigners(Signature[] a, Signature[] b) {
        return a != null && b != null && a.length > 0 && a.length == b.length &&
                new HashSet<>(Arrays.asList(a)).equals(new HashSet<>(Arrays.asList(b)));
    }

    static Intent intent(Context app, File file) {
        Uri uri = FileProvider.getUriForFile(app,app.getPackageName()+".updates",file);
        Intent intent = new Intent(Intent.ACTION_VIEW).setDataAndType(uri,"application/vnd.android.package-archive");
        intent.setClipData(ClipData.newRawUri("Revo2",uri));
        return intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
    }
}
