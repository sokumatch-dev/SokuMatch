"""VPS-pinned startup updater and read-only game announcements."""
import http.client,json,os,re,ssl,subprocess,tempfile,shutil,time
from pathlib import Path
from . import __version__,display_version
from . import signup
from .settings import atomic_write
from .updater import version,extract_verified,digest_file,installed_manifest,verify_envelope
from .release_trust import RELEASE_PUBLIC_KEY
class UpdateError(ValueError):
    def __init__(self,stage):
        self.stage=stage
        super().__init__(stage)
class TemporaryReleaseError(ValueError):pass
class SignedFeedError(ValueError):
    """A bounded diagnostic code; never expose a raw transport or signing error."""
    def __init__(self,stage):
        self.stage=stage
        super().__init__(stage)
STAGES={"feed","feed_transport","feed_certificate","feed_response","feed_invalid","feed_stale","game_running","local_cleanup","pending_match_recovery","download","verify_package","existing_target","save_release","launch"}
CHUNK=1024*1024
MAX=64*1024*1024
def fetch(path,limit,pem=None):
    # Certificate is checked against the embedded fingerprint before any request.
    if pem is None:
        try:pem=signup.certificate()
        except ValueError as exc:raise signup.SignupError("invalid update certificate") from exc
    ctx=ssl.create_default_context(cadata=pem);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    with_connection=http.client.HTTPSConnection(signup.HOST,signup.PORT,context=ctx,timeout=7)
    try:
        with_connection.request("GET",path)
        r=with_connection.getresponse()
        if r.status in (429,500,502,503,504):raise TemporaryReleaseError("release busy")
        if r.status!=200:raise ValueError("update endpoint unavailable")
        size=int(r.getheader("Content-Length","-1"))
        if not 0<=size<=limit:raise ValueError("response size")
        raw=r.read(limit+1)
        if len(raw)!=size:raise ValueError("response length")
        return raw
    finally:with_connection.close()
def feed(fetcher=fetch):
    obj=json.loads(fetcher("/v1/release/feed",8192))
    if not isinstance(obj,dict) or set(obj)!={"release","notice"} or not isinstance(obj["notice"],str) or len(obj["notice"])>160 or any(ord(c)<32 or 0xd800<=ord(c)<=0xdfff for c in obj["notice"]):raise ValueError("invalid feed")
    m=obj["release"]
    if m is not None:
        if not isinstance(m,dict) or set(m)!={"version","channel","file","size","sha256"}:raise ValueError("invalid release")
        version(m["version"])
        if m["channel"]!="experimental" or m["file"]!=f'SokuMatch-Windows-EXPERIMENTAL-v{m["version"]}.zip' or type(m["size"]) is not int or not 0<m["size"]<=MAX or not isinstance(m["sha256"],str) or not re.fullmatch("[0-9a-f]{64}",m["sha256"]):raise ValueError("invalid release")
    return obj
def signed_release(fetcher=fetch):
    try:raw=fetcher("/v1/release/feed-v2",16384)
    except (signup.SignupError,ssl.SSLCertVerificationError) as exc:raise SignedFeedError("feed_certificate") from exc
    except (TemporaryReleaseError,OSError,http.client.HTTPException) as exc:raise SignedFeedError("feed_transport") from exc
    except (ValueError,TypeError,KeyError) as exc:raise SignedFeedError("feed_response") from exc
    try:
        if len(raw)>16384:raise ValueError("signed feed too large")
        envelope=json.loads(raw)
        # Verify every response, even a current/older version. Never fall back to unsigned feed.
        m=verify_envelope(envelope,RELEASE_PUBLIC_KEY,"0.0.0")
        if m is None or m["size"]>MAX:raise ValueError("invalid release")
        v=version(m["version"])
    except (ValueError,TypeError,KeyError) as exc:raise SignedFeedError("feed_invalid") from exc
    # Only a cryptographically verified, otherwise valid older release is stale.
    if v<version(__version__):raise SignedFeedError("feed_stale")
    return m
def announcement(f,current=__version__):
    m=f["release"];notice=f["notice"]
    if m and version(m["version"])>version(current):notice=f'更新 v{display_version(m["version"])}：再起動で自動更新。 '+notice
    return notice[:160].replace("\r"," ").replace("\n"," ")
def refresh_announcements(folder,stop):
    path=Path(folder)/"announcement.ini"
    while not stop.is_set():
        try:
            f=feed();f["release"]=signed_release();text=announcement(f)
            atomic_write(path,("[Announcement]\ntext="+text+"\n").encode("utf-16"))
        except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException):pass
        if stop.wait(60):break
