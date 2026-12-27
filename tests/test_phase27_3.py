import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from sokurank import standalone as s
from sokurank.settings import NetworkSettings
from sokurank.recovery import begin_session,finish_session,read_json,write_json
from sokurank.swrstoys import launch_env,RANK_REL
from test_phase16 import pe

class PersistentRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.src=self.root/"stock";self.src.mkdir()
        self.game=self.src/"th123.exe";self.game.write_bytes(b"stock")
        for n in ("th123a.dat","th123b.dat","th123c.dat"):(self.src/n).write_bytes(b"data")
        self.proxy=self.root/"d3d9.dll";self.proxy.write_bytes(b"proxy")
        self.sessions=self.root/"sessions"
        p=patch.object(s,"GAME_MD5",s.digest(self.game,"md5"));p.start();self.addCleanup(p.stop)
    def run_runtime(self,settings=NetworkSettings(),**options):return s.prepare_runtime(self.game,self.sessions,settings,self.proxy,**options)
    def finish(self,r):begin_session(r,"standalone",True);finish_session(r,0)
    def test_reuses_exe_and_preserves_profiles_and_replays(self):
        r=self.run_runtime();before=(r/"th123.exe").stat()
        for n in ("profile","replay"):
            (r/n).mkdir();(r/n/"user.dat").write_bytes(b"changed")
        (r/"config123.ini").write_bytes(b"local config")
        (r/"sokurank"/"integration-request.txt").write_bytes(b"obsolete")
        (r/"sokurank"/"evidence").mkdir();(r/"sokurank"/"evidence"/"bound-start.json").write_text("{}")
        (r/"observation.jsonl").write_text("log")
        self.finish(r)
        self.assertEqual(r,self.run_runtime(NetworkSettings(4,8,False,3,True)))
        after=(r/"th123.exe").stat();self.assertEqual((before.st_ino,before.st_mtime_ns),(after.st_ino,after.st_mtime_ns))
        self.assertEqual((r/"profile/user.dat").read_bytes(),b"changed")
        self.assertEqual((r/"replay/user.dat").read_bytes(),b"changed")
        self.assertEqual((r/"config123.ini").read_bytes(),b"local config")
        self.assertFalse((r/"sokurank/integration-request.txt").exists())
        self.assertFalse((r/"sokurank/evidence").exists())
        self.assertIn("default_delay=4",(r/"sokurank/giuroll.ini").read_text())
        old=list(self.sessions.glob("history-*"));self.assertEqual(len(old),1)
        self.assertFalse((old[0]/"th123.exe").exists());self.assertFalse((old[0]/"th123a.dat").exists())
        self.assertEqual((old[0]/"observation.jsonl").read_text(),"log")
        self.assertTrue((old[0]/"sokurank/evidence/bound-start.json").exists())
    def test_no_duplicate_archive_on_retry(self):
        r=self.run_runtime();self.finish(r);self.run_runtime();self.run_runtime()
        self.assertEqual(len(list(self.sessions.glob("history-*"))),1)
    def test_archive_interrupted_resumes(self):
        r=self.run_runtime();self.finish(r);state=read_json(r/"session-state.json")
        state["archive_id"]="a"*32;write_json(r/"session-state.json",state)
        archive=self.sessions/("history-"+"a"*32);(archive/"sokurank").mkdir(parents=True)
        (archive/"sokurank/old.txt").write_text("already moved")
        (r/"sokurank/other.txt").write_text("remaining")
        self.run_runtime()
        self.assertTrue((archive/"sokurank/old.txt").exists())
        self.assertTrue((archive/"sokurank/other.txt").exists())
    def test_swrstoys_reuse_and_update_owned_module(self):
        pe(self.src/"d3d9.dll");pe(self.src/"modules/Palette/Palette.dll")
        (self.src/"SWRSToys.ini").write_text("[Module]\nPalette=modules/Palette/Palette.dll\n")
        module=self.root/"SokuRankModule.dll";pe(module)
        r=self.run_runtime(swrstoys=True,module=module)
        custom=r/"modules/Palette/settings.ini";custom.write_text("local mod config")
        self.finish(r)
        module.write_bytes(module.read_bytes()+b"new")
        self.run_runtime(NetworkSettings(4,8,False,3,True),swrstoys=True,module=module)
        self.assertEqual(custom.read_text(),"local mod config");self.assertEqual((r/RANK_REL).read_bytes(),module.read_bytes())
        self.assertEqual(launch_env(r,s.GIUROLL_SHA256)["SOKURANK_SWRSTOYS"],"1")
    def test_mode_change_refused(self):
        r=self.run_runtime();self.finish(r)
        with self.assertRaises(ValueError):self.run_runtime(swrstoys=True)
        self.assertTrue((r/"th123.exe").exists())
    def test_reuse_never_copies_again(self):
        r=self.run_runtime();self.finish(r)
        with patch.object(s,"prepare_session",side_effect=AssertionError("copied again")):
            self.assertEqual(self.run_runtime(),r)
if __name__=="__main__":unittest.main()
