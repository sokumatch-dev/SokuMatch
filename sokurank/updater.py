"""Opt-in signed release check and side-by-side installer; never replaces running EXE."""
import base64,hashlib,json,os,re,shutil,stat,tempfile,urllib.parse,urllib.request,zipfile
from pathlib import Path,PurePosixPath
from .discord_oauth import NoRedirect
MAX_ZIP=250*1024*1024
MAX_EXPANDED=700*1024*1024
MAX_FILES=8000
def canonical(obj):return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
def version(s):
    if not isinstance(s,str) or not re.fullmatch(r"0|[1-9][0-9]*",s.split(".")[0]) or not re.fullmatch(r"(0|[1-9][0-9]{0,3})(\.(0|[1-9][0-9]{0,3})){2}",s):raise ValueError("invalid version")
    return tuple(map(int,s.split(".")))
def https_url(url):
    u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.query or u.fragment:raise ValueError("HTTPS URL required")
    return u
def load_config(path):
    with Path(path).open("rb") as f:raw=f.read(8193)
    if len(raw)>8192:raise ValueError("update config too large")
    c=json.loads(raw)
    if set(c)!={"enabled","feed","public_key"} or type(c["enabled"]) is not bool:raise ValueError("invalid update config")
    https_url(c["feed"])
    if len(base64.b64decode(c["public_key"],validate=True))!=32:raise ValueError("invalid public key")
    return c
def verify_envelope(envelope,key,current):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    if not isinstance(envelope,dict) or set(envelope)!={"manifest","signature"}:raise ValueError("invalid update feed")
    m=envelope["manifest"]
    if not isinstance(m,dict) or set(m)!={"version","channel","file","size","sha256"}:raise ValueError("invalid manifest")
    try:Ed25519PublicKey.from_public_bytes(base64.b64decode(key,validate=True)).verify(base64.b64decode(envelope["signature"],validate=True),canonical(m))
    except (InvalidSignature,TypeError,ValueError) as exc:raise ValueError("update signature verification failed") from exc
    if m["channel"]!="experimental" or m["file"]!="SokuMatch-Windows-EXPERIMENTAL-v"+m["version"]+".zip" or not isinstance(m["sha256"],str) or not re.fullmatch(r"[0-9a-f]{64}",m["sha256"]) or type(m["size"]) is not int or not 0<m["size"]<=MAX_ZIP:raise ValueError("invalid signed release")
    return m if version(m["version"])>version(current) else None
def opener():return urllib.request.build_opener(NoRedirect())
def check(cfg,current,fetch=None):
    if not cfg["enabled"]:return None
    https_url(cfg["feed"])
    if fetch:raw=fetch(cfg["feed"])
    else:
        with opener().open(cfg["feed"],timeout=10) as res:raw=res.read(16385)
    if len(raw)>16384:raise ValueError("update feed too large")
    return verify_envelope(json.loads(raw),cfg["public_key"],current)
def safe_name(name):
    p=PurePosixPath(name)
    if (not name or name.startswith("/") or "\\" in name or ":" in name or str(p)!=name or len(name)>220
        or any(q in (".","..") or q.rstrip(" .")!=q or not q or any(ord(c)<32 or c in '<>"|?*' for c in q) or q.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))} for q in p.parts)
        or any(q.lower() in ("userdata","sessions",".git","updates","update-config.json","previous-release.json","release-receipt.json") for q in p.parts)
        or p.name.lower() in ("th123.exe","th123a.dat","th123b.dat","th123c.dat","swrstoys.dll") or p.suffix.lower() in (".pem",".key",".sqlite",".pfx",".p12",".env")):raise ValueError("unsafe ZIP member")
    return p
