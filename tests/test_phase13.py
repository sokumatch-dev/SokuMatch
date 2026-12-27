import tempfile,unittest,time,json,hashlib
from pathlib import Path
from dataclasses import replace
from sokurank.engine import Observer,Sample
from sokurank.lan_lobby import CoordinatorUnavailable
from sokurank.updater import installed_manifest,rollback_target
class Stabilization(unittest.TestCase):
    def setUp(self):
        self.now=[1.0];self.ob=Observer(dedup_window_seconds=12,clock=lambda:self.now[0],ko_stable_seconds=.6,read_grace_seconds=.3)
        self.base=Sample(13,4,0,6,5,0,0,"Alpha","Beta");self.ko=replace(self.base,mode=5,left_win=2,right_win=0)
        self.ob.feed(Sample(8,4));self.ob.feed(self.base)
    def test_time_window_and_short_read_gap(self):
        for t in (1.0,1.1,1.2):
            self.now[0]=t;self.assertEqual(self.ob.feed(self.ko),[])
        self.now[0]=1.3;self.assertEqual(self.ob.feed(None),[])
        self.now[0]=1.4;self.assertEqual(self.ob.feed(self.ko),[])
        self.now[0]=1.5;self.assertEqual(self.ob.feed(self.ko),[])
        self.now[0]=1.6;self.assertEqual(self.ob.feed(self.ko),[])
        self.now[0]=2.1;self.assertEqual(self.ob.feed(self.ko)[-1]["event"],"result_candidate")
    def test_long_gap_aborts_even_if_read_returns(self):
        self.ob.feed(None);self.now[0]+=0.4
        self.assertEqual(self.ob.feed(self.ko)[0]["reason"],"process_or_read_lost")
        self.assertEqual(self.ob.feed(self.ko),[])
    def test_rollback_discards_ko_timer(self):
        self.ob.feed(self.ko);self.now[0]+=0.5;self.ob.feed(self.base)
        self.now[0]+=0.2;self.ob.feed(self.ko)
        self.now[0]+=0.2;self.assertEqual(self.ob.feed(self.ko),[])
        self.now[0]+=0.1;self.assertEqual(self.ob.feed(self.ko),[])
class Recovery(unittest.TestCase):
    def test_retry_whitelist(self):
        self.assertTrue(CoordinatorUnavailable("details").retry_safe)
        self.assertTrue(CoordinatorUnavailable("candidate").retry_safe)
        for method in ("reserve","native_ack","host_observed","confirm_result"):
            self.assertTrue(CoordinatorUnavailable(method).retry_safe)
        for method in ("respond","route_accept","report_desync"):
            self.assertFalse(CoordinatorUnavailable(method).retry_safe)
    def test_verified_rollback(self):
        with tempfile.TemporaryDirectory() as p:
            p=Path(p);old=p/"SokuRank-old";current=p/"SokuRank-v0.13.0";old.mkdir();current.mkdir()
            def setup(folder,version):
                files={"SokuMatch.exe":b"test","build/d3d9.dll":b"fixture"}
                for n,b in files.items():
                    f=folder/n;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b)
                (folder/"manifest.json").write_text(json.dumps(dict(version=version,experimental=True,files=[dict(path=n,size=len(b),sha256=hashlib.sha256(b).hexdigest()) for n,b in files.items()])))
            setup(old,"0.12.0");setup(current,"0.13.0")
            v,h=installed_manifest(old)
            (current/"previous-release.json").write_text(json.dumps(dict(folder=old.name,version=v,manifest_sha256=h)))
            self.assertEqual(rollback_target(current),old)
            (old/"SokuMatch.exe").write_bytes(b"evil")
            with self.assertRaises(ValueError):rollback_target(current)
if __name__=="__main__":unittest.main()
