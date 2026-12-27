import unittest,tempfile,json,hashlib,zipfile
from pathlib import Path
from sokurank import public_release as r, __version__
from sokurank.settings import NetworkSettings
from sokurank.lan_lobby import LanLobby
from sokurank.matchmaking import BUILD
class Version43(unittest.TestCase):
    def test_default(self):
        self.assertEqual(NetworkSettings(),NetworkSettings(2,2,False,1,False))
    def test_pair(self):
        with tempfile.TemporaryDirectory() as d:
            with LanLobby.initialize(Path(d)/"lan") as l:
                a=l.create_endpoint("A",20001,10801,"192.168.10.1")
                b=l.create_endpoint("B",20002,10802,"192.168.10.2")
                c=l.create_endpoint("C",20003,10803,"192.168.10.3")
                l.join(a["token"],"ranked");m=l.join(b["token"],"ranked")
                with l.tx():
                    l.db.execute("UPDATE matches SET winner=? WHERE id=?",(a["id"],m["id"]))
                    l._close(m["id"],"complete","test",l.clock())
                self.assertEqual(l.join_with_preferences(a["token"],"ranked",True)["state"],"waiting")
                self.assertEqual(l.join_with_preferences(b["token"],"ranked",False)["state"],"waiting")
                self.assertEqual(l.poll(a["token"])["state"],"waiting")
                self.assertEqual(l.join_with_preferences(c["token"],"ranked",False)["state"],"offered")
                self.assertEqual(l.poll(a["token"])["state"],"offered")
    def test_feed_invalid(self):
        with self.assertRaises(ValueError):r.feed(lambda p,n:b'{"release":null,"notice":"bad\nnotice"}')
    def test_update_and_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"old";root.mkdir();(root/"userdata").mkdir()
            (root/"userdata"/"network.json").write_text("{}")
            major,minor,patch_version=map(int,__version__.split("."))
            future=f"{major}.{minor}.{patch_version+1}"
            files={"SokuMatch.exe":b"test","build/d3d9.dll":b"a","build/SokuRankModule.dll":b"b"}
            m={"version":future,"experimental":True,"files":[{"path":p,"size":len(b),"sha256":hashlib.sha256(b).hexdigest()} for p,b in files.items()]}
            arc=Path(d)/"release.zip"
            with zipfile.ZipFile(arc,"w") as z:
                for p,b in files.items():z.writestr(p,b)
                z.writestr("manifest.json",json.dumps(m))
            data=arc.read_bytes();manifest={"version":future,"channel":"experimental","file":f"SokuMatch-Windows-EXPERIMENTAL-v{future}.zip","size":len(data),"sha256":hashlib.sha256(data).hexdigest()}
            f=r.feed(lambda p,n:json.dumps({"release":manifest,"notice":"test"}).encode())
            self.assertIn(future,r.announcement(f))
            with self.assertRaises(ValueError):r.install(manifest,root,fetcher=lambda p,n:b"x"*n)
            target=r.install(manifest,root,fetcher=lambda p,n:data)
            self.assertEqual((target/"SokuMatch.exe").read_bytes(),b"test")
            self.assertEqual((target/"userdata"/"network.json").read_text(),"{}")
            self.assertTrue(root.exists())
            self.assertEqual(r.install(manifest,root),target)
            (target/"SokuMatch.exe").write_bytes(b"bad")
            with self.assertRaises(ValueError):r.install(manifest,root)
