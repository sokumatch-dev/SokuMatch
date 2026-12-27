import json,socket,tempfile,threading,unittest
from pathlib import Path
from sokurank.internet_room import create_room,load_room,parse_invite,remember_invite,load_invite,login_invite,RoomServer
from sokurank.internet_lobby import InternetClient
from sokurank.matchmaking import MatchError

def port(kind):
    with socket.socket(socket.AF_INET,kind) as s:s.bind(("127.0.0.1",0));return s.getsockname()[1]

class InviteTests(unittest.TestCase):
    def test_room_tls_and_invite(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);room=create_room(root/"room","127.0.0.1",["Alpha","Beta"],port(socket.SOCK_STREAM),port(socket.SOCK_DGRAM))
            data=load_room(room);configs=[]
            for i in (1,2):
                src=room/f"invite-{i:02d}.json";invite=parse_invite(src.read_bytes());ref=root/str(i)/"reference.json"
                self.assertEqual(data["fingerprint"],invite["fingerprint"])
                with self.assertRaises(ValueError):remember_invite(ref,src,"0"*64)
                remember_invite(ref,src,invite["fingerprint"],allow_direct=i==2)
                self.assertNotIn(invite["secret"],ref.read_text())
                cfg=load_invite(ref);self.assertTrue("secret" not in cfg);self.assertEqual(cfg["force_relay"],i==1)
                configs.append(cfg)
            with self.assertRaises(ValueError):RoomServer(room,"0.0.0.0")
            srv=RoomServer(room,"127.0.0.1");t=threading.Thread(target=srv.serve_forever);t.start()
            try:
                a,b=map(login_invite,configs);client=InternetClient(a)
                self.assertNotEqual(a["id"],b["id"]);self.assertNotIn("secret",a)
                self.assertEqual(client.profile(a["token"])["rating"],1500)
                with self.assertRaises(MatchError):client.login("uninvited","not-a-valid-secret")
                client.join(a["token"],"ranked")
                match=InternetClient(b).join(b["token"],"ranked")
                self.assertEqual(match["state"],"offered")
                self.assertEqual(client.poll(a["token"])["state"],"offered")
                self.assertEqual(srv.relay.port,data["relay_port"])
                with self.assertRaises(MatchError):login_invite(configs[0])
                src=room/"invite-02.json";src.write_bytes(src.read_bytes()+b" ")
                with self.assertRaises(ValueError):load_invite(root/"2"/"reference.json")
            finally:srv.shutdown();t.join(5)
            self.assertFalse(t.is_alive())
    def test_bad_room(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for host,names in (("0.0.0.0",["a","b"]),("224.1.1.1",["a","b"]),("127.0.0.1",["a","a"])):
                with self.assertRaises(ValueError):create_room(root/"room",host,names)
    def test_server_starts_both_or_neither(self):
        with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1",0));p=port(socket.SOCK_STREAM)
            room=create_room(Path(d)/"room","127.0.0.1",["Alpha","Beta"],p,sock.getsockname()[1])
            with self.assertRaises(OSError):RoomServer(room,"127.0.0.1")
            with socket.socket() as tcp:tcp.bind(("127.0.0.1",p))

if __name__=="__main__":unittest.main()
