import unittest,tempfile
from pathlib import Path
from unittest.mock import Mock, patch
from sokurank.integration_bridge import Bridge
from sokurank.matchmaking import MatchError

class Navigation447(unittest.TestCase):
    def bridge(self,state="waiting",used=False):
        b=Bridge.__new__(Bridge)
        b.state=state;b.used=used;b.sent=used;b.auto_search=False
        b.internet=True;b.config={"invite_reference":"test.json","force_relay":False}
        b.mid=None;b.details=None;b.token="test";b.mode="ranked";b.friend_code=None
        b.lobby=Mock();b.lobby.cancel_queue.return_value={"state":"idle"}
        b.close_echo=Mock();b.close_tunnel=Mock();b.write_status=Mock()
        b.leave_search_pending=False
        return b

    def test_next_route_after_result_does_not_rearm_or_close(self):
        b=self.bridge("complete",True);b.mid="prior";b.details={"rematch":"available"}
        with patch("sokurank.internet_room.set_route_preference") as save:
            b.command("route_relay","-")
            save.assert_called_once_with("test.json",False)
        self.assertTrue(b.config["force_relay"])
        self.assertEqual(b.mid,"prior");b.close_tunnel.assert_not_called()
        b.auto_search=True;self.assertFalse(b.route_editable())
        b.auto_search=False;b.state="connected";self.assertFalse(b.route_editable())

    def test_leave_queue_and_racing_pair(self):
        for paired in (False,True):
            b=self.bridge();b.auto_search=True
            if paired:b.lobby.cancel_queue.return_value={"state":"offered","id":"exact"}
            b.command("leave_search","-")
            b.lobby.cancel_queue.assert_called_once_with("test")
            if paired:b.lobby.abort.assert_called_once_with("test","exact")
            else:b.lobby.abort.assert_not_called()
            self.assertEqual((b.state,b.mode,b.mid),("cancelled","none",None))
            self.assertFalse(b.auto_search)

    def test_cancel_marker_survives_retry(self):
        from sokurank.lan_lobby import CoordinatorUnavailable
        with tempfile.TemporaryDirectory() as d:
            b=self.bridge();b.folder=Path(d)
            marker=b.folder/"leave-search-request.txt"
            marker.write_bytes(b"leave_search\n-\n")
            b.lobby.cancel_queue.side_effect=[CoordinatorUnavailable("cancel_queue"),{"state":"idle"}]
            with self.assertRaises(CoordinatorUnavailable) as err:b.consume_leave_search()
            self.assertTrue(err.exception.retry_safe)
            self.assertTrue(marker.exists())
            b.consume_leave_search()
            self.assertFalse(marker.exists())
            self.assertEqual(b.state,"cancelled")

    def test_discovery_report_allowlist(self):
        from sokurank.windows_trial import _menu_discovery
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/"menu-discovery.txt").write_text("schema=1\nreason=ready\nsource=callback\nprocess_calls=4\nsecret=not_shared\n")
            (p/"overlay-discovery.txt").write_text("schema=1\nstate=private_path\nattempts=3\n")
            data=_menu_discovery(p)
            self.assertEqual(data["menu-discovery"],{"reason":"ready","source":"callback","process_calls":4})
            self.assertEqual(data["overlay-discovery"],{"attempts":3})

    def test_mod_menu_gate_allowlist(self):
        from sokurank.windows_trial import _menu_discovery
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            marker=p/"menu-acquisition-status.txt"
            marker.write_text("source=stock_selected_keymap\ngate=render_callback\nroute=present\npresent_calls=3\npresent_fallback_calls=2\nend_scene_calls=0\nunavailable_end_slot=23\nf8_edges=2\nsecret=C:/Users/Test\n")
            report=_menu_discovery(p)["menu-acquisition-status"]
            self.assertEqual(report,{"source":"stock_selected_keymap","gate":"render_callback","route":"present","present_calls":3,"present_fallback_calls":2,"end_scene_calls":0,"unavailable_end_slot":23,"f8_edges":2})
            marker.write_text("source=stock_selected_keymap\ngate=private_path\nf9_edges=-1\n")
            self.assertEqual(_menu_discovery(p)["menu-acquisition-status"],{"source":"stock_selected_keymap"})

    def test_leave_active_never_aborts(self):
        b=self.bridge("connected",True);b.mid="active";b.auto_search=True
        b.command("leave_search","-")
        b.lobby.abort.assert_not_called();b.close_tunnel.assert_not_called()
        self.assertEqual(b.mid,"active");self.assertFalse(b.auto_search)

    def test_leave_rearm_disables_next_search(self):
        b=self.bridge("rearming",True);b.next_action="search"
        b.command("leave_search","-")
        self.assertEqual(b.next_action,"idle");b.close_tunnel.assert_not_called()

    def test_claim_race_never_force_stops(self):
        b=self.bridge("ready");b.mid="exact"
        b.lobby.abort.side_effect=MatchError("claimed")
        b.lobby.details.return_value={"state":"ready"}
        b.command("leave_search","-")
        b.lobby.stop.assert_not_called()
        self.assertEqual(b.state,"ready")

if __name__=="__main__":unittest.main()
