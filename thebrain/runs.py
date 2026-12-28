"""Hintergrund-Läufe: die KI unsichtbar arbeiten lassen, mitlesen, abbrechen, aufheben.

Regeln:
- Zwei Plätze: eine Arbeit, die etwas ändert, und daneben eine Frage, die nur liest. Mehr läuft nie gleichzeitig.
- Was ein Lauf darf, steht in prozess.Order. Welche KI ihn ausführt und mit welchen Sperren, steht in claude_code.py und
  codex.py. Beide liefern dieselben Ereignisse:
  {"kind": "init", "session"}, {"kind": "text", "text"}, {"kind": "note", "text"}, {"kind": "tool", "name", "target", "call"?},
  {"kind": "failed", "call"} (dieser Aufruf hat sicher nichts geändert),
  {"kind": "partial_start"} und {"kind": "partial", "text"} (derselbe Text, während er entsteht), {"kind": "result", …}
- before() läuft vor dem Start (Sicherung), after(run) nach dem Ende und bevor die nächste Arbeit beginnen darf.
- Endet die App mittendrin, gilt der Lauf danach als abgeschnitten („cut“). Was die KI bis dahin angefasst hat, steht
  in den Ereignissen. Ist sie schon fertig und nur after() nicht, bleibt sein Ergebnis stehen.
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
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from . import config, ki, prozess

KEEP = {"arbeit": 30, "frage": 10}
EVENTS_MAX = 5000
ERR_KEEP = 2000   # so viel vom Ende der Fehlerausgabe wird für die Meldung aufgehoben
CHANGE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
CUT = "Die App wurde beendet, bevor der Lauf fertig war."
_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}(-f)?$")


class RunBusy(Exception):
    """Der Platz ist gerade belegt."""


awake = time.monotonic      # steht still, solange der Mac schläft


def slot_of(kind: str) -> str:
    return "frage" if kind == "frage" else "arbeit"


class Run:
    def __init__(self, home, clock, run_id, spec: dict):
        self.home, self.clock, self.id = Path(home), clock, run_id
        self.spec = spec          # vault, brain, folder, title, kind, level, resume_of, ki, minutes, meta
        self.meta = spec["meta"]
        self.started, self.awake = clock(), awake()
        self.ended, self.duration = None, None      # Dauer in Sekunden ohne Ruhezustand
        self.status = "running"   # running, done, error, cancelled, timeout, cut (die App wurde beendet)
        self.open = True          # bis after() fertig ist
        self.session = ""
        self.backup = ""
        self.events = []
        self.read, self.changed, self.denials = [], [], []
        self.calls = {}           # Aufruf → Seite: Änderungen, die gelungen sind oder noch laufen
        self.partial = ""         # der Text, der gerade entsteht (nur im Speicher)
        self.result, self.answer = "", None
        self.cost = None
        self.error, self.reason = "", ""
        self.version = 0          # zählt jede Änderung, damit die Oberfläche auf die nächste warten kann
        self.news = threading.Condition()
        self.ai = self.work = self.thread = self.stop_reason = None     # work: siehe prozess.Running

    @property
    def slot(self) -> str:
        return slot_of(self.spec["kind"])

    def bump(self) -> None:
        with self.news:
            self.version += 1
            self.news.notify_all()

    def add(self, ev: dict) -> None:
        """Erst auf die Platte, dann in den Speicher: Nach einem harten Ende fehlt nichts, was schon zu sehen war."""
        if ev["kind"] == "failed" and ev["call"] not in self.calls:
            return      # was nichts ändern wollte, darf scheitern
        with self.news:
            if len(self.events) < EVENTS_MAX:
                ev = dict(ev, n=len(self.events))
                try:
                    _write_private(_dir(self.home) / f"{self.id}.jsonl", json.dumps(ev, ensure_ascii=False) + "\n", True)
                except OSError:
                    pass
                self.events.append(ev)
            _note(ev, self.read, self.changed, self.calls)
            self.bump()

    def record(self) -> dict:
        """So steht der Lauf im Protokoll."""
        s = self.spec
        return {"id": self.id, "vault": s["vault"], "brain": s["brain"], "folder": s["folder"], "title": s["title"],
                "kind": s["kind"], "level": s["level"], "resume_of": s["resume_of"], "ki": s["ki"],
                "started": self.started.isoformat(timespec="seconds"),
                "ended": self.ended.isoformat(timespec="seconds") if self.ended else "", "duration_s": self.duration,
                "status": self.status, "checking": self.open and self.status != "running",
                "session": self.session, "backup": self.backup, "read": list(self.read), "changed": list(self.changed),
                "denials": list(self.denials), "result": self.result, "answer": self.answer, "cost": self.cost,
                "error": self.error, "reason": self.reason, "meta": dict(self.meta)}

    def summary(self) -> dict:
        """Für alle anderen ist er erst zu Ende, wenn auch die Nachprüfung fertig ist."""
        return {**self.record(), **({"status": "running"} if self.open else {})}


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
        config.write_json(_dir(home) / f"{data['id']}.json", data, private=True)
    except OSError:
        return
    _prune(home)


def _remove(home, run_id: str) -> None:
    for ext in (".json", ".jsonl"):
        (_dir(home) / f"{run_id}{ext}").unlink(missing_ok=True)


def _load(p: Path):
    """Zusammenfassung aus dem Protokoll. Steht dort „running“, hat ihn das Ende der App abgeschnitten.

    Läufe von 0.10.1 und älter liegen im selben Ordner, nennen aber weder Art noch Brain. Sie zählen hier nicht mit."""
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or "kind" not in data:
        return None
    if data.get("status") == "running":
        data.update(status="cut", error=CUT, **_from_events(p.with_suffix(".jsonl"), data.get("started", "")))
    data["checking"] = False
    return data


def _from_events(p: Path, started: str) -> dict:
    """Was ein abgeschnittener Lauf gelesen und geändert hat und wann das letzte Lebenszeichen kam."""
    try:
        lines, ended = p.read_text(encoding="utf-8").splitlines(), datetime.fromtimestamp(int(p.stat().st_mtime))
        seconds = int((ended - datetime.fromisoformat(started)).total_seconds())
    except (OSError, ValueError):
        return {}
    read, changed, calls = [], [], {}
    for line in lines:
        try:
            _note(json.loads(line), read, changed, calls)
        except (ValueError, KeyError):
            continue   # die letzte Zeile kann halb sein
    return {"read": read, "changed": changed, "ended": ended.isoformat(timespec="seconds"), "duration_s": max(0, seconds)}


def _prune(home) -> None:
    d = _dir(home)
    ids = sorted((p.stem for p in d.glob("*.json") if _ID.match(p.stem)), reverse=True)
    for slot, keep in KEEP.items():
        for rid in [i for i in ids if i.endswith("-f") == (slot == "frage")][keep:]:
            with _lock:
                if rid in _active.values():
                    continue
                _runs.pop(rid, None)
            _remove(home, rid)


# --- Mitlesen -------------------------------------------------------------------------------------
def _rel_to(folder: str, target: str) -> str:
    """Pfad im Startordner, "" wenn er woanders liegt. Am Mac nennt die KI ein „ü“ aus zwei Zeichen, wenn es so auf der Platte
    steht, auch wenn der Ordner hier mit einem steht."""
    try:
        real, base = (unicodedata.normalize("NFC", os.path.realpath(p)) for p in (os.path.join(folder, target), folder))
        if real.startswith(base.rstrip(os.sep) + os.sep):
            return Path(os.path.relpath(real, base)).as_posix()
    except (OSError, ValueError):
        pass
    return ""


def _list_of(tool: str) -> str:
    """In welche Liste des Laufs gehört, was dieses Werkzeug anfasst?"""
    return "read" if tool == "Read" else "changed" if tool in CHANGE_TOOLS else ""


def _note(ev: dict, read: list, changed: list, calls: dict) -> None:
    """Trägt ein, was dieses Ereignis gelesen oder geändert hat. Eine Änderung zählt schon beim Aufruf, sonst fehlte sie nach
    einem Abbruch. Scheitert er, zählt die Seite nur noch, wenn dort ein anderer Aufruf gelungen ist oder noch läuft: Was
    inzwischen der Mensch dort schreibt, gehört nicht zum Lauf."""
    if ev["kind"] == "failed":
        page = calls.pop(ev["call"], None)
        if page in changed and page not in calls.values():
            changed.remove(page)
    if ev["kind"] != "tool":
        return
    page, which = ev["target"], _list_of(ev["name"])
    if not which or not page or os.path.isabs(page) or ".." in page.split("/"):    # außerhalb des Ordners, siehe _take
        return
    seen = read if which == "read" else changed
    if page not in seen:
        seen.append(page)
    if which == "changed":
        calls[ev.get("call") or object()] = page       # ohne Kennung scheitert er nie


def _drain(stream, tail: list) -> None:
    """Leert die Fehlerausgabe nebenher und behält nur das Ende. Ohne das füllt sich die Röhre: Das Programm wartet dann auf
    uns und wir auf das Programm, der Lauf bleibt hängen."""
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
        return False
    if kind == "tool":
        run.partial = ""  # der Text davor war nur eine Bemerkung
        rel = _rel_to(folder, ev["target"]) if ev["target"] else ""
        if rel and _list_of(ev["name"]):
            ev = dict(ev, target=rel)
    if kind == "result":
        run.session = ev["session"] or run.session
        run.denials, run.cost, run.answer = ev["denials"], ev["cost"], ev["answer"]
        if ev["error"]:
            run.reason, run.error = run.ai.explain(ev["text"])
        else:
            run.result = ev["text"]
        ev = {k: ev[k] for k in ("kind", "subtype", "error")}
    run.add(ev)
    return kind == "result"


def _follow(run: Run, after) -> None:
    proc, got_result, err = run.work.proc, False, [b""]
    drain = threading.Thread(target=_drain, args=(proc.stderr, err), daemon=True)
    drain.start()
    try:
        for line in proc.stdout:
            for ev in run.work.parse(line):
                got_result = _take(run, ev) or got_result
        proc.wait()
        drain.join(2)
    except Exception as e:  # noqa: BLE001 – der Lauf muss immer sauber enden
        run.error = run.error or f"Fehler beim Lesen: {e}"
    prozess.close_pipes(proc)
    run.work.close()        # erst danach schreibt niemand mehr, und after() darf vergleichen
    if not got_result and not run.error and not run.stop_reason:
        detail = " ".join(err[0].decode("utf-8", errors="replace").split())[-300:]
        run.reason, known = run.ai.explain(detail) if detail else ("", "")
        run.error = known if run.reason else f"{run.ai.PROGRAM} wurde ohne Ergebnis beendet." + (f" ({detail})" if detail else "")
    run.ended = run.clock()
    run.duration = max(0, int(min(awake() - run.awake, (run.ended - run.started).total_seconds())))
    run.partial = ""
    if run.stop_reason == "cut":
        run.error = CUT
    run.status = run.stop_reason or ("error" if run.error else "done")
    run.bump()
    if after:
        _save(run.home, run.record())   # Endet die App während der Nachprüfung, ist die Antwort nicht verloren.
        try:
            after(run)
        except Exception as e:  # noqa: BLE001 – auch dann muss der Platz frei werden
            run.status, run.error = "error", f"Fehler beim Nachprüfen: {e}"
    run.open = False
    _save(run.home, run.record())
    with _lock:
        if _active.get(run.slot) == run.id:
            del _active[run.slot]
    run.bump()


# --- Starten und Beenden --------------------------------------------------------------------------
def start(home, clock, ai, path: str, *, vault: str, folder, title: str, prompt: str, kind: str, order: prozess.Order,
          brain: str = "", minutes: int = 30, before=None, after=None, meta=None, popen=subprocess.Popen) -> dict:
    """Startet einen Lauf mit dieser KI (claude_code oder codex), path ist ihr Programm. before() sichert vorher und liefert
    die Kennung der Sicherung; scheitert es, startet nichts. after(run) läuft nach dem Ende und darf status, error und meta
    ändern. Liefert die Zusammenfassung. Von einem Start, der nicht gelingt, bleibt nichts zurück."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Der Auftrag ist leer.")
    folder = Path(folder).absolute()
    if not folder.is_dir():
        raise FileNotFoundError("Ordner nicht gefunden.")
    slot = slot_of(kind)
    with _lock:
        if slot in _active:
            busy_one = getattr(_runs.get(_active[slot]), "ai", None) or ai      # nach dem Umstellen kann es noch die andere sein
            raise RunBusy(f"{busy_one.NAME} beantwortet gerade eine Frage." if slot == "frage" else
                          f"{busy_one.NAME} arbeitet gerade an etwas anderem. Bitte warten oder den Lauf abbrechen.")
        _active[slot] = ""
    run = None
    try:
        backup = before() if before else ""
        now = clock()
        run = Run(home, clock, f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}" + ("-f" if slot == "frage" else ""),
                  {"vault": vault, "brain": brain, "folder": str(folder), "kind": kind, "level": order.level,
                   "title": " ".join(str(title or "Auftrag").split())[:200], "resume_of": order.resume, "ki": ai.ID,
                   "minutes": minutes, "meta": dict(meta or {})})
        run.backup = str(backup or "")
        with _lock:
            _runs[run.id] = run
            _active[slot] = run.id
        _save(home, run.record())
        run.ai, run.work = ai, ai.begin(home, path, folder, prompt, order, popen)
        prozess.keep_awake(run.work.proc.pid)
    except BaseException:
        with _lock:
            _active.pop(slot, None)
            _runs.pop(run.id if run else "", None)
        if run:
            _remove(home, run.id)
        raise
    run.thread = threading.Thread(target=_follow, args=(run, after), daemon=True)
    run.thread.start()
    return run.summary()


