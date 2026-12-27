import tempfile,unittest,sqlite3
from pathlib import Path
from sokurank.internet_room import create_room,parse_invite,remember_invite,load_invite,login_invite,RoomServer
from sokurank.internet_lobby import InternetClient,InternetLobby
from sokurank.server_admin import Manager,RoomLock,issue_invite,backup_room,read_status
from sokurank.server_smoke import free
import socket
class ServerManagerTests(unittest.TestCase):
    def test_lifecycle_and_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);room=create_room(root/"room","127.0.0.1",["A","B"],free(socket.SOCK_STREAM),free(socket.SOCK_DGRAM))
            m=Manager();m.start(room,"127.0.0.1")
            try:
                self.assertTrue(m.running())
                with self.assertRaises(OSError):RoomLock(room)
                with self.assertRaises(OSError):backup_room(room,root/"backup")
                configs=[]
                for i in (1,2):
                    inv=room/f"invite-{i:02}.json";p=parse_invite(inv.read_bytes());r=root/f"ref{i}.json"
                    remember_invite(r,inv,p["fingerprint"]);configs.append(login_invite(load_invite(r)))
                a,b=configs;ca,cb=InternetClient(a),InternetClient(b)
                ca.join(a["token"],"ranked");cb.join(b["token"],"ranked")
                s=m.snapshot(room);self.assertTrue(all(r["recent"] for r in s["players"]));self.assertEqual(s["matches"][0]["state"],"offered")
                self.assertNotIn("secret",str(s))
                p=issue_invite(room,"C");self.assertEqual(parse_invite(p.read_bytes())["name"],"C")
                with self.assertRaises(ValueError):issue_invite(room,"C")
            finally:m.stop()
            self.assertFalse(m.running())
            backup_room(room,root/"backup");self.assertTrue((root/"backup"/"server.key").is_file())
            m.start(room,"127.0.0.1")
            try:
                self.assertEqual(m.server.recovered,1);s=m.snapshot(room);self.assertEqual(s["matches"][0]["state"],"disputed")
                self.assertTrue(all(r["rating"]==1500 for r in s["players"]))
                self.assertEqual(login_invite(load_invite(root/"ref1.json"))["name"],"A")
            finally:m.stop()
    def test_lock_released_if_bind_fails(self):
        with tempfile.TemporaryDirectory() as d,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1",0));room=create_room(Path(d)/"room","127.0.0.1",["A","B"],free(socket.SOCK_STREAM),s.getsockname()[1])
            with self.assertRaises(OSError):RoomServer(room,"127.0.0.1")
            lock=RoomLock(room);lock.close()
if __name__=="__main__":unittest.main()
