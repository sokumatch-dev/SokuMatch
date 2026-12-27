"""Regression tests for direct-launch lifecycle (no game or network)."""
import configparser
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from sokurank import launcher_gui as gui, recovery as rec
from sokurank.match_demo import run_bridge
from sokurank.shutdown import ExitDrain
from sokurank.settings import load_settings

Launcher = gui.Launcher
PENDING = b"schema=1\ndelay=4\nrollback=7\ntarget=2\nauto=1\nstats=0\n"


class FakeRoot:
    """Run actual scheduled callbacks with a real clock, no display needed."""
    def __init__(self):
        self.callbacks=[]
        self.destroyed=False
    def after(self,delay,callback):
        self.callbacks.append((time.monotonic()+delay/1000,callback))
    def destroy(self):self.destroyed=True
    def withdraw(self):pass
    def mainloop(self):
        deadline=time.monotonic()+9
        while not self.destroyed:
            if time.monotonic()>=deadline:raise AssertionError("supervisor did not exit")
            if not self.callbacks:raise AssertionError("lost polling callback")
            due,callback=self.callbacks.pop(0)
            time.sleep(max(0,due-time.monotonic()))
            callback()


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name);self.dest=self.base/"session";self.folder=self.dest/"sokurank"
        self.folder.mkdir(parents=True)
        (self.folder/"loader-status.txt").write_bytes(rec.READY)
        rec.begin_session(self.dest,"standalone",False,pid=123)
        self.settings=self.base/"network.json"
        self.addCleanup(patch.stopall)
        patch.object(gui,"SETTINGS",self.settings).start()
        self.l=Launcher.__new__(Launcher)
        self.l.root=Mock()
        self.l.direct=True;self.l.session=self.dest;self.l.process=Mock()
        self.l.process.poll.return_value=None
        self.l.process.pid=123
        self.l.monitor=self.l.bridge_thread=None
        self.l.exit_drain=ExitDrain(5)
        self.l.stop_workers=threading.Event()
        self.l.finalizing=False;self.l.hard_exit_requested=False
        self.l.restart_mid=None;self.l.forced_stop=False
        self.l.started_at=time.monotonic()
        self.l.windowresizer_active=False;self.l.hung_since=None
        self.l.startup_probe_done=True;self.l.display_mode=Mock()
        self.l.display_mode.get.return_value="original"
        self.l.controls=[]
        for name in ("display_status","status","force_button","recovery_frame","transport_status","start",
                     "host_ready_button","rematch_button","cancel_rematch_button","next_button","auto_button",
                     "restart_retry_button","desync_button","retry_button","delay","rollback","target","auto","stats"):
            setattr(self.l,name,Mock())

    def assert_closed(self,kind="normal_exit"):
        self.assertIsNone(self.l.process)
        self.assertTrue(self.l.stop_workers.is_set())
        self.l.root.destroy.assert_called_once()
        data=rec.read_json(self.dest/"session-state.json")
        self.assertEqual(data["phase"],"ended")
        self.assertEqual(data["exit"]["kind"],kind)

    def test_actual_running_poll_does_not_raise_or_stop(self):
        # The former inner 'import time' made the very first monotonic()
        # reference raise UnboundLocalError. This executes the actual method.
        with patch.object(rec,"hung_window",return_value=False):
            self.l.poll()
        self.l.root.after.assert_called_once_with(500,self.l.poll)
        self.l.root.destroy.assert_not_called()
        self.assertFalse((self.folder/"launcher-running_poll.json").exists())
        self.assertFalse(self.l.stop_workers.is_set())
        self.l.process.poll.return_value=0
        self.l.poll()
        self.assert_closed()

    def test_diagnostic_exception_does_not_break_polling(self):
        with patch.object(self.l,"_poll_running",side_effect=RuntimeError("private")):
            self.l.poll()
        self.l.root.after.assert_called_once_with(500,self.l.poll)
        self.assertEqual(rec.read_json(self.folder/"launcher-running_poll.json")["error_type"],"RuntimeError")
        self.assertNotIn("private",(self.folder/"launcher-running_poll.json").read_text())
        self.l.process.poll.return_value=0
        self.l.poll()
        self.assert_closed()

    def test_normal_exit_saves_pending_and_destroys(self):
        (self.folder/"pending-network.txt").write_bytes(PENDING)
        self.l.process.poll.return_value=0
        self.l.poll()
        self.assert_closed()
        self.assertEqual(load_settings(self.settings).default_delay,4)
        self.assertFalse((self.folder/"pending-network.txt").exists())
        self.assertEqual((self.folder/"applied-network.txt").read_bytes(),PENDING)

    def test_abnormal_exit_is_logged_without_modal(self):
        self.l.process.poll.return_value=0xC0000005
        with patch.object(gui.messagebox,"showwarning") as dialog:
            self.l.poll()
        dialog.assert_not_called()
        self.assert_closed("access_violation")

    def test_failed_settings_does_not_prevent_exit(self):
        (self.folder/"pending-network.txt").write_bytes(b"invalid")
        self.l.process.poll.return_value=0
        self.l.poll()
        self.assert_closed()
        self.assertTrue((self.folder/"pending-network.txt").is_file())
        self.assertTrue((self.folder/"launcher-save_pending.json").is_file())

    def test_failed_session_write_does_not_prevent_settings_or_exit(self):
        (self.folder/"pending-network.txt").write_bytes(PENDING)
        self.l.process.poll.return_value=0
        with patch.object(rec,"finish_session",side_effect=OSError):
            self.l.poll()
        self.l.root.destroy.assert_called_once()
        self.assertIsNone(self.l.process)
        self.assertEqual(load_settings(self.settings).default_delay,4)
        self.assertTrue((self.folder/"launcher-finish_session.json").is_file())

    def test_drain_waits_then_exits_even_with_stuck_worker(self):
        self.l.process.poll.return_value=0
        self.l.monitor=Mock()
        self.l.monitor.is_alive.return_value=True
        with patch.object(gui.time,"monotonic",side_effect=[20,24.9,25]):
            self.l.poll()
            self.l.root.destroy.assert_not_called()
            self.l.poll()
            self.l.root.destroy.assert_not_called()
            self.l.poll()
        self.assert_closed()
        self.assertTrue(self.l.hard_exit_requested)
        self.assertTrue((self.folder/"launcher-worker_timeout.json").is_file())

    def test_drain_finishes_early(self):
        self.l.process.poll.return_value=0
        self.l.bridge_thread=Mock()
        self.l.bridge_thread.is_alive.side_effect=[True,False]
        self.l.poll()
        self.l.root.destroy.assert_not_called()
        self.l.poll()
        self.assert_closed()
        self.assertFalse(self.l.hard_exit_requested)

    def test_setup_stays_open_after_normal_exit(self):
        self.l.direct=False
        self.l.process.poll.return_value=0
        self.l.poll()
        self.assertIsNone(self.l.process)
        self.l.root.destroy.assert_not_called()
        self.assertEqual(rec.read_json(self.dest/"session-state.json")["phase"],"ended")

    def test_only_explicit_valid_restart_keeps_direct_launched_supervisor(self):
        mid="a"*32
        self.l.restart_mid=mid
        (self.folder/"integration-status.ini").write_text(
            f"[Integration]\nmatch_id={mid}\nstate=restart_required\nrematch=restart\n",encoding="utf-16")
        self.l.process.poll.return_value=0
        self.l.poll()
        self.l.root.destroy.assert_not_called()
        self.l.root.after.assert_called_once_with(100,self.l.restart_after_exit)
        self.assertIsNone(self.l.process)
        with patch.object(self.l,"launch"):
            self.l.restart_after_exit()
        self.l.root.destroy.assert_called_once()

    def test_settings_recovery_failure_never_restarts(self):
        self.l.direct=False
        mid="a"*32
        self.l.restart_mid=mid
        (self.folder/"integration-status.ini").write_text(
            f"[Integration]\nmatch_id={mid}\nstate=restart_required\nrematch=restart\n",encoding="utf-16")
        self.l.process.poll.return_value=0
        with patch.object(gui,"cleanup_direct",side_effect=ValueError("settings conflict")):
            self.l.poll()
        self.l.root.after.assert_not_called()
        self.assertIsNone(self.l.process)
        self.assertTrue((self.folder/"launcher-direct_cleanup.json").is_file())

    def test_timeout_never_restarts(self):
        self.l.restart_mid="a"*32
        self.l.process.poll.return_value=0
        self.l.monitor=Mock()
        self.l.monitor.is_alive.return_value=True
        self.l.exit_drain=ExitDrain(0)
        self.l.poll()
        self.assert_closed()
        self.l.root.after.assert_not_called()

    def test_real_child_game_exit_runs_callback_and_stops_bridge(self):
        # A real short-lived process and local demo thread stand in for the
        # owned game. No th123.exe, native hook, server or external network.
        root=FakeRoot()
        self.l.root=root
        worker=subprocess.Popen([sys.executable,"-c","import time;time.sleep(.35)"])
        self.l.process=worker
        self.addCleanup(lambda:worker.wait(timeout=5))
        self.l.bridge_thread=threading.Thread(target=run_bridge,args=(self.folder,worker),kwargs={"stop_event":self.l.stop_workers},daemon=True)
        self.l.bridge_thread.start()
        root.after(0,self.l.poll)
        root.mainloop()
        self.assertEqual(worker.poll(),0)
        self.assertTrue(root.destroyed)
        self.assertTrue(self.l.stop_workers.is_set())
        self.assertFalse(self.l.bridge_thread.is_alive())
        self.assertFalse(self.l.hard_exit_requested)
        self.assertEqual(rec.read_json(self.dest/"session-state.json")["exit"]["kind"],"normal_exit")

    @unittest.skipUnless(os.name=="nt","real Windows byte-range lock")
    def test_main_releases_actual_windows_lock_after_child_exit(self):
        root=FakeRoot();self.l.root=root
        worker=subprocess.Popen([sys.executable,"-c","import time;time.sleep(.35)"])
        self.l.process=worker
        self.addCleanup(lambda:worker.wait(timeout=5))
        config=self.base/"userdata"
        def factory(root,**kwargs):
            root.after(0,self.l.poll)
            return self.l
        with patch.object(gui.tk,"Tk",return_value=root),patch.object(gui,"Launcher",side_effect=factory),patch.object(gui,"CONFIG",config):
            gui.main()
        self.assertTrue(root.destroyed)
        # A second process must be able to acquire the exact same lock byte.
        code="import msvcrt,sys; f=open(sys.argv[1],'r+b'); msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1); f.close()"
        result=subprocess.run([sys.executable,"-c",code,str(config/"launcher.lock")],timeout=8)
        self.assertEqual(result.returncode,0)
        self.assertEqual(rec.read_json(self.dest/"session-state.json")["phase"],"ended")


if __name__=="__main__":unittest.main()
