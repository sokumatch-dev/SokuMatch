"""Authenticated UDP relay prototype. Clients initiate outbound UDP; no public game bind.
Only configured pair endpoints are forwarded; no arbitrary destination addresses.
"""
import errno,hashlib,hmac,secrets,socket,struct,time,threading,select,statistics
from collections import deque
from .connection import uid
from .probe import ProbeResult,port_number,key_bytes
MAX_PAYLOAD=2048
HEADER=struct.Struct("!4s16sccQ")
MAX_PACKET=HEADER.size+MAX_PAYLOAD+32
def pack(key,mid,role,kind,seq,payload=b"",*,server=False):
    key_bytes(key);uid(mid)
    if role not in (b"H",b"G") or len(kind)!=1 or not 0<seq<2**64 or len(payload)>MAX_PAYLOAD:raise ValueError("invalid frame")
    body=HEADER.pack(b"SR10",bytes.fromhex(mid),role,kind,seq)+payload
    return body+hmac.digest(key,(b"S" if server else b"C")+body,"sha256")
def header(raw):
    if not HEADER.size+32<=len(raw)<=MAX_PACKET:return None
    magic,mid,role,kind,seq=HEADER.unpack_from(raw)
    if magic!=b"SR10" or role not in (b"H",b"G") or not seq:return None
    return mid.hex(),role,kind,seq
def unpack(key,raw,*,server=False):
    h=header(raw)
    if not h or not hmac.compare_digest(raw[-32:],hmac.digest(key,(b"S" if server else b"C")+raw[:-32],"sha256")):return None
    return (*h,raw[HEADER.size:-32])
class Window:
    def __init__(self):self.high=0;self.bits=0
    def accept(self,seq):
        if seq>self.high:
            shift=seq-self.high;self.bits=((self.bits<<shift)|1)&((1<<64)-1) if shift<64 else 1;self.high=seq;return True
        gap=self.high-seq
        if gap>=64 or self.bits&(1<<gap):return False
        self.bits|=1<<gap;return True
class Endpoint:
    def __init__(self):
        self.rx=Window();self.tx=0;self.addr=None;self.last=0;self.challenge=None
        self.rate_start=0;self.rate_count=0
    def rate(self,now):
        if now-self.rate_start>=1:self.rate_start=now;self.rate_count=0
        self.rate_count+=1;return self.rate_count<=240
