"""Loopback-only integration lobby. Dedicated SQLite, no actual rating writes.
Native requests use explicit approvals, recorded probe results and an atomic claim.
"""
from dataclasses import asdict
from pathlib import Path
import json, math, secrets, uuid
from .matchmaking import LocalMatchmaking, MatchError, BUILD
from .connection import Ticket, profile
from .probe import ProbeResult, port_number

EXT="""
CREATE TABLE IF NOT EXISTS test_endpoints(
 player_id TEXT PRIMARY KEY REFERENCES players(id), probe_port INTEGER NOT NULL UNIQUE,
 game_port INTEGER NOT NULL, profile TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS test_links(
 match_id TEXT PRIMARY KEY REFERENCES matches(id), probe_key TEXT NOT NULL,
 host_request TEXT NOT NULL, guest_request TEXT NOT NULL,
 host_echo INTEGER NOT NULL DEFAULT 0, guest_echo INTEGER NOT NULL DEFAULT 0,
 host_probe TEXT, guest_probe TEXT, host_claim INTEGER NOT NULL DEFAULT 0,
 guest_claim INTEGER NOT NULL DEFAULT 0, host_ack INTEGER NOT NULL DEFAULT 0,
 guest_ack INTEGER NOT NULL DEFAULT 0, host_ready INTEGER NOT NULL DEFAULT 0);
"""
DBNAME="sokurank-integration-only.sqlite"
def validate_probe(r,ticket,now):
    if not isinstance(r,ProbeResult) or type(r.sent) is not int or type(r.received) is not int or not 3<=r.received<=r.sent<=10:
        return False
    if any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in (r.median_ms,r.max_ms,r.jitter_ms,r.loss_pct,r.measured_at)):return False
    return (r.max_ms>=r.median_ms and r.loss_pct==round(100*(r.sent-r.received)/r.sent,1) and r.loss_pct<=40 and
        (r.host,r.port)==(ticket.peer_ip,ticket.peer_probe_port) and 0<=now-r.measured_at<=90)
