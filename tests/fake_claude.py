"""Ersatz für Claude Code in Tests. Gibt feste Ereignisse aus, ohne Netz und ohne Pausen.

Steuerung über Umgebungsvariablen:
  FAKE_CLAUDE_MODE    json (Standard) | stream | script | error | hang | stream_hang | garbage
  FAKE_CLAUDE_SCRIPT  Schritte für den Modus script als JSON-Liste, siehe play()
  FAKE_CLAUDE_ERROR   Meldung im Modus error (Standard „Nicht angemeldet.“)
  FAKE_CLAUDE_OUTPUT  JSON für "structured_output" (Modus json)
  FAKE_CLAUDE_LOG     Datei: Befehlszeile, Standardeingabe, Ordner und ob THEBRAIN_TOKEN gesetzt ist (JSON)
  FAKE_CLAUDE_HOLD_FD Dateinummer, die ein Kindprozess offen hält (zum Prüfen, ob die Gruppe beendet wurde)
  FAKE_CLAUDE_SESSION Sitzungskennung im Ergebnis (Standard „sitzung-1“)
  FAKE_CLAUDE_WRITE   Datei (relativ zum Ordner), die im Modus stream geschrieben wird
  FAKE_CLAUDE_LOGGED_IN 1 (Standard) oder 0: Antwort auf „claude auth status“
  FAKE_CLAUDE_STDERR  so viele Bytes Warnungen schreibt der Ersatz vor den Ereignissen auf die Fehlerausgabe
"""
import json
import os
import subprocess
import sys


def block_forever():
    """Hängt ohne sleep: liest aus einer Röhre, in die nie jemand schreibt."""
    r, w = os.pipe()
    os.read(r, 1)


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def say(text):
    """Ein Text, wie ihn Claude Code mit --include-partial-messages liefert: erst Stückchen, dann ganz."""
    delta = lambda d: emit({"type": "stream_event", "event": d})
    delta({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
    for k in range(0, len(text), 10):
        delta({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text[k:k + 10]}})
    delta({"type": "content_block_stop", "index": 0})
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})


CALLS = []


def tool(name, **inp):
    CALLS.append(f"toolu_{len(CALLS)}")
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": CALLS[-1], "name": name, "input": inp}]}})


