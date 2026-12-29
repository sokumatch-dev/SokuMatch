"""Synthetic five-game observations and series departures; no production or game access."""
import json,time,unittest
from dataclasses import replace
from unittest.mock import Mock,patch
from sokurank.engine import Observer,Sample
from sokurank.integration_bridge import Bridge,NATIVE_DEPART_GRACE
from sokurank.matchmaking import MatchError
import test_phase40_hotfix8 as base

class ReplayObservation(unittest.TestCase):
    def test_five_games_three_then_change_character(self):
        t=[0.]
        o=Observer(clock=lambda:t[0],start_identity="observed",start_stable_seconds=.15,
                   ko_stable_seconds=.6,read_grace_seconds=.6,dedup_window_seconds=12,continuous_replay=True)
        def feed(sample,n=1):
            out=[]
            for _ in range(n):t[0]+=.05;out.extend(o.feed(sample))
            return out
        events=[]
        for i in range(5):
            s=Sample(13,4,0,6 if i<3 else 7,2,0,0,"A","B",(100+i,200+i,300+i))
            if i in (0,3):events+=feed(Sample(8,4))
            events+=feed(s,24)
            events+=feed(replace(s,mode=5,left_win=2,right_win=1),18)
            # Repeated final samples are never a new result.
            events+=feed(replace(s,mode=5,left_win=2,right_win=1),10)
            t[0]+=30
        starts=[e for e in events if e["event"]=="game_observed"]
        results=[e for e in events if e["event"]=="result_candidate"]
        self.assertEqual(len(starts),5);self.assertEqual(len(results),5)
        self.assertEqual([e["self_character_id"] for e in results],[6,6,6,7,7])
        self.assertEqual(len(set(e["game_id"] for e in results)),5)
        self.assertEqual([e["game_id"] for e in starts],[e["game_id"] for e in results])
    def test_score_reset_same_allocation_never_counts(self):
        o=Observer(continuous_replay=True)
        s=Sample(13,4,0,6,2,0,0,"A","B",(100,200,300))
        o.feed(Sample(8,4));o.feed(s)
        ko=replace(s,mode=5,left_win=2)
        for _ in range(3):o.feed(ko)
        for _ in range(30):self.assertEqual(o.feed(s),[])
        for _ in range(30):self.assertEqual(o.feed(ko),[])
        self.assertEqual(len([e for e in o.events if e["event"]=="result_candidate"]),1)
    def test_reused_allocation_requires_stable_zero_and_first_round(self):
        for scene,comm,pre in ((13,4,8),(14,5,9)):
            t=[0.]
            o=Observer(clock=lambda:t[0],continuous_replay=True,start_identity="observed",
                       start_stable_seconds=.15,ko_stable_seconds=.6,dedup_window_seconds=12)
            def feed(sample,n=1):
                for _ in range(n):t[0]+=.05;o.feed(sample)
            s=Sample(scene,comm,0,6,2,0,0,"A","B",(100,200,300))
            ko=replace(s,mode=5,left_win=2)
            feed(Sample(pre,comm));feed(s,24);feed(ko,20)
            # A long transient sampling gap and a temporary invalid state
            # cannot erase the completed-game anchor.
            feed(None,60);feed(replace(s,left_id=-1))
            feed(s,60);feed(ko,20)
            self.assertEqual(len([e for e in o.events if e["event"]=="result_candidate"]),1)
            # Real-looking replay with reused addresses: stable zero and a
            # separately observed first round before the final KO.
            feed(s,60);feed(replace(s,left_win=1),20);feed(ko,20)
            starts=[e for e in o.events if e["event"]=="game_observed"]
            results=[e for e in o.events if e["event"]=="result_candidate"]
            self.assertEqual(len(starts),2);self.assertEqual(len(results),2)
            self.assertNotEqual(starts[0]["game_id"],starts[1]["game_id"])
            self.assertEqual(starts[1]["game_id"],results[1]["game_id"])
    def test_changed_allocation_after_invalid_transition(self):
        t=[0.]
        o=Observer(clock=lambda:t[0],continuous_replay=True,start_identity="observed",start_stable_seconds=.15)
        def feed(s,n=1):
            for _ in range(n):t[0]+=.05;o.feed(s)
        s=Sample(13,4,0,6,2,0,0,"A","B",(100,200,300))
        feed(Sample(8,4));feed(s,10);feed(replace(s,mode=5,left_win=2),10)
        feed(None,60);feed(Sample(12,4));feed(replace(s,battle_key=(101,201,301)),20)
        self.assertEqual(len([e for e in o.events if e["event"]=="game_observed"]),2)
    def test_no_initial_battle_without_pre(self):
        o=Observer(continuous_replay=True)
        s=Sample(13,4,0,6,2,0,0,"A","B",(100,200,300))
        for _ in range(30):self.assertEqual(o.feed(s),[])
        for _ in range(30):self.assertEqual(o.feed(replace(s,mode=5,left_win=2)),[])

