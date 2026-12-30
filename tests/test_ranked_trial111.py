import unittest
from sokurank import __version__
from sokurank.integration_bridge import require_ranked_environment
from sokurank.matchmaking import MatchError
from sokurank.lan_lobby import ClientVersionMismatch

class TrialEnvironment(unittest.TestCase):
    def test_matching(self):
        self.assertFalse(require_ranked_environment({},False))
        self.assertTrue(require_ranked_environment({"ranked_test_environment":True,"required_client_version":__version__},True))
    def test_mismatch(self):
        for profile,required in (({},True),({"ranked_test_environment":True},False)):
            with self.assertRaises(MatchError):require_ranked_environment(profile,required)
    def test_version(self):
        with self.assertRaises(ClientVersionMismatch):
            require_ranked_environment({"ranked_test_environment":True,"required_client_version":"0.0.0"},True)
