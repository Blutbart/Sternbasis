"""Einlesen steuern: nie zweimal zugleich, Fortschritt, Zähler für die Oberfläche, PDF-Text im Hintergrund,
Erreichbarkeit ohne Hängen."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import make_vault
from thebrain import config, einlesen, pdftext


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Ablage", {"a.md": "# A\n", "b.md": "[[a]]\n", "plan.pdf": b"%PDF-1"})
        config.add_vault(self.home, self.root, "Ablage")


class ReindexTests(Base):
    def test_counts_every_run(self):
        self.assertEqual(einlesen.progress(self.home, "ablage"), {"running": False, "done": 0, "total": 0, "gen": ""})
        report = einlesen.reindex(self.home, "ablage")
        self.assertEqual((report["notes"], report["edges"]), (2, 1))
        first = einlesen.progress(self.home, "ablage")
        self.assertEqual((first["running"], first["done"], first["total"]), (False, 2, 2))
        einlesen.reindex(self.home, "ablage")
        self.assertNotEqual(first["gen"], einlesen.progress(self.home, "ablage")["gen"])

    def test_progress_while_running(self):
        seen = []

        def slow(home, vid, progress):
            progress(50, 120)
            seen.append(einlesen.progress(home, vid))
            raise OSError("weg")
        with mock.patch.object(einlesen, "run_index", slow), self.assertRaises(OSError):
            einlesen.reindex(self.home, "ablage")
        self.assertEqual((seen[0]["running"], seen[0]["done"], seen[0]["total"]), (True, 50, 120))
        self.assertEqual(einlesen.progress(self.home, "ablage")["running"], False)

    def test_never_twice_at_once_but_nothing_is_lost(self):
        """Kommt während des Einlesens ein neuer Wunsch, läuft es danach noch einmal, ohne dass jemand wartet."""
        real, entered, go, count = einlesen.run_index, threading.Event(), threading.Event(), []

        def slow(home, vid, progress):
            count.append(vid)
            if len(count) == 1:
                entered.set()
                go.wait(10)
            return real(home, vid, progress=progress)
        with mock.patch.object(einlesen, "run_index", slow):
            t = threading.Thread(target=einlesen.reindex, args=(self.home, "ablage"))
            t.start()
            self.assertTrue(entered.wait(10))
            self.assertIsNone(einlesen.reindex(self.home, "ablage"))
            go.set()
            t.join(10)
        self.assertEqual(len(count), 2)

    def test_later_runs_in_the_background(self):
        t = einlesen.later(self.home, "ablage")
        t.join(10)
        self.assertEqual(einlesen.progress(self.home, "ablage")["done"], 2)

    def test_unknown_vault(self):
        with self.assertRaises(LookupError):
            einlesen.reindex(self.home, "gibtsnicht")

    def test_forget(self):
        einlesen.reindex(self.home, "ablage")
        einlesen.forget(self.home, "ablage")
        self.assertEqual(einlesen.progress(self.home, "ablage")["gen"], "")


class PdfTests(Base):
    def read(self, **changes):
        config.update_vault(self.home, "ablage", changes)
        calls = []

        def runner(path, mode="pdf"):
            calls.append((Path(path).name, mode))
            return ["Bauplan der Garage"]
        with mock.patch.object(einlesen, "PDF_RUNNER", runner):
            einlesen.reindex(self.home, "ablage")
            einlesen.wait_for_pdfs(10)
        return calls

    def test_text_is_read_in_the_background(self):
        self.assertTrue(self.read())
        self.assertEqual([h["path"] for h in pdftext.search(self.home, "ablage", "garage")], ["plan.pdf"])

    def test_can_be_switched_off(self):
        self.assertEqual(self.read(pdf_search=False, ocr=False), [])


class ReachableTests(unittest.TestCase):
    def test_answer_and_missing_folder(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(einlesen.Reachable().check(d))
            self.assertFalse(einlesen.Reachable().check(d + "/fehlt"))

    def test_a_hanging_drive_does_not_block(self):
        """Ein abgehängtes Netzlaufwerk kann minutenlang nicht antworten. Dann gilt es als weg, und es kommt keine
        zweite Nachfrage dazu."""
        go, asked = threading.Event(), []

        def hang(path):
            asked.append(path)
            go.wait(10)
            return True
        r = einlesen.Reachable(timeout=0.05, is_dir=hang)
        self.assertFalse(r.check("/Volumes/weg"))
        self.assertFalse(r.check("/Volumes/weg"))
        self.assertEqual(asked, ["/Volumes/weg"])
        go.set()
        for _ in range(200):
            if r.check("/Volumes/weg"):
                break
            threading.Event().wait(0.01)
        self.assertTrue(r.check("/Volumes/weg"))


if __name__ == "__main__":
    unittest.main()
