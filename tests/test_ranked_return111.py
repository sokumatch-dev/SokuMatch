import tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock
from sokurank.integration_bridge import Bridge

class RankedReturn(unittest.TestCase):
    def test_waits_for_native_return_and_does_not_close_tunnel(self):
        with tempfile.TemporaryDirectory() as td:
            b=Mock(spec=Bridge)
            b.process=None;b.state="connected";b.mid="match";b.lan=True;b.internet=True
            b.leave_search_pending=False;b.tunnel=Mock();b.token="token";b.auto_search=True
            b.ticket=Mock(request_id="ticket");b.lobby=Mock()
            b.lobby.details.return_value={"state":"playing","ranked_return_pending":True,"series_index":2}
            b.rematch_eligible.return_value=False
            b.native_root_returned.return_value=False
            Bridge.tick(b)
            self.assertEqual(b.message,"ranked_set_finished_return")
            self.assertFalse(b.auto_search)
            b.lobby.series_depart.assert_not_called()
            b.close_tunnel.assert_not_called()
            b.native_root_returned.return_value=True
            Bridge.tick(b)
            b.lobby.series_depart.assert_called_once_with("token","match","ticket",2)
            b.close_tunnel.assert_not_called()
if __name__=="__main__":unittest.main()
