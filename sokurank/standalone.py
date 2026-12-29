"""Experimental isolated launch: stock 1.10a and pinned Giuroll, optionally user SWRSToys.
Launcher only writes to the private copy and starts the copied game; third-party modules are not sandboxed.
"""
from pathlib import Path
import hashlib, os, shutil, subprocess, tempfile, sys
from .settings import atomic_write, render_ini

ROOT=Path(__file__).resolve().parents[1]
VENDOR=Path(getattr(sys,"_MEIPASS",ROOT))/"vendor"/"giuroll"
GAME_MD5="df35d1fbc7b583317adabe8cd9f53b2e"
GIUROLL_SHA256="0323810b627b79f119b9d7eda929731d3dd6f9b433827ad2980ff26b53539061"

def digest(path, algorithm="sha256"):
    h=hashlib.new(algorithm)
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def validate_game(path):
    p=Path(path).resolve(strict=True)
    if p.name.lower()!="th123.exe" or not p.is_file():raise ValueError("th123.exe を選択してください")
    if digest(p,"md5")!=GAME_MD5:raise ValueError("Giuroll 0.6.18 の CheckVersion に一致しないゲームです（標準1.10aのみ）")
    return p

def prepare_session(game, destination, settings, proxy, *, swrstoys=False, module=None, trusted_winmm=None):
    game=validate_game(game)
    dest=Path(destination).resolve()
    if dest.exists():raise FileExistsError("既存フォルダーには書き込みません")
    if game.parent==dest or game.parent in dest.parents or dest in game.parent.parents:
        raise ValueError("元ゲームとは別のフォルダーを選択")
    if not swrstoys:
        proxy=Path(proxy).resolve(strict=True)
        if proxy.name.lower()!="d3d9.dll":raise ValueError("独自ローダーのビルドが必要")
    if digest(VENDOR/"giuroll.dll")!=GIUROLL_SHA256:raise ValueError("Giuroll バイナリが一致しません")
    # Copy only game archives and selected stock settings. No third-party DLLs.
    data=[x for x in game.parent.iterdir() if x.is_file() and not x.is_symlink() and x.name.lower() in {
        "th123a.dat","th123b.dat","th123c.dat","score123.dat","config123.ini","configex123.ini"}]
    if not {"th123a.dat","th123b.dat","th123c.dat"} <= {x.name.lower() for x in data}:
        raise ValueError("ゲームの標準アーカイブが不足しています")
    dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(prefix=".sokurank-",dir=dest.parent))
    try:
        shutil.copy2(game,tmp/"th123.exe")
        for x in data:shutil.copy2(x,tmp/x.name)
        (tmp/"sokurank").mkdir()
        if swrstoys:
            from .swrstoys import stage
            stage(game.parent,tmp,module,settings,VENDOR,GIUROLL_SHA256,trusted_winmm=trusted_winmm)
        else:
            from .swrstoys import copy_stock_profiles
            copy_stock_profiles(game.parent,tmp)
            shutil.copy2(proxy,tmp/"d3d9.dll")
            for name in ("giuroll.dll","LICENSE-giuroll.txt"):
                shutil.copy2(VENDOR/name,tmp/"sokurank"/name)
            atomic_write(tmp/"sokurank"/"giuroll.ini",render_ini((VENDOR/"giuroll-default.ini").read_bytes(),settings))
        # Destination is a new private game copy, not a release artifact.
        if dest.exists():raise FileExistsError(dest)
        tmp.rename(dest)
    finally:
        if tmp.exists():shutil.rmtree(tmp)
    return dest

