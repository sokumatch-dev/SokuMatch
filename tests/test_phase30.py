import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from types import SimpleNamespace
from sokurank import maintenance as m
from sokurank.integration_bridge import Bridge
from sokurank.match_demo import DemoSession
from sokurank.matchmaking import MatchError
from sokurank.launcher_gui import Launcher
from sokurank.display import windowresizer_registered,WINDOWRESIZER_SHA256
from sokurank.recovery import write_json

class MaintenanceTests(unittest.TestCase):
    def test_online_gate_and_release(self):
        with tempfile.TemporaryDirectory() as d:
            b=Bridge.__new__(Bridge);b.folder=Path(d);b.state="waiting";b.mid=None;b.used=False;b.auto_search=False;b.details=None;b.process=None;b.write_status=Mock()
            with self.assertRaises(MatchError):b.command("maintenance_restart","-")
            b.state="idle";b.command("maintenance_restart","-")
            self.assertEqual(b.state,"maintenance");self.assertEqual(m.read_grant(d),"maintenance_restart")
            with self.assertRaises(MatchError):b.command("start_ranked","-")
            m.release(d);b.tick();self.assertEqual(b.state,"idle")
    def test_terminal_guard(self):
        b=SimpleNamespace(state="complete",mid="match",used=True,auto_search=False,details={"state":"complete","rematch":"available"})
        self.assertTrue(m.online_idle(b))
        b.details["rematch"]="restart";self.assertFalse(m.online_idle(b))
        b.details["rematch"]="available";b.auto_search=True;self.assertFalse(m.online_idle(b))
    def test_demo_gate(self):
        with tempfile.TemporaryDirectory() as d:
            demo=DemoSession(d)
            try:
                demo.command("start_free")
                with self.assertRaises(MatchError):demo.command("maintenance_invite")
                demo.command("decline");demo.command("maintenance_invite")
                self.assertEqual(m.read_grant(d),"maintenance_invite")
                with self.assertRaises(MatchError):demo.command("start_ranked")
                m.release(d);demo.tick();self.assertEqual(demo.state,"cancelled")
            finally:demo.close()
    def test_restart_only_after_confirmed_normal_exit(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);m.approve(root)
            self.assertFalse(m.can_commit(root,0,False,False,False))
            (root/"maintenance-posted.txt").write_bytes(b"SRMAINT1\n")
            self.assertTrue(m.can_commit(root,0,False,False,False))
            for args in ((1,False,False,False),(0,True,False,False),(0,False,True,False),(0,False,False,True)):
                self.assertFalse(m.can_commit(root,*args))
    def test_logout_commit_only_after_close(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"sokurank").mkdir();ref=root/"reference.json";ref.write_text("test")
            l=Launcher.__new__(Launcher);l.maintenance_action="maintenance_logout";l.maintenance_ref=None;l.forced_stop=False;l.lan=Mock();l.integration_config={"secret":"not logged"}
            device=root/"device";device.write_text("fixture")
            with patch("sokurank.launcher_gui.LAN_REFERENCE",ref),patch("sokurank.discord_account.device",return_value=device):
                self.assertFalse(l._commit_maintenance(root,0,False,False));self.assertTrue(ref.is_file());self.assertTrue(device.is_file())
                l.maintenance_action="maintenance_logout"
                (root/"sokurank"/"maintenance-posted.txt").write_bytes(b"SRMAINT1\n")
                self.assertTrue(l._commit_maintenance(root,0,False,False));self.assertFalse(ref.exists());self.assertFalse(device.exists());l.lan.set.assert_called_with(False)
    def test_renamed_windowresizer(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);write_json(root/"direct-launch.json",{"modules":{"alias":"module.dll"},"load_hashes":{"module.dll":WINDOWRESIZER_SHA256}})
            self.assertTrue(windowresizer_registered(root))
    def test_closed_enum_only(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(MatchError):m.grant(d,"launch arbitrary")
            self.assertFalse((Path(d)/"maintenance-grant.txt").exists())
