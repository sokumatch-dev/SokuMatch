import configparser
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from sokurank import integration_bridge as bridge
from sokurank.settings import apply_game_pending,load_settings
from sokurank.internet_room import create_room,remember_invite,load_invite,set_route_preference,parse_invite
from sokurank.matchmaking import MatchError

class Child:
    def poll(self):return None

class InGameTests(unittest.TestCase):
    def test_login_failure_then_explicit_retry(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);cfg={"invite_reference":"ref","name":"Alpha","force_relay":True}
            stop=threading.Event()
            with patch("sokurank.internet_room.load_invite",return_value=cfg), patch("sokurank.internet_room.login_invite",side_effect=[OSError("offline"),{"name":"Alpha","force_relay":True,"token":"fake"}]) as login, patch.object(bridge,"run_bridge") as run:
                t=threading.Thread(target=bridge.run_invited_bridge,args=(root,Child(),cfg),kwargs={"stop_event":stop});t.start()
                try:
                    end=time.monotonic()+5
                    while time.monotonic()<end:
                        p=configparser.ConfigParser()
                        p.read(root/"integration-status.ini",encoding="utf-16")
                        if p.get("Integration","auth_state",fallback="")=="retry_available":break
                        time.sleep(.05)
                    else:self.fail("no retry state")
                    self.assertEqual(login.call_count,1);self.assertFalse(run.called)
                    (root/"integration-request.txt").write_bytes(b"auth_retry\n-\n")
                    t.join(5);self.assertFalse(t.is_alive())
                    self.assertEqual(login.call_count,2);self.assertTrue(run.called)
                    self.assertEqual(run.call_args.args[2]["invite_reference"],"ref")
                finally:stop.set();t.join(6)
    def test_persist_route_without_secret(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);room=create_room(root/"room","127.0.0.1",["Alpha","Beta"])
            src=room/"invite-01.json";invite=parse_invite(src.read_bytes());ref=root/"reference.json"
            remember_invite(ref,src,invite["fingerprint"])
            self.assertFalse(load_invite(ref)["force_relay"])
            set_route_preference(ref,True);self.assertFalse(load_invite(ref)["force_relay"])
            set_route_preference(ref,False);self.assertTrue(load_invite(ref)["force_relay"])
            self.assertNotIn(invite["secret"],ref.read_text())
    def test_route_guard(self):
        b=bridge.Bridge.__new__(bridge.Bridge);b.internet=True;b.config={"invite_reference":"ref","force_relay":True};b.mid=None;b.used=False;b.auto_search=False;b.state="waiting"
        with self.assertRaises(MatchError):b.command("route_direct","-")
        b.state="idle"
        with patch("sokurank.internet_room.set_route_preference") as persist,patch.object(b,"write_status"):
            b.command("route_direct","-");persist.assert_called_once_with("ref",True);self.assertFalse(b.config["force_relay"])
    def test_new_pending_generation_not_lost(self):
        from sokurank.settings import save_settings
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);pending=root/"pending-network.txt";dst=root/"settings.json"
            first=b"schema=1\ndelay=4\nrollback=8\ntarget=3\nauto=0\nstats=1\n";second=first.replace(b"delay=4",b"delay=5")
            pending.write_bytes(first)
            def new_generation(path,settings):
                save_settings(path,settings);pending.write_bytes(second)
            with patch("sokurank.settings.save_settings",side_effect=new_generation):
                apply_game_pending(pending,dst)
            self.assertEqual(pending.read_bytes(),second)
            apply_game_pending(pending,dst);self.assertEqual(load_settings(dst).default_delay,5)
