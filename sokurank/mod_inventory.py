"""Read-only preflight for Phase 16 coexistence; not a module loader."""
from dataclasses import dataclass
from pathlib import Path
@dataclass(frozen=True)
class Inventory:
    swrstoys_ini:bool=False
    modules_dir:bool=False
    proxy_names:tuple=()
    giuroll_configured:bool=False
    ini_readable:bool=True

def inspect_existing(game):
    # Restrict to selected game folder; no recursive scanning, symlink traversal or execution.
    p=Path(game)
    if p.name.lower()!="th123.exe" or not p.is_file():return Inventory()
    folder=p.parent
    names={x.name.lower():x for x in folder.iterdir() if not x.is_symlink()}
    ini=names.get("swrstoys.ini");modules=names.get("modules")
    proxies=tuple(sorted(n for n in ("d3d9.dll","dinput8.dll","dsound.dll","swrstoys.dll","winmm.dll","version.dll") if n in names and names[n].is_file()))
    valid_ini=bool(ini and ini.is_file())
    readable=True;giuroll=False
    if valid_ini:
        try:
            with ini.open("rb") as f:raw=f.read(131073)
            if len(raw)>131072:raise ValueError("oversize ini")
            try:
                text=raw.decode("utf-8-sig")
            except UnicodeError:
                text=raw.decode("cp932")
            for line in text.splitlines():
                line=line.strip()
                if not line or line.startswith((";","#","[")) or "=" not in line:continue
                key,value=line.split("=",1)
                if "giuroll" in key.casefold() or "giuroll.dll" in value.split(";",1)[0].casefold():giuroll=True
        except (OSError,ValueError,UnicodeError):readable=False
    return Inventory(valid_ini,bool(modules and modules.is_dir()),proxies,giuroll,readable)

def summary(inv):
    if not (inv.swrstoys_ini or inv.modules_dir or inv.proxy_names):return "既存MOD構成: 検出なし"
    parts=[]
    if inv.swrstoys_ini:parts.append("SWRSToys.ini")
    if inv.modules_dir:parts.append("modules")
    if inv.proxy_names:parts.append(", ".join(inv.proxy_names))
    if inv.giuroll_configured:parts.append("既存Giuroll設定あり")
    if not inv.ini_readable:parts.append("INI読取不可")
    return "既存環境: "+" / ".join(parts)+"（確認のみ・現版では読み込まない）"
