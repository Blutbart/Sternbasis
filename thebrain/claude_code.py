"""Claude Code finden und aufrufen: die einzige Stelle, über die die App mit Claude spricht.

Regeln:
- Der Auftrag geht immer über die Standardeingabe, nie über die Befehlszeile (dort wäre er für andere
  Programme sichtbar und in der Länge begrenzt).
- Claude Code läuft in einer eigenen Prozessgruppe; Abbrechen beendet die ganze Gruppe.
- Die Umgebung enthält kein THEBRAIN_TOKEN. PATH wird um die üblichen Orte ergänzt (Apps vom Dock haben
  nicht den PATH des Terminals).
- Nie --bare (dann gelten weder die Abo-Anmeldung noch CLAUDE.md), nie --dangerously-skip-permissions.

Geprüft mit Claude Code 2.1.355: --output-format json liefert ein Objekt mit "structured_output" (bei
--json-schema), "result", "is_error", "session_id", "permission_denials". stream-json liefert Zeilen mit
type "system" (subtype "init" mit "permissionMode"; „manual“ meldet sich dort als „default“), "assistant" (Inhalte
"text", "tool_use"), "user" ("tool_result"), mit --include-partial-messages "stream_event" (Text in Stückchen) und
"result"; dazu weitere Arten, die hier übersprungen werden. Endet ein Lauf an --max-turns, hat das Ergebnis
subtype "error_max_turns" und statt "result" eine Liste "errors".
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
from pathlib import Path

from . import claude_laden, ort, settings

DEFAULT_PATHS = ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude")
EXTRA_PATH = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin")
LOGIN_SHELL = ("/bin/zsh", "-lc", "command -v claude")
SECRET_ENV = ("THEBRAIN_TOKEN",)
CAFFEINATE = "/usr/bin/caffeinate"
KILL_GRACE = 5.0
OUTPUT_MAX = 8 * 1024 * 1024
PATH_KEYS = ("file_path", "path", "notebook_path")
_VERSION = re.compile(r"(\d+\.\d+\.\d+)")


class ClaudeCodeError(Exception):
    pass


def _executable(p: str) -> bool:
    return bool(p) and os.path.isabs(p) and os.path.isfile(p) and os.access(p, os.X_OK)


def default_runner(args, input_text=None, timeout=15):
    try:
        r = subprocess.run(args, input=input_text, capture_output=True, text=True, timeout=timeout,
                           stdin=None if input_text is not None else subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return r.returncode, r.stdout


def find_claude(stored: dict, which=_executable, runner=default_runner, expand=os.path.expanduser):
    """Pfad zu claude: Einstellung, Vorgabe des Containers, gemerkter Fund, übliche Orte, zuletzt die Anmelde-Shell. Sonst None."""
    own = (stored or {}).get("claude_path") or ""
    if own:
        p = expand(own)
        return p if which(p) else None  # eigener Pfad gilt allein: kein stilles Ausweichen
    found = (stored or {}).get("claude_found") or ""
    candidates = [p for p in (os.environ.get("THEBRAIN_CLAUDE", ""), expand(found) if found else "") if p] + [expand(p) for p in DEFAULT_PATHS]
    for p in candidates:
        if which(p):
            return p
    code, out = runner(list(LOGIN_SHELL), None)
    if code == 0:
        for line in (out or "").splitlines():
            line = line.strip()
            if which(line):
                return line
    return None


def locate(home, which=_executable, runner=default_runner) -> str:
    """Pfad zu Claude Code oder ClaudeCodeError. Ein neuer Fund wird gemerkt, die Anmelde-Shell braucht nämlich lange."""
    stored = settings.load(home)
    path = find_claude(stored, which, runner)
    if not path:
        raise ClaudeCodeError(ort.wording("Claude Code wurde auf diesem Mac nicht gefunden.", f"Claude Code fehlt noch auf der NAS. {claude_laden.problem}")
                              + ort.wording(" Der Weg dorthin steht unter Einstellungen → Claude Code.", ""))
    if not stored["claude_path"] and path != stored["claude_found"]:
        try:
            settings.remember_found(home, path)
        except OSError:
            pass
    return path


def version(path: str, runner=default_runner) -> str:
    """Versionsnummer wie „2.1.355“ oder "" (nicht ermittelbar)."""
    code, out = runner([path, "--version"], None)
    m = _VERSION.search(out or "") if code == 0 else None
    return m.group(1) if m else ""


def signed_in(path: str, runner=default_runner):
    """Ist Claude Code angemeldet? True, False oder None (nicht zu ermitteln). Mehr wird aus der Auskunft nicht gelesen."""
    _, out = runner([path, "auth", "status"], None)
    try:
        found = json.loads(out or "")
    except ValueError:
        return None
    value = found.get("loggedIn") if isinstance(found, dict) else None
    return value if isinstance(value, bool) else None


def child_env(path: str, env=None) -> dict:
    """Umgebung für Claude Code: ohne Zugangsdaten der App, ohne eigenes Gedächtnis, PATH ergänzt."""
    env = dict(os.environ if env is None else env)
    for k in SECRET_ENV:
        env.pop(k, None)
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"    # Sein Gedächtnis gilt je Repo und trüge Wissen von einem Brain ins nächste.
    parts = [str(Path(path).parent)] if path else []
    parts += [os.path.expanduser(p) for p in EXTRA_PATH]
    parts += [p for p in env.get("PATH", "").split(os.pathsep) if p]
    seen, clean = set(), []
    for p in parts:
        if p not in seen:
            seen.add(p)
            clean.append(p)
    env["PATH"] = os.pathsep.join(clean)
    return env


def _popen(path, cwd, args, popen, env=None):
    if not _executable(path) and popen is subprocess.Popen:
        raise ClaudeCodeError("Claude Code wurde nicht gefunden.")
    try:
        return popen([path, "-p", *args], cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE, start_new_session=True, env=child_env(path, env))
    except OSError as e:
        raise ClaudeCodeError(f"Claude Code ließ sich nicht starten: {e.strerror or e}") from None


def kill_group(proc, grace: float = KILL_GRACE) -> None:
    """SIGTERM an die ganze Prozessgruppe, nach grace Sekunden SIGKILL. Wartet mit wait().

    Die Gruppe hat die Kennung des gestarteten Prozesses (start_new_session); so werden auch Kinder erreicht,
    wenn der Hauptprozess schon beendet ist."""
    own = os.getpgid(0)
    group = proc.pid if proc.pid != own else None

    def signal_group(sig):
        if group is None:
            return
        try:
            os.killpg(group, sig)
        except (ProcessLookupError, PermissionError):
            pass
    signal_group(signal.SIGTERM)
    if group is None:
        try:
            proc.terminate()
        except OSError:
            pass
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    signal_group(signal.SIGKILL)  # auch Kinder, die SIGTERM überlebt haben
    try:
        proc.kill()
    except OSError:
        pass
    proc.wait()
    close_pipes(proc)


def stop_group(proc, grace: float = KILL_GRACE) -> None:
    """Wie kill_group, aber ohne zu warten (für einen anderen Faden, der den Prozess liest):
    SIGTERM an die Gruppe sofort, SIGKILL nach grace Sekunden, falls dann noch jemand lebt."""
    if proc.pid == os.getpgid(0):
        return

    def send(sig):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
    send(signal.SIGTERM)
    t = threading.Timer(grace, send, args=(signal.SIGKILL,))
    t.daemon = True
    t.start()


def close_pipes(proc) -> None:
    for f in (proc.stdin, proc.stdout, proc.stderr):
        try:
            if f:
                f.close()
        except OSError:
            pass


def _short(text, limit=300) -> str:
    text = " ".join(str(text or "").split())
    return text[:limit]


# Was Claude Code meldet → (Grund, Satz für den Menschen, vielleicht ein anderer für die NAS). Der Grund entscheidet, ob ein
# späterer Versuch lohnt.
_REASONS = (
    ("login", re.compile(r"/login|not logged in|invalid api key|oauth token|authentication_error", re.I),
     "Claude Code ist auf diesem Mac nicht angemeldet. Öffne das Programm Terminal, gib „claude“ ein und melde dich an.",
     "Claude Code ist auf der NAS nicht angemeldet, oder der Schlüssel ist abgelaufen. Wie du einen neuen einträgst, steht "
     "unter Einstellungen → Claude Code."),
    ("limit", re.compile(r"usage limit|hit your limit|limit reached|rate_limit", re.I),
     "Dein Claude-Kontingent ist gerade aufgebraucht."),
    ("busy", re.compile(r"overloaded|\b529\b|\b50[0234]\b", re.I), "Claude ist gerade überlastet. Versuch es später noch einmal."),
    ("offline", re.compile(r"connection error|fetch failed|ENOTFOUND|ECONN|ETIMEDOUT|network", re.I),
     "Keine Verbindung zu Claude. Ist der Mac online?", "Keine Verbindung zu Claude. Ist die NAS online?"),
    ("turns", re.compile(r"maximum number of turns", re.I),
     "Der Lauf hat die Obergrenze an Schritten erreicht und wurde beendet."),
)


def explain(text: str) -> tuple:
    """(Grund, Meldung). Unbekanntes bleibt, wie es ist, mit leerem Grund."""
    text = _short(text, 500)
    for reason, pattern, *messages in _REASONS:
        if pattern.search(text):
            message = ort.wording(messages[0], messages[-1])
            return reason, message + (f" ({text})" if reason == "limit" else "")
    return "", text or "Claude Code meldet einen Fehler."


def run_json(path: str, cwd, prompt: str, args: list, timeout: float, popen=subprocess.Popen, on_start=None,
             env=None) -> dict:
    """Startet `claude -p <args>` mit dem Auftrag über die Standardeingabe und liefert das Ergebnis-Objekt
    von --output-format json. on_start(proc) bekommt den Prozess (zum Abbrechen von außen)."""
    proc = _popen(path, cwd, args, popen, env)
    if on_start:
        on_start(proc)
    try:
        out, err = proc.communicate(prompt.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_group(proc)
        raise ClaudeCodeError("Claude Code hat zu lange gebraucht und wurde abgebrochen.") from None
    except BaseException:
        kill_group(proc)
        raise
    close_pipes(proc)
    if proc.returncode is not None and proc.returncode < 0:
        raise ClaudeCodeError("Claude Code wurde abgebrochen.")
    try:
        data = json.loads(out[:OUTPUT_MAX].decode("utf-8", errors="replace") or "null")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        detail = _short(err.decode("utf-8", errors="replace")) if err else ""
        raise ClaudeCodeError("Claude Code hat keine lesbare Antwort geliefert." + (f" ({detail})" if detail else ""))
    if data.get("is_error") or proc.returncode not in (0, None) and "structured_output" not in data:
        raise ClaudeCodeError(explain(data.get("result") or "")[1])
    return data


def ask_json(path: str, cwd, system: str, text: str, schema: dict, timeout: float = 180, model: str = "",
             popen=subprocess.Popen, on_start=None) -> dict:
    """Eine einzelne Frage ohne Werkzeuge: Claude sieht nur den Text und antwortet nach dem Schema."""
    args = ["--output-format", "json", "--json-schema", json.dumps(schema, separators=(",", ":")), "--tools", "",
            "--no-session-persistence", "--permission-prompts", "none", "--strict-mcp-config", "--disable-slash-commands"]
    if model:
        args += ["--model", model]
    data = run_json(path, cwd, system + "\n\n" + text, args, timeout, popen, on_start)
    return find_answer(data.get("structured_output"), data.get("result"))


def try_out(path: str, cwd, timeout: float = 90, popen=subprocess.Popen) -> None:
    """Stellt Claude eine winzige Frage. Nur so zeigt sich, ob der Schlüssel der NAS wirklich gilt: „claude auth status“ sagt
    auch bei einem falschen „angemeldet“. ClaudeCodeError, wenn keine Antwort kommt."""
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
    ask_json(path, cwd, "Das ist eine Prüfung der Verbindung.", "Antworte mit ok = true.", schema, timeout, "haiku", popen)


def find_answer(structured, text) -> dict:
    """Die Antwort nach Schema; fehlt sie, das letzte JSON-Objekt im Text. Sonst ClaudeCodeError."""
    if isinstance(structured, dict):
        return structured
    text = str(text or "").strip()
    fences = re.findall(r"```(?:json)?\s*\n(.*?)```", text, re.S)
    for part in [text, *reversed(fences), text[text.find("{"):text.rfind("}") + 1]]:
        try:
            data = json.loads(part)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise ClaudeCodeError("Claude hat keine lesbare Antwort geliefert.")


def start_stream(path: str, cwd, prompt: str, args: list, popen=subprocess.Popen, env=None):
    """Startet `claude -p <args>` (stream-json), schreibt den Auftrag in die Standardeingabe und schließt sie.
    Liefert den Prozess; die Ereignisse kommen zeilenweise aus proc.stdout."""
    proc = _popen(path, cwd, args, popen, env)
    try:
        proc.stdin.write(prompt.encode("utf-8"))
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    return proc


def keep_awake(pid: int, popen=subprocess.Popen, platform: str = sys.platform, tool: str = CAFFEINATE):
    """Solange der Prozess läuft, schläft der Mac nicht von selbst ein (Zuklappen und der Ruhezustand von Hand gehen
    weiter). Das übernimmt das Bordmittel caffeinate, es endet mit dem Prozess. Ohne geht es auch, nur weniger sicher."""
    if platform != "darwin" or not _executable(tool):
        return None
    try:
        helper = popen([tool, "-i", "-w", str(pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    waiting = threading.Thread(target=helper.wait, daemon=True)   # nimmt den beendeten Helfer ab
    waiting.start()
    return waiting


def _target(inp) -> str:
    if not isinstance(inp, dict):
        return ""
    for k in PATH_KEYS:
        if isinstance(inp.get(k), str) and inp[k]:
            return inp[k][:4096]
    for k in ("pattern", "command", "url"):
        if isinstance(inp.get(k), str) and inp[k]:
            return _short(inp[k], 200)
    return ""


def parse_event(line) -> list:
    """Wandelt eine Zeile von stream-json in vereinfachte Ereignisse um (Liste, oft leer).

    {"kind": "init", "session", "mode", "model"}
    {"kind": "text", "text"}
    {"kind": "partial_start"} und {"kind": "partial", "text"}: derselbe Text, während er entsteht
    {"kind": "tool", "name", "target"}
    {"kind": "result", "session", "duration_ms", "cost", "text", "answer", "subtype", "error", "denials"}
    Unbekannte oder kaputte Zeilen werden übersprungen.
    """
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="replace")
    try:
        d = json.loads(line)
    except (ValueError, TypeError):
        return []
    if not isinstance(d, dict):
        return []
    t = d.get("type")
    if t == "system" and d.get("subtype") == "init":
        return [{"kind": "init", "session": str(d.get("session_id") or ""), "mode": str(d.get("permissionMode") or ""),
                 "model": str(d.get("model") or "")}]
    if t == "stream_event":
        ev = d.get("event") if isinstance(d.get("event"), dict) else {}
        block, delta = ev.get("content_block"), ev.get("delta")
        if ev.get("type") == "content_block_start" and isinstance(block, dict) and block.get("type") == "text":
            return [{"kind": "partial_start"}]
        if ev.get("type") == "content_block_delta" and isinstance(delta, dict) and isinstance(delta.get("text"), str):
            return [{"kind": "partial", "text": delta["text"]}]
        return []
    if t == "assistant":
        msg = d.get("message") if isinstance(d.get("message"), dict) else {}
        out = []
        for c in msg.get("content") or []:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "text" and isinstance(c.get("text"), str) and c["text"].strip():
                out.append({"kind": "text", "text": c["text"][:20000]})
            elif c.get("type") == "tool_use":
                name = str(c.get("name") or "")[:80]
                out.append({"kind": "tool", "name": name, "target": _target(c.get("input"))})
        return out
    if t == "result":
        denials = []
        for x in d.get("permission_denials") or []:
            if isinstance(x, dict):
                name = str(x.get("tool_name") or "")[:80]
                denials.append({"tool": name, "target": _target(x.get("tool_input"))})
        cost, answer = d.get("total_cost_usd"), d.get("structured_output")
        text = str(d.get("result") or "") or "; ".join(str(e) for e in d.get("errors") or [])
        return [{"kind": "result", "session": str(d.get("session_id") or ""),
                 "duration_ms": d.get("duration_ms") if isinstance(d.get("duration_ms"), (int, float)) else None,
                 "cost": cost if isinstance(cost, (int, float)) else None,
                 "text": text[:50000], "answer": answer if isinstance(answer, dict) else None,
                 "subtype": str(d.get("subtype") or "")[:80], "error": bool(d.get("is_error")),
                 "denials": denials[:200]}]
    return []
