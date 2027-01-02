"""Private read-only compatibility evidence; never claims a live pass from fixtures."""
import os, ctypes as c, json, time
from pathlib import Path
from datetime import datetime,timezone,timedelta
from .recovery import read_json,read_marker,write_json,windows_pid_state,expected_game
from .swrstoys import BUNDLED_REL,RANK_REL,module_ini
from .standalone import GIUROLL_SHA256,digest
from .giuroll_live import allowed_hashes
from .tskdb import load_history

def module_paths(pid,expected):
    if os.name!="nt":raise OSError("Windows実機のみ")
    if windows_pid_state(pid,expected)!="running":raise ValueError("対象の天則PIDを確認できません")
    from ctypes import wintypes as w
    class Entry(c.Structure):
        _fields_=[("dwSize",w.DWORD),("th32ModuleID",w.DWORD),("th32ProcessID",w.DWORD),("GlblcntUsage",w.DWORD),("ProccntUsage",w.DWORD),("modBaseAddr",c.c_void_p),("modBaseSize",w.DWORD),("hModule",w.HMODULE),("szModule",w.WCHAR*256),("szExePath",w.WCHAR*260)]
    k=c.WinDLL("kernel32",use_last_error=True)
    k.CreateToolhelp32Snapshot.argtypes=[w.DWORD,w.DWORD];k.CreateToolhelp32Snapshot.restype=w.HANDLE
    k.Module32FirstW.argtypes=[w.HANDLE,c.POINTER(Entry)];k.Module32FirstW.restype=w.BOOL
    k.Module32NextW.argtypes=[w.HANDLE,c.POINTER(Entry)];k.Module32NextW.restype=w.BOOL
    k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle.restype=w.BOOL
    h=k.CreateToolhelp32Snapshot(0x8|0x10,pid)
    if h==c.c_void_p(-1).value or not h:raise OSError("モジュール一覧を取得できません")
    try:
        entry=Entry();entry.dwSize=c.sizeof(entry);paths=[]
        ok=k.Module32FirstW(h,c.byref(entry))
        if not ok:raise OSError("モジュール一覧を読み取れません")
        while ok:
            paths.append(entry.szExePath)
            if len(paths)>2048:raise ValueError("Too many modules")
            entry.dwSize=c.sizeof(entry);ok=k.Module32NextW(h,c.byref(entry))
        if c.get_last_error()!=18:raise OSError("途中でモジュール一覧を取得できません")
        if windows_pid_state(pid,expected)!="running":raise ValueError("対象ゲームが終了しました")
        return paths
    finally:k.CloseHandle(h)

def path_id(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path))).replace("\\","/").casefold()

def known_mod_status(modules, loaded):
    from pathlib import PureWindowsPath
    result={}
    for name in ("OIOverlay","ScoreTransfer"):
        matches=[p for p in modules.values() if isinstance(p,str) and PureWindowsPath(p).stem.casefold()==name.casefold()]
        result[name]="loaded" if any(path_id(p) in loaded for p in matches) else "not_loaded" if matches else "not_registered"
    return result

