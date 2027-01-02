"""Stage the user's existing SWRSToys installation, never edit the source."""
import shutil, stat, json, hashlib
from pathlib import Path, PureWindowsPath
from .settings import atomic_write, render_ini, extended_path

BUNDLED_REL=Path("modules/SokuRankGiuroll/giuroll.dll")
RANK_REL=Path("modules/SokuRank/SokuRankModule.dll")
POLICY="bundled-only-v2"
EXTRA_PROXIES={"dinput8.dll","dsound.dll","winmm.dll","version.dll"}

def name_is_giuroll(key, path):
    return "giuroll" in key.casefold() or "giuroll" in path.stem.casefold()

def path_key(path):
    return str(PureWindowsPath(*path.parts)).casefold()

def checked_relative(root, path):
    cur=Path(root)
    for part in path.parts:cur=checked(cur/part)
    return cur

def checked(p):
    p=Path(p)
    s=extended_path(p).lstat()
    if p.is_symlink() or getattr(s,"st_file_attributes",0)&0x400:
        raise ValueError("MODのリンク・ジャンクションは未対応: "+str(p))
    return p

def sha(p):
    p=checked(p);st=p.stat()
    if not stat.S_ISREG(st.st_mode) or st.st_size>2*1024**3:raise ValueError("Invalid or oversized MOD file: "+str(p))
    h=hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def pe_x86(p):
    with checked(p).open("rb") as f:
        h=f.read(64)
        if len(h)!=64 or h[:2]!=b"MZ":raise ValueError("Windows DLL required")
        off=int.from_bytes(h[60:64],"little")
        if not 64<=off<=16*1024*1024:raise ValueError("Invalid DLL")
        f.seek(off)
        if f.read(6)!=b"PE\0\0L\x01":raise ValueError("32bit DLL required")

def winmm_candidate(source):
    """Inspect only the existing winmm.dll; no loading, no network."""
    candidates=[p for p in Path(source).iterdir() if p.name.casefold()=="winmm.dll"]
    if not candidates:return None
    if len(candidates)!=1:raise ValueError("winmm.dll の名前が重複しています")
    p=checked(candidates[0])
    if not p.is_file() or not 0<p.stat().st_size<=32*1024*1024:
        raise ValueError("winmm.dll の形式・サイズが不正です")
    pe_x86(p)
    with p.open("rb") as f:
        f.seek(60);off=int.from_bytes(f.read(4),"little");f.seek(off+4)
        coff=f.read(20);magic=f.read(2)
    if len(coff)!=20 or not int.from_bytes(coff[18:20],"little")&0x2000 or magic!=b"\x0b\x01":
        raise ValueError("winmm.dll は32bit PE DLLではありません")
    return p,sha(p)

def copy_stock_profiles(source,dest):
    """Keep only local game profile data, without executable files."""
    count=0;size=0
    for p in Path(source).iterdir():
        if p.name.casefold() not in ("profile","profiles"):continue
        checked(p)
        if not p.is_dir():raise ValueError("profile フォルダーが不正です")
        for f in p.iterdir():
            checked(f)
            if not f.is_file() or f.suffix.casefold() not in (".pf",".ini",".dat"):continue
            count+=1;size+=f.stat().st_size
            if count>2048 or size>64*1024*1024:raise ValueError("profile コピー上限")
            target=dest/p.name/f.name;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(f,target)

