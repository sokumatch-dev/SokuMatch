import tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
from sokurank import direct_launch as d,standalone as s
from sokurank.compat_copy import needs_compat,copy_plan,required_space
from sokurank.recovery import write_json,begin_session,expected_game
from sokurank.settings import NetworkSettings
from sokurank.swrstoys import module_ini
from test_phase16 import pe

class CompatCopy(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve();self.original=self.root/"original";self.original.mkdir()
        self.game=self.original/"th123.exe";self.game.write_bytes(b"stock")
        for name in ("th123a.dat","th123b.dat","th123c.dat"):(self.original/name).write_bytes(b"game")
        self.ini=self.original/"SWRSToys.ini";self.ini.write_text("[Module]\nPalette=modules/Palette/Palette.dll\nGiuroll=modules/oldgiuroll.dll\n")
        pe(self.original/"d3d9.dll");pe(self.original/"modules/Palette/Palette.dll")
        self.module=self.root/"SokuRankModule.dll";pe(self.module)
        self.sessions=self.root/"sessions";self.proxy=self.root/"d3d9.dll";pe(self.proxy)
        p=patch.object(s,"GAME_MD5",s.digest(self.game,"md5"));p.start();self.addCleanup(p.stop)
    def inventory(self):return {p.relative_to(self.original):p.read_bytes() for p in self.original.rglob("*") if p.is_file()}
    def prepare(self,**kw):return d.prepare_direct(self.game,self.sessions,NetworkSettings(),self.proxy,swrstoys=True,module=self.module,stopped=lambda:None,compat_copy=True,**kw)
    def test_default_ini_loader_and_source_unchanged(self):
        before=self.inventory();session=self.prepare();r=d._record(session)
        game=Path(r["game"]);root=game.parent
        self.assertNotEqual(game,self.game);self.assertEqual(r["source_game"],str(self.game))
        self.assertEqual(Path(r["ini"]),root/"SWRSToys.ini")
        _,_,entries,_=module_ini((root/"SWRSToys.ini").read_bytes())
        self.assertEqual(list(entries),["sokurankgiuroll","palette","sokurank"])
        self.assertTrue(all((root/p).is_file() for p in entries.values()))
        begin_session(session,"swrstoys",False,game_path=game)
        self.assertEqual(expected_game(session),game)
        with patch.object(d,"assert_game_stopped"),patch.object(d.subprocess,"Popen") as proc:
            d.launch_direct(session)
            self.assertEqual(proc.call_args.kwargs["cwd"],root)
            self.assertEqual(proc.call_args.kwargs["env"]["SWRSTOYS"],str(root/"SWRSToys.ini"))
        d.cleanup_direct(session,stopped=lambda:None)
        self.assertFalse((root/"SWRSToys.ini").exists());self.assertEqual(before,self.inventory())
        second=self.prepare();self.assertEqual(d._record(second)["game"],str(game))
        d.cleanup_direct(second,stopped=lambda:None)
        self.assertEqual(before,self.inventory())
    def test_safe_mode_uses_default_without_existing_modules(self):
        session=self.prepare(safe_mode=True)
        r=d._record(session);self.assertEqual(set(r["modules"]),{"sokurankgiuroll","sokurank"})
        self.assertEqual(r["disabled_count"],2)
    def test_changed_default_ini_preserved(self):
        session=self.prepare();r=d._record(session);p=Path(r["ini"]);p.write_bytes(b"user changes")
        d.cleanup_direct(session,stopped=lambda:None)
        self.assertEqual(p.read_bytes(),b"user changes")
        before=self.inventory()
        second=self.prepare();rr=d._record(second)
        self.assertEqual(rr["game"],r["game"])
        backups=list(p.parent.glob("SWRSToys.retained-*.ini"))
        self.assertEqual(len(backups),1);self.assertEqual(backups[0].read_bytes(),b"user changes")
        self.assertNotEqual(p.read_bytes(),b"user changes")
        self.assertEqual(before,self.inventory())
        d.cleanup_direct(second,stopped=lambda:None)
        third=self.prepare();d.cleanup_direct(third,stopped=lambda:None)
        self.assertEqual(backups[0].read_bytes(),b"user changes")
    def test_leftover_ini_symlink_is_not_archived(self):
        session=self.prepare();r=d._record(session);p=Path(r["ini"])
        d.cleanup_direct(session,stopped=lambda:None)
        try:p.symlink_to(self.ini)
        except (OSError,NotImplementedError):self.skipTest("symlink privilege unavailable")
        before=self.ini.read_bytes()
        with self.assertRaises(ValueError):self.prepare()
        self.assertTrue(p.is_symlink());self.assertEqual(self.ini.read_bytes(),before)
    def test_orphan_ini_preserved_after_journal_cleaned(self):
        session=self.prepare();r=d._record(session);p=Path(r["ini"])
        d.cleanup_direct(session,stopped=lambda:None);p.write_bytes(b"untracked exit changes")
        new=self.prepare()
        self.assertEqual(len(list(p.parent.glob("SWRSToys.retained-*.ini"))),1)
        self.assertEqual(next(p.parent.glob("SWRSToys.retained-*.ini")).read_bytes(),b"untracked exit changes")
        d.cleanup_direct(new,stopped=lambda:None)
    def test_detect_hash_and_observed_failure(self):
        self.assertFalse(needs_compat(self.game,self.sessions))
        self.assertTrue(needs_compat(self.game,self.sessions,force=True))
        with patch("sokurank.compat_copy.OBSERVED_DEFAULT_INI_PROXIES",{d.digest(self.original/"d3d9.dll")}):
            self.assertTrue(needs_compat(self.game,self.sessions))
        session=self.sessions/"direct-fixture";session.mkdir(parents=True)
        write_json(session/"direct-launch.json",{"game":str(self.game),"mode":"swrstoys","load_hashes":{str(self.original/"d3d9.dll"):d.digest(self.original/"d3d9.dll")}})
        write_json(session/"module-check.json",{"proxy_loaded":True,"builtin_giuroll_loaded":False,"sokurank_module_loaded":False,"configured_modules":[{"key":"palette","loaded":True}]})
        self.assertTrue(needs_compat(self.game,self.sessions))
    def test_invalid_new_proxy_no_copy(self):
        pe(self.original/"dsound.dll")
        with self.assertRaises(ValueError):self.prepare()
        self.assertFalse(self.sessions.exists())
    def test_changed_existing_copy_mod_no_overwrite(self):
        session=self.prepare();r=d._record(session);root=Path(r["game"]).parent
        d.cleanup_direct(session,stopped=lambda:None);p=root/"modules/Palette/Palette.dll";p.write_bytes(b"user change")
        with self.assertRaisesRegex(ValueError,"MODが変更"):self.prepare()
        self.assertEqual(p.read_bytes(),b"user change")

    def test_replay_excluded_and_bgm_mod_dependencies_kept(self):
        for rel in ("replay/old.rep","bgm/custom.ogg","modules/Palette/asset.dat","profile/player.pf"):
            f=self.original/rel;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b"keep")
        before=self.inventory();events=[]
        session=self.prepare(copy_progress=lambda *a:events.append(a))
        root=Path(d._record(session)["game"]).parent
        self.assertFalse((root/"replay/old.rep").exists())
        self.assertTrue((root/"replay").is_dir())
        for rel in ("bgm/custom.ogg","modules/Palette/asset.dat","profile/player.pf"):
            self.assertEqual((root/rel).read_bytes(),b"keep")
        self.assertEqual(events[0][0],"scan")
        self.assertEqual(events[-1][0],"copy")
        self.assertEqual(events[-1][1],events[-1][2])
        self.assertEqual(before,self.inventory())
        d.cleanup_direct(session,stopped=lambda:None)
        events.clear();second=self.prepare(copy_progress=lambda *a:events.append(a))
        self.assertEqual(events,[("reuse",0,0)])
        d.cleanup_direct(second,stopped=lambda:None)
    def test_low_disk_space_no_copy(self):
        before=self.inventory()
        with patch("sokurank.compat_copy.shutil.disk_usage",return_value=shutil._ntuple_diskusage(1024,1023,1)):
            with self.assertRaisesRegex(ValueError,"空き容量不足"):self.prepare()
        self.assertEqual(before,self.inventory())
        self.assertFalse(list(self.sessions.glob("compat-*")))
        self.assertFalse(list(self.sessions.glob(".compat-*")))
    def test_large_inventory_not_rejected_by_fixed_limit(self):
        # No 5 GiB disk allocation: substitute a large inventory, stop exactly at
        # the start of copying after checking that the real preflight accepts it.
        dirs,files=copy_plan(self.original)
        files.append((Path("bgm/large.ogg"),5*1024**3,0))
        self.assertGreater(required_space(files,dirs),5*1024**3)
        events=[]
        def stop_at_copy(*a):
            events.append(a)
            if a[0]=="copy":raise RuntimeError("test stop before bytes")
        with patch("sokurank.compat_copy.copy_plan",return_value=(dirs,files)),patch("sokurank.compat_copy.shutil.disk_usage",return_value=shutil._ntuple_diskusage(10*1024**3,0,10*1024**3)):
            with self.assertRaisesRegex(RuntimeError,"test stop"):self.prepare(copy_progress=stop_at_copy)
        self.assertGreater(events[-1][2],4*1024**3)
        self.assertFalse(list(self.sessions.glob(".compat-*")))
