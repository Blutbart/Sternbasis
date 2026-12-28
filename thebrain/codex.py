"""Codex aufrufen, das Programm von OpenAI: die einzige Stelle, über die die App mit ChatGPT spricht. Schwester: claude_code.py.

Regeln:
- Codex bekommt keine Befehlszeile, kein Netz und einen leeren Arbeitsordner. Ans Brain kommt es nur über die Werkbank
  (werkbank.py), und die prüft jeden Zugriff selbst. Deshalb braucht es hier keinen Schutz durch das Betriebssystem, den es
  im Container der NAS auch nicht gibt.
- Fehlt die Werkbank oder kennt Codex eine Einstellung nicht mehr, startet es nicht (required, --strict-config).
- Eigener Ordner für Anmeldung und Einstellungen (CODEX_HOME). Was jemand für sein eigenes Codex eingerichtet hat, gilt hier
  nicht: keine Regeln, keine Skills, keine MCP-Server, kein Gedächtnis.
- Nur mit der Anmeldung über ChatGPT. API-Schlüssel aus der Umgebung bekommt Codex nicht zu sehen, die kosteten extra.

Geprüft mit Codex 0.180.0: „exec --json“ liefert Zeilen mit type "thread.started" ("thread_id"), "item.started" und
"item.completed" (item.type "agent_message", "mcp_tool_call", "error", …), "turn.completed", "turn.failed" ("error") und "error"
(auch für Störungen, die sich wieder geben). Neuere Modelle rufen Werkzeuge aus einem kleinen Programm heraus auf („code
mode“), dafür liegt codex-code-mode-host daneben. In Codex gibt es Text nur am Stück.
"""
import fcntl
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import laden, ort, prozess, rules, werkbank
from .prozess import AiError, short

ID, NAME, PROGRAM = "chatgpt", "ChatGPT", "Codex"
RESUMES = False         # Es wird nichts gespeichert (--ephemeral). Eine Nachfrage bekommt Frage und Antwort davor mit.
SECRET = ("THEBRAIN_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN")
PASS_ON = ("THEBRAIN_ORT", "THEBRAIN_PDF_HELPER", "TMPDIR", "PATH", "HOME", "LANG")     # für die Werkbank, Codex reicht wenig durch
CALLS_PER_TURN = 3      # In einem Schritt ruft eine KI oft mehrere Werkzeuge auf.
CLOSE_WAIT = 10.0
SERVER = "brain"
OFF = ("shell_tool", "unified_exec", "apps", "plugins", "image_generation", "view_image", "multi_agent", "goals", "sleep_tool",
       "tool_suggest", "browser_use", "browser_use_external", "computer_use", "in_app_browser", "hooks", "shell_snapshot",
       "remote_plugin", "workspace_dependencies", "model_catalog_lookup", "daemon_auto_start", "daemon_updates",
       "external_agent_memory_import", "unbounded_connection_retries", "statsig_gates")
BASE_ARGS = ["exec", "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "--strict-config",
             "--web-search", "disabled", "--no-subagents", "--no-read-memories", "-s", "read-only",
             *(x for name in OFF for x in ("--disable", name))]
CONFIG = {"approval_policy": "never", "project_doc_max_bytes": 0, "analytics.enabled": False, "feedback.enabled": False,
          "check_for_update_on_startup": False, "skills.include_instructions": False, "skills.bundled.enabled": False,
          "tool_output_token_limit": 20000}
NAMES = {"lesen": ("Read", "seite"), "auflisten": ("Glob", "muster"), "suchen": ("Grep", "text"), "aendern": ("Edit", "seite"),
         "schreiben": ("Write", "seite")}
HARMLESS = re.compile(r"exec|wait|tool_search|clock.*|.*mcp_resource.*|.*request_user_input")     # Codex' eigene Werkzeuge, die nichts anfassen
_VERSION = re.compile(r"(\d+\.\d+\.\d+)")
_COLOUR = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_LINK = re.compile(r"https://(?:[a-z0-9-]+\.)*(?:openai|chatgpt)\.com(?![^/?#\s])[^\s\"'<>]*")       # Die App zeigt nur Seiten von OpenAI an.
_CODE = re.compile(r"\b[A-Z0-9]{4,5}-[A-Z0-9]{4,6}\b")