def module_ini(raw, *, allow_duplicate_paths=False, allow_root_legacy=False):
    if len(raw)>131072:raise ValueError("SWRSToys.ini が大きすぎます")
    if raw.startswith(b"\xff\xfe"): enc="utf-16"
    elif raw.startswith(b"\xef\xbb\xbf"):enc="utf-8-sig"
    else:
        # Prefer CP932 for stock Windows ANSI INI; ASCII round-trips identically.
        enc="cp932"
        try:raw.decode(enc)
        except UnicodeError:enc="utf-8"
    text=raw.decode(enc)
    if "\x00" in text:raise ValueError("Invalid INI")
    lines=text.splitlines(keepends=True); section=None; end=None; entries={}; keys=set(); seen=False
    for i,line in enumerate(lines):
        s=line.strip()
        if not s or s.startswith((";","#")):continue
        if s.startswith("["):
            if section=="module":end=i
            if not s.endswith("]"):raise ValueError("Invalid INI section")
            section=s[1:-1].strip().casefold()
            if section=="module":
                if seen:raise ValueError("Duplicate [Module]")
                seen=True
            continue
        if section!="module":continue
        if "=" not in s:raise ValueError("Invalid module entry")
        key,value=map(str.strip,s.split("=",1)); key=key.casefold()
        if not key or key in keys:raise ValueError("Duplicate module key")
        keys.add(key)
        if not value:raise ValueError("Empty module entry")
        value=value.strip('"')
        p=PureWindowsPath(value)
        legacy_root=allow_root_legacy and len(p.parts)==1 and name_is_giuroll(key,p)
        if p.drive or p.root or any(q in (".","..") or ":" in q or q.endswith(("."," ")) for q in p.parts) or (not legacy_root and (len(p.parts)<2 or p.parts[0].casefold()!="modules")) or p.suffix.casefold()!=".dll":
            raise ValueError("modules 内の相対DLLのみ対応: "+value)
        rel=Path(*p.parts)
        if not allow_duplicate_paths and path_key(rel) in {path_key(x) for x in entries.values()}:raise ValueError("Duplicate module DLL")
        entries[key]=rel
    if not seen:raise ValueError("SWRSToys.ini に [Module] が必要です")
    if sum(len(k)+1 for k in keys)>940:raise ValueError("SWRSToys module key buffer limit")
    return lines,len(lines) if end is None else end,entries,enc