class Departure(base.Series):
    # Only targeted tests run from this subclass.
    test_direct=None;test_relay=None;test_free_and_mismatch=None
    def test_one_side_native_depart_after_five_and_switch_free(self):
        for b in self.bridges:b.command("start_ranked","-")
        self.ready("direct");h,g=self.dispatch()
        for i in range(5):
            self.evidence(h,g,h if i%2==0 else g,i)
            self.until(lambda:all(b.details.get("series_index")==i+1 for b in self.bridges))
        mid=h.mid;ticket=h.ticket
        # Wrong ticket must not release the other player's active row.
        with self.assertRaises(MatchError):h.lobby.series_depart(h.token,mid,g.ticket.request_id,5)
        # Stale departure must not act on new generation.
        self.assertEqual(h.lobby.series_depart(h.token,mid,ticket.request_id,4),"playing")
        # Force elapsed grace via controlled monotonic state only; real TLS request.
        h.depart_key=(ticket.request_id,5);h.depart_since=time.monotonic()-NATIVE_DEPART_GRACE-1
        (h.folder/"connect-return-status.txt").write_text(f"SRRETURN1\n{ticket.request_id}\n{int(time.time())}\n")
        self.until(lambda:all(b.state=="complete" for b in self.bridges))
        self.counts(5)
        # Late duplicate departure is a no-op, not an extra settlement.
        h.lobby.series_depart(h.token,mid,ticket.request_id,5)
        self.counts(5)
        for b in self.bridges:
            b.command("start_free","-")
        self.until(lambda:all((b.folder/"rearm-request.txt").is_file() for b in self.bridges))
        for b in self.bridges:
            request=b.ticket.request_id
            (b.folder/"rearm-request.txt").rename(b.folder/"rearm-processing.txt")
            # Native adapter writes raw LF bytes; Windows text mode would change them to CRLF.
            (b.folder/"rearm-result.txt").write_bytes(f"SRREARM1\n{request}\nready\n".encode("ascii"))
        self.ready("direct")
        self.assertTrue(all(b.mode=="free" and b.mid!=mid for b in self.bridges))
    def test_partial_next_game_then_delayed_peer_and_unfinished_departure(self):
        from sokurank.internet_lobby import InternetLobby
        for b in self.bridges:b.command("start_ranked","-")
        self.ready("direct");h,g=self.dispatch()
        self.evidence(h,g,h,0)
        self.until(lambda:all(b.details.get("series_index")==1 for b in self.bridges))
        self.evidence(h,g,g,1)
        peer=g.folder/"evidence"/g.ticket.request_id/"game-1"
        staged={name:(peer/name).read_bytes() for name in ("bound-start.json","bound-candidate.json")}
        for name in staged:(peer/name).unlink()
        self.until(lambda:h.candidate_sent and h.lobby.details(h.token,h.mid)["candidate_count"]==1)
        with InternetLobby(self.f.dbroot) as l:
            self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],1)
        for name,data in staged.items():(peer/name).write_bytes(data)
        self.until(lambda:all(b.details.get("series_index")==2 for b in self.bridges))
        self.evidence(h,g,h,2)
        peer=g.folder/"evidence"/g.ticket.request_id/"game-2"
        for name in ("bound-start.json","bound-candidate.json"):(peer/name).unlink()
        self.until(lambda:h.candidate_sent and h.lobby.details(h.token,h.mid)["candidate_count"]==1)
        self.assertEqual(h.lobby.series_depart(h.token,h.mid,h.ticket.request_id,2),"disputed")
        self.until(lambda:all(b.state=="disputed" for b in self.bridges))
        self.counts(2,1)

    def test_departure_preserves_both_candidates(self):
        for b in self.bridges:b.command("start_ranked","-")
        self.ready("direct");h,g=self.dispatch()
        self.evidence(h,g,h,0)
        self.until(lambda:all(b.candidate_sent for b in self.bridges))
        self.assertEqual(h.lobby.series_depart(h.token,h.mid,h.ticket.request_id,0),"playing")
        self.until(lambda:all(b.details.get("series_index")==1 for b in self.bridges))
        self.assertEqual(h.lobby.series_depart(h.token,h.mid,h.ticket.request_id,1),"complete")
        self.until(lambda:all(b.state=="complete" for b in self.bridges))
        self.counts(1)

if __name__=="__main__":unittest.main()
