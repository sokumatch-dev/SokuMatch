"""Isolated Internet trial coordinator. Explicitly started only; no deployment.
TLS login + expiring opaque session tokens, per-match role-specific UDP relay keys.
"""
from pathlib import Path
from dataclasses import asdict
import os,hashlib,hmac,http.client,ipaddress,json,re,secrets,ssl,time,uuid,threading,getpass
from .lan_lobby import LanLobby,LanClient,LAN_SCHEMA,make_server
from .integration import EXT,validate_probe
from .matchmaking import LocalMatchmaking,MatchError
from .connection import Ticket,profile
from .probe import ProbeResult,port_number
from .relay import Relay
DB="sokurank-internet-trial.sqlite"
SCHEMA="""
CREATE TABLE IF NOT EXISTS credentials(player_id TEXT PRIMARY KEY REFERENCES players(id),username TEXT NOT NULL UNIQUE,salt BLOB NOT NULL,password_hash BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,player_id TEXT NOT NULL REFERENCES players(id),expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS direct_routes(match_id TEXT PRIMARY KEY REFERENCES matches(id),direct_key BLOB NOT NULL,host_ok INTEGER,guest_ok INTEGER,fallback INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS route_preferences(match_id TEXT PRIMARY KEY REFERENCES matches(id),host_direct INTEGER,guest_direct INTEGER);
CREATE TABLE IF NOT EXISTS discord_links(discord_id TEXT PRIMARY KEY,player_id TEXT NOT NULL UNIQUE REFERENCES players(id));
CREATE TABLE IF NOT EXISTS relay_keys(match_id TEXT PRIMARY KEY REFERENCES matches(id),host_key BLOB NOT NULL,guest_key BLOB NOT NULL);
"""
def password_hash(password,salt):
    if not isinstance(password,str) or not 12<=len(password)<=128 or len(password.encode("utf-8"))>512:raise MatchError("invalid credentials")
    return hashlib.scrypt(password.encode("utf-8"),salt=salt,n=2**14,r=8,p=1,dklen=32)
def username_valid(name):
    return isinstance(name,str) and re.fullmatch(r"[a-zA-Z0-9_]{3,32}",name) is not None

