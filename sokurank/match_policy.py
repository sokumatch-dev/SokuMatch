"""Local opt-in admission policy, never a claim of server-side latency filtering."""
import json,math
from pathlib import Path
from .settings import atomic_write
PING_LIMITS=(0,50,80,120,150,200,300)
def load_limit(path):
    if path is None:return 0
    try:
        with Path(path).open("rb") as f:raw=f.read(257)
        if len(raw)>256:raise ValueError("policy too large")
        d=json.loads(raw)
        if not isinstance(d,dict) or set(d)!={"schema","max_ping"} or type(d["schema"]) is not int or d["schema"]!=1 or type(d["max_ping"]) is not int or d["max_ping"] not in PING_LIMITS:raise ValueError("invalid policy")
        return d["max_ping"]
    except FileNotFoundError:return 0
def next_limit(limit):
    return PING_LIMITS[(PING_LIMITS.index(limit)+1)%len(PING_LIMITS)]
def save_limit(path,limit):
    if type(limit) is not int or limit not in PING_LIMITS:raise ValueError("invalid ping limit")
    if path is not None:atomic_write(path,json.dumps({"schema":1,"max_ping":limit}).encode("ascii"))
def assess_ping(probe,limit):
    if not limit:return "unlimited"
    if probe is None:return "unmeasured"
    v=probe.median_ms
    if type(v) not in (int,float) or not math.isfinite(v) or v<0 or probe.received<3:return "unmeasured"
    return "over" if v>limit else "ok"
def allowed(probe,limit):
    return assess_ping(probe,limit) in ("ok","unlimited")