def digest_file(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def extract_verified(archive,dest,m):
    if archive.stat().st_size!=m["size"] or digest_file(archive)!=m["sha256"]:raise ValueError("release digest mismatch")
    with zipfile.ZipFile(archive) as z:
        infos=z.infolist()
        if not 1<=len(infos)<=MAX_FILES or sum(i.file_size for i in infos)>MAX_EXPANDED:raise ValueError("release archive limits")
        seen=set()
        for i in infos:
            p=safe_name(i.filename);key=str(p).casefold()
            if key in seen or i.is_dir() or (stat.S_IFMT(i.external_attr>>16) not in (0,stat.S_IFREG)) or i.flag_bits&1:raise ValueError("unsafe or duplicate member")
            seen.add(key)
        for i in infos:
            p=dest.joinpath(*safe_name(i.filename).parts);p.parent.mkdir(parents=True,exist_ok=True)
            with z.open(i) as src,p.open("xb") as out:shutil.copyfileobj(src,out,1024*1024)
    with (dest/"manifest.json").open("rb") as f:raw=f.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:raise ValueError("package manifest too large")
    manifest=json.loads(raw)
    if manifest.get("version")!=m["version"] or manifest.get("experimental") is not True or not isinstance(manifest.get("files"),list):raise ValueError("package version mismatch")
    names=set()
    for row in manifest["files"]:
        rel=safe_name(row["path"]);p=dest.joinpath(*rel.parts)
        if str(rel).casefold() in names or not p.is_file() or p.stat().st_size!=row["size"] or digest_file(p)!=row["sha256"]:raise ValueError("package manifest mismatch")
        names.add(str(rel).casefold())
    if seen!=names|{"manifest.json"} or not {"sokumatch.exe","build/d3d9.dll"}<=names:raise ValueError("package contents mismatch")
def installed_manifest(folder):
    folder=Path(folder)
    if folder.is_symlink() or not folder.is_dir():raise ValueError("invalid installed directory")
    path=folder/"manifest.json"
    if path.is_symlink() or path.stat().st_size>4*1024*1024:raise ValueError("invalid local manifest")
    m=json.loads(path.read_text(encoding="utf8"))
    if m.get("experimental") is not True or not isinstance(m.get("files"),list) or len(m["files"])>MAX_FILES:raise ValueError("invalid installed manifest")
    version(m["version"]);names=set()
    for row in m["files"]:
        rel=safe_name(row["path"]);p=folder.joinpath(*rel.parts)
        if str(rel).casefold() in names or any(q.is_symlink() for q in (p,*p.parents) if q!=folder.parent) or not p.is_file() or p.stat().st_size!=row["size"] or digest_file(p)!=row["sha256"]:raise ValueError("previous version has changed")
        names.add(str(rel).casefold())
    if not {"sokumatch.exe","build/d3d9.dll"}<=names:raise ValueError("missing previous launcher")
    return m["version"],digest_file(path)
def rollback_target(current_dir):
    root=Path(current_dir).resolve(strict=True)
    pointer=root/"previous-release.json"
    if pointer.is_symlink() or pointer.stat().st_size>4096:raise ValueError("invalid rollback metadata")
    data=json.loads(pointer.read_text(encoding="utf8"))
    if set(data)!={"folder","version","manifest_sha256"} or len(safe_name(data["folder"]).parts)!=1:raise ValueError("invalid rollback path")
    old=root.parent/data["folder"]
    v,h=installed_manifest(old)
    current_version=json.loads((root/"manifest.json").read_text(encoding="utf8"))["version"]
    if v!=data["version"] or h!=data["manifest_sha256"] or version(v)>=version(current_version):raise ValueError("rollback verification failed")
    return old
def install(cfg,envelope_manifest,current_dir,download=None):
    # Caller must pass a fresh, signature-verified manifest from check().
    root=Path(current_dir).resolve(strict=True)
    target=root.parent/("SokuMatch-v"+envelope_manifest["version"])
    if target.exists():raise FileExistsError("version already exists; use it manually or remove it explicitly")
    feed=https_url(cfg["feed"]);url=urllib.parse.urljoin(cfg["feed"],envelope_manifest["file"])
    if https_url(url).netloc!=feed.netloc:raise ValueError("update origin mismatch")
    with tempfile.TemporaryDirectory(prefix=".sokurank-update-",dir=root.parent) as tmp:
        tmp=Path(tmp);archive=tmp/"release.zip";stage=tmp/"stage";stage.mkdir()
        if download:download(url,archive)
        else:
            with opener().open(url,timeout=15) as src,archive.open("xb") as out:
                total=0
                while chunk:=src.read(1024*1024):
                    total+=len(chunk)
                    if total>envelope_manifest["size"]:raise ValueError("oversized update")
                    out.write(chunk)
        extract_verified(archive,stage,envelope_manifest)
        # Only harmless local preferences are inherited; no credentials or sessions.
        for rel in ("userdata/game.json","userdata/network.json","update-config.json"):
            a=root/rel;b=stage/rel
            if a.is_file() and not a.is_symlink() and a.stat().st_size<=8192:
                b.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(a,b)
        try:
            old_version,old_hash=installed_manifest(root)
            if version(old_version)<version(envelope_manifest["version"]):
                (stage/"previous-release.json").write_text(json.dumps({"folder":root.name,"version":old_version,"manifest_sha256":old_hash}),encoding="utf8")
        except (OSError,ValueError,TypeError,KeyError):pass
        if target.exists():raise FileExistsError("update target exists")
        stage.rename(target)
    return target
