import socket,threading,time,tempfile,uuid,unittest,json
from pathlib import Path
from sokurank.relay import Relay,Tunnel
from sokurank.connection import Ticket
from sokurank.diagnostic_report import record_event,export_share
from sokurank.recommendation import recommend
from sokurank.probe import ProbeResult

def wait(predicate,seconds=5):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if predicate():return True
        time.sleep(.03)
    return False
class Connection443(unittest.TestCase):
    def test_authenticated_relay_and_direct_game_bytes(self):
        mid=uuid.uuid4().hex
        keys={b"H":b"h"*32,b"G":b"g"*32,"game":False,"direct":True}
        server=Relay("127.0.0.1",0,lambda m:keys if m==mid else None)
        stop=threading.Event();worker=threading.Thread(target=server.serve,args=(stop,),daemon=True);worker.start()
        h=g=None
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as hg,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as gg,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as free:
            try:
                hg.bind(("127.0.0.1",0));gg.bind(("127.0.0.1",0));free.bind(("127.0.0.1",0));gp=free.getsockname()[1];free.close()
                a=Ticket(mid,uuid.uuid4().hex,"host","127.0.0.1",hg.getsockname()[1],"127.0.0.1",20001,"A","B")
                b=Ticket(mid,uuid.uuid4().hex,"guest","127.0.0.1",gp,"127.0.0.1",20002,"B","A")
                h=Tunnel(a,keys[b"H"],"127.0.0.1",server.port,b"d"*32)
                g=Tunnel(b,keys[b"G"],"127.0.0.1",server.port,b"d"*32)
                self.assertTrue(h.start());self.assertTrue(g.start())
                self.assertTrue(h.try_direct());self.assertTrue(g.try_direct())
                h.select_route("direct");g.select_route("direct")
                self.assertTrue(wait(lambda:h.path_ready("direct") and g.path_ready("direct")))
                self.assertFalse(g.game_gate_ready())
                h.enable_game();g.enable_game();keys["game"]=True
                self.assertTrue(wait(lambda:h.game_gate_ready() and g.game_gate_ready()))
                hg.settimeout(3);gg.settimeout(3)
                for route in ("direct","relay"):
                    if route=="relay":h.fallback();g.fallback()
                    self.assertTrue(wait(lambda:h.path_ready(route) and g.path_ready(route)))
                    gg.sendto(route.encode(),("127.0.0.1",gp));data,peer=hg.recvfrom(100)
                    self.assertEqual(data,route.encode())
                    hg.sendto(b"response",peer);self.assertEqual(gg.recvfrom(100)[0],b"response")
            finally:
                if h:h.close()
                if g:g.close()
                stop.set();worker.join(2);server.close()
    def test_safe_diagnostic_timeline(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"sokurank";p.mkdir()
            for state in ("ready","dispatching"):
                (p/"integration-status.ini").write_text(f"[Integration]\nstate={state}\nroute=relay\ncoordinator=ready\nupdated_at={int(time.time())}\nmatch_id=secret_key\nconnected=0\n",encoding="utf-16")
                record_event(p)
            export_share(p.parent)
            raw=(p.parent/"diagnostic-share.json").read_text();self.assertNotIn("secret_key",raw);self.assertEqual(len(json.loads(raw)["connection_events"]),2)
    def test_quality_relaxation(self):
        self.assertEqual(recommend(ProbeResult(5,5,32,40,12,0,"127.0.0.1",20001,time.time())).quality,"good")
        self.assertEqual(recommend(ProbeResult(5,2,32,40,12,60,"127.0.0.1",20001,time.time())).quality,"unavailable")