def retry_fetch(path,limit,*,pem=None):
    for i in range(4):
        try:return fetch(path,limit,pem)
        except (TemporaryReleaseError,OSError,http.client.HTTPException):
            if i==3:raise
            time.sleep((.5,1,2)[i])

def terminal_receipt(path):
    from .recovery import read_json
    try:
        r=read_json(path);state=read_json(path.parent.parent/"session-state.json")
        return (state.get("phase")=="ended" and r.get("schema")==1
                and all(isinstance(r.get(k),str) and re.fullmatch(r"[0-9a-f]{32}",r[k]) for k in ("match_id","request_id"))
                and isinstance(r.get("scope"),str) and re.fullmatch(r"[0-9a-f]{64}",r["scope"])
                and r.get("status")=="reported" and r.get("state") in ("complete","cancelled","expired","disputed"))
    except (OSError,ValueError,TypeError,KeyError):return False

def recovery_blocked(sessions):
    # Never discard or change historical reports. A server-reported terminal
    # receipt from an ended session is history, not a live recovery.
    for p in Path(sessions).glob("*/sokurank/active-match.json"):
        return True
    return any(not terminal_receipt(p) for p in Path(sessions).glob("*/sokurank/interruption-report.json"))

def install(m,root,*,fetcher=None):
    root=Path(root).resolve(strict=True)
    if version(m["version"])<=version(__version__):raise ValueError("downgrade")
    target=root.parent/("SokuMatch-v"+m["version"])
    # A previous download is reusable only after full verification and matching receipt.
    if target.exists():
        try:
            receipt=json.loads((target/"release-receipt.json").read_text(encoding="utf8"))
            v,h=installed_manifest(target)
        except (OSError,ValueError,TypeError,KeyError) as exc:raise UpdateError("existing_target") from exc
        if receipt!={"archive_sha256":m["sha256"],"manifest_sha256":h} or v!=m["version"]:raise UpdateError("existing_target")
        return target
    if fetcher is None:
        pem=signup.certificate()
        fetcher=lambda p,n:retry_fetch(p,n,pem=pem)
    with tempfile.TemporaryDirectory(prefix=".sokumatch-update-",dir=root.parent) as td:
        td=Path(td);zip_path=td/"release.zip";stage=td/"stage";stage.mkdir()
        with zip_path.open("xb") as out:
            deadline=time.monotonic()+180
            for offset in range(0,m["size"],CHUNK):
                if time.monotonic()>deadline:raise TimeoutError("update timed out")
                n=min(CHUNK,m["size"]-offset)
                try:raw=fetcher(f'/v1/release/chunk/{m["sha256"]}/{offset}',n)
                except (OSError,ValueError,http.client.HTTPException) as exc:raise UpdateError("download") from exc
                if len(raw)!=n:raise UpdateError("download")
                out.write(raw)
        try:extract_verified(zip_path,stage,m)
        except (ValueError,OSError,KeyError,TypeError,__import__("zipfile").BadZipFile) as exc:raise UpdateError("verify_package") from exc
        # Preserve only bounded nonsecret preferences. Discord identity lives in
        # DPAPI-protected LocalAppData under the compatibility path.
        for rel in ("game.json","network.json","display.json","direct-launch-preference.json","match-policy.json","avoid-repeat.json","discord-live.json"):
            a=root/"userdata"/rel;b=stage/"userdata"/rel
            if a.is_file() and not a.is_symlink() and a.stat().st_size<=8192:
                b.parent.mkdir(exist_ok=True);shutil.copyfile(a,b)
        (stage/"release-receipt.json").write_text(json.dumps({"archive_sha256":m["sha256"],"manifest_sha256":digest_file(stage/"manifest.json")}),encoding="utf8")
        if target.exists():raise FileExistsError("release directory exists")
        stage.rename(target)
    return target
def startup(root):
    try:m=signed_release(lambda p,n:retry_fetch(p,n))
    except SignedFeedError as exc:raise UpdateError(exc.stage) from exc
    except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException) as exc:raise UpdateError("feed") from exc
    if version(m["version"])<=version(__version__):return None
    # Never update while the game runs or while cleanup is pending.
    from .direct_launch import assert_game_stopped,recover_direct
    try:assert_game_stopped()
    except (OSError,ValueError) as exc:raise UpdateError("game_running") from exc
    sessions=Path(root)/"userdata"/"sessions"
    try:recover_direct(sessions)
    except (OSError,ValueError) as exc:raise UpdateError("local_cleanup") from exc
    if recovery_blocked(sessions):raise UpdateError("pending_match_recovery")
    try:return install(m,root)
    except UpdateError:raise
    except (OSError,ValueError,TypeError,KeyError) as exc:raise UpdateError("save_release") from exc

