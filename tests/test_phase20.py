import hashlib,json,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace
from sokurank import __version__,windows_trial as w
from sokurank.recovery import write_json
from scripts import check_extracted as c

class Phase20Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.r=Path(t.name)
        self.game=self.r/"session";self.game.mkdir();(self.game/"sokurank").mkdir()
    def test_preflight_missing_files(self):
        r=w.preflight(self.r,self.r/"missing.exe",False,self.r)
        self.assertEqual(r["checks"]["stock_game"],"fail")
        self.assertEqual(r["checks"]["native_exports"],"fail")
        self.assertFalse(r["ready_for_manual_trial"]);self.assertFalse(r["game_executed"])
    def test_export_does_not_include_raw_logs(self):
        secret="SECRET player IP 192.0.2.1 C:/Users/Name"
        write_json(self.game/"session-state.json",{"phase":"ended","pid":12,"exit":{"kind":secret},"token":secret})
        write_json(self.game/"module-check.json",{"configured_modules":[{"key":secret,"loaded":True}],"builtin_giuroll_loaded":True,"other_named_giuroll_count":0,"paths":[secret]})
        write_json(self.game/"compatibility-check.json",{"tensokukan":{"unique_matches":1,"player":secret}})
        (self.game/"sokurank/startup-error.txt").write_text(secret)
        out=self.r/"report.json";manual=w.default_manual();manual["controller"]="pass"
        data=w.export_trial(out,{"checks":{"windows":"ok","stock_game":secret},"mode":"standalone"},manual,self.game)
        self.assertNotIn(secret,out.read_text())
        self.assertNotIn("192.0.2.1",out.read_text())
        self.assertEqual(data["manual_self_report"]["controller"],"pass")
        self.assertEqual(data["session_evidence"]["exit_kind"],"unknown")
        self.assertTrue(data["session_evidence"]["builtin_giuroll_loaded"])
        self.assertEqual(data["session_evidence"]["configured_modules_loaded"],1)
        self.assertFalse(data["release_validated"])
        self.assertFalse(data["ranked"])
    def test_invalid_manual(self):
        manual=w.default_manual();manual["controller"]="custom"
        with self.assertRaises(ValueError):w.validate_manual(manual)
    def make_zip(self,name="SokuMatch.exe",corrupt=False):
        p=self.r/"trial.zip";value=b"fixture"
        files=[{"path":name,"size":len(value),"sha256":hashlib.sha256(value).hexdigest() if not corrupt else "0"*64}]
        with zipfile.ZipFile(p,"w") as z:
            z.writestr(name,value);z.writestr("manifest.json",json.dumps({"version":__version__,"experimental":True,"files":files}))
        return p
    def test_extract_manifest_hash(self):
        d=self.r/"extract";d.mkdir()
        self.assertEqual(c.verify_and_extract(self.make_zip(),d),1)
        self.assertEqual((d/"SokuMatch.exe").read_bytes(),b"fixture")
        bad=self.r/"bad";bad.mkdir()
        with self.assertRaises(ValueError):c.verify_and_extract(self.make_zip(corrupt=True),bad)
    def test_path_traversal_and_windows_device(self):
        for n in ("../outside.exe","C:/x.exe","foo\\bar","NUL.txt","x:ads","a/../b","x."):
            self.assertFalse(c.safe_name(n),n)
        d=self.r/"extract";d.mkdir()
        with self.assertRaises(ValueError):c.verify_and_extract(self.make_zip("../outside.exe"),d)
        self.assertFalse((self.r/"outside.exe").exists())
    def test_fresh_extracted_smoke_requires_new_report(self):
        z=self.make_zip();out=self.r/"smoke.json"
        def run(args,**kw):
            self.assertEqual(Path(args[0]).read_bytes(),b"fixture")
            self.assertFalse(Path(args[2]).exists())
            write_json(args[2],{"schema":1,"version":__version__,"status":"pass","native_exports":True,"runtime_imports":True})
            return SimpleNamespace(returncode=0)
        with patch.object(c,"os",SimpleNamespace(name="nt")):
            self.assertEqual(c.check(z,out,runner=run)["status"],"pass")
            self.assertEqual(c.check(z,out,runner=Mock(return_value=SimpleNamespace(returncode=0)))["status"],"fail")
        self.assertFalse(json.loads(out.read_text())["release_validated"])
