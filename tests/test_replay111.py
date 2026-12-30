"""Synthetic samples only; no game or production access."""
import unittest
from dataclasses import replace
from sokurank.engine import Sample, Observer

class Replay111(unittest.TestCase):
    def simulate(self,gap,progress=True,identity_change=False,stall=False):
        t=[0.]
        o=Observer(clock=lambda:t[0],start_identity="observed",start_stable_seconds=.15,
                   ko_stable_seconds=.6,read_grace_seconds=.6,dedup_window_seconds=12,continuous_replay=True)
        def feed(s,n=1):
            for _ in range(n): t[0]+=.05;o.feed(s)
        s=Sample(14,5,0,6,2,0,0,"A","B",(100,200,300))
        feed(Sample(9,5));feed(s,24);feed(replace(s,mode=5,left_win=2),20);t[0]+=30
        for _ in range(5):
            feed(s,20)
            if stall:t[0]+=1
            elif gap:feed(None,gap)
        if identity_change:feed(replace(s,right_name="C"))
        if progress:feed(replace(s,left_win=1),40)
        feed(replace(s,mode=5,left_win=2),20)
        return [e["event"] for e in o.events]
    def test_short_gap_recovers_next_game(self):
        self.assertEqual(self.simulate(1),["game_observed","result_candidate"]*2)
    def test_long_gap_does_not_guess(self):
        self.assertEqual(self.simulate(12),["game_observed","result_candidate"])
    def test_same_ko_not_recounted(self):
        self.assertEqual(self.simulate(1,progress=False),["game_observed","result_candidate"])
    def test_identity_change_invalidates_proof(self):
        self.assertEqual(self.simulate(1,identity_change=True),["game_observed","result_candidate"])
    def test_scheduler_stall_not_observation(self):
        self.assertEqual(self.simulate(0,stall=True),["game_observed","result_candidate"])

if __name__=="__main__":unittest.main()
