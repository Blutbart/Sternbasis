import json
import os
import select
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import on_nas
from thebrain import claude_code, prozess, settings, sperren

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}}
FAKE = Path(__file__).resolve().parent / "fake_claude.py"


def make_fake(folder: Path, name="claude") -> str:
    """Ausführbares Ersatz-Programm, das tests/fake_claude.py mit diesem Python startet."""
    p = Path(folder) / name
    p.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n', encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(p)


class FakeEnv:
    """Setzt Umgebungsvariablen für das Ersatz-Programm und stellt sie danach wieder her."""
    def __init__(self, test, **kw):
        for k, v in kw.items():
            old = os.environ.get(k)
            os.environ[k] = v
            test.addCleanup(lambda k=k, old=old: os.environ.pop(k, None) if old is None else os.environ.__setitem__(k, old))


class FindTests(unittest.TestCase):
    def test_find_claude_order(self):
        asked = []

        def which(p):
            asked.append(p)
            return p == "/usr/local/bin/claude"
        found = claude_code.find_claude({}, which=which, runner=lambda a, i=None: (1, ""), expand=lambda p: p.replace("~", "/H"))
        self.assertEqual(found, "/usr/local/bin/claude")
        self.assertEqual(asked, ["/H/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"])
        # nichts an den üblichen Orten: Anmelde-Shell
        calls = []

        def runner(args, inp=None):
            calls.append(args)
            return 0, "/x/y/claude\n"
        found = claude_code.find_claude({}, which=lambda p: p == "/x/y/claude", runner=runner)
        self.assertEqual(found, "/x/y/claude")
        self.assertEqual(calls, [["/bin/zsh", "-lc", "command -v claude"]])
        self.assertIsNone(claude_code.find_claude({}, which=lambda p: False, runner=lambda a, i=None: (1, "")))

    def test_signed_in(self):
        ask = lambda code, out: claude_code.signed_in(None, "/x/claude", runner=lambda args, inp=None: (code, out))
        self.assertIs(ask(0, '{"loggedIn": true, "email": "a@example.org"}'), True)
        self.assertIs(ask(1, '{"loggedIn": false}'), False)
        for code, out in ((1, "error: unknown command 'auth'"), (0, "[]"), (127, ""), (0, '{"loggedIn": "ja"}')):
            self.assertIsNone(ask(code, out), out)

    def test_find_claude_settings_first(self):
        asked = []

        def which(p):
            asked.append(p)
            return True
        self.assertEqual(claude_code.find_claude({"claude_path": "/eigen/claude"}, which=which), "/eigen/claude")
        self.assertEqual(asked, ["/eigen/claude"])
        # eigener Pfad ungültig: kein stilles Ausweichen
        self.assertIsNone(claude_code.find_claude({"claude_path": "/eigen/claude"}, which=lambda p: p != "/eigen/claude"))
        # gemerkter Fund vor den üblichen Orten
        asked.clear()
        claude_code.find_claude({"claude_found": "/gemerkt/claude"}, which=which)
        self.assertEqual(asked, ["/gemerkt/claude"])

    def test_locate_remembers_a_find(self):
        with tempfile.TemporaryDirectory() as d:
            home, path = Path(d) / "home", make_fake(Path(d))
            nothing = {"which": lambda p: p == path, "runner": lambda a, i=None: (1, "")}
            with self.assertRaisesRegex(prozess.AiError, "nicht gefunden"):
                claude_code.locate(home, **nothing)
            self.assertEqual(claude_code.locate(home, which=lambda p: p == path, runner=lambda a, i=None: (0, path)), path)
            self.assertEqual(settings.load(home)["claude_found"], path)
            self.assertEqual(claude_code.locate(home, **nothing), path, "beim nächsten Mal ohne Anmelde-Shell")

    def test_what_is_known_without_a_search(self):
        """Steht der Weg nur in den Einstellungen, aber dort liegt nichts, fehlt Claude Code. Sonst lädt die Seite endlos neu."""
        with tempfile.TemporaryDirectory() as d:
            home, path = Path(d) / "home", make_fake(Path(d))
            settings._store(home, {"claude_path": "/gibt/es/nicht", "claude_found": path})
            self.assertEqual(claude_code.known(home), "")
            settings._store(home, {"claude_path": path})
            self.assertEqual(claude_code.known(home), path)
            on_nas(self, THEBRAIN_CLAUDE=f"{d}/kommt-noch")
            settings._store(home, {"claude_path": "", "claude_found": ""})
            self.assertEqual(claude_code.known(home), "")
            settings._store(home, {"claude_found": path})
            self.assertEqual(claude_code.known(home), path, "die ältere Fassung, bis die neue geladen ist")

    def test_version(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(claude_code.version(make_fake(Path(d))), "2.1.355")
        self.assertEqual(claude_code.version("/x", runner=lambda a, i=None: (1, "")), "")


class CommandTests(unittest.TestCase):
    BASE = ["--output-format", "stream-json", "--verbose", "--include-partial-messages", "--permission-prompts", "none",
            "--strict-mcp-config", "--disable-slash-commands"]

    def test_exact_arguments_per_level(self):
        self.assertEqual(claude_code.args("lesen"), self.BASE + ["--tools", "Read,Glob,Grep", "--permission-mode", "manual"])
        self.assertEqual(claude_code.args("bearbeiten"),
                         self.BASE + ["--tools", "Read,Glob,Grep,Edit,Write", "--permission-mode", "acceptEdits"])

    def test_options(self):
        got = claude_code.args("bearbeiten", resume="abc-123", model="haiku", max_turns=40, schema=SCHEMA,
                        protect=["/raw/**", "/AGENTS.md"], hide=["/**/Privat/**"])
        self.assertEqual(got[len(claude_code.args("bearbeiten")):],
                         ["--resume", "abc-123", "--model", "haiku", "--max-turns", "40",
                          "--json-schema", json.dumps(SCHEMA, separators=(",", ":")),
                          "--disallowedTools", "Edit(/raw/**)", "Edit(/AGENTS.md)", "Read(/**/Privat/**)"])

    def test_bad_values_are_refused(self):
        for kw in ({"level": "befehle"}, {"level": "lesen", "resume": "--dangerously-skip-permissions"},
                   {"level": "lesen", "model": "--x"}, {"level": "lesen", "protect": ["/a)b"]}, {"level": "lesen", "hide": ["raw/**"]}):
            with self.assertRaises(ValueError, msg=kw):
                claude_code.args(**kw)

    def test_never_skips_permissions(self):
        for level in claude_code.PERMISSIONS:
            cmd = claude_code.args(level, resume="s-1", model="sonnet", max_turns=3, schema=SCHEMA, protect=["/raw/**"])
            joined = " ".join(cmd)
            for bad in ("--dangerously-skip-permissions", "bypassPermissions", "--allowedTools", "--bare", "Bash",
                        "WebFetch", "WebSearch"):
                self.assertNotIn(bad, joined)
            self.assertEqual(cmd[cmd.index("--permission-prompts") + 1], "none")
            self.assertEqual(cmd.count("--permission-mode"), 1)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.claude = make_fake(self.dir)
        self.log = self.dir / "log.jsonl"
        FakeEnv(self, FAKE_CLAUDE_LOG=str(self.log), THEBRAIN_TOKEN="geheimes-token-123")

    def entries(self):
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    def test_prompt_via_stdin_not_argv(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="json", FAKE_CLAUDE_OUTPUT='{"a": 1}')
        prompt = "Geheimer Auftrag mit Umlauten äöü\n" + "x" * 200_000
        data = claude_code.run_json(self.claude, self.dir, prompt, ["--output-format", "json"], timeout=60)
        self.assertEqual(data["structured_output"], {"a": 1})
        e = self.entries()[0]
        self.assertEqual(e["stdin"], prompt)
        self.assertNotIn("Geheimer", " ".join(e["argv"]))
        self.assertEqual(e["argv"][:3], ["-p", "--output-format", "json"])
        self.assertEqual(os.path.realpath(e["cwd"]), os.path.realpath(self.dir))
        self.assertTrue(e["pgid_is_own"])  # eigene Prozessgruppe

    def test_ask_json_sees_only_the_text(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="json", FAKE_CLAUDE_OUTPUT='{"a": 1}')
        got = claude_code.ask_json(None, self.claude, self.dir, "Regeln", "Frage", {"type": "object"}, model="haiku")
        self.assertEqual(got, {"a": 1})
        e = self.entries()[0]
        self.assertEqual(e["stdin"], "Regeln\n\nFrage")
        self.assertEqual(e["argv"][e["argv"].index("--tools") + 1], "")  # keine Werkzeuge
        self.assertEqual(e["argv"][-2:], ["--model", "haiku"])

    def test_env_without_token(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="json")
        claude_code.run_json(self.claude, self.dir, "x", [], timeout=60)
        self.assertFalse(self.entries()[0]["token"])
        env = claude_code.child_env("/a/b/claude", {"PATH": "/usr/bin", "THEBRAIN_TOKEN": "t", "HOME": "/h"})
        self.assertNotIn("THEBRAIN_TOKEN", env)
        self.assertEqual(env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"], "1", "sonst wandert Wissen von einem Brain ins nächste")
        self.assertTrue(env["PATH"].startswith("/a/b" + os.pathsep))
        self.assertIn("/opt/homebrew/bin", env["PATH"].split(os.pathsep))

    def test_run_json_errors(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="error")
        with self.assertRaises(prozess.AiError) as cm:
            claude_code.run_json(self.claude, self.dir, "x", [], timeout=60)
        self.assertIn("Nicht angemeldet", str(cm.exception))
        FakeEnv(self, FAKE_CLAUDE_MODE="garbage")
        with self.assertRaises(prozess.AiError):
            claude_code.run_json(self.claude, self.dir, "x", [], timeout=60)

    def test_run_json_timeout_kills_group(self):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        FakeEnv(self, FAKE_CLAUDE_MODE="hang", FAKE_CLAUDE_HOLD_FD=str(w))

        def popen(args, **kw):
            return subprocess.Popen(args, pass_fds=(w,), **kw)
        with self.assertRaises(prozess.AiError):
            claude_code.run_json(self.claude, self.dir, "x", [], timeout=1, popen=popen)
        os.close(w)
        # Enkel beendet: niemand hält das Schreib-Ende mehr offen, also kommt sofort das Dateiende
        ready, _, _ = select.select([r], [], [], 30)
        self.assertTrue(ready)
        self.assertEqual(os.read(r, 1), b"")

    def test_begin_reads_events(self):
        FakeEnv(self, FAKE_CLAUDE_MODE="stream")
        running = claude_code.begin(None, self.claude, self.dir, "Auftrag", prozess.Order("bearbeiten"))
        events = [e for line in running.proc.stdout for e in running.parse(line)]
        running.proc.wait()
        prozess.close_pipes(running.proc)
        self.assertEqual([e["kind"] for e in events], ["init", "text", "tool", "text", "failed", "result"])
        e = self.entries()[0]
        self.assertEqual((e["stdin"], e["argv"]), ("Auftrag", ["-p", *claude_code.args("bearbeiten", protect=sperren.WRITE)]))


class OrderTests(unittest.TestCase):
    def test_what_was_handed_in_is_open(self):
        """Claude Code kennt keine Ausnahme für eine Datei. Es entfällt nur die Regel, die sie sperrt."""
        order = prozess.Order("bearbeiten", brain="Haus", hidden=("Haus/raw/", "Privat/", "*.pdf"), needs=("Haus/raw/neu.md",))
        self.assertEqual(claude_code._shown(order), ["Privat/", "*.pdf"])
        self.assertEqual(claude_code._shown(prozess.Order(hidden=("raw/",))), ["raw/"])
        order = prozess.Order(hidden=("Raw/", "Privat/"), needs=("Haus/raw/neu.md",))
        self.assertEqual(claude_code._shown(order), ["Privat/"], "Claude Code sperrt auch raw, wenn dort Raw steht")


class ParseTests(unittest.TestCase):
    def test_parse_event_kinds(self):
        P = claude_code.parse_event
        self.assertEqual(P('{"type":"system","subtype":"init","session_id":"s","permissionMode":"auto","model":"m"}'),
                         [{"kind": "init", "session": "s", "mode": "auto", "model": "m"}])
        ev = P(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "thinking", "thinking": ""}, {"type": "text", "text": "Hallo"},
            {"type": "tool_use", "name": "Edit", "input": {"file_path": "/v/a.md", "old_string": "x"}},
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls -la"}}]}}))
        self.assertEqual(ev, [{"kind": "text", "text": "Hallo"}, {"kind": "tool", "name": "Edit", "target": "/v/a.md"},
                              {"kind": "tool", "name": "Bash", "target": "ls -la"}])
        res = P(json.dumps({"type": "result", "session_id": "s", "duration_ms": 5, "total_cost_usd": 0.5,
                            "result": "ok", "is_error": False,
                            "permission_denials": [{"tool_name": "Write", "tool_input": {"file_path": "/x"}}]}))[0]
        self.assertEqual(res["kind"], "result")
        self.assertEqual(res["denials"], [{"tool": "Write", "target": "/x"}])
        self.assertEqual((res["session"], res["duration_ms"], res["cost"], res["error"]), ("s", 5, 0.5, False))
        self.assertIsNone(res["answer"])

    def test_a_refused_call(self):
        """Nur wenn Claude Code selbst abgelehnt hat, ist sicher nichts geändert. So meldet es 2.1.358."""
        def told(content, **more):
            return claude_code.parse_event(json.dumps({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": content, **more}]}}))
        no = "<tool_use_error>File has been modified since read.</tool_use_error>"
        self.assertEqual(told(no, is_error=True), [{"kind": "failed", "call": "toolu_1"}])
        self.assertEqual(told([{"type": "text", "text": no}], is_error=True), [{"kind": "failed", "call": "toolu_1"}])
        self.assertEqual(told("EIO: i/o error, write", is_error=True), [], "vielleicht halb geschrieben")
        self.assertEqual(told(no), [], "steht nur im Text einer Datei")
        self.assertEqual(claude_code.parse_event('{"type": "user", "message": {"content": "Los."}}'), [])
        call = {"type": "tool_use", "id": "toolu_1", "name": "Edit", "input": {"file_path": "/v/a.md"}}
        self.assertEqual(claude_code.parse_event(json.dumps({"type": "assistant", "message": {"content": [call]}})),
                         [{"kind": "tool", "name": "Edit", "target": "/v/a.md", "call": "toolu_1"}])
        end = {"type": "result", "result": "ok", "permission_denials": [{"tool_name": "Write", "tool_use_id": "toolu_2", "tool_input": {"file_path": "/x"}}]}
        self.assertEqual([(e["kind"], e.get("call")) for e in claude_code.parse_event(json.dumps(end))], [("failed", "toolu_2"), ("result", None)])

    def test_result_with_answer_or_errors(self):
        P = claude_code.parse_event
        res = P(json.dumps({"type": "result", "subtype": "success", "result": "{}", "structured_output": {"a": 1}}))[0]
        self.assertEqual(res["answer"], {"a": 1})
        res = P(json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 41,
                            "errors": ["Reached maximum number of turns (40)"]}))[0]
        self.assertEqual((res["error"], res["subtype"], res["text"]),
                         (True, "error_max_turns", "Reached maximum number of turns (40)"))

    def test_partial_text(self):
        P = lambda ev: claude_code.parse_event(json.dumps({"type": "stream_event", "event": ev}))  # noqa: E731
        self.assertEqual(P({"type": "content_block_start", "content_block": {"type": "text", "text": ""}}),
                         [{"kind": "partial_start"}])
        self.assertEqual(P({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hal"}}),
                         [{"kind": "partial", "text": "Hal"}])
        self.assertEqual(P({"type": "content_block_delta", "delta": {"type": "input_json_delta", "partial_json": "{"}}), [])
        self.assertEqual(P({"type": "content_block_start", "content_block": {"type": "tool_use"}}), [])

    def test_long_paths_stay_whole(self):
        path = "/v/" + "ordner/" * 60 + "seite.md"
        ev = claude_code.parse_event(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Read", "input": {"file_path": path}}]}}))
        self.assertEqual(ev[0]["target"], path)

    def test_parse_event_ignores_garbage(self):
        for line in ("", "kein json", "[]", "null", '{"type":"stream_event"}', '{"type":"user","message":{}}',
                     '{"type":"assistant","message":"x"}', '{"type":"assistant","message":{"content":[1,"a"]}}',
                     b'\xff\xfe', '{"type":"system","subtype":"status"}'):
            self.assertEqual(claude_code.parse_event(line), [], line)


class ExplainTests(unittest.TestCase):
    """Was Claude Code meldet, wird zu einem Satz, der sagt, was zu tun ist."""

    def test_known_reasons(self):
        for text, reason, word in (
                ("Not logged in · Please run /login", "login", "Terminal"),
                ("Invalid API key · Please run /login", "login", "Terminal"),
                ("OAuth token has expired. Please obtain a new token", "login", "Terminal"),
                ("You've hit your limit · resets 3pm (Europe/Berlin)", "limit", "resets 3pm"),
                ("You've hit your 5-hour limit · resets 3:01am (UTC)", "limit", "resets 3:01am"),
                ("You've hit your weekly limit · resets Oct 3, 5pm (Europe/Berlin)", "limit", "Kontingent"),
                ("You've hit your session limit · resets 3pm (UTC)", "limit", "Kontingent"),
                ("You've hit your Opus 4.8 limit · resets 3pm (UTC)", "limit", "Kontingent"),
                ("You've hit your org's monthly spend limit", "limit", "Kontingent"),
                ("You're out of extra usage · resets 3pm (UTC)", "limit", "Kontingent"),
                ("API Error: Server is temporarily limiting requests (not your usage limit) · Rate limited", "busy", "überlastet"),
                ("Claude AI usage limit reached|1760000000", "limit", "Kontingent"),
                ("API Error: 529 Overloaded", "busy", "überlastet"),
                ("API Error: Connection error.", "offline", "Verbindung"),
                ("getaddrinfo ENOTFOUND api.anthropic.com", "offline", "Verbindung"),
                ("Reached maximum number of turns (40)", "turns", "Obergrenze")):
            got = claude_code.explain(text)
            self.assertEqual(got[0], reason, text)
            self.assertIn(word, got[1], text)

    def test_unknown_text_stays(self):
        self.assertEqual(claude_code.explain("Etwas ganz anderes"), ("", "Etwas ganz anderes"))
        self.assertEqual(claude_code.explain("")[0], "")
        self.assertTrue(claude_code.explain("")[1])


if __name__ == "__main__":
    unittest.main()
