import tempfile,unittest,json
from pathlib import Path
from unittest.mock import Mock
from sokurank.recovery import *
from sokurank.buildcheck import pe_info,verify_native
from sokurank.standalone import VENDOR
from sokurank.integration_bridge import report_interruption
class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name);self.dest=self.root/"session";self.dest.mkdir();self.folder=self.dest/"sokurank";self.folder.mkdir()
    def test_startup_and_exit(self):
        self.assertEqual(startup_status(self.folder,26)["stage"],"startup_timeout")
        (self.folder/"loader-status.txt").write_bytes(READY)
        self.assertEqual(startup_status(self.folder)["stage"],"giuroll_ready")
        (self.folder/"startup-error.txt").write_text("overlay_setup")
        self.assertEqual(startup_status(self.folder)["stage"],"native_error")
        begin_session(self.dest,"standalone",True);mark_running(self.dest,123)
        r=finish_session(self.dest,-1073741819)
        self.assertEqual(r["exit"]["kind"],"access_violation")
        self.assertEqual(r["exit"]["hex"],"0xC0000005")
        self.assertEqual(finish_session(self.dest,0),r)
    def test_recovery_previous_pid(self):
        begin_session(self.dest,"swrstoys",True);mark_running(self.dest,123)
        self.assertEqual(recover_sessions(self.root,lambda *_:"running")[0][1]["phase"],"running")
        self.assertEqual(recover_sessions(self.root,lambda *_:"unknown")[0][1]["process_check"],"unknown")
        write_json(self.folder/"active-match.json",{"schema":1,"match_id":"a"*32,"request_id":"b"*32,"status":"pending","scope":"scope"})
        r=recover_sessions(self.root,lambda *_:"gone")[0][1]
        self.assertEqual(r["exit"]["kind"],"launcher_lost")
        self.assertEqual(read_json(self.folder/"interruption-report.json")["status"],"pending")
    def test_zero_during_match_and_forced_stop(self):
        self.assertEqual(exit_info(0,True,True)["kind"],"exit_during_match")
        self.assertEqual(exit_info(0,True,True,True)["kind"],"user_forced_stop")
    def test_report_pending_then_safe_retry(self):
        b=Mock();b.lan=True;b.mid="a"*32;b.ticket.request_id="b"*32;b.state="connected";b.folder=self.folder
        b.config={"id":"player","server_ip":"127.0.0.1","server_port":10000,"token":"SECRET"};b.token="SECRET"
        b.lobby.report_game_exit.side_effect=OSError("offline")
        report_interruption(b)
        r=read_json(self.folder/"interruption-report.json")
        self.assertEqual(r["status"],"pending");self.assertTrue(b.exit_pending)
        self.assertNotIn("SECRET",(self.folder/"interruption-report.json").read_text())
        b.lobby.report_game_exit.side_effect=None;b.lobby.report_game_exit.return_value="disputed"
        b.lobby.details.return_value={"state":"disputed","reason":"game_interrupted"}
        report_interruption(b)
        self.assertEqual(read_json(self.folder/"interruption-report.json")["status"],"reported")
        self.assertFalse(b.exit_pending);b.lobby.candidate.assert_not_called()
    def test_scope_mismatch_rejected(self):
        write_json(self.folder/"interruption-report.json",{"schema":1,"scope":"wrong","match_id":"a"*32,"request_id":"b"*32,"status":"pending"})
        with self.assertRaises(ValueError):retry_interruption(self.folder,{"id":"player"})
    def test_pe_exports_actual_vendor(self):
        machine,exports=pe_info(VENDOR/"giuroll.dll")
        self.assertEqual(machine,0x14c);self.assertTrue({"InitializeByLoader","is_likely_desynced"}<=exports)
        bad=self.root/"bad.dll";bad.write_bytes(b"MZ")
        with self.assertRaises(ValueError):pe_info(bad)
