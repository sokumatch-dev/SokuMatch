"""Opt-in private/LAN UDP RTT probe; no ICMP, Internet service or game port traffic.
Authenticated fixed-size echo prevents use as an open reflector. Only an agreed peer.
"""
from dataclasses import dataclass
import hashlib,hmac,ipaddress,secrets,socket,statistics,time

NETS=tuple(ipaddress.IPv4Network(x) for x in ("127.0.0.0/8","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
def private_ipv4(host):
    if not isinstance(host,str):raise ValueError("IPv4 required")
    a=ipaddress.IPv4Address(host)
    if str(a)!=host or not any(a in n for n in NETS):raise ValueError("loopback or RFC1918 IPv4 only")
    return str(a)
def port_number(port):
    if type(port) is not int or not 1024<=port<=65535:raise ValueError("port 1024-65535 required")
    return port
def key_bytes(key):
    if not isinstance(key,bytes) or len(key)!=32:raise ValueError("32-byte shared probe key required")
    return key
def packet(key,kind,nonce):
    body=b"SRP1"+kind+nonce
    return body+hmac.digest(key,body,"sha256")
def check(key,data,kind):
    return len(data)==53 and data[:5]==b"SRP1"+kind and hmac.compare_digest(data[21:],hmac.digest(key,data[:21],"sha256"))
@dataclass(frozen=True)
class ProbeResult:
    sent:int
    received:int
    median_ms:float|None
    max_ms:float|None
    jitter_ms:float|None
    loss_pct:float
    host:str
    port:int
    measured_at:float
class Echo:
    def __init__(self,bind_ip,port,peer_ip,key):
        self.peer=private_ipv4(peer_ip);self.key=key_bytes(key);self.sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:self.sock.bind((private_ipv4(bind_ip),0 if port==0 else port_number(port)))
        except BaseException:self.sock.close();raise
        self.sock.settimeout(.1)
    @property
    def port(self):return self.sock.getsockname()[1]
    def serve(self,stop,limit_seconds=30):
        end=time.monotonic()+min(max(0,limit_seconds),120)
        while not stop.is_set() and time.monotonic()<end:
            try:data,addr=self.sock.recvfrom(128)
            except socket.timeout:continue
            if addr[0]==self.peer and check(self.key,data,b"Q"):
                self.sock.sendto(packet(self.key,b"A",data[5:21]),addr)
    def close(self):self.sock.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
def measure(host,port,key,*,count=5,timeout=.35,bind_ip="127.0.0.1"):
    endpoint=(private_ipv4(host),port_number(port));key=key_bytes(key)
    if type(count) is not int or not 1<=count<=10 or not .02<=timeout<=1:raise ValueError("probe limits")
    samples=[]
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.bind((private_ipv4(bind_ip),0))
        s.connect(endpoint) # kernel accepts replies only from the agreed endpoint
        for _ in range(count):
            nonce=secrets.token_bytes(16);request=packet(key,b"Q",nonce)
            start=time.monotonic_ns();deadline=time.monotonic()+timeout
            try:s.send(request)
            except OSError:continue
            while True:
                remaining=deadline-time.monotonic()
                if remaining<=0:break
                s.settimeout(remaining)
                try:data=s.recv(128)
                except (socket.timeout,OSError):break
                if check(key,data,b"A") and data[5:21]==nonce:
                    samples.append((time.monotonic_ns()-start)/1e6);break
    jitter=statistics.mean(abs(b-a) for a,b in zip(samples,samples[1:])) if len(samples)>=2 else None
    return ProbeResult(count,len(samples),round(statistics.median(samples),3) if samples else None,
        round(max(samples),3) if samples else None,round(jitter,3) if jitter is not None else None,
        round(100*(count-len(samples))/count,1),endpoint[0],endpoint[1],time.time())
