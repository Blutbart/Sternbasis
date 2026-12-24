import tempfile
import unittest
from pathlib import Path

from thebrain import update

REL = {"tag_name": "v0.6.0", "html_url": "https://github.com/Blutbart/Sternbasis/releases/tag/v0.6.0"}


class Fetch:
    def __init__(self, data=REL, error=None):
        self.data, self.error, self.calls = data, error, 0

    def __call__(self, url):
        self.calls += 1
        if self.error:
            raise self.error
        return self.data


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def test_version_compare(self):
        self.assertEqual(update.parse_version("v0.10.0"), (0, 10, 0))
        self.assertGreater(update.parse_version("v0.10.0"), update.parse_version("v0.9.0"))
        self.assertGreater(update.parse_version("1.0"), update.parse_version("0.99.9"))
        for bad in ("", "abc", "v1.x", None, "1.2.3.4.5.6", "v1.2-beta"):
            self.assertIsNone(update.parse_version(bad), bad)

    def test_check_once_per_day_with_fixed_clock(self):
        f = Fetch()
        r = update.check(self.home, "0.5.0", f, lambda: 1000.0)
        self.assertEqual((r["available"], r["version"]), (True, "0.6.0"))
        self.assertEqual(r["url"], REL["html_url"])
        update.check(self.home, "0.5.0", f, lambda: 1000.0 + 86399)
        self.assertEqual(f.calls, 1)
        update.check(self.home, "0.5.0", f, lambda: 1000.0 + 86400)
        self.assertEqual(f.calls, 2)
        # Uhr zurückgestellt: neu fragen statt nie wieder
        update.check(self.home, "0.5.0", f, lambda: 10.0)
        self.assertEqual(f.calls, 3)
        r = update.check(self.home, "0.6.0", f, lambda: 10.0)
        self.assertFalse(r["available"])

    def test_check_disabled(self):
        f = Fetch()
        update.settings(self.home, {"enabled": False})
        r = update.check(self.home, "0.5.0", f, lambda: 1000.0)
        self.assertFalse(r["available"])
        self.assertFalse(r["enabled"])
        self.assertEqual(f.calls, 0)

    def test_check_skipped_version(self):
        f = Fetch()
        update.check(self.home, "0.5.0", f, lambda: 1000.0)
        update.settings(self.home, {"skip": "0.6.0"})
        r = update.check(self.home, "0.5.0", f, lambda: 1001.0)
        self.assertFalse(r["available"])
        self.assertEqual(r["skipped"], "0.6.0")
        # eine noch neuere Version wird wieder gemeldet
        f.data = {"tag_name": "v0.7.0", "html_url": "https://github.com/Blutbart/Sternbasis/releases/tag/v0.7.0"}
        r = update.check(self.home, "0.5.0", f, lambda: 1000.0 + 90000)
        self.assertEqual((r["available"], r["version"]), (True, "0.7.0"))

    def test_check_network_error_silent(self):
        f = Fetch(error=OSError("kein Netz"))
        r = update.check(self.home, "0.5.0", f, lambda: 1000.0)
        self.assertFalse(r["available"])
        f2 = Fetch(data={"unsinn": 1})
        r = update.check(self.home, "0.5.0", f2, lambda: 1000.0 + 90000)
        self.assertFalse(r["available"])
        (self.home / "update.json").write_text("{kaputt")
        r = update.check(self.home, "0.5.0", Fetch(), lambda: 5.0)
        self.assertTrue(r["available"])

    def test_url_must_be_github(self):
        f = Fetch(data={"tag_name": "v0.6.0", "html_url": "https://boese.example/x"})
        r = update.check(self.home, "0.5.0", f, lambda: 1000.0)
        self.assertTrue(r["available"])
        self.assertEqual(r["url"], update.RELEASES_PAGE)
        self.assertTrue(update.RELEASES_PAGE.startswith("https://github.com/Blutbart/Sternbasis/releases"))
        self.assertTrue(update.API_URL.startswith("https://api.github.com/repos/Blutbart/Sternbasis/"))
