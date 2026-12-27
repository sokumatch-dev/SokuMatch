import tempfile, unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from sokurank.matchmaking import LocalMatchmaking,MatchError,BUILD,rank_window,elo_delta

class MatchTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
    self.path=Path(self.tmp.name)/"rank.sqlite"
    self.now=1000
    self.m=LocalMatchmaking(self.path,lambda:self.now);self.addCleanup(self.m.close)
    self.a=self.m.create_player("miso");self.b=self.m.create_player("demo")
    self.c=self.m.create_player("outsider")
    self.at,self.bt,self.ct=(x["token"] for x in (self.a,self.b,self.c))
 def pair(self,mode="ranked"):
    self.assertEqual(self.m.join(self.at,mode)["state"],"waiting")
    o=self.m.join(self.bt,mode);self.assertEqual(o["state"],"offered")
    return o["id"]
 def play(self,mode="ranked"):
    mid=self.pair(mode);self.m.respond(self.at,mid,True)
    self.assertEqual(self.m.respond(self.bt,mid,True)["state"],"ready")
    self.assertEqual(self.m.acknowledge(self.at,mid)["state"],"ready")
    self.assertEqual(self.m.acknowledge(self.bt,mid)["state"],"playing")
    return mid
 def complete(self,mode="ranked"):
    mid=self.play(mode)
    self.assertEqual(self.m.report_simulated(self.at,mid,2,1,"sim:one")["state"],"playing")
    self.assertEqual(self.m.profile(self.at)["rating"],1500)
    end=self.m.report_simulated(self.bt,mid,1,2,"sim:two");self.assertEqual(end["state"],"complete")
    return mid,end
 def test_rating(self):
    mid,end=self.complete()
    self.assertEqual(end["winner"],self.a["id"])
    self.assertEqual(self.m.profile(self.at)["rating"],1516)
    self.assertEqual(self.m.profile(self.bt)["rating"],1484)
    self.assertEqual(self.m.profile(self.at)["wins"],1)
    self.assertEqual(self.m.profile(self.bt)["losses"],1)
    self.assertEqual(self.m.history(self.at)[0]["id"],mid)
    self.assertEqual(self.m.ranking()[0]["id"],self.a["id"])
 def test_replay_idempotent(self):
    mid,_=self.complete()
    for _ in range(5):
        self.assertEqual(self.m.report_simulated(self.bt,mid,1,2,"sim:two")["state"],"complete")
    self.m.report_simulated(self.bt,mid,2,0,"sim:other")
    self.assertEqual(self.m.profile(self.at)["rating"],1516)
 def test_free_no_rating(self):
    _,r=self.complete("free")
    self.assertEqual(r["guest_delta"],0)
    self.assertEqual(self.m.profile(self.bt)["rating"],1500)
    self.assertEqual(self.m.profile(self.at)["wins"],0)
 def test_mismatch(self):
    mid=self.play()
    self.m.report_simulated(self.at,mid,2,1,"sim:one")
    self.assertEqual(self.m.report_simulated(self.bt,mid,2,1,"sim:two")["state"],"disputed")
    self.assertEqual(self.m.profile(self.at)["rating"],1500)
 def test_conflicting_repeat(self):
    mid=self.play()
    self.m.report_simulated(self.at,mid,2,1,"sim:one")
    self.assertEqual(self.m.report_simulated(self.at,mid,2,0,"sim:other")["state"],"disputed")
 def test_early_report(self):
    mid=self.pair()
    self.assertEqual(self.m.report_simulated(self.at,mid,2,1,"sim:one")["state"],"offered")
    self.assertEqual(self.m.one("SELECT count(*) n FROM reports")["n"],0)
 def test_no_real_observation(self):
    mid=self.play()
    for own,opp,ev in ((2,2,"sim:x"),(True,2,"sim:x"),(2,0,"real-game-id")):
        with self.assertRaises(MatchError):self.m.report_simulated(self.at,mid,own,opp,ev)
 def test_decline(self):
    mid=self.pair();self.m.respond(self.at,mid,False)
    self.assertEqual(self.m.get(self.bt,mid)["state"],"cancelled")
    self.assertEqual(self.m.poll(self.bt)["state"],"idle")
 def test_outsider(self):
    mid=self.pair()
    for f in (self.m.get,self.m.acknowledge,self.m.abort):
        with self.assertRaises(MatchError):f(self.ct,mid)
    with self.assertRaises(MatchError):self.m.respond(self.ct,mid,True)
 def test_wrong_token(self):
    with self.assertRaises(MatchError):self.m.poll("x"*40)
 def test_modes_and_regions(self):
    self.m.join(self.at,"ranked","JP")
    self.m.join(self.bt,"free","JP")
    self.assertEqual(self.m.join(self.ct,"ranked","NA")["state"],"waiting")
    self.assertEqual(self.m.poll(self.at)["state"],"waiting")
 def test_build(self):
    self.m.join(self.at,"ranked")
    self.m.join(self.bt,"ranked",build=BUILD+"-other")
    self.assertEqual(self.m.poll(self.at)["state"],"waiting")
 def test_wait_window(self):
    self.m.db.execute("UPDATE players SET rating=1700 WHERE id=?",(self.b["id"],))
    self.m.join(self.at,"ranked");self.m.join(self.bt,"ranked")
    self.assertEqual(self.m.poll(self.at)["state"],"waiting")
    self.now+=30
    self.assertEqual(self.m.poll(self.at)["state"],"offered")
 def test_queue_timeout(self):
    self.m.join(self.at,"free")
    self.now+=180;self.assertEqual(self.m.poll(self.at)["state"],"idle")
 def test_offer_timeout(self):
    mid=self.pair();self.now+=30
    self.assertEqual(self.m.respond(self.at,mid,True)["state"],"expired")
    self.assertEqual(self.m.join(self.at,"ranked")["state"],"waiting")
 def test_connection_timeout(self):
    mid=self.pair();self.m.respond(self.at,mid,True);self.m.respond(self.bt,mid,True)
    self.now+=120;self.assertEqual(self.m.acknowledge(self.at,mid)["state"],"expired")
 def test_play_timeout(self):
    mid=self.play();self.now+=1800
    self.assertEqual(self.m.get(self.at,mid)["state"],"expired")
    self.assertEqual(self.m.profile(self.at)["rating"],1500)
 def test_abort(self):
    mid=self.play();self.assertEqual(self.m.abort(self.at,mid)["state"],"cancelled")
    self.assertEqual(self.m.report_simulated(self.bt,mid,2,1,"sim:r")["state"],"cancelled")
 def test_repeat_evidence(self):
    self.complete();mid=self.play()
    with self.assertRaises(MatchError):self.m.report_simulated(self.at,mid,2,1,"sim:one")
 def test_duplicate_join(self):
    mid=self.pair();self.assertEqual(self.m.join(self.at,"free")["id"],mid)
    self.assertEqual(self.m.one("SELECT count(*) n FROM active")["n"],2)
 def test_concurrent_pair(self):
    tokens=[self.at,self.bt,self.ct]
    def work(t):
        with LocalMatchmaking(self.path,lambda:self.now) as m:return m.join(t,"ranked")
    with ThreadPoolExecutor(3) as pool:list(pool.map(work,tokens))
    self.assertEqual(self.m.one("SELECT count(*) n FROM matches")["n"],1)
    self.assertEqual(self.m.one("SELECT count(*) n FROM active")["n"],2)
    self.assertEqual(self.m.one("SELECT count(*) n FROM queue")["n"],1)
 def test_concurrent_results(self):
    mid=self.play()
    def report(t):
        with LocalMatchmaking(self.path,lambda:self.now) as m:
            return m.report_simulated(t,mid,2,0,"sim:a") if t==self.at else m.report_simulated(t,mid,0,2,"sim:b")
    with ThreadPoolExecutor(2) as pool:list(pool.map(report,[self.at,self.bt]))
    self.assertEqual(self.m.profile(self.at)["rating"],1516)
    self.assertEqual(self.m.profile(self.bt)["rating"],1484)
    self.assertEqual(self.m.get(self.at,mid)["state"],"complete")
 def test_helpers(self):
    self.assertEqual(rank_window(0),100);self.assertEqual(rank_window(9999),600)
    self.assertEqual(elo_delta(1500,1500,True),16)
