"""Read-only live Windows startup evidence for a specifically launched game.
No DLL injection, extra initialization calls, or network operations.
"""
import os,time
from pathlib import Path
from .compatibility import module_paths,assess_modules
from .recovery import windows_pid_state,read_marker,startup_status,write_json,expected_game

TRACES=("standalone_loading","standalone_dll_loaded","standalone_initializing",
        "standalone_init_returned_true","standalone_init_returned_false",
        "swrstoys_checking_module","swrstoys_loaded_abi_verified")
STATES=("native_error","duplicate_named_giuroll","waiting_for_module","waiting_for_window",
        "standalone_init_observed","swrstoys_loaded_abi_only","loader_notification_only",
        "inspection_unavailable","process_unavailable")

def windows_visible(pid,expected):
    if os.name!="nt" or windows_pid_state(pid,expected)!="running":
        raise OSError("Windows process unavailable")
    import ctypes as c
    from ctypes import wintypes as w
    user=c.WinDLL("user32",use_last_error=True)
    callback_type=c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    user.EnumWindows.argtypes=[callback_type,w.LPARAM];user.EnumWindows.restype=w.BOOL
    user.GetWindowThreadProcessId.argtypes=[w.HWND,c.POINTER(w.DWORD)];user.GetWindowThreadProcessId.restype=w.DWORD
    user.IsWindowVisible.argtypes=[w.HWND];user.IsWindowVisible.restype=w.BOOL
    found=[]
    @callback_type
    def callback(hwnd,_):
        owner=w.DWORD()
        if user.GetWindowThreadProcessId(hwnd,c.byref(owner)) and owner.value==pid and user.IsWindowVisible(hwnd):
            found.append(True)
        return True
    if not user.EnumWindows(callback,0) or windows_pid_state(pid,expected)!="running":
        raise OSError("Window enumeration unavailable")
    return bool(found)

def classify(*,process,visible,modules,trace,native_error,notification):
    if process!="running":return "process_unavailable"
    if native_error:return "native_error"
    if modules is None or visible is None:return "inspection_unavailable"
    if modules.get("other_named_giuroll_count",0)+modules.get("other_alias_giuroll_count",0)>0:return "duplicate_named_giuroll"
    if trace=="standalone_init_returned_false":return "native_error"
    if not modules.get("builtin_giuroll_loaded") or not modules.get("proxy_loaded"):
        return "waiting_for_module"
    if modules.get("mode")=="swrstoys" and not modules.get("sokurank_module_loaded"):
        return "waiting_for_module"
    if not visible:return "waiting_for_window"
    if not notification:return "waiting_for_module"
    if trace=="standalone_init_returned_true" and modules.get("mode")=="standalone":
        return "standalone_init_observed"
    if trace=="swrstoys_loaded_abi_verified" and modules.get("mode")=="swrstoys":
        return "swrstoys_loaded_abi_only"
    return "loader_notification_only"

def capture(session,pid):
    session=Path(session);folder=session/"sokurank";expected=expected_game(session)
    process=windows_pid_state(pid,expected);modules=None;visible=None
    if process=="running":
        try:
            modules=assess_modules(session,module_paths(pid,expected))
            write_json(session/"module-check.json",modules)
        except (OSError,ValueError,TypeError):modules=None
        try:visible=windows_visible(pid,expected)
        except (OSError,ValueError):pass
        process=windows_pid_state(pid,expected)
    trace=read_marker(folder,"giuroll-trace.txt")
    if trace not in TRACES:trace="unknown"
    diag=startup_status(folder)
    state=classify(process=process,visible=visible,modules=modules,trace=trace,native_error=diag["stage"]=="native_error",notification=diag["loader_ready"])
    result={"schema":1,"observed_at":int(time.time()),"state":state,"process_running":process=="running",
            "visible_window_observed":visible,"module_snapshot_observed":modules is not None,
            "builtin_giuroll_loaded":modules.get("builtin_giuroll_loaded") if modules else None,
            "other_named_giuroll_count":modules.get("other_named_giuroll_count") if modules else None,
            "trace":trace,"loader_notification":diag["loader_ready"],
            "init_return_observed":state=="standalone_init_observed",
            "gameplay_verified":False}
    write_json(session/"startup-probe.json",result)
    return result
