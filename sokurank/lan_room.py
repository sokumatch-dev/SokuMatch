"""Explicitly opted-in, two-PC private trial rooms; no public service."""
from pathlib import Path
from datetime import datetime, timedelta, timezone
import hashlib, ipaddress, json, re, shutil, tempfile
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from .connection import profile, uid
from .probe import private_ipv4, port_number
from .settings import atomic_write
from .lan_lobby import LanLobby, make_server

SCHEMA = "sokurank-private-lan-v1"
MAX = 16384

def bounded(path):
    with Path(path).open("rb") as f: data = f.read(MAX + 1)
    if len(data)>MAX: raise ValueError("file too large")
    return data

def dump(path, obj):
    atomic_write(Path(path), (json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode("utf-8"))

def room_ip(value, *, allow_loopback=False):
    a=ipaddress.IPv4Address(private_ipv4(value))
    if a.is_loopback and not allow_loopback: raise ValueError("private LAN IPv4 required")
    return str(a)

def cert_info(pem, host):
    if not isinstance(pem,str) or pem.count("-----BEGIN CERTIFICATE-----")!=1 or pem.count("-----END CERTIFICATE-----")!=1:
        raise ValueError("invalid certificate")
    cert=x509.load_pem_x509_certificate(pem.encode("ascii"))
    if cert.public_bytes(serialization.Encoding.PEM).decode("ascii").strip()!=pem.strip():
        raise ValueError("unexpected certificate contents")
    ips=cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)
    if ips!=[ipaddress.IPv4Address(host)]:raise ValueError("certificate address mismatch")
    now=datetime.now(timezone.utc)
    if not cert.not_valid_before_utc<=now<=cert.not_valid_after_utc:raise ValueError("certificate expired or not yet valid")
    return cert.fingerprint(hashes.SHA256()).hex()

def parse_invite(raw, *, allow_loopback=False):
    if len(raw)>MAX:raise ValueError("invitation too large")
    p=json.loads(raw)
    keys={"schema","id","name","token","local_ip","server_ip","server_port","certificate","fingerprint"}
    if not isinstance(p,dict) or set(p)!=keys or p["schema"]!=SCHEMA:raise ValueError("invalid invitation")
    uid(p["id"]);profile(p["name"])
    if not isinstance(p["token"],str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",p["token"]):raise ValueError("invalid invitation token")
    room_ip(p["local_ip"],allow_loopback=allow_loopback);room_ip(p["server_ip"],allow_loopback=allow_loopback);port_number(p["server_port"])
    if cert_info(p["certificate"],p["server_ip"])!=p["fingerprint"]:raise ValueError("certificate fingerprint mismatch")
    return p

def create_room(folder, host, peer, host_name, peer_name, port=8443, *, allow_loopback=False):
    host=room_ip(host,allow_loopback=allow_loopback);peer=room_ip(peer,allow_loopback=allow_loopback)
    profile(host_name);profile(peer_name);port_number(port)
    if host==peer or host_name==peer_name:raise ValueError("distinct player addresses and profiles required")
    folder=Path(folder).resolve()
    if folder.exists():raise ValueError("room already exists")
    folder.parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix=".room-",dir=folder.parent))
    try:
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"SokuRank Private LAN")])
        now=datetime.now(timezone.utc)
        cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
              .public_key(key.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=30))
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address(host))]),critical=False)
              .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=True,data_encipherment=False,key_agreement=False,key_cert_sign=True,crl_sign=True,encipher_only=False,decipher_only=False),critical=True)
              .sign(key,hashes.SHA256()))
        pem=cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
        fingerprint=cert_info(pem,host)
        (staging/"server.pem").write_bytes(pem.encode("ascii"))
        (staging/"server.key").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        with LanLobby.initialize(staging/"lobby") as lobby:
            first=lobby.create_endpoint(host_name,10801,10800,host)
            second=lobby.create_endpoint(peer_name,10802,10800,peer)
        for name,account in (("host-invite.json",first),("guest-invite.json",second)):
            invitation=dict(account,schema=SCHEMA,server_ip=host,server_port=port,certificate=pem,fingerprint=fingerprint)
            parse_invite(json.dumps(invitation).encode(),allow_loopback=allow_loopback)
            dump(staging/name,invitation)
        dump(staging/"room.json",{"schema":SCHEMA,"server_ip":host,"server_port":port,"fingerprint":fingerprint})
        if folder.exists():raise ValueError("room already exists")
        staging.rename(folder)
    finally:
        if staging.exists():shutil.rmtree(staging)
    return folder

def load_room(folder, *, allow_loopback=False):
    folder=Path(folder).resolve()
    d=json.loads(bounded(folder/"room.json"))
    if not isinstance(d,dict) or set(d)!={"schema","server_ip","server_port","fingerprint"} or d["schema"]!=SCHEMA:raise ValueError("invalid room")
    room_ip(d["server_ip"],allow_loopback=allow_loopback);port_number(d["server_port"])
    if cert_info(bounded(folder/"server.pem").decode("ascii"),d["server_ip"])!=d["fingerprint"]:raise ValueError("room fingerprint mismatch")
    return d

def serve_room(folder, *, allow_loopback=False):
    folder=Path(folder).resolve();d=load_room(folder,allow_loopback=allow_loopback)
    return make_server(folder/"lobby",d["server_ip"],d["server_port"],str(folder/"server.pem"),str(folder/"server.key"))

def remember_invite(reference, source, expected_fingerprint, *, allow_loopback=False):
    source=Path(source).resolve(strict=True);reference=Path(reference).resolve()
    if source==reference:raise ValueError("invitation and settings must differ")
    raw=bounded(source);p=parse_invite(raw,allow_loopback=allow_loopback)
    if p["fingerprint"]!=expected_fingerprint:raise ValueError("fingerprint changed")
    dump(reference,{"schema":SCHEMA,"path":str(source),"sha256":hashlib.sha256(raw).hexdigest()})

def load_invite(reference, *, allow_loopback=False):
    reference=Path(reference)
    if not reference.exists():return None
    d=json.loads(bounded(reference))
    if not isinstance(d,dict) or set(d)!={"schema","path","sha256"} or d["schema"]!=SCHEMA:raise ValueError("invalid LAN settings")
    raw=bounded(d["path"])
    if hashlib.sha256(raw).hexdigest()!=d["sha256"]:raise ValueError("invitation changed; verify and re-register")
    p=parse_invite(raw,allow_loopback=allow_loopback)
    ca=reference.parent/("lan-ca-"+p["fingerprint"]+".pem")
    atomic_write(ca,p["certificate"].encode("ascii"))
    return {**{k:p[k] for k in ("id","name","token","local_ip","server_ip","server_port")},"ca_file":str(ca.resolve()),"invite_trusted":True}
