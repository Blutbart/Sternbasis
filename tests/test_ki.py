"""Umstellen zwischen Claude und ChatGPT: Alles, was die App mit Claude kann, geht genauso mit ChatGPT. Mit den Ersatzprogrammen."""
import json
import os
import unittest
from datetime import date

from tests.test_arbeit import WorkBase
from tests.test_claude_code import FakeEnv
from tests.test_codex import make_fake
from thebrain import arbeit, auftraege, claude_code, codex, config, einarbeiten, frage, ki, laden, prozess, revise, runs, settings, skills
from thebrain.indexer import run_index

ANSWER = {"zusammenfassung": "Fertig.", "seiten": [], "verschieben": [], "korrekturen": [], "fragen": []}


def read(page):
    return {"call": ["lesen", {"seite": page}]}


class ChatGptTests(WorkBase):
    def setUp(self):
        super().setUp()
        FakeEnv(self, THEBRAIN_CODEX=make_fake(self.home.parent), FAKE_CODEX_LOG=str(self.log))
        (codex.own_home(self.home) / "auth.json").write_text("{}", encoding="utf-8")
        settings.save(self.home, {"ki": "chatgpt"})
        run_index(self.home, "ablage", today=date(2030, 1, 6))

    def play(self, *steps):
        FakeEnv(self, FAKE_CODEX_SCRIPT=json.dumps(list(steps)))

    def done(self, run):
        runs.wait(run["id"], 20)
        return runs.status(self.home, run["id"])

    def work(self, *steps, answer=None, **kw):
        self.play(*steps, {"answer": {**ANSWER, **(answer or {})}})
        return self.done(arbeit.start(self.home, self.clock, self.vault(), "Haus", "pflege", "Räum auf", reindex=self.read_again.append, **kw))

    def calls(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_a_weekly_run(self):
        before = self.state()
        run = self.work(read("wiki/technik/ofen.md"), {"call": ["aendern", {"seite": "wiki/technik/ofen.md", "alt": "Alt.", "neu": "Neu."}]},
                        {"call": ["schreiben", {"seite": "wiki/neu.md", "inhalt": "# Neu\n"}]}, {"call": ["schreiben", {"seite": "raw/notiz.md", "inhalt": "x"}]},
                        answer={"verschieben": [{"von": "wiki/technik/boiler.md", "nach": "wiki/archiv/boiler.md", "warum": "alt"}]})
        self.assertEqual((run["status"], run["error"], run["summary"] if "summary" in run else "Fertig."), ("done", "", "Fertig."))
        self.assertEqual(self.text("Haus/wiki/technik/ofen.md"), "# Ofen\n\nNeu.\n")
        self.assertTrue((self.root / "Haus/wiki/archiv/boiler.md").is_file(), "verschieben erledigt die App")
        self.assertEqual(self.text("Haus/raw/notiz.md"), "Original\n")
        self.assertIn("raw/notiz.md", json.dumps(run["denials"]))
        self.undo(run)
        self.assertEqual(self.state(), before, "Alles rückgängig geht genauso")

    def test_only_what_it_wrote_belongs_to_the_run(self):
        """Was währenddessen jemand anders ändert, gehört nicht dazu."""
        self.play(read("wiki/technik/ofen.md"), {"call": ["aendern", {"seite": "wiki/technik/ofen.md", "alt": "Alt.", "neu": "Neu."}]}, {"hang": True})
        run = arbeit.start(self.home, self.clock, self.vault(), "Haus", "pflege", "Räum auf", reindex=self.read_again.append)
        self.until_changed(run["id"])
        self.write("Haus/wiki/dach.md", "# Dach\n\nVon Hand.\n")
        runs.cancel(run["id"])
        run = self.done(run)
        self.assertEqual((run["status"], run["changed"]), ("cancelled", ["wiki/technik/ofen.md"]))
        self.undo(run)
        self.assertEqual((self.text("Haus/wiki/technik/ofen.md"), self.text("Haus/wiki/dach.md")), ("# Ofen\n\nAlt.\n", "# Dach\n\nVon Hand.\n"))

    def test_new_originals(self):
        self.play(read("raw/notiz.md"), {"call": ["schreiben", {"seite": "wiki/quellen/notiz.md", "inhalt": "---\nquellen: [\"raw/notiz.md\"]\n---\n\n# Notiz\n"}]}, {"answer": ANSWER})
        run = self.done(einarbeiten.request(self.home, self.clock, self.vault(), "Haus", ["Haus/raw/notiz.md"], reindex=self.read_again.append)["run"])
        self.assertEqual((run["status"], run["changed"]), ("done", ["wiki/quellen/notiz.md"]))
        self.assertIn("- `raw/notiz.md`", self.calls()[0]["stdin"])

    def test_a_question_and_another_one(self):
        self.play(read("wiki/start.md"), {"call": ["schreiben", {"seite": "wiki/neu.md", "inhalt": "x"}]}, {"say": "Im März, siehe [[dach]]."})
        settings.save(self.home, {"gpt_ask": "gpt-6-luna"})
        first = self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Wann kam der Dachdecker?"))
        self.assertEqual((first["status"], first["result"], first["read"]), ("done", "Im März, siehe [[dach]].", ["wiki/start.md"]))
        self.assertFalse((self.root / "Haus/wiki/neu.md").exists(), "Fragen lesen nur")
        self.play({"say": "Steht nicht da."})
        self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Und der Preis?", previous=first["id"]))
        told = self.calls()[1]
        self.assertEqual(told["argv"][told["argv"].index("-m") + 1], "gpt-6-luna")
        self.assertIn("Wann kam der Dachdecker?", told["stdin"], "Codex merkt sich nichts, also kommt das Gespräch mit")
        self.assertIn("Im März, siehe [[dach]].", told["stdin"])
        self.assertEqual([e["nach"] for e in frage.load(self.home)], [first["id"], ""])

    def test_what_is_not_read_in_stays_hidden(self):
        config.update_vault(self.home, "ablage", {"exclude": ["/Haus/wiki/technik/"]})
        self.play(read("wiki/technik/ofen.md"), {"call": ["suchen", {"text": "Ofen"}]}, {"say": "Weiß ich nicht."})
        run = self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Was ist mit dem Ofen?"))
        self.assertEqual(run["read"], [])
        self.assertEqual(run["denials"], [{"tool": "Read", "target": "wiki/technik/ofen.md"}])

    def test_who_sees_only_one_brain_hears_nothing_of_the_others(self):
        self.write("AGENTS.md", "# Alle Brains: Haus, Garten\n")
        self.play({"say": "Nichts."})
        for alone in (False, True):
            self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Was?", alone=alone))
        plain, fenced = [c["stdin"] for c in self.calls()]
        self.assertIn("Alle Brains", plain)
        self.assertNotIn("Alle Brains", fenced)
        self.assertIn("# Haus", fenced)

    def test_not_signed_in(self):
        os.unlink(codex.own_home(self.home) / "auth.json")
        self.play({"say": "x"})
        run = self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Was?"))
        self.assertEqual((run["status"], run["reason"]), ("error", "login"))
        self.assertIn("ChatGPT ist nicht angemeldet", run["error"])

    def test_switching_while_something_runs(self):
        """Was läuft, behält seine KI. Was danach kommt, nimmt die neue."""
        self.play({"hang": True})
        run = frage.ask(self.home, self.clock, self.vault(), "Haus", "Was?")
        settings.save(self.home, {"ki": "claude"})
        runs.cancel(run["id"])
        self.assertEqual(self.done(run)["status"], "cancelled")
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT='[{"say": "Von Claude."}]', FAKE_CLAUDE_LOG=str(self.log))
        self.assertEqual(self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Was?"))["result"], "Von Claude.")

    def test_a_question_goes_on_after_switching(self):
        """Eine Sitzung von Claude Code kennt Codex nicht. Die Frage und die Antwort davor kommen mit."""
        settings.save(self.home, {"ki": "claude"})
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT='[{"say": "Von Claude."}]')
        first = self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Was?"))
        settings.save(self.home, {"ki": "chatgpt"})
        self.play({"say": "Von ChatGPT."})
        second = self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Und?", previous=first["id"]))
        self.assertIn("Von Claude.", self.calls()[-1]["stdin"])
        settings.save(self.home, {"ki": "claude"})
        self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", "Und dann?", previous=second["id"]))
        self.assertNotIn("--resume", self.calls()[-1]["argv"])
        self.assertIn("Von ChatGPT.", self.calls()[-1]["stdin"])


