import json,struct,unittest
from unittest.mock import patch,Mock
from pathlib import Path
import test_phase16
from sokurank import standalone as s
from sokurank import launcher_gui as gui
from sokurank.swrstoys import launch_env,winmm_candidate
from sokurank.settings import NetworkSettings

class Phase23ProxyTests(unittest.TestCase):
    def setUp(self):
        self.fx=test_phase16.SWRSToysTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.p=self.fx.src/"winmm.dll"
        data=bytearray(64+4+20+2)
        data[:2]=b"MZ";struct.pack_into("<I",data,60,64)
        data[64:68]=b"PE\0\0";struct.pack_into("<H",data,68,0x14c)
        struct.pack_into("<H",data,86,0x2000);struct.pack_into("<H",data,88,0x10b)
        self.p.write_bytes(data)
        self.hash=s.digest(self.p)
    def stage(self,trusted=None):
        return s.prepare_session(self.fx.game,self.fx.dest,NetworkSettings(),None,swrstoys=True,module=self.fx.module,trusted_winmm=trusted)
    def test_refuses_without_approval_and_wrong_hash(self):
        for h in (None,"0"*64):
            with self.assertRaises(ValueError):self.stage(h)
            self.assertFalse(self.fx.dest.exists())
    def test_copy_and_manifest_with_ini(self):
        cfg=self.fx.src/"winmm.ini";cfg.write_text("[fixture]\nkey=value")
        dest=self.stage(self.hash)
        self.assertEqual(s.digest(dest/"winmm.dll"),self.hash)
        self.assertEqual((dest/"winmm.ini").read_bytes(),cfg.read_bytes())
        self.assertEqual(s.digest(self.p),self.hash)
        launch_env(dest,s.GIUROLL_SHA256)
        (dest/"winmm.dll").write_bytes(b"changed")
        with self.assertRaises(ValueError):launch_env(dest,s.GIUROLL_SHA256)
    def test_unapproved_proxy_not_silently_loaded(self):
        dest=self.stage(self.hash)
        (dest/"version.dll").write_bytes(b"unexpected")
        with self.assertRaises(ValueError):launch_env(dest,s.GIUROLL_SHA256)
    def test_invalid_pe_rejected(self):
        self.p.write_bytes(b"MZ")
        with self.assertRaises(ValueError):winmm_candidate(self.fx.src)
    def test_mode_preference_exact_path(self):
        p=self.fx.root/"launch.json"
        gui.remember_launch(self.fx.game,True,self.hash,p)
        self.assertEqual(gui.launch_preference(self.fx.game,p)["winmm_sha256"],self.hash)
        self.assertIsNone(gui.launch_preference(self.fx.root/"other.exe",p))
        gui.remember_launch(self.fx.game,False,None,p)
        self.assertFalse(gui.launch_preference(self.fx.game,p)["swrstoys"])
    def test_direct_start_without_path_closes(self):
        l=Mock();l.lan_error=False;l.game.get.return_value=""
        gui.Launcher.direct_start(l)
        l.choose.assert_called_once()
        l.root.destroy.assert_called_once()
        l.launch.assert_not_called()
    def test_direct_start_reuses_approved_path(self):
        l=Mock();l.lan_error=False;l.game.get.return_value=str(self.fx.game)
        with patch.object(gui,"launch_preference",return_value={"swrstoys":True}),patch.object(gui.messagebox,"askyesnocancel") as ask:
            gui.Launcher.direct_start(l)
        l.launch.assert_called_once()
        ask.assert_not_called()
        l.root.destroy.assert_not_called()
    def test_standalone_copies_profiles_not_dlls(self):
        folder=self.fx.src/"profile";folder.mkdir()
        (folder/"profile1p.pf").write_bytes(b"bindings")
        (folder/"other.dll").write_bytes(b"not allowed")
        dest=s.prepare_session(self.fx.game,self.fx.dest,NetworkSettings(),self.fx.src/"d3d9.dll")
        self.assertEqual((dest/"profile/profile1p.pf").read_bytes(),b"bindings")
        self.assertFalse((dest/"profile/other.dll").exists())
        self.assertFalse((dest/"winmm.dll").exists())
