package com.revo2.handstudio;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.view.View;

/** Local target illustration; uses the same six axes as the robot and gesture editor. */
final class HandDiagram extends View {
    private final Paint pen = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final double[] pose = new double[6];
    private final boolean large;

    HandDiagram(Context context, boolean large) {
        super(context);
        this.large = large;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    void pose(double[] values) {
        System.arraycopy(values, 0, pose, 0, 6);
        invalidate();
    }

    private void color(int color) {
        pen.setStyle(Paint.Style.FILL);
        pen.setColor(color);
    }

    private void segment(Canvas c, float x, float y, float nx, float ny, float w, int shell) {
        pen.setStrokeCap(Paint.Cap.ROUND);
        color(0xff37515f);
        pen.setStrokeWidth(w + 3);
        c.drawLine(x,y,nx,ny,pen);
        color(shell);
        pen.setStrokeWidth(w);
        c.drawLine(x,y,nx,ny,pen);
        color(0xff728f9a);
        c.drawCircle(x,y,w*.43f,pen);
        color(0xffc1d4d7);
        c.drawCircle(x,y,w*.20f,pen);
    }

    private void finger(Canvas c, int axis, float x, float y, float length, float fan) {
        float[] parts = {.45f, .32f, .23f};
        float[] bend = {67, 122, 162};
        for (int i=0; i<3; i++) {
            double a = Math.toRadians(bend[i] * pose[axis]/100);
            float dx = (float)(parts[i]*length*(fan*Math.cos(a)+.28*Math.sin(a)));
            float dy = (float)(parts[i]*length*(-Math.cos(a)+.53*Math.sin(a)));
            int shade = Color.rgb(226 - i*7,237 - i*6,236 - i*6);
            segment(c,x,y,x+dx,y+dy,11-i*1.35f,shade);
            x+=dx;
            y+=dy;
        }
    }

    @Override protected void onDraw(Canvas c) {
        super.onDraw(c);
        float w = getWidth(), h = getHeight();
        if (large) {
            color(0xff35515b);
            float pitch = Math.max(20,h/8);
            for (float y=pitch/2; y<h; y+=pitch) {
                for (float x=pitch/2; x<w; x+=pitch) c.drawCircle(x,y,1f,pen);
            }
        }
        float scale = Math.min(w/180f,h/177f);
        c.save();
        c.translate((w-180*scale)/2,(h-177*scale)/2);
        c.scale(scale,scale);
        color(0xff557381);
        c.drawRoundRect(new RectF(71,141,120,172),8,8,pen);
        color(0xff829ba4);
        for (int y=151; y<168; y+=6) c.drawRect(74,y,116,y+2,pen);
        Path palm = new Path();
        palm.moveTo(59,87); palm.quadTo(83,80,127,85); palm.lineTo(132,105);
        palm.quadTo(135,129,115,148); palm.quadTo(92,155,70,147);
        palm.quadTo(51,127,52,111); palm.close();
        color(0xffa4b9be);
        c.drawPath(palm,pen);
        color(0xffdce7e6);
        c.drawRoundRect(new RectF(69,98,117,136),12,12,pen);
        color(0xff73919a);
        c.drawRoundRect(new RectF(81,113,108,119),3,3,pen);
        finger(c,5,123,89,47,.20f);
        finger(c,4,105,84,63,.09f);
        finger(c,3,86,82,71,-.04f);
        finger(c,2,68,86,62,-.16f);
        float x=60,y=125;
        double swing=Math.toRadians(-61+101*pose[0]/100);
        float[] lengths={20,17,12};
        for(int i=0;i<3;i++){
            double curl=Math.toRadians((23+45*i)*pose[1]/100);
            float dx=(float)(lengths[i]*(Math.sin(swing)*Math.cos(curl)+.32*Math.sin(curl)));
            float dy=(float)(lengths[i]*(-Math.cos(swing)*Math.cos(curl)+.60*Math.sin(curl)));
            segment(c,x,y,x+dx,y+dy,13-i*1.8f,0xffa3dcca);
            x+=dx; y+=dy;
        }
        c.restore();
    }
}
