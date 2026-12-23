"""Hintergrund-Läufe: Claude Code unsichtbar ausführen, mitlesen, abbrechen, aufheben. Ersatzprogramm, feste Uhr."""
import json
import os
import select
import subprocess
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tests.helpers import Clock, make_vault
from tests.test_claude_code import FakeEnv, make_fake
from thebrain import claude_code, runs

NOW = datetime(2030, 1, 2, 9, 5, 0)
SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}}


class CommandTests(unittest.TestCase):
    BASE = ["--output-format", "stream-json", "--verbose", "--include-partial-messages", "--permission-prompts", "none",
            "--strict-mcp-config", "--disable-slash-commands"]

    def test_exact_arguments_per_level(self):
        self.assertEqual(runs.args("lesen"), self.BASE + ["--tools", "Read,Glob,Grep", "--permission-mode", "manual"])
        self.assertEqual(runs.args("bearbeiten"),
                         self.BASE + ["--tools", "Read,Glob,Grep,Edit,Write", "--permission-mode", "acceptEdits"])

    def test_options(self):
        got = runs.args("bearbeiten", resume="abc-123", model="haiku", max_turns=40, schema=SCHEMA,
                        protect=["/raw/**", "/AGENTS.md"], hide=["/**/Privat/**"])
        self.assertEqual(got[len(runs.args("bearbeiten")):],
                         ["--resume", "abc-123", "--model", "haiku", "--max-turns", "40",
                          "--json-schema", json.dumps(SCHEMA, separators=(",", ":")),
                          "--disallowedTools", "Edit(/raw/**)", "Edit(/AGENTS.md)", "Read(/**/Privat/**)"])

    def test_bad_values_are_refused(self):
        for kw in ({"level": "befehle"}, {"level": "lesen", "resume": "--dangerously-skip-permissions"},
                   {"level": "lesen", "model": "--x"}, {"level": "lesen", "protect": ["/a)b"]}, {"level": "lesen", "hide": ["raw/**"]}):
            with self.assertRaises(ValueError, msg=kw):
                runs.args(**kw)

    def test_never_skips_permissions(self):
        for level in runs.PERMISSIONS:
            cmd = runs.args(level, resume="s-1", model="sonnet", max_turns=3, schema=SCHEMA, protect=["/raw/**"])
            joined = " ".join(cmd)
            for bad in ("--dangerously-skip-permissions", "bypassPermissions", "--allowedTools", "--bare", "Bash",
                        "WebFetch", "WebSearch"):
                self.assertNotIn(bad, joined)
            self.assertEqual(cmd[cmd.index("--permission-prompts") + 1], "none")
            self.assertEqual(cmd.count("--permission-mode"), 1)


class RunBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Brain", {"wiki/dach.md": "# Dach\nalt\n", "wiki/haus/ofen.md": "# Ofen\n"})
        self.claude = make_fake(base)
        self.log = base / "log.jsonl"
        self.clock = Clock(NOW)
        FakeEnv(self, FAKE_CLAUDE_LOG=str(self.log), FAKE_CLAUDE_MODE="stream")
        self.addCleanup(self.restart)

    def restart(self):
        """Wie ein neuer Start der App: Es läuft nichts mehr, und der Speicher ist leer."""
        runs.stop_all(10)
        runs._runs.clear()

    def script(self, *steps):
        FakeEnv(self, FAKE_CLAUDE_MODE="script", FAKE_CLAUDE_SCRIPT=json.dumps(list(steps)))

    def start(self, prompt="Räum auf", **kw):
        kw = {"vault": "v1", "folder": self.root, "title": "Mein Auftrag", "level": "bearbeiten", "kind": "pflege", **kw}
        return runs.start(self.home, self.clock, self.claude, prompt=prompt, **kw)

    def finished(self, prompt="Räum auf", **kw):
        run = self.start(prompt, **kw)["id"]
        runs.wait(run, 20)
        return runs.status(self.home, run)

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()]


