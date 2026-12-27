"""Local-only matchmaking/rating prototype. No network, no verified real results.
A SQLite transaction is the authority for simulation; client tokens are local test identities.
"""
import contextlib
import hashlib
import math
import secrets
import sqlite3
import time
import uuid
from pathlib import Path

BUILD="1.10a/giuroll-0.6.18"
QUEUE_TTL=180
OFFER_TTL=30
READY_TTL=120
PLAY_TTL=1800
ACTIVE=("offered","ready","playing")
RANKED_K=32

SCHEMA="""
CREATE TABLE IF NOT EXISTS players(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
 rating INTEGER NOT NULL DEFAULT 1500, wins INTEGER NOT NULL DEFAULT 0,
 losses INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS search_preferences(
 player_id TEXT PRIMARY KEY REFERENCES players(id) ON DELETE CASCADE,
 avoid_repeat INTEGER NOT NULL CHECK(avoid_repeat IN (0,1)));
CREATE TABLE IF NOT EXISTS queue(
 player_id TEXT PRIMARY KEY REFERENCES players(id), mode TEXT NOT NULL CHECK(mode IN ('ranked','free')),
 region TEXT NOT NULL, build TEXT NOT NULL, joined REAL NOT NULL, heartbeat REAL NOT NULL);
CREATE TABLE IF NOT EXISTS matches(
 id TEXT PRIMARY KEY, mode TEXT NOT NULL, region TEXT NOT NULL, build TEXT NOT NULL,
 host TEXT NOT NULL REFERENCES players(id), guest TEXT NOT NULL REFERENCES players(id),
 host_rating INTEGER NOT NULL, guest_rating INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('offered','ready','playing','complete','cancelled','expired','disputed')),
 host_accept INTEGER NOT NULL DEFAULT 0, guest_accept INTEGER NOT NULL DEFAULT 0,
 host_start INTEGER NOT NULL DEFAULT 0, guest_start INTEGER NOT NULL DEFAULT 0,
 created REAL NOT NULL, deadline REAL NOT NULL, winner TEXT, reason TEXT,
 host_delta INTEGER, guest_delta INTEGER, completed REAL,
 CHECK(host<>guest));
CREATE TABLE IF NOT EXISTS active(
 player_id TEXT PRIMARY KEY REFERENCES players(id), match_id TEXT NOT NULL REFERENCES matches(id));
CREATE TABLE IF NOT EXISTS reports(
 match_id TEXT NOT NULL REFERENCES matches(id), player_id TEXT NOT NULL REFERENCES players(id),
 own_rounds INTEGER NOT NULL, opponent_rounds INTEGER NOT NULL,
 evidence_id TEXT NOT NULL, PRIMARY KEY(match_id,player_id), UNIQUE(player_id,evidence_id));
CREATE INDEX IF NOT EXISTS match_host ON matches(host,created);
CREATE INDEX IF NOT EXISTS match_guest ON matches(guest,created);
"""

class MatchError(ValueError):pass

