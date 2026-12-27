import base64,json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from sokurank import public_release as p,updater
from sokurank.inplace_update import cleanup_finished_helpers
class SignedTests(unittest.TestCase):
 def setUp(self):
  self.key=Ed25519PrivateKey.generate()
  self.pub=base64.b64encode(self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()
  self.m={"version":"1.0.7","channel":"experimental","file":"SokuMatch-Windows-EXPERIMENTAL-v1.0.7.zip","size":123,"sha256":"a"*64}
 def envelope(self,m):
  return {"manifest":m,"signature":base64.b64encode(self.key.sign(updater.canonical(m))).decode()}
 def test_valid(self):
  with patch.object(p,"RELEASE_PUBLIC_KEY",self.pub):
   self.assertEqual(p.signed_release(lambda path,n:json.dumps(self.envelope(self.m)).encode()),self.m)
 def test_invalid_no_fallback(self):
  with patch.object(p,"RELEASE_PUBLIC_KEY",self.pub),patch.object(p,"retry_fetch",return_value=b'{"release":null,"notice":""}') as fetch,patch.object(p,"install") as install:
   with self.assertRaises(p.UpdateError):p.startup(Path("."))
   fetch.assert_called_once_with("/v1/release/feed-v2",16384)
   install.assert_not_called()
 def test_tamper(self):
  e=self.envelope(self.m);e["manifest"]["sha256"]="b"*64
  with patch.object(p,"RELEASE_PUBLIC_KEY",self.pub),self.assertRaises(ValueError):
   p.signed_release(lambda path,n:json.dumps(e).encode())
 def test_signed_rollback(self):
  m=dict(self.m,version="1.0.3",file="SokuMatch-Windows-EXPERIMENTAL-v1.0.3.zip")
  with patch.object(p,"RELEASE_PUBLIC_KEY",self.pub),self.assertRaises(ValueError):
   p.signed_release(lambda path,n:json.dumps(self.envelope(m)).encode())
 def test_stale_is_distinguished_and_blocks_startup(self):
  m=dict(self.m,version="1.0.6",file="SokuMatch-Windows-EXPERIMENTAL-v1.0.6.zip")
  with patch.object(p,"RELEASE_PUBLIC_KEY",self.pub),patch.object(p,"retry_fetch",return_value=json.dumps(self.envelope(m)).encode()),patch.object(p,"install") as install:
   with self.assertRaises(p.UpdateError) as caught:p.startup(Path("."))
   self.assertEqual(caught.exception.stage,"feed_stale")
   install.assert_not_called()
 def test_equal_version_can_start_without_install(self):
  with patch.object(p,"RELEASE_PUBLIC_KEY",self.pub),patch.object(p,"retry_fetch",return_value=json.dumps(self.envelope(self.m)).encode()),patch.object(p,"install") as install:
   self.assertIsNone(p.startup(Path(".")))
   install.assert_not_called()
 def test_bad_signature_on_old_version_is_invalid_not_stale(self):
  e=self.envelope(self.m);e["manifest"].update(version="1.0.6",file="SokuMatch-Windows-EXPERIMENTAL-v1.0.6.zip")
  with patch.object(p,"RELEASE_PUBLIC_KEY",self.pub),patch.object(p,"retry_fetch",return_value=json.dumps(e).encode()),patch.object(p,"install") as install:
   with self.assertRaises(p.UpdateError) as caught:p.startup(Path("."))
   self.assertEqual(caught.exception.stage,"feed_invalid")
   install.assert_not_called()
 def test_transport_and_certificate_codes(self):
  for exc,stage in [(TimeoutError(),"feed_transport"),(p.signup.SignupError("secret"),"feed_certificate"),(ValueError("secret"),"feed_response")]:
   with self.subTest(stage=stage),patch.object(p,"retry_fetch",side_effect=exc),patch.object(p,"install") as install:
    with self.assertRaises(p.UpdateError) as caught:p.startup(Path("."))
    self.assertEqual(str(caught.exception),stage)
    install.assert_not_called()
 def test_finished_helper_cleanup(self):
  with tempfile.TemporaryDirectory() as tmp:
   parent=Path(tmp)
   for name,age,complete in (("oldold01",90000,True),("newnew01",60,True),("pending1",90000,False)):
    d=parent/("SokuMatch-update-"+name);d.mkdir();(d/"_internal").mkdir();(d/"SokuMatch.exe").write_bytes(b"x");(d/"plan.json").write_text("{}")
    if complete:
     marker=d/"completed.json";marker.write_text('{"schema":1,"status":"complete"}');os.utime(marker,(time.time()-age,)*2)
   self.assertEqual(cleanup_finished_helpers(parent),1)
   self.assertFalse((parent/"SokuMatch-update-oldold01").exists())
   self.assertTrue((parent/"SokuMatch-update-newnew01").exists())
   self.assertTrue((parent/"SokuMatch-update-pending1").exists())

import base64, hashlib, json, sys, tempfile, types, unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import launcher_entry as preview

class IsolatedPreviewTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.key = Ed25519PrivateKey.generate()
        self.public = base64.b64encode(self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
        self.now = 1798370000
        files = []
        for name in ["SokuMatch.exe", "build/d3d9.dll", "build/SokuRankModule.dll"]:
            p = self.root / name; p.parent.mkdir(exist_ok=True)
            data = ("fixture:" + name).encode(); p.write_bytes(data)
            files.append({"path":name,"size":len(data),"sha256":hashlib.sha256(data).hexdigest()})
        raw = json.dumps({"version":preview.__version__,"experimental":True,"files":files}).encode()
        (self.root/"manifest.json").write_bytes(raw)
        self.m = {"schema":1,"audience":preview.AUDIENCE,"channel":preview.CHANNEL,"version":preview.__version__,
                  "manifest_sha256":hashlib.sha256(raw).hexdigest(),"archive_sha256":"a"*64,
                  "issued_at":self.now-60,"expires_at":self.now+3600}
        self.sign()

    def sign(self, change=None, key=None):
        m=dict(self.m,**(change or {}))
        env={"manifest":m,"signature":base64.b64encode((key or self.key).sign(preview.canonical(m))).decode()}
        (self.root/preview.AUTH).write_text(json.dumps(env), encoding="utf-8")

    def verify(self, now=None):
        return preview.verify_package(self.root,public_key=self.public,now=self.now if now is None else now)

    def test_valid(self):
        self.assertEqual(self.verify()["verified_files"],3)
    def test_no_authorization(self):
        (self.root/preview.AUTH).unlink()
        with self.assertRaises(OSError): self.verify()
    def test_wrong_key(self):
        self.sign(key=Ed25519PrivateKey.generate())
        with self.assertRaises(InvalidSignature): self.verify()
    def test_wrong_channel(self):
        self.sign({"channel":"experimental"})
        with self.assertRaises(ValueError): self.verify()
    def test_wrong_version(self):
        self.sign({"version":"1.0.6"})
        with self.assertRaises(ValueError): self.verify()
    def test_expiry(self):
        with self.assertRaises(ValueError): self.verify(now=self.m["expires_at"])
    def test_tamper_manifest(self):
        p=self.root/"manifest.json";p.write_bytes(p.read_bytes()+b" ")
        with self.assertRaises(ValueError): self.verify()
    def test_tamper_file(self):
        p=self.root/"SokuMatch.exe";p.write_bytes(b"X"+p.read_bytes()[1:])
        with self.assertRaises(ValueError): self.verify()
    def test_extra_file(self):
        (self.root/"untrusted.dll").write_bytes(b"x")
        with self.assertRaises(ValueError): self.verify()
    def test_missing_file(self):
        (self.root/"build/d3d9.dll").unlink()
        with self.assertRaises(ValueError): self.verify()
    def test_normal_routes_are_rejected(self):
        stub=types.SimpleNamespace(ROOT=self.root,VENDOR=self.root)
        with patch.dict(sys.modules,{"sokurank.standalone":stub}), patch.object(preview,"preview_gui") as gui:
            for args in (["--setup"],["--discord-login"],["--lan-host"],["--apply-inplace","x"],["--repair-swrstoys"]):
                self.assertEqual(preview.main(args),2)
            gui.assert_not_called()
    def test_no_network_on_verification_only(self):
        stub=types.SimpleNamespace(ROOT=self.root,VENDOR=self.root)
        with patch.dict(sys.modules,{"sokurank.standalone":stub}), patch.object(preview,"PREVIEW_KEY",self.public), patch.object(preview,"offline_adapter_check",side_effect=AssertionError("no network check")):
            with patch.object(preview,"verify_package",return_value={"version":"1.0.7","verified_files":3,"archive_sha256":"a"*64}):
                with tempfile.TemporaryDirectory() as td:
                    out=Path(td)/"result.json"
                    self.assertEqual(preview.main(["--preview-check",str(out)]),0)
                    self.assertFalse(json.loads(out.read_text())["network_used"])

if __name__ == "__main__": unittest.main()
