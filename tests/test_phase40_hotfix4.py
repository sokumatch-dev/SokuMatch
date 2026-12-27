import time,unittest
from unittest.mock import patch
from email.utils import formatdate
from sokurank.server_clock import ServerClock
from sokurank.matchmaking import MatchError
import test_internet_phase10 as fixture

class ClockTests(unittest.TestCase):
    def test_fast_and_slow_client_clock(self):
        for skew in (-120, .75, 300):
            c=ServerClock()
            self.assertTrue(c.observe(formatdate(1000,usegmt=True),wall=1000+skew,mono=20))
            self.assertAlmostEqual(c.to_server(1001+skew,wall=1002+skew,mono=22),1000.75)
            self.assertAlmostEqual(c.to_local(1030,wall=1002+skew,mono=22),1030+skew+.25)
    def test_bad_or_stale_sample_and_wall_jump(self):
        c=ServerClock()
        self.assertFalse(c.observe(None))
        with self.assertRaises(ValueError):c.offset(wall=1000,mono=20)
        c.observe(formatdate(1000,usegmt=True),wall=1000,mono=20)
        for wall,mono in ((1021,41),(1100,21)):
            with self.assertRaises(ValueError):c.offset(wall=wall,mono=mono)
        with self.assertRaises(ValueError):c.to_server(980,wall=1000,mono=20)

@unittest.skipUnless(fixture.shutil.which("openssl"),"OpenSSL required")
class RetryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.InternetTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_rejected_direct_reprobes_relay_and_requires_both_approvals(self):
        a,b=self.f.bridges;real=a.lobby.route_probe;routes=[]
        def route_probe(token,mid,route,result):
            routes.append(route)
            if route=="direct":raise MatchError("LAN coordinator rejected request")
            return real(token,mid,route,result)
        with patch.object(a.lobby,"route_probe",side_effect=route_probe):
            for p in (a,b):p.command("start_ranked","-")
            end=time.monotonic()+15
            while time.monotonic()<end and not all(p.state=="approval" for p in (a,b)):
                self.f.advance();time.sleep(.04)
            self.assertEqual([p.state for p in (a,b)],["approval","approval"])
            self.assertEqual([p.tunnel.route for p in (a,b)],["relay","relay"])
            self.assertIn("direct",routes);self.assertIn("relay",routes)
            self.assertEqual(a.probe_failure,"coordinator_rejected")
            self.assertFalse(a.details["accepted"]);self.assertFalse(b.details["accepted"])
            self.assertIsNone(a.ticket);self.assertIsNone(b.ticket)