class Relay:
    def __init__(self,bind_ip,port,policy):
        self.sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:self.sock.bind((bind_ip,port));self.sock.settimeout(.1)
        except BaseException:self.sock.close();raise
        self.policy=policy;self.states={};self.cache={};self.last_cleanup=0;self.lookup_start=0;self.lookup_count=0
    @property
    def port(self):return self.sock.getsockname()[1]
    def close(self):self.sock.close()
    def send(self,mid,role,key,e,kind,payload,dest):
        e.tx+=1
        try:self.sock.sendto(pack(key,mid,role,kind,e.tx,payload,server=True),dest)
        except OSError:pass
    def rendezvous(self,mid,role,p,e,now):
        other=b"G" if role==b"H" else b"H";peer=self.states.get((mid,other))
        if p.get("direct",False) and peer and peer.addr and now-peer.last<=20:
            for r,a,b in ((role,e,peer),(other,peer,e)):
                payload=socket.inet_aton(b.addr[0])+struct.pack("!H",b.addr[1])
                self.send(mid,r,p[r],a,b"E",payload,a.addr)
        self.send(mid,role,p[role],e,b"V",bytes([bool(p["game"])]),e.addr)
    def handle(self,raw,addr):
        h=header(raw)
        if not h:return
        mid,role,kind,seq=h;now=time.monotonic()
        if now-self.last_cleanup>5:
            self.last_cleanup=now
            for m,(stamp,p) in list(self.cache.items()):
                if now-stamp>45:
                    self.cache.pop(m,None);self.states.pop((m,b"H"),None);self.states.pop((m,b"G"),None)
        cached=self.cache.get(mid)
        if not cached or now-cached[0]>.25:
            if now-self.lookup_start>=1:self.lookup_start=now;self.lookup_count=0
            self.lookup_count+=1
            if self.lookup_count>100:return
            p=self.policy(mid)
            if not p:return
            if len(self.cache)>=256 and mid not in self.cache:return
            self.cache[mid]=(now,p)
        else:p=cached[1]
        key=p[role];decoded=unpack(key,raw)
        if not decoded:return
        payload=decoded[4];e=self.states.setdefault((mid,role),Endpoint())
        if not e.rate(now) or not e.rx.accept(seq):return
        # Challenge must be echoed from exactly the observed source before any forward.
        if kind==b"H" and len(payload)==16:
            challenge=secrets.token_bytes(16);e.challenge=(addr,challenge,now+5)
            self.send(mid,role,key,e,b"C",challenge,addr);return
        if kind==b"R" and e.challenge and len(payload)==16:
            a,c,expires=e.challenge
            if a==addr and now<=expires and hmac.compare_digest(c,payload):
                e.addr=addr;e.last=now;e.challenge=None;self.send(mid,role,key,e,b"A",b"",addr);self.rendezvous(mid,role,p,e,now)
            return
        if e.addr!=addr or now-e.last>20:return
        e.last=now
        if kind==b"K":self.rendezvous(mid,role,p,e,now);return
        if kind not in (b"P",b"Q",b"D") or (kind in (b"P",b"Q") and len(payload)!=16) or (kind==b"D" and (not p["game"] or not payload)):return
        other=b"G" if role==b"H" else b"H";peer=self.states.get((mid,other))
        if peer and peer.addr and now-peer.last<=20:self.send(mid,other,p[other],peer,kind,payload,peer.addr)
    def serve(self,stop):
        while not stop.is_set():
            try:raw,addr=self.sock.recvfrom(MAX_PACKET+1)
            except socket.timeout:continue
            except OSError as exc:
                # A previously closed client can trigger ICMP/WSAECONNRESET
                # on the relay socket. This is not a relay shutdown.
                if transient_udp(exc):continue
                break
            try:self.handle(raw,addr)
            except (OSError,ValueError,KeyError):continue

def transient_udp(exc):
    # UDP ICMP port-unreachable is common while the game's socket is changing.
    # Do not mask invalid handles, permissions or other permanent failures.
    return (getattr(exc,"winerror",None) in (10035,10054,10061) or
            getattr(exc,"errno",None) in (errno.EAGAIN,errno.EWOULDBLOCK,errno.ECONNREFUSED,errno.ECONNRESET))

