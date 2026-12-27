import hashlib,json,socket,tempfile,threading,unittest,os,configparser
from pathlib import Path
from unittest.mock import patch,Mock
from sokurank.lan_room import create_room,load_room,serve_room,parse_invite,remember_invite,load_invite
from sokurank.lan_lobby import LanClient
from sokurank.integration_bridge import run_bridge,initial_status
class RoomTests(unittest.TestCase):
    def test_room_invite_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);room=create_room(root/"room","192.168.4.10","192.168.4.11","Host","Guest")
            a=parse_invite((room/"host-invite.json").read_bytes());b=parse_invite((room/"guest-invite.json").read_bytes())
            self.assertEqual(a["fingerprint"],b["fingerprint"]);self.assertNotEqual(a["token"],b["token"])
            self.assertEqual(load_room(room)["fingerprint"],a["fingerprint"])
            ref=root/"settings"/"lan.json";source=room/"guest-invite.json"
            self.assertIsNone(load_invite(ref))
            with self.assertRaises(ValueError):remember_invite(ref,source,"0"*64)
            remember_invite(ref,source,b["fingerprint"])
            self.assertNotIn(b["token"],ref.read_text())
            self.assertEqual(load_invite(ref)["token"],b["token"])
            source.write_bytes(source.read_bytes()+b" ")
            with self.assertRaises(ValueError):load_invite(ref)
            source.unlink()
            with self.assertRaises(OSError):load_invite(ref)
            ref.unlink();self.assertIsNone(load_invite(ref))
            with self.assertRaises(ValueError):create_room(room,"192.168.4.10","192.168.4.11","Host","Guest")
    def test_reject_public_addresses(self):
        with tempfile.TemporaryDirectory() as d:
            for host,peer in [("8.8.8.8","192.168.4.11"),("192.168.4.10","1.1.1.1"),("127.0.0.1","127.0.0.2"),("192.168.4.10","192.168.4.10")]:
                with self.assertRaises(ValueError):create_room(Path(d)/"room",host,peer,"A","B")
    def test_tls_auth_and_match(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
            room=create_room(root/"room","127.0.0.1","127.0.0.2","Host","Guest",port,allow_loopback=True)
            srv=serve_room(room,allow_loopback=True);t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            try:
                configs=[]
                for i,name in enumerate(("host-invite.json","guest-invite.json")):
                    path=room/name;p=parse_invite(path.read_bytes(),allow_loopback=True);ref=root/str(i)/"lan.json"
                    remember_invite(ref,path,p["fingerprint"],allow_loopback=True);configs.append(load_invite(ref,allow_loopback=True))
                a,b=configs;client=LanClient(a)
                self.assertEqual(client.profile(a["token"])["id"],a["id"])
                with self.assertRaises(ValueError):client.profile(b["token"])
                with self.assertRaises(ValueError):client.call("join",a["token"],("ranked",))
                first=client.join(a["token"],"ranked")
                if os.name!="nt":
                    other=LanClient(b);self.assertEqual(other.profile(b["token"])["id"],b["id"])
                    match=other.join(b["token"],"ranked");self.assertEqual(match["state"],"offered")
                    self.assertEqual(client.poll(a["token"])["state"],"offered")
            finally:srv.shutdown();srv.server_close();t.join(3)
    def test_bridge_error_not_demo(self):
        class Process:
            def poll(self):return None
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);initial_status(root)
            p=configparser.ConfigParser();p.read(root/"integration-status.ini",encoding="utf-16")
            self.assertEqual(p["Integration"]["coordinator"],"connecting")
            with patch("sokurank.integration_bridge.Bridge",side_effect=ValueError("reject")):
                run_bridge(root,Process(),{"invite_trusted":True})
            p.read(root/"integration-status.ini",encoding="utf-16")
            self.assertEqual(p["Integration"]["state"],"failed");self.assertEqual(p["Integration"]["coordinator"],"unavailable");self.assertEqual(p["Integration"]["used"],"1")

    def test_direct_launch_invalid_invite_fails_closed(self):
        from sokurank import launcher_gui as gui
        l=Mock();l.lan_error=True
        with patch.object(gui.sys,"argv",["SokuMatch.exe"]),patch.object(gui.messagebox,"showerror") as error:
            gui.Launcher.direct_start(l)
        error.assert_called_once();l.launch.assert_not_called();l.root.destroy.assert_called_once()
