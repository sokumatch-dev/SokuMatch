import unittest
from dataclasses import replace
from types import SimpleNamespace
from sokurank.engine import Observer,Sample
from sokurank.evidence import TitleReturn,return_record
from sokurank.integration_bridge import Bridge
import time

class Regression(unittest.TestCase):
    def test_transient_profiles_then_exact_match(self):
        clock=[0.]
        o=Observer(clock=lambda:clock[0],start_identity=("A","B"),start_stable_seconds=.15,read_grace_seconds=.6)
        o.feed(Sample(8,4))
        s=Sample(13,4,0,6,7,0,0,"A","profile1p")
        self.assertEqual(o.feed(s),[])
        clock[0]=.3
        self.assertEqual(o.feed(replace(s,left_name="",right_name="")),[])
        clock[0]=.4
        s=replace(s,right_name="B")
        self.assertEqual(o.feed(s),[])
        clock[0]=.6
        self.assertEqual(o.feed(s)[0]["event"],"game_observed")
        self.assertEqual(o.feed(replace(s,right_name="")),[])
        clock[0]=.7
        self.assertEqual(o.feed(s),[])
        self.assertTrue(o.active)
        self.assertEqual(o.identity[-2:],("A","B"))
    def test_wrong_profile_never_binds(self):
        o=Observer(start_identity=("A","B"),start_stable_seconds=.1)
        o.feed(Sample(8,4))
        for _ in range(20):
            self.assertEqual(o.feed(Sample(13,4,0,6,7,0,0,"A","C")),[])
        self.assertFalse(o.active)
    def test_independent_return_after_terminal_evidence(self):
        r=TitleReturn();e=SimpleNamespace(state="observing",game="g",t=SimpleNamespace(match_id="m",request_id="r"))
        self.assertFalse(r.feed(Sample(2,0),e,0))
        e.state="complete_candidate"
        self.assertFalse(r.feed(Sample(2,0),e,1))
        self.assertFalse(r.feed(Sample(13,4),e,2.1))
        self.assertFalse(r.feed(Sample(2,0),e,3))
        self.assertTrue(r.feed(Sample(2,0),e,4.1))
        self.assertFalse(r.feed(None,e,4.2))
        marker=return_record(e,time.time())
        b=SimpleNamespace(ticket=e.t,ack=True,read_evidence=lambda _:marker)
        self.assertTrue(Bridge.observed_return(b,{"game_id":"g"},"complete_candidate"))
        self.assertFalse(Bridge.observed_return(b,{"game_id":"old"},"complete_candidate"))
        marker["request_id"]="stale"
        self.assertFalse(Bridge.observed_return(b,{"game_id":"g"},"complete_candidate"))
