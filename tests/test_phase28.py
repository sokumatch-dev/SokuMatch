import tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from sokurank import direct_launch as d,standalone as s
from sokurank.giuroll_live_pin import LIVE_SHA256
from sokurank.settings import NetworkSettings
from sokurank.recovery import begin_session,expected_game,recover_sessions
from test_phase16 import pe

class DirectTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.game=self.root/"game"/"th123.exe";self.game.parent.mkdir();self.game.write_bytes(b"stock")
        for n in ("th123a.dat","th123b.dat","th123c.dat"):(self.game.parent/n).write_bytes(b"game")
        self.proxy=self.root/"d3d9.dll";self.proxy.write_bytes(b"proxy")
        self.sessions=self.root/"sessions"
        p=patch.object(s,"GAME_MD5",s.digest(self.game,"md5"));p.start();self.addCleanup(p.stop)
        self.stopped=lambda:None
    def prepare(self,**options):return d.prepare_direct(self.game,self.sessions,NetworkSettings(),self.proxy,stopped=self.stopped,**options)
    def test_no_game_copy_and_cleanup(self):
        before={p.name:p.read_bytes() for p in self.game.parent.iterdir()}
        run=self.prepare();self.assertFalse((run/"th123.exe").exists());self.assertFalse((run/"th123a.dat").exists())
        self.assertTrue((self.game.parent/"d3d9.dll").exists())
        with patch.object(d,"assert_game_stopped"),patch.object(d.subprocess,"Popen") as popen:
            d.launch_direct(run,lan_test=True)
            self.assertEqual(len(popen.call_args.args[0]),1)
            self.assertTrue(Path(popen.call_args.args[0][0]).samefile(self.game))
            self.assertTrue(Path(popen.call_args.kwargs["cwd"]).samefile(self.game.parent))
            self.assertEqual(popen.call_args.kwargs["env"]["SOKURANK_SESSION_DIR"],str(run))
        d.cleanup_direct(run,stopped=self.stopped)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.game.parent.iterdir()})
    def test_never_replaces_existing_proxy(self):
        f=self.game.parent/"d3d9.dll";f.write_bytes(b"existing")
        with self.assertRaises(ValueError):self.prepare()
        self.assertEqual(f.read_bytes(),b"existing")
    def test_running_blocks_cleanup(self):
        run=self.prepare()
        def running():raise ValueError("running")
        with self.assertRaises(ValueError):d.cleanup_direct(run,stopped=running)
        self.assertTrue((self.game.parent/"d3d9.dll").exists())
    def test_changed_proxy_not_deleted(self):
        run=self.prepare();p=self.game.parent/"d3d9.dll";p.write_bytes(b"user change")
        with self.assertRaises(ValueError):d.cleanup_direct(run,stopped=self.stopped)
        self.assertEqual(p.read_bytes(),b"user change")
    def test_swrstoys_original_files_unchanged_and_giuroll_priority(self):
        root=self.game.parent;pe(root/"d3d9.dll");pe(root/"modules/Palette/Palette.dll")
        ini=root/"SWRSToys.ini";ini.write_text("[Module]\nGiuroll=modules/giuroll/giuroll.dll\nPalette=modules/Palette/Palette.dll\n")
        mod=self.root/"SokuRankModule.dll";pe(mod)
        before={p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()}
        for stock in (False,True):
            with self.subTest(stock_giuroll=stock):
                run=self.prepare(swrstoys=True,module=mod,stock_giuroll=stock)
                record=d._record(run);raw=Path(record["ini"]).read_text()
                self.assertIn("; disabled for SokuRank: Giuroll=",raw);self.assertIn("Palette=",raw);self.assertIn("SokuRankGiuroll=",raw)
                # Compare to the independent build pin, not merely any allowed hash.
                expected=s.GIUROLL_SHA256 if stock or not LIVE_SHA256 else LIVE_SHA256
                self.assertEqual(record["giuroll_sha256"],expected)
                self.assertEqual(d.digest(record["giuroll"]),expected)
                for p,b in before.items():self.assertEqual((root/p).read_bytes(),b)
                d.cleanup_direct(run,stopped=self.stopped)
                self.assertEqual(before,{p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()})
    def test_recovery_uses_original_executable(self):
        run=self.prepare();begin_session(run,"standalone",True,pid=42,game_path=self.game)
        self.assertTrue(expected_game(run).samefile(self.game))
        probe=Mock(return_value="running");recover_sessions(self.sessions,probe=probe)
        probe.assert_called_once_with(42,self.game.resolve())
    def test_recovery_of_previous_added_files(self):
        first=self.prepare();second=self.prepare()
        self.assertTrue(d._record(first)["cleaned"]);self.assertFalse(d._record(second)["cleaned"])
if __name__=="__main__":unittest.main()
