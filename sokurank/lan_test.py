"""Manual opt-in LAN test setup (no public endpoints).
CLI does not activate native mode unless launched with the GUI test checkbox.
"""
import argparse,json,secrets,threading
from dataclasses import asdict
from pathlib import Path
from .connection import Ticket,make_pair,write_request
from .probe import Echo,measure,ProbeResult
from .evidence import compare_candidates

def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def exclusive(p,data):
    with Path(p).open("x",encoding="utf-8") as f:json.dump(data,f,ensure_ascii=False,indent=2)
def main():
    p=argparse.ArgumentParser(description="SokuRank LAN test only")
    sub=p.add_subparsers(dest="cmd",required=True)
    create=sub.add_parser("pair");create.add_argument("--out",required=True)
    create.add_argument("--host-ip",required=True);create.add_argument("--guest-ip",required=True)
    create.add_argument("--host-name",required=True);create.add_argument("--guest-name",required=True)
    create.add_argument("--game-port",type=int,default=10800)
    create.add_argument("--host-probe",type=int,default=10801);create.add_argument("--guest-probe",type=int,default=10802)
    for cmd in ("echo","measure","dispatch"):
        a=sub.add_parser(cmd);a.add_argument("ticket")
        if cmd=="dispatch":
            a.add_argument("probe");a.add_argument("session_sokurank")
            a.add_argument("--accept",action="store_true");a.add_argument("--host-ready",action="store_true")
        else:
            a.add_argument("--bind-ip",required=True)
            if cmd=="echo":a.add_argument("--port",required=True,type=int)
            else:a.add_argument("--out",required=True)
    cmp=sub.add_parser("compare");cmp.add_argument("host");cmp.add_argument("guest")
    d=p.parse_args()
    if d.cmd=="pair":
        host,guest=make_pair(d.host_ip,d.game_port,d.host_name,d.guest_name,d.guest_ip,d.host_probe,d.guest_probe)
        out=Path(d.out);out.mkdir(parents=True,exist_ok=False)
        key=secrets.token_hex(32)
        for t in (host,guest):exclusive(out/(t.role+".json"),{"ticket":asdict(t),"probe_key":key})
        print("Private pair files created. Share guest.json only with the consenting test peer.")
        return
    if d.cmd=="compare":
        print(compare_candidates(read(d.host),read(d.guest)));return
    record=read(d.ticket);t=Ticket(**record["ticket"]);key=bytes.fromhex(record["probe_key"])
    if d.cmd=="echo":
        if d.port==t.game_port:raise ValueError("probe cannot use game port")
        print("Test echo active for up to 120 seconds. Ctrl+C to stop.")
        with Echo(d.bind_ip,d.port,t.peer_ip,key) as e:e.serve(threading.Event(),120)
    elif d.cmd=="measure":
        r=measure(t.peer_ip,t.peer_probe_port,key,bind_ip=d.bind_ip)
        exclusive(d.out,asdict(r));print(json.dumps(asdict(r)))
    else:
        write_request(d.session_sokurank,t,ProbeResult(**read(d.probe)),user_accepted=d.accept,host_ready=d.host_ready)
        print("One experimental request written; dispatched is not connected. No real ranking.")
if __name__=="__main__":main()
