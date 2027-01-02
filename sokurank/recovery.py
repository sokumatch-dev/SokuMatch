"""Local startup / exit diagnostics. Never store authentication tokens or replay commands."""
import configparser, json, os, re, time
from pathlib import Path
from .settings import atomic_write,extended_path

READY=b"giuroll=0.6.18\ninitialized=1\n"
ACTIVE={"offered","approval","ready","dispatching","dispatched","connected","host_auto_wait","host_confirm","probing","waiting"}
EXIT_CODES={0xC0000005:"access_violation",0xC0000409:"stack_or_fastfail",0xC000001D:"illegal_instruction",0xC0000135:"dependency_missing",0xC000007B:"invalid_image",0xC0000142:"dll_init_failed",0xC000013A:"control_c_or_console_close",0xC0000374:"heap_corruption",0xC00000FD:"stack_overflow"}

def read_small(path,limit=65536):
    with extended_path(path).open("rb") as f:b=f.read(limit+1)
    if len(b)>limit:raise ValueError("diagnostic file too large")
    return b

def read_json(path):
    v=json.loads(read_small(path))
    if not isinstance(v,dict):raise ValueError("diagnostic schema")
    return v

def write_json(path,data):
    atomic_write(path,(json.dumps(data,indent=2,ensure_ascii=False)+"\n").encode("utf-8"))

def read_marker(folder,name):
    try:return read_small(Path(folder)/name,512).decode("ascii").strip()
    except (OSError,ValueError,UnicodeError):return ""

def startup_status(folder,elapsed=0):
    folder=Path(folder)
    ready=read_marker(folder,"loader-status.txt") == READY.decode().strip()
    failure=read_marker(folder,"startup-error.txt")
    overlay=read_marker(folder,"overlay-status.txt")
    menu=bool(read_marker(folder,"menu-status.txt"))
    if failure:return {"stage":"native_error","detail":failure,"loader_ready":ready,"menu_seen":menu}
    if menu and ready:return {"stage":"network_menu","detail":overlay,"loader_ready":True,"menu_seen":True}
    if ready:return {"stage":"giuroll_ready","detail":overlay,"loader_ready":True,"menu_seen":menu}
    return {"stage":"startup_timeout" if elapsed>=25 else "starting","detail":"","loader_ready":False,"menu_seen":False}

def exit_info(code,ready,interrupted=False,requested=False):
    if code is None:return {"code":None,"hex":None,"kind":"launcher_lost"}
    value=int(code)&0xffffffff
    if requested:kind="user_forced_stop"
    elif value!=0:kind=EXIT_CODES.get(value,"abnormal_exit")
    elif interrupted:kind="exit_during_match"
    elif not ready:kind="exit_before_initialization"
    else:kind="normal_exit"
    return {"code":int(code),"hex":f"0x{value:08X}","kind":kind}

def match_snapshot(folder):
    p=configparser.ConfigParser(interpolation=None)
    try:
        p.read_string(read_small(Path(folder)/"integration-status.ini").decode("utf-16"))
        d=p["Integration"]
        out={k:d.get(k,"-")[:80] for k in ("state","match_id","terminal_reason","rematch")}
        if not re.fullmatch(r"[0-9a-f]{32}",out["match_id"]):out["match_id"]="-"
        return out
    except (OSError,ValueError,UnicodeError,KeyError,configparser.Error):return {}

def begin_session(dest,mode,lan,pid=None,*,game_path=None):
    data={"schema":1,"phase":"running" if pid else "prepared","pid":pid,"mode":mode,"lan":bool(lan),"created_at":int(time.time()),"exit":None}
    if game_path is not None:data["game_path"]=str(Path(game_path).resolve())
    write_json(Path(dest)/"session-state.json",data);return data

def mark_running(dest,pid):
    path=Path(dest)/"session-state.json";d=read_json(path)
    d.update(phase="running",pid=int(pid),started_at=int(time.time()));write_json(path,d)

def mark_launch_failed(dest,exc):
    path=Path(dest)/"session-state.json";d=read_json(path)
    if d.get("phase")!="prepared":return
    d.update(phase="ended",ended_at=int(time.time()),exit={"kind":"launch_failed","code":getattr(exc,"winerror",None),"hex":None,"error_type":type(exc).__name__})
    write_json(path,d)

def finish_session(dest,code,*,requested=False):
    dest=Path(dest);path=dest/"session-state.json"
    d=read_json(path)
    if d.get("phase")=="ended":return d
    start=startup_status(dest/"sokurank")
    match=match_snapshot(dest/"sokurank")
    report={}
    try:report=read_json(dest/"sokurank/interruption-report.json")
    except (OSError,ValueError):
        try:
            report=read_json(dest/"sokurank/active-match.json")
            write_json(dest/"sokurank/interruption-report.json",report)
        except (OSError,ValueError):report={}
    d.update(phase="ended",ended_at=int(time.time()),startup=start,match=match,
              exit=exit_info(code,start["loader_ready"],match.get("state") in ACTIVE or report.get("state")=="disputed",requested),
              recovery=report.get("status","not_applicable"),device=read_marker(dest/"sokurank","device-status.txt"),display=read_marker(dest/"sokurank","display-status.txt"))
    from .render_health import read
    render=read(dest/"sokurank",d.get("pid"))
    if render:d["last_render"]={k:v for k,v in render.items() if k!="tick"}
    write_json(path,d);return d

