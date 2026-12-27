"""Release-candidate regression tests: synthetic evidence, local test rooms only."""
import configparser
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from sokurank.integration_bridge import (Bridge, REAUTHENTICATE, idle_renewable,
    renewal_due, run_bridge, run_invited_bridge)
from sokurank.lan_lobby import CoordinatorUnavailable
from sokurank.internet_room import (create_room, RoomServer, remember_invite, load_invite,
    login_invite, parse_invite)
from sokurank.internet_lobby import InternetClient, InternetLobby
from sokurank.server_admin import recover_room
from sokurank.matchmaking import MatchError
import test_phase25 as settlement
from test_phase26 import port

def snapshot(folder):
    p=configparser.ConfigParser(interpolation=None)
    p.read(Path(folder)/"integration-status.ini",encoding="utf-16")
    return dict(p["Integration"])

def fake_bridge(folder,**overrides):
    b=Mock()
    b.folder=Path(folder);b.config={"invite_trusted":True,"invite_reference":"fixture","expires_at":time.time()+3600}
    b.state="idle";b.mid=None;b.ticket=None;b.used=False;b.exit_pending=False;b.recovered=False
    b.coordinator="ready";b.auto_search=True;b.token="fixture"
    for k,v in overrides.items():setattr(b,k,v)
    return b

class HandoffTests(unittest.TestCase):
    def test_only_unambiguously_idle(self):
        with tempfile.TemporaryDirectory() as d:
            b=fake_bridge(d)
            self.assertTrue(idle_renewable(b))
            self.assertTrue(renewal_due(b,b.config["expires_at"]-59))
            self.assertFalse(renewal_due(b,b.config["expires_at"]-61))
            for k,v in [("state","checking_rematch"),("state","waiting"),("state","complete"),
                        ("state","rearming"),("state","maintenance"),("state","disputed"),
                        ("mid","offer"),("ticket",object()),("used",True),("exit_pending",True),("recovered",True)]:
                self.assertFalse(idle_renewable(fake_bridge(d,**{k:v})),(k,v))
    def test_long_idle_disconnect_handoff_does_not_cancel_or_replay(self):
        with tempfile.TemporaryDirectory() as d:
            b=fake_bridge(d);p=Mock();p.poll.return_value=None
            b.tick.side_effect=CoordinatorUnavailable("profile")
            b.lobby.profile.side_effect=CoordinatorUnavailable("profile")
            req=Path(d)/"integration-request.txt";req.write_text("start_ranked\n-\n")
            with patch("sokurank.integration_bridge.Bridge",return_value=b),patch("sokurank.integration_bridge.time.monotonic",side_effect=[0,1,32]),patch("sokurank.integration_bridge.time.sleep"):
                self.assertEqual(run_bridge(d,p,b.config),REAUTHENTICATE)
            self.assertFalse(req.exists());self.assertFalse(b.auto_search)
            b.consume.assert_called_once();b.lobby.close.assert_called_once()
            b.close.assert_not_called();b.lobby.join.assert_not_called();b.lobby.cancel_queue.assert_not_called()
    def test_short_disconnect_reconciles_first(self):
        with tempfile.TemporaryDirectory() as d:
            b=fake_bridge(d);p=Mock();p.poll.return_value=None
            stop=threading.Event()
            req=Path(d)/"integration-request.txt"
            def first():raise CoordinatorUnavailable("profile")
            def second():
                self.assertFalse(req.exists());b.lobby.profile.assert_called_once_with("fixture")
                stop.set()
            b.tick.side_effect=[None,None]
            def tick():
                if b.tick.call_count==1:first()
                else:second()
            b.tick.side_effect=tick
            def status():
                if b.coordinator=="reconnecting":req.write_text("start_ranked\n-\n")
            b.write_status.side_effect=status
            with patch("sokurank.integration_bridge.Bridge",return_value=b):
                self.assertIsNone(run_bridge(d,p,b.config,stop_event=stop))
            self.assertEqual(b.coordinator,"ready");self.assertFalse(b.auto_search)
            b.consume.assert_called_once();b.lobby.join.assert_not_called()
    def test_waiting_is_never_renewed_even_after_timeout(self):
        with tempfile.TemporaryDirectory() as d:
            b=fake_bridge(d,state="waiting");p=Mock();p.poll.return_value=None
            b.tick.side_effect=CoordinatorUnavailable("poll")
            b.lobby.profile.side_effect=CoordinatorUnavailable("profile")
            with patch("sokurank.integration_bridge.Bridge",return_value=b),patch("sokurank.integration_bridge.time.monotonic",side_effect=[0,1,32]),patch("sokurank.integration_bridge.time.sleep"):
                self.assertIsNone(run_bridge(d,p,b.config))
            self.assertEqual(b.state,"failed");self.assertTrue(b.used);self.assertEqual(b.coordinator,"unavailable")
            b.close.assert_called_once();b.lobby.join.assert_not_called()
    def test_idle_token_rejected_renews(self):
        with tempfile.TemporaryDirectory() as d:
            b=fake_bridge(d);p=Mock();p.poll.return_value=None
            b.tick.side_effect=MatchError("LAN coordinator rejected request")
            with patch("sokurank.integration_bridge.Bridge",return_value=b):
                self.assertEqual(run_bridge(d,p,b.config),REAUTHENTICATE)
            b.close.assert_not_called();b.lobby.close.assert_called_once()
    def test_terminal_disconnect_not_left_ready(self):
        with tempfile.TemporaryDirectory() as d:
            b=fake_bridge(d,state="complete",mid="x",used=True);p=Mock();p.poll.return_value=None
            b.tick.side_effect=CoordinatorUnavailable("details")
            b.lobby.profile.side_effect=CoordinatorUnavailable("profile")
            with patch("sokurank.integration_bridge.Bridge",return_value=b),patch("sokurank.integration_bridge.time.monotonic",side_effect=[0,1,32]),patch("sokurank.integration_bridge.time.sleep"):
                self.assertIsNone(run_bridge(d,p,b.config))
            self.assertEqual(b.state,"complete");self.assertEqual(b.coordinator,"unavailable")
    def test_restart_offer_clears_only_without_native_ticket(self):
        for used in (False,True):
            with self.subTest(used=used),tempfile.TemporaryDirectory() as d:
                b=fake_bridge(d,state="probing",mid="offer",used=used,sent=used)
                b.process=None;b.lan=True;b.internet=True;b.tunnel=None;b.transport_pending=False
                b.rematch_eligible.return_value=False
                b.lobby.details.return_value={"state":"disputed","reason":"server_restart"}
                Bridge.tick(b)
                self.assertEqual(b.state,"disputed" if used else "cancelled")
                self.assertEqual(b.mid,"offer" if used else None)
                self.assertFalse(b.auto_search)
                b.lobby.join.assert_not_called();b.lobby.confirm_result.assert_not_called()

