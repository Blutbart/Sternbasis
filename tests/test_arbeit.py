"""Läufe, die im Brain arbeiten: sichern, nachprüfen, verschieben, alles rückgängig. Ersatzprogramm, feste Uhr."""
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from tests.helpers import Clock, make_vault
from tests.test_claude_code import FakeEnv, make_fake
from thebrain import arbeit, backup, comments, config, runs, settings

NOW = datetime(2030, 1, 6, 20, 0, 0)
LANG = "# Dach\n\n" + "Das Dach wurde neu gedeckt und ist dicht. " * 20 + "\n"
PAGES = {
    "Haus/AGENTS.md": "# Haus\n",
    "Haus/CLAUDE.md": "@AGENTS.md\n",
    "Haus/raw/rechnung.pdf": b"%PDF-1",
    "Haus/raw/notiz.md": "Original\n",
    "Haus/wiki/start.md": "# Start\n",
    "Haus/wiki/log.md": "# Log\n",
    "Haus/wiki/dach.md": LANG,
    "Haus/wiki/technik/ofen.md": "# Ofen\n\nAlt.\n",
    "Haus/wiki/technik/boiler.md": "# Boiler\n",
    "Garten/wiki/beet.md": "# Beet\n",
}


def answer(**kw):
    return {"answer": {"zusammenfassung": "Fertig.", "seiten": [], "verschieben": [], "korrekturen": [], "fragen": [], **kw}}


class WorkBase(unittest.TestCase):
    BRAIN = "Haus"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()   # auf dem Mac liegt /var in Wahrheit unter /private/var
        self.home = base / "home"
        self.root = make_vault(base / "Ablage", PAGES)
        config.add_vault(self.home, self.root, "Ablage")
        settings.save(self.home, {"claude_path": make_fake(base)})
        self.log = base / "log.jsonl"
        self.clock = Clock(NOW)
        FakeEnv(self, FAKE_CLAUDE_LOG=str(self.log))
        self.read_again = []
        self.trash = base / "papierkorb"
        self.trash.mkdir()

        def restart():
            runs.stop_all(10)
            runs._runs.clear()
        self.addCleanup(restart)

    def helper(self, path):
        os.rename(path, self.trash / os.path.basename(path))
        return True, ""

    def vault(self):
        return config.get_vault(self.home, "ablage")

    def text(self, rel):
        return (self.root / rel).read_text(encoding="utf-8")

    def write(self, rel, text):
        (self.root / rel).write_text(text, encoding="utf-8")

    def start(self, *steps, kind="pflege", brain=None, **kw):
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT=json.dumps(list(steps)))
        return arbeit.start(self.home, self.clock, self.vault(), self.BRAIN if brain is None else brain, kind, "Räum auf",
                            reindex=self.read_again.append, **kw)

    def run_steps(self, *steps, **kw):
        run = self.start(*steps, **kw)["id"]
        runs.wait(run, 10)
        return runs.status(self.home, run)

    def undo(self, run, helper=True):
        return arbeit.undo(self.home, self.clock, self.vault(), run["id"], self.helper if helper else None,
                           reindex=self.read_again.append)