def result(text, **more):
    emit({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": CALLS[-1], "content": text, **more}]}})


def play(steps, session, mode):
    """Spielt einen Lauf ab. Schritte: {"say": Text}, {"say_part": Text}, {"read": Pfad}, {"search": Muster},
    {"write": [Pfad, Inhalt]} (ändert die Datei wirklich), {"refused": Pfad} (will ändern und darf nicht),
    {"hand": [Pfad, Inhalt]} (ein Mensch ändert die Datei), {"rm": Pfad}, {"answer": Objekt}, {"hang": true},
    {"fail": [subtype, Text]}. Ohne answer/fail endet der Lauf mit dem letzten Text als Ergebnis."""
    emit({"type": "system", "subtype": "init", "session_id": session, "permissionMode": mode, "model": "claude-test"})
    last, answer = "", None
    base = {"type": "result", "session_id": session, "duration_ms": 1234, "total_cost_usd": 0.01, "permission_denials": []}
    for s in steps:
        if "say" in s:
            last = s["say"]
            say(last)
        elif "say_part" in s:
            emit({"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "text"}}})
            emit({"type": "stream_event", "event": {"type": "content_block_delta",
                                                    "delta": {"type": "text_delta", "text": s["say_part"]}}})
        elif "read" in s:
            tool("Read", file_path=os.path.abspath(s["read"]))
        elif "search" in s:
            tool("Grep", pattern=s["search"])
        elif "write" in s:
            path, content = s["write"]
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            name = "Edit" if os.path.exists(path) else "Write"
            with open(path, "w", encoding="utf-8") as f:   # vor der Meldung: Wer auf sie wartet, findet die Datei schon geändert
                f.write(content)
            tool(name, file_path=os.path.abspath(path))
            result("The file has been updated successfully.")
        elif "refused" in s:
            tool("Edit", file_path=os.path.abspath(s["refused"]))
            result("<tool_use_error>String to replace not found in file.</tool_use_error>", is_error=True)
        elif "hand" in s:
            with open(s["hand"][0], "w", encoding="utf-8") as f:
                f.write(s["hand"][1])
        elif "rm" in s:
            os.unlink(s["rm"])
        elif "answer" in s:
            answer = s["answer"]
            tool("StructuredOutput", **answer)
        elif "hang" in s:
            block_forever()
        elif "fail" in s:
            sub, text = s["fail"]
            emit({**base, "subtype": sub, "is_error": True, **({"result": text} if sub == "success" else {"errors": [text]})})
            return 1
    out = {"result": last} if answer is None else {"result": json.dumps(answer), "structured_output": answer}
    emit({**base, "subtype": "success", "is_error": False, **out})
    return 0


def main():
    argv = sys.argv[1:]
    if "--version" in argv:
        print("2.1.355 (Claude Code)")
        return 0
    if argv[:2] == ["auth", "status"]:   # so wie das echte Programm: mit Angaben, die die App nicht braucht
        signed_in = os.environ.get("FAKE_CLAUDE_LOGGED_IN", "1") == "1"
        print(json.dumps({"loggedIn": signed_in, "email": "jemand@example.org"}, indent=2))
        return 0 if signed_in else 1
    mode = os.environ.get("FAKE_CLAUDE_MODE", "json")
    stdin = sys.stdin.read()
    log = os.environ.get("FAKE_CLAUDE_LOG")
    if log:
        entry = {"argv": argv, "stdin": stdin, "cwd": os.getcwd(), "token": "THEBRAIN_TOKEN" in os.environ,
                 "pgid_is_own": os.getpgid(0) == os.getpid()}
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    hold = os.environ.get("FAKE_CLAUDE_HOLD_FD")
    session = os.environ.get("FAKE_CLAUDE_SESSION", "sitzung-1")
    if hold:  # Enkel, der dieselbe Gruppe teilt und die Dateinummer offen hält
        fd = int(hold)
        subprocess.Popen([sys.executable, "-c", "import os; r, w = os.pipe(); os.read(r, 1)"], pass_fds=(fd,))
    noise = int(os.environ.get("FAKE_CLAUDE_STDERR", "0"))
    if noise:
        sys.stderr.write("Warnung: Beispiel\n" * (noise // 18 + 1))
        sys.stderr.flush()
    if mode == "hang":
        block_forever()
        return 0
    if mode == "error":
        sys.stderr.write("Absichtlicher Fehler\n")
        print(json.dumps({"type": "result", "is_error": True, "result": os.environ.get("FAKE_CLAUDE_ERROR", "Nicht angemeldet.")}))
        return 1
    if mode == "garbage":
        print("kein json")
        return 0
    if mode == "json":
        out = json.loads(os.environ.get("FAKE_CLAUDE_OUTPUT", "{}"))
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
                          "result": json.dumps(out), "structured_output": out, "permission_denials": []}))
        return 0
    if mode == "script":
        level = argv[argv.index("--permission-mode") + 1] if "--permission-mode" in argv else ""
        return play(json.loads(os.environ["FAKE_CLAUDE_SCRIPT"]), session, {"manual": "default"}.get(level, level))
    # stream
    emit({"type": "system", "subtype": "init", "session_id": session, "permissionMode": "acceptEdits",
          "model": "claude-test"})
    emit({"type": "stream_event", "event": {}})
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Ich lese die Notiz."},
                                                       {"type": "tool_use", "name": "Read",
                                                        "input": {"file_path": "Notiz.md"}}]}})
    emit({"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}})
    write = os.environ.get("FAKE_CLAUDE_WRITE")
    if write:
        with open(write, "a", encoding="utf-8") as f:
            f.write("\nGeändert von Claude.\n")
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit",
                                                            "input": {"file_path": write}}]}})
    if mode == "stream_hang":
        block_forever()
        return 0
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Fertig.\n\nOffene Fragen: keine"}]}})
    emit({"type": "result", "subtype": "success", "is_error": False, "session_id": session, "duration_ms": 1234,
          "total_cost_usd": 0.01, "result": "Fertig.",
          "permission_denials": [{"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "ls"}}]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