class ChoiceTests(WorkBase):
    def test_who_is_it(self):
        self.assertIs(ki.chosen(self.home), claude_code)
        self.assertEqual(ki.about(self.home), {"id": "claude", "name": "Claude", "programm": "Claude Code", "da": True})
        self.assertIsNone(ki.program(self.home), "am Mac richtet das der Mensch ein")
        settings.save(self.home, {"ki": "chatgpt", "model_ask": "opus", "gpt_ask": "gpt-6.3-astra"})
        self.assertIs(ki.program(self.home), laden.CODEX)
        self.assertEqual(ki.about(self.home), {"id": "chatgpt", "name": "ChatGPT", "programm": "Codex", "da": False})
        stored = settings.load(self.home)
        self.assertEqual((ki.model(stored, "ask"), ki.model({**stored, "ki": "claude"}, "ask")), ("gpt-6.3-astra", "opus"))
        with self.assertRaisesRegex(prozess.AiError, "Codex.*fehlt"):
            frage.ask(self.home, self.clock, self.vault(), "Haus", "Was?")

    def test_same_interface(self):
        for ai in ki.ALL.values():
            for name in ("ID", "NAME", "PROGRAM", "RESUMES", "locate", "version", "signed_in", "explain", "ask_json", "try_out", "begin"):
                self.assertTrue(hasattr(ai, name), f"{ai.ID}: {name}")

    def test_schemas_openai_accepts(self):
        """Bei OpenAI muss jedes Feld Pflicht sein und jedes Objekt sagen, dass nichts dazukommt. Sonst lehnt der Dienst die Frage ab."""
        def check(schema, where):
            if schema["type"] == "object":
                self.assertEqual(sorted(schema["required"]), sorted(schema["properties"]), where)
                self.assertIs(schema["additionalProperties"], False, where)
                for name, inner in schema["properties"].items():
                    check(inner, f"{where}.{name}")
            elif schema["type"] == "array":
                check(schema["items"], where + "[]")
            else:
                self.assertIn(schema["type"], ("string", "integer", "boolean"), where)
                self.assertLessEqual(set(schema), {"type", "description", "enum"}, where)
        check(auftraege.WORK_SCHEMA, "Arbeit")
        check(revise.SCHEMA, "Korrektur")
        check(prozess.TRY[2], "Probe")

    def test_skills_of_codex(self):
        home = self.home.parent / "mensch"
        for name, text in {".agents/skills/mail/SKILL.md": "---\nname: mail\ndescription: Schreibt Mails.\n---\n",
                           ".codex/config.toml": '[mcp_servers.kalender]\ncommand = "x"\nargs = ["--schluessel", "geheim"]\n',
                           ".claude/skills/anders/SKILL.md": "---\nname: anders\n---\n"}.items():
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            (home / name).write_text(text, encoding="utf-8")
        found = skills.discover(self.root, home, ai="chatgpt")
        self.assertEqual([(i["kind"], i["name"]) for i in found], [("skill", "mail"), ("mcp", "kalender")])
        self.assertNotIn("geheim", json.dumps(found))
        (home / ".codex/config.toml").write_text("kaputt [", encoding="utf-8")
        self.assertEqual(len(skills.discover(self.root, home, ai="chatgpt")), 1)


if __name__ == "__main__":
    unittest.main()
