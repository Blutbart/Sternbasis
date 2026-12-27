"""Der Wochenlauf: Zeitplan, Nachholen, Auftrag, Fragen und Log. Feste Uhr, Ersatzprogramm, kein Netz."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from tests.helpers import Clock, make_vault
from tests.test_claude_code import FakeEnv, make_fake
from thebrain import comments, config, laufwerk, pflege, prozess, runs, settings
from thebrain.indexer import run_index

SUNDAY = datetime(2030, 1, 6, 20, 0)      # ein Sonntag
SATURDAY = datetime(2030, 1, 5, 12, 0)
START = """---
titel: Start
---

# Start

## Stand

- Alles gut.

## Fragen an dich

- Wann war die letzte Wartung der Heizung?
- Gilt der alte
  Vertrag noch? (ja / nein / weiß nicht)
- Welche Farbe (außen)?

Alles im Überblick: [[index]].
"""


def page(updated, body="Ein Text, der lang genug ist, damit die Seite nicht als leer gilt.\n", extra=""):
    return f"---\nerstellt: 2028-01-01\naktualisiert: {updated}\n{extra}---\n\n{body}"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Ablage", {
            "Haus/AGENTS.md": "# Haus: Regeln\n", "Haus/wiki/start.md": START, "Haus/wiki/index.md": "# Index\n\n[[dach]] [[ofen]]\n",
            "Haus/wiki/technik/dach.md": page("2028-01-01", extra='quellen: ["raw/alt.pdf"]\n'),
            "Haus/wiki/technik/ofen.md": page("2030-01-01", "Siehe [[gibtsnicht]], sonst steht hier ein ganz normaler Text.\n"),
            "Haus/wiki/technik/zaun.md": page("2029-06-01"),
            "Haus/raw/alt.pdf": b"%PDF", "Haus/raw/neu.pdf": b"%PDF"})
        config.add_vault(self.home, self.root, "Ablage")
        settings.save(self.home, {"claude_path": make_fake(base)})
        self.clock = Clock(SATURDAY)
        self.asked = []

    def plan(self, **changes):
        return pflege.save_plan(self.home, "ablage", "Haus", changes, self.clock())


class ScheduleTests(Base):
    def setUp(self):
        super().setUp()
        self.states = {}
        self.problem = None

    def launch(self, vid, brain):
        if self.problem:
            raise self.problem
        rid = f"lauf-{len(self.asked) + 1}"
        self.asked.append((vid, brain, self.clock()))
        self.states[rid] = {"status": "running", "reason": ""}
        return {"id": rid}

    def tick(self, busy=False, opened=datetime(2030, 1, 1)):
        return pflege.tick(self.home, self.clock, self.launch, opened, lookup=self.states.get, busy=busy)

    def end(self, status, reason=""):
        self.states[f"lauf-{len(self.asked)}"] = {"status": status, "reason": reason}

    def test_off_until_switched_on(self):
        got = pflege.plan(self.home, "ablage", "Haus", self.clock())
        self.assertEqual((got["an"], got["tag"], got["zeit"], got["naechster"]), (False, 6, "20:00", ""))
        self.clock.t = SUNDAY + timedelta(minutes=1)
        self.assertEqual(self.tick(), [])

    def test_next_date(self):
        got = self.plan(an=True)
        self.assertEqual(got["naechster"], "2030-01-06T20:00:00")
        self.assertEqual(self.plan(tag=4, zeit="07:30")["naechster"], "2030-01-11T07:30:00")
        for bad in ({"tag": 7}, {"tag": True}, {"zeit": "24:00"}, {"zeit": "7:5"}, {"an": "ja"}, {"farbe": 1}):
            with self.assertRaises(ValueError, msg=bad):
                self.plan(**bad)

    def test_runs_once_per_week(self):
        self.plan(an=True)
        self.clock.t = SUNDAY - timedelta(minutes=1)
        self.assertEqual(self.tick(), [])
        self.clock.t = SUNDAY + timedelta(seconds=20)
        self.assertEqual(self.tick(), ["lauf-1"])
        self.end("done")
        for _ in range(3):
            self.clock.forward(days=2)
            self.assertEqual(self.tick(), [])
        self.clock.t = SUNDAY + timedelta(days=7, seconds=5)
        self.assertEqual(self.tick(), ["lauf-2"])
        self.assertEqual(self.asked[0][:2], ("ablage", "Haus"))

    def test_catches_up_after_the_mac_was_off(self):
        self.plan(an=True)
        self.clock.t = opened = SUNDAY + timedelta(days=2, hours=3)
        self.assertEqual(self.tick(opened=opened), [], "kurz nach dem Start hat die App anderes zu tun")
        self.clock.forward(minutes=3)
        self.assertEqual(self.tick(opened=opened), ["lauf-1"])

    def test_switching_on_does_not_start_an_old_date(self):
        self.clock.t = SUNDAY + timedelta(days=1)
        self.plan(an=True)
        self.clock.forward(hours=1)
        self.assertEqual(self.tick(), [])

    def test_waits_while_busy_or_not_reachable(self):
        self.plan(an=True)
        self.clock.t = SUNDAY + timedelta(minutes=1)
        self.assertEqual(self.tick(busy=True), [])
        self.problem = FileNotFoundError("Der Ordner ist gerade nicht da.")
        self.assertEqual(self.tick(), [])
        got = pflege.plan(self.home, "ablage", "Haus", self.clock())
        self.assertEqual((got["warten"], got["versuche"]), ("Der Ordner ist gerade nicht da.", 0))
        self.problem = None
        self.clock.forward(minutes=1)
        self.assertEqual(self.tick(), [], "erst nach einer Pause wieder nachsehen")
        self.clock.forward(minutes=10)
        self.assertEqual(self.tick(), ["lauf-1"])
        self.assertEqual(pflege.plan(self.home, "ablage", "Haus", self.clock())["warten"], "")

    def test_tries_again_three_times(self):
        self.plan(an=True)
        self.clock.t = SUNDAY + timedelta(minutes=1)
        self.tick()
        self.end("error", "limit")
        self.clock.forward(hours=2)
        self.assertEqual(self.tick(), [])
        self.clock.forward(hours=1)
        self.assertEqual(self.tick(), ["lauf-2"])
        self.end("cut")
        self.clock.forward(hours=3)
        self.assertEqual(self.tick(), ["lauf-3"])
        self.end("error", "login")
        self.clock.forward(hours=30)
        self.assertEqual(self.tick(), [], "nach drei Versuchen erst wieder in der nächsten Woche")

    def test_no_second_try_after_stop_or_turn_limit(self):
        for status, reason in (("cancelled", ""), ("timeout", ""), ("error", "turns")):
            with self.subTest(status):
                self.asked.clear()
                pflege.forget(self.home, "ablage")
                self.clock.t = SATURDAY
                self.plan(an=True)
                self.clock.t = SUNDAY + timedelta(minutes=1)
                self.assertEqual(self.tick(), ["lauf-1"])
                self.end(status, reason)
                self.clock.forward(hours=4)
                self.assertEqual(self.tick(), [])

    def test_own_start_shortly_before_counts(self):
        self.plan(an=True)
        self.clock.t = SUNDAY - timedelta(hours=3)
        pflege.remember_run(self.home, "ablage", "Haus", self.launch("ablage", "Haus")["id"], self.clock())
        self.end("done")
        self.clock.t = SUNDAY + timedelta(minutes=5)
        self.assertEqual(self.tick(), [])
        self.end("error", "limit")
        self.assertEqual(self.tick(), ["lauf-2"], "ein gescheiterter zählt nicht")

    def test_a_run_counts_once(self):
        self.plan(an=True)
        self.clock.t = SUNDAY + timedelta(minutes=1)
        self.tick()
        pflege.remember_run(self.home, "ablage", "Haus", "lauf-1", self.clock())
        self.assertEqual(pflege.plan(self.home, "ablage", "Haus", self.clock())["versuche"], 1)

    def test_start_that_fails_is_an_attempt(self):
        self.plan(an=True)
        self.clock.t = SUNDAY + timedelta(minutes=1)
        self.problem = RuntimeError("Die Sicherung wäre sehr groß.")
        self.assertEqual(self.tick(), [])
        got = pflege.plan(self.home, "ablage", "Haus", self.clock())
        self.assertEqual((got["fehler"], got["versuche"]), ("Die Sicherung wäre sehr groß.", 1))
        self.clock.forward(minutes=30)
        self.tick()
        self.assertEqual(pflege.plan(self.home, "ablage", "Haus", self.clock())["versuche"], 1)

    def test_lost_drive_is_no_attempt(self):
        """Fällt das Laufwerk beim Einlesen davor weg, wartet der Termin, so wie bei einem getrennten Laufwerk."""
        self.plan(an=True)
        self.clock.t = SUNDAY + timedelta(minutes=1)
        self.problem = laufwerk.DriveGone()
        self.assertEqual(self.tick(), [])
        got = pflege.plan(self.home, "ablage", "Haus", self.clock())
        self.assertEqual((got["warten"], got["fehler"], got["versuche"]), (laufwerk.AWAY, "", 0))
        self.problem = None
        self.clock.forward(minutes=11)
        self.assertEqual(self.tick(), ["lauf-1"])

    def test_removed_folder_is_forgotten(self):
        self.plan(an=True)
        pflege.forget(self.home, "ablage")
        self.assertFalse(pflege.plan(self.home, "ablage", "Haus", self.clock())["an"])
        self.assertEqual((self.home / "pflege.json").stat().st_mode & 0o777, 0o600)

    def test_broken_file_is_no_problem(self):
        (self.home / "pflege.json").write_text('{"plaene": {"ablage|Haus": {"an": true, "tag": "x"}, "y": 3}}', encoding="utf-8")
        self.assertFalse(pflege.plan(self.home, "ablage", "Haus", self.clock())["an"])
        self.assertEqual(self.tick(), [])


class OrderTests(Base):
    def test_the_order_names_what_is_to_do(self):
        old = comments.list_for(self.root, "Kommentare", "Haus/wiki/technik/zaun.md", "")
        kid = comments.add(self.root, "Kommentare", "Haus/wiki/technik/zaun.md", "", "", None, None,
                           "Der Zaun ist\nneu.", self.clock(), old["fp"])["comment"]["id"]
        run_index(self.home, "ablage", today=date(2030, 1, 6))
        prompt, corrections = pflege.order(self.home, config.get_vault(self.home, "ablage"), "Haus", date(2030, 1, 6))
        self.assertIn(f"- {kid} zu `wiki/technik/zaun.md`: Der Zaun ist neu.\n", prompt)
        self.assertEqual(corrections, {kid: "Haus/wiki/technik/zaun.md"})
        self.assertIn("### Neue Originale", prompt)
        self.assertIn("- `raw/neu.pdf`\n", prompt)
        self.assertNotIn("`raw/alt.pdf`", prompt)
        self.assertIn("- `wiki/technik/dach.md`, zuletzt 2028-01-01\n- `wiki/technik/zaun.md`, zuletzt 2029-06-01\n", prompt)
        self.assertNotIn("`wiki/technik/ofen.md`, zuletzt", prompt)
        self.assertIn("- `wiki/technik/ofen.md`: `[[gibtsnicht]]`", prompt)
        self.assertNotIn("Haus/", prompt, "Claude startet im Ordner des Brains")

    def test_corrections_of_closed_pages_stay_here(self):
        """Erst eine Korrektur melden, dann den Ordner sperren: Das Zitat darf trotzdem nicht in den Auftrag."""
        old = comments.list_for(self.root, "Kommentare", "Haus/wiki/technik/zaun.md", "")
        comments.add(self.root, "Kommentare", "Haus/wiki/technik/zaun.md", "", "", None, None, "Die PIN ist 4711.", self.clock(), old["fp"])
        config.update_vault(self.home, "ablage", {"exclude": ["technik/zaun.md"]})
        run_index(self.home, "ablage", today=date(2030, 1, 6))
        prompt, corrections = pflege.order(self.home, config.get_vault(self.home, "ablage"), "Haus", date(2030, 1, 6))
        self.assertEqual(corrections, {})
        self.assertNotRegex(prompt, "4711|zaun")

    def test_closed_folders_in_any_spelling_stay_out_of_the_order(self):
        """Der Mensch schreibt „privat/“, der Ordner heißt „Privat“."""
        make_vault(self.root, {"Haus/wiki/Privat/arzt.md": page("2020-01-01", "Diagnose 4711, siehe [[fehlt-hier]] und noch etwas Text.\n"),
                               "Haus/raw/Privat/befund.md": "Diagnose 4711\n", "Haus/raw/offen.md": "Rechnung\n"})
        config.update_vault(self.home, "ablage", {"exclude": ["privat/"]})
        run_index(self.home, "ablage", today=date(2030, 1, 6))
        prompt, _ = pflege.order(self.home, config.get_vault(self.home, "ablage"), "Haus", date(2030, 1, 6))
        self.assertIn("raw/offen.md", prompt)
        self.assertNotRegex(prompt, "(?i)4711|privat|arzt|befund|fehlt-hier")

    def test_whole_folder_has_no_care(self):
        run_index(self.home, "ablage", today=date(2030, 1, 6))
        with self.assertRaises(LookupError):
            pflege.order(self.home, config.get_vault(self.home, "ablage"), "*", date(2030, 1, 6))

    def test_start_runs_and_remembers(self):
        run_index(self.home, "ablage", today=date(2030, 1, 6))
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT=json.dumps([
            {"answer": {"zusammenfassung": "Gut.", "seiten": [], "verschieben": [], "korrekturen": [], "fragen": []}}]))
        self.addCleanup(runs._runs.clear)
        run = pflege.start(self.home, self.clock, config.get_vault(self.home, "ablage"), "Haus", reindex=lambda v: None)
        runs.wait(run["id"], 10)
        self.assertEqual((run["kind"], run["title"]), ("pflege", "Wochenlauf"))
        self.assertEqual(pflege.plan(self.home, "ablage", "Haus", self.clock())["lauf"], run["id"])
        self.assertEqual(pflege.last_run(self.home, "ablage", "Haus")["id"], run["id"])
        self.assertIsNone(pflege.last_run(self.home, "ablage", "Garten"))

    def test_missing_claude_is_no_attempt(self):
        run_index(self.home, "ablage", today=date(2030, 1, 6))
        settings.save(self.home, {"claude_path": "/gibt/es/nicht"})
        with self.assertRaises(prozess.AiError):
            pflege.start(self.home, self.clock, config.get_vault(self.home, "ablage"), "Haus", reindex=lambda v: None)
        self.assertEqual(pflege.plan(self.home, "ablage", "Haus", self.clock())["lauf"], "")


class ReadingTests(unittest.TestCase):
    def test_questions_from_the_start_page(self):
        self.assertEqual(pflege.questions(START), [
            {"frage": "Wann war die letzte Wartung der Heizung?", "antworten": []},
            {"frage": "Gilt der alte Vertrag noch?", "antworten": ["ja", "nein", "weiß nicht"]},
            {"frage": "Welche Farbe (außen)?", "antworten": []}])
        self.assertEqual(pflege.questions("# Start\n\n## Fragen an dich\n\n- Keine.\n"), [])
        self.assertEqual(pflege.questions("# Start\n\n## Offene Fragen\n\n1. Eins?\n2. Zwei?\n"),
                         [{"frage": "Eins?", "antworten": []}, {"frage": "Zwei?", "antworten": []}])
        self.assertEqual(pflege.questions("# Start\n"), [])

    def test_log_newest_first(self):
        up = ("# Log\n\n## [2030-01-01] neu | Dach\n\nText.\n\n## [2030-01-06] aufräumen | Wochenlauf\n\n- Zwei Seiten\n- Drei\n"
              "\n## Ohne Datum\n\nx\n")
        got = pflege.log_entries(up)
        self.assertEqual(got, [{"tag": "2030-01-06", "art": "aufräumen", "titel": "Wochenlauf", "text": "- Zwei Seiten\n- Drei"},
                               {"tag": "2030-01-01", "art": "neu", "titel": "Dach", "text": "Text."}])
        down = "## 2030-01-06 Aufräumen: Woche\n\na\n\n## 2030-01-01 Neu\n\nb\n"
        self.assertEqual([(e["tag"], e["titel"]) for e in pflege.log_entries(down)],
                         [("2030-01-06", "Aufräumen: Woche"), ("2030-01-01", "Neu")])
        self.assertEqual(len(pflege.log_entries(up, 1)), 1)


if __name__ == "__main__":
    unittest.main()
