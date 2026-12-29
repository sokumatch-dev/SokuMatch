import hashlib,json,unittest
from types import SimpleNamespace
from unittest.mock import Mock
from sokurank.result_delivery import ResultDelivery,rank_fields,settled_fields
from sokurank.lan_lobby import CoordinatorUnavailable
from sokurank.matchmaking import MatchError

class Delivery(unittest.TestCase):
    def setUp(self):
        self.ticket=SimpleNamespace(request_id="req",role="host")
        self.body=dict(match_id="mid",request_id="req",role="host",game_id="game",own_rounds=2,opponent_rounds=1)
        self.d=ResultDelivery();self.d.capture("mid",self.ticket,0,self.body)
        self.lobby=Mock();self.details=dict(state="playing",series_index=0)
    def submit(self):
        self.d.submit(self.lobby,"token","mid",self.ticket,0,self.details)
    def test_failure_before_commit_retries_exact_body(self):
        self.lobby.candidate.side_effect=[CoordinatorUnavailable("candidate"),"playing"]
        with self.assertRaises(CoordinatorUnavailable):self.submit()
        self.assertFalse(self.d.acknowledged)
        original=dict(self.body)
        self.body["own_rounds"]=0 # mutated source cannot alter queued payload
        with self.assertRaises(MatchError):self.d.capture("mid",self.ticket,0,self.body)
        self.submit()
        self.assertEqual([c.args[2] for c in self.lobby.candidate.call_args_list],[original,original])
        self.assertTrue(self.d.acknowledged)
    def test_response_lost_after_commit_receipt_avoids_resend(self):
        self.lobby.candidate.side_effect=CoordinatorUnavailable("candidate")
        with self.assertRaises(CoordinatorUnavailable):self.submit()
        self.details["own_candidate_sha256"]=hashlib.sha256(self.d.raw.encode("utf8")).hexdigest()
        self.submit()
        self.assertEqual(self.lobby.candidate.call_count,1)
        self.assertTrue(self.d.acknowledged)
    def test_mismatched_receipt_and_advanced_game_never_resend(self):
        self.details["own_candidate_sha256"]="0"*64
        with self.assertRaises(MatchError):self.submit()
        self.details.update(own_candidate_sha256=None,series_index=1)
        with self.assertRaises(MatchError):self.submit()
        self.details.update(state="complete",series_index=0)
        with self.assertRaises(MatchError):self.submit()
        self.lobby.candidate.assert_not_called()
    def test_scope_and_projection(self):
        self.assertFalse(self.d.current("other",self.ticket,0))
        self.assertFalse(self.d.current("mid",self.ticket,1))
        self.assertEqual(rank_fields(dict(rating=1500,wins=3,losses=2))["rank_rate"],"60.0%")
        self.assertEqual(rank_fields(dict(rating=1500,wins=True,losses=2)),{})
        result=dict(index=4,result="win",own_rounds=2,opponent_rounds=1,rating_before=1500,rating_after=1516,rating_delta=16)
        self.assertEqual(settled_fields(result)["settled_game"],5)
        result["rating_delta"]=17
        self.assertEqual(settled_fields(result),{})

import test_phase40_hotfix8 as base
class ReceiptIntegration(base.Series):
    test_direct=None;test_relay=None;test_free_and_mismatch=None
    def test_lost_reply_after_commit_does_not_duplicate_or_lose_result(self):
        from sokurank.internet_lobby import InternetLobby
        for b in self.bridges:b.command("start_ranked","-")
        self.ready("direct");h,g=self.dispatch()
        self.evidence(h,g,h,0)
        send=h.lobby.candidate
        calls=[]
        def lost(*args):
            calls.append(args)
            send(*args)
            raise CoordinatorUnavailable("candidate")
        h.lobby.candidate=lost
        for _ in range(50):
            try:self.f.advance()
            except CoordinatorUnavailable:break
        else:self.fail("no injected result failure")
        self.assertEqual(len(calls),1)
        self.assertFalse(h.candidate_sent)
        # Server acknowledged the exact candidate; client should not re-send.
        self.until(lambda:all(b.details.get("series_index")==1 for b in self.bridges))
        self.assertEqual(len(calls),1)
        info=h.details
        self.assertEqual(info["last_settled"]["index"],0)
        self.assertEqual(info["last_settled"]["result"],"win")
        self.assertEqual(info["rank_stats"]["wins"],1)
        with InternetLobby(self.f.dbroot) as l:
            self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],1)
        h.lobby.candidate=send
        self.evidence(h,g,g,1)
        self.until(lambda:all(b.details.get("series_index")==2 for b in self.bridges))
        self.assertEqual(h.details["last_settled"]["result"],"loss")
        # The series is still active by design, with exactly two rating events.
        self.assertEqual(h.lobby.series_depart(h.token,h.mid,h.ticket.request_id,2),"complete")
        self.until(lambda:all(b.state=="complete" for b in self.bridges))
        self.counts(2)

if __name__=="__main__":unittest.main()
