import unittest,tempfile
from pathlib import Path
from sokurank.render_health import WIRE,MAGIC,read,parse,classify

class RenderHealthTest(unittest.TestCase):
    def record(self,**changes):
        values=dict(magic=MAGIC,seq=2,pid=42,tick=100,frame=7,stage=4,mode=2,device=1,focus=1)
        values.update(changes)
        return WIRE.pack(*values.values())
    def test_wire(self):
        self.assertEqual(parse(self.record(),42)["stage"],"original_end_scene")
        for raw in (self.record(seq=3),self.record(pid=43),self.record(mode=3),self.record(stage=0),self.record(focus=2),self.record()[:-1],self.record()+b"x"):
            self.assertIsNone(parse(raw,42))
    def test_gap_not_hang(self):
        r=parse(self.record(),42)
        self.assertEqual(classify(r,10100,foreground=True,hung=False)["state"],"render_gap")
        self.assertEqual(classify(r,10100,foreground=False,hung=False)["state"],"inactive")
        self.assertEqual(classify(r,100,foreground=False,hung=True)["state"],"window_hung")
    def test_device_loss_and_ticks(self):
        self.assertEqual(classify(parse(self.record(device=2),42),20000,foreground=True,hung=False)["state"],"device_transition")
        self.assertEqual(classify(parse(self.record(tick=0xfffffff0),42),16,foreground=True,hung=False)["age_ms"],32)
        self.assertEqual(classify(parse(self.record(tick=100),42),99,foreground=True,hung=False)["state"],"unobserved")
    def test_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(read(tmp,42))
            p=Path(tmp)/"render-health.bin";p.write_bytes(self.record())
            self.assertEqual(read(tmp,42)["mode"],"exclusive")
            self.assertIsNone(read(tmp,43))
