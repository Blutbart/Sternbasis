"""Codex aufrufen: was auf der Befehlszeile steht, was die App aus den Ereignissen liest, Anmelden. Mit dem Ersatz fake_codex.py,
das echte Programm prüft test_codex_echt.py."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import on_nas
from tests.test_claude_code import FakeEnv
from thebrain import codex, prozess, werkbank

FAKE = Path(__file__).resolve().parent / "fake_codex.py"
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


def make_fake(folder: Path) -> str:
    """Ausführbares Ersatz-Programm, das tests/fake_codex.py mit diesem Python startet."""
    p = Path(folder) / "codex"
    p.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n', encoding="utf-8")
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(p)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home, self.root, self.log = self.base / "daten", self.base / "ablage", self.base / "log.jsonl"
        for name, text in {"AGENTS.md": "# Oben\n", "Haus/AGENTS.md": "# Haus\n\nSchreib kurz.\n", "Haus/wiki/start.md": "# Start\n\nAlt.\n",
                           "Haus/raw/beleg.md": "Original\n"}.items():
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
        self.path = make_fake(self.base)
        FakeEnv(self, FAKE_CODEX_LOG=str(self.log), THEBRAIN_TOKEN="geheimes-token-123", OPENAI_API_KEY="sk-erfunden")

    def signed(self):
        (codex.own_home(self.home) / "auth.json").write_text("{}", encoding="utf-8")

    def script(self, *steps):
        FakeEnv(self, FAKE_CODEX_SCRIPT=json.dumps(steps))

    def entry(self):
        return json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])

    def workplaces(self):
        return list((self.home / "codex" / "lauf").iterdir())


class AskTests(Base):
    def ask(self, **kw):
        return codex.ask_json(self.home, self.path, self.home, "Regel.", "Frage mit äöü?", SCHEMA, timeout=60, **kw)

    def test_a_question(self):
        self.signed()
        self.script({"say": "Ich denke nach."}, {"answer": {"ok": True}})
        self.assertEqual(self.ask(model="gpt-6-luna"), {"ok": True})
        e = self.entry()
        self.assertEqual((e["stdin"], e["schema"], e["inside"]), ("Regel.\n\nFrage mit äöü?", SCHEMA, []))
        self.assertNotIn("Frage", " ".join(e["argv"]))
        self.assertEqual(e["argv"][-3:], ["-m", "gpt-6-luna", "-"])
        self.assertNotIn("mcp_servers.brain", e["config"], "ohne Werkzeuge")
        self.assertEqual(e["env"]["CODEX_HOME"], str(self.home / "codex" / "heim"))
        self.assertFalse([k for k in codex.SECRET if k in e["env"]])
        self.assertEqual(self.workplaces(), [])

    def test_troubles(self):
        with self.assertRaisesRegex(prozess.AiError, "nicht angemeldet.*Einstellungen → KI"):
            self.ask()
        self.signed()
        for steps, words in (([{"fail": "You’ve hit your usage limit. Try again at 9:00 PM."}], "Kontingent.*9:00 PM"),
                             ([{"trouble": "Reconnecting... 1/5"}, {"fail": "Connection failed: error sending request"}], "Ist der Mac online"),
                             ([{"say": "kein JSON"}], "keine lesbare Antwort"), ([{"fail": "Etwas Neues"}], "^Etwas Neues$")):
            self.script(*steps)
            with self.assertRaisesRegex(prozess.AiError, words):
                self.ask()
        self.script({"trouble": "Reconnecting... 1/5"}, {"answer": {"ok": True}})
        self.assertEqual(self.ask(), {"ok": True}, "eine Störung, die sich wieder gibt")
        self.assertEqual(self.workplaces(), [])

    def test_takes_too_long(self):
        self.signed()
        self.script({"hang": True})
        with self.assertRaisesRegex(prozess.AiError, "zu lange"):
            codex.ask_json(self.home, self.path, self.home, "x", "y", SCHEMA, timeout=0.5)
        self.assertEqual(self.workplaces(), [])

    def test_where_the_program_is(self):
        self.assertEqual(codex.version(self.path), "0.180.0")
        with self.assertRaisesRegex(prozess.AiError, "fehlt noch"):
            codex.locate(self.home)
        FakeEnv(self, THEBRAIN_CODEX=self.path)
        self.assertEqual(codex.locate(self.home), self.path)

    def test_the_version_needs_no_secrets(self):
        seen = {}
        self.assertEqual(codex.version(self.path, lambda args, text, env: seen.update(env) or (0, "codex-cli 0.180.0")), "0.180.0")
        self.assertFalse(set(codex.SECRET) & set(seen))

    def test_reasons(self):
        for text, reason in (("unexpected status 401 Unauthorized: Incorrect API key", "login"), ("Error: Not logged in. Run `codex login`", "login"),
                             ("Your access token could not be refreshed. Please sign in again.", "login"), ("You’ve hit your usage limit.", "limit"),
                             ("exceeded retry limit, last status: 429 Too Many Requests. If you're using a custom provider, check its rate limits.", "busy"),
                             ("unexpected status 429 Too Many Requests: usage limit", "limit"), ("The model does not exist", "model"), ("unexpected status 503: overloaded", "busy"),
                             ("We’re currently experiencing high demand, which may cause temporary errors.", "busy"),
                             ("workspace routing discovery failed", "offline"), ("stream disconnected before completion", "offline"),
                             ("Your refresh token was revoked. Please log out and sign in again.", "login"),
                             ("Your workspace is out of credits.", "limit"), ("You've reached your spend cap", "limit"),
                             ("Upgrade to Plus to use Codex with your ChatGPT plan.", "plan"), ("etwas anderes", "")):
            self.assertEqual(codex.explain(text)[0], reason, text)
        on_nas(self)
        self.assertIn("Ist die NAS online?", codex.explain("Connection failed")[1])


class RunTests(Base):
    def setUp(self):
        super().setUp()
        self.signed()

    def order(self, level="bearbeiten", **kw):
        return prozess.Order(level, str(self.root), "ablage", "Haus", schema=SCHEMA, **kw)

    def run_order(self, order, prompt="Räum auf."):
        running = codex.begin(self.home, self.path, self.root / "Haus", prompt, order)
        try:
            events = [e for line in running.proc.stdout for e in running.parse(line)]
            running.proc.wait(30)
        finally:
            prozess.close_pipes(running.proc)
            running.close()
        self.assertEqual(self.workplaces(), [])
        return events

    def test_what_it_may_do_is_on_the_command_line(self):
        self.script({"answer": {"ok": True}})
        self.run_order(self.order(turns=5, model="gpt-6.2-sol"))
        e = self.entry()
        argv, server = e["argv"], e["config"]["mcp_servers.brain"]
        for flag in ("--ephemeral", "--ignore-user-config", "--ignore-rules", "--strict-config", "--no-subagents"):
            self.assertIn(flag, argv)
        self.assertEqual((argv[argv.index("-s") + 1], argv[argv.index("--web-search") + 1]), ("read-only", "disabled"))
        off = {b for a, b in zip(argv, argv[1:]) if a == "--disable"}
        self.assertLessEqual({"shell_tool", "unified_exec", "view_image", "browser_use", "computer_use", "apps", "plugins", "hooks"}, off)
        self.assertFalse([a for a in argv if "dangerous" in a or "bypass" in a or a in ("--full-auto", "--add-dir")])
        self.assertEqual((e["config"]["approval_policy"], e["config"]["project_doc_max_bytes"]), ("never", 0))
        self.assertIs(server["required"], True)
        self.assertEqual(e["inside"], [], "Codex startet in einem leeren Ordner")
        self.assertNotIn(str(self.root), e["cwd"])
        for name in ("lesen", "auflisten", "suchen", "aendern", "schreiben"):
            self.assertIn(f"mcp__brain__{name}(", e["config"]["developer_instructions"])

    def test_rules_come_first(self):
        self.script({"answer": {"ok": True}})
        self.run_order(self.order())
        told = self.entry()["stdin"]
        self.assertLess(told.index("# Oben"), told.index("Schreib kurz."))
        self.assertTrue(told.endswith("# Auftrag\n\nRäum auf."))
        self.run_order(self.order(alone=True))
        self.assertNotIn("# Oben", self.entry()["stdin"])

    def test_reads_and_writes_at_the_bench(self):
        self.script({"say": "Ich lese."}, {"call": ["lesen", {"seite": "Wiki/start.md"}]}, {"call": ["lesen", {"seite": "wiki/start.md"}]},
                    {"call": ["aendern", {"seite": "wiki/start.md", "alt": "Alt.", "neu": "Neu."}]},
                    {"call": ["schreiben", {"seite": "raw/beleg.md", "inhalt": "x"}]}, {"call": ["suchen", {"text": "gibt es nicht ("}]},
                    {"call": ["lesen", {"seite": "wiki/fehlt.md"}]}, {"other": "exec"}, {"other": "exec_command"}, {"answer": {"ok": True}})
        events = self.run_order(self.order())
        self.assertEqual((self.root / "Haus/wiki/start.md").read_text(encoding="utf-8"), "# Start\n\nNeu.\n")
        self.assertEqual((self.root / "Haus/raw/beleg.md").read_text(encoding="utf-8"), "Original\n")
        self.assertEqual([(e["name"], e["target"]) for e in events if e["kind"] == "tool"],
                         [*[("Read", "wiki/start.md")] * 2, ("Edit", "wiki/start.md"), ("Write", "raw/beleg.md"), ("Grep", "gibt es nicht (")])
        self.assertEqual([e["text"] for e in events if e["kind"] == "text"], ["Ich lese."])
        self.assertEqual(events[-1]["answer"], {"ok": True})
        self.assertEqual(events[-1]["denials"], [{"tool": "Write", "target": "raw/beleg.md"}, {"tool": "tool_call", "target": "exec_command"}])

    def test_reading_has_no_tools_to_write(self):
        self.script({"call": ["schreiben", {"seite": "wiki/neu.md", "inhalt": "x"}]}, {"answer": {"ok": True}})
        self.run_order(self.order("lesen"))
        self.assertFalse((self.root / "Haus/wiki/neu.md").exists())
        self.assertNotIn("schreiben", self.entry()["config"]["developer_instructions"])

    def test_an_answer_in_words(self):
        self.script({"say": "Erst dies."}, {"say": "Dann **das**."})
        events = self.run_order(prozess.Order("lesen", str(self.root), "ablage", "Haus"))
        self.assertEqual([e.get("text") for e in events[1:]], ["Erst dies.", "Dann **das**.", "Dann **das**."])
        self.assertEqual([e["kind"] for e in events], ["init", "text", "text", "result"])

    def test_bad_orders(self):
        for order in (prozess.Order("befehle"), prozess.Order("lesen", resume="faden-1"), self.order(model="--x")):
            with self.assertRaises(ValueError):
                codex.begin(self.home, self.path, self.root, "x", order)
        self.assertEqual(self.workplaces(), [])

    def test_nobody_writes_after_the_end(self):
        """Abgebrochen mitten im Lauf: close() kommt erst zurück, wenn die Werkbank aufgehört hat."""
        self.script({"call": ["lesen", {"seite": "wiki/start.md"}]}, {"hang": True})
        running = codex.begin(self.home, self.path, self.root / "Haus", "x", self.order())
        events = []
        while not any(e["kind"] == "tool" for e in events):
            events += running.parse(running.proc.stdout.readline())
        place, = self.workplaces()
        self.assertFalse(codex._quiet(place), "die Werkbank arbeitet")
        prozess.kill_group(running.proc)
        running.close()
        self.assertEqual(self.workplaces(), [])

    def test_leftovers_go_unless_someone_works_there(self):
        base = self.home / "codex" / "lauf"
        for name in ("alt", "belegt"):
            (base / name).mkdir(parents=True)
        with open(base / "belegt" / werkbank.BUSY, "w", encoding="utf-8") as busy:
            codex.fcntl.flock(busy, codex.fcntl.LOCK_EX)
            place = codex._workplace(self.home)
            self.assertEqual({p.name for p in self.workplaces()}, {"belegt", place.name})
        self.assertEqual(stat.S_IMODE(place.stat().st_mode), 0o700)
        codex._clear(place)

    def test_a_second_core_leaves_the_run_alone(self):
        """App und Entwicklung laufen manchmal zugleich mit demselben Datenordner. Der zweite Kern räumt nur auf, was niemandem gehört."""
        place = codex._workplace(self.home)
        code = f"from thebrain import codex; codex.end_old({str(self.home)!r}); print(codex._workplace({str(self.home)!r}).name)"
        second = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual({p.name for p in self.workplaces()}, {place.name, second})
        self.assertFalse((place / werkbank.STOP).exists())
        self.assertTrue(codex._quiet(self.home / "codex/lauf" / second, codex.KERN), "der zweite Kern ist zu Ende")
        codex._clear(place)
        codex._clear(codex._workplace(self.home))
        self.assertEqual(self.workplaces(), [], "was er liegen ließ, geht beim nächsten Lauf")

    def test_after_a_crash_the_old_run_writes_nothing(self):
        """Die App stürzt ab und startet neu. Codex von damals lebt vielleicht noch und denkt gerade nach."""
        codex.end_old(self.home)        # beim allerersten Start gibt es den Ordner noch nicht
        old = self.home / "codex" / "lauf" / "alt"
        old.mkdir(parents=True)
        place = codex._workplace(self.home)
        make = lambda folder: werkbank.Bench({"root": str(self.root), "brain": "Haus", "level": "bearbeiten", "hidden": [], "needs": [], "calls": 9,
                                              "home": str(self.home), "vault": "ablage"}, folder / werkbank.STOP)
        old.mkdir(exist_ok=True)
        left, current = make(old), make(place)
        codex.end_old(self.home)
        self.assertTrue(left.call("schreiben", {"seite": "wiki/neu.md", "inhalt": "x"})[1])
        self.assertFalse(current.call("schreiben", {"seite": "wiki/neu.md", "inhalt": "x"})[1])
        codex._clear(place)

    def test_one_file_is_an_exception(self):
        """„Neues hineingeben“ öffnet genau diese Datei, und nichts, was nur dieselbe Regel sperrt."""
        (self.root / "Haus/raw/arztbrief.md").write_text("Geheim\n", encoding="utf-8")
        self.script(*({"call": ["lesen", {"seite": f"raw/{name}.md"}]} for name in ("beleg", "arztbrief")), {"answer": {"ok": True}})
        events = self.run_order(self.order(hidden=("raw/",), needs=("Haus/raw/beleg.md",)))
        self.assertEqual([e["target"] for e in events if e["kind"] == "tool"], ["raw/beleg.md"])
        self.assertEqual(events[-1]["denials"], [{"tool": "Read", "target": "raw/arztbrief.md"}])


class ReaderTests(unittest.TestCase):
    def test_nonsense_is_ignored(self):
        read = codex.Reader()
        for line in ("", "kein json", "[]", "3", '{"type": "item.completed"}', '{"type": "item.completed", "item": []}', '{"type": "neu"}',
                     '{"type": "item.completed", "item": {"type": "agent_message"}}', '{"type": "item.started", "item": {"type": "reasoning"}}'):
            self.assertEqual(read(line), [], line)

    def test_strange_calls(self):
        read = codex.Reader()
        say = lambda kind, **item: read(json.dumps({"type": "item." + kind, "item": {"type": "mcp_tool_call", **item}}))
        self.assertEqual(say("started", server="brain", tool="aendern", arguments="text"), [{"kind": "tool", "name": "Edit", "target": ""}])
        self.assertEqual(say("completed", server="brain", tool="lesen", arguments={"seite": 7}, status="completed"), [{"kind": "tool", "name": "Read", "target": ""}])
        self.assertEqual(say("completed", server="anderer", tool="senden", arguments={}, status="completed"), [])
        self.assertEqual(read.denials, [{"tool": "senden", "target": ""}])

    def test_a_refused_change(self):
        """Hat die Werkbank abgelehnt, ist sicher nichts geändert. Schweigt sie, bleibt die Änderung stehen."""
        text = lambda words: {"result": {"content": [{"type": "text", "text": words}]}}
        for more, sure in ((text("Diese Stelle steht nicht genau so auf der Seite."), True), (text(werkbank.LOCKED + "Nein."), True),
                           (text(werkbank.UNSURE + "Der Ordner ist nicht verbunden."), False), ({"result": None, "error": {"message": "timed out"}}, False)):
            read = codex.Reader()
            say = lambda kind, **item: read(json.dumps({"type": "item." + kind, "item": {
                "id": "item_1", "type": "mcp_tool_call", "server": "brain", "tool": "aendern", "arguments": {"seite": "wiki/a.md"}, **item}}))
            self.assertEqual(say("started"), [{"kind": "tool", "name": "Edit", "target": "wiki/a.md", "call": "item_1"}])
            self.assertEqual(say("completed", status="failed", **more), [{"kind": "failed", "call": "item_1"}] if sure else [], more)

    def test_a_failure_without_words(self):
        read = codex.Reader(schema=True)
        read('{"type": "error", "message": "stream disconnected"}')
        end, = read('{"type": "turn.failed", "error": null}')
        self.assertEqual((end["error"], end["text"], end["answer"]), (True, "stream disconnected", None))


class SignInTests(Base):
    def setUp(self):
        super().setUp()
        self.confirm = self.base / "bestaetigt"
        FakeEnv(self, FAKE_CODEX_CONFIRM=str(self.confirm))
        self.sign_in = codex.SignIn()
        self.addCleanup(self.sign_in.stop)

    def until(self, what):
        for _ in range(3000):
            if what(self.sign_in.state()):
                return self.sign_in.state()
            threading.Event().wait(0.01)
        self.fail(self.sign_in.state())

    def test_with_a_code(self):
        self.assertIs(codex.signed_in(self.home, self.path), False)
        self.assertTrue(self.sign_in.start(self.home, self.path, True)["laeuft"])
        state = self.until(lambda s: s["code"])
        self.assertEqual(state, {"laeuft": True, "link": "https://auth.openai.com/codex/device", "code": "ABCD-12345", "fehler": ""})
        self.confirm.touch()
        self.assertEqual(self.until(lambda s: not s["laeuft"]), {"laeuft": False, "link": "", "code": "", "fehler": ""})
        self.assertIs(codex.signed_in(self.home, self.path), True)
        self.assertEqual(stat.S_IMODE((self.home / "codex/heim").stat().st_mode), 0o700)
        codex.sign_out(self.home, self.path)
        self.assertIs(codex.signed_in(self.home, self.path), False)

    def test_in_the_browser(self):
        self.sign_in.start(self.home, self.path, False)
        state = self.until(lambda s: s["link"])
        self.assertEqual((state["link"], state["code"]), ("https://auth.openai.com/oauth/authorize?x=1", ""))

    def test_a_link_from_elsewhere_is_not_shown(self):
        for text, link in (("https://auth.openai.com/a.", "https://auth.openai.com/a."), ("https://boese.example/openai.com", None),
                           ("https://openai.com.boese.example/", None), ("https://openai.com@boese.example/", None), ("https://openai.com", "https://openai.com"), ("https://boeseopenai.com/", None), ("http://auth.openai.com/", None)):
            found = codex._LINK.search(text)
            self.assertEqual(found and found.group(0), link, text)

    def test_stopping_and_failing(self):
        self.sign_in.start(self.home, self.path, True)
        self.until(lambda s: s["code"])
        self.sign_in.stop()
        self.assertEqual(self.sign_in.state(), {"laeuft": False, "link": "", "code": "", "fehler": ""})
        self.confirm.touch()
        for text, words in (("Error logging in with device code: device auth timed out after 15 minutes", "Der Code ist abgelaufen."),
                            ("Error: device code login is not enabled for this Codex server.", "Sicherheitseinstellungen von ChatGPT"),
                            ("error sending request for url", "Keine Verbindung zu ChatGPT."), ("Was ist das?", "nicht geklappt. (Was ist das?)"),
                            ("https://auth.openai.com/oauth/authorize?x=true On a remote machine? Use `codex login --device-auth` instead. "
                             "Error logging in: Sign-in failed: User denied", "nicht geklappt. (Sign-in failed: User denied)")):
            FakeEnv(self, FAKE_CODEX_LOGIN=text)
            self.sign_in.start(self.home, self.path, True)
            self.assertIn(words, self.until(lambda s: not s["laeuft"])["fehler"])
        self.assertIs(codex.signed_in(self.home, self.path), False)

    def test_where_the_sign_in_is_kept(self):
        self.assertEqual(codex._store(), ["-c", 'cli_auth_credentials_store="auto"'])
        on_nas(self)
        self.assertEqual(codex._store(), ["-c", 'cli_auth_credentials_store="file"'])


if __name__ == "__main__":
    unittest.main()
