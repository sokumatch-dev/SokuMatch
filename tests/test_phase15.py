import tempfile,unittest,hashlib
from pathlib import Path
from sokurank.mod_inventory import inspect_existing,summary
from sokurank.dashboard import render_snapshot
class ModInventoryTests(unittest.TestCase):
    def test_read_only_existing_swrstoys(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);game=root/"th123.exe";game.write_bytes(b"fixture")
            ini=root/"SWRSToys.ini";ini.write_bytes("[Modules]\r\n;old=giuroll.dll\r\ngiuroll=modules/giuroll/giuroll.dll\r\n".encode("cp932"))
            (root/"modules").mkdir();(root/"d3d9.dll").write_bytes(b"not executable")
            before=hashlib.sha256(ini.read_bytes()).digest()
            i=inspect_existing(game)
            self.assertTrue(i.swrstoys_ini and i.modules_dir and i.giuroll_configured and i.ini_readable)
            self.assertEqual(i.proxy_names,("d3d9.dll",))
            self.assertIn("読み込まない",summary(i));self.assertEqual(before,hashlib.sha256(ini.read_bytes()).digest())
        self.assertFalse(inspect_existing("missing.exe").swrstoys_ini)
    def test_disabled_and_oversize(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);game=root/"th123.exe";game.touch();ini=root/"swrstoys.ini"
            ini.write_text(";giuroll=modules/giuroll.dll\n")
            self.assertFalse(inspect_existing(game).giuroll_configured)
            ini.write_bytes(b"x"*131073)
            self.assertFalse(inspect_existing(game).ini_readable)
    def test_dashboard_counts(self):
        with tempfile.TemporaryDirectory() as d:
            render_snapshot(d,dict(trial_only=True,me=dict(name="A",rating=1500,wins=0,losses=0),ranking=[],history=[],characters=[]))
            data=(Path(d)/"dashboard-status.ini").read_text(encoding="utf-16")
            for k in ("rank_count","hist_count","char_count"):self.assertIn(k+"=0",data)
