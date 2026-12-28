"""Claude Code finden und aufrufen: die einzige Stelle, über die die App mit Claude spricht. Schwester: codex.py.

Regeln:
- Nie --bare (dann gelten weder die Abo-Anmeldung noch CLAUDE.md), nie --dangerously-skip-permissions.
- Rechte je Stufe als feste Argumentliste (PERMISSIONS), nie mit Befehlen (Bash) oder Web-Werkzeugen. Immer
  --permission-prompts none: Was eine Rückfrage bräuchte, wird abgelehnt. Bewusst ohne --allowedTools: Ein dort erlaubtes
  Werkzeug gilt auch außerhalb des Startordners. Ohne die Liste bleiben Lesen und Ändern im Startordner.
- Darin sperren die Muster aus sperren.py noch alles neben wiki/ gegen Änderungen und „Nicht einlesen“ auch gegen Lesen.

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
import subprocess
import unicodedata
from pathlib import Path

from . import laden, ort, prozess, settings, sperren
from .prozess import AiError, short
from .scan import rule_matcher

ID, NAME, PROGRAM = "claude", "Claude", "Claude Code"
RESUMES = True          # Eine Nachfrage kann in derselben Sitzung weitergehen.
DEFAULT_PATHS = ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude")
LOGIN_SHELL = ("/bin/zsh", "-lc", "command -v claude")
OUTPUT_MAX = 8 * 1024 * 1024
PATH_KEYS = ("file_path", "path", "notebook_path")
REFUSED = "<tool_use_error>"        # so beginnt die Antwort, wenn Claude Code einen Aufruf ablehnt, bevor er etwas tut
TOOLS_READ = "Read,Glob,Grep"
PERMISSIONS = {
    "lesen": ["--tools", TOOLS_READ, "--permission-mode", "manual"],
    "bearbeiten": ["--tools", TOOLS_READ + ",Edit,Write", "--permission-mode", "acceptEdits"],
}
EXPECTED_MODE = {"lesen": ("manual", "default"), "bearbeiten": ("acceptEdits",)}
BASE_ARGS = ["--output-format", "stream-json", "--verbose", "--include-partial-messages", "--permission-prompts", "none",
             "--strict-mcp-config", "--disable-slash-commands"]
_VERSION = re.compile(r"(\d+\.\d+\.\d+)")
_SESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,99}$")
_PATTERN = re.compile(r"/[^()\x00-\x1f]{1,1000}")


def find_claude(stored: dict, which=prozess.executable, runner=prozess.default_runner, expand=os.path.expanduser):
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


def locate(home, which=prozess.executable, runner=prozess.default_runner) -> str:
    """Pfad zu Claude Code oder AiError. Ein neuer Fund wird gemerkt, die Anmelde-Shell braucht nämlich lange."""
    stored = settings.load(home)
    path = find_claude(stored, which, runner)
    if not path:
        raise AiError(ort.wording("Claude Code wurde auf diesem Mac nicht gefunden.", f"Claude Code fehlt noch auf der NAS. {laden.CLAUDE.problem}")
                              + ort.wording(" Der Weg dorthin steht unter Einstellungen → KI.", ""))
    if not stored["claude_path"] and path != stored["claude_found"]:
        try:
            settings.remember_found(home, path)
        except OSError:
            pass
    return path


def known(home) -> str:
    """Der Pfad, soweit er ohne Suchen feststeht, sonst "". Auf der NAS und am eigenen Ort muss dort auch etwas liegen."""
    stored = settings.load(home)
    if own := stored["claude_path"]:
        return own if prozess.executable(os.path.expanduser(own)) else ""
    if ort.on_nas():
        return next(filter(prozess.executable, (os.environ.get("THEBRAIN_CLAUDE", ""), stored["claude_found"])), "")
    return stored["claude_found"]       # liegt es dort nicht mehr, sucht locate() neu


def version(path: str, runner=prozess.default_runner) -> str:
    """Versionsnummer wie „2.1.355“ oder "" (nicht ermittelbar)."""
    code, out = runner([path, "--version"], None)
    m = _VERSION.search(out or "") if code == 0 else None
    return m.group(1) if m else ""


def signed_in(home, path: str, runner=prozess.default_runner):
    """Ist Claude Code angemeldet? True, False oder None (nicht zu ermitteln). Mehr wird aus der Auskunft nicht gelesen.
    home braucht nur Codex."""
    _, out = runner([path, "auth", "status"], None)
    try:
        found = json.loads(out or "")
    except ValueError:
        return None
    value = found.get("loggedIn") if isinstance(found, dict) else None
    return value if isinstance(value, bool) else None


def child_env(path: str, env=None) -> dict:
    """Umgebung für Claude Code, ohne eigenes Gedächtnis: Das gilt je Repo und trüge Wissen von einem Brain ins nächste."""
    return prozess.child_env(path, env, CLAUDE_CODE_DISABLE_AUTO_MEMORY="1")


def _popen(path, cwd, args, popen, env=None):
    return prozess.start([path, "-p", *args], cwd, child_env(path, env), PROGRAM, popen)


# Was Claude Code meldet → (Grund, Satz für den Menschen, vielleicht ein anderer für die NAS). Der Grund entscheidet, ob ein
# späterer Versuch lohnt, und ob die andere KI einspringen kann.
_BUSY = "Claude ist gerade überlastet. Versuch es später noch einmal."
_REASONS = (
    ("login", re.compile(r"/login|not logged in|invalid api key|oauth token|authentication_error", re.I),
     "Claude Code ist auf diesem Mac nicht angemeldet. Öffne das Programm Terminal, gib „claude“ ein und melde dich an.",
     "Claude Code ist auf der NAS nicht angemeldet, oder der Schlüssel ist abgelaufen. Wie du einen neuen einträgst, steht "
     "unter Einstellungen → KI."),
    # Kurz gebremst ist nicht leer: „Server is temporarily limiting requests (not your usage limit)“
    ("busy", re.compile(r"temporarily limiting requests|not your usage limit", re.I), _BUSY),
    # „You've hit your 5-hour limit · resets 3pm“, ebenso weekly, session, Opus oder monthly spend
    ("limit", re.compile(r"usage limit|hit your (?:\S+ ){0,6}limit|out of (?:extra usage|usage credits)|limit reached|rate_limit", re.I),
     "Dein Claude-Kontingent ist gerade aufgebraucht."),
    ("busy", re.compile(r"overloaded|\b529\b|\b50[0234]\b", re.I), _BUSY),
    ("offline", re.compile(r"connection error|fetch failed|ENOTFOUND|ECONN|ETIMEDOUT|network", re.I),
     "Keine Verbindung zu Claude. Ist der Mac online?", "Keine Verbindung zu Claude. Ist die NAS online?"),
    ("turns", re.compile(r"maximum number of turns", re.I),
     "Der Lauf hat die Obergrenze an Schritten erreicht und wurde beendet."),
)


def explain(text: str) -> tuple:
    """(Grund, Meldung). Unbekanntes bleibt, wie es ist, mit leerem Grund."""
    text = short(text, 500)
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
    out, err = prozess.talk(proc, prompt, timeout, PROGRAM)
    try:
        data = json.loads(out[:OUTPUT_MAX].decode("utf-8", errors="replace") or "null")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        detail = short(err.decode("utf-8", errors="replace")) if err else ""
        raise AiError("Claude Code hat keine lesbare Antwort geliefert." + (f" ({detail})" if detail else ""))
    if data.get("is_error") or proc.returncode not in (0, None) and "structured_output" not in data:
        reason, message = explain(data.get("result") or "")
        raise AiError(message, reason)
    return data


def ask_json(home, path: str, cwd, system: str, text: str, schema: dict, timeout: float = 180, model: str = "",
             popen=subprocess.Popen, on_start=None) -> dict:
    """Eine einzelne Frage ohne Werkzeuge: Claude sieht nur den Text und antwortet nach dem Schema. home braucht nur Codex."""
    args = ["--output-format", "json", "--json-schema", json.dumps(schema, separators=(",", ":")), "--tools", "",
            "--no-session-persistence", "--permission-prompts", "none", "--strict-mcp-config", "--disable-slash-commands"]
    if model:
        args += ["--model", model]
    data = run_json(path, cwd, system + "\n\n" + text, args, timeout, popen, on_start)
    return prozess.find_answer(data.get("structured_output"), data.get("result"), NAME)


def try_out(home, path: str, timeout: float = 90, popen=subprocess.Popen) -> None:
    """Stellt Claude eine winzige Frage. Nur so zeigt sich, ob der Schlüssel der NAS wirklich gilt: „claude auth status“ sagt
    auch bei einem falschen „angemeldet“. AiError, wenn keine Antwort kommt."""
    ask_json(home, path, home, *prozess.TRY, timeout, "haiku", popen)


# --- Läufe ----------------------------------------------------------------------------------------
def args(level: str, resume: str = "", model: str = "", max_turns: int = 0, schema=None, protect=(), hide=(), skip=()) -> list:
    """protect sperrt Dateien und Ordner gegen Änderungen, hide auch gegen Lesen, skip nennt Regeldateien, die Claude Code
    nicht von selbst laden soll."""
    if level not in PERMISSIONS:
        raise ValueError("Unbekannte Rechte-Stufe.")
    out = [*BASE_ARGS, *PERMISSIONS[level]]
    if resume:
        if not isinstance(resume, str) or not _SESSION.match(resume):
            raise ValueError("Ungültige Sitzung.")
        out += ["--resume", resume]
    if model:
        if not prozess.MODEL.match(model):
            raise ValueError("Ungültiges Modell.")
        out += ["--model", model]
    if max_turns:
        out += ["--max-turns", str(int(max_turns))]
    if schema:
        out += ["--json-schema", json.dumps(schema, separators=(",", ":"))]
    if skip:
        out += ["--settings", json.dumps({"claudeMdExcludes": list(skip)})]
    if protect or hide:
        if not all(_PATTERN.fullmatch(p) for p in (*protect, *hide)):
            raise ValueError("Ungültiger Pfad in der Sperre.")
        out += ["--disallowedTools", *(f"Edit({p})" for p in protect), *(f"Read({p})" for p in hide)]
    return out


def _shown(order: prozess.Order) -> list:
    """Die Regeln, die in diesem Lauf gelten. Eine Ausnahme für eine einzelne Datei kennt Claude Code nicht, deshalb entfällt für
    sie die ganze Regel."""
    return [rule for rule in order.hidden if not any(map(rule_matcher([rule]), order.needs))]


def begin(home, path: str, folder, prompt: str, order: prozess.Order, popen=subprocess.Popen) -> prozess.Running:
    """Startet einen Lauf in diesem Ordner. Was er darf, steht in `order`."""
    proc = _popen(path, folder, args(
        order.level, order.resume, order.model, order.turns, order.schema,
        protect=sperren.WRITE if order.level == "bearbeiten" else (), hide=sperren.hidden(_shown(order), order.brain),
        skip=_rules_above(folder) if order.alone else ()), popen)
    prozess.feed(proc, prompt)

    def parse(line) -> list:
        events = parse_event(line)
        for ev in list(events):
            if ev["kind"] == "init" and ev["mode"] and ev["mode"] not in EXPECTED_MODE[order.level]:
                events.append({"kind": "note", "text": f"Claude Code meldet den Rechte-Modus „{ev['mode']}“ statt "
                               f"„{EXPECTED_MODE[order.level][0]}“. Was eine Freigabe bräuchte, wird abgelehnt."})
        return events
    return prozess.Running(proc, parse)


def _rules_above(folder) -> list:
    """Regeldateien, die Claude Code von selbst aus den Ordnern über dem Startordner lädt. Klammern und andere Zeichen, die in
    einem Muster etwas bedeuten, ersetzt ein Stern: Mit Schrägstrich davor findet Claude Code 2.1.355 solche Ordner nicht.
    Umlaute auch, denn auf der Platte kann ein „ü“ aus zwei Zeichen stehen."""
    above = [re.sub(r"[^\w/. -]+", "*", unicodedata.normalize("NFC", str(p)), flags=re.ASCII).rstrip("/") for p in Path(folder).absolute().parents]
    return [f"{p}/{name}" for p in above for name in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md", ".claude/rules/**")]


def _call(d: dict, field: str) -> dict:
    """Die Kennung eines Aufrufs. An ihr hängt später sein Ergebnis."""
    return {"call": d[field][:80]} if isinstance(d.get(field), str) and d[field] else {}


def _target(inp) -> str:
    if not isinstance(inp, dict):
        return ""
    for k in PATH_KEYS:
        if isinstance(inp.get(k), str) and inp[k]:
            return inp[k][:4096]
    for k in ("pattern", "command", "url"):
        if isinstance(inp.get(k), str) and inp[k]:
            return short(inp[k], 200)
    return ""


def parse_event(line) -> list:
    """Wandelt eine Zeile von stream-json in vereinfachte Ereignisse um (Liste, oft leer).

    {"kind": "init", "session", "mode", "model"}
    {"kind": "text", "text"}
    {"kind": "partial_start"} und {"kind": "partial", "text"}: derselbe Text, während er entsteht
    {"kind": "tool", "name", "target", "call"}
    {"kind": "failed", "call"}: Dieser Aufruf wurde abgelehnt, bevor er etwas ändern konnte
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
                out.append({"kind": "tool", "name": name, "target": _target(c.get("input")), **_call(c, "id")})
        return out
    if t == "user":
        msg = d.get("message") if isinstance(d.get("message"), dict) else {}
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        return [{"kind": "failed", **_call(c, "tool_use_id")} for c in content if isinstance(c, dict) and c.get("is_error") is True
                and _call(c, "tool_use_id") and REFUSED in json.dumps(c.get("content"))]
    if t == "result":
        denials, failed = [], []
        for x in d.get("permission_denials") or []:
            if isinstance(x, dict):
                name = str(x.get("tool_name") or "")[:80]
                denials.append({"tool": name, "target": _target(x.get("tool_input"))})
                failed += [{"kind": "failed", **_call(x, "tool_use_id")}] if _call(x, "tool_use_id") else []
        cost, answer = d.get("total_cost_usd"), d.get("structured_output")
        text = str(d.get("result") or "") or "; ".join(str(e) for e in d.get("errors") or [])
        return [*failed, {"kind": "result", "session": str(d.get("session_id") or ""),
                 "duration_ms": d.get("duration_ms") if isinstance(d.get("duration_ms"), (int, float)) else None,
                 "cost": cost if isinstance(cost, (int, float)) else None,
                 "text": text[:50000], "answer": answer if isinstance(answer, dict) else None,
                 "subtype": str(d.get("subtype") or "")[:80], "error": bool(d.get("is_error")),
                 "denials": denials[:200]}]
    return []
