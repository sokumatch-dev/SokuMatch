"""Self-service player registration. No shared password in the installer."""
from pathlib import Path
import hashlib,http.client,json,os,secrets,socket,ssl
from .connection import profile
from .lan_room import bounded,cert_info,dump
from .settings import atomic_write
from .recovery_vault import crypt

HOST="133.18.158.187"
PORT=8443
RELAY=8444
PIN="b39b1b64a3e1d955a177651c580ba6ea1fb842a8c0100a6ffea9fe347cf80738"
PREFIX=b"SR-DPAPI-1:"
class SignupError(ValueError):pass

def account_path():
    return Path(os.environ["LOCALAPPDATA"])/"SokuRank"/(PIN+".account")

def decode(raw):
    if raw.startswith(PREFIX):return crypt(raw[len(PREFIX):],False)
    return raw

def certificate():
    # Fetch only the public certificate. Send no application data before pin verification.
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname=False
    ctx.verify_mode=ssl.CERT_NONE
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    with socket.create_connection((HOST,PORT),timeout=6) as sock:
        with ctx.wrap_socket(sock,server_hostname=HOST) as conn:
            pem=ssl.DER_cert_to_PEM_cert(conn.getpeercert(binary_form=True))
    if cert_info(pem,HOST)!=PIN:raise SignupError("サーバー証明書が一致しません。登録を中止しました。")
    return pem

def enroll(d):
    ctx=ssl.create_default_context(cadata=d["certificate"])
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    conn=http.client.HTTPSConnection(HOST,PORT,context=ctx,timeout=8)
    try:
        body=json.dumps({k:d[k] for k in ("name","username","secret")}).encode()
        conn.request("POST","/v1/enroll",body,{"Content-Type":"application/json"})
        response=conn.getresponse()
        if response.status==409:raise SignupError("この名前は登録済みです。既存の方は旧招待を引き継いでください。")
        if response.status==429:raise SignupError("登録が混み合っています。時間をおいて再試行してください。")
        if response.status==404:raise SignupError("このサーバーでは新規登録を受け付けていません。")
        if response.status!=200 or json.loads(response.read(2048)).get("name")!=d["name"]:
            raise SignupError("登録できませんでした。名前とサーバーの状態を確認してください。")
    finally:conn.close()

def register(reference,name=None):
    from .internet_room import parse_invite,SCHEMA,load_invite
    path=account_path()
    if not path.exists():
        if not name or name!=name.strip():raise SignupError("名前の前後の空白を除いてください。")
        profile(name)
        pending=path.with_suffix(".pending")
        if pending.exists():
            d=parse_invite(decode(bounded(pending)))
            if d["name"]!=name:raise SignupError("前回の登録を再試行してください。")
        else:
            d=dict(schema=SCHEMA,username="p_"+secrets.token_hex(14),secret=secrets.token_urlsafe(32),
                   name=name,server_ip=HOST,server_port=PORT,relay_port=RELAY,certificate=certificate(),fingerprint=PIN)
            raw=json.dumps(d,ensure_ascii=False).encode()
            parse_invite(raw)
            pending.parent.mkdir(parents=True,exist_ok=True)
            with pending.open("xb") as f:f.write(PREFIX+crypt(raw,True))
        if d["fingerprint"]!=PIN or d["server_ip"]!=HOST:raise SignupError("登録先が異なります。")
        try:enroll(d)
        except SignupError as exc:
            if "登録済み" in str(exc):pending.unlink(missing_ok=True)
            raise
        pending.rename(path)
    encrypted=bounded(path)
    d=parse_invite(decode(encrypted))
    if d["fingerprint"]!=PIN or d["server_ip"]!=HOST:raise SignupError("登録先が異なります。")
    dump(reference,dict(schema=SCHEMA,path=str(path.resolve()),sha256=hashlib.sha256(encrypted).hexdigest(),allow_direct=True))
    return load_invite(reference)

def pending_name():
    from .internet_room import parse_invite
    path=account_path().with_suffix(".pending")
    return parse_invite(decode(bounded(path)))["name"] if path.exists() else None
