package com.revo2.handstudio;

import android.content.Context;
import android.content.SharedPreferences;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.UUID;

final class GestureBook {
    static final class Frame {
        final double[] pose;
        final double seconds;

        Frame(double[] pose, double seconds) {
            if (pose.length!=6 || !Double.isFinite(seconds) || seconds<0 || seconds>300)
                throw new IllegalArgumentException("无效的关键帧时间或轴数");
            for (double value:pose) if (!Double.isFinite(value) || value<0 || value>100)
                throw new IllegalArgumentException("关节角度超出范围");
            this.pose=pose.clone();
            this.seconds=seconds;
        }
    }

    static final class Gesture {
        final String id, name, description;
        final List<Frame> frames;
        final boolean custom;
        final double seconds;

        Gesture(String id, String name, List<Frame> frames, boolean custom) {
            this(id,name,frames,custom,"");
        }

        Gesture(String id, String name, List<Frame> frames, boolean custom, String description) {
            this.id=id;
            this.name=name.trim();
            this.description=description.trim();
            this.frames=Collections.unmodifiableList(new ArrayList<>(frames));
            this.custom=custom;
            double total=0;
            for (Frame f:frames) total+=f.seconds;
            if (this.name.isEmpty() || this.name.length()>120 || frames.isEmpty() || frames.size()>20000 || total>3600)
                throw new IllegalArgumentException("名称需为 1–120 字，动作需有关键帧且总时长不超过一小时");
            this.seconds=total;
        }
    }

    static final class Player {
        final Gesture gesture;
        final boolean hardware;
        private int frameIndex;
        private double frameStart, rate=1, rateStart, offset;
        private double[] from;

        Player(Gesture gesture, double[] start, boolean hardware) {
            this.gesture=gesture;
            this.hardware=hardware;
            from=start.clone();
        }

        // Integrate each rate over its own interval. Changing speed mid-frame
        // must never rescale time already played, even between two UI ticks.
        void setRate(double wallSeconds, double nextRate) {
            if (!Double.isFinite(nextRate) || nextRate < .25 || nextRate > 2)
                throw new IllegalArgumentException("速度需为 0.25 至 2 倍");
            offset+=(wallSeconds-rateStart)*rate;
            rateStart=wallSeconds;
            rate=nextRate;
        }

        void sample(double wallSeconds, double[] result) {
            double elapsed=offset+(wallSeconds-rateStart)*rate;
            while (frameIndex < gesture.frames.size()) {
                Frame frame=gesture.frames.get(frameIndex);
                if (elapsed < frameStart+frame.seconds) {
                    double t=Math.max(0, (elapsed-frameStart)/frame.seconds);
                    for (int i=0;i<6;i++) result[i]=from[i]+(frame.pose[i]-from[i])*t;
                    return;
                }
                frameStart+=frame.seconds;
                from=frame.pose;
                frameIndex++;
            }
            System.arraycopy(from,0,result,0,6);
        }

        boolean finished() { return frameIndex==gesture.frames.size(); }
    }

    private final SharedPreferences storage;
    final List<Gesture> builtin=new ArrayList<>(), custom=new ArrayList<>();

    GestureBook(Context context) throws IOException, JSONException {
        storage=context.getSharedPreferences("gestures",Context.MODE_PRIVATE);
        try (InputStream input=context.getAssets().open("gestures.json")) {
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            byte[] block=new byte[8192];
            for(int n;(n=input.read(block))!=-1;) bytes.write(block,0,n);
            read(new JSONArray(new String(bytes.toByteArray(),StandardCharsets.UTF_8)),builtin,false);
        }
        read(new JSONArray(storage.getString("library","[]")),custom,true);
    }

    private static void read(JSONArray rows,List<Gesture> target,boolean custom) throws JSONException {
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            List<Frame> frames=new ArrayList<>();
            JSONArray values=row.getJSONArray("frames");
            for(int j=0;j<values.length();j++){
                JSONObject data=values.getJSONObject(j);
                JSONArray axes=data.getJSONArray("pose");
                if(axes.length()!=6) throw new JSONException("关键帧需要六个关节值");
                double[] pose=new double[6];
                for(int k=0;k<6;k++) pose[k]=axes.getDouble(k);
                frames.add(new Frame(pose,data.getDouble("duration")));
            }
            target.add(new Gesture(row.getString("id"),row.getString("name"),frames,custom,row.optString("description","")));
        }
    }

    void save(String id,String name,List<Frame> frames) throws JSONException {
        Gesture gesture=new Gesture(id==null?UUID.randomUUID().toString():id,name,frames,true);
        List<Gesture> updated=new ArrayList<>(custom);
        updated.removeIf(old -> old.id.equals(gesture.id));
        updated.add(0,gesture);
        JSONArray rows=new JSONArray();
        for(Gesture g:updated){
            JSONArray values=new JSONArray();
            for(Frame f:g.frames){
                JSONArray p=new JSONArray();
                for(double v:f.pose) p.put(v);
                values.put(new JSONObject().put("pose",p).put("duration",f.seconds));
            }
            rows.put(new JSONObject().put("id",g.id).put("name",g.name).put("frames",values));
        }
        storage.edit().putString("library",rows.toString()).apply();
        custom.clear();
        custom.addAll(updated);
    }
}