# Only these app-owned files survive in the IPC directory between runs.
PREVIOUS_PROXY_SHA="86a0e71a12ff5133d0f527382903ff7d83d4470124ca9faf562138aee31b3552"
RUNTIME_KEEP={"giuroll.dll","giuroll.ini","license-giuroll.txt","swrstoys-session.json"}
ROOT_LOGS=("observation.jsonl","battle-transitions.jsonl","observation-error.txt","startup-probe.json","compatibility-check.json","module-check.json")
def _archive_runtime_logs(runtime,old):
    """Resumable, same-volume moves. No game data or executable is archived.
    Keep the ended state in runtime until the next begin_session overwrites it.
    """
    import uuid,re
    from .recovery import write_json
    from .swrstoys import checked
    state=runtime/"session-state.json"
    if old.get("archive_complete"):return
    ident=old.get("archive_id")
    if ident is None:
        ident=uuid.uuid4().hex;old["archive_id"]=ident;write_json(state,old)
    if not isinstance(ident,str) or not re.fullmatch(r"[0-9a-f]{32}",ident):raise ValueError("ログ退避IDが不正")
    archive=runtime.parent/("history-"+ident)
    archive.mkdir(exist_ok=True);checked(archive)
    logdir=archive/"sokurank";logdir.mkdir(exist_ok=True);checked(logdir)
    def move(src,dst):
        if not src.exists() and not src.is_symlink():return
        checked(src)
        if dst.exists() or dst.is_symlink():raise ValueError("ログ退避先が競合しています")
        src.rename(dst)
    ipc=checked(runtime/"sokurank")
    for item in list(ipc.iterdir()):
        if item.name.casefold() not in RUNTIME_KEEP:move(item,logdir/item.name)
    for name in ROOT_LOGS:move(runtime/name,archive/name)
    write_json(archive/"session-state.json",old)
    old["archive_complete"]=True;write_json(state,old)

def _write_if_changed(path,data):
    from .swrstoys import checked
    checked(path)
    if path.read_bytes()!=data:atomic_write(path,data)

def _refresh_runtime(runtime,game,settings,proxy,options):
    from .recovery import read_json,write_json
    from .swrstoys import checked,checked_relative,launch_env,pe_x86,BUNDLED_REL,RANK_REL,sha,EXTRA_PROXIES
    mode="swrstoys" if options.get("swrstoys",False) else "standalone"
    source=os.path.normcase(str(game))
    meta_path=runtime/"runtime-config.json"
    ipc=checked(runtime/"sokurank")
    validate_game(checked(runtime/"th123.exe"))
    for name in ("th123a.dat","th123b.dat","th123c.dat"):
        if not checked(runtime/name).is_file() or not (game.parent/name).is_file():raise ValueError("ゲームの標準アーカイブが不足しています")
    swr=(ipc/"swrstoys-session.json").is_file()
    if swr!=(mode=="swrstoys"):raise ValueError("既存実行環境とMOD方式が異なります。切替時のみ別の配布フォルダーを使用してください。")
    previous=read_json(checked(meta_path)) if meta_path.exists() else None
    if previous and (previous.get("schema")!=1 or previous.get("source")!=source or previous.get("mode")!=mode):
        raise ValueError("元ゲームまたはMOD方式が変更されています。既存環境は上書きしません。")
    if digest(VENDOR/"giuroll.dll")!=GIUROLL_SHA256:raise ValueError("Giuroll バイナリが一致しません")
    if swr:
        # Validate previously registered DLLs and configuration before changing managed files.
        launch_env(runtime,GIUROLL_SHA256,allow_managed_settings=True)
        record=read_json(checked(ipc/"swrstoys-session.json"))
        trusted=options.get("trusted_winmm")
        if ("winmm.dll" in record["extra_proxy_files"] and record["files"]["winmm.dll"]!=trusted) or (trusted and "winmm.dll" not in record["extra_proxy_files"]):
            raise ValueError("winmm.dll の構成が変更されました。既存環境は上書きしません。")
        module=Path(options["module"]);pe_x86(module)
        for rel in (BUNDLED_REL.parent/"giuroll.ini",Path("sokurank/giuroll.ini")):
            f=checked_relative(runtime,rel);_write_if_changed(f,render_ini(f.read_bytes(),settings))
            record["files"][rel.as_posix()]=sha(f)
        f=checked_relative(runtime,RANK_REL);_write_if_changed(f,module.read_bytes());record["files"][RANK_REL.as_posix()]=sha(f)
        write_json(ipc/"swrstoys-session.json",record);launch_env(runtime,GIUROLL_SHA256)
        managed=sha(f)
    else:
        proxy=Path(proxy).resolve(strict=True)
        if proxy.name.lower()!="d3d9.dll":raise ValueError("独自ローダーのビルドが必要")
        if any(x.name.casefold() in EXTRA_PROXIES for x in runtime.iterdir()):raise ValueError("追加プロキシDLLは未検証")
        dll=checked(runtime/"d3d9.dll");old_hash=digest(dll);new_hash=digest(proxy)
        if old_hash!=new_hash and old_hash!=(previous or {}).get("managed_sha") and old_hash!=PREVIOUS_PROXY_SHA:
            raise ValueError("既存ローダーの出所を確認できません")
        if digest(checked(ipc/"giuroll.dll"))!=GIUROLL_SHA256:raise ValueError("内蔵Giurollが変更されています")
        cfg=checked(ipc/"giuroll.ini");_write_if_changed(cfg,render_ini(cfg.read_bytes(),settings))
        _write_if_changed(dll,proxy.read_bytes());managed=new_hash
    write_json(meta_path,{"schema":1,"source":source,"mode":mode,"managed_sha":managed})

