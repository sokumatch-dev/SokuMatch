import configparser
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from sokurank.dashboard import render_snapshot
from sokurank.integration_bridge import Bridge, AUTO_SEARCH_GRACE

class DashboardTests(unittest.TestCase):
    def test_filters_and_finality(self):
        me=dict(name="Alice",rating=1516,wins=1,losses=0)
        row=dict(mode="ranked",state="complete",reason=None,opponent="Bob\nsecret",result="win",score_own=2,score_peer=1,character="霊夢",delta=16,created=0)
        d=dict(trial_only=True,me=me,ranking=[me],history=[row,dict(row,mode="free",state="disputed",reason="desync_reported"),dict(row,mode="free",state="complete",delta=0)],characters=[dict(name="霊夢",ranked_wins=1,ranked_losses=0,free_wins=0,free_losses=0)])
        with tempfile.TemporaryDirectory() as tmp:
            render_snapshot(tmp,d,now=100)
            c=configparser.ConfigParser(interpolation=None)
            c.read(Path(tmp)/"dashboard-status.ini",encoding="utf-16")
            s=c["Dashboard"]
            self.assertEqual(s["hist_count"],"3")
            self.assertEqual(s["hist_rank_count"],"1")
            self.assertEqual(s["hist_free_count"],"2")
            self.assertIn("R+16",s["hist_rank0_detail"])
            self.assertIn("01/01 09:00",s["hist_rank0"])
            self.assertIn("同期ズレ",s["hist_free0"])
            self.assertNotIn("2-1",s["hist_free0"])
            self.assertNotIn("霊夢",s["hist_free0_detail"])
            self.assertIn("未対戦",s["char_free0_detail"])
            self.assertEqual(s["updated_at"],"100")
            for locale,win,desync,char in (("en","Win","Desync","Reimu"),("zh-CN","胜利","同步异常","灵梦")):
                loc=configparser.ConfigParser(interpolation=None)
                loc.read(Path(tmp)/f"dashboard-status.{locale}.ini",encoding="utf-16")
                view=loc["Dashboard"]
                self.assertIn(win,view["hist_rank0"])
                self.assertIn(desync,view["hist_free0"])
                self.assertIn(char,view["hist_rank0_detail"])
                self.assertIn("Bob secret",view["hist_rank0"])
                self.assertNotIn("2-1",view["hist_free0"])
                self.assertEqual(view["updated_at"],"100")
    def test_optional_fetch_failure_and_throttle(self):
        b=Bridge.__new__(Bridge)
        b.folder=Path(".");b.lan=True;b.last_dashboard=0;b.dashboard_status="unavailable";b.token="x";b.lobby=Mock()
        b.lobby.dashboard.side_effect=OSError("connection")
        b.state="complete"
        with patch("sokurank.integration_bridge.time.monotonic",return_value=100):
            self.assertFalse(b.refresh_dashboard(force=True))
            self.assertFalse(b.refresh_dashboard(force=True))
        b.lobby.dashboard.assert_called_once()
        self.assertEqual(b.state,"complete")
        self.assertEqual(b.dashboard_status,"failed")
        self.assertEqual(AUTO_SEARCH_GRACE,8)
