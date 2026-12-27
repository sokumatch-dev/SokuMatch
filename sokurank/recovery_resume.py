"""Local recovery receipts, verified against the existing coordinator.
No game evidence, rating changes, secret storage or automatic retry votes.
"""
from pathlib import Path
import re
from .recovery import read_json,write_json,report_scope
from .matchmaking import MatchError

REASONS=("game_interrupted","desync_reported")
HEX=re.compile(r"[0-9a-f]{32}")
def valid(r,config):
    if r.get("schema")!=1 or r.get("scope")!=report_scope(config):return False
    if not all(isinstance(r.get(k),str) and HEX.fullmatch(r[k]) for k in ("match_id","request_id")):return False
    if r.get("status") not in ("pending","reported"):return False
    if "invite_identity" in r:
        from .recovery_vault import identity
        if not config.get("invite_reference") or r["invite_identity"]!=(config.get("recovery_identity") or identity(config)):return False
    return True

def receipt(config,mid,request,status="pending",**extra):
    r=dict(schema=1,scope=report_scope(config),match_id=mid,request_id=request,status=status,**extra)
    if config.get("invite_reference"):
        from .recovery_vault import identity
        r["invite_identity"]=config.get("recovery_identity") or identity(config)
    return r

def previous(folder,config,lobby):
    """Newest ended session only, never walk back through already reviewed games.
    Pre-login DPAPI recovery remains necessary on servers that block active logins.
    A fresh authenticated token may verify an old receipt after that step.
    """
    folder=Path(folder)
    if not config.get("invite_trusted"):return None
    root=folder.parent.parent
    for session in sorted(root.glob("direct-*"),reverse=True):
        if session==folder.parent or session.is_symlink() or not session.is_dir():continue
        if getattr(session.lstat(),"st_file_attributes",0)&0x400:continue
        path=session/"sokurank/interruption-report.json"
        if path.is_symlink() or path.parent.is_symlink():continue
        try:
            if read_json(session/"session-state.json").get("phase")!="ended":continue
            r=read_json(path)
            if not valid(r,config):continue
        except (OSError,ValueError,KeyError,TypeError):continue
        if r.get("reviewed") is True:return None
        mid=r["match_id"];token=config["token"]
        # Server validates membership and ticket; no client result submission.
        if r["status"]=="pending":
            try:state=lobby.report_game_exit(token,mid,r["request_id"])
            except MatchError:
                # Invalid/never-claimed ticket: never report a different one.
                # The authenticated details call below still verifies its state.
                state=None
            if state is not None:
                r.update(status="reported",state=state);write_json(path,r)
        d=lobby.details(token,mid)
        if d.get("ticket",{}).get("request_id")!=r["request_id"]:raise MatchError("recovery ticket mismatch")
        if d.get("state")=="disputed" and d.get("reason") in REASONS and d.get("mode") in ("ranked","free"):
            return path,mid,d
        if d.get("state") in ("complete","cancelled","expired","disputed"):
            reviewed(path,mid,config);return None
        # A current active match cannot be replaced or forgotten.
        raise MatchError("previous match not settled")
    return None

def reviewed(path,mid,config):
    path=Path(path);r=read_json(path)
    if not valid(r,config) or r["match_id"]!=mid:raise MatchError("recovery receipt mismatch")
    if r.get("reviewed") is not True:
        r["reviewed"]=True;write_json(path,r)