def cancel(run_id: str, reason: str = "cancelled", grace: float = prozess.KILL_GRACE) -> bool:
    with _lock:
        run = _runs.get(run_id)
    if run is None or run.status != "running" or run.work is None or run.stop_reason:
        return False
    run.stop_reason = reason
    run.ended = run.clock()
    prozess.stop_group(run.work.proc, grace)
    return True


def tick() -> None:
    """Beendet Läufe, die ihre Höchstdauer überschreiten."""
    for run in active():
        if run.status == "running" and awake() - run.awake > run.spec["minutes"] * 60:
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


def worker(home) -> str:
    """Wie heißt die KI, die gerade arbeitet? Nach dem Umstellen kann das noch die andere sein."""
    return next((r.ai.NAME for r in active() if r.slot == "arbeit" and r.ai), ki.name(home))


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
    """Womit die KI gerade beschäftigt ist, in ein paar Worten."""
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


def set_meta(home, run_id: str, **changes) -> dict:
    """Ändert Einträge in meta, im Speicher und im Protokoll. Liefert meta."""
    run = get(home, run_id)
    if isinstance(run, Run):
        run.meta.update(changes)
        data = run.record()
    else:
        data = {**run, "meta": {**(run.get("meta") or {}), **changes}}
    _save(home, data)
    return data["meta"]


