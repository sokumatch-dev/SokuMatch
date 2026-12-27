"""Bounded shutdown after the owned game process has actually exited."""

from .settings import atomic_write
from pathlib import Path
import json, time

class ExitDrain:
    def __init__(self,timeout=5.0):
        self.timeout=timeout
        self.started=None

    def check(self,*workers,now=None):
        # Only invoked once the owned Popen has returned a real exit code.
        now=time.monotonic() if now is None else now
        if self.started is None:self.started=now
        if not any(w is not None and w.is_alive() for w in workers):
            return "done"
        return "timeout" if now-self.started>=self.timeout else "waiting"

def write_shutdown_diagnostic(dest,stage,exc=None):
    """Local diagnostic only; omit exception messages/config/tokens."""
    if dest is None:return
    try:
        folder=Path(dest)/"sokurank"
        # A separate file per fixed stage preserves different failure reasons.
        atomic_write(folder/("launcher-"+stage+".json"),json.dumps({
            "stage":stage,"time":int(time.time()),"error_type":type(exc).__name__ if exc else None
        }).encode("ascii"))
    except Exception:
        # Diagnostic failure must never prevent shutdown.
        pass
