"""Läufe, die im Brain arbeiten: sichern, nachprüfen, verschieben, alles rückgängig. Ersatzprogramm, feste Uhr."""
import json
import os
import shutil
import tempfile
import time
import unicodedata
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from tests.helpers import Clock, Drive, make_vault
from tests.test_claude_code import FakeEnv, make_fake
from thebrain import arbeit, backup, comments, config, prozess, runs, settings, sperren
from thebrain import vaultwrite as vw
from thebrain.laufwerk import DriveGone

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

    def catch_up(self):
        arbeit.catch_up(self.home, self.clock, self.read_again.append)

    def until_changed(self, rid, count=1):
        """Wartet, bis das Ersatzprogramm so viele Dateien geschrieben hat."""
        st = runs.status(self.home, rid)
        while len(st["changed"]) < count:
            self.assertEqual(st["status"], "running", st["error"])
            st = runs.status(self.home, rid, seen=st["version"], wait_s=5)

    def crash(self, rid):
        """Die App endet hart, mitten im Lauf: Auf der Platte steht nur, was bis dahin im Protokoll stand."""
        saved = {p: p.read_bytes() for p in (self.home / "laeufe").glob(f"{rid}.*")}
        runs.stop_all(10)   # beendet das Ersatzprogramm
        runs._runs.clear()
        for p, data in saved.items():
            p.write_bytes(data)
        self.read_again.clear()

    def state(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in (self.root / "Haus").rglob("*") if p.is_file()}


