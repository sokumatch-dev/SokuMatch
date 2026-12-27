"""Only after a completed match: native root-menu rearm and immutable archive."""
from pathlib import Path
import time,os
from .settings import atomic_write
from .connection import uid,read_ack

FILES=("connect-processing.txt","connect-result.txt","connection-ticket.json","connect-error.txt","host-menu-status.txt","connect-return-status.txt",
       "rearm-processing.txt","rearm-result.txt","rearm-error.txt","bound-start.json","bound-candidate.json","bound-abort.json","bound-return.json","evidence-state.txt")
def supported(folder):
    try:return (Path(folder)/"connect-continuous.txt").read_bytes()==b"SRREARM1\n"
    except OSError:return False
def request_rearm(folder,ticket,clock=time.time):
    folder=Path(folder);uid(ticket.request_id)
    if not supported(folder) or read_ack(folder,ticket)!="dispatched":raise ValueError("continuous adapter or previous ack unavailable")
    if any((folder/n).exists() for n in ("connect-request.txt","rearm-request.txt","rearm-processing.txt","rearm-result.txt","rearm-error.txt")):raise ValueError("ambiguous pending native command")
    atomic_write(folder/"rearm-request.txt",f"SRREARM1\n{ticket.request_id}\n{int(clock())+120}\n".encode("ascii"))
def finish_rearm(folder,ticket):
    folder=Path(folder)
    if (folder/"rearm-error.txt").exists():raise ValueError("native rearm rejected")
    result=folder/"rearm-result.txt"
    if not result.exists():return False
    if result.read_bytes()!=f"SRREARM1\n{ticket.request_id}\nready\n".encode("ascii"):raise ValueError("rearm ack mismatch")
    if any((folder/n).exists() for n in ("connect-request.txt","rearm-request.txt")):raise ValueError("command still pending")
    if read_ack(folder,ticket)!="dispatched":raise ValueError("previous ack changed")
    dest=folder/"archive"/uid(ticket.request_id);dest.mkdir(parents=True,exist_ok=False)
    for name in FILES:
        path=folder/name
        if path.exists():path.rename(dest/name)
    return True
