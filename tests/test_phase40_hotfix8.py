import test_phase40 as base
import unittest,time,json
from sokurank.evidence import MatchEvidence
from sokurank.internet_lobby import InternetLobby

class Series(base.ContinuousInternetTrial):
    test_six_ranked_matches_plus_interruption_without_bridge_restart=None
    def evidence(self,host,guest,winner,i):
        for b in (host,guest):
            t=b.ticket;r="host" if t.role=="host" else "client"
            gid="game-"+t.match_id+"-"+r+str(i)
            ev=MatchEvidence(t,require_start_identity=True,variable_profiles=True);ev.dispatch("dispatched")
            common=dict(role=r,game_id=gid,self_profile=("練習" if b is host else "別名")+str(i),opponent_profile=("別名" if b is host else "練習")+str(i),
                        self_character_id=6 if b is host else i%2,opponent_character_id=i%2 if b is host else 6)
            ev.feed(dict(event="game_observed",**common))
            result=ev.feed(dict(event="result_candidate",self_rounds=2 if b is winner else 1,opponent_rounds=1 if b is winner else 2,**common))
            folder=b.folder/"evidence"/t.request_id
            if i:folder=folder/f"game-{i}"
            folder.mkdir(parents=True)
            ev.start["series_index"]=i
            (folder/"bound-start.json").write_text(json.dumps(ev.start))
            (folder/"bound-candidate.json").write_text(json.dumps(result))

    def test_direct(self):self.play(False)
    def test_relay(self):self.play(True)
    def play(self,relay):
        for b in self.bridges:
            b.config["force_relay"]=relay
            b.command("start_ranked","-")
        self.ready("relay" if relay else "direct")
        h,g=self.dispatch()
        tunnels=[b.tunnel for b in self.bridges]
        before=1500
        for i in range(3):
            self.evidence(h,g,h if i!=1 else g,i)
            self.until(lambda:all(b.details.get("series_index")==i+1 for b in self.bridges))
            self.assertEqual(tunnels,[b.tunnel for b in self.bridges])
            self.assertTrue(all(b.state=="connected" and time.monotonic()<b.tunnel.gate_until for b in self.bridges))
            h.lobby.series_confirm(h.token,h.mid,h.ticket.request_id,i,"game-"+h.mid+"-host"+str(i))
            with InternetLobby(self.f.dbroot) as l:
                self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],i+1)
                self.assertEqual(l.one("SELECT count(*) n FROM active")["n"],2)
                after=l.profile(h.token)["rating"]
                self.assertTrue(after<before if i==1 else after>before)
                self.assertEqual(after+l.profile(g.token)["rating"],3000)
                before=after
        for b in (h,g):
            folder=b.folder/"evidence"/b.ticket.request_id/"game-2"
            c=json.loads((folder/"bound-candidate.json").read_text())
            (folder/"bound-return.json").write_text(json.dumps({**{k:c[k] for k in ("match_id","request_id","game_id")},"state":"complete_candidate","observed_at":time.time()}))
            self.f.advance()
            if b is h:self.assertTrue(all(x.tunnel for x in self.bridges))
        self.until(lambda:all(b.state=="complete" for b in self.bridges))
        self.counts(3)
        self.assertEqual(h.lobby.dashboard(h.token)["matchups"],[[6,0,2,0,0,0],[6,1,0,1,0,0]])
        self.assertEqual(g.lobby.dashboard(g.token)["matchups"],[[0,6,0,2,0,0],[1,6,1,0,0,0]])
        self.assertEqual(h.details["rating_after"],before)
        self.assertEqual(len(h.lobby.dashboard(h.token)["history"]),3)
    def test_free_and_mismatch(self):
        for b in self.bridges:b.command("start_free","-")
        self.ready("direct")
        h,g=self.dispatch()
        self.evidence(h,g,h,0)
        self.evidence(h,g,g,1)
        path=g.folder/"evidence"/g.ticket.request_id/"game-1"/"bound-candidate.json"
        data=json.loads(path.read_text())
        data.update(own_rounds=1,opponent_rounds=2)
        path.write_text(json.dumps(data))
        self.until(lambda:all(b.state=="disputed" for b in self.bridges))
        dash=h.lobby.dashboard(h.token)
        self.assertEqual([x["state"] for x in dash["history"]],["disputed","complete"])
        self.assertEqual(dash["me"]["rating"],1500)
        self.assertEqual(dash["matchups"],[[6,0,0,0,1,0]])
        with InternetLobby(self.f.dbroot) as l:
            self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],0)
