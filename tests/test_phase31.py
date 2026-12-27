import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from sokurank.giuroll_live import select,allowed_hashes
from sokurank.standalone import VENDOR,GIUROLL_SHA256
from sokurank.recovery_vault import identity
from sokurank.recovery import write_json
class Phase31Tests(unittest.TestCase):
    def test_stock(self):
        self.assertEqual(select(VENDOR,True)[1],GIUROLL_SHA256)
        self.assertIn(GIUROLL_SHA256,allowed_hashes())
    def test_pinned_live_not_silently_replaced(self):
        with tempfile.TemporaryDirectory() as d,patch("sokurank.giuroll_live.LIVE_SHA256","a"*64):
            path=Path(d)/"giuroll-live.dll";path.write_bytes(b"modified")
            with self.assertRaises(ValueError):select(d)
    def test_exact_invite_identity(self):
        with tempfile.TemporaryDirectory() as d:
            ref=Path(d)/"ref.json";write_json(ref,{"sha256":"a"*64})
            c={"invite_reference":str(ref),"server_ip":"127.0.0.1","server_port":8443,"name":"Test"}
            old=identity(c);write_json(ref,{"sha256":"b"*64})
            self.assertNotEqual(old,identity(c))
    @unittest.skipUnless(__import__("os").name=="nt","Windows only")
    def test_dpapi_roundtrip(self):
        from sokurank.recovery_vault import crypt
        secret=b"private-test-token"
        encrypted=crypt(secret,True)
        self.assertNotIn(secret,encrypted)
        self.assertEqual(crypt(encrypted,False),secret)
