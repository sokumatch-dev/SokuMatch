import errno,threading,time,unittest
from unittest.mock import Mock,patch
from sokurank.relay import Relay,Tunnel,pack,transient_udp
from sokurank.connection import make_pair
from sokurank.lan_lobby import CoordinatorUnavailable
from sokurank.recommendation import recommend
from sokurank.probe import ProbeResult
import test_internet_phase10 as fixture

class TransportTests(unittest.TestCase):
    def test_udp_temporary_errors_not_invalid_handle(self):
        for code in (errno.ECONNREFUSED,errno.ECONNRESET,errno.EAGAIN):
            self.assertTrue(transient_udp(OSError(code,"temporary")))
        err=OSError("reset");err.winerror=10054
        self.assertTrue(transient_udp(err))
        self.assertFalse(transient_udp(OSError(errno.EBADF,"bad handle")))
    def test_relay_survives_icmp_from_previous_match(self):
        relay=Relay("127.0.0.1",0,lambda mid:None);self.addCleanup(relay.close)
        err=OSError("reset");err.winerror=10054
        original=relay.sock;fake=Mock()
        fake.recvfrom.side_effect=[err,(b"next-match",("127.0.0.1",12345)),OSError(errno.EBADF,"closed")]
        with patch.object(relay,"sock",fake),patch.object(relay,"handle") as handle:
            relay.serve(threading.Event())
            handle.assert_called_once_with(b"next-match",("127.0.0.1",12345))
    def test_incoming_local_unreachable_does_not_stop_tunnel(self):
        t=make_pair("127.0.0.1",10800,"Alpha","Beta")[0]
        tunnel=Tunnel(t,bytes(32),"127.0.0.1",12345);self.addCleanup(tunnel.close)
        tunnel.enable_game();sock=tunnel.local
        fake=Mock();fake.sendto.side_effect=[ConnectionRefusedError(errno.ECONNREFUSED,"unreachable"),None]
        tunnel.local=fake
        try:
            for seq in (1,2):tunnel.receive(pack(bytes(32),t.match_id,b"H",b"D",seq,b"data",server=True),tunnel.relay_addr)
            self.assertEqual(tunnel.local_udp_errors,1);self.assertEqual(fake.sendto.call_count,2)
            self.assertFalse(tunnel.stop.is_set())
        finally:tunnel.local=sock
    def test_initial_registration_retries_same_socket(self):
        ticket=make_pair("127.0.0.1",10800,"Alpha","Beta")[0];key=bytes(32)
        relay=Relay("127.0.0.1",0,lambda mid:{b"H":key,b"G":key,"game":False,"direct":False} if mid==ticket.match_id else None)
        self.addCleanup(relay.close)
        t=Tunnel(ticket,key,"127.0.0.1",relay.port);self.addCleanup(t.close)
        port=t.wan.getsockname()[1]
        self.assertFalse(t.start(allow_pending=True));self.assertFalse(t.stop.is_set())
        stop=threading.Event();thread=threading.Thread(target=relay.serve,args=(stop,),daemon=True);thread.start()
        self.addCleanup(thread.join,2);self.addCleanup(stop.set)
        self.assertTrue(t.registered.wait(4))
        self.assertEqual(t.wan.getsockname()[1],port);self.assertEqual(t.health,"ready")
    def test_recovery_health_and_advisory_margin(self):
        ticket=make_pair("127.0.0.1",10800,"Alpha","Beta")[0]
        t=Tunnel(ticket,bytes(32),"127.0.0.1",12345);self.addCleanup(t.close)
        t.health="ready";t.enable_game();self.assertEqual(t.peer_health(),"ready")
        t.game_started-=5;self.assertEqual(t.peer_health(),"peer_unreachable")
        t.last_peer_relay_ok=time.monotonic();self.assertEqual(t.peer_health(),"ready")
        t.live["relay"].extend([20,21,22]);self.assertIsNotNone(t.diagnostics()["live_rtt"])
        t.health="recovering";self.assertIsNone(t.diagnostics()["live_rtt"])
        p=ProbeResult(5,5,60,80,4,0,"127.0.0.1",20000,time.time())
        q=ProbeResult(5,4,60,80,4,20,"127.0.0.1",20000,time.time())
        self.assertEqual(recommend(q).budget_frames,recommend(p).budget_frames+1)
    def test_retry_scope(self):
        for method in ("route_report","route_fallback","route_reprobe","route_probe","echo_ready","route_preference"):
            self.assertTrue(CoordinatorUnavailable(method).retry_safe)
        for method in ("join_v2","route_accept","rematch_vote","report_desync"):
            self.assertFalse(CoordinatorUnavailable(method).retry_safe)

@unittest.skipUnless(fixture.shutil.which("openssl"),"OpenSSL required")
class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.InternetTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_join_reply_lost_then_poll_not_duplicate(self):
        f=self.f;a=f.a
        real=a.lobby.join
        def lost(token,mode):
            real(token,mode);raise CoordinatorUnavailable("join_v2")
        with patch.object(a.lobby,"join",side_effect=lost) as join:
            with self.assertRaises(CoordinatorUnavailable) as error:a.command("start_ranked","-")
            self.assertTrue(error.exception.retry_safe);self.assertEqual(a.state,"waiting")
            f.b.command("start_ranked","-");f.advance(5)
            self.assertEqual(join.call_count,1)
            self.assertEqual([b.state for b in f.bridges],["approval","approval"])
    def test_route_report_lost_fixed_verdict(self):
        f=self.f;a=f.a;real=a.lobby.route_report;calls=[]
        def lost(token,mid,verdict):
            calls.append(verdict);real(token,mid,verdict)
            if len(calls)==1:raise CoordinatorUnavailable("route_report")
        with patch.object(a.lobby,"route_report",side_effect=lost):
            a.command("start_ranked","-")
            f.b.command("start_ranked","-")
            for _ in range(8):
                for b in f.bridges:
                    try:b.tick()
                    except CoordinatorUnavailable as exc:self.assertTrue(exc.retry_safe)
            self.assertEqual(len(calls),2);self.assertEqual(calls[0],calls[1])
            self.assertEqual([b.state for b in f.bridges],["approval","approval"])
