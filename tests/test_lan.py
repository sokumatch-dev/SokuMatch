import unittest,tempfile,threading,time
from pathlib import Path
from dataclasses import replace
from sokurank.probe import Echo,measure,private_ipv4,ProbeResult
from sokurank.connection import make_pair,write_request,read_ack,native_request
from sokurank.evidence import MatchEvidence,compare_candidates
from sokurank.engine import Observer,Sample

class ProbeTests(unittest.TestCase):
 def test_private_only(self):
    for ip in ("127.0.0.1","192.168.1.2","10.0.0.2","172.16.0.1"):self.assertEqual(private_ipv4(ip),ip)
    for ip in ("8.8.8.8","localhost","0.0.0.0","172.32.0.1","127.00.0.1"):
        with self.assertRaises(ValueError):private_ipv4(ip)
 def test_real_loopback_udp(self):
    key=b"x"*32;stop=threading.Event()
    with Echo("127.0.0.1",0,"127.0.0.1",key) as e:
        worker=threading.Thread(target=e.serve,args=(stop,));worker.start()
        try:
            r=measure("127.0.0.1",e.port,key,count=5,timeout=.2)
            print("loopback actual:",r)
            self.assertEqual(r.received,5);self.assertIsNotNone(r.median_ms);self.assertEqual(r.loss_pct,0)
            wrong=measure("127.0.0.1",e.port,b"z"*32,count=2,timeout=.03)
            self.assertEqual(wrong.received,0);self.assertIsNone(wrong.median_ms)
        finally:stop.set();worker.join()
class ConnectionTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.folder=Path(self.tmp.name)
    self.host,self.guest=make_pair("127.0.0.1",10800,"miso","demo")
    self.now=1000
    (self.folder/"loader-status.txt").write_text("giuroll=0.6.18\ninitialized=1\n")
    (self.folder/"connect-adapter-status.txt").write_text("ready\n")
    self.probe=ProbeResult(5,5,.2,.5,.1,0,self.host.peer_ip,self.host.peer_probe_port,self.now)
 def test_valid_request_and_ack(self):
    write_request(self.folder,self.host,self.probe,user_accepted=True,clock=lambda:self.now)
    self.assertEqual((self.folder/"connect-request.txt").read_bytes(),native_request(self.host,self.now))
    self.assertTrue((self.folder/"connection-ticket.json").exists())
    self.assertIsNone(read_ack(self.folder,self.host))
    (self.folder/"connect-result.txt").write_text("SRCONNECT1\n"+self.host.request_id+"\ndispatched\n")
    self.assertEqual(read_ack(self.folder,self.host),"dispatched")
    with self.assertRaises(ValueError):read_ack(self.folder,self.guest)
    with self.assertRaises(ValueError):write_request(self.folder,self.host,self.probe,user_accepted=True,clock=lambda:self.now)
 def test_no_confirmation(self):
    with self.assertRaises(ValueError):write_request(self.folder,self.host,self.probe,clock=lambda:self.now)
    self.assertFalse((self.folder/"connect-request.txt").exists())
 def test_wrong_probe(self):
    for r in (replace(self.probe,host="10.0.0.2"),replace(self.probe,measured_at=800),replace(self.probe,received=2,loss_pct=60)):
        with self.assertRaises(ValueError):write_request(self.folder,self.host,r,user_accepted=True,clock=lambda:self.now)
 def test_guest_host_ready(self):
    probe=replace(self.probe,port=self.guest.peer_probe_port)
    with self.assertRaises(ValueError):write_request(self.folder,self.guest,probe,user_accepted=True,clock=lambda:self.now)
    write_request(self.folder,self.guest,probe,user_accepted=True,host_ready=True,clock=lambda:self.now)
 def test_missing_native_optin(self):
    (self.folder/"connect-adapter-status.txt").unlink()
    with self.assertRaises(ValueError):write_request(self.folder,self.host,self.probe,user_accepted=True,clock=lambda:self.now)

class EvidenceTests(unittest.TestCase):
 def setUp(self):self.h,self.g=make_pair("127.0.0.1",10800,"miso","demo")
 def events(self,role):
    o=Observer(dedup_window_seconds=12)
    if role=="host":
        base=Sample(13,4,0,6,5,0,0,"miso","demo");ko=replace(base,mode=5,left_win=2,right_win=1);pre=Sample(8,4)
    else:
        base=Sample(14,5,0,6,5,0,0,"miso","demo");ko=replace(base,mode=5,left_win=2,right_win=1);pre=Sample(9,5)
    return [e for s in [pre,base,ko,ko,ko] for e in o.feed(s)]
 def test_mirror(self):
    h,g=MatchEvidence(self.h),MatchEvidence(self.g)
    h.dispatch("dispatched");g.dispatch("dispatched")
    for e in self.events("host"):h.feed(e)
    for e in self.events("guest"):g.feed(e)
    self.assertEqual(h.state,"complete_candidate");self.assertEqual(g.state,"complete_candidate")
    self.assertEqual(compare_candidates(h.result,g.result),"matching_candidates_unverified")
    self.assertFalse(h.result["ranked"]);self.assertFalse(g.result["verified"])
    self.assertIsNone(h.feed(self.events("host")[-1]))
 def test_unbound(self):
    h=MatchEvidence(self.h)
    for e in self.events("host"):self.assertIsNone(h.feed(e))
    self.assertIsNone(h.result)
 def test_wrong_opponent(self):
    h=MatchEvidence(self.h);h.dispatch("dispatched")
    start,result=self.events("host");h.feed(start);h.feed(dict(result,opponent_profile="wrong"))
    self.assertEqual(h.state,"review");self.assertIsNone(h.result)
 def test_duplicate_ko(self):
    h=MatchEvidence(self.h);h.dispatch("dispatched")
    start,result=self.events("host");h.feed(start);h.feed(dict(result,event="duplicate_ko_suspected"))
    self.assertEqual(h.state,"review")
 def test_disconnect(self):
    h=MatchEvidence(self.h);h.dispatch("dispatched")
    start,result=self.events("host");h.feed(start);h.feed({"event":"observation_aborted"});self.assertIsNone(h.feed(result))
    self.assertEqual(h.state,"aborted")
