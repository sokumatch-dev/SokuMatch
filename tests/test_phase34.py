import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from sokurank.recovery import write_json,read_json
from sokurank.recovery_resume import receipt,previous
from sokurank.integration_bridge import Bridge
from sokurank.matchmaking import MatchError
from sokurank.lan_lobby import CoordinatorUnavailable
import test_phase25 as fixture

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SettlementTests()
        self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.handshake()
        f=self.f
        self.sessions=Path(f.temp.name)/"sessions"
        self.old=self.sessions/"direct-001"/"sokurank";self.old.mkdir(parents=True)
        self.new=self.sessions/"direct-002"/"sokurank";self.new.mkdir(parents=True)
        self.p=self.old/"interruption-report.json"
        write_json(self.old.parent/"session-state.json",{"phase":"ended"})
        self.config={"id":f.players[0]["id"],"name":"Alpha","token":f.a,"server_ip":"127.0.0.1","server_port":8443,"invite_trusted":True}
        self.write()
    def write(self,status="pending",**extra):
        write_json(self.p,receipt(self.config,self.f.mid,self.f.ht.request_id,status,**extra))
    def bridge(self):
        proc=Mock(pid=123);proc.poll.return_value=None
        with patch("sokurank.lan_lobby.LanClient",return_value=self.f.l):
            b=Bridge(self.new,self.config,proc,host_detector=Mock())
        b.start_echo=Mock()
        (self.new/"menu-status.txt").write_text("ready")
        return b
    def test_pending_recovered_without_rating_or_auto_vote(self):
        f=self.f;b=self.bridge();b.tick()
        self.assertTrue(b.recovered);self.assertEqual(b.state,"disputed")
        self.assertEqual(read_json(self.p)["status"],"reported")
        self.assertEqual(f.l.details(f.a,f.mid)["rematch"],"available")
        self.assertIsNone(b.ticket);f.assert_unrated()
        b.command("rematch",f.mid);self.assertEqual(f.l.details(f.a,f.mid)["rematch"],"waiting")
        f.l.rematch_vote(f.b,f.mid);b.tick()
        self.assertEqual(b.state,"waiting_rematch")
        new=f.l.rematch_resume(f.b);self.assertEqual(new["state"],"offered")
        b.tick()
        self.assertEqual(b.state,"probing");self.assertNotEqual(b.mid,f.mid)
        self.assertTrue(read_json(self.p)["reviewed"]);self.assertIsNone(b.ticket)
        b.start_echo.assert_called_once();f.assert_unrated()
    def test_dismiss_and_no_reopen(self):
        b=self.bridge();b.tick()
        with self.assertRaises(MatchError):b.command("recovery_dismiss","wrong")
        b.command("recovery_dismiss",self.f.mid)
        self.assertEqual(b.state,"idle");self.assertFalse(b.recovered)
        self.assertIsNone(previous(self.new,self.config,self.f.l));self.f.assert_unrated()
    def test_pending_vote_must_cancel(self):
        b=self.bridge();b.tick();b.command("rematch",self.f.mid)
        with self.assertRaises(MatchError):b.command("recovery_dismiss",self.f.mid)
        b.command("rematch_cancel",self.f.mid);b.command("recovery_dismiss",self.f.mid)
        self.assertEqual(b.state,"idle")
    def test_completed_result_never_rolled_back(self):
        f=self.f;f.submit();f.now+=fixture.RESULT_GRACE;f.vote(f.a,f.ht);f.vote(f.b,f.gt)
        self.assertIsNone(previous(self.new,self.config,f.l))
        self.assertEqual(f.ledger(),1);self.assertEqual(f.l.profile(f.a)["rating"],1516)
    def test_other_account_and_unended_session(self):
        f=self.f
        self.assertIsNone(previous(self.new,{**self.config,"id":"another"},f.l))
        write_json(self.old.parent/"session-state.json",{"phase":"running"})
        self.assertIsNone(previous(self.new,self.config,f.l))
        self.assertEqual(f.l.details(f.a,f.mid)["state"],"playing")
    def test_desync_detected_before_exit(self):
        f=self.f;f.l.report_giuroll_desync(f.a,f.mid,f.ht.request_id)
        self.write("reported",state="disputed")
        b=self.bridge();b.tick()
        self.assertTrue(b.recovered);self.assertEqual(b.details["reason"],"desync_reported")
        f.assert_unrated()
    def test_unavailable_retry_does_not_mark_reviewed(self):
        l=Mock();l.report_game_exit.side_effect=CoordinatorUnavailable("report_game_exit")
        with self.assertRaises(CoordinatorUnavailable):previous(self.new,self.config,l)
        self.assertEqual(read_json(self.p)["status"],"pending")
        self.assertNotIn("reviewed",read_json(self.p))
