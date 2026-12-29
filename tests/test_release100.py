import unittest
from sokurank import __version__,display_version
from sokurank.updater import version
from sokurank import public_release
class Release100(unittest.TestCase):
    def test_display_and_wire_version(self):
        self.assertEqual(__version__,"1.0.10")
        self.assertEqual(display_version(),"1.0.10")
        self.assertEqual(display_version("1.0.1"),"1.0.1")
        self.assertGreater(version(__version__),version("0.44.10"))
        self.assertEqual(public_release.announcement({"release":{"version":"1.0.0"},"notice":""},"0.44.10").strip(),"更新 v1.0：再起動で自動更新。")
if __name__=="__main__":unittest.main()
