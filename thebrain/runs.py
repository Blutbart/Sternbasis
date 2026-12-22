"""Hintergrund-Läufe: Claude Code unsichtbar ausführen, Anzeige in der App (Stufe 6, B5, V11–V19).

Regeln:
- Immer nur ein Lauf gleichzeitig (über alle Tresore). Ein zweiter Start wird abgelehnt.
- Rechte je Stufe als feste Argumentliste (PERMISSIONS). Immer --permission-prompts none: was eine Rückfrage
  bräuchte, wird abgelehnt. Nie --dangerously-skip-permissions oder bypassPermissions, nie Web-Werkzeuge.
  Bewusst ohne --allowedTools: mit Claude Code 2.1.332 gilt ein dort erlaubtes Werkzeug auch außerhalb des
  Startordners. Ohne die Liste bleiben Lesen und Ändern im Startordner (geprüft am 30.11.2026).
- Vor dem Start sichert der Aufrufer (before), danach wird der Auftrag über die Standardeingabe übergeben.
- Höchstdauer über die Uhr (tick), Abbrechen beendet die ganze Prozessgruppe.
- Protokoll in den App-Daten: laeufe/<id>.jsonl (Ereignisse) und laeufe/<id>.json (Zusammenfassung),
  Ordner 0700, Dateien 0600, die letzten KEEP Läufe bleiben. Nie im Tresor.
"""
import json
import os
import re
import secrets
import subprocess
import threading
from pathlib import Path

from . import claude_code

TOOLS_READ = "Read,Glob,Grep"
PERMISSIONS = {
    "lesen": ["--tools", TOOLS_READ, "--permission-mode", "manual"],
    "bearbeiten": ["--tools", TOOLS_READ + ",Edit,Write", "--permission-mode", "acceptEdits"],
    "befehle": ["--tools", TOOLS_READ + ",Edit,Write,Bash", "--permission-mode", "auto"],
}
LEVEL_LABELS = {"lesen": "Nur lesen", "bearbeiten": "Notizen bearbeiten", "befehle": "Mit Befehlen"}
EXPECTED_MODE = {"lesen": "manual", "bearbeiten": "acceptEdits", "befehle": "auto"}
BASE_ARGS = ["--output-format", "stream-json", "--verbose", "--permission-prompts", "none"]
HINT = ("\n\n---\nDu läufst ohne Rückfragemöglichkeit. Triff vernünftige Annahmen und liste offene Fragen am Ende "
        "unter „Offene Fragen“ auf.\n")
KEEP = 20
EVENTS_MAX = 5000
CHANGE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
_SESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,99}$")


class RunBusy(Exception):
    """Es läuft schon ein Hintergrund-Lauf."""


class RunError(Exception):
    pass


def args(level: str, resume=None) -> list:
    if level not in PERMISSIONS:
        raise ValueError("Unbekannte Rechte-Stufe.")
    out = [*BASE_ARGS, *PERMISSIONS[level]]
    if resume is not None:
        if not isinstance(resume, str) or not _SESSION.match(resume):
            raise ValueError("Ungültige Sitzung.")
        out += ["--resume", resume]
    return out


def command(path: str, level: str, resume=None) -> list:
    return [path, "-p", *args(level, resume)]