def windows_pid_state(pid,expected):
    """Read-only check; never signal any previous PID. Unknown fails closed."""
    if os.name!="nt" or type(pid) is not int or pid<=0:return "unknown"
    import ctypes as c
    from ctypes import wintypes as w
    k=c.WinDLL("kernel32",use_last_error=True)
    k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle.restype=w.BOOL
    k.GetExitCodeProcess.argtypes=[w.HANDLE,c.POINTER(w.DWORD)];k.GetExitCodeProcess.restype=w.BOOL
    k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD)];k.QueryFullProcessImageNameW.restype=w.BOOL
    h=k.OpenProcess(0x1000,False,pid)
    if not h:return "gone" if c.get_last_error()==87 else "unknown"
    try:
        code=w.DWORD()
        if not k.GetExitCodeProcess(h,c.byref(code)):return "unknown"
        if code.value!=259:return "gone"
        buf=c.create_unicode_buffer(32768);n=w.DWORD(len(buf))
        if not k.QueryFullProcessImageNameW(h,0,buf,c.byref(n)):return "unknown"
        return "running" if os.path.normcase(os.path.realpath(buf.value))==os.path.normcase(os.path.realpath(expected)) else "gone"
    finally:k.CloseHandle(h)

def expected_game(session,state=None):
    session=Path(session)
    if state is None:
        try:state=read_json(session/"session-state.json")
        except (OSError,ValueError):state={}
    p=state.get("game_path")
    return Path(p) if isinstance(p,str) and Path(p).is_absolute() and Path(p).name.casefold()=="th123.exe" else session/"th123.exe"

def recover_sessions(root,probe=windows_pid_state):
    root=Path(root);found=[]
    if not root.is_dir():return found
    for path in sorted(root.iterdir(),reverse=True):
        if not path.is_dir() or path.is_symlink() or getattr(path.lstat(),"st_file_attributes",0)&0x400:continue
        try:d=read_json(path/"session-state.json")
        except (OSError,ValueError):continue
        if d.get("phase")=="running":
            state=probe(d.get("pid"),expected_game(path,d))
            if state=="gone":d=finish_session(path,None)
            else:d={**d,"process_check":state}
        found.append((path,d))
    return found

def hung_window(pid):
    if os.name!="nt":return False
    import ctypes as c
    from ctypes import wintypes as w
    u=c.WinDLL("user32",use_last_error=True)
    cbtype=c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    u.EnumWindows.argtypes=[cbtype,w.LPARAM];u.EnumWindows.restype=w.BOOL
    u.GetWindowThreadProcessId.argtypes=[w.HWND,c.POINTER(w.DWORD)]
    u.IsWindowVisible.argtypes=[w.HWND];u.IsWindowVisible.restype=w.BOOL
    u.IsHungAppWindow.argtypes=[w.HWND];u.IsHungAppWindow.restype=w.BOOL
    seen=[]
    @cbtype
    def callback(hwnd,unused):
        owner=w.DWORD();u.GetWindowThreadProcessId(hwnd,c.byref(owner))
        if owner.value==pid and u.IsWindowVisible(hwnd):seen.append(bool(u.IsHungAppWindow(hwnd)))
        return True
    u.EnumWindows(callback,0)
    return bool(seen) and all(seen)

def report_scope(config):
    # Bind to a player ID and coordinator without persisting credentials.
    import hashlib
    return hashlib.sha256(json.dumps([config.get("id"),config.get("server_ip"),config.get("server_port")],separators=(",",":")).encode()).hexdigest()

def retry_interruption(folder,config,*,vote=False):
    folder=Path(folder);path=folder/"interruption-report.json";r=read_json(path)
    if r.get("schema")!=1 or r.get("scope")!=report_scope(config) or not all(isinstance(r.get(k),str) and re.fullmatch(r"[0-9a-f]{32}",r[k]) for k in ("match_id","request_id")):
        raise ValueError("前回と同じ試験アカウント・接続先を選択してください")
    from .lan_lobby import LanClient
    from .internet_lobby import InternetClient
    client=(InternetClient if "relay_ip" in config else LanClient)(config)
    try:
        if r.get("status")!="reported":
            r["state"]=client.report_game_exit(config["token"],r["match_id"],r["request_id"]);r["status"]="reported";write_json(path,r)
        details=client.details(config["token"],r["match_id"])
        if vote:
            if details.get("state")!="disputed" or details.get("reason")!="game_interrupted":raise ValueError("中断再戦の対象ではありません")
            client.rematch_vote(config["token"],r["match_id"])
        return details
    finally:client.close()