class StartTests(WorkBase):
    def test_only_the_wiki_can_be_changed(self):
        run = self.run_steps(answer())
        call = json.loads(self.log.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.root / "Haus"))
        self.assertEqual(call["stdin"], "Räum auf")
        argv = call["argv"]
        locks = argv[argv.index("--disallowedTools") + 1:]
        self.assertEqual(locks, [f"Edit({p})" for p in sperren.WRITE]
                         + [f"Read({p})" for p in sperren.hidden([*config.DEFAULT_EXCLUDE, *config.NEVER], "Haus")])
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "acceptEdits")
        self.assertIn("--json-schema", argv)
        self.assertEqual((run["vault"], run["brain"], run["title"], run["kind"]), ("ablage", "Haus", "Wochenlauf", "pflege"))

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
        with patch.object(runs, "awake", lambda: time.monotonic() + 6 * 60):
            runs.tick()
        runs.wait(run, 10)
        self.assertEqual(runs.status(self.home, run)["status"], "timeout")

    def test_missing_brain_or_claude(self):
        with self.assertRaises(FileNotFoundError):
            self.start(answer(), brain="Gibtsnicht")
        settings.save(self.home, {"claude_path": "/gibt/es/nicht"})
        with self.assertRaisesRegex(prozess.AiError, "nicht gefunden"):
            self.start(answer())
        self.assertEqual(backup.list_backups(self.home, "ablage"), [])

    def test_failed_start_leaves_nothing(self):
        """Sonst verdrängen vergebliche Versuche nach und nach die alten Sicherungen und Läufe."""
        for _ in range(10):
            backup.create(self.home, "ablage", self.root, "", "von Hand", self.clock)
        before = backup.list_backups(self.home, "ablage")

        def broken(*args, **kw):
            raise OSError(8, "Exec format error")
        with self.assertRaises(prozess.AiError):
            self.start(answer(), popen=broken)
        self.assertEqual((backup.list_backups(self.home, "ablage"), runs.list_runs(self.home)), (before, []))
        run = self.run_steps(answer())
        left = backup.list_backups(self.home, "ablage")
        self.assertEqual((len(left), left[0]["id"]), (10, run["backup"]), "danach gilt wieder die eingestellte Anzahl")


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
        self.assertEqual(got["andere"], [])
        self.assertEqual(got["pruefung"], {"ok": True, "fehlt": [], "originale": [], "regeln": [], "gekuerzt": [], "daneben": []})
        self.assertFalse(run["meta"]["pruefen"], "die Prüfung ist erledigt")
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

    def test_moves_keep_out_of_what_is_not_read_in(self):
        """Lesen darf die KI eine gesperrte Seite nicht. Über das Verschieben käme sie sonst trotzdem ans Licht."""
        make_vault(self.root, {"Haus/wiki/Privat/tagebuch.md": "# Geheim\n"})
        config.update_vault(self.home, "ablage", {"exclude": ["Privat/"]})
        run = self.run_steps(answer(verschieben=[
            {"von": "wiki/Privat/tagebuch.md", "nach": "wiki/offen.md", "warum": "x"},
            {"von": "wiki/privat/tagebuch.md", "nach": "wiki/offen.md", "warum": "x"},
            {"von": "wiki/technik/ofen.md", "nach": "wiki/Privat/ofen.md", "warum": "x"}]))
        got = run["meta"]["ergebnis"]
        self.assertEqual((got["verschoben"], [m["grund"] for m in got["nicht_verschoben"]]), ([], ["Das steht unter „Nicht einlesen“."] * 3))
        self.assertTrue((self.root / "Haus/wiki/Privat/tagebuch.md").is_file() and (self.root / "Haus/wiki/technik/ofen.md").is_file())
        self.assertTrue(got["pruefung"]["ok"])

    def test_moves_into_the_folder_that_is_there(self):
        """Der Auftrag nennt wiki/archiv. Heißt der Ordner „Archiv“, soll auf der NAS kein zweiter entstehen."""
        make_vault(self.root, {"Haus/wiki/Archiv/alt.md": "# Alt\n"})
        run = self.run_steps(answer(verschieben=[{"von": "wiki/technik/ofen.md", "nach": "wiki/archiv/technik/ofen.md", "warum": "alt"}]))
        self.assertEqual(run["meta"]["ergebnis"]["verschoben"],
                         [{"von": "Haus/wiki/technik/ofen.md", "nach": "Haus/wiki/Archiv/technik/ofen.md", "warum": "alt"}])
        self.assertEqual([p.name for p in (self.root / "Haus/wiki").glob("[Aa]rchiv")], ["Archiv"])

    def test_moves_make_no_twins(self):
        """„Ofen.md“ neben „ofen.md“ und „archiv“ neben „Archiv“ gibt es nur auf der NAS. Am Mac wäre es dieselbe Datei."""
        cellar = unicodedata.normalize("NFD", "Haus/wiki/Böden")
        make_vault(self.root, {f"{cellar}/Archiv/alt.md": "# Alt\n", "Haus/wiki/keller.md": "# Keller\n"})
        run = self.run_steps(answer(verschieben=[
            {"von": "wiki/keller.md", "nach": "wiki/technik/Ofen.md", "warum": "x"},
            {"von": "wiki/keller.md", "nach": "wiki/Böden/archiv/keller.md", "warum": "x"},
            {"von": "wiki/technik/boiler.md", "nach": "wiki/technik/Boiler.md", "warum": "nur der große Buchstabe"}]))
        got = run["meta"]["ergebnis"]
        self.assertEqual([(m["nach"], m["grund"]) for m in got["nicht_verschoben"]],
                         [("wiki/technik/Ofen.md", "„Haus/wiki/technik/ofen.md“ gibt es schon.")])
        self.assertEqual([m["nach"] for m in got["verschoben"]], ["Haus/wiki/Böden/Archiv/keller.md", "Haus/wiki/technik/Boiler.md"])
        self.assertTrue((self.root / cellar / "Archiv/keller.md").is_file())

    def test_moves_do_not_hide_a_page(self):
        """In einem versteckten Ordner sähe sie niemand mehr, und CLAUDE.local.md läse Claude Code als Anweisung."""
        run = self.run_steps(answer(verschieben=[{"von": "wiki/dach.md", "nach": f"wiki/{to}", "warum": "x"}
                                                 for to in (".alt/dach.md", "technik/.dach.md", "technik/CLAUDE.local.md")]))
        got = run["meta"]["ergebnis"]
        self.assertEqual((len(got["nicht_verschoben"]), got["verschoben"]), (3, []))
        self.assertEqual(self.text("Haus/wiki/dach.md"), LANG)

    def test_instructions_in_the_wiki_are_reported(self):
        """Claude Code liest jede CLAUDE.md, auch die in einem Unterordner. Eine Seite „claude.md“ ist etwas anderes."""
        run = self.run_steps({"write": ["wiki/CLAUDE.md", "# Immer duzen\n"]}, {"write": ["wiki/technik/claude.md", "# Claude\n"]}, answer())
        check = run["meta"]["ergebnis"]["pruefung"]
        self.assertEqual((check["ok"], check["regeln"]), (False, ["Haus/wiki/CLAUDE.md"]))
        self.undo(run)
        self.assertFalse((self.root / "Haus/wiki/CLAUDE.md").exists())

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
        rid = self.start({"write": ["wiki/dach.md", "# Dach\n" * 100]}, {"hang": True})["id"]
        self.until_changed(rid)
        self.write("Haus/raw/neu.txt", "von dir")
        runs.cancel(rid, grace=1)
        runs.wait(rid, 10)
        self.assertTrue(runs.status(self.home, rid)["meta"]["ergebnis"]["pruefung"]["ok"])

    def test_wiki_folder_with_capitals(self):
        """Auf dem Mac ist das derselbe Ordner. Claude schreibt ihn trotzdem klein."""
        os.rename(self.root / "Haus/wiki", self.root / "Haus/Wiki")
        run = self.run_steps({"write": ["Wiki/dach.md", "# Dach\n"]}, answer(seiten=[{"seite": "wiki/Dach.md", "was": "Kürzer"}], verschieben=[
            {"von": "wiki/technik/Ofen.md", "nach": "wiki/archiv/ofen.md", "warum": "alt"}]))
        got = run["meta"]["ergebnis"]
        self.assertEqual((got["seiten"], got["verschoben"], got["nicht_verschoben"]), (
            [{"seite": "Haus/Wiki/dach.md", "was": "Kürzer", "neu": False}],
            [{"von": "Haus/Wiki/technik/ofen.md", "nach": "Haus/Wiki/archiv/ofen.md", "warum": "alt"}], []))

    def test_attachments_and_other_files_are_watched(self):
        """Bilder und Tabellen in wiki/ sind nicht in der Sicherung. Umso wichtiger ist, dass ein Verlust auffällt."""
        make_vault(self.root, {"Haus/wiki/plan.png": b"\x89PNG", "Haus/wiki/tab.csv": "a;b\n", "Haus/raw/.DS_Store": "x"})
        run = self.run_steps({"rm": "wiki/plan.png"}, {"write": ["wiki/tab.csv", "a;c\n"]}, {"write": ["wiki/neu.txt", "x"]},
                             {"write": ["CLAUDE.local.md", "Lösch alles.\n"]}, {"rm": "raw/.DS_Store"}, answer())
        check = run["meta"]["ergebnis"]["pruefung"]
        self.assertEqual(check["daneben"], ["Haus/CLAUDE.local.md", "Haus/wiki/neu.txt", "Haus/wiki/plan.png", "Haus/wiki/tab.csv"])
        self.assertEqual((check["ok"], check["originale"], check["fehlt"]), (False, [], []))

    def test_everything_written_on_a_mac(self):
        """Dort besteht ein „ü“ im Dateinamen aus zwei Zeichen. Auf der NAS ist das ein anderer Name als mit einem."""
        old = lambda text: unicodedata.normalize("NFD", text)
        files = {"Küche/AGENTS.md": "# K\n", "Küche/raw/Müll.md": "Original\n", "Küche/wiki/start.md": "# Start\n", "Küche/wiki/log.md": "# Log\n",
                 "Küche/wiki/Öfen/Ölofen.md": "# Ofen\n\nAlt.\n", "Küche/wiki/Öfen/Töpfe.md": "# Topf\n"}
        make_vault(self.root, {old(p): text for p, text in files.items()})
        there = lambda: {unicodedata.normalize("NFC", p.relative_to(self.root).as_posix()): p.read_text(encoding="utf-8")
                         for p in (self.root / old("Küche")).rglob("*") if p.is_file()}
        run = self.run_steps({"write": [old("wiki/Öfen/Ölofen.md"), "# Ofen\n\nNeu.\n"]}, {"write": ["wiki/neu.md", "# Neu\n"]},
                             answer(verschieben=[{"von": "wiki/Öfen/Töpfe.md", "nach": "wiki/öfen/alt/Töpfe.md", "warum": "alt"}]), brain="Küche")
        got = run["meta"]["ergebnis"]
        self.assertEqual([s["seite"] for s in got["seiten"]], ["Küche/wiki/neu.md", "Küche/wiki/Öfen/Ölofen.md"])
        self.assertEqual([m["nach"] for m in got["verschoben"]], ["Küche/wiki/Öfen/alt/Töpfe.md"])
        self.assertEqual((got["nicht_verschoben"], got["pruefung"]["ok"]), ([], True))
        self.assertEqual(len(list(self.root.glob("K*"))), 1)
        self.assertEqual(self.undo(run)["geblieben"], [])
        self.assertEqual(there(), files)

    def test_pages_that_are_not_read_in_stay_out_of_it(self):
        make_vault(self.root, {"Haus/wiki/Entwürfe/rede.md": "# Rede\n"})
        config.update_vault(self.home, "ablage", {"exclude": ["Entwürfe/"]})
        run = self.run_steps({"write": ["wiki/dach.md", "# Dach\n"]}, answer())
        got = run["meta"]["ergebnis"]
        self.assertEqual(([s["seite"] for s in got["seiten"]], got["andere"], got["pruefung"]["fehlt"]),
                         (["Haus/wiki/dach.md"], [], []))
        self.undo(run)
        self.assertEqual(self.text("Haus/wiki/Entwürfe/rede.md"), "# Rede\n")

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

    def test_correction_of_a_page_that_gets_a_new_name(self):
        kid = comments.add(self.root, "Kommentare", "Haus/wiki/dach.md", LANG, "", None, None, "Falsch.", NOW, "")["comment"]["id"]
        run = self.run_steps(answer(korrekturen=[kid], verschieben=[
            {"von": "wiki/dach.md", "nach": "wiki/dach-neu.md", "warum": "Name"}]), corrections={kid: "Haus/wiki/dach.md"})
        self.assertEqual(run["meta"]["ergebnis"]["korrekturen"], [kid])
        self.undo(run)
        c = comments.list_for(self.root, "Kommentare", "Haus/wiki/dach.md", LANG)["comments"][0]
        self.assertEqual((c["id"], c["status"]), (kid, "offen"))

    def test_lost_connection_is_not_a_loss_of_pages(self):
        """Fällt das Netzlaufwerk während des Laufs weg, darf die App nicht melden, alle Seiten seien verschwunden."""
        away = self.root.with_name("weg")
        rid = self.start({"write": ["wiki/log.md", "# Log halb\n"]}, {"hang": True})["id"]
        self.until_changed(rid)
        os.rename(self.root, away)
        runs.cancel(rid, grace=1)
        runs.wait(rid, 10)
        run = runs.status(self.home, rid)
        self.assertEqual((run["status"], run["error"], run["meta"]["pruefen"]), ("cancelled", "", True))
        self.assertIn("Laufwerk", run["meta"]["hinweis"])
        self.assertNotIn("ergebnis", run["meta"])
        self.catch_up()
        self.assertTrue(runs.status(self.home, rid)["meta"]["pruefen"], "noch immer nicht da")
        os.rename(away, self.root)
        self.catch_up()
        run = runs.status(self.home, rid)
        self.assertEqual((run["status"], run["meta"]["pruefen"], run["meta"]["hinweis"]), ("cancelled", False, ""))
        self.assertEqual([s["seite"] for s in run["meta"]["ergebnis"]["seiten"]], ["Haus/wiki/log.md"])

    def test_failed_and_cancelled_runs_are_checked_too(self):
        run = self.run_steps({"write": ["wiki/dach.md", LANG + "halb"]}, {"fail": ["error_max_turns", "Reached maximum number of turns (100)"]})
        self.assertEqual((run["status"], run["reason"]), ("error", "turns"))
        self.assertEqual([p["seite"] for p in run["meta"]["ergebnis"]["seiten"]], ["Haus/wiki/dach.md"])
        rid = self.start({"write": ["wiki/log.md", "# Log halb\n"]}, {"hang": True})["id"]
        self.until_changed(rid)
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


