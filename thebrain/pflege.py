"""Der Wochenlauf: Zeitplan je Brain, Auftrag zusammenstellen, starten, nachholen. Dazu lesen, was in Startseite und
Log steht: offene Fragen und letzte Einträge.

- Fällig ist der letzte Termin, zu dem es noch keinen Lauf gab. War der Mac aus, wird er nachgeholt, kurz nach dem
  Start der App.
- Ist der Ordner nicht da (Netzlaufwerk) oder die KI beschäftigt, wartet der Termin.
- Scheitert ein Lauf, weil das Kontingent leer ist, die Anmeldung fehlt oder die App beendet wurde, kommt nach
  RETRY ein neuer Versuch, höchstens TRIES je Termin.
- Der Plan steht in pflege.json in den App-Daten. „Jetzt“ kommt immer als Parameter.
"""
import json
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from . import arbeit, auftraege, brains, care, comments, config, eingang, ki, laufwerk, prozess, runs, state
from .pruefung import key
from .scan import rule_matcher

DEFAULTS = {"an": False, "tag": 6, "zeit": "20:00"}   # tag: 0 = Montag … 6 = Sonntag
GRACE = timedelta(minutes=2)       # nach dem Start der App
LOOK_AGAIN = timedelta(minutes=10)
RETRY = timedelta(hours=3)
TRIES = 3
COUNTS_FOR = timedelta(days=1)     # Ein eigener Lauf so kurz vor dem Termin erledigt ihn mit.
OLD_PAGES = 15
OLD_AFTER = 30                     # Tage: Was jünger ist, muss nicht geprüft werden.
ORIGINALS_MAX = 40
CORRECTIONS_MAX = 40
LOG_TEXT = 1500
OFFERS = 5

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_OPTIONS = re.compile(r"\s*\(([^()]+ / [^()]+)\)\s*$")
_ITEM = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*)$")
_LOG_HEAD = re.compile(r"^##\s+\[?(\d{4}-\d{2}-\d{2})\]?(.*)$")
_HEAD = re.compile(r"^#{1,2}\s")
_lock = threading.RLock()
_look: dict = {}                   # „Ordner|Brain“ → wann ein wartender Termin wieder dran ist


# --- Zeitplan ----------------------------------------------------------------------------------------------------
def _file(home) -> Path:
    return Path(home) / "pflege.json"


def _moment(value):
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) and value else None
    except ValueError:
        return None


def _clean(entry) -> dict:
    """Ein Eintrag aus der Datei, Ungültiges durch die Vorgabe ersetzt."""
    entry = entry if isinstance(entry, dict) else {}
    out = dict(DEFAULTS)
    try:
        out.update(_valid({k: entry[k] for k in DEFAULTS if k in entry}))
    except ValueError:
        pass
    for key in ("seit", "termin", "start"):
        out[key] = entry[key] if _moment(entry.get(key)) else ""
    for key in ("lauf", "fehler", "warten"):
        out[key] = entry[key] if isinstance(entry.get(key), str) else ""
    out["versuche"] = entry["versuche"] if type(entry.get("versuche")) is int else 0
    return out


