"""Direct stock-game launch; no copied game, no injection, no original file replacement."""
import hashlib,os,uuid,shutil,subprocess,re,tempfile,struct,stat
from pathlib import Path,PureWindowsPath
from .standalone import validate_game,GIUROLL_SHA256,VENDOR,digest
from .giuroll_live import select,allowed_hashes
from .settings import atomic_write,render_ini,extended_path
from .recovery import read_json,write_json
from .swrstoys import checked,checked_relative,pe_x86,module_ini,name_is_giuroll,path_key,winmm_candidate,EXTRA_PROXIES

def assert_game_stopped():
    if os.name!="nt":raise OSError("Windows専用")
    import ctypes as c
    from ctypes import wintypes as w
    class Entry(c.Structure):
        _fields_=[("dwSize",w.DWORD),("cntUsage",w.DWORD),("th32ProcessID",w.DWORD),("th32DefaultHeapID",c.c_size_t),("th32ModuleID",w.DWORD),("cntThreads",w.DWORD),("th32ParentProcessID",w.DWORD),("pcPriClassBase",w.LONG),("dwFlags",w.DWORD),("szExeFile",w.WCHAR*260)]
    k=c.WinDLL("kernel32",use_last_error=True)
    k.CreateToolhelp32Snapshot.argtypes=[w.DWORD,w.DWORD];k.CreateToolhelp32Snapshot.restype=w.HANDLE
    k.Process32FirstW.argtypes=[w.HANDLE,c.POINTER(Entry)];k.Process32FirstW.restype=w.BOOL
    k.Process32NextW.argtypes=[w.HANDLE,c.POINTER(Entry)];k.Process32NextW.restype=w.BOOL
    k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle.restype=w.BOOL
    h=k.CreateToolhelp32Snapshot(2,0)
    if not h or h==c.c_void_p(-1).value:raise OSError("起動中の天則を確認できません")
    try:
        e=Entry();e.dwSize=c.sizeof(e)
        if not k.Process32FirstW(h,c.byref(e)):raise OSError("プロセス一覧を取得できません")
        while True:
            if e.szExeFile.casefold()=="th123.exe":raise ValueError("起動中の天則をすべて終了してください")
            if not k.Process32NextW(h,c.byref(e)):
                if c.get_last_error()!=18:raise OSError("プロセス一覧を確認できません")
                break
    finally:k.CloseHandle(h)