class RunTests(RunBase):
    def test_the_mac_stays_awake_meanwhile(self):
        with patch.object(runs.claude_code, "keep_awake") as awake:
            run = self.start()["id"]
        awake.assert_called_once_with(runs._runs[run].proc.pid)

    def test_events_and_summary(self):
        st = self.finished(brain="Haus", meta={"x": 1})
        self.assertEqual((st["status"], st["session"], st["result"], st["title"]),
                         ("done", "sitzung-1", "Fertig.", "Mein Auftrag"))
        self.assertEqual((st["vault"], st["brain"], st["kind"], st["level"], st["meta"]),
                         ("v1", "Haus", "pflege", "bearbeiten", {"x": 1}))
        kinds = [e["kind"] for e in st["events"]]
        self.assertEqual(kinds, ["text", "tool", "text", "result"])
        self.assertEqual(st["next"], 4)
        self.assertEqual(runs.status(self.home, st["id"], since=4)["events"], [])
        call = self.calls()[0]
        self.assertTrue(call["stdin"].startswith("Räum auf"))
        self.assertNotIn("Räum auf", " ".join(call["argv"]))  # der Auftrag steht nie in der Befehlszeile
        self.assertEqual(call["argv"], ["-p", *runs.args("bearbeiten")])
        self.assertEqual(Path(call["cwd"]).resolve(), self.root.resolve())
        self.assertFalse(call["token"])
        self.assertEqual(runs.active(), [])

    def test_read_and_changed_pages(self):
        self.script({"read": "wiki/dach.md"}, {"search": "Ofen"}, {"read": "wiki/haus/ofen.md"}, {"read": "wiki/dach.md"},
                    {"write": ["wiki/dach.md", "# Dach\nneu\n"]}, {"write": ["wiki/neu.md", "# Neu\n"]}, {"say": "Fertig."})
        st = self.finished()
        self.assertEqual(st["read"], ["wiki/dach.md", "wiki/haus/ofen.md"])
        self.assertEqual(st["changed"], ["wiki/dach.md", "wiki/neu.md"])

    def test_answer_after_the_schema(self):
        self.script({"say": "Ich prüfe."}, {"answer": {"a": 7}})
        st = self.finished(schema=SCHEMA)
        self.assertEqual((st["status"], st["answer"]), ("done", {"a": 7}))

    def test_text_while_it_is_written(self):
        """Der entstehende Text ist sofort zu sehen; war es nur eine Bemerkung vor einem Werkzeug, verschwindet er."""
        self.script({"say": "Ich lese nach."}, {"read": "wiki/dach.md"}, {"say_part": "Das Dach ist"}, {"hang": True})
        run = self.start(kind="frage", level="lesen")["id"]
        st, seen = {}, []
        for _ in range(50):  # wartet jeweils auf die nächste Neuigkeit
            st = runs.status(self.home, run, seen=st.get("version"), wait_s=10)
            seen.append(st["partial"])
            if st["partial"] == "Das Dach ist":
                break
        self.assertEqual(st["partial"], "Das Dach ist", seen)
        self.assertEqual([e["kind"] for e in st["events"]], ["text", "tool"])

    def test_noisy_stderr_does_not_block_the_run(self):
        """Mehr Warnungen, als in die Röhre passen: Der Lauf muss trotzdem fertig werden."""
        FakeEnv(self, FAKE_CLAUDE_STDERR="300000")
        self.assertEqual(self.finished()["status"], "done")

    def test_error_shows_the_end_of_stderr(self):
        FakeEnv(self, FAKE_CLAUDE_STDERR="300000", FAKE_CLAUDE_MODE="garbage")
        st = self.finished()
        self.assertEqual(st["status"], "error")
        self.assertIn("ohne Ergebnis", st["error"])
        self.assertIn("Warnung: Beispiel", st["error"])
        self.assertLess(len(st["error"]), 400)

    def test_known_errors_say_what_to_do(self):
        self.script({"fail": ["success", "Not logged in · Please run /login"]})
        st = self.finished()
        self.assertEqual((st["status"], st["reason"]), ("error", "login"))
        self.assertIn("Terminal", st["error"])
        self.clock.forward(minutes=1)
        self.script({"fail": ["error_max_turns", "Reached maximum number of turns (3)"]})
        st = self.finished()
        self.assertEqual((st["status"], st["reason"]), ("error", "turns"))

    def test_denials_are_listed(self):
        self.assertEqual(self.finished()["denials"], [{"tool": "Bash", "target": "ls"}])

    def test_mode_is_checked(self):
        """„manual“ meldet Claude Code als „default“, das ist dasselbe. Alles andere ist einen Hinweis wert."""
        self.script({"say": "Fertig."})
        self.assertEqual([e for e in self.finished(level="lesen")["events"] if e["kind"] == "note"], [])
        self.clock.forward(minutes=1)
        FakeEnv(self, FAKE_CLAUDE_MODE="stream")  # meldet acceptEdits
        notes = [e for e in self.finished(level="lesen")["events"] if e["kind"] == "note"]
        self.assertEqual(len(notes), 1)
        self.assertIn("acceptEdits", notes[0]["text"])