class StartTests(WorkBase):
    def test_only_the_wiki_can_be_changed(self):
        run = self.run_steps(answer())
        call = json.loads(self.log.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.root / "Haus"))
        self.assertEqual(call["stdin"], "Räum auf")
        argv = call["argv"]
        locks = argv[argv.index("--disallowedTools") + 1:]
        self.assertEqual(locks, ["Edit(./raw/**)", "Edit(./AGENTS.md)", "Edit(./CLAUDE.md)"])
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "acceptEdits")
        self.assertIn("--json-schema", argv)
        self.assertEqual((run["vault"], run["brain"], run["title"], run["kind"]), ("ablage", "Haus", "Wochenlauf", "pflege"))

    def test_everything_beside_the_wiki_is_locked(self):
        make_vault(self.root / "Haus", {"Notizen (alt)/x.md": "x", "liste[1].md": "x", ".obsidian/app.json": "{}"})
        self.assertEqual(arbeit.locks(self.root / "Haus"),
                         ["raw/**", "AGENTS.md", "CLAUDE.md", ".obsidian/**", "Notizen ?alt?/**", "liste?1?.md"])

    def test_corrections_folder_is_locked_in_the_top_folder(self):
        make_vault(self.root, {"wiki/a.md": "# A\n"})
        self.assertIn("Kommentare/**", arbeit.locks(self.root, "Kommentare"))
        self.assertIn("Haus/**", arbeit.locks(self.root, "Kommentare"))
        self.assertNotIn("wiki/**", arbeit.locks(self.root, "Kommentare"))

    def test_backup_comes_first(self):
        run = self.run_steps({"write": ["wiki/dach.md", "neu"]}, answer())
        saved = backup.info(self.home, "ablage", run["backup"])
        self.assertEqual(saved["folder"], "Haus")
        self.assertEqual(saved["reason"], "vor: Wochenlauf")
        self.assertEqual(len(saved["files"]), 8)
        diff = backup.diff(self.home, "ablage", run["backup"], self.root, "Haus/wiki/dach.md")
        self.assertIn(["+", "neu"], [ln[:2] for ln in diff["lines"]])

    def test_settings_apply(self):
        settings.save(self.home, {"model_care": "opus", "run_minutes": 5})
        self.run_steps(answer())
        argv = json.loads(self.log.read_text(encoding="utf-8").splitlines()[0])["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        run = self.start({"hang": True})["id"]
        self.clock.forward(minutes=6)
        runs.tick(self.clock)
        runs.wait(run, 10)
        self.assertEqual(runs.status(self.home, run)["status"], "timeout")

    def test_missing_brain_or_claude(self):
        with self.assertRaises(FileNotFoundError):
            self.start(answer(), brain="Gibtsnicht")
        settings.save(self.home, {"claude_path": "/gibt/es/nicht"})
        with self.assertRaisesRegex(arbeit.ClaudeCodeError, "nicht gefunden"):
            self.start(answer())
        self.assertEqual(backup.list_backups(self.home, "ablage"), [])


class ResultTests(WorkBase):
    def test_counts_what_really_changed(self):
        """Maßgeblich ist der Vergleich der Dateien, nicht was Claude meldet."""
        run = self.run_steps(
            {"write": ["wiki/dach.md", LANG + "Neu geprüft.\n"]}, {"write": ["wiki/technik/pumpe.md", "# Pumpe\n"]},
            {"write": ["wiki/log.md", "# Log\n\n## Eintrag\n"]},
            answer(zusammenfassung="Zwei Seiten sind neu.", fragen=["Wer war der Dachdecker?"], seiten=[
                {"seite": "wiki/dach.md", "was": "geprüft"}, {"seite": "./wiki/technik/pumpe", "was": "angelegt"},
                {"seite": "wiki/start.md", "was": "gar nicht geändert"}]))
        got = run["meta"]["ergebnis"]
        self.assertEqual(got["zusammenfassung"], "Zwei Seiten sind neu.")
        self.assertEqual(got["fragen"], ["Wer war der Dachdecker?"])
        self.assertEqual(got["seiten"], [
            {"seite": "Haus/wiki/dach.md", "was": "geprüft", "neu": False},
            {"seite": "Haus/wiki/log.md", "was": "", "neu": False},
            {"seite": "Haus/wiki/technik/pumpe.md", "was": "angelegt", "neu": True}])
        self.assertEqual(got["pruefung"], {"ok": True, "fehlt": [], "originale": [], "regeln": [], "gekuerzt": []})
        self.assertEqual(run["status"], "done")
        self.assertEqual(self.read_again, ["ablage"])

    def test_moves_are_done_by_the_app(self):
        run = self.run_steps(answer(verschieben=[
            {"von": "wiki/technik/ofen.md", "nach": "wiki/archiv/ofen.md", "warum": "abgebaut"},
            {"von": "wiki/technik/boiler.md", "nach": "wiki/dach.md", "warum": "Name belegt"},
            {"von": "wiki/start.md", "nach": "wiki/archiv/start.md", "warum": "Grundseite"},
            {"von": "wiki/log.md", "nach": "../Garten/wiki/log.md", "warum": "hinaus"},
            {"von": "wiki/gibtsnicht.md", "nach": "wiki/archiv/gibtsnicht.md", "warum": "fehlt"},
            {"von": "raw/notiz.md", "nach": "wiki/notiz.md", "warum": "Original"}]))
        got = run["meta"]["ergebnis"]
        self.assertEqual(got["verschoben"], [{"von": "Haus/wiki/technik/ofen.md", "nach": "Haus/wiki/archiv/ofen.md",
                                              "warum": "abgebaut"}])
        self.assertEqual(self.text("Haus/wiki/archiv/ofen.md"), "# Ofen\n\nAlt.\n")
        self.assertFalse((self.root / "Haus/wiki/technik/ofen.md").exists())
        self.assertEqual([m["von"] for m in got["nicht_verschoben"]],
                         ["wiki/technik/boiler.md", "wiki/start.md", "wiki/log.md", "wiki/gibtsnicht.md", "raw/notiz.md"])
        self.assertTrue(all(m["grund"] for m in got["nicht_verschoben"]))
        self.assertEqual(got["seiten"], [])
        self.assertTrue(got["pruefung"]["ok"])

    def test_finds_losses(self):
        """Claude kann das alles nicht, ein anderes Programm zur selben Zeit schon."""
        run = self.run_steps({"rm": "wiki/technik/boiler.md"}, {"write": ["raw/rechnung.pdf", "kaputt"]},
                             {"write": ["AGENTS.md", "# Andere Regeln\n"]}, {"write": ["wiki/dach.md", "# Dach\n"]}, answer())
        check = run["meta"]["ergebnis"]["pruefung"]
        self.assertFalse(check["ok"])
        self.assertEqual(check["fehlt"], ["Haus/wiki/technik/boiler.md"])
        self.assertEqual(check["originale"], ["Haus/raw/rechnung.pdf"])
        self.assertEqual(check["regeln"], ["Haus/AGENTS.md"])
        self.assertEqual(check["gekuerzt"], [{"seite": "Haus/wiki/dach.md", "vorher": len(LANG.encode()), "nachher": 7}])

    def test_new_originals_are_fine(self):
        run = self.run_steps({"write": ["raw/neu.txt", "von dir"]}, answer())
        self.assertTrue(run["meta"]["ergebnis"]["pruefung"]["ok"])

    def test_corrections_are_ticked_off(self):
        ids = {}
        for text in ("Stimmt nicht mehr.", "Auch falsch."):
            old = comments.list_for(self.root, "Kommentare", "Haus/wiki/dach.md", LANG)
            c = comments.add(self.root, "Kommentare", "Haus/wiki/dach.md", LANG, "", None, None, text, NOW, old["fp"])
            ids[text] = c["comment"]["id"]
        known = {kid: "Haus/wiki/dach.md" for kid in ids.values()}
        run = self.run_steps(answer(korrekturen=[ids["Auch falsch."], "k-0000"]), corrections=known)
        self.assertEqual(run["meta"]["ergebnis"]["korrekturen"], [ids["Auch falsch."]])
        got = comments.list_for(self.root, "Kommentare", "Haus/wiki/dach.md", LANG)["comments"]
        self.assertEqual({c["id"]: c["status"] for c in got},
                         {ids["Stimmt nicht mehr."]: "offen", ids["Auch falsch."]: "erledigt"})

    def test_corrections_follow_a_renamed_page(self):
        c = comments.add(self.root, "Kommentare", "Haus/wiki/dach.md", LANG, "", None, None, "Falsch.", NOW, "")
        run = self.run_steps(answer(verschieben=[{"von": "wiki/dach.md", "nach": "wiki/dach-neu.md", "warum": "Name"}]))
        got = comments.list_all(self.root, "Kommentare", "offen", lambda rel: "x" if (self.root / rel).exists() else None)
        self.assertEqual([(g["note"], g["missing"], g["comments"][0]["id"]) for g in got["groups"]],
                         [("Haus/wiki/dach-neu.md", False, c["comment"]["id"])])
        self.undo(run)
        got = comments.list_all(self.root, "Kommentare", "offen", lambda rel: "x")
        self.assertEqual([g["note"] for g in got["groups"]], ["Haus/wiki/dach.md"])

    def test_lost_connection_is_not_a_loss_of_pages(self):
        """Fällt das Netzlaufwerk während des Laufs weg, darf die App nicht melden, alle Seiten seien verschwunden."""
        away = self.root.with_name("weg")
        rid = self.start({"write": ["wiki/log.md", "# Log halb\n"]}, {"hang": True})["id"]
        while not runs.status(self.home, rid, wait_s=5, seen=0)["changed"]:
            pass
        os.rename(self.root, away)
        runs.cancel(rid, grace=1)
        runs.wait(rid, 10)
        run = runs.status(self.home, rid)
        self.assertEqual(run["status"], "error")
        self.assertIn("nicht erreichbar", run["error"])
        self.assertNotIn("ergebnis", run["meta"])

    def test_failed_and_cancelled_runs_are_checked_too(self):
        run = self.run_steps({"write": ["wiki/dach.md", LANG + "halb"]}, {"fail": ["error_max_turns", "Reached maximum number of turns (100)"]})
        self.assertEqual((run["status"], run["reason"]), ("error", "turns"))
        self.assertEqual([p["seite"] for p in run["meta"]["ergebnis"]["seiten"]], ["Haus/wiki/dach.md"])
        rid = self.start({"write": ["wiki/log.md", "# Log halb\n"]}, {"hang": True})["id"]
        while not runs.status(self.home, rid, wait_s=5, seen=0)["changed"]:
            pass
        runs.cancel(rid, grace=1)
        runs.wait(rid, 10)
        run = runs.status(self.home, rid)
        self.assertEqual(run["status"], "cancelled")
        self.assertEqual([p["seite"] for p in run["meta"]["ergebnis"]["seiten"]], ["Haus/wiki/log.md"])

    def test_odd_answers_do_no_harm(self):
        run = self.run_steps({"answer": {"zusammenfassung": 5, "seiten": "x", "verschieben": [3, {"von": 1}], "fragen": [None]}})
        self.assertEqual(run["status"], "done")
        got = run["meta"]["ergebnis"]
        self.assertEqual((got["zusammenfassung"], got["seiten"], got["verschoben"], got["fragen"]), ("", [], [], []))

    def test_reading_again_may_fail(self):
        def broken(_):
            raise OSError("weg")
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT=json.dumps([answer()]))
        run = arbeit.start(self.home, self.clock, self.vault(), "Haus", "pflege", "x", reindex=broken)["id"]
        runs.wait(run, 10)
        self.assertEqual(runs.status(self.home, run)["status"], "done")