def log_dir(home) -> Path:
    d = Path(home) / "laeufe"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def _write_private(p: Path, text: str, append: bool = False) -> None:
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else os.O_TRUNC), 0o600)
    with os.fdopen(fd, "a" if append else "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(p, 0o600)


class Run:
    def __init__(self, home, vault_id, folder, folder_rel, title, level, started, run_id, resume_of=None):
        self.home = Path(home)
        self.id = run_id
        self.vault = vault_id
        self.folder = str(folder)
        self.folder_rel = folder_rel
        self.title = title
        self.level = level
        self.started = started
        self.ended = None
        self.status = "running"   # running, done, error, cancelled, timeout
        self.session = ""
        self.resume_of = resume_of
        self.backup = ""
        self.events = []
        self.changed = []
        self.denials = []
        self.result = ""
        self.cost = None
        self.duration_ms = None
        self.error = ""
        self.proc = None
        self.thread = None
        self.stop_reason = None   # "cancelled" oder "timeout"
        self.meta = {}            # Stufe 7: {"comments": {"note", "ids", "done"}} für „Kommentare als erledigt“
        self.lock = threading.Lock()

    def add(self, ev: dict) -> None:
        with self.lock:
            if len(self.events) >= EVENTS_MAX:
                return
            ev = dict(ev, n=len(self.events))
            self.events.append(ev)
        try:
            _write_private(log_dir(self.home) / f"{self.id}.jsonl", json.dumps(ev, ensure_ascii=False) + "\n", True)
        except OSError:
            pass

    def summary(self) -> dict:
        dur = None
        if self.ended is not None:
            dur = max(0, int((self.ended - self.started).total_seconds()))
        return {"id": self.id, "vault": self.vault, "folder": self.folder, "folder_rel": self.folder_rel,
                "title": self.title, "level": self.level, "level_label": LEVEL_LABELS.get(self.level, self.level),
                "started": self.started.isoformat(timespec="seconds"),
                "ended": self.ended.isoformat(timespec="seconds") if self.ended else "",
                "duration_s": dur, "status": self.status, "session": self.session, "backup": self.backup,
                "changed": list(self.changed), "denials": list(self.denials), "result": self.result,
                "cost": self.cost, "error": self.error, "resume_of": self.resume_of or "", "meta": dict(self.meta)}


_lock = threading.Lock()
_runs: dict = {}     # id -> Run (nur in diesem Kern gestartete)
_active = None       # Kennung des laufenden Laufs


def _rel_to(folder: str, target: str) -> str:
    try:
        real = os.path.realpath(target if os.path.isabs(target) else os.path.join(folder, target))
        base = os.path.realpath(folder)
        if real == base or real.startswith(base + os.sep):
            return os.path.relpath(real, base)
    except (OSError, ValueError):
        pass
    return target


ERR_KEEP = 2000   # so viel vom Ende der Fehlerausgabe wird für die Meldung aufgehoben


def _drain(stream, tail: list) -> None:
    """Leert die Fehlerausgabe nebenher und behält nur das Ende. Ohne das füllt sich die Röhre: Claude Code
    wartet dann auf uns und wir auf Claude Code, der Lauf bleibt hängen."""
    try:
        for chunk in iter(lambda: stream.read1(65536), b""):
            tail[0] = (tail[0] + chunk)[-ERR_KEEP:]
    except (OSError, ValueError):
        pass  # beim Abbrechen wird die Röhre geschlossen


def _reader(run: Run, home, keep: int) -> None:
    global _active
    proc = run.proc
    got_result = False
    err = [b""]
    drain = None
    if proc.stderr:
        drain = threading.Thread(target=_drain, args=(proc.stderr, err), daemon=True)
        drain.start()
    try:
        for line in proc.stdout:
            for ev in claude_code.parse_event(line):
                if ev["kind"] == "init":
                    run.session = ev["session"] or run.session
                    want = EXPECTED_MODE.get(run.level)
                    if ev["mode"] and want and ev["mode"] != want:
                        run.add({"kind": "note", "text": f"Rechte-Modus „{want}“ ist bei dieser Claude-Code-Version "
                                 f"nicht verfügbar (gemeldet: „{ev['mode']}“). Was eine Freigabe bräuchte, wird abgelehnt."})
                    continue
                if ev["kind"] == "tool" and ev["name"] in CHANGE_TOOLS and ev["target"]:
                    rel = _rel_to(run.folder, ev["target"])
                    if rel not in run.changed:
                        run.changed.append(rel)
                if ev["kind"] == "result":
                    got_result = True
                    run.session = ev["session"] or run.session
                    run.denials = ev["denials"]
                    run.result = ev["text"]
                    run.cost = ev["cost"]
                    run.duration_ms = ev["duration_ms"]
                    if ev["error"]:
                        run.error = ev["text"][:500] or "Claude Code meldet einen Fehler."
                run.add(ev)
        proc.wait()
        if drain:
            drain.join(2)
        if run.stop_reason:
            run.status = run.stop_reason
        elif got_result and not run.error:
            run.status = "done"
        else:
            run.status = "error"
            if not run.error:
                detail = " ".join(err[0].decode("utf-8", errors="replace").split())[-300:]
                run.error = "Claude Code wurde ohne Ergebnis beendet." + (f" ({detail})" if detail else "")
    except Exception as e:  # noqa: BLE001 – der Lauf muss immer sauber enden
        run.status = run.stop_reason or "error"
        run.error = run.error or f"Fehler beim Lesen: {e}"
    finally:
        claude_code.close_pipes(proc)
        run.ended = run.ended or run._clock()
        _save_summary(home, run.summary(), keep)
        with _lock:
            if _active == run.id:
                _active = None


def start(home, vault_id: str, folder, folder_rel: str, title: str, prompt: str, level: str, clock, path: str,
          before=None, resume=None, popen=subprocess.Popen, keep: int = KEEP, meta=None) -> dict:
    """Startet einen Lauf. before() sichert vorher und liefert {"backup": id} (darf BackupTooLarge werfen)."""
    global _active
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Der Auftrag ist leer.")
    run_args = args(level, resume)
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError("Ordner nicht gefunden.")
    with _lock:
        if _active is not None:
            raise RunBusy("Claude arbeitet gerade an einem anderen Auftrag. Bitte warten oder den Lauf abbrechen.")
        _active = "starting"
    try:
        extra = before() if before else None
        now = clock()
        run = Run(home, vault_id, folder.absolute(), folder_rel, " ".join(str(title or "Auftrag").split())[:200],
                  level, now, f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}", resume)
        run._clock = clock
        run.meta = dict(meta or {})
        if isinstance(extra, dict):
            run.backup = str(extra.get("backup") or "")
        log_dir(home)
        run.proc = claude_code.start_stream(path, folder, prompt + HINT, run_args, popen)
    except BaseException:
        with _lock:
            _active = None
        raise
    with _lock:
        _runs[run.id] = run
        _active = run.id
    run.thread = threading.Thread(target=_reader, args=(run, home, keep), daemon=True)
    run.thread.start()
    return {"run": run.id, "folder": run.folder, "backup": run.backup}


def set_meta(home, run_id: str, key: str, value) -> dict:
    """Ändert einen Eintrag in meta (im Speicher und in der gespeicherten Zusammenfassung). Liefert meta."""
    run = get(home, run_id)
    if isinstance(run, Run):
        with run.lock:
            run.meta[key] = value
            data = run.summary()
        if run.status != "running":
            _save_summary(home, data)
        return data["meta"]
    if not isinstance(run, dict):
        raise LookupError("Diesen Lauf gibt es nicht (mehr).")
    meta = dict(run.get("meta") or {})
    meta[key] = value
    run["meta"] = meta
    _save_summary(home, run)
    return meta


def active():
    with _lock:
        rid = _active if _active != "starting" else None
        return _runs.get(rid) if rid else None


def get(home, run_id: str):
    """Lauf aus dem Speicher oder (nach einem Neustart) die Zusammenfassung aus dem Protokoll."""
    if not isinstance(run_id, str) or not _ID.match(run_id):
        raise LookupError("Unbekannter Lauf.")
    with _lock:
        run = _runs.get(run_id)
    if run is not None:
        return run
    try:
        data = json.loads((log_dir(home) / f"{run_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise LookupError("Diesen Lauf gibt es nicht (mehr).") from None
    return data if isinstance(data, dict) else None


def _events_from_file(home, run_id: str, since: int) -> list:
    out = []
    try:
        with open(log_dir(home) / f"{run_id}.jsonl", encoding="utf-8") as f:
            for k, line in enumerate(f):
                if k >= since:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def status(home, run_id: str, since: int = 0, clock=None) -> dict:
    if clock is not None:
        tick(clock)
    run = get(home, run_id)
    since = max(0, int(since or 0))
    if isinstance(run, Run):
        with run.lock:
            events = run.events[since:]
        out = run.summary()
    else:
        out = dict(run)
        events = _events_from_file(home, run_id, since)
    out["events"] = events
    out["next"] = since + len(events)
    return out


def cancel(run_id: str, reason: str = "cancelled", grace: float = claude_code.KILL_GRACE) -> bool:
    with _lock:
        run = _runs.get(run_id)
    if run is None or run.status != "running" or run.proc is None:
        return False
    run.stop_reason = reason
    run.ended = run._clock()
    claude_code.stop_group(run.proc, grace)
    return True


def wait(run_id: str, timeout=None) -> None:
    """Wartet auf das Ende des Lesefadens (für Tests und beim Beenden)."""
    with _lock:
        run = _runs.get(run_id)
    if run is not None and run.thread is not None:
        run.thread.join(timeout)


def tick(clock, max_minutes: int = 30) -> None:
    """Bricht den aktiven Lauf ab, wenn er länger als max_minutes läuft (Uhr von außen)."""
    run = active()
    if run is None or run.status != "running":
        return
    if (clock() - run.started).total_seconds() > max_minutes * 60:
        cancel(run.id, "timeout")


def stop_all(timeout: float = 10) -> None:
    """Beim Ende des Kerns: aktiven Lauf abbrechen und auf das Ende warten."""
    run = active()
    if run is not None and run.status == "running":
        cancel(run.id, "cancelled", grace=3)
        wait(run.id, timeout)


def _save_summary(home, data: dict, keep: int = KEEP) -> None:
    d = log_dir(home)
    try:
        _write_private(d / f"{data['id']}.json", json.dumps(data, ensure_ascii=False, indent=1))
    except OSError:
        return
    _prune(home, keep)


def _prune(home, keep: int) -> None:
    d = log_dir(home)
    ids = sorted((p.stem for p in d.glob("*.json") if _ID.match(p.stem)), reverse=True)
    for rid in ids[keep:]:
        for ext in (".json", ".jsonl"):
            try:
                (d / f"{rid}{ext}").unlink()
            except OSError:
                pass
        with _lock:
            if rid != _active:
                _runs.pop(rid, None)


def list_runs(home) -> list:
    """Die letzten KEEP Läufe, neueste zuerst (ohne Ereignisse)."""
    d = log_dir(home)
    out = {}
    for p in d.glob("*.json"):
        if not _ID.match(p.stem):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            data.pop("result", None)
            out[p.stem] = data
    run = active()
    if run is not None:
        s = run.summary()
        s.pop("result", None)
        out[run.id] = s
    return [out[k] for k in sorted(out, reverse=True)][:KEEP]
