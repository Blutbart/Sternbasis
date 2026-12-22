"""Neues einarbeiten: Auftrag, warten bis Claude frei ist, danach von selbst starten. Feste Uhr, Ersatzprogramm."""
import json
import unittest
from datetime import date

from tests.helpers import make_vault
from tests.test_arbeit import WorkBase, answer
from tests.test_claude_code import FakeEnv
from thebrain import config, einarbeiten, runs, settings, sperren
from thebrain.indexer import run_index


class IntegrateTests(WorkBase):
    def setUp(self):
        super().setUp()
        run_index(self.home, "ablage", today=date(2030, 1, 6))

    def request(self, *steps, paths=None):
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT=json.dumps(list(steps or (answer(),))))
        return einarbeiten.request(self.home, self.clock, self.vault(), "Haus", paths, reindex=self.read_again.append)

    def orders(self):
        return [json.loads(ln)["stdin"] for ln in self.log.read_text(encoding="utf-8").splitlines()]

    def finish(self, run):
        runs.wait(run["id"], 10)
        return runs.status(self.home, run["id"])

    def test_named_files_are_worked_in(self):
        res = self.request(paths=["Haus/raw/rechnung.pdf"])
        self.assertFalse(res["wartet"])
        self.assertEqual(self.finish(res["run"])["kind"], "eingang")
        order = self.orders()[0]
        self.assertIn("- `raw/rechnung.pdf`", order)
        self.assertNotIn("raw/notiz.md", order)

    def test_can_be_read_even_if_originals_are_not_read_in(self):
        """Wer Originale aus der Suche heraushält, will sie trotzdem eingearbeitet haben. Alles andere bleibt verborgen."""
        config.update_vault(self.home, "ablage", {"exclude": ["/Haus/raw/", "Tagebuch/"]})
        self.finish(self.request(paths=["Haus/raw/rechnung.pdf"])["run"])
        argv = json.loads(self.log.read_text(encoding="utf-8").splitlines()[0])["argv"]
        self.assertEqual([a for a in argv if a.startswith("Read(")],
                         [f"Read({p})" for p in sperren.hidden(["Tagebuch/", *config.NEVER], "")])

    def test_without_names_everything_no_page_mentions(self):
        self.finish(self.request()["run"])
        self.assertIn("- `raw/rechnung.pdf`", self.orders()[0])
        self.assertIn("- `raw/notiz.md`", self.orders()[0])

    def test_nothing_new(self):
        make_vault(self.root, {"Haus/wiki/quellen/a.md": "---\nquellen: [\"raw/rechnung.pdf\", \"raw/notiz.md\"]\n---\n\n# A\n"})
        run_index(self.home, "ablage", today=date(2030, 1, 6))
        with self.assertRaisesRegex(ValueError, "nichts Neues"):
            self.request()
        with self.assertRaisesRegex(ValueError, "nichts Neues"):
            self.request(paths=["Haus/raw/gibtsnicht.pdf"])

    def test_waits_while_claude_works_and_starts_afterwards(self):
        first = self.request({"hang": True}, paths=["Haus/raw/rechnung.pdf"])["run"]
        self.assertEqual(self.request(paths=["Haus/raw/notiz.md"]), {"run": None, "wartet": True})
        self.request(paths=["Haus/raw/rechnung.pdf"])
        self.assertEqual(einarbeiten.waiting(self.home), [
            {"vault": "ablage", "brain": "Haus", "dateien": ["Haus/raw/notiz.md", "Haus/raw/rechnung.pdf"], "grund": ""}])
        launch = lambda vid, brain, paths: self.request(paths=paths)["run"]
        self.assertEqual(einarbeiten.tick(self.home, self.clock, launch), "")
        runs.cancel(first["id"])
        runs.wait(first["id"], 10)
        started = einarbeiten.tick(self.home, self.clock, launch)
        self.finish({"id": started})
        self.assertIn("- `raw/notiz.md`", self.orders()[-1])
        self.assertIn("- `raw/rechnung.pdf`", self.orders()[-1])
        self.assertEqual(einarbeiten.waiting(self.home), [])

    def test_a_failed_start_waits_and_says_why(self):
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/notiz.md"])
        tries = []

        def launch(vid, brain, paths):
            tries.append(vid)
            raise FileNotFoundError("Der Ordner ist nicht da.")
        self.assertEqual(einarbeiten.tick(self.home, self.clock, launch), "")
        einarbeiten.tick(self.home, self.clock, launch)
        self.assertEqual(len(tries), 1)
        self.assertEqual(einarbeiten.waiting(self.home)[0]["grund"], "Der Ordner ist nicht da.")
        self.clock.forward(minutes=11)
        einarbeiten.tick(self.home, self.clock, launch)
        self.assertEqual(len(tries), 2)

    def test_a_wish_without_files_is_dropped(self):
        """Die Dateien sind inzwischen eingearbeitet oder weg: Dann gibt es nichts mehr zu tun."""
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/weg.pdf"])
        launch = lambda vid, brain, paths: self.request(paths=paths)["run"]
        self.assertEqual(einarbeiten.tick(self.home, self.clock, launch), "")
        self.assertEqual(einarbeiten.waiting(self.home), [])

    def test_missing_claude_is_said_at_once(self):
        settings.save(self.home, {"claude_path": "/gibt/es/nicht"})
        with self.assertRaisesRegex(einarbeiten.ClaudeCodeError, "nicht gefunden"):
            self.request(paths=["Haus/raw/notiz.md"])
        self.assertEqual(einarbeiten.waiting(self.home), [])

    def test_missing_folder_keeps_the_wish(self):
        """Ist das Netzlaufwerk weg, sind die Dateien nicht „verschwunden“."""
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/notiz.md"])
        self.root.rename(self.root.with_name("weg"))
        launch = lambda vid, brain, paths: self.request(paths=paths)["run"]
        self.assertEqual(einarbeiten.tick(self.home, self.clock, launch), "")
        self.assertIn("nicht erreichbar", einarbeiten.waiting(self.home)[0]["grund"])

    def test_forget_and_broken_file(self):
        einarbeiten.remember(self.home, "ablage", "Haus", ["Haus/raw/notiz.md"])
        einarbeiten.forget(self.home, "anderer")
        self.assertEqual(len(einarbeiten.waiting(self.home)), 1)
        einarbeiten.forget(self.home, "ablage")
        self.assertEqual(einarbeiten.waiting(self.home), [])
        (self.home / "einarbeiten.json").write_text("{kaputt", encoding="utf-8")
        self.assertEqual(einarbeiten.waiting(self.home), [])


class AnswerTests(WorkBase):
    def test_answer_goes_into_the_brain(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT=json.dumps([answer()]))
        run = einarbeiten.reply(self.home, self.clock, self.vault(), "Haus", "Gilt der Vertrag?", " Ja, bis März. ",
                                reindex=self.read_again.append)
        runs.wait(run["id"], 10)
        self.assertEqual(run["kind"], "antwort")
        order = json.loads(self.log.read_text(encoding="utf-8").splitlines()[0])["stdin"]
        self.assertIn("> Gilt der Vertrag?", order)
        self.assertIn("> Ja, bis März.", order)
        self.assertIn("Antwort vom 2030-01-06", order)

    def test_empty_answer(self):
        for question, text in (("", "Ja"), ("Wann?", "  "), ("Wann?", None), ("Wann?", "x" * 5000)):
            with self.subTest(question=question), self.assertRaises(ValueError):
                einarbeiten.reply(self.home, self.clock, self.vault(), "Haus", question, text, reindex=self.read_again.append)


if __name__ == "__main__":
    unittest.main()
