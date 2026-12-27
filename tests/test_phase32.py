import tempfile,unittest,json,shutil,sqlite3
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone
from sokurank import direct_launch as d,standalone as s
from sokurank.mod_plan import preflight
from sokurank.settings import NetworkSettings
from sokurank.compatibility import assess_modules,report,compare_tsk,menu_evidence
from sokurank.recovery import begin_session,write_json
from test_phase16 import pe

class Phase32Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.game=self.root/"game"/"th123.exe";self.game.parent.mkdir();self.game.write_bytes(b"stock")
        for n in ("th123a.dat","th123b.dat","th123c.dat"):(self.game.parent/n).write_bytes(b"game")
        self.proxy=self.game.parent/"d3d9.dll";pe(self.proxy)
        self.module=self.root/"SokuRankModule.dll";pe(self.module)
        self.ini=self.game.parent/"SWRSToys.ini"
        self.sessions=self.root/"sessions"
        p=patch.object(s,"GAME_MD5",s.digest(self.game,"md5"));p.start();self.addCleanup(p.stop)
    def prepare(self,**kw):
        return d.prepare_direct(self.game,self.sessions,NetworkSettings(),self.proxy,swrstoys=True,module=self.module,stopped=lambda:None,**kw)
    def inventory(self):
        return {p.relative_to(self.game.parent):p.read_bytes() for p in self.game.parent.rglob("*") if p.is_file()}
    def test_plan_and_isolate_preserves_files(self):
        self.ini.write_text("[Module]\nGiuroll=modules/oldgiuroll.dll\nHost=modules/InGameHostlist.dll\nPalette=modules/palette.dll\nMissing=modules/missing.dll\n")
        pe(self.game.parent/"modules/InGameHostlist.dll");pe(self.game.parent/"modules/palette.dll")
        before=self.inventory();normal=preflight(self.game)
        self.assertFalse(normal["ready"]);self.assertEqual([r["decision"] for r in normal["modules"]],["skip","block","keep","block"])
        with self.assertRaises(ValueError):self.prepare()
        self.assertEqual(before,self.inventory())
        self.assertTrue(preflight(self.game,safe=True)["ready"])
        run=self.prepare(safe_mode=True);record=d._record(run)
        self.assertEqual(set(record["modules"]),{"sokurankgiuroll","sokurank"})
        self.assertEqual(record["disabled_count"],4)
        self.assertEqual(self.ini.read_bytes(),before[Path("SWRSToys.ini")])
        d.cleanup_direct(run,stopped=lambda:None)
        self.assertEqual(before,self.inventory())
    def test_alias_detection(self):
        alias=self.game.parent/"modules"/"renamed.dll";alias.parent.mkdir();shutil.copyfile(s.VENDOR/"giuroll.dll",alias)
        self.ini.write_text("[Module]\nRename=modules/renamed.dll\n")
        self.assertEqual(preflight(self.game)["modules"][0]["reason"],"existing_giuroll_hash")
        run=self.prepare();rec=d._record(run)
        result=assess_modules(run,[rec["giuroll"],rec["proxy"],rec["rank_module"],str(alias)])
        self.assertEqual(result["other_alias_giuroll_count"],1)
        self.assertTrue(result["builtin_giuroll_loaded"])
    def test_direct_report_uses_original_game(self):
        self.ini.write_text("[Module]\n")
        run=self.prepare();begin_session(run,"swrstoys",False,pid=42,game_path=self.game)
        with patch("sokurank.compatibility.module_paths",return_value=[]) as probe:
            report(run,live_pid=42)
            probe.assert_called_once_with(42,self.game.resolve())
    def test_extra_proxy_not_silently_bypassed(self):
        self.ini.write_text("[Module]\n");pe(self.game.parent/"version.dll")
        self.assertFalse(preflight(self.game,safe=True)["ready"])
        with self.assertRaises(ValueError):self.prepare(safe_mode=True)
    def test_lost_hook_report(self):
        run=self.root/"session";(run/"sokurank").mkdir(parents=True)
        (run/"sokurank/menu-hook-status.txt").write_text("hook_lost_runtime")
        self.assertEqual(menu_evidence(run)["hook_status"],"hook_lost_runtime")
    def test_tsk_duplicate_candidates_ambiguous(self):
        run=self.root/"session";run.mkdir()
        now=datetime.now().replace(microsecond=0);ts=int((now-datetime(1601,1,1)).total_seconds()*10000000)
        db=self.root/"Default.db";conn=sqlite3.connect(db)
        conn.execute("CREATE TABLE trackrecord123(timestamp INTEGER PRIMARY KEY,p1name TEXT,p1id INTEGER,p1win INTEGER,p2name TEXT,p2id INTEGER,p2win INTEGER)")
        conn.execute("INSERT INTO trackrecord123 VALUES(?, 'A',6,2,'B',0,1)",(ts,));conn.commit();conn.close()
        before=db.read_bytes()
        write_json(run/"session-state.json",{"created_at":int(now.timestamp())-5,"ended_at":int(now.timestamp())+5})
        ev=dict(event="result_candidate",observed_at=now.astimezone(timezone.utc).isoformat(),self_profile="A",self_character="レミリア",self_rounds=2,opponent_profile="B",opponent_character="霊夢",opponent_rounds=1)
        (run/"observation.jsonl").write_text((json.dumps(ev)+"\n")*2)
        result=compare_tsk(run,db)
        self.assertEqual(result["unique_matches"],0);self.assertEqual(result["ambiguous_matches"],2)
        self.assertEqual(before,db.read_bytes())