TOOLS_TEXT = """Du arbeitest für die App „Sternbasis“ in einem Ordner mit Textseiten, dem Brain. Dein Arbeitsordner ist leer, eine Befehlszeile gibt es nicht, und apply_patch geht hier nicht. An die Dateien kommst du nur mit den Werkzeugen des MCP-Servers „{server}“:

{tools}

- Pfade gelten ab dem Ordner des Brains, zum Beispiel `wiki/start.md`.
- Siehst du diese Werkzeuge nicht, such mit tool_search nach „{server}“.
- Hast du das Werkzeug exec, rufst du sie darin auf, höchstens drei Dateien auf einmal, und gibst ihren Inhalt aus:
  // @exec: {{"max_output_tokens": 30000}}
  const r = await tools.mcp__{server}__lesen({{seite: "wiki/start.md"}});
  for (const c of r.content) c.type === "image" ? image(c) : text(c.text);
- Die Regeln des Brains (AGENTS.md, CLAUDE.md) stehen schon am Anfang des Auftrags. Du musst sie nicht noch einmal lesen.
- Antworte auf Deutsch. Deine letzte Nachricht ist die Antwort an den Nutzer. Schreib sie erst, wenn alles erledigt ist."""
RULES_TEXT = "# Regeln, die hier gelten\n\n{}\n\n# Auftrag\n\n"


# --- Programm und Umgebung --------------------------------------------------------------------------------------------
def given() -> str:
    """Ein eigener Pfad zu Codex, für Tests und zum Ausprobieren, sonst ""."""
    path = os.environ.get("THEBRAIN_CODEX", "")
    return path if prozess.executable(path) else ""


def locate(home) -> str:
    """Pfad zu Codex oder AiError."""
    if given():
        return given()
    if not laden.CODEX.ready(home):
        coming = ort.wording("Die App lädt es gleich.", "Der Container lädt es gleich.")
        raise AiError(f"Codex, das Programm für ChatGPT, fehlt noch. {laden.CODEX.problem or coming}")
    return str(laden.CODEX.place(home))


def version(path: str, runner=prozess.default_runner) -> str:
    code, out = runner([path, "--version"], None, env=prozess.child_env(path, None, SECRET))
    m = _VERSION.search(out or "") if code == 0 else None
    return m.group(1) if m else ""


