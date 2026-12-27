import tempfile,unittest
from pathlib import Path
from sokurank.settings import (NetworkSettings,load_settings,save_settings,
    read_game_pending,apply_game_pending)

VALID=b"schema=1\ndelay=4\nrollback=8\ntarget=3\nauto=0\nstats=1\n"
class GamePendingTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name);self.pending=self.root/"pending-network.txt"
        self.config=self.root/"network.json"
        save_settings(self.config,NetworkSettings())
    def test_read(self):
        self.pending.write_bytes(VALID)
        self.assertEqual(read_game_pending(self.pending),NetworkSettings(4,8,False,3,True))
    def test_apply(self):
        self.pending.write_bytes(VALID)
        s=apply_game_pending(self.pending,self.config)
        self.assertEqual(s,load_settings(self.config))
        self.assertFalse(self.pending.exists())
        self.assertEqual((self.root/"applied-network.txt").read_bytes(),VALID)
        self.assertIsNone(apply_game_pending(self.pending,self.config))
    def test_invalid_preserves_original(self):
        for bad in (VALID.replace(b"schema=1",b"schema=2"),VALID+b"delay=2\n",VALID.replace(b"rollback=8",b"rollback=16"),VALID.replace(b"stats=1",b"stats=2"),b"x"*1025,VALID+b"command=run\n"):
            self.pending.write_bytes(bad)
            with self.assertRaises(ValueError):apply_game_pending(self.pending,self.config)
            self.assertEqual(load_settings(self.config),NetworkSettings())
            self.assertTrue(self.pending.exists())
    def test_restart_export(self):
        from sokurank.standalone import VENDOR
        from sokurank.settings import render_ini
        self.pending.write_bytes(VALID)
        s=apply_game_pending(self.pending,self.config)
        ini=render_ini((VENDOR/"giuroll-default.ini").read_bytes(),load_settings(self.config))
        self.assertIn(b"default_delay=4",ini);self.assertIn(b"max_rollback_preference=8",ini)
        self.assertIn(b"enable_auto_delay=no",ini)
