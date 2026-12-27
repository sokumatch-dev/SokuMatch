"""Local-only administration; no HTTP admin routes or public signup."""
import contextlib,ipaddress,json,os,secrets,shutil,socket,sqlite3,sys,threading,time,uuid
from pathlib import Path
from .internet_room import SCHEMA,load_room,parse_invite
from .internet_lobby import InternetLobby,DB
from .lan_room import bounded,dump
from .connection import profile

class RoomLock:
    """OS-backed exclusive lock, automatically released on crash."""
    def __init__(self,folder):
        self.file=(Path(folder)/".server.lock").open("a+b")
        try:
            if os.name=="nt":
                import msvcrt
                if not self.file.tell():self.file.write(b"0");self.file.flush()
                self.file.seek(0);msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BaseException:self.file.close();raise
    def close(self):
        if not self.file.closed:self.file.close()

def recover_room(folder):
    """Both a normal stop and a crash leave no rateable unfinished match."""
    with InternetLobby(Path(folder)/"lobby") as l:
        now=l.clock()
        with l.tx():
            rows=l.db.execute("SELECT id FROM matches WHERE state IN ('offered','ready','playing')").fetchall()
            for r in rows:
                l.flag(r["id"],"server_restart",now)
                l._close(r["id"],"disputed","server_restart",now)
            l.db.execute("DELETE FROM queue")
            l.db.execute("UPDATE rematch_requests SET cancelled=1 WHERE child IS NULL AND cancelled=0")
        return len(rows)

def issue_invite(folder,name):
    """Create a unique local account and its secret invitation (never an HTTP route)."""
    folder=Path(folder).resolve();data=load_room(folder);profile(name)
    username="tester_"+uuid.uuid4().hex[:16];secret=secrets.token_urlsafe(32)
    invite=dict(schema=SCHEMA,username=username,name=name,secret=secret,
        server_ip=data["server_ip"],server_port=data["server_port"],relay_port=data["relay_port"],
        certificate=bounded(folder/"server.pem").decode("ascii"),fingerprint=data["fingerprint"])
    parse_invite(json.dumps(invite).encode())
    path=folder/("invite-"+username+".json")
    # Write before account creation: on DB failure the unusable file is removed.
    dump(path,invite)
    try:
        with InternetLobby(folder/"lobby") as l:l.create_account(username,name,secret)
    except BaseException:path.unlink(missing_ok=True);raise
    return path

def read_status(folder,recent=None,now=None):
    """Read-only database projection; no tokens, keys, credentials or IP addresses."""
    now=time.time() if now is None else now;recent=recent or {}
    p=Path(folder)/"lobby"/DB
    with contextlib.closing(sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
        db.row_factory=sqlite3.Row
        players=[]
        for row in db.execute("""SELECT p.id,p.name,p.rating,p.wins,p.losses,q.mode queued,
                    m.state match_state,EXISTS(SELECT 1 FROM sessions s WHERE s.player_id=p.id AND s.expires>?) session
                    FROM players p LEFT JOIN queue q ON q.player_id=p.id
                    LEFT JOIN active a ON a.player_id=p.id LEFT JOIN matches m ON m.id=a.match_id
                    ORDER BY p.rating DESC,p.name""",(now,)):
            r=dict(row);pid=r.pop("id");r["recent"]=pid in recent and now-recent[pid]<=30
            players.append(r)
        matches=[dict(r) for r in db.execute("""SELECT m.mode,m.state,m.reason,m.created,m.completed,
              h.name host,g.name guest,w.name winner,m.host_delta,m.guest_delta,
              CASE WHEN d.fallback=1 THEN 'relay' WHEN d.host_ok=1 AND d.guest_ok=1 THEN 'direct'
                   WHEN d.host_ok IS NOT NULL AND d.guest_ok IS NOT NULL THEN 'relay' ELSE '-' END route
              FROM matches m JOIN players h ON h.id=m.host JOIN players g ON g.id=m.guest
              LEFT JOIN players w ON w.id=m.winner LEFT JOIN direct_routes d ON d.match_id=m.id
              ORDER BY m.created DESC LIMIT 200""")]
    return {"players":players,"matches":matches}

def backup_room(folder,out):
    """Stopped-server backup; no external upload. Includes secrets: private only."""
    folder=Path(folder).resolve();out=Path(out).resolve()
    if folder==out or folder in out.parents or out.exists():raise ValueError("choose a new directory outside room")
    lock=RoomLock(folder)
    try:
        load_room(folder)
        shutil.copytree(folder,out,ignore=shutil.ignore_patterns(".server.lock"),symlinks=False)
    finally:lock.close()
    return out

class Manager:
    def __init__(self):
        self.server=None;self.thread=None;self.folder=None;self.error=None;self._recent={};self._lock=threading.Lock()
    def record(self,pid):
        with self._lock:self._recent[pid]=time.time()
    def recent(self):
        with self._lock:return dict(self._recent)
    def start(self,folder,bind,allow_remote=False):
        if self.thread and self.thread.is_alive():raise RuntimeError("already running")
        from .internet_room import RoomServer
        self.error=None;self.folder=Path(folder).resolve()
        with self._lock:self._recent.clear()
        self.server=RoomServer(self.folder,bind,allow_remote=allow_remote,activity=self.record)
        def run():
            try:self.server.serve_forever()
            except Exception as exc:self.error=type(exc).__name__
        self.thread=threading.Thread(target=run,name="SokuRank server",daemon=True);self.thread.start()
    def running(self):
        return bool(self.thread and self.thread.is_alive() and self.server.worker.is_alive())
    def stop(self):
        if self.thread and self.thread.is_alive():
            self.server.shutdown();self.thread.join(15)
            if self.thread.is_alive():raise RuntimeError("shutdown still pending")
        self.server=None;self.thread=None
    def snapshot(self,folder):
        return read_status(folder,self.recent() if self.running() else {})

def startup_enabled(exe,enable=None):
    """HKCU only; explicit GUI opt-in. No admin rights or firewall changes."""
    if os.name!="nt" or not getattr(sys,"frozen",False):raise OSError("Windows executable required")
    import winreg,subprocess
    path=r"Software\Microsoft\Windows\CurrentVersion\Run";name="SokuRankPrivateServer"
    cmd=subprocess.list2cmdline([str(Path(exe).resolve()),"--autostart"])
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,path,0,winreg.KEY_READ|(winreg.KEY_SET_VALUE if enable is not None else 0)) as key:
        try:old=winreg.QueryValueEx(key,name)[0]
        except FileNotFoundError:old=None
        if enable is True:
            if old and old!=cmd:raise ValueError("another installation owns startup entry")
            winreg.SetValueEx(key,name,0,winreg.REG_SZ,cmd);return True
        if enable is False and old==cmd:winreg.DeleteValue(key,name);return False
        return old==cmd