class SlotTests(RunBase):
    def test_one_job_and_one_question_at_a_time(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang")
        job = self.start()["id"]
        with self.assertRaises(runs.RunBusy):
            self.start(kind="eingang")
        ask = self.start(kind="frage", level="lesen")["id"]
        with self.assertRaises(runs.RunBusy):
            self.start(kind="frage", level="lesen")
        self.assertEqual({r.id for r in runs.active()}, {job, ask})
        self.assertTrue(runs.busy("arbeit"))
        self.assertTrue(runs.cancel(job, grace=0.5))
        runs.wait(job, 20)
        self.assertFalse(runs.busy("arbeit"))
        self.assertTrue(runs.busy("frage"))

    def test_before_runs_first_and_its_failure_starts_nothing(self):
        order = []

        def before():
            order.append("sicherung")
            self.assertFalse(self.log.exists())
            return "b1"
        self.assertEqual(self.finished(before=before)["backup"], "b1")
        self.assertEqual(order, ["sicherung"])

        def boom():
            raise OSError("voll")
        with self.assertRaises(OSError):
            self.start(before=boom)
        self.assertEqual(len(self.calls()), 1)
        self.assertFalse(runs.busy("arbeit"))

    def test_after_ends_before_the_next_job_may_start(self):
        seen = []

        def after(run):
            seen.append((run.status, runs.busy("arbeit")))
            run.meta["geprüft"] = True
        st = self.finished(after=after)
        self.assertEqual(seen, [("done", True)])
        self.assertEqual((st["status"], st["meta"]), ("done", {"geprüft": True}))
        self.assertFalse(runs.busy("arbeit"))

    def test_result_survives_the_end_of_the_app_during_after(self):
        """Claude ist fertig, die App prüft noch. Endet sie dabei, ist der Lauf nicht „abgebrochen“."""
        seen = []

        def after(run):
            seen.append(json.loads((self.home / "laeufe" / f"{run.id}.json").read_text(encoding="utf-8")))
            seen.append(runs._load(self.home / "laeufe" / f"{run.id}.json"))
            raise SystemExit   # hier ist Schluss: Der Faden endet, und nichts wird mehr gespeichert
        self.script({"write": ["wiki/dach.md", "# Dach\n"]}, {"say": "Fertig."})
        run = self.start(after=after)["id"]
        self.addCleanup(runs._active.clear)
        runs.wait(run, 10)
        self.assertEqual([(s["status"], s["checking"], s["result"], s["changed"]) for s in seen],
                         [("done", True, "Fertig.", ["wiki/dach.md"]), ("done", False, "Fertig.", ["wiki/dach.md"])])

    def test_failure_in_after_is_reported(self):
        def after(run):
            raise OSError("Ordner weg")
        st = self.finished(after=after)
        self.assertEqual(st["status"], "error")
        self.assertIn("Ordner weg", st["error"])
        self.assertFalse(runs.busy("arbeit"))

    def test_running_shows_while_after_is_working(self):
        """Solange die Nachprüfung läuft, gilt der Lauf noch nicht als fertig."""
        gate, inside = threading.Event(), threading.Event()

        def after(run):
            inside.set()
            gate.wait(10)
        run = self.start(after=after)["id"]
        self.assertTrue(inside.wait(10))
        self.assertEqual(runs.status(self.home, run)["status"], "running")
        gate.set()
        runs.wait(run, 10)
        self.assertEqual(runs.status(self.home, run)["status"], "done")


class StopTests(RunBase):
    def test_cancel_ends_the_whole_group(self):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang", FAKE_CLAUDE_HOLD_FD=str(w))
        run = self.start(popen=lambda cmd, **kw: subprocess.Popen(cmd, pass_fds=(w,), **kw))["id"]
        os.close(w)
        self.assertTrue(runs.cancel(run, grace=0.5))
        runs.wait(run, 20)
        self.assertEqual(runs.status(self.home, run)["status"], "cancelled")
        # auch das Enkelkind ist beendet: Die Röhre meldet Dateiende, statt zu blockieren
        ready, _, _ = select.select([r], [], [], 10)
        self.assertEqual(ready, [r])
        self.assertEqual(os.read(r, 1), b"")
        self.assertFalse(runs.cancel(run))  # schon beendet

    def test_time_limit(self):
        """Es zählt, wie lange der Mac wach war. Mit zugeklapptem Deckel arbeitet Claude nicht weiter."""
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang")
        awake = [1000.0]
        self.enterContext(patch.object(runs, "awake", lambda: awake[0]))
        run = self.start(minutes=30)["id"]
        awake[0] += 29 * 60
        self.clock.t = NOW + timedelta(hours=12)
        runs.tick()
        self.assertEqual([r.id for r in runs.active()], [run])
        awake[0] += 2 * 60
        runs.tick()
        runs.wait(run, 20)
        st = runs.status(self.home, run)
        self.assertEqual((st["status"], st["duration_s"]), ("timeout", 31 * 60), "auch die Dauer ohne Ruhezustand")


class HistoryTests(RunBase):
    def test_nothing_is_visible_before_it_is_in_the_log(self):
        """Sonst fehlt nach einem harten Ende etwas, was schon zu sehen war."""
        real, early = runs._write_private, []

        def write(path, text, append=False):
            if append and json.loads(text)["kind"] == "tool":
                early.extend(r["changed"] for r in runs.list_runs(self.home))
            return real(path, text, append)

        self.script({"write": ["neu.md", "x"]}, {"say": "Fertig."})
        with patch.object(runs, "_write_private", write):
            run = self.finished()
        self.assertEqual((early, run["changed"]), ([[]], ["neu.md"]))

    def test_log_is_private_and_outside_the_folder(self):
        st = self.finished()
        d = self.home / "laeufe"
        self.assertEqual(oct(d.stat().st_mode & 0o777), "0o700")
        for ext in (".json", ".jsonl"):
            p = d / (st["id"] + ext)
            self.assertEqual(oct(p.stat().st_mode & 0o777), "0o600")
        self.assertEqual([p.name for p in self.root.rglob("*") if p.suffix in (".jsonl", ".json")], [])
        self.restart()  # neuer Start der App: aus dem Protokoll lesbar
        again = runs.status(self.home, st["id"])
        self.assertEqual((again["status"], len(again["events"])), ("done", 4))
        with self.assertRaises(LookupError):
            runs.status(self.home, "../../etc")

    def test_run_cut_off_by_the_end_of_the_app(self):
        """Schon beim Start steht der Lauf im Protokoll. Endet die App mittendrin, ist er danach „abgebrochen“
        und lässt sich über seine Sicherung zurücknehmen."""
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang")
        run = self.start(before=lambda: "b1")["id"]
        copy = (self.home / "laeufe" / f"{run}.json").read_text(encoding="utf-8")
        self.restart()
        (self.home / "laeufe" / f"{run}.json").write_text(copy, encoding="utf-8")
        st = runs.status(self.home, run)
        self.assertEqual((st["status"], st["backup"]), ("cut", "b1"))
        self.assertIn("beendet", st["error"])
        self.assertEqual(runs.list_runs(self.home)[0]["status"], "cut")

    def test_cut_run_still_knows_what_claude_touched(self):
        """Die Zusammenfassung stammt vom Start. Was danach geschah, steht im Protokoll der Ereignisse."""
        self.script({"read": "wiki/haus/ofen.md"}, {"write": ["wiki/dach.md", "# Dach\n"]}, {"write": ["wiki/neu.md", "# Neu\n"]}, {"hang": True})
        run = self.start()["id"]
        while len(runs.status(self.home, run, seen=0, wait_s=5)["changed"]) < 2:
            pass
        d = self.home / "laeufe"
        saved = {p: p.read_bytes() for p in d.glob(f"{run}.*")}
        self.restart()
        for p, data in saved.items():
            p.write_bytes(data)
        end = NOW + timedelta(minutes=7)
        os.utime(d / f"{run}.jsonl", (end.timestamp(), end.timestamp()))
        st = runs.status(self.home, run)
        self.assertEqual((st["status"], st["read"], st["changed"]), ("cut", ["wiki/haus/ofen.md"], ["wiki/dach.md", "wiki/neu.md"]))
        self.assertEqual((st["ended"], st["duration_s"]), (end.isoformat(timespec="seconds"), 420))

    def test_failed_start_leaves_no_trace(self):
        def broken(*args, **kw):
            raise OSError(8, "Exec format error")
        with self.assertRaisesRegex(claude_code.ClaudeCodeError, "ließ sich nicht starten"):
            self.start(popen=broken)
        self.assertEqual(runs.list_runs(self.home), [])
        self.assertFalse(runs.busy("arbeit"))

    def test_keeps_the_newest_of_each_kind(self):
        for k in range(35):
            t = NOW + timedelta(minutes=k)
            for tail in ("abcdef", "abcdef-f"):
                rid = f"{t:%Y%m%d-%H%M%S}-{tail}"
                runs._save(self.home, {"id": rid, "status": "done", "vault": "v1", "result": "x", "kind": "pflege"})
                (self.home / "laeufe" / f"{rid}.jsonl").write_text("{}\n")
        listed = runs.list_runs(self.home)
        self.assertEqual(len(listed), runs.KEEP["arbeit"] + runs.KEEP["frage"])
        self.assertNotIn("result", listed[0])
        self.assertEqual(listed[0]["id"][:15], f"{NOW + timedelta(minutes=34):%Y%m%d-%H%M%S}")
        self.assertEqual(len(list((self.home / "laeufe").glob("*.jsonl"))), len(listed))

    def test_runs_of_older_versions_stay_out(self):
        """0.10.1 legte seine Läufe in denselben Ordner, ohne Art und ohne Brain. Sie bleiben liegen, gehören aber nicht dazu."""
        old = "20291231-080000-abcdef"
        rec = {"id": old, "status": "done", "vault": "v1", "title": "Brain pflegen", "level": "bearbeiten", "folder_rel": "Haus",
               "started": "2029-12-31T08:00:00", "changed": ["wiki/a.md"], "meta": {}}
        (self.home / "laeufe").mkdir(parents=True)
        (self.home / "laeufe" / f"{old}.json").write_text(json.dumps(rec), encoding="utf-8")
        run = self.finished()
        self.assertEqual([r["id"] for r in runs.list_runs(self.home)], [run["id"]])
        with self.assertRaises(LookupError):
            runs.get(self.home, old)
        self.assertTrue((self.home / "laeufe" / f"{old}.json").is_file())

    def test_meta_can_change_later(self):
        st = self.finished(meta={"a": 1})
        runs.set_meta(self.home, st["id"], rückgängig=True)
        self.restart()
        self.assertEqual(runs.status(self.home, st["id"])["meta"], {"a": 1, "rückgängig": True})
        runs.set_meta(self.home, st["id"], b=2, a=None)
        self.assertEqual(runs.status(self.home, st["id"])["meta"], {"a": None, "b": 2, "rückgängig": True})


if __name__ == "__main__":
    unittest.main()
