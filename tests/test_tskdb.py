import unittest,sqlite3,tempfile,hashlib
from pathlib import Path
from sokurank.tskdb import load_history
from datetime import datetime
class TestHistory(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.path=Path(self.t.name)/"Default.db"
        c=sqlite3.connect(self.path)
        c.execute("CREATE TABLE trackrecord123(timestamp INTEGER PRIMARY KEY,p1name TEXT,p1id INTEGER NOT NULL,p1win INTEGER NOT NULL,p2name TEXT,p2id INTEGER NOT NULL,p2win INTEGER NOT NULL)")
        delta=datetime(2026,12,19,12)-datetime(1601,1,1)
        ts=(delta.days*86400+delta.seconds)*10_000_000
        c.execute("INSERT INTO trackrecord123 VALUES(?,CAST(? AS TEXT),6,2,CAST(? AS TEXT),5,1)",(ts,"みそ".encode("cp932"),"相手".encode("cp932")))
        c.execute("INSERT INTO trackrecord123 VALUES(?, 'bad', 20,2,'x',5,0)",(ts+1,))
        c.commit();c.close()
    def tearDown(self):self.t.cleanup()
    def test_import_readonly(self):
        before=hashlib.sha256(self.path.read_bytes()).hexdigest()
        rows=load_history(self.path)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["self_profile"],"みそ")
        self.assertEqual(rows[0]["opponent_profile"],"相手")
        self.assertEqual(rows[0]["local_time"],"2026-12-19T12:00:00")
        self.assertFalse(rows[0]["ranked"])
        self.assertEqual(before,hashlib.sha256(self.path.read_bytes()).hexdigest())
    def test_limit(self):
        with self.assertRaises(ValueError):load_history(self.path,0)
    def test_schema(self):
        path=Path(self.t.name)/"bad.db"
        sqlite3.connect(path).close()
        with self.assertRaises(ValueError):load_history(path)
    def test_missing(self):
        with self.assertRaises(FileNotFoundError):load_history(self.path.parent/"missing.db")
