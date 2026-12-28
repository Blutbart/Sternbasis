"""„Frag dein Brain“: Frage, Nachfrage, Verlauf, Übernehmen. Feste Uhr, Ersatzprogramm, kein Netz."""
import json
import os
import tempfile
import unicodedata
import unittest
from datetime import date, datetime
from pathlib import Path

from tests.helpers import Clock, make_vault
from tests.test_claude_code import FakeEnv, make_fake
from thebrain import claude_code, config, frage, runs, settings, sperren
from thebrain.indexer import run_index


class AskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Ablage", {
            "Haus/AGENTS.md": "# Haus\n", "Haus/wiki/start.md": "# Start\n", "Haus/wiki/index.md": "# Index\n",
            "Haus/wiki/dach.md": "# Dach\n", "Garten/AGENTS.md": "# Garten\n", "Garten/wiki/dach.md": "# Gartenhausdach\n",
            "lose.md": "# Lose\n"})
        config.add_vault(self.home, self.root, "Ablage")
        run_index(self.home, "ablage", today=date(2030, 1, 6))
        settings.save(self.home, {"claude_path": make_fake(base)})
        self.log = base / "log.jsonl"
        self.clock = Clock(datetime(2030, 1, 6, 9, 0))
        FakeEnv(self, FAKE_CLAUDE_LOG=str(self.log))

        def restart():
            runs.stop_all(10)
            runs._runs.clear()
        self.addCleanup(restart)

    def vault(self):
        return config.get_vault(self.home, "ablage")

    def ask(self, question, *steps, brain="Haus", previous="", session="sitzung-1", alone=False):
        steps = steps or ({"read": "wiki/start.md"}, {"read": "wiki/dach.md"}, {"say": "Im März, siehe [[dach]]."})
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT=json.dumps(list(steps)), FAKE_CLAUDE_SESSION=session)
        run = frage.ask(self.home, self.clock, self.vault(), brain, question, previous=previous, alone=alone)["id"]
        runs.wait(run, 10)
        return runs.status(self.home, run)

    def calls(self):
        return [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]

    def test_reads_only_and_keeps_the_answer(self):
        run = self.ask("  Wann kam der Dachdecker? ")
        self.assertEqual((run["status"], run["kind"], run["level"], run["title"]),
                         ("done", "frage", "lesen", "Wann kam der Dachdecker?"))
        call = self.calls()[0]
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.root / "Haus"))
        self.assertIn("## Frage\n\nWann kam der Dachdecker?\n", call["stdin"])
        self.assertEqual(call["argv"][call["argv"].index("--model") + 1], "sonnet")
        self.assertNotIn("Edit", " ".join(call["argv"]))
        self.assertEqual(frage.load(self.home, "ablage", "Haus"), [{
            "id": run["id"], "vault": "ablage", "brain": "Haus", "frage": "Wann kam der Dachdecker?",
            "antwort": "Im März, siehe [[dach]].", "gelesen": ["Haus/wiki/start.md", "Haus/wiki/dach.md"],
            "zeit": "2030-01-06T09:00:00", "session": "sitzung-1", "nach": "", "uebernommen": "", "ki": "claude", "statt": ""}])
        self.assertEqual((self.home / "fragen.json").stat().st_mode & 0o777, 0o600)

    def test_what_is_not_read_in_stays_hidden_from_claude(self):
        """Wer einen Ordner unter „Nicht einlesen“ stellt, will ihn auch nicht in einer Antwort wiederfinden."""
        config.update_vault(self.home, "ablage", {"exclude": ["/Haus/wiki/Privat/", "Tagebuch/"]})
        self.ask("Was?")
        self.ask("Was?", brain="*")
        first, second = [c["argv"][c["argv"].index("--disallowedTools") + 1:] for c in self.calls()]
        never = [f"Read({p})" for p in sperren.hidden(config.NEVER, "")]
        self.assertEqual(first, ["Read(/wiki/Privat/**)", "Read(/**/Tagebuch/**)", *never])
        self.assertEqual(second, ["Read(/Haus/wiki/Privat/**)", "Read(/**/Tagebuch/**)", "Read(/Kommentare/**)", *never])

    def test_who_sees_only_one_brain_hears_nothing_of_the_others(self):
        """Claude Code lädt die Regeldateien aller Ordner darüber. Darin stehen die Namen der übrigen Brains."""
        first = self.ask("Was?")["id"]
        self.ask("Und?", {"say": "Nichts."}, previous=first, alone=True)
        self.ask("Alles?", brain="*", alone=True)
        plain, fenced, whole = [c["argv"] for c in self.calls()]
        self.assertNotIn("--settings", plain)
        self.assertNotIn("--resume", fenced, "die alte Sitzung kennt sie schon")
        skipped = lambda argv: json.loads(argv[argv.index("--settings") + 1])["claudeMdExcludes"]
        root = self.vault().path
        self.assertTrue({f"{root}/CLAUDE.md", f"{root}/CLAUDE.local.md", f"{root}/.claude/CLAUDE.md", f"{root}/.claude/rules/**",
                         f"{Path(root).parent}/CLAUDE.md", "/CLAUDE.md"} <= set(skipped(fenced)))
        self.assertFalse([p for p in skipped(fenced) if p.startswith(f"{root}/Haus")], "die eigenen Regeln gelten")
        self.assertNotIn(f"{root}/CLAUDE.md", skipped(whole))
        self.assertIn("/a/Mein *Ordner* *alt*/CLAUDE.md", claude_code._rules_above("/a/Mein [Ordner] (alt)/Haus"))
        for form in ("NFC", "NFD"):      # so passt das Muster zu beiden Schreibweisen eines Umlauts
            self.assertIn("/a/K*che/CLAUDE.md", claude_code._rules_above(unicodedata.normalize(form, "/a/Küche/Haus")))

    def test_failed_questions_are_not_kept(self):
        run = self.ask("Was?", {"fail": ["success", "Not logged in · Please run /login"]})
        self.assertEqual((run["status"], run["reason"]), ("error", "login"))
        self.assertEqual(frage.load(self.home), [])

    def test_follow_up_goes_on_in_the_same_session(self):
        first = self.ask("Wann kam der Dachdecker?")["id"]
        self.clock.forward(minutes=5)
        second = self.ask("Und was hat er gekostet?", {"say": "Steht nicht da."}, previous=first)["id"]
        call = self.calls()[1]
        self.assertEqual(call["argv"][call["argv"].index("--resume") + 1], "sitzung-1")
        self.assertTrue(call["stdin"].startswith("Nachfrage zum selben Thema."))
        got = frage.load(self.home, "ablage", "Haus")
        self.assertEqual([(e["id"], e["nach"]) for e in got], [(second, first), (first, "")])

    def test_old_session_is_not_needed(self):
        """Claude Code räumt alte Sitzungen weg. Dann kommen Frage und Antwort von damals in den Auftrag."""
        first = self.ask("Wann kam der Dachdecker?")["id"]
        self.clock.forward(days=2)
        self.ask("Und der Preis?", {"say": "Unbekannt."}, previous=first)
        call = self.calls()[1]
        self.assertNotIn("--resume", call["argv"])
        for part in ("Du beantwortest eine Frage", "> Wann kam der Dachdecker?", "> Im März, siehe [[dach]].", "Und der Preis?"):
            self.assertIn(part, call["stdin"])

    def test_whole_folder(self):
        run = self.ask("Was liegt hier?", {"read": "Garten/wiki/dach.md"}, {"say": "Zwei Brains."}, brain="*")
        self.assertEqual(os.path.realpath(self.calls()[0]["cwd"]), os.path.realpath(self.root))
        self.assertIn("`README.md`", self.calls()[0]["stdin"])
        self.assertEqual(frage.get(self.home, run["id"])["gelesen"], ["Garten/wiki/dach.md"])

    def test_bad_questions(self):
        for text in ("", "  ", None, "x" * 2001):
            with self.assertRaises(ValueError):
                frage.ask(self.home, self.clock, self.vault(), "Haus", text)
        with self.assertRaises(FileNotFoundError):
            frage.ask(self.home, self.clock, self.vault(), "Keller", "Wo?")
        with self.assertRaises(LookupError):
            frage.ask(self.home, self.clock, self.vault(), "Garten", "Wo?", previous=self.ask("Wann?")["id"])

    def test_history_is_limited_and_can_be_deleted(self):
        ids = []
        for n in range(3):
            self.clock.forward(minutes=1)
            ids.append(self.ask(f"Frage {n}?", {"say": "Ja."})["id"])
        frage.remove(self.home, ids[1])
        self.assertEqual([e["id"] for e in frage.load(self.home)], [ids[2], ids[0]])
        entry = frage.load(self.home)[0]
        for n in range(frage.KEEP + 5):
            frage._store(self.home, {**entry, "id": f"n{n}"})
        self.assertEqual(len(frage.load(self.home)), frage.KEEP)
        frage.forget(self.home, "ablage")
        self.assertEqual(frage.load(self.home), [])

    def test_pages_named_in_an_answer(self):
        self.assertEqual(frage.cited(self.home, "ablage", "Haus", "Siehe [[dach]], [[dach|Dach]], [[lose]] und [[fehlt]]."),
                         ["Haus/wiki/dach.md", "lose.md"])
        self.assertEqual(frage.cited(self.home, "ablage", "Garten", "[[dach]]"), ["Garten/wiki/dach.md"])

    def test_adopt_an_answer(self):
        first = self.ask("Wann kam der Dachdecker?")["id"]
        FakeEnv(self, FAKE_CLAUDE_SCRIPT=json.dumps([
            {"write": ["wiki/dach.md", "# Dach\n\nMärz.\n"]},
            {"answer": {"zusammenfassung": "Steht jetzt drin.", "seiten": [], "verschieben": [], "korrekturen": [], "fragen": []}}]))
        run = frage.adopt(self.home, self.clock, self.vault(), first, reindex=lambda v: None)
        runs.wait(run["id"], 10)
        self.assertEqual((run["kind"], run["meta"]["frage"]), ("uebernehmen", first))
        self.assertIn("- `wiki/dach.md`\n", self.calls()[1]["stdin"])
        self.assertIn("> Im März, siehe [[dach]].", self.calls()[1]["stdin"])
        self.assertEqual(frage.get(self.home, first)["uebernommen"], run["id"])
        with self.assertRaisesRegex(ValueError, "ganzen Ordner"):
            frage.adopt(self.home, self.clock, self.vault(), self.ask("Was?", {"say": "x"}, brain="*")["id"], reindex=None)

    def test_broken_file(self):
        (self.home / "fragen.json").write_text('{"fragen": [3, {"id": "x"}]}', encoding="utf-8")
        self.assertEqual(frage.load(self.home), [])


if __name__ == "__main__":
    unittest.main()