def rank_window(wait):
    return min(600,100+50*int(max(0,wait)//15))

def elo_delta(a,b,won):
    # symmetric, zero-sum; integer round half away from zero.
    expected=1/(1+10**max(-12,min(12,(b-a)/400)))
    raw=RANKED_K*((1 if won else 0)-expected)
    return math.floor(raw+0.5) if raw>=0 else math.ceil(raw-0.5)

class LocalMatchmaking:
    def __init__(self,db,clock=time.time):
        self.path=Path(db)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.clock=clock
        self.db=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.executescript(SCHEMA)
    def close(self):self.db.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    @contextlib.contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:yield
        except BaseException:
            self.db.rollback();raise
        else:self.db.commit()
    def one(self,q,args=()):
        return self.db.execute(q,args).fetchone()
    def auth(self,token):
        if not isinstance(token,str) or not 16<=len(token)<=128:raise MatchError("invalid token")
        r=self.one("SELECT * FROM players WHERE token_hash=?",(hashlib.sha256(token.encode()).hexdigest(),))
        if r is None:raise MatchError("invalid token")
        return r
    def create_player(self,name):
        if not isinstance(name,str) or not 1<=len(name.strip())<=32 or any(ord(x)<32 for x in name):
            raise MatchError("invalid name")
        pid=uuid.uuid4().hex;token=secrets.token_urlsafe(32)
        with self.tx():
            self.db.execute("INSERT INTO players(id,name,token_hash) VALUES(?,?,?)",(pid,name.strip(),hashlib.sha256(token.encode()).hexdigest()))
        return {"id":pid,"name":name.strip(),"token":token}
    def _close(self,mid,state,reason,now):
        self.db.execute("UPDATE matches SET state=?,reason=?,completed=? WHERE id=?",(state,reason,now,mid))
        self.db.execute("DELETE FROM active WHERE match_id=?",(mid,))
    def _expire(self,now):
        self.db.execute("DELETE FROM queue WHERE heartbeat<=?",(now-QUEUE_TTL,))
        expired=self.db.execute("SELECT id FROM matches WHERE state IN ('offered','ready','playing') AND deadline<=?",(now,)).fetchall()
        for row in expired:self._close(row["id"],"expired","deadline",now)
    def _access(self,player,mid):
        m=self.one("SELECT * FROM matches WHERE id=? AND (host=? OR guest=?)",(mid,player,player))
        if m is None:raise MatchError("match not found")
        return m
    def _view(self,player,m):
        other=m["guest"] if player==m["host"] else m["host"]
        p=self.one("SELECT name,rating FROM players WHERE id=?",(other,))
        out=dict(m);out["opponent_name"]=p["name"];out["opponent_rating"]=m["guest_rating"] if player==m["host"] else m["host_rating"]
        out["role"]="host" if player==m["host"] else "guest";out["simulation"]=True
        return out
    def last_opponent(self,pid):
        m=self.one("""SELECT host,guest FROM matches
            WHERE (host=? OR guest=?) AND state='complete' AND winner IS NOT NULL
            ORDER BY completed DESC,created DESC,id DESC LIMIT 1""",(pid,pid))
        return (m["guest"] if m["host"]==pid else m["host"]) if m else None
    def blocked_repeat(self,a,b):
        for own,peer in ((a,b),(b,a)):
            pref=self.one("SELECT avoid_repeat FROM search_preferences WHERE player_id=?",(own,))
            if pref and pref["avoid_repeat"] and self.last_opponent(own)==peer:return True
        return False
    def _pair(self,pid,now):
        q=self.one("SELECT q.*,p.rating FROM queue q JOIN players p ON p.id=q.player_id WHERE player_id=?",(pid,))
        if not q:return
        others=self.db.execute("""SELECT q.*,p.rating FROM queue q JOIN players p ON p.id=q.player_id
          WHERE q.player_id<>? AND q.mode=? AND q.region=? AND q.build=? ORDER BY q.joined,q.player_id""",
          (pid,q["mode"],q["region"],q["build"])).fetchall()
        candidates=[]
        for r in others:
            if self.blocked_repeat(pid,r["player_id"]):continue
            gap=abs(q["rating"]-r["rating"])
            if q["mode"]=="free" or gap<=min(rank_window(now-q["joined"]),rank_window(now-r["joined"])):
                candidates.append(r)
        if not candidates:return
        other=min(candidates,key=lambda r:(abs(q["rating"]-r["rating"]) if q["mode"]=="ranked" else 0,r["joined"],r["player_id"]))
        a,b=sorted((q,other),key=lambda r:(r["joined"],r["player_id"]))
        mid=uuid.uuid4().hex
        self.db.execute("""INSERT INTO matches(id,mode,region,build,host,guest,host_rating,guest_rating,state,created,deadline)
          VALUES(?,?,?,?,?,?,?,?,?,?,?)""",(mid,q["mode"],q["region"],q["build"],a["player_id"],b["player_id"],a["rating"],b["rating"],"offered",now,now+OFFER_TTL))
        self.db.executemany("INSERT INTO active VALUES(?,?)",[(a["player_id"],mid),(b["player_id"],mid)])
        self.db.execute("DELETE FROM queue WHERE player_id IN (?,?)",(pid,other["player_id"]))
    def _status(self,pid,now):
        active=self.one("SELECT match_id FROM active WHERE player_id=?",(pid,))
        if active:return self._view(pid,self._access(pid,active["match_id"]))
        q=self.one("SELECT * FROM queue WHERE player_id=?",(pid,))
        if q:return {"state":"waiting","mode":q["mode"],"wait_seconds":max(0,int(now-q["joined"])),"simulation":True}
        return {"state":"idle","simulation":True}
    def join(self,token,mode,region="JP",build=BUILD):
        if mode not in ("ranked","free") or not isinstance(region,str) or not 1<=len(region)<=12 or not region.isascii() or not region.isalnum() or not isinstance(build,str) or not 1<=len(build)<=80:raise MatchError("invalid queue")
        now=self.clock()
        with self.tx():
            p=self.auth(token);pid=p["id"];self._expire(now)
            if self.one("SELECT 1 FROM active WHERE player_id=?",(pid,)):return self._status(pid,now)
            old=self.one("SELECT * FROM queue WHERE player_id=?",(pid,))
            if old and (old["mode"],old["region"],old["build"])!=(mode,region,build):raise MatchError("cancel previous queue first")
            if old:self.db.execute("UPDATE queue SET heartbeat=? WHERE player_id=?",(now,pid))
            else:self.db.execute("INSERT INTO queue VALUES(?,?,?,?,?,?)",(pid,mode,region,build,now,now))
            self._pair(pid,now)
            return self._status(pid,now)
    def poll(self,token):
        now=self.clock()
        with self.tx():
            pid=self.auth(token)["id"];self._expire(now)
            self.db.execute("UPDATE queue SET heartbeat=? WHERE player_id=?",(now,pid))
            self._pair(pid,now)
            return self._status(pid,now)
    def get(self,token,mid):
        now=self.clock()
        with self.tx():
            pid=self.auth(token)["id"];self._expire(now)
            return self._view(pid,self._access(pid,mid))
    def cancel_queue(self,token):
        with self.tx():
            pid=self.auth(token)["id"];self._expire(self.clock())
            self.db.execute("DELETE FROM queue WHERE player_id=?",(pid,))
            return self._status(pid,self.clock())
    def respond(self,token,mid,accept):
        if type(accept) is not bool:raise MatchError("accept boolean required")
        now=self.clock()
        with self.tx():
            pid=self.auth(token)["id"];self._expire(now)
            m=self._access(pid,mid)
            if m["state"]!="offered":return self._view(pid,m)
            if not accept:self._close(mid,"cancelled","declined",now)
            else:
                col="host_accept" if pid==m["host"] else "guest_accept"
                self.db.execute(f"UPDATE matches SET {col}=1 WHERE id=?",(mid,))
                updated=self._access(pid,mid)
                if updated["host_accept"] and updated["guest_accept"]:
                    self.db.execute("UPDATE matches SET state='ready',deadline=? WHERE id=?",(now+READY_TTL,mid))
            return self._view(pid,self._access(pid,mid))
    def acknowledge(self,token,mid):
        """Simulation only; does not imply an actual connection or verify a game."""
        now=self.clock()
        with self.tx():
            pid=self.auth(token)["id"];self._expire(now);m=self._access(pid,mid)
            if m["state"]!="ready":return self._view(pid,m)
            col="host_start" if pid==m["host"] else "guest_start"
            self.db.execute(f"UPDATE matches SET {col}=1 WHERE id=?",(mid,))
            updated=self._access(pid,mid)
            if updated["host_start"] and updated["guest_start"]:
                self.db.execute("UPDATE matches SET state='playing',deadline=? WHERE id=?",(now+PLAY_TTL,mid))
            return self._view(pid,self._access(pid,mid))
    def abort(self,token,mid):
        now=self.clock()
        with self.tx():
            pid=self.auth(token)["id"];self._expire(now);m=self._access(pid,mid)
            if m["state"] in ACTIVE:self._close(mid,"cancelled","connection_or_match_aborted",now)
            return self._view(pid,self._access(pid,mid))
    def report_simulated(self,token,mid,own,opp,evidence):
        """Never accept arbitrary live Observer events. Explicit simulation data only."""
        if type(own) is not int or type(opp) is not int or (own,opp) not in ((2,0),(2,1),(0,2),(1,2)):
            raise MatchError("invalid rounds")
        if not isinstance(evidence,str) or not evidence.startswith("sim:") or not 5<=len(evidence)<=128:raise MatchError("simulation evidence required")
        now=self.clock()
        with self.tx():
            pid=self.auth(token)["id"];self._expire(now);m=self._access(pid,mid)
            prior=self.one("SELECT * FROM reports WHERE match_id=? AND player_id=?",(mid,pid))
            if prior:
                if (prior["own_rounds"],prior["opponent_rounds"],prior["evidence_id"])==(own,opp,evidence):
                    return self._view(pid,m)
                if m["state"]=="playing":self._close(mid,"disputed","conflicting_repeat",now)
                return self._view(pid,self._access(pid,mid))
            if m["state"]!="playing":return self._view(pid,m)
            if self.one("SELECT 1 FROM reports WHERE player_id=? AND evidence_id=?",(pid,evidence)):
                raise MatchError("evidence already used")
            self.db.execute("INSERT INTO reports VALUES(?,?,?,?,?)",(mid,pid,own,opp,evidence))
            rows=self.db.execute("SELECT * FROM reports WHERE match_id=?",(mid,)).fetchall()
            if len(rows)==2:
                h=next(r for r in rows if r["player_id"]==m["host"])
                g=next(r for r in rows if r["player_id"]==m["guest"])
                if (h["own_rounds"],h["opponent_rounds"])!=(g["opponent_rounds"],g["own_rounds"]):
                    self._close(mid,"disputed","score_mismatch",now)
                else:
                    host_won=h["own_rounds"]==2;winner=m["host"] if host_won else m["guest"]
                    hd=elo_delta(m["host_rating"],m["guest_rating"],host_won) if m["mode"]=="ranked" else 0
                    if m["mode"]=="ranked":
                        for player,delta,won in ((m["host"],hd,host_won),(m["guest"],-hd,not host_won)):
                            self.db.execute("UPDATE players SET rating=rating+?,wins=wins+?,losses=losses+? WHERE id=?",(delta,int(won),int(not won),player))
                    self.db.execute("UPDATE matches SET winner=?,host_delta=?,guest_delta=? WHERE id=?",(winner,hd,-hd,mid))
                    self._close(mid,"complete","two_simulated_reports",now)
            return self._view(pid,self._access(pid,mid))
    def profile(self,token):
        p=dict(self.auth(token));p.pop("token_hash");p["simulation"]=True;return p
    def ranking(self):
        return [dict(r) for r in self.db.execute("SELECT id,name,rating,wins,losses FROM players ORDER BY rating DESC,wins DESC,id LIMIT 100")]
    def history(self,token):
        pid=self.auth(token)["id"]
        return [self._view(pid,r) for r in self.db.execute("SELECT * FROM matches WHERE host=? OR guest=? ORDER BY created DESC,id LIMIT 100",(pid,pid))]