def _new_file(path,data):
    """Publish without replacing an existing file; on NTFS an exclusive hardlink."""
    path=Path(path);checked(path.parent)
    path=extended_path(path)
    fd,tmp=tempfile.mkstemp(prefix=".sr-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.link(tmp,path)
    finally:
        os.unlink(tmp)

def _record(session):return read_json(Path(session)/"direct-launch.json")

def _allowed(record):
    ident=record.get("id")
    if not isinstance(ident,str) or not re.fullmatch(r"[0-9a-f]{32}",ident):raise ValueError("Invalid direct launch ID")
    module_dir=record.get("module_dir","modules")
    if not isinstance(module_dir,str) or module_dir.casefold()!="modules":raise ValueError("Invalid modules directory")
    base=Path(module_dir)/("SokuRankSession-"+ident)
    session_files={(base/n).as_posix() for n in ("giuroll.dll","giuroll.ini","SokuRankModule.dll","LICENSE-giuroll.txt")}
    if record["mode"]=="standalone":return {"d3d9.dll"}
    if record.get("loader_kind")=="modloader":return session_files
    return session_files|{("SWRSToys.ini" if record.get("compat_copy") else "SokuRank-"+ident+".ini")}

def _ini_paths(root,ident):
    if not isinstance(ident,str) or not re.fullmatch(r"[0-9a-f]{32}",ident):raise ValueError("Invalid INI journal ID")
    return root/"SWRSToys.ini",root/("SokuMatch-SWRSToys-"+ident+".original.bak"),root/"SokuMatch-SWRSToys.lock"

def _hash_bytes(raw):return hashlib.sha256(raw).hexdigest()

def _ini_bytes(path):
    checked(path)
    if not path.is_file() or path.stat().st_size>128*1024:raise ValueError("Unsafe SWRSToys INI")
    return path.read_bytes()

def _install_ini(session,root,record,raw,expected_original):
    # Durable intent before the first write. Exclusive lock prevents two
    # SokuMatch sessions from replacing the same original INI.
    ini,backup,lock=_ini_paths(root,record["id"])
    original=_ini_bytes(ini)
    if _hash_bytes(original)!=expected_original:raise ValueError("元のINIが起動準備中に変更されました")
    record["ini_transaction"]={"original_sha256":expected_original,"active_sha256":_hash_bytes(raw)}
    write_json(session/"direct-launch.json",record)
    _new_file(lock,record["id"].encode("ascii"))
    # The original inode is preserved in a same-directory hardlink.
    os.link(checked(ini),backup)
    if _hash_bytes(_ini_bytes(backup))!=expected_original or _hash_bytes(_ini_bytes(ini))!=expected_original:
        raise ValueError("元のINIのバックアップ検証に失敗しました")
    atomic_write(ini,raw)
    if _hash_bytes(_ini_bytes(ini))!=record["ini_transaction"]["active_sha256"]:
        raise ValueError("一時INIの読み込み検証に失敗しました")

class IniConflictError(ValueError):
    pass

def _retain_ini(session,prefix,raw):
    # Hash-addressed, exclusive archive: rerunning a partially completed
    # recovery is safe, and a later external edit never overwrites an archive.
    target=session/(prefix+"-"+_hash_bytes(raw)+".ini")
    if target.exists() or target.is_symlink():
        if _ini_bytes(target)!=raw:raise ValueError("INI保存済みファイルの整合性を確認できません")
    else:_new_file(target,raw)
    if _ini_bytes(target)!=raw:raise ValueError("INI保存の検証に失敗しました")
    return target

def _restore_ini(session,root,record,*,stopped=assert_game_stopped,resolve_conflict=None):
    tx=record.get("ini_transaction")
    if tx is None:return
    if record.get("mode")!="swrstoys" or record.get("compat_copy") or not record.get("default_ini"):raise ValueError("Invalid INI transaction")
    ini,backup,lock=_ini_paths(root,record["id"])
    orig,active=tx.get("original_sha256"),tx.get("active_sha256")
    if not all(isinstance(h,str) and re.fullmatch("[0-9a-f]{64}",h) for h in (orig,active)):raise ValueError("Invalid INI hashes")
    current=_ini_bytes(ini);now=_hash_bytes(current)
    owner=lock.exists() or lock.is_symlink()
    if owner:
        if _ini_bytes(lock)!=record["id"].encode("ascii"):
            raise ValueError("他のSokuMatch起動がINIを使用中です。変更しません。")
    else:
        # Crash before acquiring the lock, or after fully restoring.
        if now!=orig or backup.exists() or backup.is_symlink():raise ValueError("INI復旧記録の確認が必要です。変更しません。")
        return
    if backup.exists() or backup.is_symlink():
        original=_ini_bytes(backup)
        if _hash_bytes(original)!=orig:raise ValueError("元のINIバックアップが変更されています。復旧を停止します。")
        if now==orig:
            backup.unlink()
        else:
            if now!=active:
                # Preserve changes made by the loader only if its module
                # registrations still match this session. Unknown external edits
                # must never be overwritten automatically.
                try:
                    _,_,mods,_=module_ini(current)
                    expected={k:Path(v).relative_to(root) for k,v in record["modules"].items()}
                    if mods!=expected:raise ValueError("module registrations changed")
                except (ValueError,TypeError,KeyError,AttributeError):
                    if resolve_conflict is None or resolve_conflict(session,ini) is not True:
                        raise IniConflictError("SWRSToys.iniが外部変更されました。元のバックアップを保持しています。")
                    # Never guess which registrations were real or temporary.
                    # Restore the verified pre-launch bytes only after consent;
                    # preserve both versions privately for manual reconciliation.
                    stopped()
                    if _ini_bytes(lock)!=record["id"].encode("ascii") or _ini_bytes(backup)!=original or _ini_bytes(ini)!=current:
                        raise ValueError("復旧確認中にINIが変更されました。変更せず停止します。")
                    _retain_ini(session,"SWRSToys.external-retained",current)
                    _retain_ini(session,"SWRSToys.original-retained",original)
                else:
                    archive=session/"SWRSToys.session-retained.ini"
                    if archive.exists() or archive.is_symlink():
                        if _hash_bytes(_ini_bytes(archive))!=now:raise ValueError("一時INI保存先の確認が必要です")
                    else:_new_file(archive,current)
            stopped()
            if _ini_bytes(lock)!=record["id"].encode("ascii") or _ini_bytes(backup)!=original or _ini_bytes(ini)!=current:
                raise ValueError("復旧中にINIが変更されました。変更せず停止します。")
            os.replace(backup,ini)
            if _hash_bytes(_ini_bytes(ini))!=orig:raise ValueError("元のINI復元検証に失敗しました")
    elif now!=orig:
        raise ValueError("元のINIバックアップが見つかりません。復旧を停止します。")
    # Only our own lock is removed after verified restoration.
    lock.unlink()

def cleanup_direct(session,*,stopped=assert_game_stopped,resolve_conflict=None):
    """Remove only positively recorded own added files, after all th123 processes ended."""
    session=Path(session);p=session/"direct-launch.json"
    if not p.is_file():return
    checked(session);checked(p)
    record=_record(session)
    if record.get("cleaned"):return
    stopped()
    game=validate_game(record["game"]);root=game.parent;allowed=_allowed(record)
    if record.get("compat_copy") and (root.parent.resolve()!=session.parent.resolve() or not re.fullmatch(r"compat-[0-9a-f]{16}",root.name) or not (root/"sokurank-copy.json").is_file()):
        raise ValueError("専用コピーの記録が不正です。元のINIは変更しません。")
    owned=record.get("owned",{})
    if not isinstance(owned,dict) or not set(owned)<=allowed:raise ValueError("Unsafe direct launch journal")
    _restore_ini(session,root,record,stopped=stopped,resolve_conflict=resolve_conflict)
    if record.get("loader_kind")=="modloader":
        from .modloader_tx import restore
        restore(session,root,record,stopped=stopped,resolve_conflict=resolve_conflict)
    retained=[]
    for rel,expected in owned.items():
        f=root/rel
        if f.exists() or f.is_symlink():
            f=checked_relative(root,Path(rel))
            if digest(f)!=expected:
                if rel=="d3d9.dll":raise ValueError("追加ローダーが変更されました。自動削除しません: "+rel)
                retained.append(rel);continue
            f.unlink()
    if record["mode"]=="swrstoys":
        sub=root/record.get("module_dir","modules")/("SokuRankSession-"+record["id"])
        if sub.is_dir() and not sub.is_symlink():
            checked(sub)
            try:sub.rmdir()
            except OSError:pass
    record["retained"]=retained;record["cleaned"]=True;write_json(p,record)

def recover_direct(sessions,*,stopped=assert_game_stopped,resolve_conflict=None):
    for path in Path(sessions).glob("direct-*"):
        if path.is_dir() and not path.is_symlink() and (path/"direct-launch.json").is_file():
            cleanup_direct(path,stopped=stopped,resolve_conflict=resolve_conflict)

def _swr_config(game,ident,giuroll_sha,*,safe_mode=False,isolate_ap=False):
    from .mod_plan import analyze
    lines,end,enc,rows,active,disabled=analyze(game.parent,safe=safe_mode,isolate_ap=isolate_ap,hashes=allowed_hashes()|{giuroll_sha})
    blocked=[r for r in rows.values() if r["decision"]=="block"]
    if blocked:
        raise ValueError("MOD構成の要確認: "+" / ".join(r["key"]+" ("+r["reason"]+")" for r in blocked)+"\nOPEN_SETUP.bat のMOD構成診断、または MOD_SAFE.bat で切り分けてください。")
    base=Path("modules")/("SokuRankSession-"+ident)
    gr=base/"giuroll.dll";mod=base/"SokuRankModule.dll"
    start=next(i for i,l in enumerate(lines) if l.strip().startswith("[") and l.strip().endswith("]") and l.strip()[1:-1].strip().casefold()=="module")
    nl="\r\n" if any(x.endswith("\r\n") for x in lines) else "\n"
    for i in range(start+1,end):
        line=lines[i].strip()
        if line.startswith("#"):lines[i]="; "+lines[i].lstrip()
        elif line and not line.startswith(";") and "=" in line and line.split("=",1)[0].strip().casefold() in disabled:lines[i]="; disabled for SokuRank: "+lines[i].lstrip()
    if not lines[start].endswith(("\n","\r")):lines[start]+=nl
    if end and not lines[end-1].endswith(("\n","\r")):lines[end-1]+=nl
    lines[end:end]=["SokuRank="+str(PureWindowsPath(*mod.parts))+nl]
    lines[start+1:start+1]=["SokuRankGiuroll="+str(PureWindowsPath(*gr.parts))+nl]
    raw="".join(lines).encode(enc);_,_,registered,_=module_ini(raw)
    if list(registered.items())!=list({"sokurankgiuroll":gr,**active,"sokurank":mod}.items()):raise ValueError("SWRSToys registration mismatch")
    return raw,gr,mod,registered,disabled

def prepare_direct(game,sessions,settings,proxy,*,swrstoys=False,module=None,trusted_winmm=None,stopped=assert_game_stopped,stock_giuroll=False,safe_mode=False,compat_copy=False,copy_progress=None,isolate_ap=False,default_ini=False,selective_approval=None):
    game=validate_game(game);source=game;root=game.parent;sessions=Path(sessions).resolve()
    from . import modloader as ml
    from . import modloader_tx as mtx
    stopped();recover_direct(sessions,stopped=stopped)
    json_mode=ml.detected(root)
    if selective_approval is not None and not json_mode:
        raise ValueError("一時除外はSokuModLoader環境専用です")
    if json_mode:
        if not swrstoys or compat_copy:raise ValueError("SokuModLoader専用起動方式が必要です")
        ml.check_loader(root)
        default_ini=False # Never honor a remembered legacy fallback in JSON mode.
    if ml.present(ml.entry(root,ml.LOCK_NAME)):
        raise ValueError("前回のSokuModLoader設定復旧が必要です。元のSokuMatchから復旧してください。")
    if default_ini and (not swrstoys or compat_copy):raise ValueError("Invalid direct INI mode")
    if (root/"SokuMatch-SWRSToys.lock").exists() or (root/"SokuMatch-SWRSToys.lock").is_symlink() or any(root.glob("SokuMatch-SWRSToys-*.original.bak")):
        raise ValueError("前回のSokuMatchのINI復旧が必要です。元のSokuMatchフォルダーから起動し直してください。")
    original_hash=_hash_bytes(_ini_bytes(root/"SWRSToys.ini")) if default_ini else None
    selected,giuroll_hash=select(VENDOR,stock_giuroll)
    if not all((root/n).is_file() for n in ("th123a.dat","th123b.dat","th123c.dat")):raise ValueError("ゲームデータ不足")
    extra=sorted(p.name for p in root.iterdir() if p.name.casefold() in EXTRA_PROXIES-{"winmm.dll"})
    if extra:raise ValueError("追加プロキシDLLは未検証です: "+", ".join(extra))
    win=winmm_candidate(root)
    if win and (not swrstoys or win[1]!=trusted_winmm):raise ValueError("既存winmm.dllの確認が必要です")
    ident=uuid.uuid4().hex
    config=None
    json_config=ml.session_config(root,ident,allowed_hashes()|{giuroll_hash},safe=safe_mode,isolate_ap=isolate_ap,selective_approval=selective_approval) if json_mode else None
    if compat_copy:
        if not swrstoys:raise ValueError("専用コピーはSWRSToys環境専用です")
        from .compat_copy import copy_game
        base_ini_hash=digest(checked(root/"SWRSToys.ini"))
        config=_swr_config(source,ident,giuroll_hash,safe_mode=safe_mode,isolate_ap=isolate_ap)
        if digest(checked(root/"SWRSToys.ini"))!=base_ini_hash:raise ValueError("元のINIが変更されました")
        _,_,_,registered,_=config
        active={k:p for k,p in registered.items() if k not in {"sokurank","sokurankgiuroll"}}
        game=copy_game(source,sessions,active,trusted_winmm=trusted_winmm,expected_ini_hash=base_ini_hash,progress=copy_progress);root=game.parent
        if any(p.name.casefold() in EXTRA_PROXIES-{"winmm.dll"} for p in root.iterdir()):raise ValueError("専用コピーに未検証の追加プロキシがあります")
        win=winmm_candidate(root)
        if win and win[1]!=trusted_winmm:raise ValueError("コピー側winmm.dllが変更されています")
        # SWRSToys may save settings on exit, changing the generated INI.
        # copy_game verified this exact private runtime, NOT the source game.
        # All game processes were checked stopped and recovery ran above.
        # Preserve the previous file byte-for-byte under a fresh name.
        leftover=root/"SWRSToys.ini"
        if leftover.exists() or leftover.is_symlink():
            stopped()
            if root==source.parent or root.parent!=sessions or not re.fullmatch(r"compat-[0-9a-f]{16}",root.name):
                raise ValueError("専用実行環境の識別に失敗しました。元のINIは変更しません。")
            checked(root);checked(leftover)
            if not stat.S_ISREG(leftover.stat().st_mode):
                raise ValueError("専用実行環境の残存INIが通常のファイルではありません。")
            backup=root/("SWRSToys.retained-"+ident+".ini")
            # Hardlink provides an exclusive, non-overwriting backup before
            # removal of the old filename. A failed unlink preserves both.
            os.link(leftover,backup)
            leftover.unlink()
    session=sessions/("direct-"+ident);ipc=session/"sokurank"
    ipc.mkdir(parents=True,exist_ok=False)
    settings_bytes=render_ini((VENDOR/"giuroll-default.ini").read_bytes(),settings);atomic_write(ipc/"giuroll.ini",settings_bytes)
    record={"schema":1,"id":ident,"game":str(game),"mode":"swrstoys" if swrstoys else "standalone","giuroll_sha256":giuroll_hash,"safe_mode":bool(safe_mode),"owned":{},"cleaned":False,"modules":{},"compat_copy":bool(compat_copy),"default_ini":bool(default_ini),"source_game":str(source)}
    if json_mode:
        record.update(loader_kind="modloader",module_dir=ml.entry(root,"modules").name)
    journal=session/"direct-launch.json";write_json(journal,record)
    def add(rel,data):
        if rel.as_posix() not in _allowed(record):raise ValueError("Invalid added file")
        path=root/rel
        if json_mode:
            if ml.present(path):raise FileExistsError("既存のMODは上書きしません")
            # Durable intent before writing to our exclusive session directory.
            record["owned"][rel.as_posix()]=hashlib.sha256(data).hexdigest();write_json(journal,record)
            _new_file(path,data)
        else:
            _new_file(path,data)
            record["owned"][rel.as_posix()]=hashlib.sha256(data).hexdigest();write_json(journal,record)
    try:
        if swrstoys:
            if json_mode:
                original,raw,gr,mod,registered,disabled=json_config
                mtx.begin(session,root,record,original,raw,stopped=stopped)
            else:
                raw,gr,mod,registered,disabled=config or _swr_config(game,ident,giuroll_hash,safe_mode=safe_mode,isolate_ap=isolate_ap)
            pe_x86(Path(module))
            if len(str(root/("SokuRank-"+ident+".ini")))>=250 or any(len(str(root/p))>=250 for p in registered.values()):raise ValueError("SWRSToys path too long")
            modules=root/record.get("module_dir","modules");modules.mkdir(exist_ok=True);checked(modules)
            (root/gr.parent).mkdir(exist_ok=False)
            add(gr,selected.read_bytes());add(gr.parent/"giuroll.ini",settings_bytes)
            add(gr.parent/"LICENSE-giuroll.txt",(VENDOR/"LICENSE-giuroll.txt").read_bytes());add(mod,Path(module).read_bytes())
            cfg=Path("SWRSToys.ini" if compat_copy or default_ini else "SokuRank-"+ident+".ini")
            if json_mode:
                record["modloader_settings"]=str(ml.entry(root,ml.JSON_NAME))
            else:
                if not default_ini:add(cfg,raw)
                record["ini"]=str(root/cfg)
            record.update(autopunch_isolation=bool(isolate_ap),giuroll=str(root/gr),rank_module=str(root/mod),modules={k:str(root/p) for k,p in registered.items()},disabled_count=len(disabled),disabled_modules=list(disabled))
        else:
            if any(p.name.casefold()=="d3d9.dll" for p in root.iterdir()):raise ValueError("既存d3d9.dllは上書きしません。SWRSToys方式を選ぶか、対応環境を使用してください。")
            if Path(proxy).name.lower()!="d3d9.dll":raise ValueError("SokuRank loader required")
            atomic_write(ipc/"giuroll.dll",selected.read_bytes())
            atomic_write(ipc/"LICENSE-giuroll.txt",(VENDOR/"LICENSE-giuroll.txt").read_bytes())
            add(Path("d3d9.dll"),Path(proxy).read_bytes());record.update(giuroll=str(ipc/"giuroll.dll"),disabled_count=0)
        record["proxy"]=str(ml.entry(root,"d3d9.dll") if json_mode else root/"d3d9.dll")
        record["load_hashes"]={p:digest(p) for p in [record["proxy"],*record["modules"].values(),*([str(win[0])] if win else [])]}
        if selective_approval is not None:
            # Verify captured hashes against the exact approved active binaries.
            expected={str(root/rel):h for _,rel,h in selective_approval.active_hashes}
            expected[record["proxy"]]=selective_approval.proxy_sha256
            if win:
                expected[str(win[0])]=selective_approval.winmm_sha256
            if any(record["load_hashes"].get(p)!=h for p,h in expected.items()):
                raise ValueError("承認後にMOD DLLが変更されました")
            record["selective_excluded"]=[{"file":p,"reason":r} for p,r in selective_approval.blocked]
        write_json(journal,record)
        if default_ini:_install_ini(session,root,record,raw,original_hash)
        if json_mode:
            # Replan against the original settings after staging, to catch a
            # MOD change between read-only classification and hash capture.
            if ml.session_config(root,ident,allowed_hashes()|{giuroll_hash},safe=safe_mode,isolate_ap=isolate_ap,selective_approval=selective_approval)!=json_config:
                raise ValueError("MOD構成が起動準備中に変更されました")
            mtx.install(session,root,record,stopped=stopped)
        return session
    except BaseException:
        cleanup_direct(session,stopped=stopped)
        raise

def launch_direct(session,*,lan_test=False,display_mode="original"):
    record=_record(session);game=validate_game(record["game"]);assert_game_stopped()
    if record.get("cleaned"):raise ValueError("終了済みセッション")
    from . import modloader as ml
    json_mode=record.get("loader_kind")=="modloader"
    if json_mode:
        from .modloader_tx import verify_prepared
        ml.check_loader(game.parent)
        staged=verify_prepared(session,game.parent,record)
        ml.verify_registration(game.parent,record,staged)
        # A new root proxy can be loaded outside the JSON registration list.
        root=game.parent
        if {p.name.casefold() for p in root.iterdir()} & (EXTRA_PROXIES-{"winmm.dll"}):
            raise ValueError("追加プロキシDLLが起動前に変更されました")
        current_win=winmm_candidate(root)
        recorded_win={p:h for p,h in record["load_hashes"].items()
                      if Path(p).parent==root and Path(p).name.casefold()=="winmm.dll"}
        if recorded_win!=({str(current_win[0]):current_win[1]} if current_win else {}):
            raise ValueError("winmm.dllが起動前に変更されました")
    else:
        ml.require_legacy_loader(game.parent)
        if ml.present(ml.entry(game.parent,ml.LOCK_NAME)):raise ValueError("SokuModLoader設定復旧が必要です")
    if record.get("default_ini"):
        ini,backup,lock=_ini_paths(game.parent,record["id"])
        tx=record["ini_transaction"]
        if (_ini_bytes(lock)!=record["id"].encode("ascii") or _hash_bytes(_ini_bytes(backup))!=tx["original_sha256"] or _hash_bytes(_ini_bytes(ini))!=tx["active_sha256"]):raise ValueError("一時INIの整合性が確認できません")
    for rel,h in record["owned"].items():
        if rel not in _allowed(record) or digest(checked_relative(game.parent,Path(rel)))!=h:raise ValueError("起動準備ファイルが変更されました")
    if record.get("giuroll_sha256",GIUROLL_SHA256) not in allowed_hashes() or digest(record["giuroll"])!=record.get("giuroll_sha256",GIUROLL_SHA256):raise ValueError("Giuroll mismatch")
    for path,h in record["load_hashes"].items():
        if digest(checked(Path(path)))!=h:raise ValueError("MOD DLLが起動前に変更されました")
    env={k:v for k,v in os.environ.items() if k.upper() not in ("SWRSTOYS","SOKURANK_SWRSTOYS","SOKURANK_GIUROLL_PATH","SOKURANK_DISPLAY_MODE","SOKURANK_SESSION_DIR","SOKURANK_DIRECT")}
    from .display import launch_display_env,effective_display_mode,windowresizer_registered
    env.update(launch_display_env(effective_display_mode(session,display_mode)))
    env["SOKURANK_DISPLAY_LOCK"]="1" if windowresizer_registered(session) else "0"
    env.update(SOKURANK_EXPERIMENTAL="1",SOKURANK_DIRECT="1",SOKURANK_SESSION_DIR=str(Path(session).resolve()),SOKURANK_LAN_TEST="1" if lan_test else "0")
    if record["mode"]=="swrstoys":
        env.update(SOKURANK_SWRSTOYS="1",SOKURANK_GIUROLL_PATH=record["giuroll"])
        if not json_mode:env["SWRSTOYS"]=record["ini"]
    if json_mode:
        # Narrow the check-to-launch window (external programs must also be closed).
        assert_game_stopped()
        verify_prepared(session,game.parent,record)
    return subprocess.Popen([str(game)],cwd=game.parent,env=env)