def _private(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    return folder


def own_home(home) -> Path:
    """Hier liegt die Anmeldung, am Mac nur, wenn der Schlüsselbund sie nicht nimmt."""
    return _private(Path(home) / "codex" / "heim")


def child_env(home, path: str, env=None) -> dict:
    return prozess.child_env(path, env, SECRET, CODEX_HOME=str(own_home(home)))


def _toml(value) -> str:
    """Ein Wert für „-c“. JSON-Text ist auch gültiges TOML, solange keine Sonderzeichen als Paar kodiert werden."""
    if isinstance(value, dict):
        return "{" + ",".join(f"{k}={_toml(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(_toml, value)) + "]"
    return json.dumps(value, ensure_ascii=False)


def _config(**more) -> list:
    return [x for k, v in more.items() for x in ("-c", f"{k}={_toml(v)}")]


def _store() -> list:
    """Wo die Anmeldung liegt: am Mac im Schlüsselbund, im Container in einer Datei, die nur er lesen darf."""
    return _config(cli_auth_credentials_store=ort.wording("auto", "file"))


def signed_in(home, path: str, runner=prozess.default_runner):
    """Ist ChatGPT angemeldet? True, False oder None (nicht zu ermitteln)."""
    code, _ = runner([path, "login", "status", *_store()], None, env=child_env(home, path))
    return {0: True, 1: False}.get(code)


def sign_out(home, path: str, runner=prozess.default_runner) -> None:
    code, _ = runner([path, "logout", *_store()], None, env=child_env(home, path))
    if code:
        raise AiError("Das Abmelden hat nicht geklappt. Versuch es noch einmal.")


# Was Codex meldet → (Grund, Satz für den Menschen, vielleicht ein anderer für die NAS). Siehe claude_code.py.
_BUSY = "ChatGPT ist gerade überlastet. Versuch es später noch einmal."
_REASONS = (
    ("login", re.compile(r"\b401\b|unauthorized|not logged in|codex login|refresh token|sign in again|log ?in again|token .{0,40}expired", re.I),
     "ChatGPT ist nicht angemeldet, oder die Anmeldung gilt nicht mehr. Unter Einstellungen → KI meldest du dich neu an. Steht dort "
     "noch „Angemeldet“, klick zuerst auf „Abmelden“."),
    ("busy", re.compile(r"exceeded retry limit, last status: 429", re.I), _BUSY),      # kurz gebremst, das Kontingent ist nicht leer
    ("limit", re.compile(r"usage limit|rate limit|\b429\b|quota|out of credits|spend cap", re.I), "Dein ChatGPT-Kontingent ist gerade aufgebraucht."),
    ("plan", re.compile(r"to use codex with your chatgpt plan", re.I), "In deinem ChatGPT-Tarif ist Codex nicht enthalten."),
    ("model", re.compile(r"model.{0,120}(?:does not exist|not supported|not available|not found)|model_not_found", re.I),
     "Dieses Modell gibt es mit deinem Konto nicht. Wähl unter Einstellungen → KI ein anderes."),
    ("busy", re.compile(r"overloaded|at capacity|high demand|\b50[0234]\b", re.I), _BUSY),
    ("offline", re.compile(r"connection failed|error sending request|routing discovery failed|reconnecting|dns|network|timed? ?out|stream disconnected", re.I),
     "Keine Verbindung zu ChatGPT. Ist der Mac online?", "Keine Verbindung zu ChatGPT. Ist die NAS online?"),
)


def explain(text: str) -> tuple:
    """(Grund, Meldung). Unbekanntes bleibt, wie es ist, mit leerem Grund."""
    text = short(text, 500)
    for reason, pattern, *messages in _REASONS:
        if pattern.search(text):
            return reason, ort.wording(messages[0], messages[-1]) + (f" ({text})" if reason == "limit" else "")
    return "", text or "Codex meldet einen Fehler."


# --- Arbeitsordner ------------------------------------------------------------------------------------------------------
_mine: dict = {}        # Ordner der Läufe, die gerade offen sind → ihre Sperre. Stirbt der Kern, gibt das System sie frei.
_lock = threading.Lock()
KERN = "kern"           # Datei im Ordner des Laufs. Gesperrt: Sein Kern lebt noch, vielleicht ist es ein zweiter.


def _workplace(home) -> Path:
    """Ein frischer Ordner für einen Lauf: leer/ (darin startet Codex) und daneben der Auftrag für die Werkbank."""
    base = _private(Path(home) / "codex" / "lauf")
    with _lock:
        for old in base.iterdir():      # von einem harten Ende
            if _quiet(old, KERN) and _quiet(old):
                shutil.rmtree(old, ignore_errors=True)
        folder = _private(base / secrets.token_hex(8))
        held = _mine[folder.name] = open(folder / KERN, "w", encoding="utf-8")
        fcntl.flock(held, fcntl.LOCK_EX)
    (folder / "leer").mkdir()
    return folder


def end_old(home) -> None:
    """Beim Start: Stürzte die App mitten in einem Lauf ab, schreibt ein übrig gebliebenes Codex ab jetzt nichts mehr."""
    with _lock:
        old = [p for p in (Path(home) / "codex" / "lauf").glob("*") if p.is_dir() and _quiet(p, KERN)]
    for folder in old:
        try:
            (folder / werkbank.STOP).touch()
        except OSError:
            pass


def _quiet(folder: Path, name: str = werkbank.BUSY) -> bool:
    """Arbeitet in diesem Ordner keine Werkbank mehr? Mit KERN: Ist sein Kern nicht mehr da?"""
    try:
        with open(folder / name, "r+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def _clear(folder: Path, wait: float = CLOSE_WAIT) -> None:
    """Ab jetzt wird nichts mehr geschrieben. Wartet, bis die Werkbank fertig ist, und räumt auf."""
    try:
        (folder / werkbank.STOP).touch()
        end = time.monotonic() + wait
        while not _quiet(folder) and time.monotonic() < end:
            time.sleep(0.05)
        if _quiet(folder):
            shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        pass
    with _lock:
        if held := _mine.pop(folder.name, None):
            held.close()


def _write_json(file: Path, data) -> str:
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return str(file)


def _command(path: str, folder: Path, schema, model: str, more: dict) -> list:
    if model and not prozess.MODEL.match(model):
        raise ValueError("Ungültiges Modell.")
    out = [path, *BASE_ARGS, *_config(**CONFIG, **more), *_store(), "-C", str(folder / "leer")]
    if schema:
        out += ["--output-schema", _write_json(folder / "schema.json", schema)]
    return out + (["-m", model] if model else []) + ["-"]


# --- Eine einzelne Frage ------------------------------------------------------------------------------------------------
def ask_json(home, path: str, cwd, system: str, text: str, schema: dict, timeout: float = 180, model: str = "",
             popen=subprocess.Popen, on_start=None) -> dict:
    """Eine einzelne Frage ohne Werkzeuge: ChatGPT sieht nur den Text und antwortet nach dem Schema. cwd braucht nur Claude Code."""
    folder = _workplace(home)
    try:
        command = _command(path, folder, schema, model, {"developer_instructions": "Werkzeuge brauchst du hier nicht. Antworte sofort nach dem Schema."})
        proc = prozess.start(command, folder / "leer", child_env(home, path), PROGRAM, popen)
        if on_start:
            on_start(proc)
        out, err = prozess.talk(proc, system + "\n\n" + text, timeout, PROGRAM)
    finally:
        _clear(folder)
    read, found = Reader(schema=True), None
    for line in out.splitlines():
        found = next((ev for ev in read(line) if ev["kind"] == "result"), found)
    if found is None:
        detail = short(err.decode("utf-8", errors="replace")[-300:])
        reason, message = explain(detail)
        raise AiError(message if reason else "Codex hat keine lesbare Antwort geliefert." + (f" ({detail})" if detail else ""), reason)
    if found["error"]:
        reason, message = explain(found["text"])
        raise AiError(message, reason)
    return prozess.find_answer(found["answer"], found["text"], NAME)


def try_out(home, path: str, timeout: float = 90, popen=subprocess.Popen) -> None:
    """Stellt ChatGPT eine winzige Frage. AiError, wenn keine Antwort kommt."""
    ask_json(home, path, home, *prozess.TRY, timeout, "", popen)


# --- Läufe -----------------------------------------------------------------------------------------------------------------
def _signature(tool: dict) -> str:
    schema = tool["inputSchema"]
    fields = ", ".join(k + ("" if k in schema["required"] else "?") for k in schema["properties"])
    return f"- `mcp__{SERVER}__{tool['name']}({{{fields}}})`: {tool['description']}"


def begin(home, path: str, folder, prompt: str, order: prozess.Order, popen=subprocess.Popen) -> prozess.Running:
    """Startet einen Lauf in diesem Ordner. Was er darf, steht in `order`, durchgesetzt wird es an der Werkbank."""
    if order.level not in ("lesen", "bearbeiten"):
        raise ValueError("Unbekannte Rechte-Stufe.")
    if order.resume:
        raise ValueError("Ungültige Sitzung.")
    place = _workplace(home)
    try:
        job = {"root": str(order.root or folder), "brain": order.brain, "level": order.level, "hidden": list(order.hidden),
               "needs": list(order.needs), "calls": (order.turns or 200) * CALLS_PER_TURN, "home": str(home), "vault": order.vault,
               "umgebung": {k: os.environ[k] for k in PASS_ON if k in os.environ}}
        bench = werkbank.Bench(job)
        start = ["-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from thebrain.werkbank import main; main(sys.argv[2])",
                 str(Path(__file__).resolve().parent.parent), _write_json(place / "auftrag.json", job)]
        command = _command(path, place, order.schema, order.model, {
            "developer_instructions": TOOLS_TEXT.format(server=SERVER, tools="\n".join(map(_signature, bench.tools))),
            f"mcp_servers.{SERVER}": {"command": sys.executable, "args": start, "required": True, "default_tools_approval_mode": "approve",
                                      "startup_timeout_sec": 60, "tool_timeout_sec": 900}})
        text = rules.loaded(job["root"], order.brain, order.hidden, order.alone)
        proc = prozess.start(command, place / "leer", child_env(home, path), PROGRAM, popen)
    except BaseException:
        _clear(place, 0)
        raise
    prozess.feed(proc, (RULES_TEXT.format(text) if text else "") + prompt)
    return prozess.Running(proc, Reader(bool(order.schema), bench.where), lambda: _clear(place))


class Reader:
    """Macht aus den Zeilen von „codex exec --json“ dieselben Ereignisse wie claude_code.parse_event.

    Welche Nachricht die Antwort ist, steht erst am Ende fest. Darum wartet jede, bis etwas folgt. Was geschrieben wird, meldet
    er schon beim Aufruf, damit es auch nach einem Abbruch im Protokoll steht, alles andere nach dem Ergebnis."""

    def __init__(self, schema: bool = False, where=lambda value: value):
        self.schema, self.where = schema, where
        self.waiting, self.trouble, self.denials = "", "", []

    def __call__(self, line) -> list:
        try:
            data = json.loads(line)
        except (ValueError, TypeError):
            return []
        if not isinstance(data, dict):
            return []
        kind, item = data.get("type"), data.get("item")
        if kind == "thread.started":
            return [{"kind": "init", "session": "", "mode": "", "model": ""}]
        if kind in ("item.started", "item.completed") and isinstance(item, dict):
            return self._item(item, kind == "item.completed")
        if kind == "error":
            self.trouble = _message(data)
        if kind == "turn.failed":
            return self._end(_message(data.get("error")) or self.trouble or "Codex meldet einen Fehler.", True)
        if kind == "turn.completed":
            return self._end(self.waiting, False)
        return []

    def _item(self, item: dict, done: bool) -> list:
        kind = item.get("type")
        if kind == "agent_message" and done and isinstance(item.get("text"), str):
            out, self.waiting = self._said(), item["text"]
            return out
        if kind == "mcp_tool_call":
            name = item.get("tool") if item.get("server") == SERVER else ""
            return self._call(name, item, done)
        if kind in ("tool_call", "command_execution", "file_change") and done:
            target = str(item.get("tool") or item.get("command") or ", ".join(
                str(c.get("path")) for c in item.get("changes") or [] if isinstance(c, dict)))
            if not (kind == "tool_call" and HARMLESS.fullmatch(target)):       # alles andere gibt es hier nicht
                self.denials.append({"tool": kind, "target": short(target, 200)})
        return []

    def _call(self, name, item: dict, done: bool) -> list:
        args = item.get("arguments") if isinstance(item.get("arguments"), dict) else {}
        tool, field = NAMES.get(name, ("", ""))
        target = args.get(field) or args.get("ordner") or ""
        target = target[:4096] if isinstance(target, str) else ""
        if field == "seite" and target:
            target = self.where(target)
        out = self._said()
        failed = item.get("status") == "failed"
        if done and failed and _text(item).startswith(werkbank.LOCKED) or done and not tool:
            self.denials.append({"tool": tool or short(item.get("tool"), 80), "target": target})
        call = {"call": item["id"][:80]} if isinstance(item.get("id"), str) and item["id"] else {}
        changes = tool in ("Edit", "Write")
        if tool and (not done if changes else done and not failed):
            out.append({"kind": "tool", "name": tool, "target": target, **call})
        if changes and done and failed and call and _text(item) and not _text(item).startswith(werkbank.UNSURE):
            out.append({"kind": "failed", **call})      # ohne Antwort der Werkbank weiß niemand, ob es noch geklappt hat
        return out

    def _said(self) -> list:
        """Die wartende Nachricht war nur eine Bemerkung zwischendurch."""
        text, self.waiting = self.waiting.strip(), ""
        return [{"kind": "text", "text": text[:20000]}] if text and not (self.schema and text.startswith("{")) else []

    def _end(self, text: str, failed: bool) -> list:
        answer, self.waiting = None, ""
        if self.schema and not failed:
            try:
                answer = prozess.find_answer(None, text, NAME)
            except AiError:
                pass
        out = [] if self.schema or failed or not text.strip() else [{"kind": "text", "text": text[:20000]}]
        return [*out, {"kind": "result", "session": "", "duration_ms": None, "cost": None, "text": text[:50000], "answer": answer,
                       "subtype": "error" if failed else "success", "error": failed, "denials": self.denials[:200]}]


def _message(error) -> str:
    return short(error.get("message"), 1000) if isinstance(error, dict) else ""


def _text(item: dict) -> str:
    """Der erste Text aus der Antwort eines Werkzeugs."""
    result = item.get("result")
    content = result.get("content") if isinstance(result, dict) else None
    return next((c["text"] for c in content or [] if isinstance(c, dict) and isinstance(c.get("text"), str)), "")


# --- Anmelden ----------------------------------------------------------------------------------------------------------------
class SignIn:
    """Meldet Codex bei ChatGPT an, ohne Terminal. Mit Einmalcode: Codex nennt einen Link und einen Code, den der Mensch in
    seinem Browser eingibt. Am Mac geht es auch ohne Code, dort öffnet Codex den Browser selbst. Was dort jemand eingibt, sieht
    die App nie."""

    def __init__(self, popen=subprocess.Popen):
        self.popen, self.lock = popen, threading.Lock()
        self.proc = None
        self.link = self.code = self.error = ""

    def state(self) -> dict:
        with self.lock:
            return {"laeuft": self.proc is not None, "link": self.link, "code": self.code, "fehler": self.error}

    def start(self, home, path: str, with_code: bool) -> dict:
        self.stop()
        command = [path, "login", *(["--device-auth"] if with_code else []), *_store()]
        proc = prozess.start(command, own_home(home), child_env(home, path), PROGRAM, self.popen)
        with self.lock:
            self.proc, self.link, self.code, self.error = proc, "", "", ""
        prozess.feed(proc, "")
        errors = [b""]
        threading.Thread(target=self._listen, args=(proc, proc.stderr, errors), daemon=True).start()
        threading.Thread(target=self._follow, args=(proc, errors), daemon=True).start()
        return self.state()

    def _listen(self, proc, stream, kept: list) -> None:
        try:
            for line in stream:
                text = _COLOUR.sub("", line.decode("utf-8", errors="replace"))
                kept[0] = (kept[0] + text.encode("utf-8"))[-2000:]
                link, code = _LINK.search(text), _CODE.search(text)
                with self.lock:
                    if self.proc is proc:
                        self.link = self.link or (link.group(0).rstrip(".,") if link else "")
                        self.code = self.code or (code.group(0) if code and not link else "")
        except (OSError, ValueError):
            pass    # abgebrochen

    def _follow(self, proc, errors: list) -> None:
        said = [b""]
        self._listen(proc, proc.stdout, said)
        code = proc.wait()
        prozess.close_pipes(proc)
        with self.lock:
            if self.proc is proc:       # sonst hat jemand abgebrochen oder neu angefangen
                self.proc, self.link, self.code = None, "", ""
                if code:
                    text = (errors[0] or said[0]).decode("utf-8", errors="replace")
                    self.error = _sign_in_error(text)

    def stop(self) -> None:
        with self.lock:
            proc, self.proc = self.proc, None
            self.link = self.code = self.error = ""
        if proc is not None:
            prozess.stop_group(proc)


def _sign_in_error(text: str) -> str:
    text = text.rpartition("Error logging in:")[2] or text      # davor stehen der Link und Tipps fürs Terminal
    if re.search(r"expired|auth timed out", text, re.I):
        return "Der Code ist abgelaufen. Fang noch einmal an."
    if re.search(r"device code login is not enabled", text, re.I):
        return "Mit einem Code geht es bei deinem Konto noch nicht. Erlaube in den Sicherheitseinstellungen von ChatGPT die Anmeldung mit Gerätecode."
    reason, message = explain(text[-500:])
    if reason in ("busy", "offline"):
        return message
    return "Die Anmeldung hat nicht geklappt." + (f" ({short(text[-200:], 200)})" if text.strip() else "")
