package com.revo2.handstudio;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.View;

final class NavIcon extends View {
    private final int tab, color;
    private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
    NavIcon(Context context,int tab,int color) {
        super(context); this.tab=tab; this.color=color;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }
    @Override protected void onDraw(Canvas c) {
        c.save();
        float s=Math.min(getWidth(),getHeight())/24f;
        c.translate((getWidth()-s*24)/2,(getHeight()-s*24)/2);
        c.scale(s,s);
        p.setColor(color); p.setStrokeCap(Paint.Cap.ROUND);
        p.setStrokeJoin(Paint.Join.ROUND); p.setStrokeWidth(1.8f); p.setStyle(Paint.Style.STROKE);
        switch(tab){
            case 0:
                for(int i=0;i<3;i++){
                    int x=5+i*7, y=(i==1)?8:15;
                    c.drawLine(x,3,x,y-2.5f,p); c.drawLine(x,y+2.5f,x,21,p);
                    c.drawCircle(x,y,2.5f,p);
                }
                break;
            case 1:
                c.drawRoundRect(6,7,21,20,3,3,p);
                Path edge=new Path(); edge.moveTo(3,16); edge.lineTo(3,6);
                edge.quadTo(3,3,6,3); edge.lineTo(16,3); c.drawPath(edge,p);
                Path play=new Path();play.moveTo(12,11);play.lineTo(16,14);play.lineTo(12,17);play.close();c.drawPath(play,p);
                break;
            case 2:
                Path body=new Path();body.moveTo(3,8);body.lineTo(7,8);body.lineTo(9,5);
                body.lineTo(15,5);body.lineTo(17,8);body.lineTo(21,8);body.lineTo(21,20);
                body.lineTo(3,20);body.close();c.drawPath(body,p);c.drawCircle(12,13,3.1f,p);
                break;
            default:
                c.drawRoundRect(3,11,21,20,3,3,p);
                c.drawArc(5,2,19,13,218,104,false,p);c.drawArc(8,5,16,11,218,104,false,p);
                c.drawPoint(7,15.5f,p);c.drawLine(12,15.5f,17,15.5f,p);
        }
        c.restore();
    }
}