def _load(home) -> dict:
    try:
        plans = json.loads(_file(home).read_text(encoding="utf-8"))["plaene"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return {k: _clean(v) for k, v in plans.items() if "|" in k} if isinstance(plans, dict) else {}


def _change(home, vid: str, brain: str, **fields) -> dict:
    with _lock:
        plans = _load(home)
        entry = {**plans.get(f"{vid}|{brain}", _clean(None)), **fields}
        plans[f"{vid}|{brain}"] = entry
        config.write_json(_file(home), {"plaene": plans}, private=True)
    return entry


def _valid(changes: dict) -> dict:
    for k, v in changes.items():
        ok = {"an": lambda: isinstance(v, bool), "tag": lambda: type(v) is int and 0 <= v <= 6,
              "zeit": lambda: isinstance(v, str) and bool(_TIME.match(v))}.get(k)
        if not ok or not ok():
            raise ValueError("Ungültiger Termin für den Wochenlauf.")
    return changes


def latest(entry: dict, now: datetime) -> datetime:
    """Der letzte Termin bis jetzt."""
    hour, minute = map(int, entry["zeit"].split(":"))
    slot = datetime(now.year, now.month, now.day, hour, minute) - timedelta(days=(now.weekday() - entry["tag"]) % 7)
    return slot if slot <= now else slot - timedelta(days=7)


def _shown(entry: dict, now: datetime) -> dict:
    return {**entry, "naechster": (latest(entry, now) + timedelta(days=7)).isoformat() if entry["an"] else ""}


def plan(home, vid: str, brain: str, now: datetime) -> dict:
    return _shown(_load(home).get(f"{vid}|{brain}", _clean(None)), now)


def save_plan(home, vid: str, brain: str, changes, now: datetime) -> dict:
    """Schaltet den Wochenlauf an oder aus oder ändert Tag und Uhrzeit. Gezählt wird immer ab jetzt."""
    if not isinstance(changes, dict):
        raise ValueError("Ungültige Anfrage.")
    fields = _valid(changes)
    _look.pop(f"{vid}|{brain}", None)
    return _shown(_change(home, vid, brain, **fields, seit=now.isoformat(), fehler="", warten=""), now)


def forget(home, vid: str) -> None:
    """Der Ordner ist nicht mehr eingebunden."""
    with _lock:
        plans = {k: v for k, v in _load(home).items() if not k.startswith(vid + "|")}
        config.write_json(_file(home), {"plaene": plans}, private=True)


def from_now(home, now: datetime) -> None:
    """Zählt eingeschaltete Wochenläufe ab jetzt: Was anderswo schon lief, holt dieser Kern nicht nach."""
    with _lock:
        plans = {k: {**v, "seit": now.isoformat()} if v["an"] else v for k, v in _load(home).items()}
        config.write_json(_file(home), {"plaene": plans}, private=True)


def rest(home, on: bool, now: datetime) -> None:
    """Auf der NAS: Der Mac arbeitet wieder selbst. Dann startet hier nichts mehr von allein, sonst liefe alles doppelt."""
    mark = Path(home) / "ruht"
    if on:
        mark.touch()
    elif mark.exists():
        from_now(home, now)
        mark.unlink()


def resting(home) -> bool:
    return (Path(home) / "ruht").exists()


def remember_run(home, vid: str, brain: str, run_id: str, now: datetime) -> None:
    """Merkt sich einen gestarteten Lauf, auch einen von Hand."""
    with _lock:
        entry = _load(home).get(f"{vid}|{brain}", _clean(None))
        if run_id and run_id == entry["lauf"]:
            return
        slot = latest(entry, now).isoformat()
        tries = entry["versuche"] + 1 if entry["termin"] == slot else 1
        _change(home, vid, brain, termin=slot, versuche=tries, start=now.isoformat(), lauf=run_id, fehler="", warten="")


def _lookup(home):
    def find(run_id: str):
        try:
            return runs.status(home, run_id)
        except LookupError:
            return None
    return find


def _failed(entry: dict, lookup) -> bool:
    """Der letzte Lauf ist an etwas gescheitert, das sich gibt."""
    if entry["fehler"]:
        return True
    run = lookup(entry["lauf"]) if entry["lauf"] else None
    return bool(run) and (run["status"] == "cut" or (run["status"] == "error" and run["reason"] != "turns"))


def _due(entry: dict, now: datetime, lookup) -> bool:
    slot = latest(entry, now)
    if slot <= (_moment(entry["seit"]) or now):
        return False
    start = _moment(entry["start"])
    if start is None:
        return True
    if entry["termin"] == slot.isoformat():
        return entry["versuche"] < TRIES and now - start >= RETRY and _failed(entry, lookup)
    return slot - start >= COUNTS_FOR or _failed(entry, lookup)


def tick(home, clock, launch, opened: datetime, lookup=None, busy=None) -> list:
    """Startet, was fällig ist. launch(Ordner, Brain) startet den Lauf und liefert seine Zusammenfassung, opened: Start
    der App. Liefert die Kennungen der gestarteten Läufe."""
    now = clock()
    if now - opened < GRACE:
        return []
    lookup = lookup or _lookup(home)
    for key, entry in sorted(_load(home).items()):
        if not entry["an"] or now < _look.get(key, now) or not _due(entry, now, lookup):
            continue
        if runs.busy("arbeit") if busy is None else busy:
            return []
        vid, brain = key.split("|", 1)
        try:
            run = launch(vid, brain)
        except (FileNotFoundError, laufwerk.DriveGone, LookupError, prozess.AiError, runs.RunBusy) as e:
            _look[key] = now + LOOK_AGAIN
            _change(home, vid, brain, warten=str(e.args[0] if e.args else e)[:300])
        except Exception as e:  # noqa: BLE001 – der Grund steht auf der Seite „Pflege“, die App läuft weiter
            remember_run(home, vid, brain, "", now)
            _change(home, vid, brain, fehler=str(e)[:300] or "Der Lauf ließ sich nicht starten.")
        else:
            remember_run(home, vid, brain, run["id"], now)
            return [run["id"]]
    return []


# --- Auftrag -------------------------------------------------------------------------------------------------------
def _corrections(root: Path, vault, brain: str) -> tuple:
    """(Text für den Auftrag, {Kennung: Seite}) der offenen Korrekturen in diesem Brain."""
    prefix, lines, ids = f"{brain}/" if brain else "", [], {}
    there = lambda rel: "" if config.on_disk(root / rel).is_file() else None
    hidden = rule_matcher(config.effective_exclude(vault))
    for group in comments.list_all(root, vault.comment_dir, "offen", there)["groups"]:
        if group["missing"] or not group["note"].startswith(prefix) or hidden(group["note"]):
            continue        # Aus einer gesperrten Seite kommt auch kein Zitat in den Auftrag.
        for c in group["comments"]:
            if c["id"] in ids or len(ids) >= CORRECTIONS_MAX:
                continue
            ids[c["id"]] = group["note"]
            quote = f" („{' '.join(c['quote'].split())}“)" if c["quote"] else ""
            lines.append(f"- {c['id']} zu `{group['note'][len(prefix):]}`{quote}: {' '.join(c['text'].split())}")
    return "\n".join(lines), ids


def _oldest(view: dict, brain: str, today: date) -> list:
    """[(Pfad ab dem Brain, Datum)] der Seiten, die am längsten nicht aktualisiert wurden."""
    limit = (today - date(1970, 1, 1)).days - OLD_AFTER
    old = sorted((r[5], r[0]) for r in view["pages"] if r[5] < limit)[:OLD_PAGES]
    cut = len(brain) + 1 if brain else 0
    return [(nid[cut:] + ".md", (date(1970, 1, 1) + timedelta(days=day)).isoformat() if day else "") for day, nid in old]


def order(home, vault, brain: str, today: date) -> tuple:
    """(Auftrag, {Kennung: Seite} der Korrekturen darin). Rechnet mit dem Stand des letzten Einlesens."""
    view = brains.load(home, vault.id)["views"].get(brain)
    if view is None or view["kind"] != "brain":
        raise LookupError("Dieses Brain gibt es nicht (mehr).")
    root, data = Path(vault.path), Path(home) / "vaults" / vault.id
    try:
        graph = json.loads((data / "graph.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        graph = {}
    found = care.findings(data / "index.sqlite", graph, view, root, today, state.load(home)["care_hidden"].get(vault.id, []))
    loose = [view["originals"][i] for i in view["loose"]]
    text = eingang.describe(root, brain, loose[:ORIGINALS_MAX]) if loose else ""
    if len(loose) > ORIGINALS_MAX:
        text += f"\nWeitere {len(loose) - ORIGINALS_MAX} kommen beim nächsten Mal dran.\n"
    lines, ids = _corrections(root, vault, brain)
    return auftraege.care(today.isoformat(), _oldest(view, brain, today), care.as_text(found, brain=brain), text, lines), ids


def start(home, clock, vault, brain: str, *, reindex, helper: str = "") -> dict:
    """Startet den Wochenlauf jetzt. helper: siehe arbeit.start."""
    ki.chosen(home, "care", helper).locate(home)
    prompt, ids = order(home, vault, brain, clock().date())
    run = arbeit.start(home, clock, vault, brain, "pflege", prompt, reindex=reindex, corrections=ids, helper=helper)
    remember_run(home, vault.id, brain, run["id"], clock())
    return run


def last_run(home, vid: str, brain: str):
    """Der letzte Wochenlauf dieses Brains oder None."""
    return next((r for r in runs.list_runs(home) if r["kind"] == "pflege" and (r["vault"], r["brain"]) == (vid, brain)), None)


def offers(home, vid: str, brain: str, asked: set) -> list:
    """Neues und Antworten, die liegen blieben, weil das Kontingent leer war, und die eine andere KI übernehmen kann, neueste zuerst.
    asked: die Fragen, die noch auf der Startseite stehen. Der Wochenlauf steht in last_run."""
    rows = []
    for r in runs.list_runs(home):
        if (r["kind"] in ("pflege", "frage") or (r["vault"], r["brain"]) != (vid, brain) or any(runs.covers(new, r) for new in rows)
                or r["kind"] == "antwort" and r["meta"].get("frage") not in asked):
            continue
        if helper := runs.helper(home, r):
            rows.append({**r, "hilfe": helper})
    return rows[:OFFERS]


# --- Startseite und Log lesen --------------------------------------------------------------------------------------
def _section(text: str, wanted) -> list:
    """Zeilen des ersten Abschnitts, dessen Überschrift passt."""
    lines, inside = [], False
    for ln in text.splitlines():
        if _HEAD.match(ln):
            if inside:
                break
            inside = wanted(ln.lstrip("#").strip().casefold())
        elif inside:
            lines.append(ln)
    return lines


def questions(text: str) -> list:
    """[{"frage", "antworten"}] aus dem Abschnitt „Fragen an dich“ der Startseite. Stehen am Ende einer Frage Antworten
    zur Wahl in Klammern, kommen sie einzeln heraus."""
    items = []
    for ln in _section(text, lambda head: "fragen" in head):
        m = _ITEM.match(ln)
        if m and len(m.group(1)) < 2:
            items.append(m.group(2).strip())
        elif items and ln[:1].isspace() and ln.strip():
            items[-1] += " " + ln.strip()
        elif ln.strip():
            break   # Text nach der Liste gehört nicht mehr zur Frage
    out = []
    for item in items:
        if care.is_none_marker(item):
            continue
        m = _OPTIONS.search(item)
        out.append({"frage": item[:m.start()].strip() if m else item,
                    "antworten": [a.strip() for a in m.group(1).split(" / ") if a.strip()] if m else []})
    return out


def log_entries(text: str, limit: int = 5) -> list:
    """Die neuesten Einträge des Logs, egal ob neue oben oder unten stehen."""
    entries = []
    for ln in text.splitlines():
        m = _LOG_HEAD.match(ln)
        if m:
            art, sep, title = m.group(2).partition("|")
            entries.append({"tag": m.group(1), "art": art.strip() if sep else "", "titel": (title if sep else art).strip(),
                            "text": []})
        elif _HEAD.match(ln):
            entries.append(None)   # fremde Überschrift: der Eintrag davor ist zu Ende
        elif entries and entries[-1]:
            entries[-1]["text"].append(ln)
    entries = [{**e, "text": "\n".join(e["text"]).strip()[:LOG_TEXT]} for e in entries if e]
    if entries and entries[0]["tag"] > entries[-1]["tag"]:
        entries.reverse()
    return entries[-limit:][::-1]
