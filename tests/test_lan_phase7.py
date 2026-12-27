import tempfile,unittest,socket,subprocess,threading,time,struct,shutil,json,uuid
from pathlib import Path
from sokurank.lan_lobby import LanLobby,LanClient,make_server
from sokurank.integration_bridge import Bridge
from sokurank.host_ready import HostReady,parse_udp_table
from sokurank.connection import make_pair
from sokurank.matchmaking import MatchError
from sokurank.evidence import MatchEvidence

def free_port(ip):
    with socket.socket() as s:s.bind((ip,0));return s.getsockname()[1]
def free_udp(ip):
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:s.bind((ip,0));return s.getsockname()[1]

class HostTests(unittest.TestCase):
    def test_udp_parse_and_fresh_observation(self):
        raw=struct.pack("<I",1)+socket.inet_aton("192.168.1.5")+struct.pack("!H",10800)+b"\0\0"+struct.pack("<I",123)
        self.assertEqual(parse_udp_table(raw),[("192.168.1.5",10800,123)])
        with self.assertRaises(ValueError):parse_udp_table(raw[:-1])
        t,_=make_pair("192.168.1.5",10800,"Alpha","Beta","192.168.1.6")
        with tempfile.TemporaryDirectory() as d:
            rows=[];now=[100]
            watcher=HostReady(d,123,lambda:rows,lambda:now[0]);self.assertTrue(watcher.prepare(t))
            p=Path(d)/"host-menu-status.txt";p.write_text("SRHOST1\n"+t.request_id+"\nhost_menu\n100\n")
            rows.append(("0.0.0.0",10800,999));self.assertFalse(watcher.observed(t))
            rows.append(("0.0.0.0",10800,123))
            self.assertFalse(watcher.observed(t));self.assertFalse(watcher.observed(t));self.assertTrue(watcher.observed(t))
            now[0]=104;self.assertFalse(watcher.observed(t))
            self.assertFalse(watcher.prepare(t)) # prebound PID never accepted

