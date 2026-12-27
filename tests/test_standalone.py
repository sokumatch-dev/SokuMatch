import unittest, tempfile, json, configparser
from pathlib import Path
from unittest.mock import patch
from sokurank.settings import NetworkSettings
from sokurank import standalone as s
from sokurank import launcher_gui as gui

class StandaloneTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.origin=self.base/"original";self.origin.mkdir()
        self.game=self.origin/"th123.exe";self.game.write_bytes(b"stock mock")
        for name in ("th123a.dat","th123b.dat","th123c.dat"):
            (self.origin/name).write_bytes(b"mock data")
        (self.origin/"d3d9.dll").write_bytes(b"original untouched")
        (self.origin/"SWRSToys.ini").write_bytes(b"original untouched")
        self.proxy=self.base/"d3d9.dll";self.proxy.write_bytes(b"mock proxy")
        self.dest=self.base/"new"
        self.check=patch.object(s,"GAME_MD5",s.digest(self.game,"md5"))
        self.check.start();self.addCleanup(self.check.stop)
    def test_stages_only_allowed_and_no_original_change(self):
        before={p.name:p.read_bytes() for p in self.origin.iterdir()}
        result=s.prepare_session(self.game,self.dest,NetworkSettings(4,8,False,3,True),self.proxy)
        self.assertEqual(result,self.dest)
        self.assertEqual((result/"d3d9.dll").read_bytes(),b"mock proxy")
        self.assertFalse((result/"SWRSToys.ini").exists())
        self.assertEqual(s.digest(result/"sokurank"/"giuroll.dll"),s.GIUROLL_SHA256)
        ini=configparser.ConfigParser(interpolation=None)
        ini.read(result/"sokurank"/"giuroll.ini",encoding="utf-8")
        self.assertEqual(ini["Netplay"]["default_delay"],"4")
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.origin.iterdir()})
    def test_existing_destination_refused(self):
        self.dest.mkdir();(self.dest/"keep.txt").write_text("keep")
        with self.assertRaises(FileExistsError):s.prepare_session(self.game,self.dest,NetworkSettings(),self.proxy)
        self.assertEqual((self.dest/"keep.txt").read_text(),"keep")
    def test_missing_archive_refused(self):
        (self.origin/"th123c.dat").unlink()
        with self.assertRaises(ValueError):s.prepare_session(self.game,self.dest,NetworkSettings(),self.proxy)
        self.assertFalse(self.dest.exists())
    def test_saved_path_reused_and_missing_recovers(self):
        with patch.object(gui,"GAME_PATH",self.base/"settings"/"game.json"),patch.object(gui,"discover_game",return_value=None):
            self.assertEqual(gui.remember_game(self.game),self.game)
            self.assertEqual(gui.saved_game(),self.game)
            self.game.unlink()
            self.assertIsNone(gui.saved_game())
