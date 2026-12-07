"""Exercise the real player, output gate and robot servo without hardware I/O."""
import heapq
import unittest

from control import OutputGate
from motion import Playback, builtin_gestures
from robot_bridge import Session, MAX_ACCELERATION


class PipelineTests(unittest.TestCase):
    def test_wave_remains_continuous_through_jitter_and_reaches_final_pose(self):
        clock=[0.0]
        writes=[]
        events=[]
        live={'pose':None,'version':0}
        packets=[]

        class Hand:
            unit_mode=1
            def start(self):return [0.0]*6
            def set_pose(self,pose,velocity):writes.append((clock[0],pose[:],velocity[:]))

        def receive(event):
            events.append(event)
            if event.get('reached') and event.get('version')==live['version']:
                live['pose']=None

        def send(pose):
            live['pose']=pose[:]
            live['version']+=1

        player=Playback(max_rate=150)
        wave=next(g for g in builtin_gestures() if g.id=='builtin.wave')
        player.start(wave,[0]*6,0)
        gate=OutputGate(send)
        gate.simulation=False;gate.connected=True;gate.synchronize([0]*6);gate.arm(True)
        session=Session(Hand(),receive,clock=lambda:clock[0]);session.start()
        delay=(0,.005,.012,.003)
        packet_id=0
        # 1ms robot clock, 20ms GUI/source clock and irregular network delivery.
        for step in range(int((player.duration+2.0)*1000)+1):
            now=step/1000;clock[0]=now
            if step%20==0:
                pose=player.tick(now)
                if pose is not None:gate.set_target(pose,'play')
                gate.tick(now)
                if live['pose'] is not None:
                    packet_id+=1
                    message={'command':'set_pose','id':packet_id,'pose':live['pose'][:],'version':live['version']}
                    heapq.heappush(packets,(now+delay[packet_id%4],packet_id,message))
            while packets and packets[0][0]<=now:
                received,_,packet=heapq.heappop(packets)
                session.handle(packet,received_at=received)
            session.tick()
        self.assertFalse(any(e.get('type')=='motion_stopped' for e in events))
        self.assertEqual(writes[-1][1],[0.0]*6)
        middle=[row for row in writes if 2.0<row[0]<player.duration-1.5]
        intervals=[b[0]-a[0] for a,b in zip(middle,middle[1:])]
        self.assertGreater(len(intervals),100)
        self.assertLess(max(abs(dt-.02) for dt in intervals),.00101)
        for axis in range(2,6):
            self.assertGreater(max(pose[axis] for _,pose,_ in writes),48)
        for a,b in zip(middle,middle[1:]):
            self.assertLessEqual(max(abs(x-y) for x,y in zip(a[2],b[2])),MAX_ACCELERATION*.02+1e-6)
        # Many fractional intermediate targets survive all layers.
        self.assertGreater(sum(abs(p[2]-round(p[2]))>.05 for _,p,_ in middle),50)


if __name__=='__main__':unittest.main()