@unittest.skipUnless(shutil.which("openssl"),"OpenSSL CLI needed for ephemeral test certificate")
class LanTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        grace=patch("sokurank.lan_lobby.RESULT_GRACE",0.0);grace.start();self.addCleanup(grace.stop)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        cert,key=self.root/"cert.pem",self.root/"key.pem"
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1","-keyout",str(key),"-out",str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        self.lobby_path=self.root/"lobby"
        with LanLobby.initialize(self.lobby_path) as l:
            pa=free_udp("127.0.0.2");pb=free_udp("127.0.0.3")
            while pa==pb:pb=free_udp("127.0.0.3")
            configs=[l.create_endpoint("Alpha",pa,10800,"127.0.0.2"),l.create_endpoint("Beta",pb,10800,"127.0.0.3")]
        port=free_port("127.0.0.1");server=make_server(self.lobby_path,"127.0.0.1",port,str(cert),str(key))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        self.bridges=[];self.rows={}
        for x in configs:
            x.update(server_ip="127.0.0.1",server_port=port,ca_file=str(cert))
            path=self.root/x["name"];path.mkdir()
            (path/"loader-status.txt").write_bytes(b"giuroll=0.6.18\ninitialized=1\n")
            (path/"connect-adapter-status.txt").write_bytes(b"ready\n")
            rows=[];self.rows[x["name"]]=rows
            b=Bridge(path,x,host_detector=HostReady(path,321,lambda rows=rows:rows))
            self.bridges.append(b);self.addCleanup(b.close)
        self.a,self.b=self.bridges
    def advance(self,n=1):
        for _ in range(n):
            for b in self.bridges:b.tick()
    def offer(self,mode="ranked"):
        self.a.command("start_"+mode,"-");self.b.command("start_"+mode,"-");self.advance(4)
        self.assertEqual([b.state for b in self.bridges],["approval","approval"])
        self.assertEqual(self.a.probe.host,"127.0.0.3");self.assertEqual(self.b.probe.host,"127.0.0.2")
        host=next(b for b in self.bridges if b.details["ticket"]["role"]=="host")
        guest=next(b for b in self.bridges if b is not host)
        host.command("accept",host.mid);guest.command("accept",guest.mid);self.advance()
        return host,guest
    def ack(self,b):
        (b.folder/"connect-request.txt").rename(b.folder/"connect-processing.txt")
        (b.folder/"connect-result.txt").write_bytes(f"SRCONNECT1\n{b.ticket.request_id}\ndispatched\n".encode())
    def handshake(self,mode="ranked"):
        host,guest=self.offer(mode)
        self.assertIsNotNone(host.ticket);self.assertIsNone(guest.ticket)
        self.ack(host);self.advance(3);self.assertIsNone(guest.ticket)
        # Real TLS/UDP; native menu/PID evidence is a test fixture, not real game.
        (host.folder/"host-menu-status.txt").write_text(f"SRHOST1\n{host.ticket.request_id}\nhost_menu\n{int(time.time())}\n")
        self.rows[host.config["name"]].append(("0.0.0.0",10800,321))
        self.advance(4);self.assertIsNotNone(guest.ticket)
        self.ack(guest);self.advance(2);self.assertEqual(host.state,"dispatched");self.assertEqual(guest.state,"dispatched")
        return host,guest
    def evidence_folder(self,b):
        p=b.folder/"evidence"/b.ticket.request_id if (b.folder/"connect-continuous.txt").exists() else b.folder
        p.mkdir(parents=True,exist_ok=True);return p
    def observed_start(self,b,char1,char2):
        t=b.ticket;role="host" if t.role=="host" else "client"
        ev=MatchEvidence(t,require_start_identity=True);ev.dispatch("dispatched")
        ev.feed(dict(event="game_observed",role=role,game_id=uuid.uuid4().hex,self_profile=t.self_profile,opponent_profile=t.opponent_profile,self_character_id=char1,opponent_character_id=char2))
        (self.evidence_folder(b)/"bound-start.json").write_text(json.dumps(ev.start))
        return ev
    def candidate(self,b,own,opp,char1,char2):
        t=b.ticket;role="host" if t.role=="host" else "client"
        ev=self.observed_start(b,char1,char2)
        result=ev.feed(dict(event="result_candidate",game_id=ev.game,role=role,self_profile=t.self_profile,opponent_profile=t.opponent_profile,self_rounds=own,opponent_rounds=opp,self_character_id=char1,opponent_character_id=char2))
        (self.evidence_folder(b)/"bound-candidate.json").write_text(json.dumps(result))
    def test_phase15_search_elapsed_and_approval_status(self):
        import configparser
        self.a.command("start_ranked","-")
        self.a.search_started=time.monotonic()-8
        self.a.write_status()
        p=configparser.ConfigParser();p.read(self.a.folder/"integration-status.ini",encoding="utf-16")
        self.assertGreaterEqual(p.getint("Integration","search_elapsed"),8)
        self.b.command("start_ranked","-");self.advance(4)
        self.assertEqual(self.a.state,"approval")
        p.read(self.a.folder/"integration-status.ini",encoding="utf-16")
        self.assertEqual(p.getint("Integration","search_elapsed"),0)
        self.assertGreater(p.getint("Integration","approval_remaining"),0)
    def test_phase18_interruption_preserves_rating_and_allows_recovery(self):
        from sokurank.integration_bridge import report_interruption
        h,g=self.handshake()
        self.candidate(h,2,1,6,0)
        self.observed_start(g,0,6)
        self.advance(3)
        self.assertTrue(h.candidate_sent)
        mid=h.mid
        report_interruption(h)
        self.assertEqual(h.state,"disputed")
        self.assertEqual(h.details["reason"],"game_interrupted")
        self.assertEqual(h.lobby.report_game_exit(h.token,mid,h.ticket.request_id),"disputed")
        self.advance()
        self.assertEqual(g.state,"disputed")
        self.assertEqual(g.details["rematch"],"available")
        self.assertEqual(h.lobby.profile(h.token)["rating"],1500)
        self.assertEqual(g.lobby.profile(g.token)["rating"],1500)
        h.lobby.rematch_vote(h.token,mid);g.lobby.rematch_vote(g.token,mid)
        self.assertEqual(h.lobby.details(h.token,mid)["rematch"],"restart")
    def test_phase18_interruption_does_not_undo_complete(self):
        h,g=self.handshake()
        self.candidate(h,2,1,6,0);self.advance()
        self.candidate(g,1,2,0,6);self.advance(6)
        self.assertEqual(h.lobby.report_game_exit(h.token,h.mid,h.ticket.request_id),"complete")
        self.assertEqual(h.lobby.profile(h.token)["rating"],1516)
        with self.assertRaises(MatchError):h.lobby.report_game_exit(h.token,h.mid,"0"*32)
    def test_lan_matching_results(self):
        h,g=self.handshake();self.candidate(h,2,1,6,0);self.advance();self.assertEqual(h.message,"awaiting_battle_start")
        self.candidate(g,1,2,0,6);self.advance(6)
        self.assertEqual((h.state,g.state),("complete","complete"))
        self.assertEqual(h.lobby.profile(h.token)["rating"],1516)
        self.assertEqual(g.lobby.profile(g.token)["rating"],1484)
        with LanLobby(self.lobby_path) as l:
            from sokurank.integrity_audit import audit
            self.assertTrue(audit(l.db)["ledger_ok"])
        with self.assertRaises(MatchError):h.lobby.report_desync(h.token,h.mid,h.ticket.request_id)
    def write_signal(self,b,state,request=None):
        request=request or b.ticket.request_id
        (b.folder/("desync-"+b.ticket.request_id+".txt")).write_text(f"SRDESYNC1\n{request}\n{state}\n")
    def test_auto_desync_before_candidate_and_restart_reservation(self):
        h,g=self.handshake();mid=h.mid
        self.candidate(h,2,1,6,0);self.candidate(g,1,2,0,6)
        self.write_signal(g,"armed")
        self.advance(3)
        self.assertTrue(h.candidate_sent);self.assertFalse(g.candidate_sent)
        self.assertEqual(g.message,"checking_desync_before_result")
        self.write_signal(g,"suspected")
        self.advance(3)
        self.assertEqual((h.state,g.state),("disputed","disputed"))
        self.assertEqual(h.details["desync_source"],"giuroll_suspected")
        self.assertEqual(g.lobby.report_giuroll_desync(g.token,mid,g.ticket.request_id),"disputed")
        with LanLobby(self.lobby_path) as l:
            self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],0)
            self.assertEqual(l.one("SELECT count(*) n FROM desync_reports")["n"],1)
        h.command("rematch",mid);g.command("rematch",mid);self.advance()
        self.assertGreater(h.details["rematch_remaining"],180)
        h.command("restart_retry",mid)
        self.assertEqual(h.state,"restart_required")
        self.assertFalse(h.auto_search)
        self.assertFalse((h.folder/"rearm-request.txt").exists())
        self.assertEqual(h.lobby.profile(h.token)["rating"],1500)
    def test_invalid_signal_and_late_signal_do_not_change_rating(self):
        h,g=self.handshake();mid=h.mid
        self.write_signal(h,"suspected",request="0"*32)
        self.candidate(h,2,1,6,0);self.candidate(g,1,2,0,6);self.advance(4)
        self.assertEqual((h.state,g.state),("complete","complete"))
        self.assertEqual(h.lobby.report_giuroll_desync(h.token,mid,h.ticket.request_id),"complete")
        self.assertEqual(h.lobby.profile(h.token)["rating"],1516)
        with LanLobby(self.lobby_path) as l:
            self.assertEqual(l.one("SELECT count(*) n FROM desync_reports")["n"],0)
            with self.assertRaises(MatchError):l.report_giuroll_desync(h.token,mid,g.ticket.request_id)
    def test_presence_expired_does_not_pair_until_fresh(self):
        h,g=self.handshake();mid=h.mid
        h.command("report_desync",mid);self.advance(2)
        h.command("rematch",mid);g.command("rematch",mid)
        now=[time.time()]
        with LanLobby(self.lobby_path,clock=lambda:now[0]) as l:
            self.assertEqual(l.rematch_resume(h.token)["state"],"waiting_rematch")
            now[0]+=11
            self.assertEqual(l.rematch_resume(g.token)["state"],"waiting_rematch")
            self.assertEqual(l.rematch_resume(h.token)["state"],"offered")
            self.assertNotEqual(l.rematch_resume(g.token)["id"],mid)
    def test_clean_departure_withdraws_presence_not_vote(self):
        h,g=self.handshake();mid=h.mid
        h.command("report_desync",mid);self.advance(2)
        h.command("rematch",mid);g.command("rematch",mid)
        self.assertEqual(h.lobby.rematch_resume(h.token)["state"],"waiting_rematch")
        h.lobby.rematch_depart(h.token,mid)
        self.assertEqual(g.lobby.rematch_resume(g.token)["state"],"waiting_rematch")
        self.assertEqual(h.lobby.rematch_resume(h.token)["state"],"offered")
    def test_auto_report_restart_new_sessions(self):
        h,g=self.handshake();mid=h.mid;old_ids=[b.ticket.request_id for b in (h,g)]
        self.write_signal(h,"suspected");self.advance(3)
        self.assertEqual((h.state,g.state),("disputed","disputed"))
        h.command("rematch",mid);g.command("rematch",mid);self.advance()
        h.command("restart_retry",mid);g.command("restart_retry",mid)
        self.assertEqual((h.state,g.state),("restart_required","restart_required"))
        h.close();g.close()
        fresh=[]
        for b in (h,g):
            f=self.root/(b.config["name"]+"-phase14");f.mkdir()
            (f/"loader-status.txt").write_bytes(b"giuroll=0.6.18\ninitialized=1\n")
            (f/"connect-adapter-status.txt").write_bytes(b"ready\n")
            new=Bridge(f,b.config,host_detector=HostReady(f,321,lambda:[]));fresh.append(new);self.addCleanup(new.close)
        self.bridges=fresh;self.advance(4)
        self.assertEqual([b.state for b in fresh],["approval","approval"])
        self.assertTrue(all(b.mid!=mid and b.details["ticket"]["request_id"] not in old_ids for b in fresh))
        self.assertTrue(all(b.desync_signal=="unavailable" and not b.desync_sent and not b.candidate_sent for b in fresh))
    def test_native_retry_timeout_requests_restart(self):
        h,g=self.handshake();mid=h.mid
        for b in (h,g):(b.folder/"connect-continuous.txt").write_bytes(b"SRREARM1\n")
        h.command("report_desync",mid);self.advance(2)
        h.command("rematch",mid);g.command("rematch",mid);self.advance()
        self.assertEqual(h.state,"rearming")
        h.rearm_started=time.monotonic()-121;h.tick()
        self.assertEqual(h.state,"restart_required")
        self.assertEqual(h.lobby.details(h.token,mid)["rematch"],"restart")
    def test_desync_after_one_candidate_retry_fresh_ticket(self):
        h,g=self.handshake()
        for b in (h,g):(b.folder/"connect-continuous.txt").write_bytes(b"SRREARM1\n")
        self.candidate(h,2,1,6,0);self.observed_start(g,0,6);self.advance(3)
        self.assertTrue(h.candidate_sent)
        oldmid=h.mid;ids=[b.ticket.request_id for b in (h,g)]
        g.command("report_desync",oldmid);self.advance(2)
        self.assertEqual((h.state,g.state),("disputed","disputed"))
        self.assertEqual(h.details["reason"],"desync_reported")
        self.assertEqual(h.lobby.profile(h.token)["rating"],1500)
        self.assertEqual(g.lobby.profile(g.token)["rating"],1500)
        with LanLobby(self.lobby_path) as l:
            self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],0)
            self.assertEqual(l.one("SELECT count(*) n FROM desync_reports")["n"],1)
        h.command("rematch",oldmid);g.command("rematch",oldmid);self.advance()
        self._mock_rearm(h,g)
        self.assertEqual((h.state,g.state),("approval","approval"))
        self.assertNotEqual(h.mid,oldmid)
        self.assertTrue(all(b.details["ticket"]["request_id"] not in ids for b in (h,g)))
        self.assertTrue(all(not (b.folder/"connect-request.txt").exists() for b in (h,g)))
    def test_desync_retry_after_fresh_launcher(self):
        h,g=self.handshake();oldmid=h.mid
        h.command("report_desync",oldmid);self.advance(2)
        h.command("rematch",oldmid);g.command("rematch",oldmid);self.advance()
        self.assertEqual(h.details["rematch"],"restart")
        h.close();g.close()
        fresh=[]
        for b in (h,g):
            f=self.root/(b.config["name"]+"-restart");f.mkdir()
            (f/"loader-status.txt").write_bytes(b"giuroll=0.6.18\ninitialized=1\n")
            (f/"connect-adapter-status.txt").write_bytes(b"ready\n")
            bridge=Bridge(f,b.config,host_detector=HostReady(f,321,lambda:[]));fresh.append(bridge);self.addCleanup(bridge.close)
        self.bridges=fresh;self.advance(4)
        self.assertEqual([b.state for b in fresh],["approval","approval"])
        self.assertEqual(fresh[0].mid,fresh[1].mid);self.assertNotEqual(fresh[0].mid,oldmid)
        self.assertEqual(fresh[0].details["rating_before"],1500)
    def test_rating_integrity_guard_blocks_stale_baseline(self):
        h,g=self.handshake()
        with LanLobby(self.lobby_path) as l:l.db.execute("UPDATE players SET rating=1600 WHERE id=?",(h.config["id"],))
        self.candidate(h,2,1,6,0);self.candidate(g,1,2,0,6);self.advance(6)
        self.assertEqual((h.state,g.state),("disputed","disputed"))
        self.assertEqual(h.details["reason"],"rating_integrity_mismatch")
        with LanLobby(self.lobby_path) as l:
            self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],0)
            from sokurank.integrity_audit import audit
            report=audit(l.db);self.assertFalse(report["ledger_ok"])
            self.assertEqual(report["review_flags"][0]["code"],"rating_baseline_or_active_mismatch")
    def test_lan_disputed_results(self):
        h,g=self.handshake();self.candidate(h,2,1,6,0);self.candidate(g,2,1,0,6);self.advance(3)
        self.assertEqual((h.state,g.state),("disputed","disputed"))
    def test_start_required_and_abort_no_rating(self):
        h,g=self.handshake()
        self.candidate(h,2,0,6,0)
        result=json.loads((h.folder/"bound-candidate.json").read_text())
        with self.assertRaises(MatchError):h.lobby.candidate(h.token,h.mid,result)
        self.advance()
        self.assertEqual(h.state,"dispatched")
        self.observed_start(g,0,6);self.advance(2)
        self.assertEqual(h.state,"connected")
        self.assertEqual(g.state,"connected")
        (g.folder/"bound-abort.json").write_text(json.dumps({"match_id":g.mid,"request_id":g.ticket.request_id,"reason":"aborted"}))
        self.advance(3)
        self.assertEqual(h.state,"cancelled");self.assertEqual(g.state,"cancelled")
        self.assertEqual(h.lobby.profile(h.token)["rating"],1500)
    def test_start_identity_disagreement(self):
        h,g=self.handshake();self.observed_start(h,6,0);self.observed_start(g,1,6);self.advance(3)
        self.assertEqual((h.state,g.state),("disputed","disputed"))
        self.assertEqual(h.lobby.profile(h.token)["rating"],1500)
    def test_free_and_duplicate(self):
        h,g=self.handshake("free");self.candidate(h,2,0,6,0);self.candidate(g,0,2,0,6);self.advance(6)
        self.assertEqual((h.state,g.state),("complete","complete"))
        result=json.loads((h.folder/"bound-candidate.json").read_text())
        self.assertEqual(h.lobby.candidate(h.token,h.mid,result),"complete")
        result["own_rounds"]=1
        with self.assertRaises(MatchError):h.lobby.candidate(h.token,h.mid,result)
        self.assertEqual(h.lobby.profile(h.token)["rating"],1500)
        with LanLobby(self.lobby_path) as l:self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],0)
    def test_rank_duplicate_and_rematch_new_ticket(self):
        h,g=self.handshake();self.candidate(h,2,0,6,0);self.candidate(g,0,2,0,6);self.advance(6)
        old_mid=h.mid;old_h=h.ticket.request_id;old_g=g.ticket.request_id
        result=json.loads((h.folder/"bound-candidate.json").read_text())
        self.assertEqual(h.lobby.candidate(h.token,old_mid,result),"complete")
        self.assertEqual(h.lobby.profile(h.token)["rating"],1516)
        h.command("rematch",old_mid);self.advance()
        self.assertEqual(h.details["rematch"],"waiting");self.assertEqual(g.details["rematch"],"invited")
        g.command("rematch",old_mid);self.advance()
        self.assertEqual(h.details["rematch"],"restart")
        fresh=[]
        for b in (h,g):
            folder=self.root/(b.config["name"]+"-fresh");folder.mkdir()
            (folder/"loader-status.txt").write_bytes(b"giuroll=0.6.18\ninitialized=1\n")
            (folder/"connect-adapter-status.txt").write_bytes(b"ready\n")
            f=Bridge(folder,b.config,host_detector=HostReady(folder,321,lambda:[]));fresh.append(f);self.addCleanup(f.close)
            if len(fresh)==1:self.assertEqual(f.state,"waiting_rematch")
        self.bridges=fresh;self.advance(4)
        self.assertEqual([b.state for b in fresh],["approval","approval"])
        self.assertNotEqual(fresh[0].mid,old_mid);self.assertEqual(fresh[0].mid,fresh[1].mid)
        self.assertNotIn(fresh[0].details["ticket"]["request_id"],(old_h,old_g))
        self.assertEqual(fresh[0].details["rating_before"],1516)
        self.assertTrue(all(not (b.folder/"connect-request.txt").exists() for b in fresh))
    def test_rematch_cancel(self):
        h,g=self.handshake();self.candidate(h,2,0,6,0);self.candidate(g,0,2,0,6);self.advance(6)
        h.command("rematch",h.mid);g.command("rematch_cancel",g.mid);self.advance()
        self.assertEqual(h.details["rematch"],"unavailable")
        self.assertEqual(h.lobby.rematch_resume(h.token)["state"],"idle")
    def _continuous_complete(self):
        h,g=self.handshake()
        for b in (h,g):(b.folder/"connect-continuous.txt").write_bytes(b"SRREARM1\n")
        self.candidate(h,2,0,6,0);self.candidate(g,0,2,0,6);self.advance(6)
        self.assertEqual((h.state,g.state),("complete","complete"))
        return h,g
    def _mock_rearm(self,h,g):
        self.rows[h.config["name"]].clear()
        self.advance(2)
        for b in (h,g):
            self.assertEqual(b.state,"rearming")
            req=b.folder/"rearm-request.txt";self.assertTrue(req.exists())
            req.rename(b.folder/"rearm-processing.txt")
            (b.folder/"rearm-result.txt").write_bytes(f"SRREARM1\n{b.ticket.request_id}\nready\n".encode())
        self.advance(6)
    def test_continuous_rematch_same_folders(self):
        h,g=self._continuous_complete();oldmid=h.mid;ids=[b.ticket.request_id for b in (h,g)]
        h.command("rematch",oldmid);g.command("rematch",oldmid);self.advance()
        self.assertEqual((h.state,g.state),("rearming","rearming"))
        # While old host socket remains bound, no root rearm request.
        self.assertFalse((h.folder/"rearm-request.txt").exists())
        self._mock_rearm(h,g)
        self.assertEqual((h.state,g.state),("approval","approval"))
        self.assertNotEqual(h.mid,oldmid)
        for b,old in zip((h,g),ids):
            self.assertTrue((b.folder/"archive"/old/"connection-ticket.json").is_file())
            self.assertTrue((b.folder/"evidence"/old/"bound-candidate.json").is_file())
            self.assertFalse((b.folder/"connect-request.txt").exists())
            self.assertNotEqual(b.details["ticket"]["request_id"],old)
        # Full second native command sequence (fixture), then distinct result.
        h.command("accept",h.mid);g.command("accept",g.mid);self.advance()
        host=next(b for b in (h,g) if b.details["ticket"]["role"]=="host")
        guest=next(b for b in (h,g) if b is not host)
        self.ack(host);self.advance(2)
        (host.folder/"host-menu-status.txt").write_text(f"SRHOST1\n{host.ticket.request_id}\nhost_menu\n{int(time.time())}\n")
        self.rows[host.config["name"]].append(("0.0.0.0",10800,321));self.advance(4);self.ack(guest);self.advance(3)
        self.assertEqual((host.state,guest.state),("dispatched","dispatched"))
        # Prior scoped candidate cannot be reused.
        self.assertFalse(host.candidate_sent)
        self.candidate(h,2,1,6,0);self.candidate(g,1,2,0,6);self.advance(4)
        self.assertEqual((h.state,g.state),("complete","complete"))
        d=h.lobby.dashboard(h.token)
        self.assertEqual(d["me"]["wins"],2);self.assertEqual(len(d["history"]),2)
        self.assertEqual(d["characters"][6]["ranked_wins"],2)
        self.assertEqual(d["characters"][6]["ranked_rate"],100.0)
        self.assertEqual(d["ranking"][0]["name"],h.config["name"])
        self.assertNotIn("token",json.dumps(d))
    def test_auto_requeue_requires_new_approval(self):
        h,g=self._continuous_complete();mid=h.mid
        for b in (h,g):
            b.result_seen_at-=9;b.command("auto_on",mid)
        self._mock_rearm(h,g)
        self.assertEqual((h.state,g.state),("approval","approval"))
        self.assertNotEqual(h.mid,mid)
        self.assertTrue(all(not (b.folder/"connect-request.txt").exists() for b in (h,g)))
        h.command("decline",h.mid);self.advance()
        self.assertFalse(h.auto_search);self.assertFalse(g.auto_search)
    def test_dashboard_free_and_disputed_filter(self):
        h,g=self.handshake("free");self.candidate(h,2,0,6,0);self.candidate(g,0,2,0,6);self.advance(4)
        d=h.lobby.dashboard(h.token)
        self.assertEqual(d["characters"][6]["free_wins"],1);self.assertEqual(d["characters"][6]["ranked_wins"],0)
        self.assertIsNone(d["characters"][6]["ranked_rate"])
        self.assertEqual(d["me"]["rating"],1500)
    def test_bad_rearm_ack_fails_closed(self):
        h,g=self._continuous_complete();self.rows[h.config["name"]].clear()
        h.command("next",h.mid);self.advance();req=h.folder/"rearm-request.txt"
        req.rename(h.folder/"rearm-processing.txt")
        (h.folder/"rearm-result.txt").write_bytes(b"SRREARM1\nwrong\nready\n")
        h.tick();self.assertEqual(h.state,"failed");self.assertTrue(h.used)
        self.assertTrue((h.folder/"connection-ticket.json").exists())
    def test_phase25_late_desync_after_both_candidates(self):
        from unittest.mock import patch
        h,g=self.handshake()
        with patch("sokurank.lan_lobby.RESULT_GRACE",3.0):
            self.candidate(h,2,1,6,0);self.candidate(g,1,2,0,6);self.advance(4)
            self.assertEqual(h.lobby.details(h.token,h.mid)["candidate_count"],2)
            self.assertEqual(h.lobby.details(h.token,h.mid)["result_confirmation_count"],0)
            self.write_signal(g,"suspected");self.advance(3)
        self.assertEqual((h.state,g.state),("disputed","disputed"))
        self.assertEqual(h.lobby.profile(h.token)["rating"],1500)
    def test_phase25_guest_ack_lost_response_reconciles(self):
        h,g=self.offer();self.ack(h);self.advance(3)
        (h.folder/"host-menu-status.txt").write_text(f"SRHOST1\n{h.ticket.request_id}\nhost_menu\n{int(time.time())}\n")
        self.rows[h.config["name"]].append(("0.0.0.0",10800,321));self.advance(4)
        self.ack(g)
        g.lobby.native_ack(g.token,g.mid,"dispatched")  # accepted, response lost
        self.assertFalse(g.ack)
        self.advance(2)
        self.assertTrue(g.ack)
        self.assertEqual((h.state,g.state),("dispatched","dispatched"))
    def test_wrong_ip_token(self):
        with self.assertRaises(MatchError):self.a.lobby.profile(self.b.token)
    def test_no_remote_manual_host_ready(self):
        h,g=self.offer();self.ack(h);self.advance()
        with self.assertRaises(MatchError):h.command("host_ready",h.mid)
        self.assertIsNone(g.lobby.reserve(g.token,g.mid))

if __name__=="__main__":unittest.main()
