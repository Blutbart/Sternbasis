"""Einlesen steuern: nie zweimal zugleich, Fortschritt, Zähler für die Oberfläche, PDF-Text im Hintergrund,
Erreichbarkeit ohne Hängen."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import Drive, make_vault, pdf_helper
from thebrain import config, einlesen, indexer, pdftext, watch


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

        def slow(home, vid, progress, write):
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

        def slow(home, vid, progress, write):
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
        self.assertIsNone(einlesen.known(self.home, "ablage"))

    def test_reads_in_only_what_is_there(self):
        self.assertTrue(einlesen.read_in(self.home, "ablage"))
        self.root.rename(self.root.with_name("weg"))
        self.assertFalse(einlesen.read_in(self.home, "ablage"))
        self.assertFalse(einlesen.read_in(self.home, "gibtsnicht"))


class DriveTests(Base):
    """Eine wacklige Verbindung zur NAS."""

    def watcher(self):
        return watch.Watcher(self.home, "ablage", lambda vid: einlesen.read_in(self.home, vid),
                             lambda vid: einlesen.known(self.home, vid))

    def test_the_watcher_knows_what_has_been_read(self):
        w = self.watcher()
        self.assertTrue(w.tick())
        self.assertFalse(w.tick())
        (self.root / "neu.md").write_text("# Neu\n", encoding="utf-8")
        self.assertEqual([w.tick(), w.tick()], [False, True])
        (self.root / "zwei.md").write_text("# Zwei\n", encoding="utf-8")
        einlesen.reindex(self.home, "ablage")
        self.assertEqual([w.tick(), w.tick()], [False, False])
        self.assertEqual(einlesen.report(self.home, "ablage")["notes"], 4)

    def test_dropped_while_reading(self):
        w = self.watcher()
        w.tick()
        gen, drive = einlesen.progress(self.home, "ablage")["gen"], Drive(self, self.root)
        (self.root / "neu.md").write_text("# Neu\n", encoding="utf-8")
        self.assertFalse(w.tick())
        real = indexer.parse_note

        def parse(*args):
            drive.drop()
            return real(*args)
        with mock.patch.object(indexer, "parse_note", parse), self.assertLogs("thebrain", "WARNING") as logged:
            self.assertFalse(w.tick())
        self.assertEqual(len(logged.output), 1)
        self.assertNotIn("Traceback", logged.output[0])
        self.assertEqual(einlesen.progress(self.home, "ablage")["gen"], gen)
        self.assertEqual(einlesen.report(self.home, "ablage")["notes"], 2)
        self.assertFalse(w.tick())
        drive.back()
        self.assertEqual([w.tick(), w.tick()], [False, True])
        self.assertEqual(einlesen.report(self.home, "ablage")["notes"], 3)

    def test_mount_point_without_its_drive_counts_as_gone(self):
        einlesen.reindex(self.home, "ablage")
        path, away = config.get_vault(self.home, "ablage").path, self.root.with_name("weg")
        self.root.rename(away)
        self.root.mkdir()
        with self.assertLogs("thebrain", "WARNING"):
            self.assertFalse(einlesen.read_in(self.home, "ablage"))
        self.assertFalse(einlesen.reachable(path))
        self.root.rmdir()
        away.rename(self.root)
        self.assertTrue(einlesen.reachable(path))
        self.assertTrue(einlesen.read_in(self.home, "ablage"))
        self.assertTrue(einlesen.reachable(path))

    def test_a_second_wish_while_reading_is_not_added_by_the_watcher(self):
        count, real, entered, go = [], einlesen.run_index, threading.Event(), threading.Event()

        def slow(*args, **kw):
            count.append(1)
            entered.set()
            go.wait(10)
            return real(*args, **kw)
        with mock.patch.object(einlesen, "run_index", slow):
            t = threading.Thread(target=einlesen.reindex, args=(self.home, "ablage"))
            t.start()
            self.assertTrue(entered.wait(10))
            self.assertFalse(einlesen.read_in(self.home, "ablage"))
            go.set()
            t.join(10)
        self.assertEqual(len(count), 1)


class PdfTests(Base):
    def read(self, **changes):
        config.update_vault(self.home, "ablage", changes)
        calls = []
        with mock.patch.object(einlesen, "PDF_RUNNER", pdf_helper("Bauplan der Garage", calls=calls)):
            einlesen.reindex(self.home, "ablage")
            einlesen.wait_for_pdfs(10)
        return calls

    def test_text_is_read_in_the_background(self):
        self.assertTrue(self.read())
        self.assertEqual([h["path"] for h in pdftext.search(self.home, "ablage", "garage")], ["plan.pdf"])

    def test_dropped_drive_is_read_again_later(self):
        drive = Drive(self, self.root)

        def runner(path, mode="pdf"):
            drive.drop()
            raise pdftext.PdfError("PDF nicht lesbar")
        with mock.patch.object(einlesen, "PDF_RUNNER", runner), self.assertLogs("thebrain", "WARNING"):
            einlesen.reindex(self.home, "ablage")
            einlesen.wait_for_pdfs(10)
        self.assertIsNone(einlesen.known(self.home, "ablage"))
        drive.back()
        self.assertTrue(self.read())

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

    def test_the_same_answer_counts_for_all_who_ask_meanwhile(self):
        """Eine Seite mit Bildern fragt vielfach zugleich. Nur der Erste fragt nach, die anderen warten mit."""
        asked, go, got = threading.Event(), threading.Event(), []

        def slow(path):
            asked.set()
            return go.wait(10)
        r = einlesen.Reachable(timeout=10, is_dir=slow)
        callers = [threading.Thread(target=lambda: got.append(r.check("/Volumes/nas"))) for _ in range(3)]
        callers[0].start()
        self.assertTrue(asked.wait(10))
        for t in callers[1:]:
            t.start()
            t.join(0.1)
        go.set()
        for t in callers:
            t.join(10)
        self.assertEqual(got, [True, True, True])


if __name__ == "__main__":
    unittest.main()
