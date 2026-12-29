import unittest
from unittest.mock import Mock
from sokurank.queue_activity import QueueActivity, OfferNotifier
from sokurank.integration_bridge import Bridge

class QueueTests(unittest.TestCase):
    def test_fresh_zero_and_expiry(self):
        now=[100.]
        a=QueueActivity(lambda:now[0])
        self.assertEqual(a.fields(True),{"queue_ranked":"-","queue_free":"-"})
        a.observe({"queue_activity":{"ranked":0,"free":3}})
        self.assertEqual(a.fields(True),{"queue_ranked":0,"queue_free":3})
        self.assertEqual(a.fields(False),{"queue_ranked":"-","queue_free":"-"})
        now[0]+=8.1
        self.assertEqual(a.fields(True),{"queue_ranked":"-","queue_free":"-"})
    def test_old_server_and_bad_payload(self):
        a=QueueActivity()
        for value in ({},None,{"ranked":True,"free":0},{"ranked":-1,"free":0},{"ranked":10**10,"free":0},{"ranked":"1","free":0},{"ranked":1,"free":0,"name":"x"}):
            a.observe({"queue_activity":{"ranked":1,"free":2}})
            a.observe({"queue_activity":value})
            self.assertEqual(a.fields(True)["queue_ranked"],"-")
        a.observe({})
        self.assertEqual(a.fields(True)["queue_free"],"-")
    def test_offer_once_per_match_and_no_invalid_offer(self):
        sound=Mock(); n=OfferNotifier(sound); p=Mock()
        mid="a"*32
        self.assertFalse(n.offer(mid,{"state":"cancelled"},p))
        self.assertFalse(n.offer("invalid",{"state":"offered"},p))
        self.assertTrue(n.offer(mid,{"state":"offered"},p))
        self.assertFalse(n.offer(mid,{"state":"offered"},p))
        self.assertTrue(n.offer("b"*32,{"state":"offered"},p))
        self.assertEqual(sound.call_count,2)
    def test_optional_notification_failure(self):
        n=OfferNotifier(Mock(side_effect=RuntimeError("no sound")))
        self.assertTrue(n.offer("a"*32,{"state":"offered"},None))
        self.assertFalse(n.offer("a"*32,{"state":"offered"},None))
    def test_idle_reads_existing_profile_only(self):
        b=Bridge.__new__(Bridge)
        b.process=None;b.lan=True;b.internet=True;b.state="idle";b.mid=None
        b.consume_leave_search=Mock();b.rematch_eligible=Mock(return_value=False)
        b.last_idle_ping=-100;b.lobby=Mock();b.token="token";b.queue_activity=QueueActivity()
        b.lobby.profile.return_value={"queue_activity":{"ranked":2,"free":4}}
        b.write_status=Mock()
        b.tick();b.tick()
        b.lobby.profile.assert_called_once_with("token")
        self.assertEqual(b.queue_activity.fields(True)["queue_free"],4)
    def test_waiting_poll_and_confirmed_offer(self):
        b=Bridge.__new__(Bridge)
        b.process=None;b.lan=True;b.internet=True;b.state="waiting";b.mid=None
        b.consume_leave_search=Mock();b.rematch_eligible=Mock(return_value=False)
        b.lobby=Mock();b.token="token";b.queue_activity=QueueActivity();b.offer_notifier=OfferNotifier(Mock())
        b.write_status=Mock();b.start_echo=Mock(side_effect=RuntimeError("stop after offer"))
        b.lobby.poll.return_value={"state":"waiting","wait_seconds":1,"queue_activity":{"ranked":1,"free":0}}
        b.tick()
        self.assertEqual(b.queue_activity.fields(True)["queue_ranked"],1)
        mid="c"*32
        b.lobby.poll.return_value={"state":"offered","id":mid,"queue_activity":{"ranked":0,"free":0}}
        b.lobby.details.return_value={"state":"offered"}
        with self.assertRaisesRegex(RuntimeError,"stop after offer"):b.tick()
        b.offer_notifier.notify.assert_called_once_with(None)
        b.start_echo.assert_called_once_with({"state":"offered"})