class TopFolderTests(WorkBase):
    BRAIN = ""

    def test_the_vault_itself_can_be_the_brain(self):
        make_vault(self.root, {"wiki/a.md": "# A\n", "raw/x.txt": "x"})
        run = self.run_steps({"write": ["wiki/a.md", "# A neu\n"]},
                             answer(seiten=[{"seite": "wiki/a.md", "was": "neu"}],
                                    verschieben=[{"von": "wiki/a.md", "nach": "wiki/archiv/a.md", "warum": "alt"}]))
        got = run["meta"]["ergebnis"]
        self.assertEqual(got["seiten"], [{"seite": "wiki/archiv/a.md", "was": "neu", "neu": False}])
        self.assertEqual(got["verschoben"], [{"von": "wiki/a.md", "nach": "wiki/archiv/a.md", "warum": "alt"}])


class UndoTests(WorkBase):
    def full_run(self):
        c = comments.add(self.root, "Kommentare", "Haus/wiki/dach.md", LANG, "", None, None, "Falsch.", NOW, "")
        self.kid = c["comment"]["id"]
        return self.run_steps(
            {"write": ["wiki/dach.md", LANG + "Neu.\n"]}, {"write": ["wiki/neu.md", "# Neu\n"]},
            {"write": ["wiki/technik/ofen.md", "# Ofen\n\nAbgebaut.\n"]}, {"rm": "wiki/technik/boiler.md"},
            answer(korrekturen=[self.kid],
                   verschieben=[{"von": "wiki/technik/ofen.md", "nach": "wiki/archiv/ofen.md", "warum": "weg"}]),
            corrections={self.kid: "Haus/wiki/dach.md"})

    def state(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in (self.root / "Haus").rglob("*") if p.is_file()}

    def test_everything_back(self):
        before = self.state()
        run = self.full_run()
        self.assertNotEqual(self.state(), before)
        got = self.undo(run)
        self.assertEqual(self.state(), before)
        self.assertEqual(got["geblieben"], [])
        self.assertEqual(sorted(got["zurueck"]), ["Haus/wiki/dach.md", "Haus/wiki/neu.md", "Haus/wiki/technik/boiler.md",
                                                  "Haus/wiki/technik/ofen.md"])
        self.assertEqual([p.name for p in self.trash.iterdir()], ["neu.md"])
        c = comments.list_for(self.root, "Kommentare", "Haus/wiki/dach.md", LANG)["comments"][0]
        self.assertEqual(c["status"], "offen")
        stored = runs.status(self.home, run["id"])["meta"]["rueckgaengig"]
        self.assertEqual(stored["geblieben"], [])
        self.assertEqual(self.read_again, ["ablage", "ablage"])
        newest = backup.list_backups(self.home, "ablage")[0]
        self.assertEqual((newest["reason"], newest["count"]), ("vor dem Zurücknehmen", 3))

    def test_only_once(self):
        run = self.full_run()
        self.undo(run)
        with self.assertRaisesRegex(ValueError, "schon zurückgenommen"):
            self.undo(run)

    def test_later_changes_stay(self):
        run = self.full_run()
        self.write("Haus/wiki/dach.md", "von mir danach\n")
        self.write("Haus/wiki/technik/ofen.md", "Platz belegt\n")
        got = self.undo(run)
        self.assertEqual(self.text("Haus/wiki/dach.md"), "von mir danach\n")
        self.assertEqual(self.text("Haus/wiki/technik/ofen.md"), "Platz belegt\n")
        self.assertEqual([g["seite"] for g in got["geblieben"]], ["Haus/wiki/archiv/ofen.md", "Haus/wiki/dach.md"])
        self.assertTrue(all(g["grund"] for g in got["geblieben"]))
        c = comments.list_for(self.root, "Kommentare", "Haus/wiki/dach.md", LANG)["comments"][0]
        self.assertEqual(c["status"], "erledigt", "die Seite ist nicht zurück, also bleibt auch die Korrektur erledigt")

    def test_without_the_mac_app_new_pages_stay(self):
        run = self.full_run()
        got = self.undo(run, helper=False)
        self.assertEqual(got["geblieben"], [{"seite": "Haus/wiki/neu.md", "grund": "Neue Seite. In den Papierkorb geht es "
                                                                                  "nur in der Mac-App."}])
        self.assertEqual(self.text("Haus/wiki/dach.md"), LANG)

    def test_works_after_a_restart(self):
        before = self.state()
        run = self.full_run()
        runs._runs.clear()
        self.undo(run)
        self.assertEqual(self.state(), before)

    def test_refused_while_claude_works_or_without_a_check(self):
        run = self.full_run()
        self.start({"hang": True})
        with self.assertRaises(runs.RunBusy):
            self.undo(run)
        runs.stop_all(10)
        runs.set_meta(self.home, run["id"], "ergebnis", None)
        with self.assertRaisesRegex(ValueError, "Sicherung"):
            self.undo(run)

    def test_originals_and_rules_are_left_alone(self):
        """Claude ist dort gesperrt. Was sich geändert hat, war jemand anders, und das nimmt der Lauf nicht zurück."""
        run = self.run_steps({"write": ["raw/notiz.md", "von dir"]}, {"write": ["CLAUDE.md", "von dir"]}, answer())
        self.assertFalse(run["meta"]["ergebnis"]["pruefung"]["ok"])
        self.undo(run)
        self.assertEqual((self.text("Haus/raw/notiz.md"), self.text("Haus/CLAUDE.md")), ("von dir", "von dir"))


if __name__ == "__main__":
    unittest.main()
