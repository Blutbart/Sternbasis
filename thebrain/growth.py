"""Wissenszuwachs: seit wann es jede Seite gibt, abgeleitet aus den Einlese-Läufen.

Beim Einlesen merkt sich die App in den App-Daten (vaults/<Kennung>/growth.json), an welchem Tag sie eine Seite
zum ersten Mal sah, und die Tageszahlen (Seiten, Wörter, Verweise). Der erste Lauf ist der Ausgangsstand und
zählt nicht als „neu“. Die Datei ist abgeleitet, wird nie von Hand bearbeitet und ändert nichts im eingebundenen Ordner.
„Heute“ kommt immer als Parameter (Tests hängen nicht von der Uhr ab).
"""
import json
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

VERSION = 1
KEEP_DAYS = 400


def _file(home, vid: str) -> Path:
    return Path(home) / "vaults" / vid / "growth.json"


def load(home, vid: str) -> dict:
    try:
        data = json.loads(_file(home, vid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return {}
    fs, days = data.get("first_seen"), data.get("days")
    if not isinstance(fs, dict) or not isinstance(days, dict):
        return {}
    return {"version": VERSION, "baseline": str(data.get("baseline") or ""),
            "first_seen": {k: v for k, v in fs.items() if isinstance(k, str) and isinstance(v, str)},
            "days": {k: v for k, v in days.items() if isinstance(k, str) and isinstance(v, dict)}}


def _save(home, vid: str, data: dict) -> None:
    f = _file(home, vid)
    f.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".growth-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        os.replace(tmp, f)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def update(home, vid: str, notes, links: int, today: date) -> dict:
    """notes: [(Kennung, Wörter)]. Merkt neue Kennungen mit dem heutigen Tag und die Tageszahlen."""
    old = load(home, vid)
    day = today.isoformat()
    first = not old
    seen = old.get("first_seen", {})
    ids = [(i, w) for i, w in notes if isinstance(i, str)]
    fs = {i: seen.get(i, "" if first else day) for i, _ in ids}
    days = dict(old.get("days", {}))
    cur = {"notes": len(ids), "words": sum(int(w or 0) for _, w in ids), "links": int(links or 0)}
    if day in days and isinstance(days[day].get("n0"), int):
        start = {"n0": days[day]["n0"], "w0": days[day].get("w0", cur["words"])}
    else:  # Ausgangswert des Tages: letzter Stand davor, beim allerersten Lauf der aktuelle
        prev = [k for k in days if k < day]
        last = days[max(prev)] if prev else cur
        start = {"n0": int(last.get("notes", 0)), "w0": int(last.get("words", 0))}
    days[day] = {**cur, **start}
    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    days = {k: v for k, v in days.items() if k >= cutoff}
    data = {"version": VERSION, "baseline": old.get("baseline") or day, "first_seen": fs, "days": days}
    _save(home, vid, data)
    return data
