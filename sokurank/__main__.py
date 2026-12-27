import argparse,json,time,sys

from .engine import Sample, Observer
from .tskdb import load_history

def demo():
    o=Observer()
    rows=[Sample(8,4), Sample(13,4,0,6,5,0,0,"miso","Demo"),
          *[Sample(13,4,5,6,5,2,1,"miso","Demo")]*5]
    return [e for s in rows for e in o.feed(s)]
def print_event(e):
    print(json.dumps(e,ensure_ascii=False),flush=True)
def main():
    p=argparse.ArgumentParser(description="Soku Rank Match Phase 1 — local observation")
    sp=p.add_subparsers(dest="cmd",required=True)
    sp.add_parser("demo")
    hist=sp.add_parser("history");hist.add_argument("db");hist.add_argument("--limit",type=int,default=100)
    live=sp.add_parser("live");live.add_argument("--game-exe",required=True)
    live.add_argument("--sha256",required=True);live.add_argument("--compatibility",choices=["vanilla","giuroll-hagb"],required=True)
    live.add_argument("--log",default="soku-observation.jsonl")
    args=p.parse_args()
    if args.cmd=="demo":
        for event in demo():print_event(event)
    elif args.cmd=="history":
        for e in load_history(args.db,args.limit):print_event(e)
    else:
        import re
        from .winreader import WinReader,ReadError
        if not re.fullmatch("[0-9a-fA-F]{64}",args.sha256):
            p.error("SHA-256 must be 64 hexadecimal characters")
        reader=WinReader(args.game_exe,args.sha256,args.compatibility)
        observer=Observer(dedup_window_seconds=12 if args.compatibility=="giuroll-hagb" else 0)
        print("Local read-only observation. Start before online character select. Ctrl+C to exit.",flush=True)
        print("Unverified game-build hash:",reader.digest,flush=True)
        try:
            # exclusive create avoids mixing sessions or overwriting logs
            with open(args.log,"x",encoding="utf-8",buffering=1) as f:
                last_error=None
                while True:
                    try:
                        s=reader.sample()
                        last_error=None
                    except ReadError as exc:
                        s=None
                        if str(exc)!=last_error:
                            print("Read skipped:",exc,file=sys.stderr,flush=True)
                        last_error=str(exc)
                    for e in observer.feed(s):
                        print_event(e); f.write(json.dumps(e,ensure_ascii=False)+"\n")
                    observer.events.clear()
                    time.sleep(.05)
        except KeyboardInterrupt:
            print("Stopped.")
        finally:
            reader.close()
if __name__=="__main__":
    main()
