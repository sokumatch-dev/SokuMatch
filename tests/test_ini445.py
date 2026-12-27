import tempfile,unittest,os,shutil
from pathlib import Path
from unittest.mock import patch
from sokurank import direct_launch as d,standalone as s,launcher_gui as gui
from sokurank.settings import NetworkSettings
from sokurank.recovery import write_json
from sokurank.compatibility import assess_modules
from test_phase16 import pe

class Ini445(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve();self.game=self.root/"game/th123.exe"
        self.game.parent.mkdir();self.game.write_bytes(b"stock")
        for n in ("th123a.dat","th123b.dat","th123c.dat"):(self.game.parent/n).write_bytes(b"game")
        self.proxy=self.game.parent/"d3d9.dll";pe(self.proxy)
        self.mod=self.root/"SokuRankModule.dll";pe(self.mod)
        for n in ("MemoryPatch","WindowResizer","AutoPunch","NetBattleCounter","BGMChanger","DPadFix"):pe(self.game.parent/f"modules/{n}.dll")
        self.ini=self.game.parent/"SWRSToys.ini"
        self.original=("[Module]\r\n"+"".join(f"{n}=modules\\{n}.dll\r\n" for n in ("MemoryPatch","WindowResizer","AutoPunch","NetBattleCounter","BGMChanger","DPadFix"))+"\r\n[Config]\r\nKey=old\r\n").encode("ascii")
        self.ini.write_bytes(self.original);self.sessions=self.root/"sessions"
        p=patch.object(s,"GAME_MD5",s.digest(self.game,"md5"));p.start();self.addCleanup(p.stop)
    def prepare(self,**kw):return d.prepare_direct(self.game,self.sessions,NetworkSettings(),self.proxy,swrstoys=True,module=self.mod,stopped=lambda:None,isolate_ap=True,**kw)
    def cleanup(self,run):d.cleanup_direct(run,stopped=lambda:None)
    def test_normal_alt_does_not_touch_original(self):
        run=self.prepare();self.assertEqual(self.ini.read_bytes(),self.original)
        self.cleanup(run);self.assertEqual(self.ini.read_bytes(),self.original)
    def test_default_ini_direct_no_copy_preserves_all_compatible_modules(self):
        run=self.prepare(default_ini=True);record=d._record(run);_,backup,lock=d._ini_paths(self.game.parent,record["id"])
        self.assertEqual(backup.read_bytes(),self.original);self.assertTrue(lock.exists())
        self.assertFalse(list(self.sessions.glob("compat-*")));self.assertEqual(Path(record["game"]),self.game)
        self.assertIn(b"SokuRankGiuroll=",self.ini.read_bytes());self.assertIn(b"SokuRank=",self.ini.read_bytes())
        self.assertEqual(set(record["modules"]),{"sokurankgiuroll","memorypatch","windowresizer","netbattlecounter","bgmchanger","dpadfix","sokurank"})
        self.assertIn("autopunch",record["disabled_modules"])
        with patch.object(d,"assert_game_stopped"),patch.object(d.subprocess,"Popen") as popen:
            d.launch_direct(run,lan_test=True)
            self.assertEqual(Path(popen.call_args.args[0][0]),self.game)
            self.assertEqual(popen.call_args.kwargs["env"]["SWRSTOYS"],str(self.ini))
        self.cleanup(run);self.assertEqual(self.ini.read_bytes(),self.original);self.assertFalse(lock.exists());self.assertFalse(backup.exists())
        self.cleanup(run)
    def test_next_launch_recovers_after_abnormal_exit(self):
        run=self.prepare(default_ini=True);d.recover_direct(self.sessions,stopped=lambda:None)
        self.assertTrue(d._record(run)["cleaned"]);self.assertEqual(self.ini.read_bytes(),self.original)
    def test_running_blocks_restore(self):
        run=self.prepare(default_ini=True);active=self.ini.read_bytes()
        def running():raise ValueError("running")
        with self.assertRaises(ValueError):d.cleanup_direct(run,stopped=running)
        self.assertEqual(self.ini.read_bytes(),active)
        self.cleanup(run)
    def test_crash_after_backup_before_swap(self):
        original_write=d.atomic_write
        def fail(path,data):
            if Path(path)==self.ini:raise OSError("simulated pre-replace crash")
            return original_write(path,data)
        with patch.object(d,"atomic_write",side_effect=fail):
            with self.assertRaises(OSError):self.prepare(default_ini=True)
        self.assertEqual(self.ini.read_bytes(),self.original)
        self.assertFalse(list(self.game.parent.glob("SokuMatch-SWRSToys*")))
    def test_session_rewrite_archived_before_restoring(self):
        run=self.prepare(default_ini=True);changed=self.ini.read_bytes().replace(b"Key=old",b"Key=new")
        self.ini.write_bytes(changed);self.cleanup(run)
        self.assertEqual(self.ini.read_bytes(),self.original);self.assertEqual((run/"SWRSToys.session-retained.ini").read_bytes(),changed)
    def test_unknown_external_edit_not_overwritten(self):
        run=self.prepare(default_ini=True);record=d._record(run);_,backup,lock=d._ini_paths(self.game.parent,record["id"])
        changed=b"[Module]\nUser=modules/User.dll\n";self.ini.write_bytes(changed)
        with self.assertRaisesRegex(ValueError,"外部変更"):self.cleanup(run)
        self.assertEqual(self.ini.read_bytes(),changed);self.assertEqual(backup.read_bytes(),self.original);self.assertTrue(lock.exists())
    def test_106_explicit_recovery_preserves_both_and_existing_mods(self):
        run=self.prepare(default_ini=True);record=d._record(run);_,backup,lock=d._ini_paths(self.game.parent,record["id"])
        changed=b"[Module]\nUser=modules/User.dll\n[Config]\nKey=new\n";self.ini.write_bytes(changed)
        mods={p:p.read_bytes() for p in (self.game.parent/"modules").glob("*.dll")}
        def confirm(session,ini):
            self.assertEqual(session,run);self.assertEqual(ini,self.ini);return True
        d.recover_direct(self.sessions,stopped=lambda:None,resolve_conflict=confirm)
        self.assertEqual(self.ini.read_bytes(),self.original);self.assertFalse(backup.exists());self.assertFalse(lock.exists())
        self.assertEqual({p:p.read_bytes() for p in mods},mods)
        self.assertEqual(next(run.glob("SWRSToys.external-retained-*.ini")).read_bytes(),changed)
        self.assertEqual(next(run.glob("SWRSToys.original-retained-*.ini")).read_bytes(),self.original)
        self.assertTrue(d._record(run)["cleaned"]);d.recover_direct(self.sessions,stopped=lambda:None)
        # Next normal launch and exit are possible.
        next_run=self.prepare(default_ini=True);self.cleanup(next_run)
    def test_106_decline_keeps_lock_backup_and_current(self):
        run=self.prepare(default_ini=True);record=d._record(run);_,backup,lock=d._ini_paths(self.game.parent,record["id"])
        changed=b"[Module]\nNew=modules/New.dll\n";self.ini.write_bytes(changed)
        with self.assertRaises(d.IniConflictError):d.cleanup_direct(run,stopped=lambda:None,resolve_conflict=lambda *a:False)
        self.assertEqual(self.ini.read_bytes(),changed);self.assertEqual(backup.read_bytes(),self.original);self.assertTrue(lock.exists())
        self.assertFalse(list(run.glob("SWRSToys.*-retained-*.ini")))
    def test_106_edit_during_confirmation_aborts(self):
        run=self.prepare(default_ini=True);record=d._record(run);_,backup,lock=d._ini_paths(self.game.parent,record["id"])
        self.ini.write_bytes(b"[Module]\nNew=modules/New.dll\n")
        latest=b"[Module]\nOther=modules/Other.dll\n"
        def confirm(*a):self.ini.write_bytes(latest);return True
        with self.assertRaisesRegex(ValueError,"変更"):d.cleanup_direct(run,stopped=lambda:None,resolve_conflict=confirm)
        self.assertEqual(self.ini.read_bytes(),latest);self.assertEqual(backup.read_bytes(),self.original);self.assertTrue(lock.exists())
    def test_106_archive_failure_keeps_both_and_can_retry(self):
        run=self.prepare(default_ini=True);record=d._record(run);_,backup,lock=d._ini_paths(self.game.parent,record["id"])
        changed=b"[Module]\nNew=modules/New.dll\n";self.ini.write_bytes(changed)
        real=d._new_file
        def fail(path,data):
            if path.name.startswith("SWRSToys.original-retained"):raise OSError("simulated disk failure")
            return real(path,data)
        with patch.object(d,"_new_file",side_effect=fail),self.assertRaises(OSError):
            d.cleanup_direct(run,stopped=lambda:None,resolve_conflict=lambda *a:True)
        self.assertEqual(self.ini.read_bytes(),changed);self.assertEqual(backup.read_bytes(),self.original);self.assertTrue(lock.exists())
        d.cleanup_direct(run,stopped=lambda:None,resolve_conflict=lambda *a:True)
        self.assertEqual(self.ini.read_bytes(),self.original)
    def test_106_corrupt_ini_archive_supported(self):
        run=self.prepare(default_ini=True);changed=b"\xff\xfe\x01";self.ini.write_bytes(changed)
        d.cleanup_direct(run,stopped=lambda:None,resolve_conflict=lambda *a:True)
        self.assertEqual(self.ini.read_bytes(),self.original)
        self.assertEqual(next(run.glob("SWRSToys.external-retained-*.ini")).read_bytes(),changed)
    def test_106_tampered_backup_never_prompts(self):
        run=self.prepare(default_ini=True);record=d._record(run);_,backup,lock=d._ini_paths(self.game.parent,record["id"])
        self.ini.write_bytes(b"[Module]\nNew=modules/New.dll\n");backup.write_bytes(b"tamper")
        from unittest.mock import Mock
        ask=Mock(return_value=True)
        with self.assertRaisesRegex(ValueError,"バックアップ"):d.cleanup_direct(run,stopped=lambda:None,resolve_conflict=ask)
        ask.assert_not_called();self.assertTrue(lock.exists())
    @unittest.skipUnless(os.name=="nt","Windows launcher lock")
    def test_106_offline_repair_old_install(self):
        from sokurank.ini_repair import repair_install
        run=self.prepare(default_ini=True)
        old=self.root/"old-version";old.mkdir();exe=old/"SokuMatch.exe";exe.write_bytes(b"test")
        (old/"userdata").mkdir();shutil.move(str(self.sessions),str(old/"userdata/sessions"))
        changed=b"[Module]\nOther=modules/Other.dll\n";self.ini.write_bytes(changed)
        repair_install(exe,stopped=lambda:None,resolve_conflict=lambda *a:True)
        self.assertEqual(self.ini.read_bytes(),self.original)
        self.assertEqual(next((old/"userdata/sessions"/run.name).glob("SWRSToys.external-retained-*.ini")).read_bytes(),changed)
        self.assertTrue(d._record(old/"userdata/sessions"/run.name)["cleaned"])
    def test_tampered_backup_not_overwritten(self):
        run=self.prepare(default_ini=True);record=d._record(run);_,backup,lock=d._ini_paths(self.game.parent,record["id"])
        active=self.ini.read_bytes();backup.write_bytes(b"tamper")
        with self.assertRaisesRegex(ValueError,"バックアップ"):self.cleanup(run)
        self.assertEqual(self.ini.read_bytes(),active);self.assertTrue(lock.exists())
    def test_other_installation_lock_refuses_to_start(self):
        run=self.prepare(default_ini=True)
        with self.assertRaisesRegex(ValueError,"INI復旧"):
            d.prepare_direct(self.game,self.root/"other-sessions",NetworkSettings(),self.proxy,swrstoys=True,module=self.mod,stopped=lambda:None,default_ini=True)
        self.cleanup(run)
    def test_actual_report_shape_switches_next_launch(self):
        run=self.prepare();record=d._record(run)
        paths=[record["proxy"],*[v for k,v in record["modules"].items() if k not in ("sokurank","sokurankgiuroll")]]
        modules=assess_modules(run,paths)
        self.assertTrue(gui.missing_internal_modules(record,{"state":"waiting_for_module"},modules))
        self.assertFalse(gui.missing_internal_modules(record,{"state":"inspection_unavailable"},modules))
        self.assertFalse(gui.missing_internal_modules({**record,"default_ini":True},{"state":"waiting_for_module"},modules))
        pref=self.root/"pref.json";h=d.digest(self.proxy)
        gui.remember_launch(self.game,True,None,pref,default_ini=True,loader_sha=h)
        self.assertTrue(gui.prefers_default_ini(self.game,h,pref));self.assertFalse(gui.prefers_default_ini(self.game,"0"*64,pref))
        self.cleanup(run)


    def test_early_exit_remembers_verified_missing_modules(self):
        run=self.prepare();record=d._record(run)
        paths=[record["proxy"],*[v for k,v in record["modules"].items() if k not in ("sokurank","sokurankgiuroll")]]
        write_json(run/"module-check.json",assess_modules(run,paths))
        pref=self.root/"pref.json";h=d.digest(self.proxy)
        write_json(run/"startup-probe.json",{"state":"waiting_for_module","visible_window_observed":False})
        self.assertFalse(gui.remember_missing_modules(run,pref));self.assertFalse(pref.exists())
        write_json(run/"startup-probe.json",{"state":"waiting_for_module","visible_window_observed":True})
        self.assertTrue(gui.remember_missing_modules(run,pref));self.assertTrue(gui.prefers_default_ini(self.game,h,pref))
        (run/"sokurank/loader-status.txt").write_bytes(b"giuroll=0.6.18\ninitialized=1\n")
        self.assertFalse(gui.remember_missing_modules(run,pref))
        self.cleanup(run)

if __name__=="__main__":unittest.main()
