"""Robot clock, tactile register replies and contact during a real Session trajectory."""
import struct
import threading
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from robot_bridge import Session, TouchMonitor, HandAdapter
from force_panel import ForcePanel
import app as desktop


class TouchFixture:
    def __init__(self, vendor=1):
        self.now = 0.
        self.vendor = vendor
        self.words = [0]*15
        self.enabled = [1]*5
        self.units = 1
        self.sequence = 0
        self.flags = 0
        self.requests = []
        self.writes = []
        self.reply = True
        self.advance_sequence = True
        self.touch = TouchMonitor(self.request,lambda:self.now)
        self.events = []
        self.session = Session(self,self.events.append,lambda:self.now)
        self.session.start()

    def start(self):
        return [0.]*6

    def set_pose(self, pose, velocity):
        self.writes.append(pose[:])

    def request(self,fn,address,count):
        self.requests.append((fn,address,count))
        if not self.reply:
            return
        if fn == 16:
            if address==6000:
                self.units=1
            else:
                self.enabled=[1]*5
            frame=struct.pack('>BBHH',127,fn,address,count)
        else:
            if address==4225 and self.advance_sequence:
                self.sequence=(self.sequence+1)%256
            data={970:[self.vendor],4000:self.enabled,6130:self.enabled,6000:[self.units],
                  4200:self.words,4225:[self.sequence*256+self.flags]*5,
                  6010:[100]*9+[0]*9+[50]*9,6037:[0]*9+[25]*9}[address]
            frame=struct.pack('>BBB',127,fn,count*2)+struct.pack('>%dH'%count,*data)
        # The CAN adapter independently checks CRC, address and payload length before accept().
        self.touch.accept(frame+b'\x00\x00')

    def ticks(self,count,target=None,version=1):
        for _ in range(count):
            self.now+=.02
            if target is not None:
                self.session.handle(dict(command='set_pose',pose=target,version=version))
            self.session.tick()


