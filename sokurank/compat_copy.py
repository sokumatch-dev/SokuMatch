"""Private local game copy for SWRSToys variants that ignore alternative INIs.
Never change or transmit the player's original installation. Reuse only a copy
identified by the source path and loader/registration content fingerprint.
"""
import hashlib,json,shutil,stat,tempfile,time
from pathlib import Path
from .standalone import validate_game,digest
from .swrstoys import checked,checked_relative,winmm_candidate
from .recovery import read_json,write_json

# Observed on two real tester PCs: proxy + original registrations loaded, but
# neither added module was resident. These are compatibility hints, not trust.
OBSERVED_DEFAULT_INI_PROXIES={
    "bcc60d7898c50429959abf9919c25ed127fed02015b1a07f156bd303527ac51d",
    "d5b1217445a3ac8ed397aed123cdfd7794565260a180fd95dbd6b39f0c373e9f",
}
DIRS={"modules","profile","profiles","palette","palettes","bgm"}
ROOT_DATA={"th123.exe","th123a.dat","th123b.dat","th123c.dat","score123.dat","config123.ini","configex123.ini"}

def needs_compat(game,sessions,*,force=False):
    game=Path(game).resolve()
    proxy=checked(game.parent/"d3d9.dll");h=digest(proxy)
    if force or h in OBSERVED_DEFAULT_INI_PROXIES:return True
    for d in Path(sessions).glob("direct-*"):
        try:
            r=read_json(d/"direct-launch.json");m=read_json(d/"module-check.json")
            if (r.get("game")==str(game) and r.get("mode")=="swrstoys"
                and not r.get("compat_copy") and r.get("load_hashes",{}).get(str(proxy))==h
                and m.get("proxy_loaded") is True and m.get("builtin_giuroll_loaded") is False
                and m.get("sokurank_module_loaded") is False
                and m.get("configured_modules")
                and any(x.get("loaded") is True for x in m["configured_modules"] if x.get("key") not in {"sokurank","sokurankgiuroll"})):
                return True
        except (OSError,ValueError,TypeError,AttributeError):continue
    return False

def copy_plan(root):
    """Inventory required runtime files; leave historical replays in the source."""
    files=[]
    dirs=[]
    def add(p):
        st=checked(p).stat()
        if not stat.S_ISREG(st.st_mode):raise ValueError("特殊ファイルはコピーできません")
        files.append((p.relative_to(root),st.st_size,st.st_mtime_ns))
    def tree(p):
        checked(p)
        if not p.is_dir():raise ValueError("MODフォルダーが不正です")
        dirs.append(p.relative_to(root))
        for child in p.iterdir():
            # Previous SokuRank session directories are not dependencies.
            if child.name.casefold().startswith("sokuranksession-") and child.is_dir():continue
            checked(child)
            if child.is_dir():tree(child)
            else:add(child)
    for p in root.iterdir():
        key=p.name.casefold()
        if key in DIRS:tree(p)
        elif key in ROOT_DATA or p.suffix.casefold()==".dll" or key=="winmm.ini":add(p)
    return dirs,files

def required_space(files,dirs):
    # Conservative allocation/metadata overhead plus room for temporary runtime files.
    return sum(size+65536 for _,size,_ in files)+65536*len(dirs)+128*1024**2

def copy_game(source,sessions,active,*,trusted_winmm=None,expected_ini_hash=None,progress=None):
    source=validate_game(source);root=source.parent;sessions=Path(sessions).resolve()
    if root==sessions or root in sessions.parents or sessions in root.parents:
        raise ValueError("元の天則とは別の場所にSokuRankを展開してください")
    # No copying or implicitly trusting links/junctions, and no root INI copied.
    ini=checked(root/"SWRSToys.ini");proxy=checked(root/"d3d9.dll")
    hashes={"d3d9.dll":digest(proxy)}
    for rel in active.values():
        f=checked_relative(root,rel);hashes[rel.as_posix()]=digest(f)
    win=winmm_candidate(root)
    if win:
        if win[1]!=trusted_winmm:raise ValueError("既存winmm.dllの確認が必要です")
        hashes[win[0].name]=win[1]
    source_id={"source":str(source),"ini_sha":digest(ini),"files":hashes}
    if expected_ini_hash and source_id["ini_sha"]!=expected_ini_hash:raise ValueError("元のINIが変更されました")
    ident=hashlib.sha256(json.dumps(source_id,sort_keys=True).encode()).hexdigest()[:16]
    dest=sessions/("compat-"+ident);marker=dest/"sokurank-copy.json"
    def verify(d):
        d=checked(d);validate_game(checked(d/"th123.exe"))
        for rel,h in hashes.items():
            if digest(checked_relative(d,Path(rel)))!=h:
                raise ValueError("専用実行環境のMODが変更されています。元の天則は変更していません。")
        for name in ("th123a.dat","th123b.dat","th123c.dat"):
            if not checked(d/name).is_file():raise ValueError("専用実行環境のゲームデータ不足")
    if dest.exists() or dest.is_symlink():
        checked(dest)
        if read_json(checked(marker))!=source_id:raise ValueError("専用実行環境の識別情報が不一致")
        verify(dest)
        if progress:progress("reuse",0,0)
        return dest/"th123.exe"
    sessions.mkdir(parents=True,exist_ok=True);checked(sessions)
    if progress:progress("scan",0,0)
    dirs,files=copy_plan(root)
    total=sum(size for _,size,_ in files)
    needed=required_space(files,dirs)
    free=shutil.disk_usage(sessions).free
    if free<needed:
        raise ValueError(f"専用実行環境の空き容量不足: 必要 {needed/1024**3:.2f} GiB / 空き {free/1024**3:.2f} GiB。SokuRankを十分な空き容量のある場所に展開してください。")
    tmp=Path(tempfile.mkdtemp(prefix=".compat-",dir=sessions))
    done=0;last=0.0
    def report(force=False):
        nonlocal last
        now=time.monotonic()
        if progress and (force or now-last>=.15):
            progress("copy",done,total);last=now
    try:
        report(True)
        for rel in dirs:(tmp/rel).mkdir(parents=True,exist_ok=True)
        # Historical replays are omitted; provide an empty folder for new replays.
        (tmp/"replay").mkdir(exist_ok=True)
        for rel,size,mtime in files:
            f=checked_relative(root,rel);target=tmp/rel
            st=f.stat()
            if not stat.S_ISREG(st.st_mode) or (st.st_size,st.st_mtime_ns)!=(size,mtime):
                raise ValueError("コピー元ファイルが変更されました。再度起動してください。")
            target.parent.mkdir(parents=True,exist_ok=True)
            with f.open("rb") as src,target.open("xb") as dst:
                remaining=size
                while remaining:
                    data=src.read(min(4*1024**2,remaining))
                    if not data:raise ValueError("コピー元ファイルが短くなりました")
                    dst.write(data);remaining-=len(data);done+=len(data);report()
                if src.read(1):raise ValueError("コピー元ファイルが大きくなりました")
            shutil.copystat(f,target)
            st=f.stat()
            if (st.st_size,st.st_mtime_ns)!=(size,mtime):raise ValueError("コピー元ファイルが変更されました")
        report(True)
        if digest(ini)!=source_id["ini_sha"]:raise ValueError("コピー中に元のINIが変更されました")
        verify(tmp)
        write_json(tmp/"sokurank-copy.json",source_id)
        if dest.exists():raise FileExistsError(dest)
        tmp.rename(dest)
    finally:
        if tmp.exists():shutil.rmtree(tmp)
    return dest/"th123.exe"
