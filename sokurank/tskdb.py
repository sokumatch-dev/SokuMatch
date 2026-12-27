"""Legacy Tsk history importer. Read only; never a ranked result source."""
import sqlite3
from datetime import datetime,timedelta
from pathlib import Path
from .engine import CHARS
COLS=("timestamp","p1name","p1id","p1win","p2name","p2id","p2win")
def load_history(path,limit=100):
    if not 1 <= limit <= 10000:
        raise ValueError("Limit 1..10000")
    uri=Path(path).resolve(strict=True).as_uri()+"?mode=ro"
    conn=sqlite3.connect(uri,uri=True,timeout=1)
    try:
        conn.execute("PRAGMA query_only=ON")
        if not set(COLS)<=set(r[1] for r in conn.execute("PRAGMA table_info(trackrecord123)")):
            raise ValueError("Unsupported Tsk database schema")
        rows=conn.execute("SELECT timestamp,CAST(p1name AS BLOB),p1id,p1win,CAST(p2name AS BLOB),p2id,p2win FROM trackrecord123 ORDER BY timestamp DESC LIMIT ?",(limit,))
        result=[]
        for ts,p1,c1,w1,p2,c2,w2 in rows:
            if not isinstance(ts,int) or not all(isinstance(v,int) for v in (c1,w1,c2,w2)):
                continue
            if not (0<=c1<20 and 0<=c2<20 and 0<=w1<=2 and 0<=w2<=2 and (w1==2)!=(w2==2)):
                continue
            try:
                dt=datetime(1601,1,1)+timedelta(microseconds=ts//10)
            except (OverflowError,ValueError):
                continue
            def name(v):
                return (v or b"").decode("cp932",errors="replace")
            result.append(dict(source="tsk_history",ranked=False,verified=False,timestamp_raw=ts,
                local_time=dt.isoformat(),self_profile=name(p1),self_character=CHARS[c1],self_rounds=w1,
                opponent_profile=name(p2),opponent_character=CHARS[c2],opponent_rounds=w2))
        return result
    finally:
        conn.close()
