import unittest
from control import OutputGate


class GateTests(unittest.TestCase):
    def test_small_timer_jitter_does_not_drop_alternate_samples(self):
        sent=[]
        gate=OutputGate(sent.append)
        gate.simulation=False;gate.connected=True;gate.synchronize([0]*6);gate.arm(True)
        for i in range(100):
            now=i*.02+(.001 if i%2==0 else 0)
            gate.set_target([1+now]*6,'slow')
            gate.tick(now)
        self.assertEqual(len(sent),100)

    def test_no_output_until_armed_and_no_preview_replay(self):
        sent = []
        g = OutputGate(sent.append)
        g.simulation = False
        g.set_target([80] * 6, "preview")
        g.tick(1)
        self.assertFalse(sent)
        g.connected = True
        g.synchronize([20] * 6)
        g.arm(True)
        g.tick(2)
        self.assertFalse(sent)
        self.assertEqual(g.target, [20] * 6)

    def test_cancel_discards_pending_and_no_open(self):
        sent = []
        g = OutputGate(sent.append)
        g.simulation = False
        g.connected = True
        g.synchronize([50] * 6)
        g.arm(True)
        g.set_target([80] * 6, "play")
        g.tick(1)
        g.tick(1.1)
        before = g.current.copy()
        g.stop()
        g.tick(1.2)
        g.disconnect()
        g.tick(1.3)
        self.assertEqual(g.current, before)
        self.assertTrue(all(min(p) >= 50 for p in sent))

    def test_slew_and_exact_endpoint(self):
        g = OutputGate(lambda x: None, rate=50)
        g.set_target([70] * 6, "manual")
        old = 0
        for i in range(100):
            g.tick(i * .1)
            self.assertLessEqual(g.current[0] - old, 5.00001)
            old = g.current[0]
        self.assertEqual(g.current, [70] * 6)

    def test_invalid_values_rejected(self):
        g = OutputGate(lambda x: None)
        for pose in ([0] * 5, [float('nan')] * 6, [-1] * 6, [101] * 6):
            with self.assertRaises(ValueError):
                g.set_target(pose, "manual")

    def test_continuous_input_is_sent_at_fifty_hz_without_integer_quantization(self):
        sent=[]
        g=OutputGate(sent.append)
        g.simulation=False;g.connected=True;g.synchronize([0]*6);g.arm(True)
        for i in range(1,51):
            g.set_target([i*.37]*6,'play')
            g.tick(i*.02)
        self.assertEqual(len(sent),50)
        self.assertAlmostEqual(sent[0][0],.37)
        self.assertAlmostEqual(sent[-1][0],18.5)
        self.assertTrue(all(abs(b[0]-a[0]-.37)<1e-8 for a,b in zip(sent,sent[1:])))

    def test_no_catchup_jump_after_scheduler_stall(self):
        g=OutputGate(lambda p:None,rate=100)
        g.set_target([100]*6,'manual');g.tick(1)
        before=g.current.copy();g.tick(10)
        self.assertLessEqual(g.current[0]-before[0],4.00001)

    def test_reverse_clock_does_not_move(self):
        g=OutputGate(lambda p:None)
        g.set_target([100]*6,'manual');g.tick(5)
        before=g.current.copy()
        self.assertFalse(g.tick(4))
        self.assertEqual(g.current,before)


if __name__ == '__main__':
    unittest.main()