class InternetLobby(LanLobby):
    def __init__(self,folder,clock=time.time):
        folder=Path(folder).resolve()
        if not (folder/"INTERNET_TRIAL_ONLY").is_file():raise MatchError("initialize isolated internet trial")
        LocalMatchmaking.__init__(self,folder/DB,clock)
        self.db.executescript(EXT+LAN_SCHEMA+SCHEMA)
    @classmethod
    def initialize(cls,folder):
        folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=False)
        (folder/"INTERNET_TRIAL_ONLY").write_text("Internet trial only; never production\n",encoding="ascii")
        return cls(folder)
    def create_endpoint(self,*args,**kwargs):raise MatchError("use account provisioning")
    def create_account(self,username,name,password,game_port=10800):
        if not username_valid(username):raise MatchError("invalid username")
        username=username.lower();profile(name);port_number(game_port)
        if 20000<=game_port<21000:raise MatchError("game port must differ from virtual measurement range")
        salt=secrets.token_bytes(16);hashed=password_hash(password,salt);pid=uuid.uuid4().hex
        with self.tx():
            if self.one("SELECT 1 FROM credentials WHERE username=?",(username,)) or self.one("SELECT 1 FROM players WHERE name=?",(name,)):raise MatchError("account exists")
            # Virtual measurement port is a label only, separate from local game-proxy port.
            probe=next((x for x in range(20000,21000) if x!=game_port and not self.one("SELECT 1 FROM test_endpoints WHERE probe_port=?",(x,))),None)
            if probe is None:raise MatchError("trial capacity reached")
            self.db.execute("INSERT INTO players(id,name,token_hash) VALUES(?,?,?)",(pid,name,secrets.token_hex(32)))
            self.db.execute("INSERT INTO credentials VALUES(?,?,?,?)",(pid,username,salt,hashed))
            self.db.execute("INSERT INTO test_endpoints VALUES(?,?,?,?)",(pid,probe,game_port,name))
    def login(self,username,password):
        if not username_valid(username):raise MatchError("invalid credentials")
        row=self.one("SELECT * FROM credentials WHERE username=?",(username.lower(),))
        digest=password_hash(password,row["salt"] if row else bytes(16))
        if not row or not hmac.compare_digest(digest,row["password_hash"]):raise MatchError("invalid credentials")
        return self.issue_session(row["player_id"])
    def link_discord(self,username,discord_id):
        from .discord_oauth import valid_id
        if not username_valid(username) or not valid_id(discord_id):raise MatchError("invalid link")
        with self.tx():
            row=self.one("SELECT player_id FROM credentials WHERE username=?",(username.lower(),))
            if not row or self.one("SELECT 1 FROM discord_links WHERE discord_id=? OR player_id=?",(discord_id,row["player_id"])):raise MatchError("account missing or already linked")
            self.db.execute("INSERT INTO discord_links VALUES(?,?)",(discord_id,row["player_id"]))
    def login_discord(self,discord_id):
        row=self.one("SELECT player_id FROM discord_links WHERE discord_id=?",(discord_id,))
        if not row:raise MatchError("Discord account not linked")
        return self.issue_session(row["player_id"])
    def issue_session(self,pid):
        token=secrets.token_urlsafe(32);now=self.clock()
        with self.tx():
            self._expire(now)
            # Don't replace a token from an active game, even with valid credentials.
            if self.one("SELECT 1 FROM active WHERE player_id=?",(pid,)) or self.one("SELECT 1 FROM queue WHERE player_id=?",(pid,)):raise MatchError("account already in match or queue")
            self.db.execute("DELETE FROM sessions WHERE expires<=? OR player_id=?",(now,pid))
            self.db.execute("INSERT INTO sessions VALUES(?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),pid,now+12*3600))
        p=self.one("SELECT id,name FROM players WHERE id=?",(pid,))
        return {"id":p["id"],"name":p["name"],"token":token,"local_ip":"127.0.0.1","expires_at":now+12*3600}
    def auth(self,token):
        if not isinstance(token,str) or not 16<=len(token)<=128:raise MatchError("invalid session")
        p=self.one("SELECT p.* FROM sessions s JOIN players p ON p.id=s.player_id WHERE s.token_hash=? AND s.expires>?",(hashlib.sha256(token.encode()).hexdigest(),self.clock()))
        if not p:raise MatchError("invalid or expired session")
        return p
    def endpoint_ip(self,pid):return "127.0.0.1"
    def _context(self,token,mid):
        m,l,r,t,own=super()._context(token,mid)
        # Host binds own configured game port; guest connects only to its own loopback proxy.
        t=Ticket(mid,t.request_id,r,"127.0.0.1",own["game_port"],"127.0.0.1",own["probe_port"],t.self_profile,t.opponent_profile)
        return m,l,r,t,own
    def _both_valid(self,token,mid):
        m,l,r,t,e=self._context(token,mid);other="guest" if r=="host" else "host"
        peer=self.one("SELECT * FROM test_endpoints WHERE player_id=?",(m[other],))
        pt=Ticket(mid,l[other+"_request"],other,"127.0.0.1",peer["game_port"],"127.0.0.1",peer["probe_port"],t.opponent_profile,t.self_profile)
        try:return validate_probe(ProbeResult(**json.loads(l[r+"_probe"])),t,self.clock()) and validate_probe(ProbeResult(**json.loads(l[other+"_probe"])),pt,self.clock())
        except (TypeError,ValueError):return False
    def details(self,token,mid):
        d=super().details(token,mid)
        with self.tx():
            m,l,r,t,e=self._context(token,mid)
            keys=self.one("SELECT * FROM relay_keys WHERE match_id=?",(mid,))
            if keys is None and m["state"] in ("offered","ready","playing"):
                self.db.execute("INSERT INTO relay_keys VALUES(?,?,?)",(mid,secrets.token_bytes(32),secrets.token_bytes(32)))
                keys=self.one("SELECT * FROM relay_keys WHERE match_id=?",(mid,))
            d.pop("probe_key",None);d["own_probed"]=bool(l[r+"_probe"])
            if keys and m["state"] in ("offered","ready","playing"):d["relay_key"]=keys[r+"_key"].hex()
            if keys and m["state"] in ("offered","ready","playing"):
                self.db.execute("INSERT OR IGNORE INTO direct_routes(match_id,direct_key) VALUES(?,?)",(mid,secrets.token_bytes(32)))
                direct=self.one("SELECT * FROM direct_routes WHERE match_id=?",(mid,))
                prefs=self.one("SELECT * FROM route_preferences WHERE match_id=?",(mid,))
                d["direct_allowed"]=bool(prefs and prefs["host_direct"]==1 and prefs["guest_direct"]==1)
                if prefs and prefs[r+"_direct"]==1:d["direct_key"]=direct["direct_key"].hex()
                d["route"]=self.route_value(direct)
            else:d["route"]="relay"
        return d
    @staticmethod
    def route_value(row):
        if row["fallback"]:return "relay"
        if row["host_ok"] is None or row["guest_ok"] is None:return "pending"
        return "direct" if row["host_ok"] and row["guest_ok"] else "relay"
    def route_preference(self,token,mid,allow_direct):
        if type(allow_direct) is not bool:raise MatchError("invalid route preference")
        with self.tx():
            self._expire(self.clock());m,l,r,t,e=self._context(token,mid)
            if m["state"]!="offered":raise MatchError("route preference unavailable")
            self.db.execute("INSERT OR IGNORE INTO route_preferences(match_id) VALUES(?)",(mid,))
            pref=self.one("SELECT * FROM route_preferences WHERE match_id=?",(mid,))
            col=r+"_direct"
            if pref[col] is not None and pref[col]!=int(allow_direct):raise MatchError("route preference locked for match")
            self.db.execute(f"UPDATE route_preferences SET {col}=? WHERE match_id=?",(int(allow_direct),mid))
    def route_report(self,token,mid,success):
        if type(success) is not bool:raise MatchError("invalid route report")
        with self.tx():
            m,l,r,t,e=self._context(token,mid)
            row=self.one("SELECT * FROM direct_routes WHERE match_id=?",(mid,))
            if m["state"]!="offered" or not row or not l["host_echo"] or not l["guest_echo"]:raise MatchError("route unavailable")
            prefs=self.one("SELECT * FROM route_preferences WHERE match_id=?",(mid,))
            if success and not(prefs and prefs["host_direct"]==1 and prefs["guest_direct"]==1):raise MatchError("direct not allowed")
            col=r+"_ok"
            if row[col] is not None and row[col]!=int(success):raise MatchError("route already reported")
            self.db.execute(f"UPDATE direct_routes SET {col}=? WHERE match_id=?",(int(success),mid))
    def route_fallback(self,token,mid):
        with self.tx():
            m,l,r,t,e=self._context(token,mid)
            if m["state"] not in ("offered","ready","playing"):raise MatchError("match inactive")
            row=self.one("SELECT * FROM direct_routes WHERE match_id=?",(mid,))
            if not row or self.route_value(row)!="direct":return
            self.db.execute("UPDATE direct_routes SET fallback=1 WHERE match_id=?",(mid,))
            if m["state"]=="offered":
                self.db.execute("UPDATE matches SET host_accept=0,guest_accept=0 WHERE id=?",(mid,))
                self.db.execute("UPDATE test_links SET host_probe=NULL,guest_probe=NULL WHERE match_id=?",(mid,))
    def route_reprobe(self,token,mid):
        with self.tx():
            self._expire(self.clock());m,l,r,t,e=self._context(token,mid)
            if m["state"]!="offered":return
            self.db.execute("UPDATE matches SET host_accept=0,guest_accept=0 WHERE id=?",(mid,))
            self.db.execute("UPDATE test_links SET host_probe=NULL,guest_probe=NULL WHERE match_id=?",(mid,))
    def route_probe(self,token,mid,route,result):
        with self.tx():
            self._expire(self.clock());m,l,r,t,_=self._context(token,mid)
            row=self.one("SELECT * FROM direct_routes WHERE match_id=?",(mid,))
            if not row or route not in ("direct","relay") or route!=self.route_value(row):raise MatchError("route changed")
            if m["state"]!="offered" or not(l["host_echo"] and l["guest_echo"]) or m[r+"_accept"] or not validate_probe(result,t,self.clock()):raise MatchError("probe failed")
            self.db.execute(f"UPDATE test_links SET {r}_probe=? WHERE match_id=?",(json.dumps(asdict(result)),mid))
    def route_accept(self,token,mid,route):
        now=self.clock()
        with self.tx():
            self._expire(now);m,l,r,_,_=self._context(token,mid)
            row=self.one("SELECT * FROM direct_routes WHERE match_id=?",(mid,))
            if m["state"]!="offered" or not row or route not in ("direct","relay") or route!=self.route_value(row) or not self._both_valid(token,mid):raise MatchError("fresh probes on selected route required")
            self.db.execute(f"UPDATE matches SET {r}_accept=1 WHERE id=?",(mid,))
            if self.one("SELECT host_accept AND guest_accept ok FROM matches WHERE id=?",(mid,))["ok"]:
                self.db.execute("UPDATE matches SET state='ready',deadline=? WHERE id=?",(now+60,mid))
    def relay_policy(self,mid):
        row=self.one("""SELECT m.state,m.deadline,m.host_accept,m.guest_accept,l.host_ready,l.guest_claim,k.host_key,k.guest_key
            FROM matches m JOIN test_links l ON l.match_id=m.id JOIN relay_keys k ON k.match_id=m.id WHERE m.id=?""",(mid,))
        if not row or row["state"] not in ("offered","ready","playing") or row["deadline"]<=self.clock():return None
        prefs=self.one("SELECT * FROM route_preferences WHERE match_id=?",(mid,))
        return {"direct":bool(prefs and prefs["host_direct"]==1 and prefs["guest_direct"]==1),b"H":row["host_key"],b"G":row["guest_key"],"game":bool(row["state"] in ("ready","playing") and row["host_accept"] and row["guest_accept"] and row["host_ready"] and row["guest_claim"])}
class InternetClient(LanClient):
    def __init__(self,cfg):
        from .server_clock import ServerClock
        self.server_clock=ServerClock();self.cfg=cfg;host=cfg["server_ip"]
        try:ipaddress.IPv4Address(host)
        except ValueError:
            if not isinstance(host,str) or len(host)>253 or not all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?",label) for label in host.split(".")):raise ValueError("invalid coordinator hostname")
        ipaddress.IPv4Address(cfg["relay_ip"])
        port_number(cfg["server_port"]);port_number(cfg["relay_port"])
        self.context=ssl.create_default_context(cafile=cfg.get("ca_file") or None);self.context.minimum_version=ssl.TLSVersion.TLSv1_2
    def oauth_call(self,path,body):
        conn=http.client.HTTPSConnection(self.cfg["server_ip"],self.cfg["server_port"],context=self.context,timeout=10)
        try:
            conn.request("POST",path,json.dumps(body).encode(),{"Content-Type":"application/json"})
            resp=conn.getresponse();raw=resp.read(8193)
            if resp.status!=200 or len(raw)>8192:raise MatchError("Discord login unavailable")
            return json.loads(raw)["result"]
        finally:conn.close()
    def discord_start(self):return self.oauth_call("/v1/discord/start",{})
    def discord_poll(self,poll):
        result=self.oauth_call("/v1/discord/poll",{"poll":poll})
        if result["status"]=="complete":result["session"]={**self.cfg,**result["session"]}
        return result
    def login(self,username,password):
        conn=http.client.HTTPSConnection(self.cfg["server_ip"],self.cfg["server_port"],context=self.context,timeout=5)
        try:
            conn.request("POST","/v1/login",json.dumps({"username":username,"password":password}).encode(),{"Content-Type":"application/json"})
            resp=conn.getresponse();raw=resp.read(8193)
            if resp.status!=200 or len(raw)>8192:raise MatchError("login rejected")
            return {**self.cfg,**json.loads(raw)["result"]}
        finally:conn.close()

def load_server_config(path):
    with Path(path).open("rb") as f:raw=f.read(4097)
    if len(raw)>4096:raise ValueError("config too large")
    c=json.loads(raw)
    if not isinstance(c,dict) or set(c)!={"server_ip","server_port","relay_ip","relay_port","ca_file"}:raise ValueError("invalid Internet server configuration")
    if c["ca_file"]:c["ca_file"]=str((Path(path).resolve().parent/c["ca_file"]).resolve(strict=True))
    InternetClient(c)
    return c

def main():
    import argparse
    p=argparse.ArgumentParser(description="Internet trial; local by default, no automated deployment")
    sp=p.add_subparsers(dest="cmd",required=True)
    i=sp.add_parser("init");i.add_argument("folder")
    a=sp.add_parser("account");a.add_argument("folder");a.add_argument("--username",required=True);a.add_argument("--name",required=True);a.add_argument("--game-port",type=int,default=10800)
    link=sp.add_parser("link-discord");link.add_argument("folder");link.add_argument("--username",required=True);link.add_argument("--discord-id",required=True)
    s=sp.add_parser("serve");s.add_argument("folder");s.add_argument("--bind",default="127.0.0.1");s.add_argument("--port",type=int,default=8443);s.add_argument("--relay-port",type=int,default=8444);s.add_argument("--cert",required=True);s.add_argument("--key",required=True);s.add_argument("--allow-remote",action="store_true");s.add_argument("--discord",action="store_true")
    x=p.parse_args()
    if x.cmd=="init":
        with InternetLobby.initialize(x.folder):pass
    elif x.cmd=="account":
        pw=getpass.getpass("Password (12+ characters): ")
        if pw!=getpass.getpass("Repeat password: "):raise ValueError("password mismatch")
        with InternetLobby(x.folder) as l:l.create_account(x.username,x.name,pw,x.game_port)
    elif x.cmd=="link-discord":
        with InternetLobby(x.folder) as l:l.link_discord(x.username,x.discord_id)
    else:
        oauth=None
        if x.discord:
            from .discord_oauth import DiscordOAuth
            oauth=DiscordOAuth(os.environ["SOKURANK_DISCORD_CLIENT_ID"],os.environ["SOKURANK_DISCORD_CLIENT_SECRET"],os.environ["SOKURANK_DISCORD_REDIRECT_URI"])
        if x.bind!="127.0.0.1" and not x.allow_remote:raise ValueError("non-loopback bind requires explicit --allow-remote")
        port_number(x.relay_port)
        def policy(mid):
            with InternetLobby(x.folder) as l:return l.relay_policy(mid)
        stop=threading.Event()
        with make_server(x.folder,x.bind,x.port,x.cert,x.key,lobby_class=InternetLobby,internet=True,oauth=oauth) as server:
            relay=Relay(x.bind,x.relay_port,policy);thread=threading.Thread(target=relay.serve,args=(stop,),daemon=True);thread.start()
            try:server.serve_forever()
            except KeyboardInterrupt:pass
            finally:stop.set();thread.join(1);relay.close()
if __name__=="__main__":main()
