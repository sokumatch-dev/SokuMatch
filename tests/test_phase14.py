import tempfile,unittest
from pathlib import Path
from sokurank.connection import make_pair
from sokurank.desync import read_signal
from sokurank.lan_lobby import CoordinatorUnavailable
class DesyncSignalTests(unittest.TestCase):
    def test_scope_and_parse(self):
        a,b=make_pair("127.0.0.1",10800,"Alpha","Beta")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/("desync-"+a.request_id+".txt")
            self.assertEqual(read_signal(d,a),"unavailable")
            p.write_bytes(f"SRDESYNC1\n{a.request_id}\narmed\n".encode())
            self.assertEqual(read_signal(d,a),"armed")
            self.assertEqual(read_signal(d,b),"unavailable")
            p.write_bytes(f"SRDESYNC1\n{b.request_id}\nsuspected\n".encode())
            self.assertEqual(read_signal(d,a),"invalid")
            p.write_bytes(b"x"*129)
            self.assertEqual(read_signal(d,a),"invalid")
            p.write_bytes(f"SRDESYNC1\n{a.request_id}\nsuspected\n".encode())
            self.assertEqual(read_signal(d,a),"suspected")
    def test_retry_only_bound_automatic_report(self):
        self.assertTrue(CoordinatorUnavailable("report_giuroll_desync").retry_safe)
        self.assertTrue(CoordinatorUnavailable("rematch_resume").retry_safe)
        self.assertFalse(CoordinatorUnavailable("report_desync").retry_safe)
