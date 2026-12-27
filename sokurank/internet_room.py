"""Invited Internet test room. No production data, public signup or cloud API."""
from pathlib import Path
from datetime import datetime, timedelta, timezone
import argparse, hashlib, ipaddress, json, os, re, secrets, shutil, tempfile, threading
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from .lan_room import bounded, dump, cert_info
from .internet_lobby import InternetLobby, InternetClient, username_valid
from .lan_lobby import make_server
from .connection import profile
from .probe import port_number
from .relay import Relay
from .settings import atomic_write

SCHEMA="sokurank-invited-internet-v1"
KEYS={"schema","username","name","secret","server_ip","server_port","relay_port","certificate","fingerprint"}

def endpoint(value, *, bind=False):
    a=ipaddress.IPv4Address(value)
    if a.is_multicast or a.is_reserved or (a.is_unspecified and not bind) or a.is_link_local:
        raise ValueError("invalid IPv4")
    return str(a)

def parse_invite(raw):
    if len(raw)>16384:raise ValueError("invitation too large")
    d=json.loads(raw)
    if not isinstance(d,dict) or set(d)!=KEYS or d["schema"]!=SCHEMA:raise ValueError("invalid internet invite")
    if not username_valid(d["username"]):raise ValueError("invalid username")
    profile(d["name"]);endpoint(d["server_ip"]);port_number(d["server_port"]);port_number(d["relay_port"])
    if not isinstance(d["secret"],str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",d["secret"]):raise ValueError("invalid secret")
    if cert_info(d["certificate"],d["server_ip"])!=d["fingerprint"]:raise ValueError("fingerprint mismatch")
    return d

def create_room(folder, host, names, port=8443, relay_port=8444):
    host=endpoint(host);port_number(port);port_number(relay_port)
    names=list(names)
    if not 2<=len(names)<=16 or len(set(names))!=len(names):raise ValueError("2-16 distinct player profiles required")
    for name in names:profile(name)
    folder=Path(folder).resolve()
    if folder.exists():raise FileExistsError("room exists")
    folder.parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix=".online-",dir=folder.parent))
    try:
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"SokuRank invited trial")])
        now=datetime.now(timezone.utc)
        cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=10))
              .not_valid_after(now+timedelta(days=30))
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address(host))]),critical=False)
              .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=True,data_encipherment=False,key_agreement=False,key_cert_sign=True,crl_sign=True,encipher_only=False,decipher_only=False),critical=True)
              .sign(key,hashes.SHA256()))
        pem=cert.public_bytes(serialization.Encoding.PEM).decode("ascii");fp=cert_info(pem,host)
        atomic_write(staging/"server.pem",pem.encode("ascii"))
        atomic_write(staging/"server.key",key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        with InternetLobby.initialize(staging/"lobby") as lobby:
            for i,name in enumerate(names,1):
                username=f"tester_{i:02d}";secret=secrets.token_urlsafe(32)
                lobby.create_account(username,name,secret)
                invitation=dict(schema=SCHEMA,username=username,name=name,secret=secret,server_ip=host,server_port=port,relay_port=relay_port,certificate=pem,fingerprint=fp)
                parse_invite(json.dumps(invitation).encode())
                dump(staging/f"invite-{i:02d}.json",invitation)
        dump(staging/"room.json",dict(schema=SCHEMA,server_ip=host,server_port=port,relay_port=relay_port,fingerprint=fp))
        for f in staging.rglob("*"):
            if f.is_file():os.chmod(f,0o600)
        if folder.exists():raise FileExistsError("room exists")
        staging.rename(folder)
    finally:
        if staging.exists():shutil.rmtree(staging)
    return folder

def load_room(folder):
    folder=Path(folder).resolve();d=json.loads(bounded(folder/"room.json"))
    if not isinstance(d,dict) or set(d)!={"schema","server_ip","server_port","relay_port","fingerprint"} or d["schema"]!=SCHEMA:raise ValueError("invalid room")
    endpoint(d["server_ip"]);port_number(d["server_port"]);port_number(d["relay_port"])
    if cert_info(bounded(folder/"server.pem").decode("ascii"),d["server_ip"])!=d["fingerprint"]:raise ValueError("room fingerprint mismatch")
    return d

class RoomServer:
    def __init__(self,folder,bind,*,allow_remote=False,activity=None):
        from .server_admin import RoomLock,recover_room
        folder=Path(folder).resolve();d=load_room(folder);bind=endpoint(bind,bind=True)
        if not ipaddress.IPv4Address(bind).is_loopback and not allow_remote:raise ValueError("explicit remote opt-in required")
        self.lock=RoomLock(folder);self.http=None;self.relay=None
        try:
            self.http=make_server(folder/"lobby",bind,d["server_port"],str(folder/"server.pem"),str(folder/"server.key"),lobby_class=InternetLobby,internet=True,activity=activity)
            def policy(mid):
                with InternetLobby(folder/"lobby") as lobby:return lobby.relay_policy(mid)
            self.relay=Relay(bind,d["relay_port"],policy)
            self.recovered=recover_room(folder)
            self.stop=threading.Event()
            self.worker=threading.Thread(target=self.relay.serve,args=(self.stop,),daemon=True)
            self.worker.start()
        except BaseException:
            if self.relay:self.relay.close()
            if self.http:self.http.server_close()
            self.lock.close();raise
    def serve_forever(self):
        try:self.http.serve_forever()
        finally:
            self.stop.set();self.worker.join(2);self.relay.close();self.http.server_close();self.lock.close()
    def shutdown(self):self.http.shutdown()

def remember_invite(reference,source,expected_fingerprint,*,allow_direct=True):
    reference=Path(reference).resolve();source=Path(source).resolve(strict=True)
    if source==reference:raise ValueError("different files required")
    raw=bounded(source);d=parse_invite(raw)
    if d["fingerprint"]!=expected_fingerprint:raise ValueError("fingerprint changed")
    dump(reference,dict(schema=SCHEMA,path=str(source),sha256=hashlib.sha256(raw).hexdigest(),allow_direct=bool(allow_direct)))

def load_invite(reference):
    reference=Path(reference);ref=json.loads(bounded(reference))
    if not isinstance(ref,dict) or set(ref)!={"schema","path","sha256","allow_direct"} or ref["schema"]!=SCHEMA or type(ref["allow_direct"]) is not bool:raise ValueError("invalid online settings")
    raw=bounded(ref["path"])
    if hashlib.sha256(raw).hexdigest()!=ref["sha256"]:raise ValueError("invite replaced")
    from .signup import decode
    d=parse_invite(decode(raw))
    ca=reference.parent/("online-ca-"+d["fingerprint"]+".pem")
    atomic_write(ca,d["certificate"].encode("ascii"))
    return dict(server_ip=d["server_ip"],server_port=d["server_port"],relay_ip=d["server_ip"],relay_port=d["relay_port"],ca_file=str(ca.resolve()),name=d["name"],force_relay=not ref["allow_direct"],invite_reference=str(reference.resolve()))

def set_route_preference(reference, allow_direct):
    """Persist consent for the same verified invite without copying its secret."""
    reference=Path(reference)
    load_invite(reference)
    ref=json.loads(bounded(reference))
    ref["allow_direct"]=bool(allow_direct)
    dump(reference,ref)

def login_invite(config):
    ref=Path(config["invite_reference"]);fresh=load_invite(ref)
    if fresh!=config:raise ValueError("online settings changed")
    data=json.loads(bounded(ref))
    raw=bounded(data["path"])
    if hashlib.sha256(raw).hexdigest()!=data["sha256"]:raise ValueError("invite changed")
    from .signup import decode
    invite=parse_invite(decode(raw))
    if invite["name"]!=fresh["name"] or invite["server_ip"]!=fresh["server_ip"] or invite["server_port"]!=fresh["server_port"] or invite["relay_port"]!=fresh["relay_port"]:raise ValueError("invite identity changed")
    cfg={k:v for k,v in fresh.items() if k not in ("invite_reference","name")}
    result=InternetClient(cfg).login(invite["username"],invite["secret"])
    if result["name"]!=invite["name"]:raise ValueError("account identity mismatch")
    return dict(result,invite_trusted=True)

def main():
    p=argparse.ArgumentParser(description="Dedicated invitation-only test server")
    sub=p.add_subparsers(dest="cmd",required=True)
    new=sub.add_parser("create");new.add_argument("folder");new.add_argument("--address",required=True);new.add_argument("--player",action="append",required=True);new.add_argument("--port",type=int,default=8443);new.add_argument("--relay-port",type=int,default=8444)
    serve=sub.add_parser("serve");serve.add_argument("folder");serve.add_argument("--bind",default="127.0.0.1");serve.add_argument("--allow-remote",action="store_true")
    a=p.parse_args()
    if a.cmd=="create":create_room(a.folder,a.address,a.player,a.port,a.relay_port)
    else:
        room=RoomServer(a.folder,a.bind,allow_remote=a.allow_remote)
        print("Invitation-only test coordinator and UDP relay listening.",flush=True)
        try:room.serve_forever()
        except KeyboardInterrupt:pass
if __name__=="__main__":main()