def prepare_runtime(game, sessions, settings, proxy, **options):
    """Create the private game once, then reuse it; archive only per-run IPC/logs."""
    from .recovery import read_json,windows_pid_state,write_json
    from .swrstoys import checked
    game=validate_game(game)
    sessions=Path(sessions).resolve();runtime=sessions/"runtime"
    if game.parent==runtime or game.parent in runtime.parents or runtime in game.parent.parents:
        raise ValueError("元ゲームとは別のフォルダーを選択")
    if not runtime.exists():
        prepare_session(game,runtime,settings,proxy,**options)
        _refresh_runtime(runtime,game,settings,proxy,options)
        write_json(runtime/"session-state.json",{"schema":1,"phase":"ended","pid":None,"exit":None,"archive_complete":True})
        return runtime
    checked(runtime)
    old=read_json(checked(runtime/"session-state.json"))
    if old.get("schema")!=1 or old.get("phase")!="ended":raise ValueError("前回の実行フォルダーが終了確認できません。診断ログを保全します。")
    if old.get("pid") and windows_pid_state(old["pid"],runtime/"th123.exe")!="gone":
        raise ValueError("前回の天則の終了を確認できません")
    _refresh_runtime(runtime,game,settings,proxy,options)
    _archive_runtime_logs(runtime,old)
    return runtime

def launch_session(dest, *, lan_test=False,display_mode="original"):
    if os.name!="nt":raise OSError("Windows専用")
    dest=Path(dest).resolve(strict=True)
    validate_game(dest/"th123.exe")
    env={k:v for k,v in os.environ.items() if k.upper() not in ("SWRSTOYS","SOKURANK_SWRSTOYS","SOKURANK_GIUROLL_PATH","SOKURANK_DISPLAY_MODE")}
    if (dest/"sokurank/swrstoys-session.json").is_file():
        from .swrstoys import launch_env
        env.update(launch_env(dest,GIUROLL_SHA256))
    elif digest(dest/"sokurank"/"giuroll.dll")!=GIUROLL_SHA256:raise ValueError("Giuroll DLL mismatch")
    from .display import launch_display_env, effective_display_mode
    env.update(launch_display_env(effective_display_mode(dest,display_mode)))
    return subprocess.Popen([str(dest/"th123.exe")],cwd=dest,env={**env,"SOKURANK_EXPERIMENTAL":"1","SOKURANK_LAN_TEST":"1" if lan_test else "0"})