def stage(source,dest,module,settings,vendor,giuroll_sha,*,trusted_winmm=None):
    ini=checked(source/"SWRSToys.ini");proxy=checked(source/"d3d9.dll")
    if ini.stat().st_size>131072:raise ValueError("SWRSToys.ini が大きすぎます")
    pe_x86(proxy);pe_x86(Path(module))
    lines,end,entries,enc=module_ini(ini.read_bytes(),allow_duplicate_paths=True,allow_root_legacy=True)
    if "sokurank" in entries:raise ValueError("SokuRank の既存登録と競合")
    # Old Giuroll registrations are never executed, even when their DLL is missing,
    # incompatible, or byte-for-byte identical to our pinned version.
    disabled={}; active={}; active_paths=set()
    named_old_paths={path_key(p) for k,p in entries.items() if name_is_giuroll(k,p)}
    for k,p in entries.items():
        name=p.stem.casefold()
        if path_key(p) in named_old_paths:
            disabled[k]=p
            continue
        cur=checked_relative(source,p)
        if not cur.is_file():raise ValueError("MODが存在しません: "+str(p))
        # Identify an alias of the exact bundled DLL even under a different name.
        if sha(cur)==giuroll_sha:
            disabled[k]=p
            continue
        if any(x in (k+" "+name) for x in ("sokuroll","sokuengine","ingamehostlist")):
            raise ValueError("競合未検証のMOD: "+str(p))
        if path_key(p) in active_paths:raise ValueError("Duplicate module DLL")
        active_paths.add(path_key(p))
        pe_x86(cur)
        active[k]=p
    old_paths={path_key(p) for p in disabled.values()}
    if active_paths & old_paths:
        raise ValueError("Giuroll と他MODが同じDLLを参照しています")
    skipped=[]
    def omit_dll(src):
        if src.suffix.casefold()!=".dll":return False
        rel=src.relative_to(source)
        if path_key(rel) in old_paths or name_is_giuroll("",rel) or sha(src)==giuroll_sha:
            skipped.append(rel.as_posix())
            return True
        return False
    count=0; size=0
    def copy_file(src,dst):
        nonlocal count,size
        s=checked(src).stat()
        if not stat.S_ISREG(s.st_mode):raise ValueError("特殊ファイルは未対応")
        count+=1;size+=s.st_size
        if count>10000 or size>2*1024**3:raise ValueError("MODコピー上限")
        dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
    def tree(src,dst):
        checked(src)
        if not src.is_dir():raise ValueError("MOD directory required")
        for entry in src.iterdir():
            checked(entry)
            if entry.is_dir():tree(entry,dst/entry.name)
            elif not omit_dll(entry):copy_file(entry,dst/entry.name)
    for name in ("modules","profile","profiles","palette","palettes","bgm"):
        p=source/name
        if p.exists() or p.is_symlink():tree(p,dest/name)
    extra=[]
    candidate=winmm_candidate(source)
    if candidate:
        p,hash_=candidate
        if hash_!=trusted_winmm or hash_==giuroll_sha:
            raise ValueError("winmm.dll のローカル利用にはこのDLLの確認が必要です")
        copy_file(p,dest/"winmm.dll")
        if sha(dest/"winmm.dll")!=hash_:raise ValueError("winmm.dll がコピー中に変更されました")
        extra.append(Path("winmm.dll"))
        for cfg in source.iterdir():
            if cfg.name.casefold()=="winmm.ini":
                copy_file(cfg,dest/"winmm.ini");extra.append(Path("winmm.ini"))
    for p in source.iterdir():
        if p.suffix.casefold()!=".dll":continue
        if p.name.casefold()=="winmm.dll":continue
        if p.name.casefold() in EXTRA_PROXIES:
            raise ValueError("追加のプロキシDLLは未検証: "+p.name)
        if not omit_dll(p):copy_file(p,dest/p.name)
    # The private copy always gets the bundled binary AND bundled default INI.
    # Old configuration keys from incompatible Giuroll builds are not inherited.
    rel=BUNDLED_REL
    copy_file(vendor/"giuroll.dll",dest/rel)
    copy_file(vendor/"LICENSE-giuroll.txt",dest/rel.parent/"LICENSE-giuroll.txt")
    cfg=dest/rel.parent/"giuroll.ini"
    rendered=render_ini((vendor/"giuroll-default.ini").read_bytes(),settings)
    atomic_write(cfg,rendered);atomic_write(dest/"sokurank"/"giuroll.ini",rendered)
    modrel=RANK_REL
    if (dest/modrel.parent).exists():raise ValueError("Reserved module directory")
    copy_file(module,dest/modrel)
    nl="\r\n" if any(x.endswith("\r\n") for x in lines) else "\n"
    # Keep other entries and comments intact. INI is only the private copy.
    module_start=next(i for i,l in enumerate(lines) if l.strip().startswith("[") and l.strip().endswith("]") and l.strip()[1:-1].strip().casefold()=="module")
    if not lines[module_start].endswith(("\n","\r")):lines[module_start]+=nl
    for i in range(module_start+1,end):
        line=lines[i].strip()
        if line.startswith("#"):
            lines[i]="; "+lines[i].lstrip()
            continue
        if line and not line.startswith(";") and "=" in line:
            k=line.split("=",1)[0].strip().casefold()
            if k in disabled:lines[i]="; SokuRank disabled old Giuroll: "+lines[i].lstrip()
    if end and not lines[end-1].endswith(("\n","\r")):lines[end-1]+=nl
    lines[end:end]=["SokuRank="+str(PureWindowsPath(*modrel.parts))+nl]
    lines[module_start+1:module_start+1]=["SokuRankGiuroll="+str(PureWindowsPath(*rel.parts))+nl]
    raw="".join(lines).encode(enc)
    # Reparse before writing, including duplicate/capacity checks.
    _,_,staged,_=module_ini(raw)
    expected={"sokurankgiuroll":rel,**active,"sokurank":modrel}
    if list(staged.items())!=list(expected.items()):raise ValueError("SWRSToys registration mismatch")
    atomic_write(dest/"SWRSToys.ini",raw)
    if sha(dest/rel)!=giuroll_sha:raise ValueError("Bundled Giuroll DLL mismatch")
    files=(Path("d3d9.dll"),Path("SWRSToys.ini"),rel,modrel,cfg.relative_to(dest),Path("sokurank/giuroll.ini"),*active.values(),*extra)
    meta={"policy":POLICY,"giuroll":rel.as_posix(),"disabled_modules":[{"key":k,"path":p.as_posix()} for k,p in disabled.items()],
          "omitted_dlls":sorted(skipped),"extra_proxy_files":[p.as_posix() for p in extra],"files":{p.as_posix():sha(dest/p) for p in files}}
    atomic_write(dest/"sokurank/swrstoys-session.json",json.dumps(meta,ensure_ascii=False,indent=2).encode("utf-8"))

