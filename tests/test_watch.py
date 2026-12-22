import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import Drive, make_vault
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
        self.assertEqual(watch.signature(Path(self.tmp.name) / "fehlt", self.ex), watch.GONE)

    def test_no_signature_of_half_a_folder(self):
        """Fällt das Laufwerk beim Nachsehen weg, sieht es nicht aus, als hätte jemand Dateien gelöscht."""
        drive = Drive(self, self.root)
        drive.drop(after=4)
        self.assertEqual(self.sig(), watch.GONE)


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.vid = config.add_vault(self.home, make_vault(base / "T", {"a.md": "# A"})).id
        self.sig, self.known = "s0", None   # Fingerabdruck jetzt und beim letzten gelungenen Einlesen
        self.works, self.now, self.calls = True, 0.0, []
        self.w = watch.Watcher(self.home, self.vid, self.read, lambda vid: self.known, sig=lambda *_: self.sig, now=lambda: self.now)

    def read(self, vid):
        self.calls.append(self.now)
        self.known = self.sig if self.works else None

    def test_reads_at_the_first_look_and_then_after_changes(self):
        self.assertTrue(self.w.tick())
        self.assertFalse(self.w.tick())
        self.sig = "s1"
        self.assertFalse(self.w.tick())  # geändert: erst Ruhe abwarten
        self.sig = "s2"
        self.assertFalse(self.w.tick())  # noch in Bewegung
        self.assertTrue(self.w.tick())   # eine Runde ruhig: einlesen
        self.assertFalse(self.w.tick())  # nichts Neues
        self.assertEqual(len(self.calls), 2)

    def test_change_back_needs_nothing(self):
        self.w.tick()
        self.sig = "s1"
        self.w.tick()
        self.sig = "s0"
        self.assertEqual([self.w.tick(), self.w.tick()], [False, False])
        self.assertEqual(len(self.calls), 1)

    def test_what_someone_else_has_read_needs_no_second_time(self):
        self.known = "s0"
        self.assertEqual([self.w.tick(), self.w.tick()], [False, False])
        self.sig = self.known = "s1"   # nach einem Lauf von Claude liest die App sofort selbst ein
        self.assertEqual([self.w.tick(), self.w.tick()], [False, False])
        self.known = None              # das ging schief
        self.assertTrue(self.w.tick())
        self.assertEqual(len(self.calls), 1)

    def test_failed_reading_is_repeated_less_and_less_often(self):
        """Eine wacklige Verbindung oder ein Fehler im Programm: nicht aufgeben, aber auch nicht dauernd von vorn lesen."""
        self.works = False
        while self.now < 3600:
            self.assertFalse(self.w.tick())
            self.now += 4
        gaps = [b - a for a, b in zip(self.calls, self.calls[1:])]
        self.assertEqual(gaps[:4], [8, 16, 32, 64])
        self.assertLessEqual(max(gaps), watch.RETRY_MAX + 4)
        self.assertLess(len(self.calls), 15)
        self.works, self.sig = True, "s1"   # Jetzt hat sich etwas geändert: nicht länger warten
        self.assertEqual([self.w.tick(), self.w.tick()], [False, True])

    def test_a_drive_that_comes_back_is_read_only_if_something_is_missing(self):
        self.w.tick()
        for self.sig in (watch.GONE, watch.GONE, "s0", "s0"):
            self.assertFalse(self.w.tick())
        self.assertEqual(len(self.calls), 1)
        self.sig, self.works = "s1", False   # fällt beim nächsten Einlesen weg
        self.assertEqual([self.w.tick(), self.w.tick()], [False, False])
        self.assertEqual(len(self.calls), 2)
        self.sig, self.works = watch.GONE, True
        for _ in range(5):
            self.w.tick()
        self.assertEqual(len(self.calls), 2)
        self.sig = "s0"
        self.assertEqual([self.w.tick(), self.w.tick()], [False, True])

    def test_switched_off_reads_only_until_it_worked_once(self):
        config.update_vault(self.home, self.vid, {"watch": False})
        self.works = False
        self.assertFalse(self.w.tick())
        self.works, self.now = True, 8
        self.assertTrue(self.w.tick())
        self.sig = "s1"
        self.assertEqual([self.w.tick(), self.w.tick()], [False, False])
        self.assertEqual(len(self.calls), 2)

    def test_removed_folder(self):
        config.remove_vault(self.home, self.vid)
        with self.assertRaises(KeyError):
            self.w.tick()

    def test_damaged_list_of_folders(self):
        (self.home / "vaults.json").write_text("{", encoding="utf-8")
        self.assertFalse(self.w.tick())


class FollowTests(unittest.TestCase):
    def test_a_hanging_drive_does_not_hold_up_the_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, stop, go, done = Path(tmp) / "home", threading.Event(), threading.Event(), threading.Event()
            for name in ("Netz", "Platte"):
                config.add_vault(home, make_vault(Path(tmp) / name, {"a.md": "# A"}))
            read = []

            def sig(root, exclude, extra):
                if root.name == "Netz":
                    go.wait(10)
                return "s0"

            def reindex(vid):
                read.append(vid)
                done.set()
            with mock.patch.object(watch, "signature", sig):
                t = threading.Thread(target=watch.follow, args=(home, reindex, lambda vid: "s0" if vid in read else None, stop))
                t.start()
                self.assertTrue(done.wait(10))
                self.assertEqual(read, ["platte"])
                stop.set()
                go.set()
                t.join(10)
            self.assertFalse(t.is_alive())


class PauseTests(unittest.TestCase):
    """Auf einer langsamen Verbindung (NAS) wird seltener nachgesehen."""

    def test_pause_grows_with_the_time_a_look_takes(self):
        self.assertEqual(watch.pause(0.05), watch.INTERVAL)
        self.assertEqual(watch.pause(2.0), 20.0)
        self.assertEqual(watch.pause(60.0), watch.PAUSE_MAX)


if __name__ == "__main__":
    unittest.main()
