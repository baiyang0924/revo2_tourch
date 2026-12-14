package com.revo2.handstudio;

import org.junit.Test;
import static org.junit.Assert.*;

public class VisionStatsTest {
    @Test public void countsOnlyFirstSubmissionOfCurrentUsableFrame() {
        VisionStats stats = new VisionStats();
        stats.start(0);
        stats.received(new VisionStats.Frame(100, 115, 20, true), true, 140);
        stats.submitted(100, 150);
        stats.submitted(100, 170);
        stats.received(new VisionStats.Frame(200, 215, 30, true), false, 250);
        stats.submitted(200, 270);
        String data = stats.report(1000, 9);
        assertTrue(data.contains("1.0 帧/秒"));
        assertTrue(data.contains("推理 25 ms"));
        assertTrue(data.contains("采集至识别 40 ms"));
        assertTrue(data.contains("采集至手机首次提交目标 50 ms"));
        assertTrue(data.contains("桥接往返 9 ms"));
        assertTrue(stats.report(2000, -1).contains("桥接往返 —"));
    }

    @Test public void unknownSensorClockUsesAnalysisStartAndNoSubmissionIsInvented() {
        VisionStats stats = new VisionStats();
        stats.start(0);
        stats.received(new VisionStats.Frame(100, 160, 30, false), true, 200);
        stats.submitted(90, 215);
        String data = stats.report(1000, -1);
        assertTrue(data.contains("分析开始至识别 40 ms"));
        assertTrue(data.contains("分析开始至手机首次提交目标 —"));
    }
}
