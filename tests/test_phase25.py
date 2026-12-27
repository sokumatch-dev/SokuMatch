"""Clock-controlled verification of real coordinator transitions (no game binary)."""
import json
import tempfile
import unittest
from pathlib import Path
from sokurank.lan_lobby import LanLobby, RESULT_GRACE, RESULT_CONFIRM_TTL
from sokurank.matchmaking import MatchError
from sokurank.probe import ProbeResult
from sokurank.dashboard import render_snapshot

class SettlementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)/"room"
        with LanLobby.initialize(self.folder) as l:
            self.players=[l.create_endpoint("Alpha",10801,10800,"192.168.7.1"),l.create_endpoint("Beta",10802,10800,"192.168.7.2")]
        self.now=1000.
        self.l=LanLobby(self.folder,clock=lambda:self.now)
        self.addCleanup(self.l.close)
    def handshake(self,mode="ranked"):
        l=self.l
        a,b=[p["token"] for p in self.players]
        l.join(a,mode);self.now+=1
        mid=l.join(b,mode)["id"]
        self.mid=mid;self.a=a;self.b=b
        for token in (a,b):l.echo_ready(token,mid)
        for token in (a,b):
            d=l.details(token,mid);t=d["ticket"]
            l.submit_probe(token,mid,ProbeResult(5,5,25.,30.,2.,0.,t["peer_ip"],t["peer_probe_port"],self.now))
        l.respond(a,mid,True);l.respond(b,mid,True)
        self.ht=l.reserve(a,mid)[0]
        # A lost reserve response returns the identical immutable ticket to the same role.
        self.assertEqual(l.reserve(a,mid)[0],self.ht)
        self.assertIsNone(l.reserve(b,mid))
        l.native_ack(a,mid,"dispatched");l.native_ack(a,mid,"dispatched")
        self.assertIsNone(l.reserve(a,mid))
        with self.assertRaises(MatchError):l.native_ack(a,mid,"rejected")
        l.host_observed(a,mid,self.ht.request_id)
        self.gt=l.reserve(b,mid)[0]
        l.native_ack(b,mid,"dispatched");l.native_ack(b,mid,"dispatched")
        l.host_observed(a,mid,self.ht.request_id)
        self.assertEqual(l.details(a,mid)["state"],"playing")
        self.assertEqual(l.details(a,mid)["result_protocol"],2)
    def submit(self, mismatch=False):
        self.results=[]
        for token,t,x,y,own,other in ((self.a,self.ht,6,0,2,1),(self.b,self.gt,0,6,2 if mismatch else 1,1 if mismatch else 2)):
            ev=dict(match_id=self.mid,request_id=t.request_id,game_id="game-"+t.role,role=t.role,
                    own_profile=t.self_profile,opponent_profile=t.opponent_profile,own_character=x,opponent_character=y)
            self.l.battle_start(token,self.mid,ev)
            self.results.append(dict(ev,own_rounds=own,opponent_rounds=other,verified=False,ranked=False,source="lan_test_observer"))
        self.assertEqual(self.l.candidate(self.a,self.mid,self.results[0]),"playing")
        return self.l.candidate(self.b,self.mid,self.results[1])
    def vote(self,token,t):return self.l.confirm_result(token,self.mid,t.request_id)
    def ledger(self):return self.l.one("SELECT count(*) n FROM trial_rating_events")["n"]
    def assert_unrated(self):
        self.assertEqual(self.ledger(),0)
        for p in self.players:
            self.assertEqual(self.l.profile(p["token"])["rating"],1500)
    def test_two_votes_grace_duplicate_and_durable_ledger(self):
        self.handshake();self.assertEqual(self.submit(),"playing");self.assert_unrated()
        self.assertGreater(self.l.details(self.a,self.mid)["result_review_remaining"],0)
        with self.assertRaises(MatchError):self.vote(self.a,self.ht)
        self.now+=RESULT_GRACE
        with self.assertRaises(MatchError):self.vote(self.a,self.gt)
        self.assertEqual(self.vote(self.a,self.ht),"playing")
        self.assertEqual(self.vote(self.a,self.ht),"playing")
        self.assert_unrated()
        with LanLobby(self.folder,clock=lambda:self.now) as reopened:
            self.assertTrue(reopened.details(self.a,self.mid)["own_result_confirmed"])
            self.assertEqual(reopened.confirm_result(self.b,self.mid,self.gt.request_id),"complete")
        self.assertEqual(self.vote(self.b,self.gt),"complete")
        self.assertEqual(self.l.candidate(self.a,self.mid,self.results[0]),"complete")
        self.assertEqual(self.ledger(),1)
        self.assertEqual(self.l.profile(self.a)["rating"],1516)
        self.assertEqual(self.l.profile(self.b)["rating"],1484)
        self.assertEqual(self.l.dashboard(self.a)["characters"][6]["ranked_wins"],1)
        self.assertEqual(self.l.dashboard(self.a)["history"][0]["delta"],16)
    def test_desync_after_candidates_and_one_confirmation(self):
        self.handshake();self.submit();self.now+=RESULT_GRACE;self.vote(self.a,self.ht)
        self.assertEqual(self.l.report_giuroll_desync(self.b,self.mid,self.gt.request_id),"disputed")
        self.assertEqual(self.vote(self.b,self.gt),"disputed");self.assert_unrated()
        self.assertEqual(self.l.dashboard(self.a)["history"][0]["reason"],"desync_reported")
        self.assertEqual(self.l.dashboard(self.a)["characters"][6]["ranked_wins"],0)
    def test_exit_before_second_vote_is_interruption(self):
        self.handshake();self.submit();self.now+=RESULT_GRACE;self.vote(self.a,self.ht)
        self.assertEqual(self.l.report_game_exit(self.b,self.mid,self.gt.request_id),"disputed")
        self.assertEqual(self.vote(self.b,self.gt),"disputed");self.assert_unrated()
    def test_confirmation_timeout_is_disputed_and_unrated(self):
        self.handshake();self.submit();self.now+=RESULT_CONFIRM_TTL+1
        d=self.l.details(self.a,self.mid)
        self.assertEqual(d["state"],"disputed");self.assertEqual(d["reason"],"result_confirmation_timeout")
        self.assertEqual(self.vote(self.b,self.gt),"disputed");self.assert_unrated()
        render_snapshot(Path(self.temp.name),self.l.dashboard(self.a))
        self.assertIn("未確定",(Path(self.temp.name)/"dashboard-status.ini").read_text(encoding="utf-16"))
        self.assertNotIn("2-1",(Path(self.temp.name)/"dashboard-status.ini").read_text(encoding="utf-16"))
    def test_no_automatic_finalize_after_review(self):
        self.handshake();self.submit();self.now+=RESULT_GRACE+10
        for token in (self.a,self.b):self.assertEqual(self.l.details(token,self.mid)["state"],"playing")
        self.assert_unrated()
    def test_free_result_updates_history_only(self):
        self.handshake("free");self.submit();self.now+=RESULT_GRACE
        self.vote(self.a,self.ht);self.assertEqual(self.vote(self.b,self.gt),"complete")
        self.assert_unrated();self.assertEqual(self.l.dashboard(self.a)["characters"][6]["free_wins"],1)
    def test_disagreement_never_opens_review(self):
        self.handshake();self.assertEqual(self.submit(mismatch=True),"disputed")
        self.assertFalse(self.l.details(self.a,self.mid)["result_confirm_ready"])
        self.assert_unrated()
    def test_stale_baseline_between_votes(self):
        self.handshake();self.submit();self.now+=RESULT_GRACE;self.vote(self.a,self.ht)
        self.l.db.execute("UPDATE players SET rating=1600 WHERE id=?",(self.players[0]["id"],))
        self.assertEqual(self.vote(self.b,self.gt),"disputed")
        self.assertEqual(self.ledger(),0)
        self.assertEqual(self.l.details(self.a,self.mid)["reason"],"rating_integrity_mismatch")

if __name__=="__main__":unittest.main()
