import json
import tempfile
import unittest
from pathlib import Path
from sokurank.diagnostic_report import connection_snapshot, service_request

class DiagnosticTest(unittest.TestCase):
    def test_snapshot_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Path(tmp); f=s/"sokurank";f.mkdir()
            p=f/"integration-status.ini"
            p.write_text("[Integration]\nupdated_at=100\ncoordinator=ready\nstate=waiting\nroute=direct\nping=12.5\nloss=nan\nlive_loss=101\nmessage=secret_token\nopponent=private_name\nmatch_id=private_id\nserver_ip=192.0.2.1\n",encoding="utf-16")
            d=connection_snapshot(f,105)
            self.assertEqual(d["snapshot"],"fresh")
            self.assertEqual(d["ping"],12.5)
            self.assertIsNone(d["loss"])
            self.assertIsNone(d["live_loss"])
            self.assertIsNone(d["message"])
            self.assertIsNone(connection_snapshot(f,111)["ping"])
            self.assertNotIn("opponent",d)
            self.assertNotIn("match_id",d)
            r=f/"diagnostic-export-request.txt"
            r.write_bytes(b"wrong")
            self.assertFalse(service_request(s))
            self.assertFalse((s/"diagnostic-share.json").exists())
            r.write_bytes(b"SRDIAG1\n")
            self.assertTrue(service_request(s))
            self.assertFalse(r.exists())
            raw=(s/"diagnostic-share.json").read_text()
            self.assertEqual(json.loads(raw)["version"],"1.0.10")
            for forbidden in ("secret_token","private_id","private_name","192.0.2.1",tmp):
                self.assertNotIn(forbidden,raw)
            self.assertIn("status=saved",(f/"diagnostic-export-status.ini").read_text(encoding="utf-16"))
    def test_malformed_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"integration-status.ini"
            p.write_bytes(b"bad")
            self.assertEqual(connection_snapshot(tmp),{"snapshot":"unavailable"})
