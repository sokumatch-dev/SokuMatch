"""Private LAN test coordinator, TLS authenticated transport, isolated trial ratings only."""
from dataclasses import asdict,replace
from pathlib import Path
import hashlib,http.client,http.server,json,math,secrets,socket,ssl,time,uuid
from .integration import IntegrationLobby,EXT
from .matchmaking import LocalMatchmaking,MatchError,BUILD,elo_delta,OFFER_TTL
from .connection import Ticket,profile,uid
from .probe import private_ipv4,port_number,ProbeResult
from .evidence import compare_candidates,ABORT_DETAILS
LAN_DB="sokurank-lan-phase8-trial.sqlite"; REMATCH_TTL=180; RECOVERY_TTL=300; ARRIVAL_TTL=10
RESULT_GRACE=3.0; RESULT_CONFIRM_TTL=120
LAN_SCHEMA="""
CREATE TABLE IF NOT EXISTS series_members(parent TEXT REFERENCES matches(id),role TEXT,PRIMARY KEY(parent,role));
CREATE TABLE IF NOT EXISTS series_games(parent TEXT REFERENCES matches(id),idx INTEGER,child TEXT UNIQUE REFERENCES matches(id),PRIMARY KEY(parent,idx));
CREATE TABLE IF NOT EXISTS series_returns(parent TEXT REFERENCES matches(id),idx INTEGER,role TEXT,PRIMARY KEY(parent,idx,role));
CREATE TABLE IF NOT EXISTS lan_addresses(player_id TEXT PRIMARY KEY REFERENCES players(id),ip TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS observed_candidates(match_id TEXT NOT NULL REFERENCES matches(id),role TEXT NOT NULL,
 evidence TEXT NOT NULL,PRIMARY KEY(match_id,role));
CREATE TABLE IF NOT EXISTS host_observations(match_id TEXT PRIMARY KEY REFERENCES matches(id),observed REAL NOT NULL);
CREATE TABLE IF NOT EXISTS battle_starts(match_id TEXT NOT NULL REFERENCES matches(id),role TEXT NOT NULL,player_id TEXT NOT NULL REFERENCES players(id),game_id TEXT NOT NULL,evidence TEXT NOT NULL,PRIMARY KEY(match_id,role),UNIQUE(player_id,game_id));
CREATE TABLE IF NOT EXISTS result_review(match_id TEXT PRIMARY KEY REFERENCES matches(id),ready_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS result_confirmations(match_id TEXT NOT NULL REFERENCES matches(id),role TEXT NOT NULL,confirmed REAL NOT NULL,PRIMARY KEY(match_id,role));
CREATE TABLE IF NOT EXISTS trial_rating_events(match_id TEXT PRIMARY KEY REFERENCES matches(id),host_before INTEGER NOT NULL,guest_before INTEGER NOT NULL,host_delta INTEGER NOT NULL,guest_delta INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS desync_reports(match_id TEXT NOT NULL REFERENCES matches(id),role TEXT NOT NULL,reported REAL NOT NULL,PRIMARY KEY(match_id,role));
CREATE TABLE IF NOT EXISTS rematch_presence(parent TEXT NOT NULL REFERENCES matches(id),role TEXT NOT NULL,seen REAL NOT NULL,PRIMARY KEY(parent,role));
CREATE TABLE IF NOT EXISTS integrity_flags(match_id TEXT NOT NULL REFERENCES matches(id),code TEXT NOT NULL,created REAL NOT NULL,PRIMARY KEY(match_id,code));
CREATE TABLE IF NOT EXISTS trial_start_times(match_id TEXT PRIMARY KEY REFERENCES matches(id),started REAL NOT NULL);
CREATE TABLE IF NOT EXISTS rematch_requests(parent TEXT PRIMARY KEY REFERENCES matches(id),expires REAL NOT NULL,host_vote INTEGER NOT NULL DEFAULT 0,guest_vote INTEGER NOT NULL DEFAULT 0,host_arrived INTEGER NOT NULL DEFAULT 0,guest_arrived INTEGER NOT NULL DEFAULT 0,child TEXT UNIQUE REFERENCES matches(id),cancelled INTEGER NOT NULL DEFAULT 0);

"""
class LanLobby(IntegrationLobby):
    def __init__(self,folder,clock=time.time):
        folder=Path(folder).resolve()
        if not (folder/"LAN_RANK_TEST_ONLY").is_file():raise MatchError("initialize dedicated LAN test lobby")
        LocalMatchmaking.__init__(self,folder/LAN_DB,clock)
        self.db.executescript(EXT+LAN_SCHEMA)
    @classmethod
    def initialize(cls,folder):
        folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=False)
        (folder/"LAN_RANK_TEST_ONLY").write_text("Private LAN trial ratings only\n",encoding="ascii")
        return cls(folder)
    def profile(self,token):
        return dict(super().profile(token),result_protocol=2)
    def _expire(self,now):
        # A submitted result without both final readiness votes is never rated.
        for row in self.db.execute("""SELECT m.id FROM matches m JOIN result_review r ON r.match_id=m.id
            WHERE m.state='playing' AND m.deadline<=?""",(now,)).fetchall():
            self.flag(row["id"],"result_confirmation_timeout",now)
            self._close(row["id"],"disputed","result_confirmation_timeout",now)
        super()._expire(now)
    def create_endpoint(self,name,probe_port,game_port,ip):
        profile(name);private_ipv4(ip);port_number(probe_port);port_number(game_port)
        if probe_port==game_port:raise MatchError("game and probe ports must differ")
        with self.tx():
            if self.one("SELECT 1 FROM lan_addresses WHERE ip=?",(ip,)):raise MatchError("one test account per address")
            # Existing schema reserves unique probe port across the test lobby.
            if self.one("SELECT 1 FROM test_endpoints WHERE probe_port IN (?,?) OR game_port=? OR profile=?",(probe_port,game_port,probe_port,name)):raise MatchError("duplicate profile or overlapping probe port")
            pid=uuid.uuid4().hex;token=secrets.token_urlsafe(32)
            self.db.execute("INSERT INTO players(id,name,token_hash) VALUES(?,?,?)",(pid,name,hashlib.sha256(token.encode()).hexdigest()))
            self.db.execute("INSERT INTO test_endpoints VALUES(?,?,?,?)",(pid,probe_port,game_port,name))
            self.db.execute("INSERT INTO lan_addresses VALUES(?,?)",(pid,ip))
        return {"id":pid,"name":name,"token":token,"local_ip":ip}
    def endpoint_ip(self,pid):
        row=self.one("SELECT ip FROM lan_addresses WHERE player_id=?",(pid,))
        if not row:raise MatchError("unregistered address")
        return row["ip"]
    def join_with_preferences(self,token,mode,avoid_repeat):
        if type(avoid_repeat) is not bool:raise MatchError("invalid repeat preference")
        return self.join(token,mode,avoid_repeat=avoid_repeat)
    def join(self,token,mode,region="JP",build=BUILD,*,avoid_repeat=None):
        if build!=BUILD or region!="JP":raise MatchError("incompatible test build or region")
        if mode not in ("ranked","free"):raise MatchError("invalid mode")
        now=self.clock()
        with self.tx():
            pid=self.auth(token)["id"];self._expire(now)
            if self._pending(pid,now):raise MatchError("rematch reservation active")
            if self.one("SELECT 1 FROM active WHERE player_id=?",(pid,)):return self._status(pid,now)
            old=self.one("SELECT * FROM queue WHERE player_id=?",(pid,))
            if old and old["mode"]!=mode:raise MatchError("cancel previous queue first")
            if avoid_repeat is not None:
                if type(avoid_repeat) is not bool:raise MatchError("invalid repeat preference")
                self.db.execute("INSERT INTO search_preferences VALUES(?,?) ON CONFLICT(player_id) DO UPDATE SET avoid_repeat=excluded.avoid_repeat",(pid,int(avoid_repeat)))
            if old:self.db.execute("UPDATE queue SET heartbeat=? WHERE player_id=?",(now,pid))
            else:self.db.execute("INSERT INTO queue VALUES(?,?,?,?,?,?)",(pid,mode,region,build,now,now))
            self._pair(pid,now);return self._status(pid,now)
    def confirm_host_ready(self,*args):raise MatchError("manual confirmation disabled in LAN mode")
    def host_observed(self,token,mid,request_id):
        # Client reports local PID/UDP evidence; not independent attestation.
        with self.tx():
            self._expire(self.clock());m,l,r,t,_=self._context(token,mid)
            if r!="host" or not l["host_ack"] or request_id!=t.request_id:raise MatchError("host observation not permitted")
            if m["state"]=="playing":return
            if m["state"]!="ready":raise MatchError("host observation not permitted")
            self.db.execute("INSERT OR REPLACE INTO host_observations VALUES(?,?)",(mid,self.clock()))
            self.db.execute("UPDATE test_links SET host_ready=1 WHERE match_id=?",(mid,))
    def reserve(self,token,mid):
        # Guest claim requires current host observation, rechecked inside same transaction.
        with self.tx():
            self._expire(self.clock());m,l,r,t,_=self._context(token,mid)
            if m["state"]!="ready" or not self._both_valid(token,mid) or not(m["host_accept"] and m["guest_accept"]) or l[r+"_ack"]:return None
            if r=="guest":
                o=self.one("SELECT observed FROM host_observations WHERE match_id=?",(mid,))
                if not l["host_ready"] or not o or not 0<=self.clock()-o["observed"]<=5:return None
            self.db.execute(f"UPDATE test_links SET {r}_claim=1 WHERE match_id=?",(mid,))
            return t,ProbeResult(**json.loads(l[r+"_probe"]))
    def native_ack(self,token,mid,ack):
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,_,_=self._context(token,mid)
            if l[r+"_ack"]:
                if ack!="dispatched":raise MatchError("immutable dispatch acknowledgment")
                return
            if m["state"]!="ready" or not l[r+"_claim"]:raise MatchError("no active claim")
            if ack!="dispatched":self._close(mid,"cancelled","native_rejected",now);return
            self.db.execute(f"UPDATE test_links SET {r}_ack=1 WHERE match_id=?",(mid,))
            if self.one("SELECT host_ack AND guest_ack ok FROM test_links WHERE match_id=?",(mid,))["ok"]:
                self.db.execute("UPDATE matches SET state='playing',deadline=? WHERE id=?",(now+120,mid))
    def battle_start(self,token,mid,ev):
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if m["state"]!="playing" or not(l["host_ack"] and l["guest_ack"]):raise MatchError("both dispatch acknowledgments required")
            index=None
            if isinstance(ev,dict) and "series_index" in ev:
                ev=ev.copy()
                index=ev.pop("series_index")
                if type(index)!=int or index!=self._index(mid):raise MatchError("stale game")
            elif self._index(mid):raise MatchError("game index required")
            fields={"match_id","request_id","game_id","role","own_profile","opponent_profile","own_character","opponent_character"}
            if not isinstance(ev,dict) or set(ev)!=fields or tuple(ev[k] for k in ("match_id","request_id","role"))!=(mid,t.request_id,r):raise MatchError("start identity mismatch")
            for field in ("own_profile","opponent_profile"):
                val=ev[field]
                if not isinstance(val,str) or not val.strip() or len(val)>64 or not val.isprintable():raise MatchError("invalid observed profile")
            if not isinstance(ev["game_id"],str) or not 1<=len(ev["game_id"])<=64 or any(type(ev[k]) is not int or not 0<=ev[k]<20 for k in ("own_character","opponent_character")):raise MatchError("invalid start")
            data=json.dumps(ev,sort_keys=True,ensure_ascii=False);pid=self.auth(token)["id"]
            old=self.one("SELECT evidence FROM battle_starts WHERE match_id=? AND role=?",(mid,r))
            if old:
                if old["evidence"]!=data:raise MatchError("immutable start")
                return
            if self.one("SELECT 1 FROM battle_starts WHERE player_id=? AND game_id=?",(pid,ev["game_id"])):raise MatchError("start replay")
            self.db.execute("INSERT INTO battle_starts VALUES(?,?,?,?,?)",(mid,r,pid,ev["game_id"],data))
            if index is not None:
                self.db.execute("INSERT OR IGNORE INTO series_members VALUES(?,?)",(mid,r))
            rows=[json.loads(x["evidence"]) for x in self.db.execute("SELECT evidence FROM battle_starts WHERE match_id=?",(mid,))]
            # An established series has a fixed 30-minute budget from its last
            # settlement. Never shorten it on a single next-game start:
            # the other observer may lag while the native fight is in progress.
            # Duplicate/one-sided reports cannot extend that budget.
            if len(rows)==2:
                a,b=rows
                if any(a[k]!=b[j] or a[j]!=b[k] for k,j in (("own_profile","opponent_profile"),("own_character","opponent_character"))):
                    self._close(mid,"disputed","battle_identity_mismatch",now)
                else:
                    if not self.one("SELECT 1 FROM observed_candidates WHERE match_id=?",(mid,)):
                        self.db.execute("UPDATE matches SET deadline=? WHERE id=?",(now+1800,mid))
                    self.db.execute("INSERT OR IGNORE INTO trial_start_times VALUES(?,?)",(mid,now))
    def abort_observed(self,token,mid,ev):
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if not isinstance(ev,dict) or set(ev) not in ({"match_id","request_id","reason"},{"match_id","request_id","reason","detail"}) or ev["match_id"]!=mid or ev["request_id"]!=t.request_id or ev["reason"] not in ("aborted","review"):raise MatchError("invalid abort")
            if m["state"]=="playing" and not self.one("SELECT 1 FROM observed_candidates WHERE match_id=? AND role=?",(mid,r)):
                detail=ev.get("detail","unknown")
                if detail not in ABORT_DETAILS:raise MatchError("invalid abort detail")
                self._close(mid,"disputed" if ev["reason"]=="review" else "cancelled","observation_"+(detail if detail!="unknown" else ev["reason"]),now)
    def report_game_exit(self,token,mid,request_id):
        """Client-reported interruption; never settle a result or undo a final rating."""
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if request_id!=t.request_id or not l[r+"_claim"]:raise MatchError("exit report ticket mismatch")
            if m["state"] in ("ready","playing"):
                self.flag(mid,"game_interrupted_"+r,now)
                self._close(mid,"disputed","game_interrupted",now)
                return "disputed"
            return m["state"]
    def report_desync(self,token,mid,request_id):
        # User-reported desync is an allegation, not trusted telemetry or a loss penalty.
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if request_id!=t.request_id or not l[r+"_ack"]:raise MatchError("desync report ticket mismatch")
            if m["state"]!="playing" and not(m["state"]=="disputed" and m["reason"]=="desync_reported"):raise MatchError("only active match can be held")
            self.db.execute("INSERT OR IGNORE INTO desync_reports VALUES(?,?,?)",(mid,r,now))
            self.flag(mid,"desync_reported",now)
            if m["state"]=="playing":self._close(mid,"disputed","desync_reported",now)
    def report_giuroll_desync(self,token,mid,request_id):
        # Same ticket/role may be retried after a lost response; never undo a final result.
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if request_id!=t.request_id or not l[r+"_ack"]:raise MatchError("desync report ticket mismatch")
            if m["state"]!="playing" and not(m["state"]=="disputed" and m["reason"]=="desync_reported"):
                return m["state"]
            self.db.execute("INSERT OR IGNORE INTO desync_reports VALUES(?,?,?)",(mid,r,now))
            self.flag(mid,"desync_reported",now)
            self.flag(mid,"giuroll_desync_suspected_"+r,now)
            if m["state"]=="playing":self._close(mid,"disputed","desync_reported",now)
            return "disputed"
    def flag(self,mid,code,now):
        self.db.execute("INSERT OR IGNORE INTO integrity_flags VALUES(?,?,?)",(mid,code,now))
    def rating_guard(self,m):
        # Checked atomically with the candidate commit; no stale baseline or detached active slot.
        mid=m["id"]
        for role in ("host","guest"):
            p=self.one("SELECT p.rating,a.match_id FROM players p LEFT JOIN active a ON a.player_id=p.id WHERE p.id=?",(m[role],))
            if not p or p["match_id"]!=mid or p["rating"]!=m[role+"_rating"]:return False
        return not self.one("SELECT 1 FROM trial_rating_events WHERE match_id=?",(mid,))
    def candidate(self,token,mid,result):
        with self.tx():
            self._expire(self.clock());m,l,r,t,_=self._context(token,mid)
            if m["state"] not in ("playing","complete","disputed") or not(l["host_ack"] and l["guest_ack"]):raise MatchError("both dispatch acknowledgments required")
            if not isinstance(result,dict) or set(result)!={"match_id","request_id","game_id","role","own_profile","opponent_profile","own_rounds","opponent_rounds","own_character","opponent_character","verified","ranked","source"}:raise MatchError("invalid candidate")
            if (result["match_id"],result["request_id"],result["role"])!=(mid,t.request_id,r):raise MatchError("ticket mismatch")
            if result["verified"] is not False or result["ranked"] is not False or result["source"]!="lan_test_observer":raise MatchError("candidate only")
            if not isinstance(result["game_id"],str) or not 1<=len(result["game_id"])<=64:raise MatchError("invalid game id")
            if any(type(result[k]) is not int for k in ("own_rounds","opponent_rounds","own_character","opponent_character")) or (result["own_rounds"],result["opponent_rounds"]) not in ((2,0),(2,1),(0,2),(1,2)) or any(not 0<=result[k]<20 for k in ("own_character","opponent_character")):raise MatchError("invalid result")
            data=json.dumps(result,sort_keys=True,ensure_ascii=False)
            old=self.one("SELECT evidence FROM observed_candidates WHERE match_id=? AND role=?",(mid,r))
            if old:
                if old["evidence"]!=data:raise MatchError("immutable candidate")
                return m["state"]
            if m["state"]!="playing":raise MatchError("closed match")
            starts=self.db.execute("SELECT role,evidence FROM battle_starts WHERE match_id=?",(mid,)).fetchall()
            # Once a series is established, accept one role's immutable evidence
            # independently. No result or rating can settle without both starts,
            # mirrored candidates and both confirmations.
            if len(starts)!=2 and not (self._index(mid)>0 and self._series(mid)):raise MatchError("both battle starts required")
            row=next((x for x in starts if x["role"]==r),None)
            if row is None:raise MatchError("own battle start required")
            start=json.loads(row["evidence"])
            if any(start[k]!=result[k] for k in start):raise MatchError("candidate not bound to observed start")
            self.db.execute("INSERT INTO observed_candidates VALUES(?,?,?)",(mid,r,data))
            rows={x["role"]:json.loads(x["evidence"]) for x in self.db.execute("SELECT role,evidence FROM observed_candidates WHERE match_id=?",(mid,))}
            if len(rows)==2:
                if compare_candidates(rows["host"],rows["guest"])!="matching_candidates_unverified":
                    self.flag(mid,"candidate_disagreement",self.clock())
                    self._close(mid,"disputed","review",self.clock());return "disputed"
                now=self.clock()
                self.db.execute("INSERT INTO result_review VALUES(?,?)",(mid,now+RESULT_GRACE))
                self.db.execute("UPDATE matches SET deadline=? WHERE id=?",(now+RESULT_CONFIRM_TTL,mid))
            elif not (self._index(mid)>0 and self._series(mid)):
                self.db.execute("UPDATE matches SET deadline=min(deadline,?) WHERE id=?",(self.clock()+120,mid))
            # Established series retain the existing bounded deadline for a
            # single result; two matching results still enter normal review.
            return "playing"
    def _index(self,mid):
        return self.one("SELECT count(*) n FROM series_games WHERE parent=?",(mid,))["n"]
    def _series(self,mid):
        return self.one("SELECT count(*) n FROM series_members WHERE parent=?",(mid,))["n"]==2
    def series_end(self,token,mid,request_id,index):
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if request_id!=t.request_id or type(index)!=int or index<1 or not self._series(mid):raise MatchError("invalid series")
            if m["state"]!="playing" or index!=self._index(mid):return m["state"]
            if self.one("SELECT 1 FROM battle_starts WHERE match_id=?",(mid,)):return "playing"
            self.db.execute("INSERT OR IGNORE INTO series_returns VALUES(?,?,?)",(mid,index,r))
            if self.one("SELECT count(*) n FROM series_returns WHERE parent=? AND idx=?",(mid,index))["n"]==2:
                self._close(mid,"cancelled","series_end",now)
                return "complete"
            return "playing"
    def series_depart(self,token,mid,request_id,index):
        """Ticket-bound native return. Release a departed series, never award a result."""
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if request_id!=t.request_id or not(l["host_ack"] and l["guest_ack"]) or type(index)!=int or index<0:
                raise MatchError("invalid series departure")
            if m["state"]!="playing" or index!=self._index(mid):return m["state"]
            if index and not self._series(mid):raise MatchError("invalid series departure")
            count=self.one("SELECT count(*) n FROM observed_candidates WHERE match_id=?",(mid,))["n"]
            if count==2:return "playing" # preserve normal matching-candidate review and confirmations
            if count or self.one("SELECT 1 FROM battle_starts WHERE match_id=?",(mid,)):
                self.flag(mid,"game_interrupted_"+r,now)
                self._close(mid,"disputed","game_interrupted",now)
                return "disputed"
            if index:
                self.db.execute("INSERT OR IGNORE INTO series_returns VALUES(?,?,?)",(mid,index,r))
                self._close(mid,"cancelled","series_end",now)
                return "complete"
            self._close(mid,"cancelled","test_stopped",now)
            return "cancelled"
    def series_confirm(self,token,mid,request_id,index,gid):
        return self.confirm_result(token,mid,request_id,series=(index,gid))
    def confirm_result(self,token,mid,request_id,*,series=None):
        """Each authenticated role confirms its immutable candidate after the review interval.
        No timer, retry, lost response or duplicate vote can settle the rating alone.
        """
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if request_id!=t.request_id or not(l["host_ack"] and l["guest_ack"]):raise MatchError("confirmation ticket mismatch")
            if self._series(mid)!=(series is not None):raise MatchError("result protocol mismatch")
            if series is not None:
                index,gid=series
                if type(index)!=int or index<0 or type(gid)!=str:raise MatchError("invalid game")
                if index<self._index(mid):return m["state"]
                if index!=self._index(mid) or not self.one("SELECT 1 FROM battle_starts WHERE match_id=? AND role=? AND game_id=?",(mid,r,gid)):
                    raise MatchError("game mismatch")
            own=self.one("SELECT 1 FROM observed_candidates WHERE match_id=? AND role=?",(mid,r))
            if not own:raise MatchError("missing own candidate")
            if m["state"]!="playing":return m["state"]
            review=self.one("SELECT ready_at FROM result_review WHERE match_id=?",(mid,))
            if not review or now<review["ready_at"]:raise MatchError("result still under review")
            rows={x["role"]:json.loads(x["evidence"]) for x in self.db.execute("SELECT role,evidence FROM observed_candidates WHERE match_id=?",(mid,))}
            if set(rows)!={"host","guest"} or compare_candidates(rows["host"],rows["guest"])!="matching_candidates_unverified":
                self.flag(mid,"candidate_disagreement",now);self._close(mid,"disputed","review",now);return "disputed"
            if self.one("SELECT 1 FROM desync_reports WHERE match_id=?",(mid,)):
                self._close(mid,"disputed","desync_reported",now);return "disputed"
            self.db.execute("INSERT OR IGNORE INTO result_confirmations VALUES(?,?,?)",(mid,r,now))
            if self.one("SELECT count(*) n FROM result_confirmations WHERE match_id=?",(mid,))["n"]!=2:return "playing"
            return self._settle(m,rows,now,series)
    def _settle(self,m,rows,now,series=None):
        mid=m["id"]
        if m["mode"]=="ranked" and not self.rating_guard(m):
            self.flag(mid,"rating_baseline_or_active_mismatch",now)
            self._close(mid,"disputed","rating_integrity_mismatch",now);return "disputed"
        # Keep the ticket and transport active. Archive a distinct game in this transaction.
        if series is not None:
            parent=mid
            mid=uuid.uuid4().hex
            self.db.execute("""INSERT INTO matches(id,mode,region,build,host,guest,host_rating,guest_rating,state,host_accept,guest_accept,host_start,guest_start,created,deadline)
                SELECT ?,mode,region,build,host,guest,host_rating,guest_rating,state,host_accept,guest_accept,host_start,guest_start,created,deadline FROM matches WHERE id=?""",(mid,parent))
            self.db.execute("INSERT INTO series_games VALUES(?,?,?)",(parent,series[0],mid))
            for table in ("battle_starts","observed_candidates","result_review","result_confirmations","trial_start_times","integrity_flags"):
                self.db.execute(f"UPDATE {table} SET match_id=? WHERE match_id=?",(mid,parent))
        start_time=self.one("SELECT started FROM trial_start_times WHERE match_id=?",(mid,))
        if start_time and now-start_time["started"]<10:self.flag(mid,"short_observed_match",now)
        if m["mode"]=="ranked":
            recent=self.one("""SELECT count(*) n FROM matches WHERE state='complete' AND mode='ranked' AND completed>=?
                AND ((host=? AND guest=?) OR (host=? AND guest=?))""",(now-3600,m["host"],m["guest"],m["guest"],m["host"]))
            if recent["n"]>=5:self.flag(mid,"repeated_ranked_pair",now)
        host_won=rows["host"]["own_rounds"]==2
        hd=elo_delta(m["host_rating"],m["guest_rating"],host_won) if m["mode"]=="ranked" else 0
        if m["mode"]=="ranked":
            self.db.execute("INSERT INTO trial_rating_events VALUES(?,?,?,?,?)",(mid,m["host_rating"],m["guest_rating"],hd,-hd))
            for pid,delta,won in ((m["host"],hd,host_won),(m["guest"],-hd,not host_won)):
                self.db.execute("UPDATE players SET rating=rating+?,wins=wins+?,losses=losses+? WHERE id=?",(delta,int(won),int(not won),pid))
        self.db.execute("UPDATE matches SET winner=?,host_delta=?,guest_delta=? WHERE id=?",(m["host"] if host_won else m["guest"],hd,-hd,mid))
        self._close(mid,"complete","matching_candidates_unverified",now)
        if series is not None:
            self.db.execute("UPDATE matches SET host_rating=host_rating+?,guest_rating=guest_rating-?,created=?,deadline=? WHERE id=?",(hd,hd,now,now+1800,parent))
            return "playing"
        return "complete"
    def stop(self,token,mid):
        with self.tx():
            self._expire(self.clock());m,l,r,t,_=self._context(token,mid)
            # Preserve a submitted candidate until peer reports or the match expires.
            if m["state"]=="playing" and self.one("SELECT 1 FROM observed_candidates WHERE match_id=? AND role=?",(mid,r)):return
            if m["state"] in ("offered","ready","playing"):self._close(mid,"cancelled","test_stopped",self.clock())
    def _pending(self,pid,now):
        return self.one("""SELECT r.*,m.host,m.guest,m.mode FROM rematch_requests r JOIN matches m ON m.id=r.parent
            WHERE r.cancelled=0 AND r.child IS NULL AND r.expires>? AND ((m.host=? AND r.host_vote=1) OR (m.guest=? AND r.guest_vote=1)) ORDER BY r.expires DESC LIMIT 1""",(now,pid,pid))
    def rematch_vote(self,token,mid):
        with self.tx():
            now=self.clock();self._expire(now);m,l,r,t,_=self._context(token,mid)
            if m["state"]!="complete" and m["reason"]!="series_end" and not(m["state"]=="disputed" and m["reason"] in ("desync_reported","game_interrupted")):raise MatchError("match not eligible for retry")
            for player in (m["host"],m["guest"]):
                latest=self.one("SELECT id FROM matches WHERE host=? OR guest=? ORDER BY created DESC,id DESC LIMIT 1",(player,player))
                if not latest or latest["id"]!=mid:raise MatchError("only latest completed match eligible")
            pid=self.auth(token)["id"]
            if self._pending(pid,now) and self._pending(pid,now)["parent"]!=mid:raise MatchError("another request pending")
            if self.one("SELECT 1 FROM active WHERE player_id IN (?,?)",(m["host"],m["guest"])) or self.one("SELECT 1 FROM queue WHERE player_id IN (?,?)",(m["host"],m["guest"])):raise MatchError("player already busy")
            self.db.execute("INSERT OR IGNORE INTO rematch_requests(parent,expires) VALUES(?,?)",(mid,now+(RECOVERY_TTL if m["reason"] in ("desync_reported","game_interrupted") else REMATCH_TTL)))
            rr=self.one("SELECT * FROM rematch_requests WHERE parent=?",(mid,))
            if rr["cancelled"] or rr["child"] or rr["expires"]<=now:raise MatchError("rematch no longer available")
            self.db.execute(f"UPDATE rematch_requests SET {r}_vote=1 WHERE parent=?",(mid,))
            other="guest" if r=="host" else "host"
            if m["reason"] in ("desync_reported","game_interrupted") and not rr[r+"_vote"] and rr[other+"_vote"]:
                self.db.execute("UPDATE rematch_requests SET expires=max(expires,?) WHERE parent=?",(now+REMATCH_TTL,mid))
    def rematch_cancel(self,token,mid):
        with self.tx():
            m,l,r,t,_=self._context(token,mid)
            row=self.one("SELECT * FROM rematch_requests WHERE parent=?",(mid,))
            if not row or row["child"]:raise MatchError("no cancellable rematch")
            self.db.execute("UPDATE rematch_requests SET cancelled=1 WHERE parent=?",(mid,))
    def rematch_depart(self,token,mid):
        # Clean exit withdraws readiness, not the retry vote. Hard crashes expire via ARRIVAL_TTL.
        with self.tx():
            m,l,r,t,_=self._context(token,mid)
            row=self.one("SELECT child FROM rematch_requests WHERE parent=?",(mid,))
            if row and not row["child"]:
                self.db.execute("DELETE FROM rematch_presence WHERE parent=? AND role=?",(mid,r))
                self.db.execute(f"UPDATE rematch_requests SET {r}_arrived=0 WHERE parent=?",(mid,))
    def rematch_resume(self,token):
        # Invoked only by a fresh bridge; no native request replay. Both must arrive.
        with self.tx():
            now=self.clock();self._expire(now);pid=self.auth(token)["id"]
            active=self.one("SELECT match_id FROM active WHERE player_id=?",(pid,))
            if active:
                m=self._access(pid,active["match_id"])
                if m["state"]=="offered" and self.one("SELECT 1 FROM rematch_requests WHERE child=?",(m["id"],)):return self._view(pid,m)
                return {"state":"idle"}
            row=self._pending(pid,now)
            if not row:return {"state":"idle"}
            r="host" if row["host"]==pid else "guest"
            self.db.execute(f"UPDATE rematch_requests SET {r}_arrived=1 WHERE parent=?",(row["parent"],))
            self.db.execute("INSERT INTO rematch_presence VALUES(?,?,?) ON CONFLICT(parent,role) DO UPDATE SET seen=excluded.seen",(row["parent"],r,now))
            row=self.one("SELECT * FROM rematch_requests WHERE parent=?",(row["parent"],))
            m=self._access(pid,row["parent"])
            if not all(row[k] for k in ("host_vote","guest_vote","host_arrived","guest_arrived")) or self.one("SELECT count(*) n FROM rematch_presence WHERE parent=? AND seen>=?",(row["parent"],now-ARRIVAL_TTL))["n"]!=2:return {"state":"waiting_rematch","id":row["parent"],"mode":m["mode"]}
            if self.one("SELECT 1 FROM active WHERE player_id IN (?,?)",(m["host"],m["guest"])) or self.one("SELECT 1 FROM queue WHERE player_id IN (?,?)",(m["host"],m["guest"])):
                self.db.execute("UPDATE rematch_requests SET cancelled=1 WHERE parent=?",(row["parent"],));return {"state":"idle"}
            mid=uuid.uuid4().hex;hr=self.one("SELECT rating FROM players WHERE id=?",(m["host"],))["rating"];gr=self.one("SELECT rating FROM players WHERE id=?",(m["guest"],))["rating"]
            self.db.execute("INSERT INTO matches(id,mode,region,build,host,guest,host_rating,guest_rating,state,created,deadline) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(mid,m["mode"],m["region"],m["build"],m["host"],m["guest"],hr,gr,"offered",now,now+OFFER_TTL))
            self.db.executemany("INSERT INTO active VALUES(?,?)",[(m["host"],mid),(m["guest"],mid)])
            self.db.execute("INSERT INTO test_links(match_id,probe_key,host_request,guest_request) VALUES(?,?,?,?)",(mid,secrets.token_hex(32),uuid.uuid4().hex,uuid.uuid4().hex))
            self.db.execute("UPDATE rematch_requests SET child=? WHERE parent=?",(mid,row["parent"]))
            return self._view(pid,self._access(pid,mid))
    def dashboard(self,token):
        from .engine import CHARS
        with self.tx():
            pid=self.auth(token)["id"]
            self._expire(self.clock())
            top=[dict(r) for r in self.db.execute("SELECT name,rating,wins,losses FROM players ORDER BY rating DESC,wins DESC,id LIMIT 24")]
            me=self.profile(token)
            hist=[]
            for m in self.db.execute("""SELECT m.*,p.name opponent,c.evidence FROM matches m JOIN players p ON p.id=CASE WHEN m.host=? THEN m.guest ELSE m.host END
              LEFT JOIN observed_candidates c ON c.match_id=m.id AND c.role=CASE WHEN m.host=? THEN 'host' ELSE 'guest' END
              WHERE (m.host=? OR m.guest=?) AND NOT (EXISTS(SELECT 1 FROM series_games sg WHERE sg.parent=m.id)
              AND NOT EXISTS(SELECT 1 FROM battle_starts bs WHERE bs.match_id=m.id)) AND m.state IN ('complete','disputed','cancelled','expired') ORDER BY m.created DESC,m.id DESC LIMIT 24""",(pid,pid,pid,pid)):
                role="host" if m["host"]==pid else "guest"
                ev=json.loads(m["evidence"]) if m["evidence"] else {}
                hist.append(dict(mode=m["mode"],state=m["state"],reason=m["reason"],opponent=m["opponent"],result=("win" if m["winner"]==pid else "loss") if m["state"]=="complete" and m["winner"] else None,
                    score_own=ev.get("own_rounds"),score_peer=ev.get("opponent_rounds"),character=CHARS[ev["own_character"]] if ev else None,
                    delta=m[role+"_delta"] if m["state"]=="complete" else None,created=m["created"]))
            pairs={}
            counts=[{"id":i,"name":n,"ranked_wins":0,"ranked_losses":0,"free_wins":0,"free_losses":0} for i,n in enumerate(CHARS)]
            # Only completed concordant candidates; no aborted/duplicate counts.
            for m in self.db.execute("""SELECT m.mode,m.winner,c.evidence FROM matches m JOIN observed_candidates c ON c.match_id=m.id
              AND c.role=CASE WHEN m.host=? THEN 'host' ELSE 'guest' END WHERE (m.host=? OR m.guest=?) AND m.state='complete' AND m.winner IS NOT NULL""",(pid,pid,pid)):
                ev=json.loads(m["evidence"]);counts[ev["own_character"]][m["mode"]+("_wins" if m["winner"]==pid else "_losses")]+=1
                pair=pairs.setdefault((ev["own_character"],ev["opponent_character"]),[0,0,0,0])
                pair[(0 if m["mode"]=="ranked" else 2)+(0 if m["winner"]==pid else 1)]+=1
            for c in counts:
                for mode in ("ranked","free"):
                    n=c[mode+"_wins"]+c[mode+"_losses"]
                    c[mode+"_rate"]=round(100*c[mode+"_wins"]/n,1) if n else None
            return {"trial_only":True,"me":{k:me[k] for k in ("name","rating","wins","losses")},"ranking":top,"history":hist,"characters":counts,"matchups":[[a,b,*row] for (a,b),row in sorted(pairs.items())]}
    def details(self,token,mid):
        d=super().details(token,mid)
        with self.tx():
            m=self._access(self.auth(token)["id"],mid)
            d["series_index"]=self._index(mid)
            d["series_enabled"]=self._series(mid)
            d["state"]=m["state"];d["deadline"]=m["deadline"]
            if m["reason"]=="series_end":
                m=self.one("SELECT m.* FROM matches m JOIN series_games g ON m.id=g.child WHERE g.parent=? ORDER BY g.idx DESC LIMIT 1",(mid,))
                d["state"]="complete"
            d["reason"]=m["reason"]
            pid=self.auth(token)["id"];role=d["ticket"]["role"];other="guest" if role=="host" else "host"
            d["connected"]=self.one("SELECT count(*) n FROM battle_starts WHERE match_id=?",(mid,))["n"]==2 and m["reason"]!="battle_identity_mismatch"
            d["rating_before"]=m[role+"_rating"];d["rating_delta"]=m[role+"_delta"]
            d["rating_after"]=d["rating_before"]+d["rating_delta"] if d["rating_delta"] is not None else None
            d["result"]="win" if m["winner"]==pid else "loss" if m["winner"] else None
            row=self.one("SELECT evidence FROM observed_candidates WHERE match_id=? AND role=?",(m["id"],role))
            d["score"]=json.loads(row["evidence"]) if row else None
            rm=self.one("SELECT * FROM rematch_requests WHERE parent=?",(mid,))
            d["rematch"]="available" if (m["state"]=="complete" or (m["state"]=="disputed" and m["reason"] in ("desync_reported","game_interrupted"))) and not rm else "unavailable"
            if rm and not rm["cancelled"] and not rm["child"] and self.clock()<rm["expires"]:
                d["rematch"]="restart" if rm[role+"_vote"] and rm[other+"_vote"] else "waiting" if rm[role+"_vote"] else "invited"
            d["rematch_remaining"]=max(0,int(rm["expires"]-self.clock())) if rm and d["rematch"] in ("waiting","invited","restart") else 0
            d["desync_source"]="giuroll_suspected" if m["reason"]=="desync_reported" and self.one("SELECT 1 FROM integrity_flags WHERE match_id=? AND code IN ('giuroll_desync_suspected_host','giuroll_desync_suspected_guest')",(mid,)) else "manual" if m["reason"]=="desync_reported" else "none"
            # v1.0.10: authenticated, read-only receipts. No new storage or rating writes.
            own=self.one("SELECT evidence FROM observed_candidates WHERE match_id=? AND role=?",(mid,role))
            d["own_candidate_sha256"]=hashlib.sha256(own["evidence"].encode("utf8")).hexdigest() if own else None
            prior=self.one("""SELECT m.*,g.idx FROM series_games g JOIN matches m ON m.id=g.child
                WHERE g.parent=? AND m.state='complete' AND m.winner IS NOT NULL ORDER BY g.idx DESC LIMIT 1""",(mid,))
            # Only confirmed child results, never a pending candidate.
            d["last_settled"]=None
            if prior:
                ev=self.one("SELECT evidence FROM observed_candidates WHERE match_id=? AND role=?",(prior["id"],role))
                if ev and prior[role+"_delta"] is not None:
                    score=json.loads(ev["evidence"])
                    d["last_settled"]={"index":prior["idx"],"result":"win" if prior["winner"]==pid else "loss",
                        "own_rounds":score["own_rounds"],"opponent_rounds":score["opponent_rounds"],
                        "rating_before":prior[role+"_rating"],"rating_after":prior[role+"_rating"]+prior[role+"_delta"],
                        "rating_delta":prior[role+"_delta"]}
            me=self.one("SELECT rating,wins,losses FROM players WHERE id=?",(pid,))
            d["rank_stats"]={k:me[k] for k in ("rating","wins","losses")}
            d["candidate_count"]=self.one("SELECT count(*) n FROM observed_candidates WHERE match_id=?",(mid,))["n"]
            review=self.one("SELECT ready_at FROM result_review WHERE match_id=?",(mid,))
            votes=self.db.execute("SELECT role FROM result_confirmations WHERE match_id=?",(mid,)).fetchall()
            d["result_confirmation_count"]=len(votes)
            d["own_result_confirmed"]=any(v["role"]==role for v in votes)
            d["result_review_remaining"]=max(0,math.ceil(review["ready_at"]-self.clock())) if review and m["state"]=="playing" else 0
            d["result_confirm_ready"]=bool(review and m["state"]=="playing" and self.clock()>=review["ready_at"])
            d["opponent_rating"]=m[other+"_rating"]
            d["result_protocol"]=2
            return d

METHODS={"series_choice":4,"host_check":0,"join_network":5,"join_friend":1,"join_with_preferences":2,"series_confirm":4,"series_end":3,"series_depart":3,"join_v2":1,"rematch_resume_v2":0,"confirm_result":2,"report_game_exit":2,"rematch_depart":1,"report_giuroll_desync":2,"report_desync":2,"transport_ready":3,"route_reprobe":1,"route_preference":2,"route_accept":2,"route_probe":3,"route_report":2,"route_fallback":1,"profile":0,"poll":0,"cancel_queue":0,"details":1,"echo_ready":1,"submit_probe":2,"respond":2,"reserve":1,"native_ack":2,"host_observed":2,"abort":1,"stop":1,"candidate":2,"battle_start":2,"abort_observed":2,"rematch_vote":1,"rematch_cancel":1,"dashboard":0}
def make_server(folder,host,port,cert,key,*,lobby_class=LanLobby,internet=False,oauth=None,activity=None):
    if internet:
        import ipaddress
        ipaddress.IPv4Address(host)
    else:private_ipv4(host)
    port_number(port)
    folder=Path(folder).resolve()
    with lobby_class(folder):pass
    attempts={}
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def setup(self):
            self.request.settimeout(5)
            super().setup()
        def reply(self,status,value):
            raw=json.dumps(value,ensure_ascii=False).encode("utf-8")
            self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(raw)
        def do_GET(self):
            from urllib.parse import urlsplit,parse_qs
            u=urlsplit(self.path)
            if not internet or not oauth or u.path!="/v1/discord/callback" or len(self.path)>4096:
                self.reply(404,{"error":"not found"});return
            try:
                q=parse_qs(u.query,max_num_fields=8)
                if len(q.get("state",[]))!=1 or len(q.get("code",[]))>1:raise MatchError("invalid callback")
                ok=oauth.callback(q["state"][0],q.get("code",[None])[0])
                self.reply(200 if ok else 400,{"message":"Discord verification complete. Return to SokuRank." if ok else "Discord verification failed. Return to SokuRank."})
            except Exception:self.reply(400,{"error":"callback rejected"})
        def do_POST(self):
            if self.path!="/v1/test" and not(internet and self.path in ("/v1/login","/v1/discord/start","/v1/discord/poll")):self.reply(404,{"error":"not found"});return
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 1<=n<=8192:raise MatchError("invalid body size")
                req=json.loads(self.rfile.read(n))
                if self.path.startswith("/v1/discord/"):
                    if not oauth:raise MatchError("Discord disabled")
                    if self.path=="/v1/discord/start" and req=={}:result=oauth.start(self.client_address[0])
                    elif self.path=="/v1/discord/poll" and isinstance(req,dict) and set(req)=={"poll"}:
                        with lobby_class(folder) as lobby:result=oauth.poll(req["poll"],lobby.login_discord)
                    else:raise MatchError("invalid OAuth request")
                    self.reply(200,{"result":result});return
                if self.path=="/v1/login":
                    now=time.monotonic();ip=self.client_address[0]
                    for k,v in list(attempts.items()):
                        if now-v[0]>60:attempts.pop(k,None)
                    if ip not in attempts and len(attempts)>=1024:raise MatchError("login busy")
                    stamp,count=attempts.get(ip,(now,0))
                    if count>=6:raise MatchError("login rate restricted")
                    attempts[ip]=(stamp,count+1)
                    if not isinstance(req,dict) or set(req)!={"username","password"}:raise MatchError("login format")
                    with lobby_class(folder) as lobby:result=lobby.login(req["username"],req["password"])
                    if activity:activity(result["id"])
                    self.reply(200,{"result":result});return
                if not isinstance(req,dict) or set(req)!={"method","token","args"}:raise MatchError("invalid request")
                method,token,args=req["method"],req["token"],req["args"]
                if type(method) is not str or method not in METHODS or (internet and method=="submit_probe") or (not internet and method in ("route_report","route_fallback","route_probe","route_accept","route_preference","route_reprobe")) or not isinstance(args,list) or len(args)!=METHODS[method]:raise MatchError("invalid method")
                with lobby_class(folder) as lobby:
                    pid=lobby.auth(token)["id"]
                    if activity:activity(pid)
                    if not internet and lobby.endpoint_ip(pid)!=self.client_address[0]:raise MatchError("account address mismatch")
                    if method=="submit_probe":args[1]=ProbeResult(**args[1])
                    if method=="route_probe":args[2]=ProbeResult(**args[2])
                    if internet and method=="respond" and args[1] is not False:raise MatchError("use route_accept")
                    handler={"join_v2":"join","rematch_resume_v2":"rematch_resume"}.get(method,method)
                    result=getattr(lobby,handler)(token,*args)
                    if method=="reserve" and result:result=[asdict(result[0]),asdict(result[1])]
                self.reply(200,{"result":result})
            except (ValueError,TypeError,KeyError,OverflowError):self.reply(400,{"error":"request rejected"})
            except Exception:self.reply(500,{"error":"coordinator failure"})
    class Server(http.server.HTTPServer):
        def get_request(self):
            s,addr=super().get_request();s.settimeout(5)
            try:return context.wrap_socket(s,server_side=True),addr
            except BaseException:s.close();raise
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.minimum_version=ssl.TLSVersion.TLSv1_2;context.load_cert_chain(cert,key)
    return Server((host,port),Handler)

class ClientVersionMismatch(MatchError):pass

class CoordinatorUnavailable(OSError):
    def __init__(self,method):
        super().__init__("coordinator unavailable")
        self.retry_safe=method in ("series_choice","series_confirm","series_end","series_depart","details","poll","profile","dashboard","battle_start","candidate","confirm_result","reserve","native_ack","host_observed","report_game_exit","report_giuroll_desync","rematch_resume","rematch_resume_v2","transport_ready","route_preference","route_report","route_fallback","echo_ready","route_probe","route_reprobe")
class LanClient:
    def __init__(self,cfg):
        self.cfg=cfg;private_ipv4(cfg["server_ip"]);private_ipv4(cfg["local_ip"]);port_number(cfg["server_port"])
        self.context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);self.context.minimum_version=ssl.TLSVersion.TLSv1_2
        self.context.load_verify_locations(cafile=cfg["ca_file"])
    def join(self,token,mode):
        return self.call("join_v2",token,(mode,))
    def rematch_resume(self,token):
        return self.call("rematch_resume_v2",token,())
    def __getattr__(self,name):
        if name not in METHODS:raise AttributeError(name)
        return lambda token,*args:self.call(name,token,args)
    def call(self,name,token,args):
        if name=="submit_probe":args=(args[0],asdict(args[1]))
        if name=="route_probe":
            result=args[2]
            if "relay_ip" in self.cfg:
                try:result=replace(result,measured_at=self.server_clock.to_server(result.measured_at))
                except ValueError as exc:raise MatchError("server clock unavailable") from exc
            args=(args[0],args[1],asdict(result))
        conn=http.client.HTTPSConnection(self.cfg["server_ip"],self.cfg["server_port"],context=self.context,timeout=5,source_address=None if "relay_ip" in self.cfg else (self.cfg["local_ip"],0))
        try:
            data=json.dumps({"method":name,"token":token,"args":args}).encode("utf-8")
            from . import __version__
            conn.request("POST","/v1/test",data,{"Content-Type":"application/json","X-SokuMatch-Version":__version__})
            resp=conn.getresponse();raw=resp.read(65537)
            if "relay_ip" in self.cfg:self.server_clock.observe(resp.getheader("Date"))
            if resp.status==409:
                try:problem=json.loads(raw)
                except (ValueError,TypeError):problem={}
                if problem.get("error")=="version_mismatch":raise ClientVersionMismatch("update required")
            if resp.status==423 and json.loads(raw).get("error")=="ranked_temporarily_closed":raise MatchError("ranked_temporarily_closed")
            if resp.status==503 and json.loads(raw).get("error")=="maintenance":raise MatchError("maintenance")
            if resp.status>=500:raise CoordinatorUnavailable(name)
            if resp.status!=200 or len(raw)>65536:raise MatchError("LAN coordinator rejected request")
            result=json.loads(raw)["result"]
            if "relay_ip" in self.cfg and name=="details" and isinstance(result.get("deadline"),(int,float)):
                try:result["deadline"]=self.server_clock.to_local(result["deadline"])-2
                except ValueError as exc:raise MatchError("server clock unavailable") from exc
            if name=="reserve" and result:
                probe=ProbeResult(**result[1])
                if "relay_ip" in self.cfg:
                    try:probe=replace(probe,measured_at=min(time.time(),self.server_clock.to_local(probe.measured_at)))
                    except ValueError as exc:raise MatchError("server clock unavailable") from exc
                return Ticket(**result[0]),probe
            return result
        except ssl.SSLCertVerificationError:raise
        except CoordinatorUnavailable:raise
        except (OSError,http.client.HTTPException) as exc:raise CoordinatorUnavailable(name) from exc
        finally:conn.close()
    def close(self):pass

