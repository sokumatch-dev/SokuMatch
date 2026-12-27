"""Verified staged update, applied by a separate process after launcher exit."""
import json,os,re,shutil,stat,subprocess,sys,tempfile,time,uuid
from pathlib import Path
from .updater import installed_manifest,version,safe_name
from .settings import atomic_write

def managed(root):
    data=json.loads((root/"manifest.json").read_text(encoding="utf8"))
    return {Path(f["path"]).parts[0].casefold() for f in data["files"]}|{"manifest.json","release-receipt.json","previous-release.json"}

def reparse(path):
    info=path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,"st_file_attributes",0)&0x400)

def discard_verified_backup(backup,expected):
    """Only remove an intact, package-only rollback directory.
    Unknown files, links, junctions and changed binaries are never deleted.
    All user-owned top-level entries must have been moved to the new install.
    """
    backup=Path(backup)
    if reparse(backup) or installed_manifest(backup)!=expected:raise ValueError("backup verification failed")
    manifest=json.loads((backup/"manifest.json").read_text(encoding="utf8"))
    files={str(safe_name(row["path"])).casefold() for row in manifest["files"]}
    files|={"manifest.json","release-receipt.json","previous-release.json"}
    dirs=set()
    for rel in files:
        parts=rel.split("/")
        dirs.update("/".join(parts[:n]) for n in range(1,len(parts)))
    def walk_error(exc):raise exc
    for base,names,entries in os.walk(backup,followlinks=False,onerror=walk_error):
        for name,allowed in [(n,dirs) for n in names]+[(n,files) for n in entries]:
            path=Path(base)/name
            if reparse(path) or path.relative_to(backup).as_posix().casefold() not in allowed:
                raise ValueError("backup contains unowned files")
    shutil.rmtree(backup)

def cleanup_previous(root):
    """Migration from v0.44.6–9, whose helper leaves a verified receipt.
    Never scan siblings or follow an arbitrary previous-release pointer.
    """
    root=Path(root)
    pointer=root/"previous-release.json"
    try:
        if not pointer.exists() or reparse(pointer) or pointer.stat().st_size>4096:return False
        data=json.loads(pointer.read_text(encoding="utf8"))
        if set(data)!={"folder","version","manifest_sha256"} or not isinstance(data["folder"],str) or not re.fullmatch(r"\.sokumatch-backup-[0-9a-f]{32}",data["folder"]):return False
        if not isinstance(data["manifest_sha256"],str) or not re.fullmatch(r"[0-9a-f]{64}",data["manifest_sha256"]):return False
        previous=root.parent/data["folder"]
        current,_=installed_manifest(root)
        if version(data["version"])>=version(current):return False
        if previous.exists():
            discard_verified_backup(previous,(data["version"],data["manifest_sha256"]))
        elif previous.is_symlink():return False
        pointer.unlink()
        return True
    except (OSError,ValueError,TypeError,KeyError):return False

def apply(root,stage,backup,launch,check=lambda:None):
    root,stage,backup=map(Path,(root,stage,backup))
    if root.parent!=stage.parent or root.parent!=backup.parent or len({root,stage,backup})!=3 or backup.exists():raise ValueError("invalid update paths")
    old,oldhash=installed_manifest(root);new,newhash=installed_manifest(stage)
    if version(new)<=version(old):raise ValueError("not newer")
    check()
    # Staging contains generated preference copies only; original complete userdata wins.
    if (stage/"userdata").exists():
        if (stage/"userdata").is_symlink():raise ValueError("invalid staging")
        shutil.rmtree(stage/"userdata")
    extras=[p.name for p in root.iterdir() if p.name.casefold() not in managed(root)]
    existing={p.name.casefold() for p in stage.iterdir()}
    if any(n.casefold() in existing for n in extras):raise ValueError("user file conflicts with update")
    moved=[];old_moved=False;new_moved=False
    try:
        root.rename(backup);old_moved=True
        stage.rename(root);new_moved=True
        for name in extras:
            (backup/name).rename(root/name);moved.append(name)
        if installed_manifest(root)!=(new,newhash):raise ValueError("installed verification failed")
        launch(root)
    except BaseException:
        if new_moved:
            for name in reversed(moved):(root/name).rename(backup/name)
            root.rename(stage)
        if old_moved:backup.rename(root)
        raise
    # A successful verified install and successful child-process creation
    # is the commit point. Never roll back solely because cleanup fails.
    try:
        discard_verified_backup(backup,(old,oldhash))
        (root/"previous-release.json").unlink(missing_ok=True)
    except (OSError,ValueError,TypeError,KeyError):
        # Preserve the exceptional directory rather than risk user data.
        try:atomic_write(root/"previous-release.json",json.dumps({"folder":backup.name,"version":old,"manifest_sha256":oldhash}).encode())
        except OSError:pass
    return backup

