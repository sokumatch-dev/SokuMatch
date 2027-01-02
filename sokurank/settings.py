"""Versioned local configuration; upstream INI is preserved except managed keys."""
from dataclasses import dataclass, asdict
from pathlib import Path
import json, os, tempfile, re, time

@dataclass(frozen=True)
class NetworkSettings:
    default_delay: int = 2
    max_rollback_preference: int = 2
    enable_auto_delay: bool = False
    auto_delay_rollback: int = 1
    enable_network_stats_by_default: bool = False

    def __post_init__(self):
        for name, lo, hi in (("default_delay",0,8),("max_rollback_preference",0,15),("auto_delay_rollback",1,3)):
            value = getattr(self,name)
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError(f"{name}: {lo}〜{hi} の整数が必要")
        for name in ("enable_auto_delay","enable_network_stats_by_default"):
            if type(getattr(self,name)) is not bool:
                raise ValueError(f"{name}: bool required")

def extended_path(path, *, windows=None):
    """Absolute Win32 extended-length path for local file I/O; journal paths remain ordinary."""
    if windows is None:windows=os.name=="nt"
    if not windows:return Path(path)
    import ntpath
    value=ntpath.abspath(os.fspath(path))
    prefix="\\\\?\\"
    if value.startswith(prefix):return Path(value) if os.name=="nt" else value
    if value.startswith("\\\\"):value=prefix+"UNC\\"+value[2:]
    elif ntpath.isabs(value) and ntpath.splitdrive(value)[0]:value=prefix+value
    else:raise ValueError("Absolute Windows path required")
    return Path(value) if os.name=="nt" else value

def atomic_write(path, data):
    path = extended_path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp = tempfile.mkstemp(dir=path.parent,prefix=".sokurank-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        for attempt in range(7):
            try:os.replace(tmp,path);break
            except OSError as exc:
                if getattr(exc,"winerror",None) not in (5,32,33) or attempt==6:raise
                time.sleep(min(.02*2**attempt,.16))
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def save_settings(path, settings):
    atomic_write(path, (json.dumps({"schema":1, **asdict(settings)},indent=2)+"\n").encode())

def load_settings(path):
    path=Path(path)
    if not path.exists():return NetworkSettings()
    data=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data,dict) or type(data.get("schema")) is not int:
        raise ValueError("設定ファイル形式が不正")
    # schema is checked before reading known keys
    if data.pop("schema")!=1:raise ValueError("未対応設定バージョン")
    if set(data)!=set(asdict(NetworkSettings())):raise ValueError("設定項目が不正")
    return NetworkSettings(**data)

def render_ini(template, settings):
    values={k:("yes" if v else "no") if type(v) is bool else str(v) for k,v in asdict(settings).items()}
    values["enable_network_stats_by_default"]="no"
    text=template.decode("utf-8")
    active=False; found=set(); out=[]
    for line in text.splitlines(keepends=True):
        m=re.match(r"^\s*\[([^\]]+)\]",line)
        if m:active=m.group(1).casefold()=="netplay"
        m=re.match(r"^(\s*)([A-Za-z_]+)\s*=.*?(\r?\n)?$",line)
        if active and m and m.group(2).casefold() in values:
            key=m.group(2).casefold()
            if key in found:raise ValueError("duplicate Netplay key: "+key)
            found.add(key)
            line=f"{m.group(1)}{key}={values[key]}{m.group(3) or ''}"
        out.append(line)
    if found!=set(values):raise ValueError("Giuroll template keys missing")
    return "".join(out).encode("utf-8")

def negotiated_rollback(a,b):
    """Documented preference agreement, not a measurement or replacement netcode."""
    if any(type(x) is not int or not 0<=x<=15 for x in (a,b)):raise ValueError("rollback")
    lo,hi=sorted((a,b))
    return max(lo,min(6,hi))

def read_game_pending(path):
    """Strict, bounded game-to-launcher IPC; no executable commands accepted."""
    path=Path(path)
    with path.open("rb") as f:
        blob=f.read(1025)
    if len(blob)>1024:raise ValueError("pending settings too large")
    entries={}
    for line in blob.decode("ascii").splitlines():
        key,sep,value=line.partition("=")
        if not sep or key in entries:raise ValueError("invalid pending settings")
        entries[key]=value
    if set(entries)!={"schema","delay","rollback","target","auto","stats"} or entries["schema"]!="1":
        raise ValueError("unknown pending settings schema")
    if any(not re.fullmatch(r"[0-9]{1,2}",entries[k]) for k in ("delay","rollback","target")):
        raise ValueError("invalid integer format")
    if any(entries[k] not in ("0","1") for k in ("auto","stats")):raise ValueError("invalid boolean")
    return NetworkSettings(int(entries["delay"]),int(entries["rollback"]),entries["auto"]=="1",int(entries["target"]),entries["stats"]=="1")

def apply_game_pending(path, destination):
    """Claim one generation before saving; a new request cannot be lost."""
    path=Path(path)
    claimed=path.with_name("processing-network.txt")
    if not claimed.exists():
        try:path.rename(claimed)
        except FileNotFoundError:return None
    try:
        settings=read_game_pending(claimed)
        save_settings(destination,settings)
    except (OSError,ValueError,UnicodeError):
        if not path.exists():claimed.rename(path)
        else:claimed.replace(path.with_name("rejected-network.txt"))
        raise
    claimed.replace(path.with_name("applied-network.txt"))
    return settings