class TouchTests(unittest.TestCase):
    def test_can_payload_matching_leaves_position_ack_and_bad_crc_out_of_touch(self):
        hand=HandAdapter()
        sent=[]
        hand.ros=SimpleNamespace(bus=6,device_id=127,_lock=threading.Lock(),_rx_frames=[],send_frame=sent.append)
        hand.protocol=SimpleNamespace(build_modbus_frame=lambda device,fn,payload:bytes([device,fn])+payload,
                pack_canfd=lambda device,master,frame:frame,unpack_canfd_id=lambda length:(127,1,length),
                crc16_modbus=lambda _:0x1234)
        hand.touch=TouchMonitor(hand.send_touch,lambda:0.)
        hand.touch.tick()
        self.assertEqual(sent,[struct.pack('>BBHH',127,3,970,1)])
        def receive(data):
            frame=SimpleNamespace(can_id=len(data),data=data)
            hand.ros._rx_frames.append(SimpleNamespace(bus=6,frame=frame))
            hand.check_responses()
        receive(bytes.fromhex('7f 10 03 f2 00 0c 34 12'))
        receive(bytes.fromhex('7f 03 02 00 01 ff ff'))
        self.assertIsNone(hand.touch.vendor)
        receive(bytes.fromhex('7f 03 02 00 01 34 12'))
        self.assertEqual(hand.touch.vendor,1)

    def test_desktop_displays_measured_newtons_and_clears_stale_readings(self):
        root=tk.Tk()
        root.withdraw()
        try:
            client=Mock()
            client.gate.armed=False
            client.transport.configure_touch.return_value=True
            panel=ForcePanel(client,tk.Frame(root),tk.Frame(root),desktop)
            f=TouchFixture()
            f.words[6]=183
            f.ticks(14)
            panel.update(f.touch.report())
            self.assertEqual([v.get() for v in panel.values],['0.00','0.00','1.83','0.00','0.00'])
            panel.request.set(2.4)
            panel.apply.invoke()
            client.transport.configure_touch.assert_called_once_with('grip_limit',2.4)
            client.transport.set_pose.assert_not_called()
            panel.received=time.monotonic()-1
            panel.expire()
            self.assertTrue(all(v.get()=='—' for v in panel.values))
            self.assertEqual(str(panel.apply['state']),'disabled')
            panel.reset()
            self.assertIsNone(panel.limit)
        finally:
            root.destroy()

    def test_static_touch_and_release_need_no_motor_commands(self):
        f=TouchFixture()
        f.ticks(15)
        self.assertEqual(f.touch.report()['forces'],[0.]*5)
        f.words=[125,500,180, 250,12,90, 20,0,0, 0,0,0, 500,40,90]
        f.ticks(10)
        self.assertEqual(f.touch.report()['forces'],[1.25,2.5,.2,0.,5.])
        f.words=[0]*15
        f.ticks(8)
        self.assertEqual(f.touch.report()['forces'],[0.]*5)
        self.assertFalse(f.writes)
        self.assertFalse(any(fn==16 for fn,_,_ in f.requests))
        self.assertTrue(all(5+2*n<=64 for _,_,n in f.requests))

    def test_pads_require_calibrated_units_and_enable_acknowledged_by_readback(self):
        f=TouchFixture(2)
        f.units=0
        f.enabled=[0]*5
        f.ticks(10)
        self.assertTrue(f.touch.report()['needs_enable'])
        self.assertEqual(f.touch.fresh_values(),[None]*5)
        self.assertFalse(f.touch.set_limit(2))
        f.session.handle(dict(command='enable_touch'))
        f.ticks(14)
        self.assertIn((16,6000,1),f.requests)
        self.assertIn((16,6130,5),f.requests)
        self.assertFalse(f.touch.report()['needs_enable'])
        for v,g in zip(f.touch.fresh_values(),(900,0,450,0,225)):
            self.assertAlmostEqual(v,g*.00980665)
        self.assertFalse(f.writes)

    def test_frozen_sensor_counter_bad_status_and_silence_are_not_zero_force(self):
        f=TouchFixture()
        f.ticks(16)
        f.advance_sequence=False
        f.ticks(20)
        self.assertEqual(f.touch.fresh_values(),[None]*5)
        f.advance_sequence=True
        f.flags=4
        f.ticks(8)
        self.assertEqual(f.touch.fresh_values(),[None]*5)
        f.flags=0
        f.ticks(10)
        self.assertEqual(f.touch.fresh_values(),[0.]*5)
        f.reply=False
        f.ticks(20)
        self.assertEqual(f.touch.fresh_values(),[None]*5)
        other=TouchFixture(99)
        other.ticks(20)
        self.assertEqual(other.requests,[(3,970,1)])
        self.assertFalse(other.touch.enable())

    def test_grip_stops_contacted_fingers_and_requires_open_before_closing_again(self):
        f=TouchFixture()
        f.ticks(20)
        f.session.handle(dict(command='grip_limit',newtons=2))
        self.assertEqual(f.touch.limit,2)
        target=[60.]*6
        f.ticks(15,target)
        f.words[0]=f.words[3]=215
        f.ticks(7,target)
        held=f.writes[-1][:]
        f.words=[0]*15
        f.ticks(15,target)
        self.assertEqual(f.writes[-1][:3],held[:3])
        self.assertGreater(f.writes[-1][3],held[3])
        f.reply=False
        f.ticks(20,target)
        lost=f.writes[-1][:]
        f.ticks(12,target)
        self.assertEqual(f.writes[-1],lost)
        f.ticks(16,[0.]*6,2)
        self.assertLess(f.writes[-1][2],lost[2])
        f.reply=True
        f.ticks(32,[0.]*6,2)
        start=f.writes[-1][2]
        f.ticks(12,target,3)
        self.assertGreater(f.writes[-1][2],start)

    def test_grip_settings_cannot_start_motion_or_override_active_motion(self):
        f=TouchFixture()
        f.ticks(15)
        for value in (True,0,26,float('nan'),'3'):
            self.assertFalse(f.touch.set_limit(value))
        f.session.handle(dict(command='grip_limit',newtons=1))
        self.assertFalse(f.writes)
        f.ticks(2,[50.]*6)
        f.session.handle(dict(command='grip_limit',newtons=None))
        self.assertEqual(f.touch.limit,1)
        self.assertFalse(f.events[-1]['ok'])
        f.session.handle(dict(command='stop'))
        f.session.handle(dict(command='grip_limit',newtons=None))
        self.assertIsNone(f.touch.limit)
