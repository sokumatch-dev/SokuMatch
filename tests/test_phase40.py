"""Private loopback release trial; real TLS/UDP, synthetic native observations.
No game executable, public network, production DB or real player accounts.
"""
import json
import socket
import time
import tempfile
from pathlib import Path
import unittest
import test_internet_phase10 as fixture
from sokurank.internet_lobby import InternetLobby
from sokurank.evidence import MatchEvidence
from sokurank.integration_bridge import report_interruption
from sokurank.windows_trial import default_manual,export_trial,validate_manual

@unittest.skipUnless(fixture.shutil.which("openssl"),"OpenSSL required for local TLS fixture")
class ContinuousInternetTrial(unittest.TestCase):
    def setUp(self):
        self.f=fixture.InternetTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.bridges=self.f.bridges
        for b in self.bridges:(b.folder/"connect-continuous.txt").write_bytes(b"SRREARM1\n")
        self.requests=set();self.matches=set()

    def until(self,predicate,seconds=20):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:
            self.f.advance();time.sleep(.03)
        self.assertTrue(predicate(),str([(b.state,b.message) for b in self.bridges]))

    def ready(self,route):
        self.until(lambda:all(b.state=="approval" for b in self.bridges))
        self.assertEqual([b.tunnel.route for b in self.bridges],[route,route])
        self.assertTrue(all(b.probe.received>=3 for b in self.bridges))
        mid=self.bridges[0].mid;self.assertEqual(mid,self.bridges[1].mid)
        self.assertNotIn(mid,self.matches);self.matches.add(mid)

    def dispatch(self):
        host=next(b for b in self.bridges if b.details["ticket"]["role"]=="host")
        guest=next(b for b in self.bridges if b is not host)
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as hg,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as gg:
            hg.bind(("127.0.0.1",host.details["ticket"]["game_port"]))
            gg.bind(("127.0.0.1",0));hg.settimeout(2);gg.settimeout(2)
            host.command("accept",host.mid);guest.command("accept",guest.mid)
            self.until(lambda:host.ticket is not None and host.sent)
            self.f.ack(host)
            self.until(lambda:host.ack)
            self.f.rows[host.config["name"]].append(("0.0.0.0",host.ticket.game_port,321))
            (host.folder/"host-menu-status.txt").write_text(f"SRHOST1\n{host.ticket.request_id}\nhost_menu\n{int(time.time())}\n")
            self.until(lambda:guest.ticket is not None and guest.sent)
            self.f.ack(guest)
            self.until(lambda:all(b.state=="dispatched" for b in self.bridges))
            self.until(lambda:all(time.monotonic()<b.tunnel.gate_until for b in self.bridges))
            for b in self.bridges:
                self.assertNotIn(b.ticket.request_id,self.requests);self.requests.add(b.ticket.request_id)
            # Real UDP through the two local proxies, not actual game packets.
            expected="relay" if guest.config.get("force_relay") else "direct"
            routes=[];send=guest.tunnel.send
            def observed(kind,payload=b"",route="relay"):
                if kind==b"D":routes.append(route)
                return send(kind,payload,route)
            guest.tunnel.send=observed
            payload=("payload-"+host.mid).encode()
            gg.sendto(payload,("127.0.0.1",guest.tunnel.local_port))
            body,addr=hg.recvfrom(2048);self.assertEqual(body,payload)
            hg.sendto(b"reply-"+payload,addr)
            self.assertEqual(gg.recvfrom(2048)[0],b"reply-"+payload)
            self.assertEqual(routes,[expected])
        self.f.rows[host.config["name"]].clear()
        return host,guest

    def evidence(self,host,guest,winner):
        for b in (host,guest):
            t=b.ticket;r="host" if t.role=="host" else "client"
            gid="game-"+t.match_id+"-"+r
            ev=MatchEvidence(t,require_start_identity=True);ev.dispatch("dispatched")
            common=dict(role=r,game_id=gid,self_profile=t.self_profile,opponent_profile=t.opponent_profile,
                        self_character_id=6 if b is host else 0,opponent_character_id=0 if b is host else 6)
            ev.feed(dict(event="game_observed",**common))
            result=ev.feed(dict(event="result_candidate",self_rounds=2 if b is winner else 1,opponent_rounds=1 if b is winner else 2,**common))
            folder=b.folder/"evidence"/t.request_id;folder.mkdir(parents=True)
            (folder/"bound-start.json").write_text(json.dumps(ev.start))
            (folder/"bound-candidate.json").write_text(json.dumps(result))

    def rearm(self,kind,next_route):
        old=[b.ticket.request_id for b in self.bridges]
        for b in self.bridges:b.config["force_relay"]=next_route=="relay"
        if kind=="rematch":
            for b in self.bridges:b.command("rematch",b.mid)
        else:
            for b in self.bridges:b.command("next",b.mid)
        self.until(lambda:all((b.folder/"rearm-request.txt").is_file() for b in self.bridges))
        for b,request in zip(self.bridges,old):
            p=b.folder/"rearm-request.txt";p.rename(b.folder/"rearm-processing.txt")
            (b.folder/"rearm-result.txt").write_bytes(f"SRREARM1\n{request}\nready\n".encode())
        self.ready(next_route)
        for b,request in zip(self.bridges,old):
            self.assertTrue((b.folder/"archive"/request/"connection-ticket.json").is_file())
            self.assertFalse((b.folder/"connect-request.txt").exists())
            self.assertFalse((b.folder/"connect-result.txt").exists())

    def counts(self,expected,unrated=0):
        with InternetLobby(self.f.dbroot) as l:
            self.assertEqual(l.one("SELECT count(*) n FROM trial_rating_events")["n"],expected)
            self.assertEqual(l.one("SELECT count(*) n FROM matches WHERE state='complete'")["n"],expected)
            self.assertEqual(l.one("SELECT count(*) n FROM matches WHERE state='disputed'")["n"],unrated)
            self.assertEqual(l.one("SELECT count(*) n FROM active")["n"],0)
            self.assertEqual(l.one("SELECT count(*) n FROM queue")["n"],0)
            self.assertEqual(sum(l.profile(b.token)["rating"] for b in self.bridges),3000)

    def test_six_ranked_matches_plus_interruption_without_bridge_restart(self):
        for b in self.bridges:b.command("start_ranked","-")
        self.ready("direct")
        originals=[id(b) for b in self.bridges]
        for i in range(6):
            if i:self.rearm("rematch" if i%2 else "next","relay" if i%2 else "direct")
            host,guest=self.dispatch()
            self.evidence(host,guest,self.bridges[i%2])
            # KO alone must not revoke the UDP route; one peer returning is
            # likewise insufficient. Native return markers are ticket-bound.
            self.until(lambda:all(b.message=="awaiting_native_return" for b in self.bridges))
            self.assertTrue(all(b.tunnel is not None for b in self.bridges))
            for b in (host,guest):
                folder=b.folder/"evidence"/b.ticket.request_id
                candidate=json.loads((folder/"bound-candidate.json").read_text())
                (folder/"bound-return.json").write_text(json.dumps({**{k:candidate[k] for k in ("match_id","request_id","game_id")},"state":"complete_candidate","observed_at":time.time()}))
                if b is host:
                    self.until(lambda:host.message=="awaiting_result_confirmation")
                    self.assertEqual(guest.state,"connected")
                    self.assertTrue(all(x.tunnel is not None for x in self.bridges))
            self.until(lambda:all(b.state=="complete" for b in self.bridges))
            self.counts(i+1)
            self.assertEqual([id(b) for b in self.bridges],originals)
            self.assertTrue(all(b.tunnel is None for b in self.bridges))
        self.rearm("next","relay")
        host,guest=self.dispatch();self.evidence(host,guest,host)
        self.until(lambda:all(b.candidate_sent for b in self.bridges))
        # Interrupt before the result-review grace interval ends.
        report_interruption(host)
        self.until(lambda:all(b.state=="disputed" for b in self.bridges))
        self.assertEqual([b.details["reason"] for b in self.bridges],["game_interrupted","game_interrupted"])
        self.counts(6,1)
        self.assertEqual(len(self.requests),14);self.assertEqual(len(self.matches),7)

class ManualTrial(unittest.TestCase):
    def test_beta_checklist_does_not_assert_release_validated(self):
        with tempfile.TemporaryDirectory() as d:
            values=default_manual()
            for k in ("internet_direct","internet_relay","ranked_settlement","free_settlement",
                      "server_restart","desync_recovery","continuous_20","process_exit"):
                self.assertEqual(values[k],"not_tested")
            out=Path(d)/"manual.json"
            data=export_trial(out,{"checks":{"windows":"ok"},"mode":"standalone"},dict.fromkeys(values,"pass"))
            self.assertFalse(data["release_validated"])
            self.assertEqual(data["purpose"],"manual_windows_trial")
            self.assertEqual(data["version"],"1.0.10")
            self.assertIsNone(data["session_evidence"])
            self.assertEqual(json.loads(out.read_text())["manual_self_report"],dict.fromkeys(values,"pass"))
            values.pop("internet_relay")
            with self.assertRaises(ValueError):validate_manual(values)

if __name__=="__main__":unittest.main()
