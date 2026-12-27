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
if __name__=="__main__":unittest.main()
