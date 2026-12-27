import tempfile,unittest,time
from pathlib import Path
from unittest.mock import Mock
from sokurank.match_policy import *
from sokurank.matchmaking import rank_window,MatchError
from sokurank.integration_bridge import Bridge
from sokurank.probe import ProbeResult

def probe(rtt,received=5):
    return ProbeResult(5,received,rtt,rtt,0,0,"127.0.0.1",20000,time.time())

class PolicyTests(unittest.TestCase):
    def test_limit_storage_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"match-policy.json"
            self.assertEqual(load_limit(p),0)
            for v in PING_LIMITS:
                save_limit(p,v);self.assertEqual(load_limit(p),v)
            self.assertEqual(next_limit(300),0)
            p.write_text('{"schema":1,"max_ping":true}')
            with self.assertRaises(ValueError):load_limit(p)
    def test_threshold_and_no_measurement(self):
        self.assertEqual(assess_ping(probe(80),80),"ok")
        self.assertEqual(assess_ping(probe(80.01),80),"over")
        self.assertEqual(assess_ping(probe(20,2),80),"unmeasured")
        self.assertEqual(assess_ping(probe(float("nan")),80),"unmeasured")
        self.assertTrue(allowed(None,0))
        self.assertFalse(allowed(None,80))
    def test_existing_rank_widen(self):
        self.assertEqual([rank_window(x) for x in (0,14,15,30,150,999)],[100,100,150,200,600,600])
    def make_bridge(self):
        b=Bridge.__new__(Bridge);b.lan=True;b.internet=True;b.mid="match";b.used=False;b.sent=False;b.ticket=None
        b.state="approval";b.token="token";b.lobby=Mock();b.tunnel=None;b.ping_limit=80;b.policy_error=False
        b.probe=probe(100);b.write_status=Mock();b.tick=Mock();b.close_echo=Mock();b.close_tunnel=Mock()
        return b
    def test_bridge_blocks_above_limit(self):
        b=self.make_bridge()
        with self.assertRaises(MatchError):b.command("accept","match")
        b.lobby.respond.assert_not_called()
        b.probe=probe(80);b.command("accept","match")
        b.lobby.respond.assert_called_once_with("token","match",True)
    def test_unconfirmed_abort_cannot_retry(self):
        b=self.make_bridge()
        b.lobby.details.return_value={"state":"ready"}
        with self.assertRaises(MatchError):b.fail_preflight_transport({"state":"offered"})
        b.close_tunnel.assert_not_called()
        self.assertEqual(b.state,"approval")
    def test_exact_offer_abort_and_no_auto_requeue(self):
        b=self.make_bridge();b.auto_search=True;b.lobby.details.return_value={"state":"cancelled"}
        self.assertFalse(b.fail_preflight_transport({"state":"ready"}))
        b.lobby.abort.assert_not_called()
        self.assertTrue(b.fail_preflight_transport({"state":"offered"}))
        b.lobby.abort.assert_called_once_with("token","match")
        self.assertEqual(b.state,"cancelled");self.assertTrue(b.prefer_relay_next);self.assertFalse(b.auto_search)
        b.lobby.join.assert_not_called()

import test_internet_phase10 as fixture
from unittest.mock import patch
from dataclasses import replace
from sokurank.relay import Tunnel

@unittest.skipUnless(fixture.shutil.which("openssl"),"OpenSSL required")
class LocalTlsTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.InternetTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_high_direct_rtt_remeasures_relay(self):
        f=self.f;f.a.ping_limit=50
        measure=Tunnel.measure
        def simulated(tunnel,*args,**kwargs):
            p=measure(tunnel,*args,**kwargs)
            if (kwargs.get("route") or tunnel.route)=="direct":
                return replace(p,median_ms=100,max_ms=100)
            return p
        with patch.object(Tunnel,"measure",simulated):
            f.a.command("start_ranked","-");f.b.command("start_ranked","-")
            deadline=time.monotonic()+12
            while time.monotonic()<deadline and not all(b.state=="approval" for b in f.bridges):
                f.advance();time.sleep(.1)
        self.assertEqual([b.state for b in f.bridges],["approval","approval"])
        self.assertEqual([b.tunnel.probe_route for b in f.bridges],["relay","relay"])
        self.assertFalse(f.a.lobby.details(f.a.token,f.a.mid)["accepted"])
    def test_stopped_tunnel_cancels_exact_offer(self):
        f=self.f
        f.a.command("start_ranked","-");f.b.command("start_ranked","-")
        deadline=time.monotonic()+12
        while time.monotonic()<deadline and not all(b.state=="approval" for b in f.bridges):
            f.advance();time.sleep(.1)
        self.assertEqual([b.state for b in f.bridges],["approval","approval"])
        old=f.a.mid;f.a.tunnel.stop.set()
        f.a.tick();f.b.tick()
        self.assertEqual(f.a.state,"cancelled")
        self.assertEqual(f.b.state,"cancelled")
        self.assertTrue(f.a.prefer_relay_next)
        self.assertFalse(f.a.used)
        self.assertEqual(f.a.lobby.details(f.a.token,old)["state"],"cancelled")
        f.a.command("start_ranked","-");f.b.command("start_ranked","-")
        deadline=time.monotonic()+12
        while time.monotonic()<deadline and not all(b.state=="approval" for b in f.bridges):
            f.advance();time.sleep(.1)
        self.assertEqual([b.state for b in f.bridges],["approval","approval"])
        self.assertNotEqual(f.a.mid,old)
        self.assertEqual([b.tunnel.probe_route for b in f.bridges],["relay","relay"])
