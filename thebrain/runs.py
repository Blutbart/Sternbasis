"""Hintergrund-Läufe: Claude Code unsichtbar ausführen, mitlesen, abbrechen, aufheben.

Regeln:
- Zwei Plätze: eine Arbeit, die etwas ändert, und daneben eine Frage, die nur liest. Mehr läuft nie gleichzeitig.
- Rechte je Stufe als feste Argumentliste (PERMISSIONS), nie mit Befehlen (Bash) oder Web-Werkzeugen, nie
  --dangerously-skip-permissions. Immer --permission-prompts none: Was eine Rückfrage bräuchte, wird abgelehnt.
  Bewusst ohne --allowedTools: Ein dort erlaubtes Werkzeug gilt auch außerhalb des Startordners. Ohne die Liste
  bleiben Lesen und Ändern im Startordner. `protect` sperrt darin noch Dateien und Ordner gegen Änderungen.
  Beides mit Claude Code 2.1.355 nachgeprüft.
- before() läuft vor dem Start (Sicherung), after(run) nach dem Ende und bevor die nächste Arbeit beginnen darf.
- Höchstdauer über die Uhr (tick), Abbrechen beendet die ganze Prozessgruppe.
- Protokoll in den App-Daten: laeufe/<id>.json (Zusammenfassung, schon beim Start) und laeufe/<id>.jsonl
  (Ereignisse), Ordner 0700, Dateien 0600, nie im Brain. Fragen haben die Endung „-f“.
"""
import json
import os
import re
import secrets
import subprocess
import threading
import unicodedata
from pathlib import Path

from . import claude_code

TOOLS_READ = "Read,Glob,Grep"
PERMISSIONS = {
    "lesen": ["--tools", TOOLS_READ, "--permission-mode", "manual"],
    "bearbeiten": ["--tools", TOOLS_READ + ",Edit,Write", "--permission-mode", "acceptEdits"],
}
EXPECTED_MODE = {"lesen": ("manual", "default"), "bearbeiten": ("acceptEdits",)}
BASE_ARGS = ["--output-format", "stream-json", "--verbose", "--include-partial-messages", "--permission-prompts", "none",
             "--strict-mcp-config", "--disable-slash-commands"]
KEEP = {"arbeit": 30, "frage": 10}
EVENTS_MAX = 5000
ERR_KEEP = 2000   # so viel vom Ende der Fehlerausgabe wird für die Meldung aufgehoben
CHANGE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
CUT = "Die App wurde beendet, bevor der Lauf fertig war."
_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}(-f)?$")
_SESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,99}$")
_MODEL = re.compile(r"^[a-z0-9][a-z0-9.\[\]-]{0,79}$")
_PROTECT = re.compile(r"^[^()\x00-\x1f]{1,1000}$")


class RunBusy(Exception):
    """Der Platz ist gerade belegt."""


def args(level: str, resume=None, model: str = "", max_turns: int = 0, schema=None, protect=()) -> list:
    if level not in PERMISSIONS:
        raise ValueError("Unbekannte Rechte-Stufe.")
    out = [*BASE_ARGS, *PERMISSIONS[level]]
    if resume is not None:
        if not isinstance(resume, str) or not _SESSION.match(resume):
            raise ValueError("Ungültige Sitzung.")
        out += ["--resume", resume]
    if model:
        if not _MODEL.match(model):
            raise ValueError("Ungültiges Modell.")
        out += ["--model", model]
    if max_turns:
        out += ["--max-turns", str(int(max_turns))]
    if schema:
        out += ["--json-schema", json.dumps(schema, separators=(",", ":"))]
    if protect:
        if not all(_PROTECT.match(p) for p in protect):
            raise ValueError("Ungültiger Pfad in der Sperre.")
        out += ["--disallowedTools", *(f"Edit(./{p})" for p in protect)]
    return out


def slot_of(kind: str) -> str:
    return "frage" if kind == "frage" else "arbeit"


