import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from sokurank import public_release as r, __version__
from sokurank.recovery import write_json
from sokurank import direct_launch as dl
class Updater444(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.session=self.root/"userdata/sessions/direct-fixture";self.folder=self.session/"sokurank";self.folder.mkdir(parents=True)
        self.path=self.folder/"interruption-report.json"
        self.receipt=dict(schema=1,scope="b"*64,match_id="c"*32,request_id="d"*32,status="reported",state="disputed")
        write_json(self.session/"session-state.json",{"phase":"ended"})
        write_json(self.path,self.receipt)
        major,minor,patch_version=map(int,__version__.split("."))
        self.release={"version":f"{major}.{minor}.{patch_version+1}"}
    def startup(self):
        with patch.object(r,"signed_release",return_value=self.release),patch.object(dl,"assert_game_stopped"),patch.object(dl,"recover_direct"),patch.object(r,"install",return_value="new") as install:
            result=r.startup(self.root);install.assert_called_once_with(self.release,self.root);return result
    def test_terminal_report_kept_and_startup_allows_update(self):
        before=self.path.read_bytes();self.assertEqual(self.startup(),"new");self.assertEqual(self.path.read_bytes(),before)
    def test_pending_or_unfinished_or_active_blocked(self):
        for change in ({"status":"pending"},{"state":"playing"},{"scope":"broken"}):
            write_json(self.path,{**self.receipt,**change})
            with self.assertRaisesRegex(r.UpdateError,"pending_match_recovery"):self.startup()
        write_json(self.path,self.receipt);write_json(self.folder/"active-match.json",self.receipt)
        with self.assertRaisesRegex(r.UpdateError,"pending_match_recovery"):self.startup()
        (self.folder/"active-match.json").unlink()
        write_json(self.session/"session-state.json",{"phase":"running"})
        with self.assertRaisesRegex(r.UpdateError,"pending_match_recovery"):self.startup()
    def test_failure_stage(self):
        with patch.object(r,"signed_release",side_effect=ValueError("private")):
            with self.assertRaisesRegex(r.UpdateError,"^feed$"):r.startup(self.root)
        with patch.object(r,"signed_release",return_value=self.release),patch.object(dl,"assert_game_stopped",side_effect=ValueError("private")):
            with self.assertRaisesRegex(r.UpdateError,"^game_running$"):r.startup(self.root)
        with patch.object(r,"signed_release",return_value=self.release),patch.object(dl,"assert_game_stopped"),patch.object(dl,"recover_direct",side_effect=ValueError("private")):
            with self.assertRaisesRegex(r.UpdateError,"^local_cleanup$"):r.startup(self.root)
    def test_retry_only_transient(self):
        with patch.object(r,"fetch",side_effect=[r.TemporaryReleaseError(),b"ok"]) as f,patch.object(r.time,"sleep"):
            self.assertEqual(r.retry_fetch("/v1/release/feed",8192),b"ok");self.assertEqual(f.call_count,2)
        with patch.object(r,"fetch",side_effect=ValueError("bad")) as f:
            with self.assertRaises(ValueError):r.retry_fetch("/v1/release/feed",8192)
            self.assertEqual(f.call_count,1)
