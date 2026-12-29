import tempfile,unittest,struct,zipfile,json,hashlib,subprocess,sys
from unittest.mock import patch
from pathlib import Path
from scripts.package_release import package,pe_machine,sha256,GUIDE_FILES
class PackageTests(unittest.TestCase):
    def pe(self,p,machine):
        p.parent.mkdir(parents=True,exist_ok=True);h=bytearray(64);h[:2]=b"MZ";struct.pack_into("<I",h,60,64)
        p.write_bytes(h+b"PE\0\0"+struct.pack("<H",machine))
    def test_packaging_manifest_and_rejects_game(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dist=root/"dist";v=dist/"_internal"/"vendor"/"giuroll";self.pe(dist/"SokuMatch.exe",0x8664);self.pe(dist/"build"/"d3d9.dll",0x14c);self.pe(v/"giuroll.dll",0x14c);self.pe(dist/"build"/"SokuRankModule.dll",0x14c)
            (v/"giuroll-default.ini").write_text("test")
            subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/"scripts"/"organize_release.py"),str(dist)],check=True)
            (dist/"licenses").mkdir()
            for name in ("TENSOKUKAN_LICENSE.txt","INGAMEHOSTLIST_LICENSE.txt","LICENSE-giuroll.txt","SOKULIB_LICENSE.txt"):(dist/"licenses"/name).write_text("fixture")
            digest=sha256(v/"giuroll.dll")
            with self.assertRaises(ValueError):package(dist,root/"bad.zip",giuroll_digest="0"*64,strict=False)
            (dist/"th123.exe").write_text("forbidden")
            with self.assertRaises(ValueError):package(dist,root/"bad.zip",giuroll_digest=digest,strict=False)
            (dist/"th123.exe").unlink()
            for forbidden in ("WindowResizer.dll","WindowResizer.ini","Default.db","SWRSToys.ini","score123.dat"):
                (dist/forbidden).write_text("forbidden")
                with self.assertRaises(ValueError):package(dist,root/"bad.zip",giuroll_digest=digest,strict=False)
                (dist/forbidden).unlink()
            with self.assertRaises((ValueError,OSError)):package(dist,root/"strict.zip",giuroll_digest=digest)
            missing=dist/"README.zh-CN.txt"; data=missing.read_bytes();missing.unlink()
            with self.assertRaisesRegex(ValueError,"missing distribution file"):package(dist,root/"missing.zip",giuroll_digest=digest,strict=False)
            missing.write_bytes(data)
            (dist/"build"/"build-self-test.json").write_text(json.dumps({"schema":1,"version":"1.0.10","status":"pass","native_exports":True,"runtime_imports":True}),encoding="utf8")
            with patch("sokurank.buildcheck.verify_native"):
                (dist/"unexpected.txt").write_text("not allowed")
                with self.assertRaisesRegex(ValueError,"unexpected user-facing root"):package(dist,root/"unexpected.zip",giuroll_digest=digest)
                (dist/"unexpected.txt").unlink()
                package(dist,root/"strict.zip",giuroll_digest=digest)
            out=root/"release.zip";result=package(dist,out,giuroll_digest=digest,strict=False)
            self.assertEqual(result,sha256(out))
            with zipfile.ZipFile(out) as z:
                self.assertIn("SokuMatch.exe",z.namelist());manifest=json.loads(z.read("manifest.json"))
                self.assertTrue(manifest["experimental"]);self.assertEqual(manifest["version"],"1.0.10")
                docs={x["path"]:x for x in manifest["files"] if x["path"] in GUIDE_FILES}
                self.assertEqual(set(docs),set(GUIDE_FILES))
                sources=("USER_GUIDE.txt","USER_GUIDE.en.txt","USER_GUIDE.zh-CN.txt",
                         "TROUBLESHOOTING.txt","TROUBLESHOOTING.en.txt","TROUBLESHOOTING.zh-CN.txt")
                for name,source in zip(GUIDE_FILES,sources):
                    raw=z.read(name)
                    self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
                    self.assertEqual(raw.decode("utf-8-sig").replace("\r\n","\n"),(Path(__file__).resolve().parents[1]/"docs"/source).read_text(encoding="utf8"))
                    self.assertEqual(docs[name]["sha256"],hashlib.sha256(raw).hexdigest())
            self.pe(dist/"build"/"d3d9.dll",0x8664)
            with self.assertRaises(ValueError):package(dist,root/"wrong.zip",giuroll_digest=digest,strict=False)
if __name__=="__main__":unittest.main()