class RealTLSRenewal(unittest.TestCase):
    def test_idle_reauth_same_game_and_account(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);room=create_room(root/"room","127.0.0.1",["Alpha","Beta"],port(socket.SOCK_STREAM),port(socket.SOCK_DGRAM))
            src=room/"invite-01.json";ref=root/"userdata"/"ref.json"
            remember_invite(ref,src,parse_invite(src.read_bytes())["fingerprint"])
            config=load_invite(ref);folder=root/"sessions"/"direct-001"/"sokurank";folder.mkdir(parents=True)
            (folder/"menu-status.txt").write_text("ready")
            srv=RoomServer(room,"127.0.0.1");server=threading.Thread(target=srv.serve_forever);server.start()
            stop=threading.Event();proc=Mock(pid=123);proc.poll.return_value=None
            logins=[];errors=[]
            def login(cfg):
                ready=login_invite(cfg);logins.append(ready.copy())
                if len(logins)==1:ready["expires_at"]=time.time()+20 # force client to renew early
                return ready
            def bridge():
                try:run_invited_bridge(folder,proc,config,stop_event=stop)
                except BaseException as exc:errors.append(exc)
            worker=threading.Thread(target=bridge)
            try:
                with patch("sokurank.internet_room.login_invite",side_effect=login):
                    worker.start()
                    deadline=time.monotonic()+20
                    while time.monotonic()<deadline:
                        try:s=snapshot(folder)
                        except (OSError,KeyError,configparser.Error,UnicodeError):s={}
                        if len(logins)>=2 and s.get("state")=="idle" and s.get("auth_state")=="authenticated":break
                        if errors:break
                        time.sleep(.05)
                    self.assertFalse(errors);self.assertEqual(len(logins),2)
                    self.assertEqual(s.get("state"),"idle")
                    a,b=logins;self.assertEqual(a["id"],b["id"]);self.assertNotEqual(a["token"],b["token"])
                    client=InternetClient(b)
                    self.assertEqual(client.profile(b["token"])["rating"],1500)
                    self.assertEqual(client.poll(b["token"])["state"],"idle")
                    with self.assertRaises(MatchError):client.profile(a["token"])
                    stop.set();worker.join(8)
                    self.assertFalse(worker.is_alive())
            finally:
                stop.set()
                if worker.is_alive():worker.join(8)
                srv.shutdown();server.join(5)
            self.assertFalse(errors);self.assertFalse(server.is_alive())

