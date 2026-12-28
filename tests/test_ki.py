"""Umstellen zwischen Claude und ChatGPT: Alles, was die App mit Claude kann, geht genauso mit ChatGPT. Mit den Ersatzprogrammen."""
import json
import os
import unittest
from datetime import date
from unittest import mock

from tests.helpers import on_nas
from tests.test_arbeit import WorkBase
from tests.test_claude_code import FakeEnv
from tests.test_codex import make_fake
from thebrain import arbeit, auftraege, claude_code, codex, config, einarbeiten, frage, ki, laden, prozess, revise, runs, server, settings, skills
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

    def test_a_page_it_could_not_change_stays_mine(self):
        run = self.work(read("wiki/technik/ofen.md"), {"call": ["aendern", {"seite": "wiki/technik/ofen.md", "alt": "Neu.", "neu": "Alt."}]},
                        {"hand": [str(self.root / "Haus/wiki/technik/ofen.md"), "Von Hand.\n"]})
        self.assertEqual((run["changed"], run["meta"]["ergebnis"]["seiten"]), ([], []))
        self.undo(run)
        self.assertEqual(self.text("Haus/wiki/technik/ofen.md"), "Von Hand.\n")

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


class BothTests(WorkBase):
    """Beide Abos: Claude pflegt, ChatGPT beantwortet Fragen. Ist das Kontingent der einen leer, springt auf Wunsch die andere ein."""
    EMPTY = {"claude": "Claude usage limit reached.", "chatgpt": "You've hit your usage limit."}

    def setUp(self):
        super().setUp()
        FakeEnv(self, THEBRAIN_CODEX=make_fake(self.home.parent), FAKE_CODEX_LOG=str(self.log), FAKE_CLAUDE_LOG=str(self.log), FAKE_CLAUDE_MODE="script")
        (codex.own_home(self.home) / "auth.json").write_text("{}", encoding="utf-8")
        settings.save(self.home, {"ki": "claude", "ki_ask": "chatgpt", "model_care": "opus", "gpt_care": "gpt-6.3-astra", "gpt_ask": "gpt-6-luna"})
        run_index(self.home, "ablage", today=date(2030, 1, 6))

    def play(self, claude=None, chatgpt=None):
        """Was die beiden tun. None: Ihr Kontingent ist leer."""
        fail = lambda ai: {"fail": ["success", self.EMPTY[ai]] if ai == "claude" else self.EMPTY[ai]}
        FakeEnv(self, FAKE_CLAUDE_SCRIPT=json.dumps([claude or fail("claude")]), FAKE_CODEX_SCRIPT=json.dumps([chatgpt or fail("chatgpt")]))

    done, calls = ChatGptTests.done, ChatGptTests.calls

    def ask(self, question, **kw):
        return self.done(frage.ask(self.home, self.clock, self.vault(), "Haus", question, **kw))

    def care(self, **kw):
        return self.done(arbeit.start(self.home, self.clock, self.vault(), "Haus", "pflege", "Räum auf", reindex=self.read_again.append, **kw))

    def test_everyone_does_their_part_at_the_same_time(self):
        self.play({"hang": True}, {"say": "Von ChatGPT."})
        care = arbeit.start(self.home, self.clock, self.vault(), "Haus", "pflege", "Räum auf", reindex=self.read_again.append)
        answer = self.ask("Was?")
        self.assertEqual((care["ki"], answer["ki"], answer["result"]), ("claude", "chatgpt", "Von ChatGPT."))
        self.assertEqual(runs.worker(self.home), "Claude")
        with self.assertRaisesRegex(runs.RunBusy, "^Claude arbeitet gerade"):
            self.care()
        runs.cancel(care["id"])
        self.done(care)
        models = {c["argv"][c["argv"].index(flag) + 1] for c in self.calls() for flag in ("-m", "--model") if flag in c["argv"]}
        self.assertEqual(models, {"opus", "gpt-6-luna"})

    def test_the_other_one_takes_over(self):
        self.play(None, {"answer": ANSWER})
        run = self.care()
        self.assertEqual((run["status"], run["reason"], runs.helper(self.home, run)), ("error", "limit", "chatgpt"))
        run = self.care(helper="chatgpt")
        self.assertEqual((run["status"], run["ki"], run["meta"]["statt"], runs.helper(self.home, run)), ("done", "chatgpt", "claude", ""))
        self.assertIn("gpt-6.3-astra", self.calls()[-1]["argv"], "mit ihrem Modell für die Pflege, nicht mit dem für Fragen")

    def test_both_programs_are_kept_ready(self):
        """Auf der NAS lädt die App beide Programme, am Mac nur Codex. Mit einer KI bleibt es bei ihrem."""
        def kept():
            with mock.patch.object(laden, "keep", lambda home, done, wanted: got.append(wanted())):
                got = []
                for job in server.own_jobs(self.home, None)[2:]:
                    job(None)
                return {program.title for program in got if program}
        del os.environ["THEBRAIN_CODEX"]
        self.assertEqual(kept(), {"Codex"})
        on_nas(self)
        self.assertEqual(kept(), {"Claude Code", "Codex"})
        settings.save(self.home, {"ki_ask": ""})
        self.assertEqual(kept(), {"Claude Code"})

    def test_nobody_helps(self):
        self.play()
        first = self.care()
        self.assertEqual(runs.helper(self.home, self.care(helper="chatgpt")), "", "beide sind leer")
        self.assertEqual(runs.helper(self.home, {**first, "reason": "busy"}), "", "nur wenn das Kontingent leer ist")
        self.assertEqual(runs.helper(self.home, {**first, "status": "running"}), "")
        settings.save(self.home, {"ki_ask": ""})
        self.assertEqual(runs.helper(self.home, first), "", "nur eine KI ist eingerichtet")
        settings.save(self.home, {"ki_ask": "claude"})
        self.assertEqual(runs.helper(self.home, first), "chatgpt", "auch wenn sie sonst nichts tut")
        os.unlink(os.environ["THEBRAIN_CODEX"])
        self.assertEqual(runs.helper(self.home, first), "", "ihr Programm fehlt noch")

    def test_a_conversation_stays_with_who_answered(self):
        """Wer eine Frage beantwortet hat, beantwortet auch die Nachfrage dazu. Eine neue Frage geht an die gewählte."""
        self.play({"say": "Von Claude."})
        settings.save(self.home, {"ki_ask": "claude"})
        second = self.ask("Was?")
        self.assertEqual((second["result"], frage.get(self.home, second["id"])["ki"]), ("Von Claude.", "claude"))
        settings.save(self.home, {"ki_ask": "chatgpt"})
        third = self.ask("Und dann?", previous=second["id"])
        self.assertEqual((third["ki"], third["meta"].get("statt")), ("claude", None))
        self.assertIn("--resume", self.calls()[-1]["argv"])
        self.assertEqual(self.ask("Etwas anderes?")["ki"], "chatgpt")
        settings.save(self.home, {"ki": "chatgpt", "ki_ask": ""})
        self.assertEqual(self.ask("Und jetzt?", previous=third["id"])["ki"], "chatgpt", "Claude ist nicht mehr eingerichtet")

    def test_a_question_from_before(self):
        """Antworten aus älteren Versionen nennen keine KI."""
        self.play(chatgpt={"say": "Ja."})
        first = self.ask("Was?")
        file = self.home / "fragen.json"
        rows = json.loads(file.read_text(encoding="utf-8"))["fragen"]
        del rows[0]["ki"]
        file.write_text(json.dumps({"fragen": rows}), encoding="utf-8")
        self.assertEqual(self.ask("Und?", previous=first["id"])["ki"], "chatgpt")

    def test_new_things_and_answers(self):
        self.play(None, {"answer": ANSWER})
        run = self.done(einarbeiten.request(self.home, self.clock, self.vault(), "Haus", ["Haus/raw/notiz.md"], reindex=self.read_again.append)["run"])
        self.assertEqual((run["reason"], run["meta"]["dateien"]), ("limit", ["Haus/raw/notiz.md"]))
        run = self.done(einarbeiten.reply(self.home, self.clock, self.vault(), "Haus", "Wann?", "Morgen.", reindex=self.read_again.append))
        self.assertEqual((run["reason"], run["meta"]["frage"], run["meta"]["antwort"]), ("limit", "Wann?", "Morgen."))

    def test_who_steps_in_does_not_wait(self):
        self.play({"hang": True})
        run = arbeit.start(self.home, self.clock, self.vault(), "Haus", "pflege", "Räum auf", reindex=self.read_again.append)
        with self.assertRaises(runs.RunBusy):
            einarbeiten.request(self.home, self.clock, self.vault(), "Haus", ["Haus/raw/notiz.md"], reindex=self.read_again.append, helper="chatgpt")
        self.assertEqual(einarbeiten.waiting(self.home), [])
        runs.cancel(run["id"])
        self.done(run)


