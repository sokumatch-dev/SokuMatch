import base64,hashlib,json,tempfile,unittest,zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from sokurank.updater import canonical,verify_envelope,check,install,safe_name,digest_file
from sokurank.web_stats import Sync,publish
from sokurank.internet_lobby import InternetLobby
class Updates(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name);self.old=self.root/"old";self.old.mkdir()
        self.key=Ed25519PrivateKey.generate();self.pub=base64.b64encode(self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()
        self.cfg=dict(enabled=True,feed="https://updates.example.org/feed.json",public_key=self.pub)
        self.path=self.root/"SokuMatch-Windows-EXPERIMENTAL-v0.13.0.zip"
        self.files={"SokuMatch.exe":b"fake PE test","build/d3d9.dll":b"fake DLL test"}
        manifest={"version":"0.13.0","experimental":True,"files":[{"path":n,"size":len(b),"sha256":hashlib.sha256(b).hexdigest()} for n,b in self.files.items()]}
        with zipfile.ZipFile(self.path,"w") as z:
            for n,b in self.files.items():z.writestr(n,b)
            z.writestr("manifest.json",json.dumps(manifest))
        self.m=dict(version="0.13.0",channel="experimental",file=self.path.name,size=self.path.stat().st_size,sha256=digest_file(self.path))
    def envelope(self,m):return {"manifest":m,"signature":base64.b64encode(self.key.sign(canonical(m))).decode()}
    def test_signed_feed_and_side_by_side(self):
        e=self.envelope(self.m)
        self.assertEqual(check(self.cfg,"0.12.0",fetch=lambda u:json.dumps(e).encode()),self.m)
        self.assertIsNone(verify_envelope(e,self.pub,"0.13.0"))
        (self.old/"userdata").mkdir();(self.old/"userdata/game.json").write_text("{}");(self.old/"userdata/token.json").write_text("secret")
        target=install(self.cfg,self.m,self.old,download=lambda u,p:p.write_bytes(self.path.read_bytes()))
        self.assertEqual((target/"SokuMatch.exe").read_bytes(),self.files["SokuMatch.exe"]);self.assertTrue(self.old.exists())
        self.assertTrue((target/"userdata/game.json").exists());self.assertFalse((target/"userdata/token.json").exists())
        with self.assertRaises(FileExistsError):install(self.cfg,self.m,self.old,download=lambda u,p:p.write_bytes(self.path.read_bytes()))
    def test_tamper_and_traversal(self):
        e=self.envelope(self.m);e["manifest"]=dict(self.m,sha256="1"*64)
        with self.assertRaises(ValueError):verify_envelope(e,self.pub,"0.12.0")
        with self.assertRaises(ValueError):install(self.cfg,self.m,self.old,download=lambda u,p:p.write_bytes(b"tampered"))
        for n in ("../x","C:/x","build\\x","CON.txt","a/../x","userdata/x","update-config.json","x."):
            with self.assertRaises(ValueError):safe_name(n)
        self.assertFalse((self.root/"SokuRank-v0.13.0").exists())
    def test_signed_zip_with_traversal_is_rejected(self):
        with zipfile.ZipFile(self.path,"a") as z:z.writestr("../escape",b"x")
        m=dict(self.m,size=self.path.stat().st_size,sha256=digest_file(self.path))
        verified=verify_envelope(self.envelope(m),self.pub,"0.12.0")
        with self.assertRaises(ValueError):install(self.cfg,verified,self.old,download=lambda u,p:p.write_bytes(self.path.read_bytes()))
        self.assertFalse((self.root/"escape").exists())
class Synchronization(unittest.TestCase):
    def test_dedup_retry_and_new_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"trial";out=Path(d)/"ranking.json"
            with InternetLobby.initialize(folder) as l:l.create_account("alpha","Alpha","validpassword1")
            clock=[0];sent=[]
            def sender(data):
                sent.append(data)
                if len(sent)==1:raise OSError("simulated outage")
            s=Sync(folder,out,sender,lambda:clock[0])
            self.assertEqual(s.tick(),"retry");self.assertEqual(s.tick(),"unchanged");self.assertEqual(len(sent),1)
            clock[0]=15
            self.assertEqual(s.tick(),"published");self.assertEqual(s.tick(),"unchanged")
            with InternetLobby(folder) as l:l.create_account("beta","Beta","validpassword2")
            self.assertEqual(s.tick(),"published");self.assertEqual(len(sent),3)
            result=json.loads(out.read_text());self.assertEqual(len(result["players"]),2);self.assertEqual(result["history"],[])
            requests=[];publish(result,"https://trial.supabase.co","sb_secret_TEST",send=requests.append)
            self.assertIn("sokurank_trial_stats",requests[0].full_url)
            self.assertEqual(json.loads(requests[0].data),result)
            with self.assertRaises(ValueError):publish(result,"https://trial.supabase.co","sb_publishable_TEST",send=requests.append)
if __name__=="__main__":unittest.main()