class Tunnel:
    """Same outbound UDP mapping for discovery, direct probes and relay fallback."""
    def __init__(self,ticket,key,relay_ip,relay_port,direct_key=None,*,host_open=False):
        self.ticket=ticket;self.key=key_bytes(key);self.role=b"H" if ticket.role=="host" else b"G"
        self.mid=ticket.match_id;self.seq=0;self.rx=Window();self.lock=threading.Lock()
        self.direct_key=key_bytes(direct_key) if direct_key else None
        self.direct_seq=0;self.direct_rx=Window();self.candidate=None;self.candidate_ready=threading.Event()
        self.route="relay";self.fell_back=False;self.last_direct_ok=0;self.heartbeat_nonce=None
        self.gate_until=0;self.probe_route=None;self.last_relay_ok=0;self.recovery_started=None;self.recovery_count=0;self.recovery_epoch=0;self.health="connecting";self.relay_nonce=None;self.last_peer_relay_ok=0;self.diagnostics_lock=threading.Lock();self.live={"direct":deque(maxlen=12),"relay":deque(maxlen=12)};self.live_pending={};self.last_issue="none"
        self.direct_reason="not_tried";self.direct_samples=0;self.game_counts={k:0 for k in ("game_direct_tx","game_direct_rx","game_relay_tx","game_relay_rx","local_game_rx","local_game_tx","gate_drops")}
        self.host_open=bool(host_open);self.fixed_port_ready=True;self.direct_peer_observed=False
        self.wan=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);self.local=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        self.stop=threading.Event();self.registered=threading.Event();self.worker=None
        self.game=False;self.game_started=0;self.path_ok={"direct":0,"relay":0};self.local_udp_errors=0;self.peer=("127.0.0.1",ticket.game_port) if self.role==b"H" else None
        self.pings={};self.condition=threading.Condition()
        try:
            self.relay_addr=(socket.inet_ntoa(socket.inet_aton(relay_ip)),port_number(relay_port))
            if self.host_open and self.role==b"H":
                try:self.wan.bind(("0.0.0.0",10800))
                except OSError:self.fixed_port_ready=False;self.wan.bind(("0.0.0.0",0))
            else:self.wan.bind(("0.0.0.0",0))
            self.local.bind(("127.0.0.1",0 if self.role==b"H" else ticket.game_port))
        except BaseException:self.close();raise
    @property
    def local_port(self):return self.local.getsockname()[1]
    def send(self,kind,payload=b"",route="relay"):
        with self.lock:
            if route=="direct":
                if not self.direct_key or not self.candidate:return
                self.direct_seq+=1
                try:
                    self.wan.sendto(pack(self.direct_key,self.mid,self.role,kind,self.direct_seq,payload),self.candidate)
                    if kind==b"D":self.game_counts["game_direct_tx"]+=1
                except OSError:pass
            else:
                self.seq+=1
                try:
                    self.wan.sendto(pack(self.key,self.mid,self.role,kind,self.seq,payload),self.relay_addr)
                    if kind==b"D":self.game_counts["game_relay_tx"]+=1
                except OSError:pass
    def start(self,*,allow_pending=False):
        if self.worker is None:
            self.worker=threading.Thread(target=self.run,daemon=True);self.worker.start()
        if self.registered.wait(.8 if allow_pending else 3):return True
        if allow_pending and not self.stop.is_set():return False
        self.close();raise OSError("relay registration timeout")
    def enable_game(self):
        if not self.game:self.game_started=time.monotonic()
        self.game=True
    def path_ready(self,route):
        return self.health=="ready" and route==self.route and time.monotonic()-self.path_ok.get(route,0)<2
    def game_gate_ready(self):
        return self.health=="ready" and time.monotonic()<self.gate_until
    def peer_health(self):
        if self.health!="ready":return self.health
        if self.game and self.route=="relay" and time.monotonic()-max(self.game_started,self.last_peer_relay_ok)>3:
            return "peer_unreachable"
        return "ready"
    def select_route(self,route):
        if route=="direct" and self.direct_key and self.candidate and not self.fell_back:
            self.last_direct_ok=time.monotonic();self.route="direct"
        else:self.route="relay"
    def fallback(self,reason="direct_fallback"):
        if self.route=="direct" or not self.fell_back:
            self.last_issue=reason
        self.fell_back=True;self.route="relay"
    def live_send(self,route,nonce):
        with self.diagnostics_lock:
            previous=self.live_pending.get(route)
            if previous:self.live[route].append(None)
            self.live_pending[route]=(nonce,time.monotonic())
        self.send(b"P",nonce,route)
    def live_reply(self,route,nonce):
        with self.diagnostics_lock:
            pending=self.live_pending.get(route)
            if pending and pending[0]==nonce:
                self.live[route].append(max(0,(time.monotonic()-pending[1])*1000));self.live_pending.pop(route,None)
    def diagnostics(self):
        with self.diagnostics_lock:values=list(self.live[self.route]) if self.health=="ready" else []
        received=[v for v in values if v is not None]
        return {"live_rtt":round(statistics.median(received),1) if received and len(values)>=3 else None,
                "live_loss":round(100*(len(values)-len(received))/len(values),1) if len(values)>=3 else None,
                "recovery_count":self.recovery_count,"last_issue":self.last_issue,"local_udp_errors":self.local_udp_errors,"direct_reason":self.direct_reason,"direct_samples":self.direct_samples,**self.game_counts}
    def receive(self,raw,addr):
        direct=addr!=self.relay_addr
        if direct:
            if not self.direct_key or not self.candidate or (addr!=self.candidate and not(self.host_open and addr[0]==self.candidate[0])):return
            msg=unpack(self.direct_key,raw)
            other=b"G" if self.role==b"H" else b"H"
            if not msg or msg[:2]!=(self.mid,other) or not self.direct_rx.accept(msg[3]):return
            if self.host_open and msg[2] in (b"P",b"Q"):
                self.candidate=addr;self.direct_peer_observed=True
        else:
            msg=unpack(self.key,raw,server=True)
            if not msg or msg[:2]!=(self.mid,self.role) or not self.rx.accept(msg[3]):return
        kind,payload=msg[2],msg[4];route="direct" if direct else "relay"
        if not direct and kind==b"C" and len(payload)==16:self.send(b"R",payload)
        elif not direct and kind==b"A":
            self.last_relay_ok=time.monotonic();self.health="ready";self.recovery_started=None;self.registered.set()
        elif not direct and kind==b"E" and self.direct_key and len(payload)==6:
            addr=(socket.inet_ntoa(payload[:4]),struct.unpack("!H",payload[4:])[0])
            if addr[1] and addr!=self.relay_addr:
                if self.host_open and self.direct_peer_observed and self.candidate and self.candidate[0]==addr[0]:return
                if self.candidate and self.candidate!=addr and self.game:self.fallback("peer_mapping_changed")
                self.candidate=addr;self.candidate_ready.set()
        elif not direct and kind==b"V" and payload in (b"\x00",b"\x01"):
            self.last_relay_ok=time.monotonic();self.health="ready";self.recovery_started=None
            self.gate_until=time.monotonic()+2 if payload==b"\x01" else 0
        elif kind==b"P" and len(payload)==16:self.send(b"Q",payload,route)
        elif kind==b"Q" and len(payload)==16:
            self.live_reply(route,payload)
            with self.condition:
                if not direct and payload==self.relay_nonce:
                    self.path_ok["relay"]=time.monotonic();self.last_peer_relay_ok=time.monotonic();self.relay_nonce=None
                if direct and payload==self.heartbeat_nonce:
                    self.path_ok["direct"]=time.monotonic();self.last_direct_ok=time.monotonic();self.heartbeat_nonce=None
                if (route,payload) in self.pings and self.pings[route,payload] is None:
                    self.path_ok[route]=time.monotonic();self.pings[route,payload]=time.monotonic_ns()
                    if direct:self.last_direct_ok=time.monotonic()
                    self.condition.notify_all()
        elif kind==b"D" and payload and self.game and self.peer and (not direct or time.monotonic()<self.gate_until):
            self.game_counts["game_"+route+"_rx"]+=1
            try:
                self.local.sendto(payload,self.peer);self.game_counts["local_game_tx"]+=1
            except OSError as exc:
                if not transient_udp(exc):raise
                self.local_udp_errors+=1
    def run(self):
        heartbeat=direct_heartbeat=last_retry=peer_heartbeat=0
        try:
            while not self.stop.is_set():
                reads,_,_=select.select([self.wan,self.local],[],[],.05)
                for s in reads:
                    if s==self.wan:
                        try:raw,addr=s.recvfrom(MAX_PACKET+1)
                        except OSError as exc:
                            if transient_udp(exc):continue
                            raise
                        self.receive(raw,addr)
                    else:
                        try:data,addr=s.recvfrom(MAX_PAYLOAD+1)
                        except OSError as exc:
                            if not transient_udp(exc):raise
                            self.local_udp_errors+=1;continue
                        if not self.game or not data or len(data)>MAX_PAYLOAD or addr[0]!="127.0.0.1":continue
                        if self.role==b"G" and self.peer is None:self.peer=addr
                        if addr==self.peer:
                            self.game_counts["local_game_rx"]+=1
                            if time.monotonic()<self.gate_until:self.send(b"D",data,self.route)
                            else:self.game_counts["gate_drops"]+=1
                now=time.monotonic()
                if not self.registered.is_set() and now-last_retry>=.6:
                    last_retry=now;self.send(b"H",secrets.token_bytes(16))
                if self.registered.is_set() and now-heartbeat>=.5:
                    heartbeat=now;self.send(b"K")
                if self.registered.is_set() and now-self.last_relay_ok>2:
                    if self.recovery_started is None:
                        self.recovery_started=now;self.recovery_epoch+=1;self.health="recovering";self.gate_until=0;self.fallback("relay_registration_lost")
                        self.last_issue="relay_registration_lost";self.last_peer_relay_ok=0;self.path_ok={"relay":0,"direct":0}
                        with self.diagnostics_lock:
                            for values in self.live.values():values.clear()
                            self.live_pending.clear()
                    if now-last_retry>=(1 if now-self.recovery_started<12 else 5):
                        last_retry=now;self.recovery_count+=1;self.send(b"H",secrets.token_bytes(16))
                    if now-self.recovery_started>=12:self.health="unavailable"
                if self.registered.is_set() and now-peer_heartbeat>=.6:
                    peer_heartbeat=now;self.relay_nonce=secrets.token_bytes(16);self.live_send("relay",self.relay_nonce)
                if self.candidate and self.direct_key and not self.fell_back and now-direct_heartbeat>=.4:
                    direct_heartbeat=now;self.heartbeat_nonce=secrets.token_bytes(16)
                    self.live_send("direct",self.heartbeat_nonce)
                if self.route=="direct" and now-self.last_direct_ok>2.5:self.fallback("direct_timeout")
        except OSError:self.last_issue="socket_error";self.health="unavailable";self.stop.set()
    def try_direct(self):
        if not self.direct_key:self.direct_reason="no_key";return False
        if not self.candidate_ready.wait(2.5):self.direct_reason="no_candidate";return False
        # Even a failed fixed-port bind can still permit authenticated NAT traversal.
        for _ in range(2):
            if self.fell_back or self.stop.is_set():break
            self.direct_samples=self.measure(6,.35,route="direct").received
            if self.direct_samples>=3 and not self.fell_back:
                self.direct_reason="verified";return True
        self.direct_reason="probe_failed";return False
    def measure(self,count=5,timeout=.5,route=None):
        if not self.registered.is_set() or self.stop.is_set():raise OSError("relay not registered")
        route=route or self.route
        samples=[]
        for _ in range(count):
            nonce=secrets.token_bytes(16);k=(route,nonce)
            with self.condition:
                self.pings[k]=None;start=time.monotonic_ns();self.send(b"P",nonce,route)
                self.condition.wait_for(lambda:self.pings.get(k) is not None,timeout)
                end=self.pings.pop(k)
                if end is not None:samples.append((end-start)/1e6)
        self.probe_route=route
        return ProbeResult(count,len(samples),round(statistics.median(samples),3) if samples else None,round(max(samples),3) if samples else None,
          round(statistics.mean(abs(a-b) for a,b in zip(samples,samples[1:])),3) if len(samples)>1 else None,
          round(100*(count-len(samples))/count,1),self.ticket.peer_ip,self.ticket.peer_probe_port,time.time())
    def close(self):
        self.stop.set()
        if self.worker and self.worker is not threading.current_thread():self.worker.join(timeout=1)
        self.wan.close();self.local.close()