def assess_modules(session,paths):
    session=Path(session)
    if (session/"direct-launch.json").is_file():
        record=read_json(session/"direct-launch.json");loaded={path_id(x) for x in paths}
        wanted=Path(record["giuroll"]);expected=path_id(wanted);sw=record["mode"]=="swrstoys"
        other=[x for x in paths if "giuroll" in Path(x).name.casefold() and path_id(x)!=expected]
        from .mod_plan import giuroll_identity
        from .swrstoys import checked_relative
        root=Path(record["game"]).parent.resolve()
        registered={path_id(p) for p in record["modules"].values()}|{expected,path_id(record["proxy"])}
        aliases=[];unexpected=[];uninspected=0
        for x in dict.fromkeys(paths):
            if path_id(x) in registered:continue
            try:
                rel=Path(x).resolve(strict=True).relative_to(root)
                if Path(x).suffix.casefold()!=".dll":continue
                if len(unexpected)>=128:uninspected+=1;continue
                unexpected.append(rel.as_posix())
                f=checked_relative(root,rel)
                if f.stat().st_size<=32*1024*1024 and giuroll_identity(f) and path_id(x) not in {path_id(y) for y in other}:aliases.append(rel.as_posix())
            except (OSError,ValueError):continue
        return {"schema":1,"observed_at":int(time.time()),"mode":record["mode"],"loader_kind":record.get("loader_kind","legacy"),"default_ini":bool(record.get("default_ini")),
                "autopunch_isolation":record.get("autopunch_isolation",False),
                "autopunch_named_count":sum(Path(x).stem.casefold().replace("-","").replace("_","")=="autopunch" for x in paths),
                "builtin_giuroll_loaded":expected in loaded and wanted.is_file() and digest(wanted)==record.get("giuroll_sha256",GIUROLL_SHA256) and record.get("giuroll_sha256",GIUROLL_SHA256) in allowed_hashes(),
                "giuroll_settings_api":read_marker(session/"sokurank","giuroll-settings-api.txt") or "unobserved",
                "other_named_giuroll_count":len(other),"other_alias_giuroll_count":len(aliases),"unexpected_local_dlls":unexpected,"uninspected_local_count":uninspected,"safe_mode":record.get("safe_mode",False),"disabled_modules":record.get("disabled_modules",[]),"proxy_loaded":path_id(record["proxy"]) in loaded,
                "sokurank_module_loaded":path_id(record["rank_module"]) in loaded if sw else None,
                "known_mods":known_mod_status(record["modules"],loaded),
                "configured_modules":[{"key":k,"loaded":path_id(p) in loaded} for k,p in record["modules"].items()],
                "loader_initialized":read_marker(session/"sokurank","loader-status.txt")=="giuroll=0.6.18\ninitialized=1"}
    sw=(session/"sokurank/swrstoys-session.json").is_file()
    wanted=session/(BUNDLED_REL if sw else Path("sokurank/giuroll.dll"))
    loaded={path_id(x) for x in paths}
    expected=path_id(wanted)
    other=[x for x in paths if "giuroll" in Path(x).name.casefold() and path_id(x)!=expected]
    builtin=expected in loaded and wanted.is_file() and digest(wanted)==GIUROLL_SHA256
    configured=[]
    if sw:
        _,_,mods,_=module_ini((session/"SWRSToys.ini").read_bytes())
        configured=[{"key":k,"loaded":path_id(session/p) in loaded} for k,p in mods.items()]
    return {"schema":1,"observed_at":int(time.time()),"mode":"swrstoys" if sw else "standalone",
            "builtin_giuroll_loaded":builtin,"other_named_giuroll_count":len(other),"proxy_loaded":path_id(session/"d3d9.dll") in loaded,
            "sokurank_module_loaded":path_id(session/RANK_REL) in loaded if sw else None,"configured_modules":configured,
            "loader_initialized":read_marker(session/"sokurank","loader-status.txt")=="giuroll=0.6.18\ninitialized=1"}

