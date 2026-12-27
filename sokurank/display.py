"""Optional per-launch borderless mode. Does not edit game INI or screen settings."""
import json
from pathlib import Path
from .settings import atomic_write
MODES=("original","borderless")
def validate_mode(mode):
    if mode not in MODES:raise ValueError("Unknown display mode")
    return mode
def load_mode(path):
    p=Path(path)
    if not p.exists():return "original"
    v=json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(v,dict) or set(v)!={"schema","mode"} or v["schema"]!=1:raise ValueError("Invalid display settings")
    return validate_mode(v["mode"])
def save_mode(path,mode):
    atomic_write(path,json.dumps({"schema":1,"mode":validate_mode(mode)},indent=2).encode())
def launch_display_env(mode):
    return {"SOKURANK_DISPLAY_MODE":validate_mode(mode)}

# WindowResizer 1.0.7 supplied by the user; used only as an identifier,
# not as authorization to load a DLL or redistribute it.
WINDOWRESIZER_SHA256="80117aa082d90a198f2685db01e57b7464d1688f77a63de4ac5fb251bea18813"

def windowresizer_registered(dest):
    """Recognize active SWRSToys entries, not inactive files/comments.
    The actual launch independently validates all registered files first.
    """
    import json
    from .swrstoys import module_ini
    dest=Path(dest)
    if (dest/"direct-launch.json").is_file():
        record=json.loads((dest/"direct-launch.json").read_text(encoding="utf-8"))
        return any(k.casefold()=="windowresizer" or Path(p).stem.casefold()=="windowresizer"
                   or record.get("load_hashes",{}).get(p)==WINDOWRESIZER_SHA256
                   for k,p in record.get("modules",{}).items())
    manifest=dest/"sokurank/swrstoys-session.json"
    if not manifest.is_file():return False
    _,_,modules,_=module_ini((dest/"SWRSToys.ini").read_bytes())
    hashes=json.loads(manifest.read_text(encoding="utf-8")).get("files",{})
    return any(key.casefold()=="windowresizer" or path.stem.casefold()=="windowresizer"
               or hashes.get(path.as_posix())==WINDOWRESIZER_SHA256
               for key,path in modules.items())

def effective_display_mode(dest,requested):
    requested=validate_mode(requested)
    return "original" if windowresizer_registered(dest) else requested
