package com.revo2.handstudio;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import static org.junit.Assert.*;

public class AppUpdatesTest {
    private JSONObject release(String version) throws Exception {
        String tag = "android-v" + version, name = "Revo2-HandStudio-" + version + ".apk";
        JSONObject asset = new JSONObject().put("name",name).put("size",4096).put("state","uploaded")
                .put("browser_download_url",AppUpdates.RELEASES + "/download/" + tag + "/" + name);
        return new JSONObject().put("tag_name",tag).put("assets",new JSONArray().put(asset));
    }

    @Test public void checksOnlyDownloadableStableAndroidReleases() throws Exception {
        JSONObject wrong = release("4.2.0");
        wrong.getJSONArray("assets").getJSONObject(0).put("browser_download_url","https://example.org/file.apk");
        JSONArray page = new JSONArray().put(release("1.2.0")).put(release("1.10.0"))
                .put(release("8.0.0").put("draft",true)).put(release("9.0.0").put("prerelease",true))
                .put(release("3.0.0").put("assets",new JSONArray())).put(wrong)
                .put(release("7.0.0").put("tag_name","desktop-v7.0.0"));
        assertEquals("1.10.0",AppUpdates.latestOnPage(page).version);
        assertNull(AppUpdates.latestOnPage(new JSONArray().put(wrong)));
        assertTrue(AppUpdates.compare("1.10.0","1.2.0")>0);
        assertEquals(0,AppUpdates.compare("1.2.0","1.2.0"));
        assertTrue(AppUpdates.compare("1.2.0","2.0.0")<0);
    }
}
