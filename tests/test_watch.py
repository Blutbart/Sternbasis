import os
import tempfile
import unittest
from pathlib import Path

from tests.helpers import make_vault
from thebrain import config, watch


def bump(p: Path, ns: int):
    """Änderungszeit gezielt setzen (Tests hängen nicht von der Uhr ab)."""
    os.utime(p, ns=(ns, ns))


class SignatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = make_vault(Path(self.tmp.name) / "T", {"a.md": "# A", "sub/b.md": "# B", "bild.png": b"x",
                                                          ".git/x.md": "# X", "INDEX.md": "# Katalog"})
        self.ex = list(config.DEFAULT_EXCLUDE)

    def sig(self):
        return watch.signature(self.root, self.ex, ["INDEX.md"])

    def test_signature_changes_on_edit_add_delete(self):
        s0 = self.sig()
        self.assertEqual(s0, self.sig())
        bump(self.root / "a.md", 1_000_000_000)
        s1 = self.sig()
        self.assertNotEqual(s0, s1)
        (self.root / "neu.md").write_text("# N", encoding="utf-8")
        s2 = self.sig()
        self.assertNotEqual(s1, s2)
        (self.root / "neu.md").unlink()
        self.assertEqual(self.sig(), s1)
        (self.root / "sub" / "b.md").rename(self.root / "sub" / "c.md")
        self.assertNotEqual(self.sig(), s1)

    def test_signature_ignores_excluded(self):
        s0 = self.sig()
        (self.root / ".git" / "y.md").write_text("# Y", encoding="utf-8")
        (self.root / "INDEX.md").write_text("# Katalog neu", encoding="utf-8")
        (self.root / "notiz.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.sig(), s0)

    def test_signature_sees_every_original(self):
        s0 = self.sig()
        make_vault(self.root, {"raw/plan.docx": b"x"})
        s1 = self.sig()
        self.assertNotEqual(s1, s0)
        (self.root / "raw/plan.docx").unlink()
        self.assertEqual(self.sig(), s0)

    def test_signature_missing_folder(self):
        self.assertEqual(watch.signature(Path(self.tmp.name) / "fehlt", self.ex), "fehlt")


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "T", {"a.md": "# A"})
        self.vid = config.add_vault(self.home, self.root).id
        self.calls = []
        self.answer = True
        self.sigs = {"value": "s0"}
        self.w = watch.Watcher(self.home, self.reindex, sig=lambda root, ex, extra: self.sigs["value"])

    def reindex(self, vid):
        self.calls.append(vid)
        return self.answer

    def test_watcher_waits_for_quiet(self):
        self.assertEqual(self.w.tick(), [])  # Ausgangsstand
        self.assertEqual(self.w.tick(), [])
        self.sigs["value"] = "s1"
        self.assertEqual(self.w.tick(), [])  # geändert: erst Ruhe abwarten
        self.sigs["value"] = "s2"
        self.assertEqual(self.w.tick(), [])  # noch in Bewegung
        self.assertEqual(self.w.tick(), [self.vid])  # eine Runde ruhig: einlesen
        self.assertEqual(self.calls, [self.vid])
        self.assertEqual(self.w.tick(), [])  # nichts Neues

    def test_watcher_change_back_needs_nothing(self):
        self.w.tick()
        self.sigs["value"] = "s1"
        self.w.tick()
        self.sigs["value"] = "s0"
        self.assertEqual(self.w.tick(), [])
        self.assertEqual(self.w.tick(), [])
        self.assertEqual(self.calls, [])

    def test_watcher_retries_when_busy(self):
        self.w.tick()
        self.sigs["value"] = "s1"
        self.w.tick()
        self.answer = False  # Einlesen läuft gerade (übersprungen)
        self.assertEqual(self.w.tick(), [])
        self.answer = True
        self.assertEqual(self.w.tick(), [self.vid])
        self.assertEqual(len(self.calls), 2)

    def test_watcher_skips_disabled(self):
        config.update_vault(self.home, self.vid, {"watch": False})
        self.w.tick()
        self.sigs["value"] = "s1"
        self.w.tick()
        self.w.tick()
        self.assertEqual(self.calls, [])

    def test_watcher_with_real_files(self):
        w = watch.Watcher(self.home, self.reindex)
        w.tick()
        (self.root / "b.md").write_text("# B", encoding="utf-8")
        self.assertEqual(w.tick(), [])
        self.assertEqual(w.tick(), [self.vid])


class PauseTests(unittest.TestCase):
    """Auf einer langsamen Verbindung (NAS) wird seltener nachgesehen."""

    def test_pause_grows_with_the_time_a_look_takes(self):
        self.assertEqual(watch.pause(0.05), watch.INTERVAL)
        self.assertEqual(watch.pause(2.0), 20.0)
        self.assertEqual(watch.pause(60.0), watch.PAUSE_MAX)


if __name__ == "__main__":
    unittest.main()
