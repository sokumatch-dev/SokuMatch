"""Headless bridge tests: no real game, network or production."""
import unittest
from unittest.mock import Mock
from sokurank.integration_bridge import Bridge
from sokurank.matchmaking import MatchError

class Tests(unittest.TestCase):
    def setup_bridge(self):
        b=Mock(spec=Bridge)
        b.process=None;b.state="connected";b.mid="match";b.lan=True;b.internet=True
        b.leave_search_pending=False;b.tunnel=Mock();b.token="token";b.auto_search=True
        b.ticket=Mock(request_id="ticket");b.ack=True;b.lobby=Mock();b.ranked_test_environment=True
        b.tunnel.stop.is_set.return_value=False;b.ranked_route_retry_at=0
        b.lobby.details.return_value={"state":"playing","ranked_choice_pending":True,"series_index":1}
        b.rematch_eligible.return_value=False;b.native_root_returned.return_value=False
        b.read_evidence.return_value=None
        return b
    def test_wait_does_not_close_transport(self):
        b=self.setup_bridge();Bridge.tick(b)
        self.assertFalse(b.auto_search);self.assertEqual(b.message,"ranked_choice_wait")
        b.close_tunnel.assert_not_called();b.lobby.series_choice.assert_not_called()
    def test_wait_reconciles_local_fallback_without_closing(self):
        b=self.setup_bridge();b.tunnel.fell_back=True;b.tunnel.route="relay"
        old=dict(b.lobby.details.return_value,route="direct")
        new=dict(old,route="relay")
        b.lobby.details.side_effect=[old,new]
        Bridge.tick(b)
        b.lobby.route_fallback.assert_called_once_with("token","match")
        b.close_tunnel.assert_not_called();b.lobby.series_choice.assert_not_called()
        self.assertEqual(b.details["route"],"relay")
    def test_return_wait_reconciles_peer_fallback(self):
        b=self.setup_bridge();b.tunnel.route="direct"
        b.lobby.details.return_value.update(ranked_choice_pending=False,ranked_return_pending=True,route="relay")
        Bridge.tick(b);b.tunnel.fallback.assert_called_once()
        b.close_tunnel.assert_not_called()
    def test_wait_route_rejected_rechecks_without_close(self):
        b=self.setup_bridge();b.tunnel.fell_back=True;b.tunnel.route="relay"
        b.lobby.details.return_value.update(route="direct")
        b.lobby.route_fallback.side_effect=MatchError("race")
        Bridge.tick(b);Bridge.tick(b)
        b.lobby.route_fallback.assert_called_once()
        b.close_tunnel.assert_not_called()
    def test_native_early_start_ends_without_rating(self):
        b=self.setup_bridge();b.read_evidence.return_value={"game_id":"early"}
        Bridge.tick(b);b.lobby.series_choice.assert_called_once_with("token","match","ticket",1,"end")
        b.lobby.candidate.assert_not_called();b.close_tunnel.assert_not_called()
    def test_native_departure(self):
        b=self.setup_bridge();b.native_root_returned.return_value=True
        Bridge.tick(b);b.lobby.series_depart.assert_called_once_with("token","match","ticket",1)
        b.close_tunnel.assert_not_called()
    def test_choice_bound_to_index_and_match(self):
        b=self.setup_bridge()
        with self.assertRaises(MatchError):Bridge.ranked_choice_command(b,"ranked_choice_continue_2","match")
        with self.assertRaises(MatchError):Bridge.ranked_choice_command(b,"ranked_choice_continue_1","different")
        b.lobby.series_choice.assert_not_called()
        Bridge.ranked_choice_command(b,"ranked_choice_continue_1","match")
        b.lobby.series_choice.assert_called_once_with("token","match","ticket",1,"continue")
    def test_early_start_cannot_be_approved(self):
        b=self.setup_bridge();b.read_evidence.return_value={"game_id":"early"}
        Bridge.ranked_choice_command(b,"ranked_choice_continue_1","match")
        b.lobby.series_choice.assert_called_once_with("token","match","ticket",1,"end")
    def test_ready_can_withdraw_but_not_vote_continue(self):
        b=self.setup_bridge();b.lobby.details.return_value.update(ranked_choice_pending=False,ranked_choice_ready=True)
        with self.assertRaises(MatchError):Bridge.ranked_choice_command(b,"ranked_choice_continue_1","match")
        b.lobby.series_choice.assert_not_called()
        Bridge.ranked_choice_command(b,"ranked_choice_end_1","match")
        b.lobby.series_choice.assert_called_once_with("token","match","ticket",1,"end")
    def test_ready_withdraw_blocked_when_local_game_started(self):
        b=self.setup_bridge();b.lobby.details.return_value.update(ranked_choice_pending=False,ranked_choice_ready=True)
        b.read_evidence.return_value={"game_id":"started"}
        with self.assertRaises(MatchError):Bridge.ranked_choice_command(b,"ranked_choice_end_1","match")
        b.lobby.series_choice.assert_not_called()
    def test_ready_native_departure(self):
        b=self.setup_bridge();b.lobby.details.return_value.update(ranked_choice_pending=False,ranked_choice_ready=True)
        b.native_root_returned.return_value=True
        Bridge.tick(b);b.lobby.series_depart.assert_called_once_with("token","match","ticket",1)
        b.close_tunnel.assert_not_called()
    def test_return_ack_not_repeated(self):
        b=self.setup_bridge();b.lobby.details.return_value.update(ranked_choice_pending=False,ranked_return_pending=True,ranked_return_own=True)
        b.native_root_returned.return_value=True
        Bridge.tick(b);b.lobby.series_depart.assert_not_called();b.close_tunnel.assert_not_called()
    def test_non_trial_blocked(self):
        b=self.setup_bridge();b.ranked_test_environment=False
        with self.assertRaises(MatchError):Bridge.ranked_choice_command(b,"ranked_choice_continue_1","match")
        b.lobby.series_choice.assert_not_called()

if __name__=="__main__":unittest.main()