def launch_env(dest,giuroll_sha,*,allow_managed_settings=False):
    meta=json.loads((dest/"sokurank/swrstoys-session.json").read_text(encoding="utf-8"))
    if meta.get("policy")!=POLICY or meta.get("giuroll")!=BUNDLED_REL.as_posix():
        raise ValueError("旧セッションです。SokuRankでゲームを起動し直してください")
    if len(str(dest/"SWRSToys.ini"))>=250:raise ValueError("SWRSToys MAX_PATH を超えます")
    ini=checked_relative(dest,Path("SWRSToys.ini"))
    if ini.stat().st_size>131072:raise ValueError("SWRSToys.ini が大きすぎます")
    _,_,modules,_=module_ini(ini.read_bytes())
    if not modules or next(iter(modules))!="sokurankgiuroll" or modules.get("sokurankgiuroll")!=BUNDLED_REL or modules.get("sokurank")!=RANK_REL:
        raise ValueError("内蔵 Giuroll の優先登録が確認できません")
    if next(reversed(modules))!="sokurank":raise ValueError("SokuRank module order mismatch")
    required={Path("d3d9.dll"),Path("SWRSToys.ini"),BUNDLED_REL,RANK_REL,BUNDLED_REL.parent/"giuroll.ini",Path("sokurank/giuroll.ini"),*modules.values()}
    extra=meta.get("extra_proxy_files")
    if extra not in ([],["winmm.dll"],["winmm.dll","winmm.ini"]):
        raise ValueError("追加プロキシの記録が不正です")
    observed={p.name.casefold() for p in dest.iterdir() if p.name.casefold() in EXTRA_PROXIES or p.name.casefold()=="winmm.ini"}
    if observed!=set(extra):raise ValueError("追加プロキシの構成が変更されました")
    if extra:
        if not winmm_candidate(dest):raise ValueError("winmm.dll 不足")
        required.update(Path(p) for p in extra)
    if not isinstance(meta.get("files"),dict) or set(meta["files"])!={p.as_posix() for p in required}:
        raise ValueError("SWRSToys manifest mismatch")
    for p in required:
        actual=sha(checked_relative(dest,p))
        mutable=allow_managed_settings and p in (BUNDLED_REL.parent/"giuroll.ini",Path("sokurank/giuroll.ini"))
        if len(str(dest/p))>=250 or (not mutable and actual!=meta["files"][p.as_posix()]):
            raise ValueError("SWRSToys staged file changed: "+p.as_posix())
    for k,p in modules.items():
        if k=="sokurankgiuroll":continue
        if name_is_giuroll(k,p) or sha(checked_relative(dest,p))==giuroll_sha:
            raise ValueError("Duplicate Giuroll registration")
    if sha(checked_relative(dest,BUNDLED_REL))!=giuroll_sha:raise ValueError("Bundled Giuroll DLL mismatch")
    return {"SOKURANK_SWRSTOYS":"1","SOKURANK_GIUROLL_PATH":str(dest/BUNDLED_REL),"SWRSTOYS":str(dest/"SWRSToys.ini")}
