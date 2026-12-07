package com.revo2.handstudio;

import org.junit.Test;
import java.util.Arrays;
import static org.junit.Assert.*;

public final class GesturePlaybackTest {
    @Test public void playbackStartsFromCurrentTargetAndEndsAtLastFrame() {
        double[] start={5,10,15,20,25,30}, middle={15,20,25,30,35,40}, end={20,10,30,40,50,60};
        GestureBook.Gesture wave=new GestureBook.Gesture("user","动作",Arrays.asList(
                new GestureBook.Frame(middle,1),new GestureBook.Frame(middle,.5),new GestureBook.Frame(end,2)),true);
        GestureBook.Player player=new GestureBook.Player(wave,start,false);
        double[] result=new double[6];
        player.sample(.5,result);assertArrayEquals(new double[]{10,15,20,25,30,35},result,.001);
        player.sample(1.4,result);assertArrayEquals(middle,result,0);
        player.sample(3.5,result);assertArrayEquals(end,result,0);assertTrue(player.finished());
        assertFalse(player.hardware);
        player.sample(12,result);assertArrayEquals(end,result,0);
    }

    @Test public void zeroDurationFramesAndSourceEditsCannotInvalidatePlayback() {
        double[] a={0,0,0,0,0,0}, b={1,2,3,4,5,6};
        GestureBook.Frame jump=new GestureBook.Frame(b,0);
        b[0]=98;
        GestureBook.Gesture g=new GestureBook.Gesture("u","跳转",Arrays.asList(jump),true);
        GestureBook.Player player=new GestureBook.Player(g,a,true);
        player.sample(0,a);
        assertArrayEquals(new double[]{1,2,3,4,5,6},a,0);
        assertTrue(player.finished());
    }
}
