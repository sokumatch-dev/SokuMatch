"""Bounded per-session maintenance handoff. No credentials or arbitrary commands."""
from pathlib import Path
from .settings import atomic_write
from .matchmaking import MatchError

ACTIONS=frozenset(("maintenance_restart","maintenance_invite","maintenance_logout","maintenance_original","maintenance_borderless"))
def valid_action(action):
    if action not in ACTIONS and action!="maintenance_retry":raise MatchError("invalid maintenance action")
    return action

def online_idle(bridge):
    if bridge.auto_search:return False
    if bridge.state in ("idle","cancelled","expired") and not bridge.mid and not bridge.used:return True
    d=bridge.details or {}
    return bool(bridge.mid and bridge.state in ("complete","cancelled","expired") and d.get("state")==bridge.state
                and d.get("rematch","unavailable") in ("available","unavailable"))

def grant(folder,action):
    folder=Path(folder);valid_action(action)
    for name in ("maintenance-release.txt","maintenance-posted.txt","maintenance-approved.txt"):
        (folder/name).unlink(missing_ok=True)
    if (folder/"maintenance-grant.txt").exists():raise MatchError("maintenance already in progress")
    atomic_write(folder/"maintenance-grant.txt",(action+"\n").encode("ascii"))

def read_grant(folder):
    folder=Path(folder);p=folder/"maintenance-grant.txt";claim=folder/"maintenance-processing.txt"
    try:p.rename(claim)
    except FileNotFoundError:return None
    try:
        with claim.open("rb") as f:data=f.read(65)
        if len(data)>64:raise MatchError("oversized maintenance request")
        return valid_action(data.decode("ascii").strip())
    finally:claim.unlink(missing_ok=True)

def release(folder):
    folder=Path(folder)
    (folder/"maintenance-approved.txt").unlink(missing_ok=True)
    atomic_write(folder/"maintenance-release.txt",b"SRMAINT1\n")

def released(folder):
    p=Path(folder)/"maintenance-release.txt"
    try:
        with p.open("rb") as f:ok=f.read(32)==b"SRMAINT1\n"
    except FileNotFoundError:return False
    p.unlink(missing_ok=True)
    return ok

def approve(folder):
    atomic_write(Path(folder)/"maintenance-approved.txt",b"SRMAINT1\n")

def posted(folder):
    try:
        with (Path(folder)/"maintenance-posted.txt").open("rb") as f:return f.read(32)==b"SRMAINT1\n"
    except OSError:return False

def can_commit(folder,code,timed_out,failed,forced):
    return code==0 and not timed_out and not failed and not forced and posted(folder)

def status(folder,state,mode,conflict):
    # Only known enum values, never invite data.
    if state not in ("ready","dialog","closing","cancelled","error","blocked"):raise ValueError("maintenance state")
    if mode not in ("original","borderless"):raise ValueError("display mode")
    atomic_write(Path(folder)/"system-status.ini",("[System]\nstate="+state+"\nmode="+mode+"\nwindowresizer="+str(int(bool(conflict)))+"\n").encode("utf-16"))
