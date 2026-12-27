import unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch,Mock
from sokurank import discord_account as a, public_release as r
from sokurank.launcher_gui import Launcher
class Compatibility(unittest.TestCase):
    def test_supported_versions(self):
        for v in ("S07","S08","S09","S10","S11","S12"):
            self.assertTrue(a.account_valid({"server":v,"valid":True}))
            self.assertFalse(a.account_valid({"server":v,"valid":False}))
    def test_unknown_or_malformed(self):
        for obj in ({"server":"S13","valid":True},{"server":"S06","valid":True},{"valid":True},{"server":[],"valid":True},{"server":"S09","valid":"false"}):
            with self.assertRaises(a.AccountError) as ctx:a.account_valid(obj)
            self.assertNotIn("S08に更新",str(ctx.exception))
    def test_existing_discord_no_reauth_or_secret_write(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"account";path.write_bytes(b"existing encrypted data")
            cfg={"certificate":"test","username":"test-user","secret":"test-secret"}
            with patch.object(a,"device",return_value=path),patch.object(a,"current",return_value=cfg),patch.object(a,"api",return_value={"server":"S09","valid":True}),patch.object(a,"remember",return_value={"name":"existing"}) as remember,patch.object(a,"prompt") as prompt:
                self.assertEqual(a.connect(Path(d)/"ref",None),{"name":"existing"})
                remember.assert_called_once();prompt.assert_not_called()
                self.assertEqual(path.read_bytes(),b"existing encrypted data")
    def run_startup(self,*,target=None,error=None,spawn_error=None):
        l=Launcher.__new__(Launcher);l.root=Mock();l.root.after.side_effect=lambda delay,fn:fn()
        l.direct_start=Mock();l.startup_update_failed=Mock()
        class Immediate:
            def __init__(self,target,daemon):self.target=target
            def start(self):self.target()
        with patch("sokurank.launcher_gui.assert_game_stopped") as stopped,patch("sokurank.launcher_gui.recover_direct") as recover,patch("sokurank.launcher_gui.tk.Toplevel",return_value=Mock()),patch("sokurank.launcher_gui.ttk.Label"),patch("sokurank.launcher_gui.threading.Thread",Immediate),patch.object(r,"startup",return_value=target,side_effect=error),patch("sokurank.inplace_update.start",side_effect=spawn_error) as spawn:
            l.startup_update()
            stopped.assert_called_once();recover.assert_called_once()
            if error or spawn_error:
                l.startup_update_failed.assert_called_once();l.direct_start.assert_not_called()
            elif target:
                spawn.assert_called_once();l.root.destroy.assert_called_once();l.direct_start.assert_not_called()
            else:l.direct_start.assert_called_once()
    def test_success(self):self.run_startup()
    def test_newer_exe(self):self.run_startup(target=Path("new"))
    def test_failed_fetch(self):self.run_startup(error=OSError("test"))
    def test_failed_spawn(self):self.run_startup(target=Path("new"),spawn_error=OSError("test"))
