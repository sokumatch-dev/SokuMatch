"""Pinned Giuroll export signal published by native overlay; not trusted attestation."""
from pathlib import Path
from .connection import uid

STATES={"waiting_baseline","armed","suspected","unavailable"}

def read_signal(folder,ticket):
    if not ticket:return "unavailable"
    path=Path(folder)/("desync-"+uid(ticket.request_id)+".txt")
    try:
        with path.open("rb") as f:raw=f.read(129)
        if len(raw)>128:return "invalid"
        lines=raw.decode("ascii").splitlines()
        if len(lines)!=3 or lines[:2]!=["SRDESYNC1",ticket.request_id] or lines[2] not in STATES:return "invalid"
        return lines[2]
    except FileNotFoundError:return "unavailable"
    except (OSError,UnicodeError):return "invalid"