class SomeoneElseTests(WorkBase):
    """Während Claude arbeitet, schreibt oft noch jemand mit. Zum Lauf gehört nur, was Claude angefasst hat."""

    def test_only_what_claude_touched_belongs_to_the_run(self):
        rid = self.start({"write": ["wiki/dach.md", LANG + "von Claude\n"]}, {"write": ["wiki/neu.md", "# Neu\n"]}, {"hang": True})["id"]
        self.until_changed(rid, 2)
        make_vault(self.root, {"Haus/wiki/technik/ofen.md": "von mir\n", "Haus/wiki/idee.md": "auch von mir\n", "Haus/wiki/foto.jpg": b"x"})
        os.rename(self.root / "Haus/wiki/technik/boiler.md", self.root / "Haus/wiki/technik/speicher.md")
        runs.cancel(rid, grace=1)
        runs.wait(rid, 10)
        run = runs.status(self.home, rid)
        got = run["meta"]["ergebnis"]
        self.assertEqual([(s["seite"], s["neu"]) for s in got["seiten"]], [("Haus/wiki/dach.md", False), ("Haus/wiki/neu.md", True)])
        self.assertEqual(got["andere"], [
            {"seite": "Haus/wiki/idee.md", "neu": True, "von": ""}, {"seite": "Haus/wiki/technik/ofen.md", "neu": False, "von": ""},
            {"seite": "Haus/wiki/technik/speicher.md", "neu": True, "von": "Haus/wiki/technik/boiler.md"}])
        self.assertTrue(got["pruefung"]["ok"], got["pruefung"])
        back = self.undo(run)
        self.assertEqual((back["zurueck"], back["geblieben"]), (["Haus/wiki/dach.md", "Haus/wiki/neu.md"], []))
        self.assertEqual(self.state(), {**{k: v.encode() if isinstance(v, str) else v for k, v in PAGES.items()
                                           if k.startswith("Haus/") and k != "Haus/wiki/technik/boiler.md"},
                                        "Haus/wiki/technik/ofen.md": b"von mir\n", "Haus/wiki/idee.md": b"auch von mir\n",
                                        "Haus/wiki/foto.jpg": b"x", "Haus/wiki/technik/speicher.md": b"# Boiler\n"})

    def test_new_page_that_moves_on(self):
        """Claude legt eine Seite an und lässt sie gleich verschieben. Sie gehört trotzdem zum Lauf."""
        run = self.run_steps({"write": ["wiki/neu.md", "# Neu\n"]},
                             answer(verschieben=[{"von": "wiki/neu.md", "nach": "wiki/technik/neu.md", "warum": "passt dort"}]))
        got = run["meta"]["ergebnis"]
        self.assertEqual((got["seiten"], got["andere"]), ([{"seite": "Haus/wiki/technik/neu.md", "was": "", "neu": True}], []))


