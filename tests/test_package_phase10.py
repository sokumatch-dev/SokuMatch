import tempfile,unittest,struct,zipfile,json,hashlib
from pathlib import Path
from scripts.package_release import package,pe_machine,sha256
class PackageTests(unittest.TestCase):
    def pe(self,p,machine):
        p.parent.mkdir(parents=True,exist_ok=True);h=bytearray(64);h[:2]=b"MZ";struct.pack_into("<I",h,60,64)
        p.write_bytes(h+b"PE\0\0"+struct.pack("<H",machine))
    def test_packaging_manifest_and_rejects_game(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dist=root/"dist";v=dist/"_internal"/"vendor"/"giuroll";self.pe(dist/"SokuMatch.exe",0x8664);self.pe(dist/"build"/"d3d9.dll",0x14c);self.pe(v/"giuroll.dll",0x14c);self.pe(dist/"build"/"SokuRankModule.dll",0x14c)
            (v/"giuroll-default.ini").write_text("test");(dist/"README.txt").write_text("test");(dist/"困ったときは.txt").write_text("test");(dist/"licenses").mkdir()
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
            out=root/"release.zip";result=package(dist,out,giuroll_digest=digest,strict=False)
            self.assertEqual(result,sha256(out))
            with zipfile.ZipFile(out) as z:
                self.assertIn("SokuMatch.exe",z.namelist());manifest=json.loads(z.read("manifest.json"))
                self.assertTrue(manifest["experimental"]);self.assertEqual(manifest["version"],"1.0.10")
            self.pe(dist/"build"/"d3d9.dll",0x8664)
            with self.assertRaises(ValueError):package(dist,root/"wrong.zip",giuroll_digest=digest,strict=False)
if __name__=="__main__":unittest.main()
