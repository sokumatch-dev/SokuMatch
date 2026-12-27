import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from sokurank.settings import atomic_write
from sokurank.integration_bridge import Bridge

def busy():
    e=PermissionError("sharing violation");e.winerror=32;return e

class StatusTests(unittest.TestCase):
    def test_transient_replace_retry(self):
        import os
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"status.ini";p.write_bytes(b"old")
            replace=os.replace;calls=[]
            def flaky(a,b):
                calls.append(1)
                if len(calls)<3:raise busy()
                replace(a,b)
            with patch("sokurank.settings.os.replace",side_effect=flaky),patch("sokurank.settings.time.sleep"):
                atomic_write(p,b"new")
            self.assertEqual(p.read_bytes(),b"new");self.assertEqual(len(calls),3)
    def test_not_retry_nonsharing_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"status.ini"
            with patch("sokurank.settings.os.replace",side_effect=PermissionError("denied")) as r:
                with self.assertRaises(PermissionError):atomic_write(p,b"x")
                self.assertEqual(r.call_count,1)
    def test_menu_wait_heartbeat(self):
        with tempfile.TemporaryDirectory() as d:
            b=Mock();b.folder=Path(d);b.process=None;b.lan=True;b.state="checking_rematch"
            Bridge.tick(b)
            b.write_status.assert_called_once()
            b.lobby.rematch_resume.assert_not_called()
    def test_idle_presence(self):
        b=Mock();b.process=None;b.lan=True;b.state="idle";b.mid=None;b.rematch_eligible.return_value=False;b.last_idle_ping=0;b.token="fixture"
        Bridge.tick(b);b.lobby.profile.assert_called_once_with("fixture");b.write_status.assert_called_once()
if __name__=="__main__":unittest.main()