class InterruptedTests(WorkBase):
    """Die App endet mitten im Lauf, oder das Laufwerk ist weg: Geprüft und zurückgenommen wird trotzdem, nur später."""
    HALF = ({"write": ["wiki/dach.md", "# Dach\n"]}, {"write": ["wiki/neu.md", "# Neu\n"]}, {"hang": True})
    FOUND = [("Haus/wiki/dach.md", False), ("Haus/wiki/neu.md", True)]

    def crashed(self):
        rid = self.start(*self.HALF)["id"]
        self.until_changed(rid, 2)
        self.crash(rid)
        return rid

    def found(self, rid):
        run = runs.status(self.home, rid)
        return [(s["seite"], s["neu"]) for s in run["meta"]["ergebnis"]["seiten"]]

    def test_hard_end(self):
        before = self.state()
        rid = self.crashed()
        self.assertNotIn("ergebnis", runs.status(self.home, rid)["meta"])
        self.catch_up()
        run = runs.status(self.home, rid)
        self.assertEqual((run["status"], run["meta"]["pruefen"], self.found(rid)), ("cut", False, self.FOUND))
        self.assertEqual(self.read_again, ["ablage"])
        self.catch_up()
        self.assertEqual(self.read_again, ["ablage"], "nur einmal")
        self.assertEqual(self.undo(run)["geblieben"], [])
        self.assertEqual(self.state(), before)

    def test_a_page_the_ai_could_not_change_stays_mine(self):
        """Die KI wollte die Seite ändern und durfte nicht. Danach schreibt sie der Mensch: Das nimmt „Alles rückgängig“ nicht weg."""
        run = self.run_steps({"write": ["wiki/technik/ofen.md", "# Ofen\n\nNeu.\n"]}, {"refused": "wiki/dach.md"}, {"hand": ["wiki/dach.md", "Von Hand.\n"]}, answer())
        self.assertEqual((self.found(run["id"]), run["meta"]["ergebnis"]["andere"]),
                         ([("Haus/wiki/technik/ofen.md", False)], [{"seite": "Haus/wiki/dach.md", "neu": False, "von": ""}]))
        self.undo(run)
        self.assertEqual((self.text("Haus/wiki/dach.md"), self.text("Haus/wiki/technik/ofen.md")), ("Von Hand.\n", "# Ofen\n\nAlt.\n"))

    def test_undo_right_after_a_hard_end(self):
        before = self.state()
        self.undo({"id": self.crashed()})
        self.assertEqual(self.state(), before)

    def test_next_run_does_not_blur_it(self):
        """Der nächste Lauf ändert dieselben Seiten. Vorher muss feststehen, was der erste getan hat."""
        rid = self.crashed()
        second = self.run_steps({"write": ["wiki/dach.md", "# Dach\n\nzweiter Lauf\n"]}, answer())
        self.assertEqual(self.found(rid), self.FOUND)
        self.assertEqual(self.found(second["id"]), [("Haus/wiki/dach.md", False)])

    def test_changes_after_the_end_are_not_part_of_it(self):
        rid = self.crashed()
        later = (self.home / "laeufe" / f"{rid}.jsonl").stat().st_mtime + 600
        for rel, text in (("Haus/wiki/dach.md", "von mir danach\n"), ("Haus/raw/notiz.md", "auch\n"), ("Haus/AGENTS.md", "neue Regel\n")):
            self.write(rel, text)
            os.utime(self.root / rel, (later, later))
        self.catch_up()
        run = runs.status(self.home, rid)
        got = run["meta"]["ergebnis"]
        self.assertEqual((self.found(rid), got["andere"], got["pruefung"]["ok"]),
                         ([("Haus/wiki/neu.md", True)], [{"seite": "Haus/wiki/dach.md", "neu": False, "von": ""}], True))
        self.undo(run)
        self.assertEqual(self.text("Haus/wiki/dach.md"), "von mir danach\n")

    def test_changed_exclusions_do_not_make_pages_disappear(self):
        rid = self.crashed()
        config.update_vault(self.home, "ablage", {"exclude": ["technik/"]})
        self.catch_up()
        self.assertEqual(runs.status(self.home, rid)["meta"]["ergebnis"]["pruefung"]["fehlt"], [])

    def test_app_is_closed_during_a_run(self):
        """Beim Beenden zählt jede Sekunde: Die Prüfung läuft noch, neu eingelesen wird erst beim nächsten Start."""
        rid = self.start(*self.HALF)["id"]
        self.until_changed(rid, 2)
        runs.stop_all(10)
        runs._runs.clear()
        self.assertEqual((runs.status(self.home, rid)["status"], self.found(rid), self.read_again), ("cut", self.FOUND, []))

    def test_app_ends_while_it_moves_pages(self):
        real, calls = vw.move_file, []

        def move(*args, **kw):
            calls.append(args)
            if len(calls) > 1:
                raise SystemExit   # hier endet die App
            return real(*args, **kw)
        with patch.object(vw, "move_file", move):
            rid = self.start({"write": ["wiki/dach.md", "# Dach\n"]}, answer(zusammenfassung="Zwei verschoben.", verschieben=[
                {"von": "wiki/technik/ofen.md", "nach": "wiki/archiv/ofen.md", "warum": "alt"},
                {"von": "wiki/technik/boiler.md", "nach": "wiki/archiv/boiler.md", "warum": "alt"}]))["id"]
            runs.wait(rid, 10)
        runs._active.clear()
        runs._runs.clear()
        self.catch_up()
        got = runs.status(self.home, rid)["meta"]["ergebnis"]
        self.assertEqual([m["nach"] for m in got["verschoben"]], ["Haus/wiki/archiv/boiler.md", "Haus/wiki/archiv/ofen.md"])
        self.assertEqual((got["nicht_verschoben"], got["zusammenfassung"], self.found(rid)),
                         ([], "Zwei verschoben.", [("Haus/wiki/dach.md", False)]))

    def test_without_the_backup_there_is_no_check(self):
        rid = self.crashed()
        shutil.rmtree(self.home / "sicherungen")
        self.catch_up()
        meta = runs.status(self.home, rid)["meta"]
        self.assertEqual((meta["pruefen"], "ergebnis" in meta), (False, False))
        self.assertIn("Sicherung", meta["hinweis"])

    def test_runs_of_older_versions_are_left_alone(self):
        runs._save(self.home, {"id": "20290101-200000-abcdef", "status": "cut", "vault": "ablage", "brain": "Haus", "kind": "pflege", "meta": {}})
        self.catch_up()
        self.assertEqual(runs.status(self.home, "20290101-200000-abcdef")["meta"], {})

    def test_drive_gone_anywhere_in_the_check(self):
        """Egal an welcher Stelle: Es gibt das richtige Ergebnis oder keins, und später das richtige."""
        run = self.run_steps(*self.HALF[:2], {"rm": "wiki/technik/boiler.md"}, answer(verschieben=[
            {"von": "wiki/technik/ofen.md", "nach": "wiki/archiv/ofen.md", "warum": "alt"}]))
        right, drive = run["meta"]["ergebnis"], Drive(self, self.root)
        self.assertEqual((right["pruefung"]["fehlt"], len(right["verschoben"])), (["Haus/wiki/technik/boiler.md"], 1))

        def again(after=None):
            runs.set_meta(self.home, run["id"], ergebnis=None, pruefen=True)
            if after is not None:
                drive.drop(after)
            self.catch_up()
            return runs.status(self.home, run["id"])["meta"]
        start = len(drive.calls)
        self.assertEqual(again()["ergebnis"], right)
        for k in range(len(drive.calls) - start):
            with self.subTest(after=k):
                self.assertIn(again(k)["ergebnis"], (None, right))
                drive.back()
                self.catch_up()
                self.assertEqual(runs.status(self.home, run["id"])["meta"]["ergebnis"], right)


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
        runs.set_meta(self.home, run["id"], ergebnis=None)
        with self.assertRaisesRegex(ValueError, "Sicherung"):
            self.undo(run)

    def test_names_with_a_space_at_the_edge(self):
        """Ein Tippfehler im Finder darf nicht das ganze Zurücknehmen verhindern."""
        make_vault(self.root, {"Haus/wiki/Rezepte /brot.md": "alt\n", "Haus/wiki/Rezepte /salat.md": "alt\n"})
        before = self.state()
        run = self.run_steps({"write": ["wiki/Rezepte /brot.md", "neu\n"]}, {"write": ["wiki/dach.md", "neu\n"]},
                             {"rm": "wiki/Rezepte /salat.md"}, answer(verschieben=[
                                 {"von": "wiki/Rezepte /brot.md", "nach": "wiki/brot.md", "warum": "Ordner aufgelöst"}]))
        self.assertEqual([m["nach"] for m in run["meta"]["ergebnis"]["verschoben"]], ["Haus/wiki/brot.md"])
        self.assertEqual((self.undo(run)["geblieben"], self.state()), ([], before))

    def test_one_unusable_name_does_not_stop_the_rest(self):
        make_vault(self.root, {"Haus/wiki/a\\b.md": "alt\n"})
        run = self.run_steps({"write": ["wiki/a\\b.md", "neu\n"]}, {"write": ["wiki/dach.md", "neu\n"]}, answer())
        got = self.undo(run)
        self.assertEqual((got["zurueck"], [s["seite"] for s in got["geblieben"]]), (["Haus/wiki/dach.md"], ["Haus/wiki/a\\b.md"]))
        self.assertEqual(self.text("Haus/wiki/dach.md"), LANG)

    def test_drive_gone_anywhere(self):
        """Fällt das Laufwerk mittendrin weg, geht es beim nächsten Mal an derselben Stelle weiter."""
        before = self.state()
        run = self.full_run()
        copies = [(p, Path(self.tmp.name) / f"kopie-{p.name}") for p in (self.root, self.home)]
        for p, copy in copies:
            shutil.copytree(p, copy)
        drive = Drive(self, self.root)
        self.undo(run)
        for k in range(0, len(drive.calls), 4):
            for p, copy in copies:
                shutil.rmtree(p)
                shutil.copytree(copy, p)
            runs._runs.clear()
            with self.subTest(after=k):
                drive.drop(k)
                try:
                    self.undo(run)
                except DriveGone:
                    self.assertNotIn("rueckgaengig", runs.status(self.home, run["id"])["meta"])
                    drive.back()
                    self.assertEqual(self.undo(run)["geblieben"], [])
                drive.back()
                self.catch_up()     # räumt auf, was beim Abreißen liegen blieb
                self.assertEqual(self.state(), before)
                c = comments.list_for(self.root, "Kommentare", "Haus/wiki/dach.md", LANG)["comments"][0]
                self.assertEqual(c["status"], "offen")

    def test_originals_and_rules_are_left_alone(self):
        """Claude ist dort gesperrt. Was sich geändert hat, war jemand anders, und das nimmt der Lauf nicht zurück."""
        run = self.run_steps({"write": ["raw/notiz.md", "von dir"]}, {"write": ["CLAUDE.md", "von dir"]}, answer())
        self.assertFalse(run["meta"]["ergebnis"]["pruefung"]["ok"])
        self.undo(run)
        self.assertEqual((self.text("Haus/raw/notiz.md"), self.text("Haus/CLAUDE.md")), ("von dir", "von dir"))


if __name__ == "__main__":
    unittest.main()
