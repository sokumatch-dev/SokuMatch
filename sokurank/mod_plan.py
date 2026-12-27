"""Read-only SWRSToys registration analysis, shared by preflight and launch."""
import struct
from pathlib import Path
from .swrstoys import checked,checked_relative,pe_x86,module_ini,name_is_giuroll,path_key,EXTRA_PROXIES,winmm_candidate
from .recovery import read_small
from .giuroll_live import allowed_hashes
from .standalone import digest
from .modloader import require_legacy_loader, detected, check_loader, plan as json_plan

GIUROLL_EXPORTS={"InitializeByLoader","addRollbackCb","getVersionString","set_char_data_pos","set_char_data_size"}
CONFLICTS=("sokuroll","sokuengine","ingamehostlist")
RESERVED={"sokurank","sokurankgiuroll"}

def giuroll_identity(file, hashes=None):
    """Hash and public export ABI, not filename alone. No DLL loading."""
    if digest(file) in (hashes if hashes is not None else allowed_hashes()):return "hash"
    from .buildcheck import pe_info
    try:machine,exports=pe_info(file)
    except (ValueError,OSError,UnicodeError,IndexError,OverflowError,struct.error):return None
    if machine==0x14c and GIUROLL_EXPORTS<=exports:return "exports"
    return None

def analyze(root,*,safe=False,hashes=None,isolate_ap=False):
    root=Path(root);require_legacy_loader(root);ini=checked(root/"SWRSToys.ini");pe_x86(checked(root/"d3d9.dll"))
    lines,end,entries,enc=module_ini(read_small(ini,131072),allow_duplicate_paths=True,allow_root_legacy=True)
    rows={};active={};disabled={};seen=set()
    named={path_key(p) for k,p in entries.items() if name_is_giuroll(k,p)}
    ap_paths={path_key(p) for k,p in entries.items() if any(
        token.casefold().replace("_","").replace("-","").replace(" ","")=="autopunch"
        for token in (k,p.stem,p.parent.name))}
    for k,p in entries.items():
        reason=None;decision="keep";pk=path_key(p)
        if safe:decision,reason="skip","safe_mode"
        elif k in RESERVED:decision,reason="block","reserved_key"
        elif isolate_ap and pk in ap_paths:decision,reason="skip","autopunch_isolated"
        elif pk in named:decision,reason="skip","existing_giuroll_name"
        else:
            try:
                f=checked_relative(root,p)
                if not f.is_file():raise ValueError("not file")
                pe_x86(f)
                found=giuroll_identity(f,hashes)
                if found:decision,reason="skip","existing_giuroll_"+found
                elif any(x in k+" "+p.stem.casefold() for x in CONFLICTS):decision,reason="block","known_hook_conflict"
                elif pk in seen:decision,reason="block","duplicate_path"
                else:seen.add(pk)
            except (OSError,ValueError,struct.error):decision,reason="block","missing_or_invalid_dll"
        if decision=="skip":disabled[k]=p
        elif decision=="keep":active[k]=p
        rows[k]={"key":k,"file":p.as_posix(),"decision":decision,"reason":reason or "unverified_existing_mod"}
    return lines,end,enc,rows,active,disabled

def preflight(game,*,safe=False,use_swrstoys=True,hashes=None,isolate_ap=False):
    root=Path(game).parent
    result={"schema":1,"safe_mode":bool(safe),"use_swrstoys":bool(use_swrstoys),"modules":[],"blocked":[],"game_executed":False}
    try:
        if not Path(game).is_file() or Path(game).name.casefold()!="th123.exe":raise ValueError("game")
        names={p.name.casefold() for p in root.iterdir()}
        result["blocked"]+=sorted(names&(EXTRA_PROXIES-{"winmm.dll"}))
        result["winmm_present"]="winmm.dll" in names
        if result["winmm_present"]:
            if not use_swrstoys:result["blocked"].append("winmm_requires_swrstoys")
            try:winmm_candidate(root)
            except (OSError,ValueError):result["blocked"].append("winmm_invalid")
        if not use_swrstoys and "d3d9.dll" in names:result["blocked"].append("existing_d3d9")
        if detected(root):
            result["loader_kind"]="modloader"
            if not use_swrstoys:result["blocked"].append("sokumodloader_requires_json_mode")
            _,_,rows,_,_=json_plan(root,safe=safe,hashes=hashes,isolate_ap=isolate_ap)
        elif use_swrstoys:
            _,_,_,rows,_,_=analyze(root,safe=safe,hashes=hashes,isolate_ap=isolate_ap)
        else:
            rows={}
        if use_swrstoys or result.get("loader_kind")=="modloader":
            result["modules"]=list(rows.values())
            result["blocked"] += [r["key"]+": "+r["reason"] for r in rows.values() if r["decision"]=="block"]
    except (OSError,ValueError,struct.error):result["blocked"].append("game_or_swrstoys_invalid")
    # Diagnostic remains NOT ready until interactive consent; do not silently
    # turn a blocked launch into a successful preflight.
    if result.get("loader_kind")=="modloader" and not safe:
        from .modloader import SELECTIVE_REASONS
        rows_blocked=[r for r in result["modules"] if r["decision"]=="block"]
        if rows_blocked and all(r["reason"] in SELECTIVE_REASONS for r in rows_blocked) and len(result["blocked"])==len(rows_blocked):
            result["selective_exclusion_available"]=True
    result["ready"]=not result["blocked"]
    return result

def auto_launch_mode(game):
    """Choose a loader from the current folder, never from saved preferences.
    A paired x86 d3d9 and parseable SWRSToys INI is a configuration candidate,
    not proof of DLL identity or compatibility; the existing approval still applies.
    """
    game=Path(game)
    if game.name.casefold()!="th123.exe" or not game.is_file():
        raise ValueError("th123.exe を指定してください")
    root=game.parent
    json_mode=detected(root)
    names={}
    for p in root.iterdir():
        key=p.name.casefold()
        if key in {"d3d9.dll","swrstoys.ini",*EXTRA_PROXIES}:
            if key in names:raise ValueError("MODファイル名が重複しています: "+key)
            names[key]=p
    extra=sorted(names.keys() & (EXTRA_PROXIES-{"winmm.dll"}))
    if extra:raise ValueError("未検証の追加プロキシDLL: "+", ".join(extra)+"。元のファイルは変更しません。")
    proxy=names.get("d3d9.dll")
    ini=names.get("swrstoys.ini")
    if json_mode:
        check_loader(root)
        return "modloader"
    if proxy is None:
        if ini is not None:raise ValueError("SWRSToys.ini はありますが d3d9.dll がありません。MOD構成を確認してください。")
        if "winmm.dll" in names:raise ValueError("winmm.dll のみのMOD環境は未対応です。")
        return "standalone"
    if ini is None:
        raise ValueError("既存d3d9.dllの方式を判定できません（SWRSToys.ini がありません）。元のDLLは変更しません。")
    try:
        pe_x86(checked(proxy))
        module_ini(read_small(checked(ini),131072),allow_duplicate_paths=True,allow_root_legacy=True)
    except (OSError,ValueError,struct.error) as exc:
        raise ValueError("SWRSToys構成を確認できません: "+str(exc)) from exc
    return "swrstoys"
