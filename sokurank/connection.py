"""Explicit test-only native connection request; no external service or production rating."""
from dataclasses import dataclass
from pathlib import Path
import os,re,time,uuid,json,math
from .probe import private_ipv4,port_number,ProbeResult
from .settings import atomic_write
from .matchmaking import BUILD

def uid(v):
    if not isinstance(v,str) or not re.fullmatch("[0-9a-f]{32}",v):raise ValueError("invalid id")
    return v
def profile(v):
    if not isinstance(v,str) or not v or len(v.encode("cp932"))>31 or any(ord(c)<32 for c in v):raise ValueError("invalid profile")
    return v
@dataclass(frozen=True)
class Ticket:
    match_id:str
    request_id:str
    role:str
    host_ip:str
    game_port:int
    peer_ip:str
    peer_probe_port:int
    self_profile:str
    opponent_profile:str
    build:str=BUILD
    def __post_init__(self):
        uid(self.match_id);uid(self.request_id)
        if self.role not in ("host","guest"):raise ValueError("invalid role")
        private_ipv4(self.host_ip);port_number(self.game_port);private_ipv4(self.peer_ip);port_number(self.peer_probe_port)
        if self.peer_probe_port==self.game_port:raise ValueError("probe must use a separate port")
        profile(self.self_profile);profile(self.opponent_profile)
        if self.self_profile==self.opponent_profile:raise ValueError("test needs distinct profiles")
        if self.build!=BUILD:raise ValueError("incompatible build")
def make_pair(host_ip,port,host_name,guest_name,guest_ip="127.0.0.1",host_probe=10801,guest_probe=10802):
    match=uuid.uuid4().hex
    return (Ticket(match,uuid.uuid4().hex,"host",host_ip,port,guest_ip,guest_probe,host_name,guest_name),
        Ticket(match,uuid.uuid4().hex,"guest",host_ip,port,host_ip,host_probe,guest_name,host_name))
def native_request(ticket,now,deadline=None):
    expires=min(int(now)+60,int(deadline)) if deadline is not None else int(now)+60
    if expires<=now:raise ValueError("connection deadline elapsed")
    return (f"SRCONNECT1\n{ticket.match_id}\n{ticket.request_id}\n{ticket.role}\n{ticket.host_ip}\n{ticket.game_port}\n{expires}\n").encode("ascii")
def write_request(folder,ticket,probe,*,user_accepted=False,host_ready=False,clock=time.time,deadline=None):
    """Host readiness is explicit confirmation, not a proven game socket state."""
    if user_accepted is not True:raise ValueError("confirmation required")
    now=clock()
    if not isinstance(probe,ProbeResult) or type(probe.sent) is not int or type(probe.received) is not int or not 3<=probe.received<=probe.sent<=10:
        raise ValueError("probe failed")
    if any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in (probe.median_ms,probe.max_ms,probe.loss_pct,probe.measured_at)):
        raise ValueError("probe invalid")
    if probe.max_ms<probe.median_ms or probe.loss_pct!=round(100*(probe.sent-probe.received)/probe.sent,1) or probe.loss_pct>40:
        raise ValueError("probe failed")
    if (probe.host,probe.port)!=(ticket.peer_ip,ticket.peer_probe_port) or not 0<=now-probe.measured_at<=90:raise ValueError("probe endpoint or freshness mismatch")
    if ticket.role=="guest" and host_ready is not True:raise ValueError("host readiness not confirmed")
    payload=native_request(ticket,now,deadline)
    folder=Path(folder).resolve(strict=True)
    if not (folder/"loader-status.txt").is_file() or (folder/"loader-status.txt").read_text(encoding="ascii")!="giuroll=0.6.18\ninitialized=1\n":
        raise ValueError("Giuroll initialization not confirmed")
    if not (folder/"connect-adapter-status.txt").is_file() or (folder/"connect-adapter-status.txt").read_text(encoding="ascii")!="ready\n":
        raise ValueError("native connection adapter not ready")
    if any((folder/name).exists() for name in ("connect-request.txt","connect-processing.txt","connect-result.txt","connection-ticket.json")):
        raise ValueError("session already used; no replay or automatic retry")
    # One test match per game process. Reservation precedes command publication.
    from dataclasses import asdict
    ticket_data=json.dumps(asdict(ticket),ensure_ascii=False).encode("utf-8")
    # exclusive create prevents two launchers issuing requests
    with (folder/"connection-ticket.json").open("xb") as f:
        f.write(ticket_data);f.flush();os.fsync(f.fileno())
    atomic_write(folder/"connect-request.txt",payload)
def read_ack(folder,ticket):
    p=Path(folder)/"connect-result.txt"
    if not p.exists():return None
    with p.open("rb") as f:data=f.read(256)
    if len(data)>255:raise ValueError("invalid acknowledgment")
    lines=data.decode("ascii").splitlines()
    if len(lines)!=3 or lines[0]!="SRCONNECT1" or lines[1]!=ticket.request_id or lines[2] not in ("dispatched","rejected"):
        raise ValueError("invalid acknowledgment")
    return lines[2]
