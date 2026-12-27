import tempfile,unittest,sqlite3,hashlib,json,shutil
from datetime import datetime,timezone
from pathlib import Path
from sokurank.display import *
from sokurank.compatibility import assess_modules,menu_evidence,compare_tsk
from sokurank.recovery import write_json
from sokurank.standalone import VENDOR
from sokurank.swrstoys import BUNDLED_REL,RANK_REL
class DisplayAndCompatTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.session=self.root/"session";self.session.mkdir();(self.session/"sokurank").mkdir()
    def test_default_and_opt_in(self):
        path=self.root/"display.json"
        self.assertEqual(load_mode(path),"original")
        save_mode(path,"borderless")
        self.assertEqual(load_mode(path),"borderless")
        self.assertEqual(launch_display_env("borderless"),{"SOKURANK_DISPLAY_MODE":"borderless"})
        with self.assertRaises(ValueError):save_mode(path,"fullscreen-forced")
        self.assertEqual(load_mode(path),"borderless")
    def test_menu_evidence(self):
        f=self.session/"sokurank/menu-check.txt"
        self.assertFalse(menu_evidence(self.session)["render_evidence"])
        f.write_text("schema=1\nframes=30\nfailures=0\nactions=3\nreturns=1\n")
        result=menu_evidence(self.session)
        self.assertTrue(result["render_evidence"]);self.assertTrue(result["input_evidence"]);self.assertTrue(result["return_evidence"])
        (self.session/"sokurank/menu-hook-status.txt").write_text("process_slot=2\nrender_slot=3\nexclusive_ready=1\n")
        (self.session/"sokurank/menu-input-status.txt").write_text("schema=1\nowner=rank\nblocked_native_updates=42\nreleased_frames=1\n")
        (self.session/"sokurank/menu-capture-status.txt").write_text("saved\n")
        result=menu_evidence(self.session)
        self.assertEqual(result["hook_status"],"exclusive_ready")
        self.assertEqual(result["ownership"]["blocked_native_updates"],42)
        self.assertEqual(result["capture_status"],"saved")
        f.write_text("schema=1\nframes=oops\n")
        self.assertFalse(menu_evidence(self.session)["render_evidence"])
    def test_swrstoys_fixture_modules(self):
        gr=self.session/BUNDLED_REL;gr.parent.mkdir(parents=True)
        shutil.copy2(VENDOR/"giuroll.dll",gr)
        (self.session/"sokurank/swrstoys-session.json").write_text("{}")
        (self.session/"SWRSToys.ini").write_text("[Module]\nSokuRankGiuroll=modules/SokuRankGiuroll/giuroll.dll\nPalette=modules/palette.dll\nSokuRank=modules/SokuRank/SokuRankModule.dll\n")
        paths=[str(gr),str(self.session/"d3d9.dll"),str(self.session/RANK_REL),str(self.session/"modules/palette.dll"),str(self.root/"oldgiuroll.dll")]
        r=assess_modules(self.session,paths)
        self.assertTrue(r["builtin_giuroll_loaded"]);self.assertEqual(r["other_named_giuroll_count"],1)
        self.assertTrue(all(m["loaded"] for m in r["configured_modules"]))
        gr.write_bytes(b"tampered")
        self.assertFalse(assess_modules(self.session,paths)["builtin_giuroll_loaded"])
    def test_tsk_comparison_readonly(self):
        db=self.root/"Default.db";conn=sqlite3.connect(db)
        conn.execute("CREATE TABLE trackrecord123(timestamp INTEGER PRIMARY KEY,p1name TEXT,p1id INTEGER,p1win INTEGER,p2name TEXT,p2id INTEGER,p2win INTEGER)")
        now=datetime.now().replace(microsecond=0);ts=int((now-datetime(1601,1,1)).total_seconds()*10000000)
        conn.execute("INSERT INTO trackrecord123 VALUES(?,CAST(? AS TEXT),6,2,CAST(? AS TEXT),0,1)",(ts,"レミ".encode("cp932"),"霊夢".encode("cp932")))
        conn.commit();conn.close()
        before=db.read_bytes()
        write_json(self.session/"session-state.json",{"created_at":int(now.timestamp())-5,"ended_at":int(now.timestamp())+5})
        ev=dict(event="result_candidate",observed_at=now.astimezone(timezone.utc).isoformat(),self_profile="レミ",self_character="レミリア",self_rounds=2,opponent_profile="霊夢",opponent_character="霊夢",opponent_rounds=1)
        (self.session/"observation.jsonl").write_text(json.dumps(ev)+"\n"+json.dumps({**ev,"event":"duplicate_ko_suspected"})+"\n")
        out=compare_tsk(self.session,db)
        self.assertEqual(out["unique_matches"],1);self.assertEqual(out["sokurank_duplicate_suspicions"],1);self.assertEqual(out["unused_tsk_rows"],0)
        self.assertFalse(out["ranked"]);self.assertEqual(before,db.read_bytes())
        conn=sqlite3.connect(db);conn.execute("INSERT INTO trackrecord123 SELECT timestamp+10000000,p1name,p1id,p1win,p2name,p2id,p2win FROM trackrecord123");conn.commit();conn.close()
        self.assertEqual(compare_tsk(self.session,db)["ambiguous_matches"],1)
