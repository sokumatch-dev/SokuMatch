import unittest
from dataclasses import replace
from sokurank.engine import Sample,Observer

class TestObserver(unittest.TestCase):
    def setUp(self):
        self.o=Observer()
        self.base=Sample(13,4,0,6,5,0,0,"miso","test")
        self.ko=replace(self.base,mode=5,left_win=2,right_win=1)
    def feed(self,*samples):
        return [e for s in samples for e in self.o.feed(s)]
    def start(self):
        return self.feed(Sample(8,4),self.base)
    def result(self,events):
        return [e for e in events if e["event"]=="result_candidate"]
    def test_host(self):
        self.start()
        a=self.result(self.feed(*[self.ko]*5))
        self.assertEqual(len(a),1)
        self.assertEqual((a[0]["self_character_id"],a[0]["self_rounds"],a[0]["result"]),(6,2,"win"))
        self.assertFalse(a[0]["ranked"])
    def test_client(self):
        base=replace(self.base,scene=14,comm=5)
        a=self.result(self.feed(Sample(9,5),base,*[replace(base,mode=5,left_win=2,right_win=0)]*3))
        self.assertEqual((a[0]["self_character_id"],a[0]["self_rounds"],a[0]["result"]),(5,0,"loss"))
    def test_attach_mid_game(self):
        self.assertEqual(self.result(self.feed(self.base,*[self.ko]*5)),[])
    def test_local(self):
        self.start()
        self.assertEqual(self.result(self.feed(*[replace(self.ko,scene=5,comm=0)]*5)),[])
    def test_spectate(self):
        self.assertEqual(self.result(self.feed(Sample(12,6),*[replace(self.ko,scene=15,comm=6)]*4)),[])
    def test_ko_first_round(self):
        self.start()
        self.assertEqual(self.result(self.feed(*[replace(self.ko,left_win=1,right_win=0)]*5)),[])
    def test_disconnect(self):
        self.start()
        es=self.feed(self.ko,None,*[self.ko]*4)
        self.assertEqual(self.result(es),[])
        self.assertEqual(es[-1]["event"],"observation_aborted")
    def test_unstable_rollback(self):
        self.start()
        self.assertEqual(self.result(self.feed(self.ko,self.base,self.ko,self.base)),[])
        self.assertEqual(len(self.result(self.feed(*[self.ko]*3))),1)
    def test_duplicate(self):
        self.start()
        self.assertEqual(len(self.result(self.feed(*[self.ko]*4,self.base,*[self.ko]*4))),1)
    def test_second_game(self):
        self.start()
        a=self.result(self.feed(*[self.ko]*3))
        self.feed(Sample(8,4),self.base)
        b=self.result(self.feed(*[self.ko]*3))
        self.assertNotEqual(a[0]["game_id"],b[0]["game_id"])
    def test_invalid_both_two(self):
        self.start()
        self.assertEqual(self.result(self.feed(*[replace(self.ko,right_win=2)]*5)),[])
    def test_invalid_character(self):
        self.start()
        self.assertEqual(self.result(self.feed(*[replace(self.ko,right_id=20)]*5)),[])
    def test_char_change(self):
        self.start()
        self.assertEqual(self.result(self.feed(*[replace(self.ko,right_id=4)]*5)),[])
    def test_role_mismatch(self):
        self.assertEqual(self.result(self.feed(Sample(8,4),replace(self.base,scene=14),*[self.ko]*3)),[])
    def test_missing_ko(self):
        self.start()
        self.assertEqual(self.result(self.feed(*[replace(self.ko,mode=4)]*5)),[])
    def test_missed_boundary(self):
        self.start()
        self.feed(*[self.ko]*3)
        self.assertEqual(self.result(self.feed(self.base,*[self.ko]*3)),[])

class TestGiurollDedup(TestObserver):
    def setUp(self):
        super().setUp()
        self.now=100.0
        self.o=Observer(dedup_window_seconds=12, clock=lambda:self.now)
    def play(self, base=None, ko=None):
        base=base or self.base
        ko=ko or self.ko
        return self.feed(Sample(8,4),base,*[ko]*3)
    def test_second_game(self):
        a=self.result(self.play())
        self.now+=12.001
        b=self.result(self.play())
        self.assertNotEqual(a[0]["game_id"],b[0]["game_id"])
    def test_duplicate_across_boundary(self):
        first=self.result(self.play())[0]
        self.now+=1
        es=self.play()
        self.assertEqual(self.result(es),[])
        dup=es[-1]
        self.assertEqual(dup["event"],"duplicate_ko_suspected")
        self.assertEqual(dup["previous_game_id"],first["game_id"])
        self.assertFalse(dup["ranked"])
        self.assertFalse(dup["verified"])
    def test_refresh_chain_and_boundary(self):
        self.play()
        for delay in (12,12,12):
            self.now+=delay
            self.assertEqual(self.play()[-1]["event"],"duplicate_ko_suspected")
        self.now+=12.001
        self.assertEqual(self.play()[-1]["event"],"result_candidate")
    def test_changed_rounds(self):
        self.play()
        self.now+=1
        self.assertEqual(self.play(ko=replace(self.ko,right_win=0))[-1]["event"],"result_candidate")
    def test_changed_name(self):
        self.play()
        self.now+=1
        self.assertEqual(self.play(replace(self.base,right_name="other"),replace(self.ko,right_name="other"))[-1]["event"],"result_candidate")
    def test_changed_character(self):
        self.play()
        self.now+=1
        self.assertEqual(self.play(replace(self.base,right_id=2),replace(self.ko,right_id=2))[-1]["event"],"result_candidate")
    def test_raw_samples_do_not_extend_window(self):
        self.play()
        self.now+=11
        self.feed(*[self.ko]*20)
        self.now+=2
        self.assertEqual(self.play()[-1]["event"],"result_candidate")
