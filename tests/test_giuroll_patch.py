"""Exercise the exact-blob gate with Windows checkout line endings."""
import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from sokurank import giuroll_live, standalone

SOURCE = Path(__file__).resolve().parents[1] / "vendor/giuroll/SokuMatch-giuroll-patch.py"
SPEC = importlib.util.spec_from_file_location("giuroll_patch", SOURCE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def blob_id(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


class GiurollPatchTests(unittest.TestCase):
    BASE = b"fn init() {\n            *lock = true;\n            true\n}\n"

    def test_windows_checkout_matches_canonical_source(self):
        with patch.object(MOD, "BLOB", blob_id(self.BASE)):
            canonical = MOD.patch(self.BASE)
            self.assertEqual(canonical, MOD.patch(self.BASE.replace(b"\n", b"\r\n")))
            self.assertIn(b"SR_SETTINGS_READY.store(true,", canonical)
            self.assertIn(b"sokurank_apply_settings_v1", canonical)

    def test_modified_checkout_still_rejected(self):
        with patch.object(MOD, "BLOB", blob_id(self.BASE)):
            changed = self.BASE.replace(b"true", b"false").replace(b"\n", b"\r\n")
            with self.assertRaisesRegex(ValueError, "Unrecognized upstream"):
                MOD.patch(changed)

    def test_patched_source_cannot_be_patched_twice(self):
        with patch.object(MOD, "BLOB", blob_id(self.BASE)):
            with self.assertRaisesRegex(ValueError, "Unrecognized upstream"):
                MOD.patch(MOD.patch(self.BASE))

    def test_matching_hash_still_requires_single_patch_target(self):
        with patch.object(MOD, "BLOB", blob_id(b"unexpected\n")):
            with self.assertRaisesRegex(ValueError, "Unexpected init"):
                MOD.patch(b"unexpected\n")


class GiurollSelectionTests(unittest.TestCase):
    def test_live_default_stock_explicit_and_tampered_live_rejected(self):
        # A synthetic DLL fixture is only hashed, never loaded or executed.
        with tempfile.TemporaryDirectory() as temp:
            vendor = Path(temp)
            stock = standalone.VENDOR / "giuroll.dll"
            (vendor / "giuroll.dll").write_bytes(stock.read_bytes())
            live = vendor / "giuroll-live.dll"
            live.write_bytes(b"synthetic built Giuroll fixture")
            pin = standalone.digest(live)
            with patch.object(giuroll_live, "LIVE_SHA256", pin):
                self.assertEqual(giuroll_live.select(vendor), (live, pin))
                self.assertEqual(giuroll_live.select(vendor, True),
                                 (vendor / "giuroll.dll", standalone.GIUROLL_SHA256))
                live.write_bytes(b"tampered fixture")
                with self.assertRaisesRegex(ValueError, "Giuroll mismatch"):
                    giuroll_live.select(vendor)
            with patch.object(giuroll_live, "LIVE_SHA256", None):
                self.assertEqual(giuroll_live.select(vendor),
                                 (vendor / "giuroll.dll", standalone.GIUROLL_SHA256))


if __name__ == "__main__":
    unittest.main()