def wait_parent(pid):
    import ctypes as c
    from ctypes import wintypes as w
    k=c.WinDLL("kernel32",use_last_error=True)
    k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
    k.WaitForSingleObject.argtypes=[w.HANDLE,w.DWORD];k.WaitForSingleObject.restype=w.DWORD
    k.CloseHandle.argtypes=[w.HANDLE]
    h=k.OpenProcess(0x100000,False,pid)
    if not h:
        if c.get_last_error()==87:return
        raise OSError("cannot wait for launcher")
    try:
        if k.WaitForSingleObject(h,60000)!=0:raise OSError("launcher still running")
    finally:k.CloseHandle(h)

def cleanup_finished_helpers(temp_root=None,now=None):
    """Delete only our completed helpers, no unrecognized or in-use directories."""
    parent=Path(temp_root or tempfile.gettempdir())
    now=time.time() if now is None else now
    removed=0
    for p in parent.glob("SokuMatch-update-*"):
        try:
            if not re.fullmatch(r"SokuMatch-update-[a-z0-9_]{8}",p.name) or reparse(p) or not p.is_dir():continue
            marker=p/"completed.json"
            if reparse(marker) or not marker.is_file() or marker.stat().st_size>128 or now-marker.stat().st_mtime<86400:continue
            if json.loads(marker.read_text(encoding="utf8"))!={"schema":1,"status":"complete"}:continue
            # Only known updater files. Refuse any links/junctions, including inside runtime.
            if not {"SokuMatch.exe","_internal","plan.json","completed.json"}<=set(x.name for x in p.iterdir()):continue
            if any(x.name not in {"SokuMatch.exe","_internal","plan.json","completed.json","smoke.json"} for x in p.iterdir()):continue
            bad=False
            for base,dirs,files in os.walk(p,followlinks=False):
                if any(reparse(Path(base)/n) for n in dirs+files):bad=True;break
            if bad:continue
            shutil.rmtree(p);removed+=1
        except (OSError,ValueError,TypeError):continue
    return removed

def start(root,stage,args):
    root,stage=Path(root).resolve(),Path(stage).resolve()
    if not getattr(sys,"frozen",False):
        return subprocess.Popen([str(stage/"SokuMatch.exe"),*args],cwd=stage)
    # Separate executable and runtime avoids locking either installation directory.
    helper=Path(tempfile.mkdtemp(prefix="SokuMatch-update-"))
    shutil.copy2(root/"SokuMatch.exe",helper/"SokuMatch.exe")
    shutil.copytree(root/"_internal",helper/"_internal")
    backup=root.parent/(".sokumatch-backup-"+uuid.uuid4().hex)
    plan=helper/"plan.json"
    atomic_write(plan,json.dumps({"root":str(root),"stage":str(stage),"backup":str(backup),"pid":os.getpid(),"args":list(args)}).encode())
    return subprocess.Popen([str(helper/"SokuMatch.exe"),"--apply-inplace",str(plan)],cwd=helper)

def run(plan):
    plan=Path(plan);d=json.loads(plan.read_text(encoding="utf8"))
    root,stage,backup=(Path(d[x]) for x in ("root","stage","backup"))
    from .direct_launch import assert_game_stopped
    from .public_release import recovery_blocked
    def check():
        assert_game_stopped()
        if recovery_blocked(root/"userdata"/"sessions"):raise ValueError("pending match")
    def launch(p):subprocess.Popen([str(p/"SokuMatch.exe"),*d["args"]],cwd=p)
    try:
        wait_parent(d["pid"])
        check()
        # Smoke-test downloaded executable without starting the game.
        result=plan.parent/"smoke.json"
        subprocess.run([str(stage/"SokuMatch.exe"),"--self-test",str(result)],cwd=stage,check=True,timeout=60)
        if json.loads(result.read_text()).get("status")!="pass":raise ValueError("self-test failed")
        apply(root,stage,backup,launch,check)
        try:atomic_write(plan.parent/"completed.json",b'{"schema":1,"status":"complete"}')
        except OSError:pass
    except Exception:
        try:
            if root.is_dir():atomic_write(root/"userdata"/"update-status.json",b'{"status":"failed","stage":"inplace"}')
        except OSError:pass
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,"上書き更新に失敗しました。旧版とバックアップを確認してください。ゲームファイルは変更していません。","SokuMatch",0x10|0x10000|0x40000|0x2000)
        return 1
    return 0