def menu_evidence(session):
    folder=Path(session)/"sokurank"
    raw=read_marker(folder,"menu-check.txt")
    try:
        data=dict(line.split("=",1) for line in raw.splitlines())
        if data.pop("schema")!="1" or set(data)!={"frames","failures","actions","returns"}:raise ValueError
        counts={k:int(v) for k,v in data.items()}
        if any(v<0 for v in counts.values()):raise ValueError
    except (ValueError,KeyError):counts={}
    ownership={}
    try:
        d=dict(line.split("=",1) for line in read_marker(folder,"menu-input-status.txt").splitlines())
        if d.pop("schema")!="1" or set(d)!={"owner","blocked_native_updates","released_frames"}:raise ValueError
        owner=d.pop("owner")
        if owner not in {"native","opening","rank","drain"}:raise ValueError
        ownership={k:int(v) for k,v in d.items()}
        if any(not 0<=v<=10**9 for v in ownership.values()):raise ValueError
        ownership["owner"]=owner
    except (ValueError,KeyError):ownership={}
    hook=read_marker(folder,"menu-hook-status.txt")
    return {"hook_status":"exclusive_ready" if hook=="process_slot=2\nrender_slot=3\nexclusive_ready=1" else hook if hook in {"conflict_or_unsupported","install_failed","hook_lost_runtime"} else "unknown",
            "ownership":ownership,
            "capture_status":read_marker(folder,"menu-capture-status.txt") if read_marker(folder,"menu-capture-status.txt") in {"saved","unavailable"} else "unknown",
            "render_evidence":bool(counts.get("frames")),"input_evidence":bool(counts.get("actions")),
            "return_evidence":bool(counts.get("returns")),"counts":counts,"display":read_marker(folder,"display-status.txt") or "original_or_unknown"}

def compare_tsk(session,db):
    session=Path(session);state=read_json(session/"session-state.json")
    start=datetime.fromtimestamp(state["created_at"])-timedelta(seconds=2)
    end=datetime.fromtimestamp(state.get("ended_at",time.time()))+timedelta(seconds=20)
    rows=[r for r in load_history(db,limit=10000) if start<=datetime.fromisoformat(r["local_time"])<=end]
    keys=("self_profile","self_character","self_rounds","opponent_profile","opponent_character","opponent_rounds")
    events=[];suspected=0
    with (session/"observation.jsonl").open("rb") as f:
        for i,line in enumerate(f):
            if i>=100000 or len(line)>16384:raise ValueError("observation log exceeds limit")
            try:e=json.loads(line)
            except (ValueError,UnicodeError):continue
            if e.get("event")=="duplicate_ko_suspected":suspected+=1
            elif e.get("event")=="result_candidate":events.append(e)
    # A row can only verify a candidate if both have exactly one possible match.
    # Never let processing order convert a duplicate event into a false match.
    from collections import defaultdict,Counter
    index=defaultdict(list)
    for i,r in enumerate(rows):
        index[tuple(r[k] for k in keys)].append((i,datetime.fromisoformat(r["local_time"])))
    by_event=[];degree=Counter()
    for e in events:
        try:
            t=datetime.fromisoformat(e["observed_at"]).astimezone().replace(tzinfo=None)
            candidates=[i for i,dt in index[tuple(e.get(k) for k in keys)] if abs((dt-t).total_seconds())<=20]
        except (ValueError,TypeError,KeyError):candidates=[]
        by_event.append(candidates);degree.update(candidates)
    used={c[0] for c in by_event if len(c)==1 and degree[c[0]]==1}
    matched=len(used);unmatched=sum(not c for c in by_event)
    ambiguous=len(events)-matched-unmatched
    return {"sokurank_candidates":len(events),"tsk_rows_in_session":len(rows),"unique_matches":matched,"ambiguous_matches":ambiguous,
            "unmatched_sokurank":unmatched,"unused_tsk_rows":len(rows)-len(used),"sokurank_duplicate_suspicions":suspected,
            "verified":False,"ranked":False,"limited_to_latest_tsk_rows":10000}

def report(session,db=None,*,live_pid=None):
    session=Path(session)
    if live_pid:
        modules=assess_modules(session,module_paths(live_pid,expected_game(session)))
        write_json(session/"module-check.json",modules)
    else:
        try:modules=read_json(session/"module-check.json")
        except (OSError,ValueError):modules=None
    result={"schema":1,"module_snapshot":modules,"menu":menu_evidence(session),"tensokukan":compare_tsk(session,db) if db else None,
            "manual_visual_and_controller_test_required":True,"ranked":False}
    write_json(session/"compatibility-check.json",result);return result
