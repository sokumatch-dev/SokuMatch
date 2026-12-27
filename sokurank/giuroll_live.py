from pathlib import Path
from .standalone import GIUROLL_SHA256,digest
from .giuroll_live_pin import LIVE_SHA256
EXPORTS={"sokurank_settings_abi_v1","sokurank_apply_settings_v1"}
def allowed_hashes():
    return {GIUROLL_SHA256}|({LIVE_SHA256} if LIVE_SHA256 else set())
def select(vendor,stock=False):
    path=Path(vendor)/("giuroll-live.dll" if LIVE_SHA256 and not stock else "giuroll.dll")
    expected=LIVE_SHA256 if LIVE_SHA256 and not stock else GIUROLL_SHA256
    if digest(path)!=expected:raise ValueError("Giuroll mismatch")
    return path,expected
