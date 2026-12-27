import http.client,urllib.parse,json,shutil,socket,subprocess,tempfile,threading,time,unittest
from pathlib import Path
from sokurank.internet_lobby import InternetLobby,InternetClient
from sokurank.lan_lobby import make_server
from sokurank.integration_bridge import Bridge
from sokurank.host_ready import HostReady
from sokurank.relay import Relay,pack,unpack,Window
from sokurank.probe import ProbeResult
from sokurank.matchmaking import MatchError
from sokurank.recommendation import recommend
from sokurank.evidence import MatchEvidence

def udp_port():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:s.bind(("127.0.0.1",0));return s.getsockname()[1]
def tcp_port():
    with socket.socket() as s:s.bind(("127.0.0.1",0));return s.getsockname()[1]

class UnitTests(unittest.TestCase):
    def test_frames_replay_and_tamper(self):
        key=bytes(32);mid="1"*32
        frame=pack(key,mid,b"H",b"D",1,b"game")
        self.assertEqual(unpack(key,frame)[4],b"game")
        self.assertIsNone(unpack(key,frame,server=True));self.assertIsNone(unpack(bytes([1])*32,frame))
        self.assertIsNone(unpack(key,frame[:-1]+bytes([frame[-1]^1])))
        w=Window();self.assertTrue(w.accept(70));self.assertTrue(w.accept(65));self.assertFalse(w.accept(65));self.assertFalse(w.accept(1))
    def test_advice(self):
        p=ProbeResult(5,5,60,80,4,0,"127.0.0.1",20000,time.time())
        a=recommend(p);self.assertEqual(a.budget_frames,3);self.assertEqual(a.delay,1);self.assertEqual(a.rollback,3)
        self.assertEqual(recommend(ProbeResult(5,2,80,100,10,60,"127.0.0.1",20000,time.time())).quality,"unavailable")
        self.assertEqual(recommend(ProbeResult(5,5,1000,1200,20,0,"127.0.0.1",20000,time.time())).quality,"too_high")
    def test_expiring_session(self):
        with tempfile.TemporaryDirectory() as d:
            with InternetLobby.initialize(Path(d)/"db") as l:l.create_account("alpha","Alpha","validpassword1")
            now=[100]
            with InternetLobby(Path(d)/"db",clock=lambda:now[0]) as l:
                a=l.login("alpha","validpassword1")
                with self.assertRaises(MatchError):l.login("alpha","wrongpassword1")
                b=l.login("alpha","validpassword1")
                with self.assertRaises(MatchError):l.auth(a["token"])
                self.assertEqual(l.auth(b["token"])["name"],"Alpha")
                now[0]+=43201
                with self.assertRaises(MatchError):l.auth(b["token"])

