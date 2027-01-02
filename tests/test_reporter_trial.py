import runpy,sys,unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch,Mock
from sokurank import launcher_gui as g
from sokurank.windows_trial import default_manual

class ReporterTrial(unittest.TestCase):
    def test_entry_local_only(self):
        entry=Path(__file__).resolve().parents[1]/"launcher_entry.py"
        for args in ([],["--setup"],["--setup","--mod-safe"]):
            with patch.object(sys,"argv",[str(entry),*args]), patch.object(g,"main") as main:
                runpy.run_path(str(entry),run_name="__main__")
                main.assert_called_once();self.assertIn("--mod-compat-test",sys.argv)
        for args in (["--ranked-test"],["--discord-login"],["--lan-host"],["--apply-inplace","x"],["--repair-swrstoys"]):
            with patch.object(sys,"argv",[str(entry),*args]), patch.object(g,"main") as main:
                with self.assertRaises(SystemExit):runpy.run_path(str(entry),run_name="__main__")
                main.assert_not_called()
    def test_network_and_updater_blocked(self):
        l=object.__new__(g.Launcher)
        with patch.object(g,"MOD_COMPAT_TEST",True), patch.object(g.messagebox,"showinfo"):
            self.assertFalse(l.join_online());l.check_updates();l.rollback_update();l.startup_update();l.retry_interrupted();l.delete_account()
    def test_launch_refuses_without_copy_confirmation(self):
        l=object.__new__(g.Launcher)
        for key in ("update_busy","recovery_busy","finalizing"):setattr(l,key,False)
        l.process=None;l.integration_config={"server_ip":"example.invalid"};l.lan=Mock();l.lan_error=True
        with patch.object(g,"MOD_COMPAT_TEST",True),patch.object(g.messagebox,"askyesno",return_value=False),patch.object(g,"prepare_direct") as prepare:
            l.launch();prepare.assert_not_called();l.lan.set.assert_called_once_with(False);self.assertIsNone(l.integration_config);self.assertFalse(l.lan_error)
    def test_manual_fields(self):
        self.assertTrue({"oi_overlay_f8","oi_overlay_f9","oi_overlay_ip","mod_individual_toggle","mod_persist_restart","mod_restore_prompt"}<=default_manual().keys())
    def test_extended_paths_and_archive_collision(self):
        from sokurank.settings import extended_path
        from sokurank import modloader_tx as tx
        self.assertEqual(str(extended_path(r"C:\\first\\..\\second",windows=True)),r"\\?\C:\second")
        self.assertEqual(str(extended_path(r"\\server\share\file",windows=True)),r"\\?\UNC\server\share\file")
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            for i in range(4):root=root/("deep-path-"+str(i)+"x"*55)
            extended_path(root).mkdir(parents=True)
            raw=b"original external edit"
            tx.archive(root,"ModLoaderSettings.current",raw)
            suffix=tx.digest(raw)[:24]
            out=root/("ModLoaderSettings.current-"+suffix+".retained")
            self.assertGreater(len(str(out)),260)
            self.assertEqual(extended_path(out).read_bytes(),raw)
            tx.archive(root,"ModLoaderSettings.current",raw)
            with self.assertRaises(ValueError):tx.backup(root,out.name,b"different")
            self.assertEqual(extended_path(out).read_bytes(),raw)
            # Explicit use of extended path during cleanup on legacy Win32 settings.
            import shutil
            shutil.rmtree(extended_path(root.parents[3]))
    def test_named_modules_from_paths(self):
        from sokurank.compatibility import known_mod_status,path_id
        paths={"mod6":r"C:\game\Modules\OIOverlay\OIOverlay.dll","mod7":r"C:\game\Modules\ScoreTransfer.dll"}
        self.assertEqual(known_mod_status(paths,{path_id(paths["mod6"])}),{"OIOverlay":"loaded","ScoreTransfer":"not_loaded"})
    def test_native_route_diagnostic_allowlist(self):
        from sokurank.windows_trial import _menu_discovery
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);(p/"menu-acquisition-status.txt").write_text("source=stock_selected_keymap\nroute=native_menu\nnative_draw_calls=9\nnative_capture_calls=1\nprivate=x\n")
            d=_menu_discovery(p)["menu-acquisition-status"]
            self.assertEqual(d,{"source":"stock_selected_keymap","route":"native_menu","native_draw_calls":9,"native_capture_calls":1})
if __name__=="__main__":unittest.main()
