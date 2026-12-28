"""Ersatz für Codex in Tests, ohne Netz und ohne Pausen. Er startet die Werkbank, die ihm die App nennt, wirklich und ruft ihre
Werkzeuge auf, so wie es das echte Programm tut. Das echte prüft test_codex_echt.py.

Steuerung über Umgebungsvariablen:
  FAKE_CODEX_SCRIPT   Schritte als JSON-Liste: {"say": Text}, {"call": [Werkzeug, Angaben]}, {"other": Werkzeug} (gibt es hier nicht),
                      {"answer": Objekt}, {"fail": Text}, {"trouble": Text} (gibt sich wieder), {"hang": true},
                      {"hand": [Pfad, Inhalt]} (ein Mensch ändert die Datei)
  FAKE_CODEX_LOG      Datei: Befehlszeile, Standardeingabe, Ordner und Umgebung (JSON, je Lauf eine Zeile)
  FAKE_CODEX_CONFIRM  Datei: Gibt es sie, hat der Mensch den Code eingegeben. Ohne die Angabe klappt das Anmelden sofort.
  FAKE_CODEX_LOGIN    Text: So scheitert das Anmelden.
Angemeldet ist er, wenn in CODEX_HOME eine Datei auth.json liegt.
"""
import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path


def emit(**event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def config(argv):
    """Was hinter -c steht, als ein Wörterbuch."""
    out = {}
    for flag, value in zip(argv, argv[1:]):
        if flag == "-c":
            key, _, text = value.partition("=")
            out[key] = tomllib.loads("x = " + text)["x"]
    return out


class Bench:
    def __init__(self, server):
        # wie das echte Programm: Die Werkbank bekommt nur wenig von der Umgebung
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
        self.proc = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        self.count = 0
        self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "fake", "version": "1"})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = [t["name"] for t in self.ask("tools/list")["tools"]]

    def send(self, message):
        self.proc.stdin.write(json.dumps(message).encode() + b"\n")
        self.proc.stdin.flush()

    def ask(self, method, **params):
        self.count += 1
        self.send({"jsonrpc": "2.0", "id": self.count, "method": method, "params": params})
        reply = json.loads(self.proc.stdout.readline())
        assert reply["id"] == self.count, reply
        return reply["result"]


def play(steps, bench):
    emit(type="thread.started", thread_id="faden-1")
    emit(type="turn.started")
    number = 0
    for s in steps:
        number += 1
        item = {"id": f"item_{number}"}
        if "say" in s or "answer" in s:
            emit(type="item.completed", item={**item, "type": "agent_message", "text": s["say"] if "say" in s else json.dumps(s["answer"])})
        elif "call" in s:
            tool, args = s["call"]
            item |= {"type": "mcp_tool_call", "server": "brain", "tool": tool, "arguments": args, "error": None}
            emit(type="item.started", item={**item, "result": None, "status": "in_progress"})
            result = bench.ask("tools/call", name=tool, arguments=args)
            emit(type="item.completed", item={**item, "result": {"content": result["content"]}, "status": "failed" if result["isError"] else "completed"})
        elif "other" in s:
            emit(type="item.completed", item={**item, "type": "tool_call", "tool": s["other"]})
        elif "trouble" in s:
            emit(type="error", message=s["trouble"])
        elif "hand" in s:
            Path(s["hand"][0]).write_text(s["hand"][1], encoding="utf-8")
        elif "hang" in s:
            os.read(os.pipe()[0], 1)
        elif "fail" in s:
            emit(type="error", message=s["fail"])
            emit(type="turn.failed", error={"message": s["fail"]})
            return 1
    emit(type="turn.completed", usage={"input_tokens": 1, "output_tokens": 1})
    return 0


def sign_in(auth, with_code):
    if with_code:
        print("\nWelcome to Codex [v\x1b[90m0.180.0\x1b[0m]\n\n1. Open this link in your browser and sign in to your account\n"
              "   \x1b[94mhttps://auth.openai.com/codex/device\x1b[0m\n\n2. Enter this one-time code \x1b[90m(expires in 15 minutes)\x1b[0m\n"
              "   \x1b[94mABCD-12345\x1b[0m\n", flush=True)
    else:
        print("If your browser did not open, navigate to this URL to authenticate:\n\nhttps://auth.openai.com/oauth/authorize?x=1", file=sys.stderr, flush=True)
    confirm = os.environ.get("FAKE_CODEX_CONFIRM")
    while confirm and not os.path.exists(confirm):
        time.sleep(0.01)
    if os.environ.get("FAKE_CODEX_LOGIN"):
        print(os.environ["FAKE_CODEX_LOGIN"], file=sys.stderr)
        return 1
    auth.write_text("{}", encoding="utf-8")
    print("Successfully logged in", file=sys.stderr)
    return 0


def main():
    argv = sys.argv[1:]
    if argv == ["--version"]:
        print("codex-cli 0.180.0")
        return 0
    auth = Path(os.environ["CODEX_HOME"]) / "auth.json"
    if argv[:2] == ["login", "status"]:
        return 0 if auth.exists() else 1
    if argv[0] == "login":
        return sign_in(auth, "--device-auth" in argv)
    if argv[0] == "logout":
        auth.unlink(missing_ok=True)
        return 0
    prompt, settings = sys.stdin.read(), config(argv)
    log = os.environ.get("FAKE_CODEX_LOG")
    if log:
        schema = argv[argv.index("--output-schema") + 1] if "--output-schema" in argv else None
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": argv, "stdin": prompt, "cwd": os.getcwd(), "inside": os.listdir(), "env": dict(os.environ), "config": settings,
                                "schema": json.loads(Path(schema).read_text(encoding="utf-8")) if schema else None}) + "\n")
    if not auth.exists():
        print("Error: Not logged in. Run `codex login` or set CODEX_API_KEY.", file=sys.stderr)
        return 1
    server = settings.get("mcp_servers.brain")
    return play(json.loads(os.environ.get("FAKE_CODEX_SCRIPT", "[]")), Bench(server) if server else None)


if __name__ == "__main__":
    sys.exit(main())
