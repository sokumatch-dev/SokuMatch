import unittest,tempfile,json,zipfile,hashlib
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace
from sokurank import __version__, startup_probe as p
from sokurank.recovery import write_json,READY
from scripts import start_local_trial as t
from sokurank.standalone import digest

class StartupProbeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.folder=self.root/"sokurank";self.folder.mkdir()
        self.modules={"mode":"standalone","builtin_giuroll_loaded":True,"proxy_loaded":True,"other_named_giuroll_count":0}
    def classify(self,**kw):
        args=dict(process="running",visible=True,modules=self.modules,trace="standalone_init_returned_true",native_error=False,notification=True)
        args.update(kw);return p.classify(**args)
    def test_proof_distinction(self):
        self.assertEqual(self.classify(),"standalone_init_observed")
        self.modules.update(mode="swrstoys",sokurank_module_loaded=True)
        self.assertEqual(self.classify(trace="swrstoys_loaded_abi_verified"),"swrstoys_loaded_abi_only")
        self.assertEqual(self.classify(),"loader_notification_only")
    def test_no_ready_false_positive(self):
        self.assertEqual(self.classify(visible=False),"waiting_for_window")
        self.assertEqual(self.classify(notification=False),"waiting_for_module")
        self.assertEqual(self.classify(native_error=True),"native_error")
        self.assertEqual(self.classify(trace="standalone_init_returned_false"),"native_error")
        self.assertEqual(self.classify(process="gone"),"process_unavailable")
        self.assertEqual(self.classify(modules=None),"inspection_unavailable")
        self.modules["other_named_giuroll_count"]=1
        self.assertEqual(self.classify(),"duplicate_named_giuroll")
        self.modules.update(other_named_giuroll_count=0,mode="swrstoys",sokurank_module_loaded=False)
        self.assertEqual(self.classify(trace="swrstoys_loaded_abi_verified"),"waiting_for_module")
    def test_capture_fixture(self):
        (self.folder/"loader-status.txt").write_bytes(READY)
        (self.folder/"giuroll-trace.txt").write_text("standalone_init_returned_true")
        with patch.object(p,"windows_pid_state",return_value="running"),patch.object(p,"module_paths",return_value=[]),patch.object(p,"assess_modules",return_value=self.modules),patch.object(p,"windows_visible",return_value=True):
            r=p.capture(self.root,123)
            self.assertTrue(r["init_return_observed"])
            self.assertFalse(r["gameplay_verified"])
            self.assertEqual(json.loads((self.root/"startup-probe.json").read_text()),r)
        with patch.object(p,"windows_pid_state",return_value="gone"):
            r=p.capture(self.root,123)
            self.assertFalse(r["init_return_observed"])
            self.assertEqual(r["state"],"process_unavailable")
    def test_trial_launch_bound_to_smoke(self):
        archive=self.root/"local.zip";value=b"fixture"
        with zipfile.ZipFile(archive,"w") as z:
            z.writestr("SokuMatch.exe",value)
            z.writestr("manifest.json",json.dumps({"version":__version__,"experimental":True,"files":[{"path":"SokuMatch.exe","size":len(value),"sha256":hashlib.sha256(value).hexdigest()}]}))
        report=self.root/"smoke.json"
        write_json(report,{"version":__version__,"status":"pass","stage":"extracted_self_test_complete","archive_sha256":digest(archive)})
        runner=Mock()
        with patch.object(t,"os",SimpleNamespace(name="nt")):
            dest=t.start_local_trial(archive,report,self.root/"trial",runner=runner)
            self.assertEqual((dest/"SokuMatch.exe").read_bytes(),value)
            runner.assert_called_once()
            archive.write_bytes(b"changed")
            with self.assertRaises(ValueError):t.start_local_trial(archive,report,self.root/"trial",runner=runner)
            runner.assert_called_once()
