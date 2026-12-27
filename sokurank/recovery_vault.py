"""Windows user-bound recovery credential, scoped to exact verified invitation."""
import ctypes as c, hashlib,json,os,time
from pathlib import Path
from .recovery import read_small,read_json,retry_interruption,report_scope
from .settings import atomic_write

def crypt(data,protect):
    if os.name!="nt":raise OSError("DPAPI requires Windows")
    from ctypes import wintypes as w
    class Blob(c.Structure):
        _fields_=[("cbData",w.DWORD),("pbData",c.POINTER(c.c_ubyte))]
    buf=(c.c_ubyte*len(data)).from_buffer_copy(data);src=Blob(len(data),buf);out=Blob()
    dll=c.WinDLL("crypt32",use_last_error=True)
    fn=dll.CryptProtectData if protect else dll.CryptUnprotectData
    fn.argtypes=[c.POINTER(Blob),c.c_void_p,c.c_void_p,c.c_void_p,c.c_void_p,w.DWORD,c.POINTER(Blob)]
    fn.restype=w.BOOL
    if not fn(c.byref(src),None,None,None,None,1,c.byref(out)):raise c.WinError(c.get_last_error())
    k=c.WinDLL("kernel32");k.LocalFree.argtypes=[c.c_void_p];k.LocalFree.restype=c.c_void_p
    try:return c.string_at(out.pbData,out.cbData)
    finally:k.LocalFree(out.pbData)
def identity(config):
    ref=read_json(config["invite_reference"])
    return hashlib.sha256(json.dumps([ref["sha256"],config["server_ip"],config["server_port"],config["name"]],separators=(",",":")).encode()).hexdigest()
def save(folder,config,ready):
    record={"identity":identity(config),**{k:ready[k] for k in ("id","name","token","expires_at")}}
    atomic_write(Path(folder)/"recovery-token.bin",crypt(json.dumps(record).encode(),True))
def reconcile(folder,config):
    """Only ended sessions, same invite, same ticket; no result submission or auto-vote."""
    for session in sorted(Path(folder).parent.parent.glob("direct-*"),key=lambda p:p.stat().st_mtime,reverse=True):
        if session==Path(folder).parent:continue
        old=session/"sokurank";vault=old/"recovery-token.bin"
        if not vault.is_file():continue
        try:
            state=read_json(session/"session-state.json")
            if state.get("phase")!="ended":continue
            record=json.loads(crypt(read_small(vault,16384),False))
            if record["identity"]!=identity(config):continue
            if record["expires_at"]<=time.time():vault.unlink(missing_ok=True);continue
            ready={**config,**{k:record[k] for k in ("id","name","token","expires_at")}}
            report=read_json(old/"interruption-report.json")
            if report.get("scope")!=report_scope(ready):continue
            if report.get("status")!="reported":retry_interruption(old,ready)
            vault.unlink(missing_ok=True)
            return "reported"
        except (OSError,ValueError,KeyError,TypeError):continue
    return "none_or_pending"
