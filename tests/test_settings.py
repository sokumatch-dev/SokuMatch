import unittest,tempfile,configparser
from pathlib import Path
from sokurank.settings import NetworkSettings,load_settings,save_settings,render_ini,negotiated_rollback
from sokurank.standalone import VENDOR,GIUROLL_SHA256,digest,validate_game
from sokurank.launcher_gui import discover_game

class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(NetworkSettings(),NetworkSettings(2,2,False,1,False))
    def test_invalid_values(self):
        for kw in ({"default_delay":-1},{"default_delay":True},{"max_rollback_preference":16},{"auto_delay_rollback":4},{"enable_auto_delay":1}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):NetworkSettings(**kw)
    def test_persist(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"network.json";s=NetworkSettings(3,10,False,1,False)
            self.assertEqual(load_settings(p),NetworkSettings())
            save_settings(p,s);self.assertEqual(load_settings(p),s)
    def test_bad_schema(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"network.json";p.write_text('{"schema":2}')
            with self.assertRaises(ValueError):load_settings(p)
    def test_ini(self):
        template=(VENDOR/"giuroll-default.ini").read_bytes()
        output=render_ini(template,NetworkSettings(4,8,False,3,False))
        config=configparser.ConfigParser(interpolation=None);config.read_string(output.decode())
        self.assertEqual(config.getint("Netplay","default_delay"),4)
        self.assertEqual(config.getint("Netplay","max_rollback_preference"),8)
        self.assertEqual(config.get("Netplay","enable_auto_delay"),"no")
        self.assertEqual(config.getint("Netplay","auto_delay_rollback"),3)
        self.assertEqual(config.get("Netplay","enable_network_stats_by_default"),"no")
        self.assertEqual(render_ini(output,NetworkSettings(4,8,False,3,False)),output)
        self.assertIn(b"decrease_delay_key=0x0A",output)
        self.assertIn(b"\r\n",output)
    def test_missing_key(self):
        with self.assertRaises(ValueError):render_ini(b"[Netplay]\ndefault_delay=2\n",NetworkSettings())
    def test_negotiation(self):
        for a,b,v in [(2,4,4),(8,10,8),(4,10,6),(6,10,6),(0,0,0)]:
            self.assertEqual(negotiated_rollback(a,b),v)
            self.assertEqual(negotiated_rollback(b,a),v)
    def test_pinned_binary(self):
        self.assertEqual(digest(VENDOR/"giuroll.dll"),GIUROLL_SHA256)
    def test_unknown_game_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"th123.exe";p.write_bytes(b"fake")
            with self.assertRaises(ValueError):validate_game(p)
            self.assertIsNone(discover_game(Path(d)))
