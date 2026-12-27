"""Bounded local renderer diagnostics. A missed EndScene is not proof of a hang."""
import os
import struct
from pathlib import Path

WIRE=struct.Struct("<9I")
MAGIC=0x31485253
STAGES={1:"cooperative",2:"mode",3:"overlay",4:"original_end_scene",5:"capture",6:"complete"}
MODES={0:"unknown",1:"windowed",2:"exclusive"}
DEVICES={0:"unknown",1:"ready",2:"lost",3:"not_reset",4:"unavailable"}

def parse(raw,pid):
    if len(raw)!=WIRE.size:return None
    magic,seq,owner,tick,frame,stage,mode,device,focused=WIRE.unpack(raw)
    if magic!=MAGIC or seq%2 or owner!=pid or stage not in STAGES or mode not in MODES or device not in DEVICES or focused not in (0,1):return None
    return dict(tick=tick,frame=frame,stage=STAGES[stage],mode=MODES[mode],device=DEVICES[device],focused=bool(focused))

def read(folder,pid):
    try:
        with (Path(folder)/"render-health.bin").open("rb",buffering=0) as f:
            a=f.read(WIRE.size+1);f.seek(0);b=f.read(WIRE.size+1)
        return parse(a,pid) if a==b else None
    except OSError:return None

def classify(sample,now,*,foreground,hung):
    if not sample:return {"state":"unobserved"}
    age=(now-sample["tick"])&0xffffffff
    if age>=0x80000000:return {"state":"unobserved"}
    # Focus loss, device loss and time outside EndScene can all be normal.
    state=("window_hung" if hung else "inactive" if not foreground else
           "device_transition" if sample["device"] in ("lost","not_reset","unavailable") else
           "render_gap" if age>=10000 and sample["focused"] else "observed")
    return {"state":state,"age_ms":age,**{k:sample[k] for k in ("stage","mode","device","frame")}}

def observe(folder,pid,hung=False):
    if os.name!="nt":return {"state":"unobserved"}
    import ctypes as c
    from ctypes import wintypes as w
    k=c.WinDLL("kernel32");u=c.WinDLL("user32")
    k.GetTickCount.restype=w.DWORD
    u.GetForegroundWindow.restype=w.HWND
    u.GetWindowThreadProcessId.argtypes=[w.HWND,c.POINTER(w.DWORD)]
    owner=w.DWORD();hwnd=u.GetForegroundWindow()
    if hwnd:u.GetWindowThreadProcessId(hwnd,c.byref(owner))
    return classify(read(folder,pid),k.GetTickCount(),foreground=owner.value==pid,hung=hung)
