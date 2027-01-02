import json,tempfile,unittest
from pathlib import Path
from sokurank.diagnostic_report import battle_trace
class RankedTrace(unittest.TestCase):
    def test_projection_and_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"battle-transitions.jsonl"
            rows=[dict(at=1000000+i*100,sample=[13,4,0,6,2,0,2],allocation_changed=False,secret="private") for i in range(140)]
            rows+= [dict(at=1014000,sample=[2,0,-1,-1,-1,-1,-1],allocation_changed=True),
                    dict(at=1014100,sample=[2,0,-1,-1,-1,-1,"private"],allocation_changed=True),
                    dict(at=1000000,sample=None,allocation_changed=True)]
            p.write_text("\n".join(json.dumps(x) for x in rows),encoding="utf8")
            entries=battle_trace(d)
            self.assertEqual(len(entries),128)
            self.assertEqual(entries[0]["elapsed_ms"],0)
            self.assertEqual(entries[-1]["scene"],2)
            self.assertEqual(entries[-1]["elapsed_ms"],12700)
            self.assertNotIn("private",str(entries))
            self.assertNotIn("left_id",str(entries))
            self.assertNotIn("1000000",str(entries))
    def test_missing(self):
        with tempfile.TemporaryDirectory() as d:self.assertEqual(battle_trace(d),[])
if __name__=="__main__":unittest.main()