# Ohne diese Angaben weiß niemand mehr, was genau zu tun war. Läufen aus 1.4.0 fehlen sie.
_NEEDED = {"eingang": ("dateien",), "antwort": ("frage", "antwort")}


def helper(home, run: dict) -> str:
    """Kennung der KI, die diesen beendeten Lauf übernehmen könnte, weil das Kontingent leer war. "" = niemand. Ist er selbst schon für
    die andere eingesprungen, sind beide leer, dann hilft nur Warten."""
    meta = run.get("meta") or {}
    if run.get("reason") != "limit" or run["status"] == "running" or meta.get("statt"):
        return ""
    if not all(meta.get(key) for key in _NEEDED.get(run["kind"], ())) or _settled(home, run, meta):
        return ""
    return ki.stand_in(home, run.get("ki") or "claude")


def _settled(home, run: dict, meta: dict) -> bool:
    """Ist diese Arbeit schon getan, oder tut sie gerade jemand? weiter: Kennung des Laufs, der sie übernommen hat. Ist auch der
    gescheitert, etwa an der Anmeldung, darf man es noch einmal versuchen. Es zählt auch, wenn jemand sie neu gestartet hat."""
    try:
        later = [status(home, meta["weiter"])] if meta.get("weiter") else []
    except LookupError:
        later = []
    if run["kind"] != "frage":
        later += [r for r in list_runs(home) if r["id"] > run["id"] and covers(r, run)]
    return any(r["status"] in ("running", "done") for r in later)


def covers(new: dict, old: dict) -> bool:
    """Umfasst der neuere Lauf die Arbeit des älteren? Beim Einarbeiten zählen die Dateien, sonst die Frage."""
    a, b = new.get("meta") or {}, old.get("meta") or {}
    return (all(new[key] == old[key] for key in ("kind", "vault", "brain")) and a.get("frage") == b.get("frage")
            and set(b.get("dateien") or []) <= set(a.get("dateien") or []))


def list_runs(home) -> list:
    """Die aufgehobenen Läufe, neueste zuerst, ohne Ereignisse und Ergebnistext."""
    out = {run.id: run.summary() for run in active()}
    out.update({p.stem: _load(p) for p in _dir(home).glob("*.json") if _ID.match(p.stem) and p.stem not in out})
    rows = [out[k] for k in sorted(out, reverse=True) if out[k]]
    for r in rows:
        r.pop("result", None)
    return rows
