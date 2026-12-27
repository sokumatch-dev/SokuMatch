import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from sokurank.mod_plan import auto_launch_mode
from sokurank import launcher_gui as gui
from test_phase16 import pe

class AutoLaunchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.game=self.root/"th123.exe";self.game.write_bytes(b"fixture")
        self.ini=self.root/"SWRSToys.ini";self.proxy=self.root/"d3d9.dll"
    def test_stock(self):
        self.assertEqual(auto_launch_mode(self.game),"standalone")
    def test_swrstoys(self):
        pe(self.proxy);self.ini.write_text("[Module]\nGiuroll=modules/giuroll.dll\n")
        before=self.ini.read_bytes(),self.proxy.read_bytes()
        self.assertEqual(auto_launch_mode(self.game),"swrstoys")
        self.assertEqual(before,(self.ini.read_bytes(),self.proxy.read_bytes()))
    def test_unknown_proxy(self):
        pe(self.proxy)
        with self.assertRaisesRegex(ValueError,"方式を判定"):auto_launch_mode(self.game)
    def test_invalid_ini_or_proxy(self):
        self.ini.write_text("[Module]\n");self.proxy.write_bytes(b"invalid")
        with self.assertRaises(ValueError):auto_launch_mode(self.game)
        pe(self.proxy);self.ini.write_text("[Invalid]\n")
        with self.assertRaises(ValueError):auto_launch_mode(self.game)
    def test_incomplete_install(self):
        self.ini.write_text("[Module]\n")
        with self.assertRaisesRegex(ValueError,"ありません"):auto_launch_mode(self.game)
    def test_unverified_extra_proxy(self):
        pe(self.proxy);self.ini.write_text("[Module]\n");pe(self.root/"version.dll")
        with self.assertRaisesRegex(ValueError,"追加プロキシ"):auto_launch_mode(self.game)
    def test_reselect_ignores_stale_preference(self):
        l=Mock();l.game.get.return_value=str(self.game);l.swt.get.return_value=True
        pe(self.proxy);self.ini.write_text("[Module]\n")
        self.assertEqual(gui.Launcher.select_launch_mode(l),"swrstoys")
        l.swt.set.assert_called_with(True)
        self.ini.unlink();self.proxy.unlink()
        self.assertEqual(gui.Launcher.select_launch_mode(l),"standalone")
        l.swt.set.assert_called_with(False)