def main():
    import argparse
    p=argparse.ArgumentParser(description="Private LAN trial ratings only; no external deployment")
    sub=p.add_subparsers(dest="cmd",required=True)
    i=sub.add_parser("init");i.add_argument("folder")
    a=sub.add_parser("player");a.add_argument("folder");a.add_argument("--name",required=True);a.add_argument("--ip",required=True);a.add_argument("--probe-port",type=int,required=True);a.add_argument("--game-port",type=int,default=10800);a.add_argument("--server-ip",required=True);a.add_argument("--server-port",type=int,default=8443);a.add_argument("--ca-file",required=True);a.add_argument("--out",required=True)
    s=sub.add_parser("serve");s.add_argument("folder");s.add_argument("--ip",required=True);s.add_argument("--port",type=int,default=8443);s.add_argument("--cert",required=True);s.add_argument("--key",required=True)
    x=p.parse_args()
    if x.cmd=="init":
        with LanLobby.initialize(x.folder):pass
    elif x.cmd=="player":
        private_ipv4(x.server_ip);port_number(x.server_port)
        with LanLobby(x.folder) as l:d=l.create_endpoint(x.name,x.probe_port,x.game_port,x.ip)
        d.update(server_ip=x.server_ip,server_port=x.server_port,ca_file=x.ca_file)
        with Path(x.out).open("x",encoding="utf-8") as f:json.dump(d,f,indent=2,ensure_ascii=False)
    else:
        with make_server(x.folder,x.ip,x.port,x.cert,x.key) as server:
            print("Private LAN test coordinator running. Ctrl+C to stop.")
            try:server.serve_forever()
            except KeyboardInterrupt:pass
if __name__=="__main__":main()
