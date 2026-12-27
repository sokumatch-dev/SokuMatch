import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from sokurank import privacy_policy as p
class PrivacyTest(unittest.TestCase):
    def test_consent_decline_and_remember(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/"privacy-consent.txt"
            with patch.object(p,"show",return_value=False):self.assertFalse(p.accept(None,file))
            self.assertFalse(file.exists())
            with patch.object(p,"show",return_value=True) as show:
                self.assertTrue(p.accept(None,file));show.assert_called_once()
            with patch.object(p,"show") as show:
                self.assertTrue(p.accept(None,file));show.assert_not_called()
            file.write_text("old")
            with patch.object(p,"show",return_value=False):self.assertFalse(p.accept(None,file))