class IntegrationLobby(LocalMatchmaking):
    def __init__(self,folder,clock=None):
        import time
        folder=Path(folder).resolve()
        if not (folder/"INTEGRATION_ONLY").is_file():raise MatchError("initialize dedicated test lobby")
        super().__init__(folder/DBNAME,clock or time.time)
        self.db.executescript(EXT)
    def report_simulated(self,*args,**kwargs):raise MatchError("no rating changes allowed")
    def acknowledge(self,*args,**kwargs):raise MatchError("use native dispatch acknowledgment")
    @classmethod
    def initialize(cls,folder):
        folder=Path(folder).resolve()
        folder.mkdir(parents=True,exist_ok=False)
        (folder/"INTEGRATION_ONLY").write_text("Loopback test only\n",encoding="ascii")
        return cls(folder)
    def create_endpoint(self,name,probe_port,game_port):
        profile(name);port_number(probe_port);port_number(game_port)
        if probe_port==game_port:raise MatchError("probe port differs from game port")
        import hashlib
        with self.tx():
            if self.one("SELECT 1 FROM test_endpoints WHERE probe_port=? OR game_port=?",(game_port,probe_port)):
                raise MatchError("probe/game port overlap")
            pid=uuid.uuid4().hex;token=secrets.token_urlsafe(32)
            self.db.execute("INSERT INTO players(id,name,token_hash) VALUES(?,?,?)",(pid,name,hashlib.sha256(token.encode()).hexdigest()))
            self.db.execute("INSERT INTO test_endpoints VALUES(?,?,?,?)",(pid,probe_port,game_port,name))
        return {"id":pid,"name":name,"token":token,"lobby":str(self.path.parent)}
    def create_player(self,*args,**kwargs):raise MatchError("use create_endpoint")
    def _pair(self,pid,now):
        # Same rank/free matching algorithm; pairing requires usable test endpoint.
        if not self.one("SELECT 1 FROM test_endpoints WHERE player_id=?",(pid,)):return
        super()._pair(pid,now)
        active=self.one("SELECT match_id FROM active WHERE player_id=?",(pid,))
        if active and not self.one("SELECT 1 FROM test_links WHERE match_id=?",(active["match_id"],)):
            self.db.execute("INSERT INTO test_links(match_id,probe_key,host_request,guest_request) VALUES(?,?,?,?)",
                (active["match_id"],secrets.token_hex(32),uuid.uuid4().hex,uuid.uuid4().hex))
    def endpoint_ip(self,player_id):return "127.0.0.1"
    def _context(self,token,mid):
        pid=self.auth(token)["id"];m=self._access(pid,mid)
        link=self.one("SELECT * FROM test_links WHERE match_id=?",(mid,))
        if not link:raise MatchError("no test link")
        role="host" if pid==m["host"] else "guest";other="guest" if role=="host" else "host"
        own=self.one("SELECT * FROM test_endpoints WHERE player_id=?",(pid,))
        peer=self.one("SELECT * FROM test_endpoints WHERE player_id=?",(m[other],))
        host=own if role=="host" else peer
        ticket=Ticket(mid,link[role+"_request"],role,self.endpoint_ip(host["player_id"]),host["game_port"],self.endpoint_ip(peer["player_id"]),peer["probe_port"],own["profile"],peer["profile"])
        return m,link,role,ticket,own
    def details(self,token,mid):
        with self.tx():
            self._expire(self.clock());m,l,r,t,e=self._context(token,mid)
            return {"state":m["state"],"mode":m["mode"],"ticket":asdict(t),"local_probe_port":e["probe_port"],"local_ip":self.endpoint_ip(e["player_id"]),
                "probe_key":l["probe_key"],"both_echo":bool(l["host_echo"] and l["guest_echo"]),
                "both_probed":bool(l["host_probe"] and l["guest_probe"]),"accepted":bool(m[r+"_accept"]),
                "other_accepted":bool(m[("guest" if r=="host" else "host")+"_accept"]),
                "host_ready":bool(l["host_ready"]),"claimed":bool(l[r+"_claim"]),"acked":bool(l[r+"_ack"]),
                "deadline":m["deadline"]}
    def echo_ready(self,token,mid):
        with self.tx():
            self._expire(self.clock());m,l,r,_,_=self._context(token,mid)
            if m["state"]!="offered":raise MatchError("not offered")
            self.db.execute(f"UPDATE test_links SET {r}_echo=1 WHERE match_id=?",(mid,))
    def submit_probe(self,token,mid,result):
        with self.tx():
            self._expire(self.clock());m,l,r,t,_=self._context(token,mid)
            if m["state"]!="offered" or not(l["host_echo"] and l["guest_echo"]) or m[r+"_accept"]:raise MatchError("probe not allowed")
            if not validate_probe(result,t,self.clock()):raise MatchError("probe failed")
            self.db.execute(f"UPDATE test_links SET {r}_probe=? WHERE match_id=?",(json.dumps(asdict(result)),mid))
    def _both_valid(self,token,mid):
        m,l,r,t,e=self._context(token,mid)
        other="guest" if r=="host" else "host"
        peer_ticket=Ticket(mid,l[other+"_request"],other,t.host_ip,t.game_port,self.endpoint_ip(e["player_id"]),e["probe_port"],t.opponent_profile,t.self_profile)
        try:return validate_probe(ProbeResult(**json.loads(l[r+"_probe"])),t,self.clock()) and validate_probe(ProbeResult(**json.loads(l[other+"_probe"])),peer_ticket,self.clock())
        except (TypeError,ValueError):return False
    def respond(self,token,mid,accept):
        if type(accept) is not bool:raise MatchError("invalid acceptance")
        now=self.clock()
        with self.tx():
            self._expire(now);m,l,r,_,_=self._context(token,mid)
            if m["state"]!="offered":raise MatchError("not offered")
            if not accept:self._close(mid,"cancelled","declined",now)
            else:
                if not self._both_valid(token,mid):raise MatchError("both fresh probes required")
                self.db.execute(f"UPDATE matches SET {r}_accept=1 WHERE id=?",(mid,))
                if self.one("SELECT host_accept AND guest_accept ok FROM matches WHERE id=?",(mid,))["ok"]:
                    self.db.execute("UPDATE matches SET state='ready',deadline=? WHERE id=?",(now+60,mid))
    def reserve(self,token,mid):
        with self.tx():
            self._expire(self.clock());m,l,r,t,_=self._context(token,mid)
            if m["state"]!="ready" or not self._both_valid(token,mid) or not(m["host_accept"] and m["guest_accept"]):return None
            if l[r+"_claim"] or (r=="guest" and not l["host_ready"]):return None
            self.db.execute(f"UPDATE test_links SET {r}_claim=1 WHERE match_id=?",(mid,))
            return t,ProbeResult(**json.loads(l[r+"_probe"]))
    def native_ack(self,token,mid,ack):
        with self.tx():
            self._expire(self.clock());m,l,r,_,_=self._context(token,mid)
            if m["state"]!="ready" or not l[r+"_claim"]:raise MatchError("no active claim")
            if ack!="dispatched":self._close(mid,"cancelled","native_rejected",self.clock());return
            self.db.execute(f"UPDATE test_links SET {r}_ack=1 WHERE match_id=?",(mid,))
            if self.one("SELECT host_ack AND guest_ack ok FROM test_links WHERE match_id=?",(mid,))["ok"]:
                self.db.execute("UPDATE matches SET state='playing',deadline=? WHERE id=?",(self.clock()+1800,mid))
    def confirm_host_ready(self,token,mid):
        with self.tx():
            self._expire(self.clock());m,l,r,_,_=self._context(token,mid)
            if r!="host" or not l["host_ack"] or m["state"]!="ready":raise MatchError("host native dispatch required")
            self.db.execute("UPDATE test_links SET host_ready=1 WHERE match_id=?",(mid,))
    def abort(self,token,mid):
        with self.tx():
            self._expire(self.clock());m,l,r,_,_=self._context(token,mid)
            if m["state"]=="offered" or (m["state"]=="ready" and not(l["host_claim"] or l["guest_claim"])):
                self._close(mid,"cancelled","cancelled_before_dispatch",self.clock())
            else:raise MatchError("dispatch already claimed; stop test game manually")
    def stop(self,token,mid):
        # Termination/failure path. Cannot revoke already written native requests.
        with self.tx():
            self._expire(self.clock());m,l,r,_,_=self._context(token,mid)
            if m["state"] in ("offered","ready","playing"):self._close(mid,"cancelled","test_stopped",self.clock())