class ChoiceTests(WorkBase):
    def test_who_is_it(self):
        self.assertIs(ki.chosen(self.home), claude_code)
        claude = {"id": "claude", "name": "Claude", "programm": "Claude Code", "da": True}
        self.assertEqual(ki.about(self.home), {**claude, "fragen": claude, "beide": False})
        self.assertEqual(ki.programs(self.home), [], "am Mac richtet das der Mensch ein")
        settings.save(self.home, {"ki": "chatgpt", "model_ask": "opus", "gpt_ask": "gpt-6.3-astra"})
        self.assertEqual(ki.programs(self.home), [laden.CODEX])
        chatgpt = {"id": "chatgpt", "name": "ChatGPT", "programm": "Codex", "da": False}
        self.assertEqual(ki.about(self.home), {**chatgpt, "fragen": chatgpt, "beide": False})
        stored = settings.load(self.home)
        self.assertEqual((ki.model(stored, "chatgpt", "ask"), ki.model(stored, "claude", "ask")), ("gpt-6.3-astra", "opus"))
        with self.assertRaisesRegex(prozess.AiError, "Codex.*fehlt"):
            frage.ask(self.home, self.clock, self.vault(), "Haus", "Was?")

    def test_one_for_questions_and_one_for_the_brain(self):
        settings.save(self.home, {"ki_ask": "chatgpt"})
        self.assertEqual([ki.chosen(self.home, use).ID for use in ("ask", "care")], ["chatgpt", "claude"])
        about = ki.about(self.home)
        self.assertEqual((about["id"], about["fragen"]["id"], about["beide"]), ("claude", "chatgpt", True))
        self.assertEqual(ki.programs(self.home), [laden.CODEX])
        on_nas(self)
        self.assertEqual(ki.programs(self.home), [laden.CLAUDE, laden.CODEX])
        settings.save(self.home, {"ki_ask": "claude"})
        self.assertEqual([ki.chosen(self.home, use).ID for use in ("ask", "care")], ["claude", "claude"])
        self.assertTrue(ki.about(self.home)["beide"], "ChatGPT hat dann nichts zu tun, kann aber einspringen")
        settings.save(self.home, {"ki": "chatgpt", "ki_ask": ""})
        self.assertEqual([ki.chosen(self.home, use).ID for use in ("ask", "care")], ["chatgpt", "chatgpt"])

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