class Run:
    def __init__(self, home, clock, run_id, spec: dict):
        self.home, self.clock, self.id = Path(home), clock, run_id
        self.spec = spec          # vault, brain, folder, title, kind, level, resume_of, minutes, meta
        self.meta = spec["meta"]
        self.started = clock()
        self.ended = None
        self.status = "running"   # running, done, error, cancelled, timeout, cut (die App wurde beendet)
        self.open = True          # bis after() fertig ist
        self.session = ""
        self.backup = ""
        self.events = []
        self.read, self.changed, self.denials = [], [], []
        self.partial = ""         # der Text, der gerade entsteht (nur im Speicher)
        self.result, self.answer = "", None
        self.cost = None
        self.error, self.reason = "", ""
        self.version = 0          # zählt jede Änderung, damit die Oberfläche auf die nächste warten kann
        self.news = threading.Condition()
        self.proc = self.thread = self.stop_reason = None

    @property
    def slot(self) -> str:
        return slot_of(self.spec["kind"])

    def bump(self) -> None:
        with self.news:
            self.version += 1
            self.news.notify_all()

    def add(self, ev: dict) -> None:
        with self.news:
            if len(self.events) >= EVENTS_MAX:
                return
            ev = dict(ev, n=len(self.events))
            self.events.append(ev)
        try:
            _write_private(_dir(self.home) / f"{self.id}.jsonl", json.dumps(ev, ensure_ascii=False) + "\n", True)
        except OSError:
            pass
        self.bump()

    def summary(self) -> dict:
        s = self.spec
        dur = max(0, int((self.ended - self.started).total_seconds())) if self.ended else None
        return {"id": self.id, "vault": s["vault"], "brain": s["brain"], "folder": s["folder"], "title": s["title"],
                "kind": s["kind"], "level": s["level"], "resume_of": s["resume_of"],
                "started": self.started.isoformat(timespec="seconds"),
                "ended": self.ended.isoformat(timespec="seconds") if self.ended else "", "duration_s": dur,
                "status": "running" if self.open else self.status, "checking": self.open and self.status != "running",
                "session": self.session, "backup": self.backup, "read": list(self.read), "changed": list(self.changed),
                "denials": list(self.denials), "result": self.result, "answer": self.answer, "cost": self.cost,
                "error": self.error, "reason": self.reason, "meta": dict(self.meta)}


_lock = threading.Lock()
_runs: dict = {}      # id → Run (nur in diesem Kern gestartete)
_active: dict = {}    # Platz → Kennung des laufenden Laufs ("" = startet gerade)


