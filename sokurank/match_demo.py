"""Explicit local simulation for the experimental in-game menu.
No sockets, no actual game connection, separate per-session test database.
"""
from pathlib import Path
import time
import uuid
from .matchmaking import LocalMatchmaking,MatchError
from .settings import atomic_write

class DemoSession:
    def __init__(self,folder):
        self.folder=Path(folder)
        self.folder.mkdir(parents=True,exist_ok=True)
        # Never open real or pre-existing ranked databases.
        db=self.folder/"demo-matchmaking.sqlite"
        if db.exists():raise FileExistsError(db)
        self.store=LocalMatchmaking(db)
        self.player=self.store.create_player("Local Demo")
        self.peer=self.store.create_player("Demo Opponent")
        self.mode="none";self.mid=None;self.state="idle";self.message="ready";self.delta=0
        self.write_status()
    def close(self):self.store.close()
    def write_status(self):
        p=self.store.profile(self.player["token"])
        peer=self.store.profile(self.peer["token"])
        lines={"state":self.state,"mode":self.mode,"rating":p["rating"],"opponent_rating":peer["rating"],
               "wins":p["wins"],"losses":p["losses"],"delta":self.delta,"message":self.message}
        atomic_write(self.folder/"match-demo-status.ini",("[Demo]\n"+"".join(f"{k}={v}\n" for k,v in lines.items())).encode("ascii"))
    def tick(self):
        if self.state=="maintenance":
            from .maintenance import released
            if released(self.folder):self.state=self.maintenance_previous;self.write_status()
            return
        if self.mid and self.state in ("offered","playing","ready"):
            state=self.store.get(self.player["token"],self.mid)["state"]
            if state!=self.state:self.state=state;self.message="state_changed";self.write_status()
    def command(self,command):
        from .maintenance import ACTIONS,grant
        if command in ACTIONS:
            if self.state not in ("idle","complete","cancelled","expired","disputed"):raise MatchError("maintenance requires idle")
            grant(self.folder,command);self.maintenance_previous=self.state;self.state="maintenance";self.write_status();return
        if self.state=="maintenance":raise MatchError("maintenance in progress")
        p,q=self.player["token"],self.peer["token"]
        if command in ("start_ranked","start_free"):
            if self.state in ("offered","ready","playing"):raise MatchError("demo already active")
            self.mode=command.removeprefix("start_")
            self.mid=None;self.delta=0
            self.store.join(p,self.mode)
            m=self.store.join(q,self.mode)
            if m["state"]!="offered":
                self.store.cancel_queue(p);self.store.cancel_queue(q)
                self.state="idle";self.message="no_demo_pair";self.write_status();return
            self.mid=m["id"];self.state="offered";self.message="demo_found"
        elif command=="accept" and self.state=="offered":
            self.store.respond(p,self.mid,True)
            self.store.respond(q,self.mid,True)
            self.store.acknowledge(p,self.mid)
            r=self.store.acknowledge(q,self.mid)
            self.state=r["state"];self.message="simulated_match_only"
        elif command in ("decline","abort") and self.state in ("offered","ready","playing"):
            r=self.store.abort(p,self.mid)
            self.state=r["state"];self.message="cancelled"
        elif command in ("win","loss") and self.state=="playing":
            result=(2,1) if command=="win" else (1,2)
            before=self.store.profile(p)["rating"]
            self.store.report_simulated(p,self.mid,*result,"sim:"+uuid.uuid4().hex)
            r=self.store.report_simulated(q,self.mid,*reversed(result),"sim:"+uuid.uuid4().hex)
            self.delta=self.store.profile(p)["rating"]-before
            self.state=r["state"];self.message="simulated_result"
        else:raise MatchError("invalid demo action")
        self.write_status()
    def consume(self):
        request=self.folder/"match-demo-request.txt"
        claimed=self.folder/"match-demo-processing.txt"
        if claimed.exists():return # retain after an unexpected crash instead of replaying
        try:request.rename(claimed)
        except FileNotFoundError:return
        try:
            with claimed.open("rb") as f:raw=f.read(65)
            if len(raw)>64:raise MatchError("request too large")
            self.command(raw.decode("ascii").strip())
        except (UnicodeError,MatchError):
            self.message="invalid_demo_action";self.write_status()
        finally:claimed.unlink(missing_ok=True)

def run_bridge(folder,process,*,stop_event=None):
    demo=None
    try:
        demo=DemoSession(folder)
        while process.poll() is None and not (stop_event and stop_event.is_set()):
            demo.tick()
            if process.poll() is not None or (stop_event and stop_event.is_set()):break
            demo.consume()
            if stop_event:stop_event.wait(.15)
            else:time.sleep(.15)
    except Exception as exc:
        (Path(folder)/"match-demo-error.txt").write_text(str(exc),encoding="utf-8")
    finally:
        if demo:demo.close()

def main():
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        demo=DemoSession(folder)
        try:
            for command in ("start_ranked","accept","win","start_free","accept","loss"):
                demo.command(command)
                print(command, "->",demo.state,"rating",demo.store.profile(demo.player["token"])["rating"],"delta",demo.delta)
            print("LOCAL simulation only; no real connection or rating.")
        finally:demo.close()
if __name__=="__main__":main()
