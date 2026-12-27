import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from sokurank import privacy_policy as p

class ConsentTest(unittest.TestCase):
    def test_legacy_decline_and_accept(self):
        with tempfile.TemporaryDirectory() as d:
            marker=Path(d)/'privacy-consent.txt';marker.write_text("2026-12-27-v1")
            with patch.object(p,"show",return_value=False):
                self.assertFalse(p.accept(None,marker))
            self.assertEqual(marker.read_text(),"2026-12-27-v1")
            with patch.object(p,"show",return_value=True):
                self.assertTrue(p.accept(None,marker))
            self.assertEqual(marker.read_text(),p.consent_record())
            with patch.object(p,"show") as dialog:
                self.assertTrue(p.accept(None,marker));dialog.assert_not_called()
            for field,value in (("TERMS_VERSION","next"),("POLICY_VERSION","next"),
                                ("TERMS","changed"),("POLICY","changed")):
                with patch.object(p,field,value),patch.object(p,"show",return_value=False) as dialog:
                    self.assertFalse(p.accept(None,marker));dialog.assert_called_once()
            marker.write_bytes(b"\xff")
            with patch.object(p,"show",return_value=False):self.assertFalse(p.accept(None,marker))
    def test_docs_exact(self):
        root=Path(__file__).resolve().parents[1]/"docs"
        self.assertEqual((root/"TERMS_OF_USE.txt").read_text(encoding="utf-8-sig"),p.TERMS)
        self.assertEqual((root/"PRIVACY_POLICY.txt").read_text(encoding="utf-8-sig"),p.POLICY)
        self.assertEqual(p.OFFICIAL_INFO_URL,"https://sokumatch-official.vercel.app")

if __name__=="__main__":unittest.main()
