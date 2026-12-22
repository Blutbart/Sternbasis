import json
import os
import select
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tests.helpers import make_vault
from tests.test_claude_code import FakeEnv, make_fake
from thebrain import api, backup, plans, runs, settings

NOW = datetime(2030, 1, 2, 9, 5, 0)


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class CommandTests(unittest.TestCase):
    def test_command_per_level_exact(self):
        base = ["/x/claude", "-p", "--output-format", "stream-json", "--verbose", "--permission-prompts", "none"]
        self.assertEqual(runs.command("/x/claude", "lesen"),
                         base + ["--tools", "Read,Glob,Grep", "--permission-mode", "manual"])
        self.assertEqual(runs.command("/x/claude", "bearbeiten"),
                         base + ["--tools", "Read,Glob,Grep,Edit,Write", "--permission-mode", "acceptEdits"])
        self.assertEqual(runs.command("/x/claude", "befehle"),
                         base + ["--tools", "Read,Glob,Grep,Edit,Write,Bash", "--permission-mode", "auto"])
        self.assertEqual(runs.command("/x/claude", "lesen", resume="abc-123")[-2:], ["--resume", "abc-123"])
        with self.assertRaises(ValueError):
            runs.command("/x/claude", "alles")
        with self.assertRaises(ValueError):
            runs.command("/x/claude", "lesen", resume="--dangerously-skip-permissions")

    def test_never_skip_permissions(self):
        for level in runs.PERMISSIONS:
            for resume in (None, "s-1"):
                cmd = runs.command("/x/claude", level, resume)
                joined = " ".join(cmd)
                self.assertNotIn("--dangerously-skip-permissions", cmd)
                self.assertNotIn("bypassPermissions", joined)
                self.assertNotIn("--allowedTools", cmd)
                self.assertNotIn("--bare", cmd)
                for web in ("WebFetch", "WebSearch"):
                    self.assertNotIn(web, joined)
                self.assertEqual(cmd[cmd.index("--permission-prompts") + 1], "none")
                self.assertEqual(cmd.count("--permission-mode"), 1)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Tresor", {"Notiz.md": "# Notiz\nalt\n", "Projekte/P/STATUS.md": "# S\n"})
        self.claude = make_fake(base)
        self.log = base / "log.jsonl"
        self.clock = Clock()
        FakeEnv(self, FAKE_CLAUDE_LOG=str(self.log), FAKE_CLAUDE_MODE="stream")
        runs._runs.clear()
        runs._active = None
        self.addCleanup(self._stop)

    def _stop(self):
        run = runs.active()
        if run is not None:
            runs.cancel(run.id, grace=0.5)
            runs.wait(run.id, 10)
        runs._runs.clear()
        runs._active = None

    def start(self, level="bearbeiten", prompt="Räum auf", **kw):
        return runs.start(self.home, "v1", self.root, "", "Mein Auftrag", prompt, level, self.clock, self.claude, **kw)

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()]

    def test_run_events_and_summary(self):
        res = self.start()
        runs.wait(res["run"], 20)
        st = runs.status(self.home, res["run"])
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(st["session"], "sitzung-1")
        self.assertEqual(st["result"], "Fertig.")
        self.assertEqual(st["title"], "Mein Auftrag")
        self.assertEqual(st["level_label"], "Notizen bearbeiten")
        kinds = [e["kind"] for e in st["events"]]
        self.assertIn("text", kinds)
        self.assertIn({"kind": "tool", "name": "Read", "target": "Notiz.md"},
                      [{k: e[k] for k in ("kind", "name", "target")} for e in st["events"] if e["kind"] == "tool"])
        self.assertEqual(kinds[-1], "result")
        self.assertEqual(st["next"], len(st["events"]))
        # nur Neues ab since
        self.assertEqual(runs.status(self.home, res["run"], since=st["next"])["events"], [])
        call = self.calls()[0]
        self.assertTrue(call["stdin"].startswith("Räum auf"))
        self.assertIn("Offene Fragen", call["stdin"])        # Hinweis V13
        self.assertNotIn("Räum auf", " ".join(call["argv"]))  # Auftrag nie in der Befehlszeile
        self.assertEqual(call["argv"], ["-p", *runs.args("bearbeiten")])
        self.assertEqual(Path(call["cwd"]).resolve(), self.root.resolve())
        self.assertFalse(call["token"])
        self.assertIsNone(runs.active())

    def test_noisy_stderr_does_not_block_the_run(self):
        """Mehr Warnungen, als in die Röhre passen: Der Lauf muss trotzdem fertig werden."""
        FakeEnv(self, FAKE_CLAUDE_STDERR="300000")
        run_id = self.start()["run"]
        runs.wait(run_id, 10)
        self.assertEqual(runs.status(self.home, run_id)["status"], "done")

    def test_error_shows_end_of_stderr(self):
        FakeEnv(self, FAKE_CLAUDE_STDERR="300000", FAKE_CLAUDE_MODE="garbage")
        run_id = self.start()["run"]
        runs.wait(run_id, 10)
        s = runs.status(self.home, run_id)
        self.assertEqual(s["status"], "error")
        self.assertIn("Warnung: Beispiel", s["error"])
        self.assertLess(len(s["error"]), 400)

    def test_run_tracks_changed_files(self):
        FakeEnv(self, FAKE_CLAUDE_WRITE="Notiz.md")
        res = self.start()
        runs.wait(res["run"], 20)
        st = runs.status(self.home, res["run"])
        self.assertEqual(st["changed"], ["Notiz.md"])
        self.assertIn("Geändert von Claude.", (self.root / "Notiz.md").read_text())

    def test_run_denials_listed(self):
        res = self.start()
        runs.wait(res["run"], 20)
        self.assertEqual(runs.status(self.home, res["run"])["denials"], [{"tool": "Bash", "target": "ls"}])

    def test_mode_mismatch_note(self):
        # Ersatz meldet acceptEdits; bei „befehle“ erwartet die App auto → Hinweis im Verlauf
        res = self.start(level="befehle")
        runs.wait(res["run"], 20)
        notes = [e for e in runs.status(self.home, res["run"])["events"] if e["kind"] == "note"]
        self.assertEqual(len(notes), 1)
        self.assertIn("auto", notes[0]["text"])

    def test_second_run_rejected(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang")
        res = self.start()
        with self.assertRaises(runs.RunBusy):
            self.start(level="lesen")
        self.assertEqual(runs.active().id, res["run"])
        self.assertEqual(list(runs._runs), [res["run"]])

    def test_cancel_kills_group(self):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang", FAKE_CLAUDE_HOLD_FD=str(w))
        import subprocess

        def popen(cmd, **pk):
            return subprocess.Popen(cmd, pass_fds=(w,), **pk)
        res = self.start(popen=popen)
        os.close(w)
        self.assertTrue(runs.cancel(res["run"], grace=0.5))
        runs.wait(res["run"], 20)
        st = runs.status(self.home, res["run"])
        self.assertEqual(st["status"], "cancelled")
        self.assertIsNone(runs.active())
        # Enkel ist mit beendet: die Röhre meldet Dateiende statt zu blockieren
        ready, _, _ = select.select([r], [], [], 10)
        self.assertEqual(ready, [r])
        self.assertEqual(os.read(r, 1), b"")
        self.assertFalse(runs.cancel(res["run"]))  # schon beendet

    def test_max_duration_with_fixed_clock(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang")
        res = self.start()
        self.clock.t = NOW + timedelta(minutes=29)
        runs.tick(self.clock, 30)
        self.assertEqual(runs.active().id, res["run"])
        self.clock.t = NOW + timedelta(minutes=31)
        runs.tick(self.clock, 30)
        runs.wait(res["run"], 20)
        st = runs.status(self.home, res["run"])
        self.assertEqual(st["status"], "timeout")
        self.assertEqual(st["duration_s"], 31 * 60)

    def test_error_without_result(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="garbage")
        res = self.start()
        runs.wait(res["run"], 20)
        st = runs.status(self.home, res["run"])
        self.assertEqual(st["status"], "error")
        self.assertIn("ohne Ergebnis", st["error"])

    def test_before_runs_first_and_failure_starts_nothing(self):
        order = []

        def before():
            order.append("sicherung")
            self.assertFalse(self.log.exists())
            return {"backup": "b1"}
        res = self.start(before=before)
        runs.wait(res["run"], 20)
        self.assertEqual(order, ["sicherung"])
        self.assertEqual(res["backup"], "b1")

        def boom():
            raise backup.BackupTooLarge(10, 10)
        with self.assertRaises(backup.BackupTooLarge):
            self.start(before=boom)
        self.assertEqual(len(self.calls()), 1)
        self.assertIsNone(runs.active())

    def test_run_log_outside_vault_0600(self):
        res = self.start()
        runs.wait(res["run"], 20)
        d = self.home / "laeufe"
        self.assertEqual(oct(d.stat().st_mode & 0o777), "0o700")
        for ext in (".json", ".jsonl"):
            p = d / (res["run"] + ext)
            self.assertTrue(p.is_file(), p)
            self.assertEqual(oct(p.stat().st_mode & 0o777), "0o600")
        found = [p for p in self.root.rglob("*") if p.suffix in (".jsonl", ".json") or p.name == "laeufe"]
        self.assertEqual(found, [])
        # nach einem Neustart des Kerns aus dem Protokoll lesbar
        runs._runs.clear()
        st = runs.status(self.home, res["run"])
        self.assertEqual(st["status"], "done")
        self.assertTrue(st["events"])
        with self.assertRaises(LookupError):
            runs.status(self.home, "../../etc")

    def test_runs_keep_20(self):
        for k in range(23):
            t = NOW + timedelta(minutes=k)
            rid = f"{t:%Y%m%d-%H%M%S}-abcdef"
            runs._save_summary(self.home, {"id": rid, "status": "done", "started": t.isoformat(), "result": "x"})
            (self.home / "laeufe" / f"{rid}.jsonl").write_text("{}\n")
        listed = runs.list_runs(self.home)
        self.assertEqual(len(listed), 20)
        self.assertEqual(listed[0]["id"], f"{NOW + timedelta(minutes=22):%Y%m%d-%H%M%S}-abcdef")
        self.assertNotIn("result", listed[0])
        self.assertEqual(len(list((self.home / "laeufe").glob("*.json"))), 20)
        self.assertEqual(len(list((self.home / "laeufe").glob("*.jsonl"))), 20)


class RunApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Tresor", {"Notiz.md": "# Notiz\nalt\n"})
        self.vid = api.add_vault(self.home, str(self.root), catalog=False)["id"]
        self.claude = make_fake(base)
        settings.save(self.home, {"claude_path": self.claude})
        self.log = base / "log.jsonl"
        self.clock = Clock()
        FakeEnv(self, FAKE_CLAUDE_LOG=str(self.log), FAKE_CLAUDE_MODE="stream")
        v = api._vault(self.home, self.vid)
        plans.create_plan(self.root, v, "Plan A", NOW)
        runs._runs.clear()
        runs._active = None
        self.addCleanup(RunTests._stop, self)

    def handoff(self, **body):
        b = {"prompt": "Los", "target": "vault", "mode": "background", "level": "bearbeiten"}
        b.update(body)
        return api.plan_handoff(self.home, self.vid, "Plan A", b, clock=self.clock)

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()]

    def test_handoff_background_backs_up_first(self):
        FakeEnv(self, FAKE_CLAUDE_WRITE="Notiz.md")
        res = self.handoff()
        self.assertEqual(res["mode"], "background")
        runs.wait(res["run"], 20)
        bs = backup.list_backups(self.home, self.vid)
        self.assertEqual(len(bs), 1)
        self.assertEqual(res["backup"], bs[0]["id"])
        self.assertIn("Plan A", bs[0]["reason"])
        saved = backup.backup_dir(self.home, self.vid, bs[0]["id"]) / "dateien" / "Notiz.md"
        self.assertEqual(saved.read_text(), "# Notiz\nalt\n")             # Stand vor dem Lauf
        self.assertIn("Geändert von Claude.", (self.root / "Notiz.md").read_text())
        st = api.run_status(self.home, res["run"], "0")
        self.assertEqual((st["status"], st["title"], st["vault"]), ("done", "Plan A", self.vid))
        # Wahl wird gemerkt
        s = settings.load(self.home)
        self.assertEqual((s["handoff_mode"], s["handoff_level"]), ("background", "bearbeiten"))

    def test_handoff_background_rejects_bad_level_and_busy(self):
        with self.assertRaises(api.ApiError) as e:
            self.handoff(level="alles")
        self.assertEqual(e.exception.status, 400)
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang")
        self.handoff(skip_backup=True)
        with self.assertRaises(api.ApiError) as e:
            self.handoff(skip_backup=True)
        self.assertEqual(e.exception.status, 409)
        self.assertEqual(api.runs_active(self.home)["run"]["title"], "Plan A")

    def test_handoff_background_without_claude(self):
        settings.save(self.home, {"claude_path": str(Path(self.tmp.name) / "fehlt")})
        with self.assertRaises(api.ApiError) as e:
            self.handoff()
        self.assertEqual(e.exception.status, 409)
        self.assertEqual(backup.list_backups(self.home, self.vid), [])

    def test_reply_uses_resume(self):
        first = self.handoff(level="lesen")
        runs.wait(first["run"], 20)
        with self.assertRaises(api.ApiError) as e:
            api.run_reply(self.home, first["run"], {"text": "  "}, clock=self.clock)
        self.assertEqual(e.exception.status, 400)
        self.clock.t = NOW + timedelta(minutes=1)
        res = api.run_reply(self.home, first["run"], {"text": "Ja, bitte."}, clock=self.clock)
        runs.wait(res["run"], 20)
        self.assertNotEqual(res["run"], first["run"])
        call = self.calls()[-1]
        self.assertEqual(call["argv"], ["-p", *runs.args("lesen", resume="sitzung-1")])  # gleiche Rechte
        self.assertTrue(call["stdin"].startswith("Ja, bitte."))
        self.assertEqual(len(backup.list_backups(self.home, self.vid)), 2)        # neue Sicherung
        st = api.run_status(self.home, res["run"], "0")
        self.assertEqual(st["resume_of"], "sitzung-1")

    def test_reply_while_running_rejected(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="stream_hang")
        res = self.handoff(skip_backup=True)
        with self.assertRaises(api.ApiError) as e:
            api.run_reply(self.home, res["run"], {"text": "Noch was"}, clock=self.clock)
        self.assertEqual(e.exception.status, 409)
        self.assertTrue(api.run_cancel(self.home, res["run"])["ok"])
        runs.wait(res["run"], 20)
        self.assertEqual(api.run_status(self.home, res["run"], "0")["status"], "cancelled")
        self.assertIsNone(api.runs_active(self.home)["run"])

    def test_terminal_resumes_session(self):
        first = self.handoff()
        runs.wait(first["run"], 20)
        calls = []
        res = api.run_terminal(self.home, first["run"], calls.append)
        self.assertEqual(calls[0][:3], ["/usr/bin/open", "-a", "Terminal"])
        script = Path(calls[0][3]).read_text()
        self.assertIn("exec claude --resume sitzung-1\n", script)
        self.assertIn("cd -- ", script)
        self.assertEqual(Path(res["folder"]).resolve(), self.root.resolve())

    def test_runs_list_and_unknown(self):
        first = self.handoff()
        runs.wait(first["run"], 20)
        listed = api.runs_list(self.home)["runs"]
        self.assertEqual([r["id"] for r in listed], [first["run"]])
        for fn in (lambda: api.run_status(self.home, "20300102-090500-000000", "0"),
                   lambda: api.run_cancel(self.home, "x/y")):
            with self.assertRaises(api.ApiError) as e:
                fn()
            self.assertEqual(e.exception.status, 404)

    def test_handoff_terminal_still_default(self):
        calls = []
        res = api.plan_handoff(self.home, self.vid, "Plan A", {"prompt": "Los", "target": "vault", "skip_backup": True},
                               runner=calls.append)
        self.assertEqual(res["mode"], "terminal")
        self.assertEqual(len(calls), 1)
        self.assertFalse(self.log.exists())


class RunRouteTests(unittest.TestCase):
    def setUp(self):
        import threading
        from tests.test_server import Client, TOKEN
        from thebrain.server import make_server
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.root = make_vault(base / "Tresor", {"Notiz.md": "# Notiz\n"})
        self.vid = api.add_vault(self.home, str(self.root), catalog=False)["id"]
        settings.save(self.home, {"claude_path": make_fake(base)})
        FakeEnv(self, FAKE_CLAUDE_MODE="stream")
        plans.create_plan(self.root, api._vault(self.home, self.vid), "Plan A", NOW)
        runs._runs.clear()
        runs._active = None
        self.addCleanup(RunTests._stop, self)
        self.server = make_server(self.home, TOKEN, 0, runner=lambda a, i=None: (1, ""))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.c = Client(self.server.server_address[1])

    def test_run_routes(self):
        st, res = self.c.json("GET", "/api/runs/active")
        self.assertEqual((st, res), (200, {"run": None, "notify": True}))
        st, res = self.c.json("POST", f"/api/v/{self.vid}/plan/handoff?id=Plan%20A",
                              {"prompt": "Los", "target": "vault", "mode": "background", "level": "lesen"})
        self.assertEqual(st, 200, res)
        runs.wait(res["run"], 20)
        st, got = self.c.json("GET", f"/api/runs/{res['run']}?since=0")
        self.assertEqual((st, got["status"]), (200, "done"))
        st, listed = self.c.json("GET", "/api/runs")
        self.assertEqual([r["id"] for r in listed["runs"]], [res["run"]])
        st, _ = self.c.json("POST", "/api/runs/gibtsnicht/cancel", {})
        self.assertEqual(st, 404)
        st, out = self.c.json("POST", f"/api/runs/{res['run']}/cancel", {})
        self.assertEqual((st, out), (200, {"ok": False}))
        st, _ = self.c.json("POST", f"/api/runs/{res['run']}/terminal", {})
        self.assertEqual(st, 500)  # Ersatz-„open“ schlägt fehl → Meldung statt Absturz

    def test_watchdog_stops(self):
        import threading
        from thebrain import server
        stop = threading.Event()
        t = threading.Thread(target=server.watch_runs, args=(self.home, stop, 0.01))
        t.start()
        stop.set()
        t.join(5)
        self.assertFalse(t.is_alive())


if __name__ == "__main__":
    unittest.main()
