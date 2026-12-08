package com.revo2.handstudio;

import android.content.Context;
import android.graphics.*;
import android.view.View;
import org.json.JSONArray;
import java.io.*;
import java.nio.charset.StandardCharsets;

/** A fixed view of the official Revo 2 mesh. All instances share the pose atlas. */
final class HandDiagram extends View {
    private static Rect[] source;
    private static RectF[] placement;
    private static int[] sheet;
    private static Bitmap[] atlas;
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG|Paint.FILTER_BITMAP_FLAG);
    private final int[] frame={0,1,22,43,64,85};
    private final boolean large;

    HandDiagram(Context context,boolean large){
        super(context);
        this.large=large;
        load(context);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    private static synchronized void load(Context c){
        if(atlas!=null)return;
        try(BufferedReader reader=new BufferedReader(new InputStreamReader(c.getAssets().open("hand/layers.json"),StandardCharsets.UTF_8))){
            JSONArray rows=new JSONArray(reader.readLine());
            source=new Rect[rows.length()]; placement=new RectF[rows.length()]; sheet=new int[rows.length()];
            int highest=0;
            for(int i=0;i<rows.length();i++){
                JSONArray r=rows.getJSONArray(i);
                int x=r.getInt(1), y=r.getInt(2), w=r.getInt(3), h=r.getInt(4), l=r.getInt(5), t=r.getInt(6);
                sheet[i]=r.getInt(0); highest=Math.max(highest,sheet[i]);
                source[i]=new Rect(x,y,x+w,y+h); placement[i]=new RectF(l,t,l+w,t+h);
            }
            Bitmap[] bitmaps=new Bitmap[highest+1];
            for(int i=0;i<bitmaps.length;i++)try(InputStream in=c.getAssets().open("hand/layer"+i+".png")){
                bitmaps[i]=BitmapFactory.decodeStream(in);
                if(bitmaps[i]==null)throw new IOException("invalid pose atlas");
            }
            atlas=bitmaps;
        }catch(Exception e){throw new IllegalStateException("无法读取内置手型模型",e);}
    }

    void pose(double[] pose){
        for(int i=0;i<4;i++)frame[i+1]=1+i*21+(int)Math.round(pose[5-i]/5);
        frame[5]=85+11*(int)Math.round(pose[0]/10)+(int)Math.round(pose[1]/10);
        invalidate();
    }

    @Override protected void onDraw(Canvas c){
        float w=getWidth(),h=getHeight();
        if(large){
            paint.setStyle(Paint.Style.STROKE);paint.setColor(0x205792ff);paint.setStrokeWidth(1);
            float r=Math.min(w,h)*.50f;
            c.drawCircle(w*.5f,h*.56f,r,paint);c.drawCircle(w*.5f,h*.56f,r*1.23f,paint);
        }
        float scale=Math.min(w/230f,h/216f);
        c.save();c.translate(w/2-203*scale,h/2-172*scale);c.scale(scale,scale);
        paint.setStyle(Paint.Style.FILL);paint.setColor(0xffffffff);
        for(int f:frame)c.drawBitmap(atlas[sheet[f]],source[f],placement[f],paint);
        c.restore();
    }
}