class ServerRestart(unittest.TestCase):
    def test_restart_discards_exact_offer_no_rating_change(self):
        with tempfile.TemporaryDirectory() as d:
            room=create_room(Path(d)/"room","127.0.0.1",["Alpha","Beta"],port(socket.SOCK_STREAM),port(socket.SOCK_DGRAM))
            with InternetLobby(room/"lobby") as lobby:
                invites=[parse_invite((room/f"invite-{i:02d}.json").read_bytes()) for i in (1,2)]
                a,b=[lobby.login(i["username"],i["secret"])["token"] for i in invites]
                lobby.join(a,"ranked");old=lobby.join(b,"ranked")["id"]
            self.assertEqual(recover_room(room),1)
            with InternetLobby(room/"lobby") as lobby:
                state=lobby.details(a,old)
                self.assertEqual((state["state"],state["reason"]),("disputed","server_restart"))
                self.assertEqual(lobby.poll(a)["state"],"idle")
                self.assertEqual(lobby.profile(a)["rating"],1500)
                self.assertEqual(lobby.profile(b)["rating"],1500)
                self.assertEqual(lobby.one("SELECT count(*) n FROM trial_rating_events")["n"],0)
                lobby.join(a,"ranked");new=lobby.join(b,"ranked")["id"]
                self.assertNotEqual(old,new)

class SettlementSoak(unittest.TestCase):
    def test_24_sequential_synthetic_results_no_duplicate_rating(self):
        f=settlement.SettlementTests();f.setUp();self.addCleanup(f.doCleanups)
        ids=set();rated=0
        # Same accounts, repeated matches, duplicate network confirmation, both modes.
        for i in range(24):
            # Alternate winning role per mode to keep rank window within range.
            if i%4 in (0,2):f.players.reverse()
            mode="ranked" if i%2==0 else "free"
            f.handshake(mode);self.assertNotIn(f.mid,ids);ids.add(f.mid)
            for token,t,x,y,own,other in ((f.a,f.ht,6,0,2,1),(f.b,f.gt,0,6,1,2)):
                ev=dict(match_id=f.mid,request_id=t.request_id,game_id="game-"+f.mid+"-"+t.role,
                        role=t.role,own_profile=t.self_profile,opponent_profile=t.opponent_profile,
                        own_character=x,opponent_character=y)
                f.l.battle_start(token,f.mid,ev)
                if token==f.a:host=dict(ev,own_rounds=own,opponent_rounds=other,verified=False,ranked=False,source="lan_test_observer")
                else:guest=dict(ev,own_rounds=own,opponent_rounds=other,verified=False,ranked=False,source="lan_test_observer")
            self.assertEqual(f.l.candidate(f.a,f.mid,host),"playing")
            self.assertEqual(f.l.candidate(f.b,f.mid,guest),"playing")
            f.now+=settlement.RESULT_GRACE
            f.vote(f.a,f.ht);f.vote(f.a,f.ht);f.vote(f.b,f.gt);f.vote(f.b,f.gt)
            self.assertEqual(f.l.details(f.a,f.mid)["state"],"complete")
            rated+=mode=="ranked";self.assertEqual(f.ledger(),rated)
            f.now+=1
        self.assertEqual(len(ids),24);self.assertEqual(rated,12)
        self.assertEqual(sum(f.l.profile(p["token"])["rating"] for p in f.players),3000)
        self.assertEqual(f.l.one("SELECT count(*) n FROM active")["n"],0)
        self.assertEqual(f.l.one("SELECT count(*) n FROM queue")["n"],0)

if __name__=="__main__":unittest.main()