@unittest.skipUnless(shutil.which("openssl"),"OpenSSL CLI needed for ephemeral TLS test")
class InternetTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.dbroot=self.root/"db";ports=[udp_port(),udp_port()]
        while ports[0]==ports[1] or any(20000<=p<21000 for p in ports):ports=[udp_port(),udp_port()]
        with InternetLobby.initialize(self.dbroot) as l:
            l.create_account("alpha","Alpha","validpassword1",ports[0]);l.create_account("beta","Beta","validpassword2",ports[1])
        cert=self.root/"cert.pem";key=self.root/"key.pem"
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1","-keyout",str(key),"-out",str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def policy(mid):
            with InternetLobby(self.dbroot) as l:return l.relay_policy(mid)
        self.relay=Relay("127.0.0.1",0,policy);stop=threading.Event();worker=threading.Thread(target=self.relay.serve,args=(stop,),daemon=True);worker.start()
        self.addCleanup(self.relay.close);self.addCleanup(worker.join,1);self.addCleanup(stop.set)
        from sokurank.discord_oauth import DiscordOAuth
        oauth=DiscordOAuth("123456789012345678","test-secret","https://example.com/v1/discord/callback",exchange=lambda code:"123456789012345678")
        with InternetLobby(self.dbroot) as l:l.link_discord("alpha","123456789012345678")
        port=tcp_port();server=make_server(self.dbroot,"127.0.0.1",port,str(cert),str(key),lobby_class=InternetLobby,internet=True,oauth=oauth)
        threading.Thread(target=server.serve_forever,daemon=True).start();self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        cfg=dict(server_ip="127.0.0.1",server_port=port,relay_ip="127.0.0.1",relay_port=self.relay.port,ca_file=str(cert))
        client=InternetClient(cfg)
        with self.assertRaises(MatchError):client.login("alpha","wrongpassword1")
        self.bridges=[];self.rows={}
        for user,pw in (("alpha","validpassword1"),("beta","validpassword2")):
            config=client.login(user,pw);folder=self.root/user;folder.mkdir()
            (folder/"loader-status.txt").write_bytes(b"giuroll=0.6.18\ninitialized=1\n")
            (folder/"connect-adapter-status.txt").write_bytes(b"ready\n")
            rows=[];self.rows[config["name"]]=rows
            b=Bridge(folder,config,host_detector=HostReady(folder,321,lambda rows=rows:rows))
            self.bridges.append(b);self.addCleanup(b.close)
        self.a,self.b=self.bridges
    def advance(self,n=1):
        for _ in range(n):
            for b in self.bridges:b.tick()
    def ack(self,b):
        (b.folder/"connect-request.txt").rename(b.folder/"connect-processing.txt")
        (b.folder/"connect-result.txt").write_bytes(f"SRCONNECT1\n{b.ticket.request_id}\ndispatched\n".encode())
    def test_discord_tls_callback_and_poll(self):
        client=InternetClient(self.a.config)
        f=client.discord_start();state=urllib.parse.parse_qs(urllib.parse.urlsplit(f["url"]).query)["state"][0]
        self.assertEqual(client.discord_poll(f["poll"])["status"],"pending")
        conn=http.client.HTTPSConnection(client.cfg["server_ip"],client.cfg["server_port"],context=client.context)
        try:
            conn.request("GET","/v1/discord/callback?"+urllib.parse.urlencode({"state":state,"code":"fake"}))
            resp=conn.getresponse();self.assertEqual(resp.status,200);resp.read()
        finally:conn.close()
        result=client.discord_poll(f["poll"]);self.assertEqual(result["status"],"complete")
        self.assertEqual(client.profile(result["session"]["token"])["name"],"Alpha")
        with self.assertRaises(MatchError):client.discord_poll(f["poll"])
    def test_route_change_before_both_accept_requires_reapproval(self):
        self.a.command("start_ranked","-");self.b.command("start_ranked","-");self.advance(5)
        self.assertEqual([b.state for b in self.bridges],["approval","approval"])
        self.a.command("accept",self.a.mid)
        self.assertTrue(self.a.lobby.details(self.a.token,self.a.mid)["accepted"])
        self.b.lobby.route_fallback(self.b.token,self.b.mid)
        with self.assertRaises(MatchError):self.a.lobby.route_accept(self.a.token,self.a.mid,"direct")
        self.assertFalse(self.a.lobby.details(self.a.token,self.a.mid)["accepted"])
        self.advance(4)
        self.assertEqual([b.state for b in self.bridges],["approval","approval"])
        self.assertEqual([b.tunnel.probe_route for b in self.bridges],["relay","relay"])
    def test_forced_relay_hides_candidates_and_recovers_registration(self):
        self.a.config["force_relay"]=True
        self.a.command("start_ranked","-");self.b.command("start_ranked","-");self.advance(5)
        self.assertEqual([b.state for b in self.bridges],["approval","approval"])
        self.assertEqual([b.tunnel.route for b in self.bridges],["relay","relay"])
        self.assertIsNone(self.a.tunnel.direct_key)
        self.assertTrue(all(b.tunnel.candidate is None for b in self.bridges))
        self.assertFalse(self.b.details["direct_allowed"])
        self.a.command("accept",self.a.mid)
        self.assertTrue(self.a.lobby.details(self.a.token,self.a.mid)["accepted"])
        # Simulate loss of the relay mapping (e.g. NAT port remap); no actual NAT.
        tunnel=self.a.tunnel
        endpoint=self.relay.states[(tunnel.mid,tunnel.role)]
        endpoint.addr=("127.0.0.1",1)
        deadline=time.monotonic()+7
        while time.monotonic()<deadline and not (tunnel.recovery_count and tunnel.health=="ready" and endpoint.addr[1]==tunnel.wan.getsockname()[1]):time.sleep(.05)
        self.assertGreater(tunnel.recovery_count,0)
        self.assertEqual(tunnel.health,"ready")
        self.assertEqual(endpoint.addr[1],tunnel.wan.getsockname()[1])
        self.advance(4)
        self.assertFalse(self.a.lobby.details(self.a.token,self.a.mid)["accepted"])
        self.assertEqual([b.state for b in self.bridges],["approval","approval"])
        self.assertEqual(tunnel.measure().received,5)
        self.assertTrue(all(b.tunnel.candidate is None for b in self.bridges))
    def test_consensus_relay_when_direct_probe_fails(self):
        from unittest.mock import patch
        from sokurank.relay import Tunnel
        with patch.object(Tunnel,"try_direct",return_value=False):
            self.a.command("start_ranked","-");self.b.command("start_ranked","-");self.advance(5)
        self.assertEqual([b.state for b in self.bridges],["approval","approval"])
        self.assertEqual([b.details["route"] for b in self.bridges],["relay","relay"])
        self.assertEqual([b.probe.received for b in self.bridges],[5,5])
    def test_internet_full_flow(self):
        self.a.command("start_ranked","-");self.b.command("start_ranked","-");self.advance(4)
        self.assertEqual([b.state for b in self.bridges],["approval","approval"])
        self.assertEqual(self.a.probe.received,5)
        self.assertEqual([b.tunnel.route for b in self.bridges],["direct","direct"])
        self.assertEqual(self.a.details["direct_key"],self.b.details["direct_key"])
        self.assertNotEqual(self.a.details["relay_key"],self.b.details["relay_key"])
        self.assertNotIn("probe_key",self.a.details)
        host=next(b for b in self.bridges if b.details["ticket"]["role"]=="host");guest=next(b for b in self.bridges if b is not host)
        # Even an enabled local proxy cannot forward game payload before approval.
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as host_game,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as guest_game:
            host_game.bind(("127.0.0.1",host.details["ticket"]["game_port"]))
            guest_game.bind(("127.0.0.1",0));host_game.settimeout(.2);guest_game.settimeout(2)
            host.tunnel.enable_game();guest.tunnel.enable_game()
            guest_game.sendto(b"blocked",("127.0.0.1",guest.tunnel.local_port))
            with self.assertRaises(socket.timeout):host_game.recvfrom(2048)
            host.command("accept",host.mid);guest.command("accept",guest.mid);self.advance()
            self.ack(host);self.advance(2)
            (host.folder/"host-menu-status.txt").write_text(f"SRHOST1\n{host.ticket.request_id}\nhost_menu\n{int(time.time())}\n")
            self.rows[host.config["name"]].append(("0.0.0.0",host.ticket.game_port,321));self.advance(4)
            self.assertIsNotNone(guest.ticket);self.ack(guest);self.advance(3);time.sleep(.3)
            self.assertEqual([b.state for b in self.bridges],["dispatched","dispatched"])
            self.assertEqual(host.ticket.host_ip,"127.0.0.1");self.assertEqual(guest.ticket.host_ip,"127.0.0.1")
            deadline=time.monotonic()+3
            while time.monotonic()<deadline and not all(time.monotonic()<b.tunnel.gate_until for b in self.bridges):time.sleep(.05)
            self.assertTrue(all(time.monotonic()<b.tunnel.gate_until for b in self.bridges))
            sent=[];original=guest.tunnel.send
            def track(kind,payload=b"",route="relay"):
                if kind==b"D":sent.append(route)
                return original(kind,payload,route)
            guest.tunnel.send=track
            host_game.settimeout(2);guest_game.sendto(b"game-payload",("127.0.0.1",guest.tunnel.local_port))
            data,addr=host_game.recvfrom(2048);self.assertEqual(data,b"game-payload")
            host_game.sendto(b"game-reply",addr);self.assertEqual(guest_game.recvfrom(2048)[0],b"game-reply");self.assertEqual(sent,["direct"])
            # Drop all direct packets; both peers keep the established relay mapping.
            for b in self.bridges:
                orig=b.tunnel.receive
                b.tunnel.receive=lambda raw,addr,b=b,orig=orig:orig(raw,addr) if addr==b.tunnel.relay_addr else None
            deadline=time.monotonic()+5
            while time.monotonic()<deadline and not all(b.tunnel.fell_back for b in self.bridges):time.sleep(.05)
            self.assertTrue(all(b.tunnel.fell_back for b in self.bridges));self.advance(2)
            self.assertEqual([b.details["route"] for b in self.bridges],["relay","relay"])
            guest_game.sendto(b"fallback",("127.0.0.1",guest.tunnel.local_port))
            self.assertEqual(host_game.recvfrom(2048)[0],b"fallback");self.assertEqual(sent,["direct","relay"])
            # Synthetic observation, not actual game evidence.
            for b,own,opp,a,c in ((host,2,1,6,0),(guest,1,2,0,6)):
                t=b.ticket;r="host" if t.role=="host" else "client"
                ev=MatchEvidence(t,require_start_identity=True);ev.dispatch("dispatched")
                ev.feed(dict(event="game_observed",role=r,game_id="game-"+r,self_profile=t.self_profile,opponent_profile=t.opponent_profile,self_character_id=a,opponent_character_id=c))
                result=ev.feed(dict(event="result_candidate",role=r,game_id=ev.game,self_profile=t.self_profile,opponent_profile=t.opponent_profile,self_character_id=a,opponent_character_id=c,self_rounds=own,opponent_rounds=opp))
                (b.folder/"bound-start.json").write_text(json.dumps(ev.start));(b.folder/"bound-candidate.json").write_text(json.dumps(result))
            # Native return is observed after KO, not inferred from candidate.
            # Exercise the actual server review interval and both automatic votes.
            deadline=time.monotonic()+8
            while time.monotonic()<deadline and not all(b.state=="complete" for b in self.bridges):
                for b in self.bridges:
                    candidate=json.loads((b.folder/"bound-candidate.json").read_text())
                    (b.folder/"bound-return.json").write_text(json.dumps({**{k:candidate[k] for k in ("match_id","request_id","game_id")},"state":"complete_candidate","observed_at":time.time()}))
                self.advance();time.sleep(.1)
            self.assertEqual((host.state,guest.state),("complete","complete"));self.assertEqual(host.lobby.profile(host.token)["rating"],1516)
            from sokurank.web_stats import snapshot
            with InternetLobby(self.dbroot) as l:stats=snapshot(l)
            self.assertEqual(len(stats["history"]),1)
            self.assertEqual(stats["history"][0]["host_character"],"レミリア")
            self.assertEqual(stats["history"][0]["host_rounds"],2)
            self.assertEqual(sum(c["wins"] for c in stats["characters"]),1)
            self.assertEqual(sum(c["losses"] for c in stats["characters"]),1)
            self.assertNotIn("token",json.dumps(stats))
if __name__=="__main__":unittest.main()
