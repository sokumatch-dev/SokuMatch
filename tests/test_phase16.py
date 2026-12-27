import tempfile,unittest,struct,shutil,json
from pathlib import Path
from unittest.mock import patch
from sokurank import standalone as s
from sokurank.settings import NetworkSettings
from sokurank.swrstoys import module_ini, launch_env, BUNDLED_REL, RANK_REL

def pe(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    data=bytearray(64);data[:2]=b"MZ";struct.pack_into("<I",data,60,64)
    path.write_bytes(data+b"PE\0\0L\x01")

class SWRSToysTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.src=self.root/"original";self.src.mkdir()
        self.game=self.src/"th123.exe";self.game.write_bytes(b"fixture")
        for name in ("th123a.dat","th123b.dat","th123c.dat"):(self.src/name).write_bytes(b"fixture")
        pe(self.src/"d3d9.dll");self.module=self.root/"SokuRankModule.dll";pe(self.module)
        pe(self.src/"modules"/"palette"/"palette.dll")
        self.ini=self.src/"SWRSToys.ini"
        self.ini.write_bytes(b"[Module]\r\n;preserve\r\nPalette=modules/palette/palette.dll\r\n[Other]\r\nValue=1\r\n")
        self.dest=self.root/"session"
        p=patch.object(s,"GAME_MD5",s.digest(self.game,"md5"));p.start();self.addCleanup(p.stop)
    def prepare(self):
        return s.prepare_session(self.game,self.dest,NetworkSettings(3,7,False,2,True),None,swrstoys=True,module=self.module)
    def test_preserves_original_and_load_order(self):
        before={p.relative_to(self.src):p.read_bytes() for p in self.src.rglob("*") if p.is_file()}
        result=self.prepare()
        self.assertEqual(before,{p.relative_to(self.src):p.read_bytes() for p in self.src.rglob("*") if p.is_file()})
        self.assertEqual((result/"d3d9.dll").read_bytes(),before[Path("d3d9.dll")])
        raw=(result/"SWRSToys.ini").read_text()
        self.assertLess(raw.index("SokuRankGiuroll="),raw.index("Palette="))
        self.assertLess(raw.index("SokuRankGiuroll="),raw.index("SokuRank="))
        self.assertLess(raw.index("SokuRank="),raw.index("[Other]"))
        env=launch_env(result,s.GIUROLL_SHA256)
        self.assertEqual(env["SOKURANK_SWRSTOYS"],"1")
        gr=Path(env["SOKURANK_GIUROLL_PATH"])
        self.assertEqual(s.digest(gr),s.GIUROLL_SHA256)
        self.assertIn("default_delay=3",(gr.parent/"giuroll.ini").read_text())
        self.assertEqual((gr.parent/"giuroll.ini").read_bytes(),(result/"sokurank/giuroll.ini").read_bytes())
        (result/"SWRSToys.ini").write_text("tampered")
        with self.assertRaises(ValueError):launch_env(result,s.GIUROLL_SHA256)
    def test_windowresizer_active_wins_and_preserves_ini(self):
        from sokurank.display import effective_display_mode,windowresizer_registered
        from types import SimpleNamespace
        import os
        dll=self.src/"modules/WindowResizer/WindowResizer.dll"
        pe(dll)
        cfg=dll.with_suffix(".ini")
        cfg.write_bytes(b"[Size]\r\nWidth=1330\r\n")
        self.ini.write_text("[Module]\nWindowResizer=modules/WindowResizer/WindowResizer.dll\n")
        before=self.ini.read_bytes(),cfg.read_bytes()
        dest=self.prepare()
        self.assertTrue(windowresizer_registered(dest))
        self.assertEqual(effective_display_mode(dest,"borderless"),"original")
        self.assertEqual((self.ini.read_bytes(),cfg.read_bytes()),before)
        self.assertEqual((dest/"modules/WindowResizer/WindowResizer.ini").read_bytes(),before[1])
        with patch.object(s,"os",SimpleNamespace(name="nt",environ=os.environ)),patch.object(s.subprocess,"Popen") as launch:
            s.launch_session(dest,display_mode="borderless")
            env=launch.call_args.kwargs["env"]
            self.assertEqual(env["SOKURANK_DISPLAY_MODE"],"original")
            self.assertEqual(env["SOKURANK_SWRSTOYS"],"1")
    def test_windowresizer_disabled_does_not_override(self):
        from sokurank.display import effective_display_mode
        pe(self.src/"modules/WindowResizer/WindowResizer.dll")
        self.ini.write_text("[Module]\n;WindowResizer=modules/WindowResizer/WindowResizer.dll\n")
        dest=self.prepare()
        self.assertEqual(effective_display_mode(dest,"borderless"),"borderless")
    def test_windowresizer_alias_hash_detection(self):
        from sokurank import display
        dll=self.src/"modules/custom/other.dll"
        pe(dll)
        self.ini.write_text("[Module]\nDisplay=modules/custom/other.dll\n")
        dest=self.prepare()
        with patch.object(display,"WINDOWRESIZER_SHA256",s.digest(dll)):
            self.assertEqual(display.effective_display_mode(dest,"borderless"),"original")
    def test_windowresizer_path_detection(self):
        from sokurank.display import effective_display_mode
        pe(self.src/"modules/custom/WINDOWRESIZER.DLL")
        self.ini.write_text("[Module]\nCustom=modules/custom/WINDOWRESIZER.DLL\n")
        dest=self.prepare()
        self.assertEqual(effective_display_mode(dest,"borderless"),"original")
    def test_existing_matching_giuroll(self):
        gr=self.src/"modules"/"giuroll";gr.mkdir()
        shutil.copy2(s.VENDOR/"giuroll.dll",gr/"giuroll.dll")
        shutil.copy2(s.VENDOR/"giuroll-default.ini",gr/"giuroll.ini")
        original=(gr/"giuroll.ini").read_bytes()
        self.ini.write_text("[Module]\nGiuroll=modules/giuroll/giuroll.dll\n")
        result=self.prepare();self.assertIn("SokuRankGiuroll=",(result/"SWRSToys.ini").read_text())
        self.assertFalse((result/"modules/giuroll/giuroll.dll").exists())
        self.assertEqual(s.digest(result/BUNDLED_REL),s.GIUROLL_SHA256)
        self.assertEqual(len(list(result.rglob("giuroll.dll"))),1)
        self.assertEqual(original,(gr/"giuroll.ini").read_bytes())
    def test_incompatible_giuroll_replaced(self):
        old=self.src/"modules"/"giuroll"/"giuroll.dll";pe(old)
        original=old.read_bytes()
        self.ini.write_text("[Module]\nGiuroll=modules/giuroll/giuroll.dll\n")
        result=self.prepare()
        self.assertEqual(old.read_bytes(),original)
        self.assertFalse((result/"modules/giuroll/giuroll.dll").exists())
        self.assertEqual(s.digest(result/BUNDLED_REL),s.GIUROLL_SHA256)
        _,_,entries,_=module_ini((result/"SWRSToys.ini").read_bytes())
        self.assertEqual(list(entries),["sokurankgiuroll","sokurank"])
        self.assertEqual(Path(launch_env(result,s.GIUROLL_SHA256)["SOKURANK_GIUROLL_PATH"]),result/BUNDLED_REL)
    def test_multiple_old_and_missing_entries_bypassed(self):
        pe(self.src/"modules"/"old"/"giuroll-old.dll")
        pe(self.src/"modules"/"other"/"giuroll-hagb.dll")
        self.ini.write_text("[Module]\nA=modules/old/giuroll-old.dll\nB=modules/other/giuroll-hagb.dll\nGiurollMissing=modules/missing.dll\nC=modules/old/giuroll-old.dll\nPalette=modules/palette/palette.dll\n")
        result=self.prepare()
        record=json.loads((result/"sokurank/swrstoys-session.json").read_text())
        self.assertEqual(len(record["disabled_modules"]),4)
        _,_,entries,_=module_ini((result/"SWRSToys.ini").read_bytes())
        self.assertEqual(list(entries),["sokurankgiuroll","palette","sokurank"])
        self.assertEqual(len(list(result.rglob("*giuroll*.dll"))),1)
    def test_root_and_unregistered_dlls_omitted(self):
        pe(self.src/"giuroll.dll")
        pe(self.src/"modules/unused/giuroll-old.dll")
        self.ini.write_text("[Module]\nGiuroll=giuroll.dll\n")
        result=self.prepare()
        self.assertFalse((result/"giuroll.dll").exists())
        self.assertFalse((result/"modules/unused/giuroll-old.dll").exists())
        self.assertTrue((self.src/"giuroll.dll").exists())
    def test_identical_renamed_dll_omitted(self):
        alias=self.src/"modules/alias/rollback.dll"
        alias.parent.mkdir()
        shutil.copy2(s.VENDOR/"giuroll.dll",alias)
        self.ini.write_text("[Module]\nNet=modules/alias/rollback.dll\n")
        result=self.prepare()
        self.assertFalse((result/"modules/alias/rollback.dll").exists())
        self.assertTrue(alias.exists())
    def test_use_bundled_template_not_legacy_config(self):
        old=self.src/"modules"/"SokuRankGiuroll";old.mkdir()
        pe(old/"giuroll.dll");(old/"giuroll.ini").write_text("[Netplay]\nunknown_old_key=777\n")
        self.ini.write_text("[Module]\nSokuRankGiuroll=modules/SokuRankGiuroll/giuroll.dll\n")
        result=self.prepare()
        cfg=(result/BUNDLED_REL.parent/"giuroll.ini").read_text()
        self.assertIn("default_delay=3",cfg)
        self.assertIn("max_rollback_preference=7",cfg)
        self.assertNotIn("unknown_old_key",cfg)
        self.assertIn("unknown_old_key",(old/"giuroll.ini").read_text())
    def test_launch_rejects_tampered_active_dll(self):
        result=self.prepare()
        (result/"modules/palette/palette.dll").write_bytes(b"tampered")
        with self.assertRaises(ValueError):launch_env(result,s.GIUROLL_SHA256)
    def test_launch_rejects_old_policy(self):
        result=self.prepare()
        path=result/"sokurank/swrstoys-session.json"
        record=json.loads(path.read_text());record.pop("policy")
        path.write_text(json.dumps(record))
        with self.assertRaises(ValueError):launch_env(result,s.GIUROLL_SHA256)
    def test_launch_rejects_reordered_giuroll_even_if_manifest_updated(self):
        result=self.prepare();ini=result/"SWRSToys.ini"
        lines=ini.read_text().splitlines(keepends=True)
        index=next(i for i,l in enumerate(lines) if l.startswith("SokuRankGiuroll="))
        old=lines.pop(index);pos=next(i for i,l in enumerate(lines) if l.startswith("Palette="));lines.insert(pos+1,old)
        ini.write_text("".join(lines));path=result/"sokurank/swrstoys-session.json"
        record=json.loads(path.read_text());record["files"]["SWRSToys.ini"]=s.digest(ini)
        path.write_text(json.dumps(record))
        with self.assertRaises(ValueError):launch_env(result,s.GIUROLL_SHA256)
    def test_empty_module_section(self):
        self.ini.write_text("[Module]")
        result=self.prepare()
        _,_,entries,_=module_ini((result/"SWRSToys.ini").read_bytes())
        self.assertEqual(list(entries),["sokurankgiuroll","sokurank"])
    def test_hash_comment_disabled(self):
        self.ini.write_text("[Module]\n#Giuroll=modules/missing/giuroll.dll\n")
        result=self.prepare()
        self.assertIn("; #Giuroll=",(result/"SWRSToys.ini").read_text())
    def test_conflict_rejected(self):
        pe(self.src/"modules"/"InGameHostlist.dll")
        self.ini.write_text("[Module]\nHost=modules/InGameHostlist.dll\n")
        with self.assertRaises(ValueError):self.prepare()
    def test_parser_fail_closed(self):
        for v in ("[Modules]\na=modules/a.dll","[Module]\na=../a.dll","[Module]\na=C:/a.dll","[Module]\na=modules/../a.dll","[Module]\na=modules/a.dll\nA=modules/b.dll","[Module]\na=modules/a.dll\nb=modules/A.dll","[Module]\na=\n","[Module]\na=modules/a.dll\n[Module]\nb=modules/b.dll"):
            with self.subTest(v=v),self.assertRaises(ValueError):module_ini(v.encode())
    def test_utf16(self):
        lines,_,entries,enc=module_ini("[Module]\r\nテスト=modules/a.dll\r\n".encode("utf-16"))
        self.assertEqual(enc,"utf-16");self.assertIn("テスト",entries)
    def test_symlink_rejected(self):
        (self.src/"modules"/"linked").symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(ValueError):self.prepare()
        self.assertFalse(self.dest.exists())
