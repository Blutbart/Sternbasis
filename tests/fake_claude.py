"""Ersatz für Claude Code in Tests. Gibt feste Ereignisse aus, ohne Netz und ohne Pausen.

Steuerung über Umgebungsvariablen:
  FAKE_CLAUDE_MODE    json (Standard) | stream | error | hang | stream_hang | garbage
  FAKE_CLAUDE_OUTPUT  JSON für "structured_output" (Modus json)
  FAKE_CLAUDE_LOG     Datei: Befehlszeile, Standardeingabe, Ordner und ob THEBRAIN_TOKEN gesetzt ist (JSON)
  FAKE_CLAUDE_HOLD_FD Dateinummer, die ein Kindprozess offen hält (zum Prüfen, ob die Gruppe beendet wurde)
  FAKE_CLAUDE_SESSION Sitzungskennung im Ergebnis (Standard „sitzung-1“)
  FAKE_CLAUDE_WRITE   Datei (relativ zum Ordner), die im Modus stream geschrieben wird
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


def main():
    argv = sys.argv[1:]
    if "--version" in argv:
        print("2.1.332 (Claude Code)")
        return 0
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
        print(json.dumps({"type": "result", "is_error": True, "result": "Nicht angemeldet."}))
        return 1
    if mode == "garbage":
        print("kein json")
        return 0
    if mode == "json":
        out = json.loads(os.environ.get("FAKE_CLAUDE_OUTPUT", "{}"))
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
                          "result": json.dumps(out), "structured_output": out, "permission_denials": []}))
        return 0
    # stream
    def emit(obj):
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()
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
