import tempfile,unittest,socket,time
from pathlib import Path
from sokurank.integration import IntegrationLobby
from sokurank.integration_bridge import Bridge
from sokurank.matchmaking import MatchError
from sokurank.probe import ProbeResult
from sokurank.connection import native_request

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as a,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as b:
            a.bind(("127.0.0.1",0));b.bind(("127.0.0.1",0))
            with IntegrationLobby.initialize(self.root/"lobby") as lobby:
                self.ac=lobby.create_endpoint("Alpha",a.getsockname()[1],10800)
                self.bc=lobby.create_endpoint("Beta",b.getsockname()[1],10800)
        self.bridges=[]
        for cfg in (self.ac,self.bc):
            folder=self.root/cfg["name"];folder.mkdir()
            (folder/"loader-status.txt").write_bytes(b"giuroll=0.6.18\ninitialized=1\n")
            (folder/"connect-adapter-status.txt").write_bytes(b"ready\n")
            bridge=Bridge(folder,cfg);self.bridges.append(bridge);self.addCleanup(bridge.close)
        self.a,self.b=self.bridges
    def advance(self):
        for x in self.bridges:x.tick()
    def offer(self,mode="ranked"):
        self.a.command("start_"+mode,"-");self.b.command("start_"+mode,"-")
        for _ in range(4):self.advance()
        self.assertEqual(self.a.state,"approval");self.assertEqual(self.b.state,"approval")
        self.assertEqual(self.a.mid,self.b.mid)
        self.assertGreaterEqual(self.a.probe.received,3);self.assertEqual(self.a.probe.host,"127.0.0.1")
    def assert_no_native(self,x):self.assertFalse((x.folder/"connect-request.txt").exists())
    def fake_ack(self,x,ack="dispatched"):
        (x.folder/"connect-result.txt").write_bytes(f"SRCONNECT1\n{x.ticket.request_id}\n{ack}\n".encode())
    def test_end_to_end(self):
        self.offer()
        host,guest=sorted(self.bridges,key=lambda x: x.details["ticket"]["role"],reverse=True)
        self.assertEqual(host.details["ticket"]["role"],"host")
        self.assert_no_native(host);self.assert_no_native(guest)
        guest.command("accept",guest.mid);self.advance()
        self.assert_no_native(host);self.assert_no_native(guest)
        host.command("accept",host.mid);self.advance()
        self.assertTrue((host.folder/"connect-request.txt").exists());self.assert_no_native(guest)
        self.assertIsNone(host.lobby.reserve(host.token,host.mid))
        self.fake_ack(host);self.advance()
        self.assertEqual(host.state,"host_confirm");self.assert_no_native(guest)
        host.command("host_ready",host.mid);self.advance()
        self.assertTrue((guest.folder/"connect-request.txt").exists())
        self.fake_ack(guest);self.advance();self.advance()
        self.assertEqual(host.state,"dispatched");self.assertEqual(guest.state,"dispatched")
        self.assertEqual(host.lobby.profile(host.token)["rating"],1500)
        self.assertEqual(guest.lobby.profile(guest.token)["rating"],1500)
        with self.assertRaises(MatchError):guest.lobby.report_simulated()
        with self.assertRaises(MatchError):host.command("start_ranked","-")
    def test_decline_and_stale(self):
        self.offer("free")
        with self.assertRaises(MatchError):self.a.command("accept","0"*32)
        self.a.command("decline",self.a.mid);self.advance()
        self.assertEqual(self.a.state,"cancelled");self.assertEqual(self.b.state,"cancelled")
        self.assert_no_native(self.a);self.assert_no_native(self.b)
    def test_unmatched_modes_and_cancel(self):
        self.a.command("start_ranked","-");self.b.command("start_free","-");self.advance()
        self.assertEqual(self.a.state,"waiting");self.assertEqual(self.b.state,"waiting")
        self.a.command("cancel","-");self.assertEqual(self.a.state,"cancelled")
    def test_no_approval_before_probes(self):
        self.a.command("start_ranked","-");self.b.command("start_ranked","-")
        with self.assertRaises(MatchError):self.b.lobby.respond(self.b.token,self.b.mid,True)
        self.assertIsNone(self.b.lobby.reserve(self.b.token,self.b.mid))
    def test_native_rejection_stops_guest(self):
        self.offer()
        host=next(x for x in self.bridges if x.details["ticket"]["role"]=="host")
        guest=next(x for x in self.bridges if x is not host)
        host.command("accept",host.mid);guest.command("accept",guest.mid);self.advance()
        self.fake_ack(host,"rejected");self.advance();self.advance()
        self.assertEqual(host.state,"failed");self.assertEqual(guest.state,"cancelled")
        self.assert_no_native(guest)
    def test_invalid_probe_and_deadline(self):
        self.offer()
        t=self.a.details["ticket"];p=self.a.probe
        invalid=ProbeResult(p.sent,p.received,p.median_ms,p.max_ms,p.jitter_ms,p.loss_pct,p.host,10800,p.measured_at)
        with self.assertRaises(MatchError):self.a.lobby.submit_probe(self.a.token,self.a.mid,invalid)
        self.a.command("accept",self.a.mid);self.b.command("accept",self.b.mid);self.advance()
        host=next(x for x in self.bridges if x.details["ticket"]["role"]=="host")
        lines=(host.folder/"connect-request.txt").read_text().splitlines()
        self.assertLessEqual(int(lines[-1]),host.details["deadline"])
        with self.assertRaises(ValueError):native_request(host.ticket,100,99)
    def test_file_protocol(self):
        (self.a.folder/"integration-request.txt").write_bytes(b"start_free\n-\n")
        self.a.consume();self.assertEqual(self.a.state,"waiting")
        self.assertFalse((self.a.folder/"integration-processing.txt").exists())
        (self.a.folder/"integration-request.txt").write_bytes(b"accept\n"+b"1"*32+b"\n")
        self.a.consume();self.assertEqual(self.a.message,"action_rejected")

if __name__=="__main__":unittest.main()
