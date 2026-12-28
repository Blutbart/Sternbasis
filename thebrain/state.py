"""Merkzettel der Oberfläche in app_home/ui-state.json: was zuletzt offen war, Gemerktes, Darstellung.

Liegt im Kern und nicht im Browser, weil der Port bei jedem Start wechselt. Ungültige Werte werden zum Standard.
Einträge älterer Versionen bleiben in der Datei stehen, damit 0.10.1 mit ihnen weiter startet.
"""
import json
import threading
from pathlib import Path

from .config import load_registry, write_json

VIEWS = ("station", "gehirn", "liste")
# der erste Wert ist der Standard
CHOICES = {"theme": ("system", "light", "dark"), "reading": ("medium", "small", "large")}
SWITCHES = {"motion": True, "names": True, "sound": False, "voice": False, "scenes": True}
GLASS_MAX = 100
VAULTS_MAX = 50
# Listen je Ordner {Kennung: [Eintrag, …]} mit Höchstzahl
LISTS = {"recent": 20, "favorites": 500, "trash_marks": 500, "care_hidden": 2000, "tools": 1000}
ENTRY_MAX = 1000

_lock = threading.Lock()


def _file(home) -> Path:
    return Path(home) / "ui-state.json"


def _raw(home) -> dict:
    try:
        data = json.loads(_file(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _known_vaults(home):
    """Kennungen der eingebundenen Ordner; None, wenn vaults.json fehlerhaft ist (dann nichts verwerfen)."""
    try:
        return {v.id for v in load_registry(home)}
    except ValueError:
        return None


def _appearance(data) -> dict:
    data = data if isinstance(data, dict) else {}
    out = {k: data[k] if data.get(k) in allowed else allowed[0] for k, allowed in CHOICES.items()}
    for k, default in SWITCHES.items():
        out[k] = data[k] if isinstance(data.get(k), bool) else default
    g = data.get("glass")
    out["glass"] = g if isinstance(g, int) and not isinstance(g, bool) and 0 <= g <= GLASS_MAX else 0
    return out


def _lists(data, known, limit: int) -> dict:
    out = {}
    for vid, items in (data.items() if isinstance(data, dict) else ()):
        if not isinstance(vid, str) or not isinstance(items, list) or (known is not None and vid not in known):
            continue
        clean = list(dict.fromkeys(i[:ENTRY_MAX] for i in items if isinstance(i, str) and i))[:limit]
        if clean and len(out) < VAULTS_MAX:
            out[vid] = clean
    return out


def _clean(data: dict, known) -> dict:
    text = lambda k: data[k][:ENTRY_MAX] if isinstance(data.get(k), str) else ""
    out = {"active_vault": text("active_vault"), "active_brain": text("active_brain"),
           "view": data["view"] if data.get("view") in VIEWS else VIEWS[0],
           "appearance": _appearance(data.get("appearance"))}
    for key, limit in LISTS.items():
        out[key] = _lists(data.get(key), known, limit)
    return out


def load(home) -> dict:
    return _clean(_raw(home), _known_vaults(home))


def save(home, changes: dict) -> dict:
    """Übernimmt nur, was in `changes` steht; Darstellung und Listen je Ordner werden einzeln ersetzt."""
    if not isinstance(changes, dict):
        raise ValueError("Ungültige Anfrage.")
    with _lock:
        raw = _raw(home)
        merged = dict(raw)
        for key, value in changes.items():
            if key in LISTS or key == "appearance":
                old = raw.get(key) if isinstance(raw.get(key), dict) else {}
                merged[key] = {**old, **value} if isinstance(value, dict) else {}
            elif key in ("active_vault", "active_brain", "view"):
                merged[key] = value
        clean = _clean(merged, _known_vaults(home))
        old_look = raw.get("appearance") if isinstance(raw.get("appearance"), dict) else {}
        write_json(_file(home), {**raw, **clean, "appearance": {**old_look, **clean["appearance"]}})
    return clean


def unmark_trash(home, vid: str, rels) -> dict:
    """Vormerkung „zum Löschen“ aufheben (nach dem Löschen)."""
    drop = set(rels)
    marks = load(home)["trash_marks"].get(vid, [])
    return save(home, {"trash_marks": {vid: [r for r in marks if r not in drop]}})
