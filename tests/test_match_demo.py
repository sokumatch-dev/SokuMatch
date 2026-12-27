import tempfile,unittest,configparser
from pathlib import Path
from sokurank.match_demo import DemoSession
from sokurank.matchmaking import MatchError
class DemoTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
    self.folder=Path(self.tmp.name)
    self.d=DemoSession(self.folder);self.addCleanup(self.d.close)
 def read(self):
    c=configparser.ConfigParser();c.read(self.folder/"match-demo-status.ini")
    return c["Demo"]
 def send(self,cmd):
    (self.folder/"match-demo-request.txt").write_text(cmd,encoding="ascii")
    self.d.consume()
    return self.read()
 def test_ranked_flow(self):
    self.assertEqual(self.send("start_ranked")["state"],"offered")
    self.assertEqual(self.send("accept")["state"],"playing")
    status=self.send("win");self.assertEqual(status["state"],"complete")
    self.assertEqual(status["rating"],"1516")
    self.assertEqual(self.send("win")["rating"],"1516")
 def test_free_flow(self):
    self.send("start_free");self.send("accept");status=self.send("loss")
    self.assertEqual(status["rating"],"1500");self.assertEqual(status["delta"],"0")
 def test_invalid_commands(self):
    for cmd in ("connect 192.0.2.1","start_ranked "+"x"*100,"win"):
        status=self.send(cmd);self.assertEqual(status["state"],"idle")
        self.assertEqual(status["message"],"invalid_demo_action")
 def test_decline(self):
    self.send("start_ranked");self.assertEqual(self.send("decline")["state"],"cancelled")
 def test_duplicate_start(self):
    self.send("start_ranked");self.assertEqual(self.send("start_free")["mode"],"ranked")
 def test_claimed_retained(self):
    (self.folder/"match-demo-processing.txt").write_text("start_ranked")
    self.send("start_free");self.assertEqual(self.read()["state"],"idle")
    self.assertTrue((self.folder/"match-demo-request.txt").exists())
 def test_existing_db_not_opened(self):
    with self.assertRaises(FileExistsError):DemoSession(self.folder)