# --- Protokoll ------------------------------------------------------------------------------------
def _dir(home) -> Path:
    d = Path(home) / "laeufe"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def _write_private(p: Path, text: str, append: bool = False) -> None:
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else os.O_TRUNC), 0o600)
    with os.fdopen(fd, "a" if append else "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(p, 0o600)


def _save(home, data: dict) -> None:
    try:
        _write_private(_dir(home) / f"{data['id']}.json", json.dumps(data, ensure_ascii=False, indent=1))
    except OSError:
        return
    _prune(home)


def _load(p: Path):
    """Zusammenfassung aus dem Protokoll. Steht dort „running“, hat ihn das Ende der App abgeschnitten."""
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("status") == "running":
        data.update(status="cut", error=CUT, checking=False)
    return data


def _prune(home) -> None:
    d = _dir(home)
    ids = sorted((p.stem for p in d.glob("*.json") if _ID.match(p.stem)), reverse=True)
    for slot, keep in KEEP.items():
        for rid in [i for i in ids if i.endswith("-f") == (slot == "frage")][keep:]:
            with _lock:
                if rid in _active.values():
                    continue
                _runs.pop(rid, None)
            for ext in (".json", ".jsonl"):
                (d / f"{rid}{ext}").unlink(missing_ok=True)


# --- Mitlesen -------------------------------------------------------------------------------------
def _rel_to(folder: str, target: str) -> str:
    """Pfad im Startordner, "" wenn er woanders liegt."""
    try:
        real = os.path.realpath(target if os.path.isabs(target) else os.path.join(folder, target))
        base = os.path.realpath(folder)
        if real.startswith(base.rstrip(os.sep) + os.sep):
            return unicodedata.normalize("NFC", Path(os.path.relpath(real, base)).as_posix())
    except (OSError, ValueError):
        pass
    return ""


def _drain(stream, tail: list) -> None:
    """Leert die Fehlerausgabe nebenher und behält nur das Ende. Ohne das füllt sich die Röhre: Claude Code
    wartet dann auf uns und wir auf Claude Code, der Lauf bleibt hängen."""
    try:
        for chunk in iter(lambda: stream.read1(65536), b""):
            tail[0] = (tail[0] + chunk)[-ERR_KEEP:]
    except (OSError, ValueError):
        pass  # beim Abbrechen wird die Röhre geschlossen


def _take(run: Run, ev: dict) -> bool:
    """Verarbeitet ein Ereignis. True beim Ergebnis."""
    kind, folder = ev["kind"], run.spec["folder"]
    if kind in ("partial_start", "partial"):
        run.partial = "" if kind == "partial_start" else run.partial + ev["text"]
        run.bump()
        return False
    if kind == "init":
        run.session = ev["session"] or run.session
        if ev["mode"] and ev["mode"] not in EXPECTED_MODE[run.spec["level"]]:
            run.add({"kind": "note", "text": f"Claude Code meldet den Rechte-Modus „{ev['mode']}“ statt "
                     f"„{EXPECTED_MODE[run.spec['level']][0]}“. Was eine Freigabe bräuchte, wird abgelehnt."})
        return False
    if kind == "tool":
        run.partial = ""  # der Text davor war nur eine Bemerkung
        rel = _rel_to(folder, ev["target"]) if ev["target"] else ""
        seen = run.read if ev["name"] == "Read" else run.changed if ev["name"] in CHANGE_TOOLS else None
        if rel and seen is not None:
            if rel not in seen:
                seen.append(rel)
            ev = dict(ev, target=rel)
    if kind == "result":
        run.session = ev["session"] or run.session
        run.denials, run.cost, run.answer = ev["denials"], ev["cost"], ev["answer"]
        if ev["error"]:
            run.reason, run.error = claude_code.explain(ev["text"])
        else:
            run.result = ev["text"]
        ev = {k: ev[k] for k in ("kind", "subtype", "error")}
    run.add(ev)
    return kind == "result"


def _follow(run: Run, after) -> None:
    proc, got_result, err = run.proc, False, [b""]
    drain = threading.Thread(target=_drain, args=(proc.stderr, err), daemon=True)
    drain.start()
    try:
        for line in proc.stdout:
            for ev in claude_code.parse_event(line):
                got_result = _take(run, ev) or got_result
        proc.wait()
        drain.join(2)
    except Exception as e:  # noqa: BLE001 – der Lauf muss immer sauber enden
        run.error = run.error or f"Fehler beim Lesen: {e}"
    claude_code.close_pipes(proc)
    if not got_result and not run.error and not run.stop_reason:
        detail = " ".join(err[0].decode("utf-8", errors="replace").split())[-300:]
        run.error = "Claude Code wurde ohne Ergebnis beendet." + (f" ({detail})" if detail else "")
    run.ended = run.ended or run.clock()
    run.partial = ""
    if run.stop_reason == "cut":
        run.error = CUT
    run.status = run.stop_reason or ("error" if run.error else "done")
    run.bump()
    if after:
        try:
            after(run)
        except Exception as e:  # noqa: BLE001 – auch dann muss der Platz frei werden
            run.status, run.error = "error", f"Fehler beim Nachprüfen: {e}"
    run.open = False
    _save(run.home, run.summary())
    with _lock:
        if _active.get(run.slot) == run.id:
            del _active[run.slot]
    run.bump()


# --- Starten und Beenden --------------------------------------------------------------------------
def start(home, clock, path: str, *, vault: str, folder, title: str, prompt: str, kind: str, level: str,
          brain: str = "", resume=None, model: str = "", max_turns: int = 0, schema=None, protect=(),
          minutes: int = 30, before=None, after=None, meta=None, popen=subprocess.Popen) -> dict:
    """Startet einen Lauf. before() sichert vorher und liefert die Kennung der Sicherung; scheitert es, startet
    nichts. after(run) läuft nach dem Ende und darf status, error und meta ändern. Liefert die Zusammenfassung."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Der Auftrag ist leer.")
    run_args = args(level, resume, model, max_turns, schema, protect)
    folder = Path(folder).absolute()
    if not folder.is_dir():
        raise FileNotFoundError("Ordner nicht gefunden.")
    slot = slot_of(kind)
    with _lock:
        if slot in _active:
            raise RunBusy("Claude beantwortet gerade eine Frage." if slot == "frage" else
                          "Claude arbeitet gerade an etwas anderem. Bitte warten oder den Lauf abbrechen.")
        _active[slot] = ""
    try:
        backup = before() if before else ""
        now = clock()
        run = Run(home, clock, f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}" + ("-f" if slot == "frage" else ""),
                  {"vault": vault, "brain": brain, "folder": str(folder), "kind": kind, "level": level,
                   "title": " ".join(str(title or "Auftrag").split())[:200], "resume_of": resume or "",
                   "minutes": minutes, "meta": dict(meta or {})})
        run.backup = str(backup or "")
        _save(home, run.summary())
        run.proc = claude_code.start_stream(path, folder, prompt, run_args, popen)
        claude_code.keep_awake(run.proc.pid)
    except BaseException:
        with _lock:
            _active.pop(slot, None)
        raise
    with _lock:
        _runs[run.id] = run
        _active[slot] = run.id
    run.thread = threading.Thread(target=_follow, args=(run, after), daemon=True)
    run.thread.start()
    return run.summary()


def cancel(run_id: str, reason: str = "cancelled", grace: float = claude_code.KILL_GRACE) -> bool:
    with _lock:
        run = _runs.get(run_id)
    if run is None or run.status != "running" or run.proc is None or run.stop_reason:
        return False
    run.stop_reason = reason
    run.ended = run.clock()
    claude_code.stop_group(run.proc, grace)
    return True


def tick(clock) -> None:
    """Beendet Läufe, die ihre Höchstdauer überschreiten (Uhr von außen)."""
    for run in active():
        if run.status == "running" and (clock() - run.started).total_seconds() > run.spec["minutes"] * 60:
            cancel(run.id, "timeout")


def wait(run_id: str, timeout=None) -> None:
    """Wartet auf das Ende eines Laufs samt Nachprüfung."""
    with _lock:
        run = _runs.get(run_id)
    if run is not None and run.thread is not None:
        run.thread.join(timeout)


def stop_all(timeout: float = 10) -> None:
    """Beim Ende des Kerns: laufende Läufe abbrechen und auf ihr Ende warten."""
    now = active()
    for run in now:
        cancel(run.id, "cut", grace=3)
    for run in now:
        wait(run.id, timeout)


# --- Nachsehen ------------------------------------------------------------------------------------
def active() -> list:
    with _lock:
        return [_runs[rid] for rid in _active.values() if rid in _runs]


def busy(slot: str) -> bool:
    with _lock:
        return slot in _active


def get(home, run_id: str):
    """Lauf aus dem Speicher oder (nach einem Neustart) die Zusammenfassung aus dem Protokoll."""
    if not isinstance(run_id, str) or not _ID.match(run_id):
        raise LookupError("Unbekannter Lauf.")
    with _lock:
        run = _runs.get(run_id)
    if run is None:
        run = _load(_dir(home) / f"{run_id}.json")
    if run is None:
        raise LookupError("Diesen Lauf gibt es nicht (mehr).")
    return run


def _events_from_file(home, run_id: str, since: int) -> list:
    try:
        lines = (_dir(home) / f"{run_id}.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[since:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def status(home, run_id: str, since: int = 0, seen=None, wait_s: float = 0) -> dict:
    """Stand eines Laufs mit den Ereignissen ab `since`. Mit seen (letzte „version“) und wait_s kommt die Antwort
    erst, wenn es etwas Neues gibt oder die Zeit um ist."""
    run = get(home, run_id)
    since = max(0, int(since))
    if not isinstance(run, Run):
        events = _events_from_file(home, run_id, since)
        return {**run, "events": events, "next": since + len(events), "partial": "", "version": 0}
    with run.news:
        if seen is not None and wait_s > 0:
            run.news.wait_for(lambda: run.version != seen or not run.open, wait_s)
        events, version, partial = run.events[since:], run.version, run.partial
    return {**run.summary(), "events": events, "next": since + len(events), "partial": partial, "version": version}


def step(events: list) -> str:
    """Womit Claude gerade beschäftigt ist, in ein paar Worten."""
    for ev in reversed(events):
        name, target = ev.get("name", ""), ev.get("target", "")
        if ev["kind"] == "text":
            return " ".join(ev["text"].split())[:200]
        if ev["kind"] != "tool":
            continue
        if name == "StructuredOutput":
            return "Fasst das Ergebnis zusammen"
        if name in CHANGE_TOOLS:
            return f"Ändert {target}"
        return {"Read": f"Liest {target}", "Grep": f"Sucht „{target}“", "Glob": f"Sucht „{target}“"}.get(name, f"{name} {target}".strip())
    return ""


def set_meta(home, run_id: str, key: str, value) -> dict:
    """Ändert einen Eintrag in meta, im Speicher und im Protokoll. Liefert meta."""
    run = get(home, run_id)
    data = run.summary() if isinstance(run, Run) else run
    data["meta"] = {**(data.get("meta") or {}), key: value}
    if isinstance(run, Run):
        run.meta[key] = value
    _save(home, data)
    return data["meta"]


def list_runs(home) -> list:
    """Die aufgehobenen Läufe, neueste zuerst, ohne Ereignisse und Ergebnistext."""
    out = {p.stem: _load(p) for p in _dir(home).glob("*.json") if _ID.match(p.stem)}
    for run in active():
        out[run.id] = run.summary()
    rows = [out[k] for k in sorted(out, reverse=True) if out[k]]
    for r in rows:
        r.pop("result", None)
    return rows
