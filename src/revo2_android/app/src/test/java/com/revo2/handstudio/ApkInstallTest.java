package com.revo2.handstudio;

import android.app.Application;
import android.content.Intent;
import android.content.pm.Signature;
import java.io.File;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=34)
public class ApkInstallTest {
    @Test public void installerCanReadOnlyASharedContentUri() throws Exception {
        // Robolectric creates a new filesDir per test while FileProvider caches the previous root.
        java.util.Map<?,?> roots=org.robolectric.util.ReflectionHelpers.getStaticField(androidx.core.content.FileProvider.class,"sCache");
        roots.clear();
        Application app=RuntimeEnvironment.getApplication();
        File dir=new File(app.getFilesDir(),"updates"); dir.mkdirs();
        File apk=new File(dir,"signed.apk"); apk.createNewFile();
        Intent intent=ApkInstall.intent(app,apk);
        assertEquals("content",intent.getData().getScheme());
        assertEquals(app.getPackageName()+".updates",intent.getData().getAuthority());
        assertEquals("application/vnd.android.package-archive",intent.getType());
        assertEquals(Intent.FLAG_GRANT_READ_URI_PERMISSION,intent.getFlags());
        assertEquals(intent.getData(),intent.getClipData().getItemAt(0).getUri());
        assertThrows(IllegalArgumentException.class,() -> ApkInstall.intent(app,new File(app.getFilesDir(),"settings")));
    }
    @Test public void signatureCheckRejectsRepackedAndUnsignedApks() {
        Signature[] trusted={new Signature("1020")}, other={new Signature("3040")};
        assertTrue(ApkInstall.sameSigners(trusted,new Signature[]{new Signature("1020")}));
        assertFalse(ApkInstall.sameSigners(other,trusted));
        assertFalse(ApkInstall.sameSigners(null,trusted));
        assertFalse(ApkInstall.sameSigners(new Signature[0],new Signature[0]));
    }
}
