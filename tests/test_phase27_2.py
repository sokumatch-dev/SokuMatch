import tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from sokurank.integration_bridge import Bridge
from sokurank import standalone as s
from sokurank.recovery import begin_session,finish_session
from sokurank.settings import NetworkSettings

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.work=tempfile.TemporaryDirectory();self.addCleanup(self.work.cleanup)
        root=Path(self.work.name);self.src=root/"stock";self.src.mkdir()
        self.game=self.src/"th123.exe";self.game.write_bytes(b"stock")
        for n in ("th123a.dat","th123b.dat","th123c.dat"):(self.src/n).write_bytes(b"data")
        self.proxy=root/"d3d9.dll";self.proxy.write_bytes(b"proxy")
        self.sessions=root/"sessions"
        p=patch.object(s,"GAME_MD5",s.digest(self.game,"md5"));p.start();self.addCleanup(p.stop)
    def stage(self):return s.prepare_runtime(self.game,self.sessions,NetworkSettings(),self.proxy)
    def test_same_path_and_clean_state(self):
        a=self.stage();begin_session(a,"standalone",True)
        (a/"sokurank"/"connect-return-status.txt").write_text("old")
        finish_session(a,0)
        b=self.stage();self.assertEqual(a,b);self.assertFalse((b/"sokurank"/"connect-return-status.txt").exists())
        old=list(self.sessions.glob("history-*"));self.assertEqual(len(old),1)
        self.assertTrue((old[0]/"sokurank"/"connect-return-status.txt").exists())
        self.assertEqual(self.game.read_bytes(),b"stock")
    def test_running_and_unknown_are_not_rotated(self):
        a=self.stage();begin_session(a,"standalone",True,pid=123)
        with self.assertRaises(ValueError):self.stage()
        self.assertTrue(a.is_dir())
    def test_failed_stage_preserves_old_runtime(self):
        a=self.stage();begin_session(a,"standalone",True);finish_session(a,0)
        (self.src/"th123c.dat").unlink()
        with self.assertRaises(ValueError):self.stage()
        self.assertTrue((a/"session-state.json").exists())
class ReturnTests(unittest.TestCase):
    def test_only_fresh_exact_ticket_without_battle(self):
        with tempfile.TemporaryDirectory() as d:
            b=Mock();b.folder=Path(d);b.lan=True;b.ticket.request_id="a"*32;b.ack=True;b.start_sent=False;b.read_evidence.return_value=None
            marker=b.folder/"connect-return-status.txt"
            marker.write_text(f"SRRETURN1\n{'a'*32}\n{int(time.time())}\n")
            self.assertTrue(Bridge.returned_before_battle(b,{"connected":False}))
            self.assertFalse(Bridge.returned_before_battle(b,{"connected":True}))
            b.read_evidence.return_value={"start":1}
            self.assertFalse(Bridge.returned_before_battle(b,{}))
            b.read_evidence.return_value=None
            marker.write_text(f"SRRETURN1\n{'b'*32}\n{int(time.time())}\n")
            self.assertFalse(Bridge.returned_before_battle(b,{}))
            marker.write_text(f"SRRETURN1\n{'a'*32}\n{int(time.time())-20}\n")
            self.assertFalse(Bridge.returned_before_battle(b,{}))
    def test_failure_clears_route_preference_and_no_auto_command(self):
        b=Mock();b.internet=True;b.readiness_protocol=False;b.details={"state":"cancelled"};b.tunnel=None
        Bridge.finish_connection_failure(b,{"route":"direct"})
        self.assertFalse(b.prefer_relay_next);self.assertEqual(b.state,"cancelled");self.assertFalse(b.auto_search)
        b.lobby.join.assert_not_called();b.write_status.assert_called_once()
        b.tunnel=Mock(route="direct");Bridge.finish_connection_failure(b,{"route":"relay"});self.assertFalse(b.prefer_relay_next)
    def test_stop_exact_ticket_then_terminal(self):
        b=Mock();b.mid="match";b.token="token";b.lobby.details.return_value={"state":"cancelled"}
        Bridge.cancel_returned(b,{"route":"direct"})
        b.lobby.stop.assert_called_once_with("token","match");b.finish_connection_failure.assert_called_once()
if __name__=="__main__":unittest.main()
