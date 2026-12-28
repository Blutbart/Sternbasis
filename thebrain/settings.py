"""Einstellungen für die ganze App in app_home/settings.json. Nie Zugangsdaten.

Einträge älterer Versionen bleiben in der Datei stehen, damit 0.10.1 mit ihnen weiter startet.
"""
import json
import threading
from pathlib import Path

from .config import write_json

RUN_MINUTES = (5, 120)
PATH_MAX = 1024
# Kurznamen, die Claude Code selbst auflöst („claude --model sonnet“). Leer = was dort eingestellt ist.
MODELS = ("", "haiku", "sonnet", "opus", "fable")
# Codex kennt keine Kurznamen. Leer = was OpenAI für das Konto vorsieht.
GPT_MODELS = ("", "gpt-6-luna", "gpt-6.2-sol", "gpt-6.3-astra")
AIS = ("claude", "chatgpt")
DEFAULTS = {
    "ki": "claude",         # wer liest und schreibt, siehe ki.py
    "ki_ask": "",           # Sind beide eingerichtet: wer Fragen beantwortet. Leer = es gibt nur „ki“
    "claude_path": "",      # leer = automatisch suchen
    "claude_found": "",     # zuletzt gefundener Pfad
    "run_minutes": 30,      # Höchstdauer eines Laufs
    "notify": True,         # Mitteilung, wenn ein Lauf fertig ist
    "model_ask": "sonnet",  # Fragen: soll zügig antworten
    "model_care": "",       # Wochenlauf und Einarbeiten
    "gpt_ask": "",          # dasselbe für ChatGPT
    "gpt_care": "",
}

_lock = threading.Lock()


def _file(home) -> Path:
    return Path(home) / "settings.json"


def _path(v):
    """Absoluter Pfad oder leer; alles andere ist None."""
    if not isinstance(v, str) or len(v) > PATH_MAX or any(c in v for c in "\x00\r\n"):
        return None
    v = v.strip()
    return v if not v or v.startswith(("/", "~/")) else None


def _valid(key: str, v):
    """Gültiger Wert oder ValueError mit Meldung für den Benutzer."""
    if key in ("claude_path", "claude_found"):
        p = _path(v)
        if p is None:
            raise ValueError("Pfad zu Claude Code: bitte einen vollständigen Pfad angeben (beginnt mit /).")
        return p
    if key == "run_minutes":
        if isinstance(v, bool) or not isinstance(v, int) or not RUN_MINUTES[0] <= v <= RUN_MINUTES[1]:
            raise ValueError(f"Höchstdauer: {RUN_MINUTES[0]} bis {RUN_MINUTES[1]} Minuten.")
        return v
    if key == "notify" and isinstance(v, bool):
        return v
    allowed = {"ki": AIS, "ki_ask": ("", *AIS), "model_ask": MODELS, "model_care": MODELS, "gpt_ask": GPT_MODELS, "gpt_care": GPT_MODELS}.get(key, ())
    if isinstance(v, str) and v in allowed:
        return v
    raise ValueError(f"Ungültige Einstellung „{str(key)[:40]}“.")


def _raw(home) -> dict:
    try:
        data = json.loads(_file(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _clean(data: dict) -> dict:
    out = dict(DEFAULTS)
    for k in DEFAULTS:
        if k in data:
            try:
                out[k] = _valid(k, data[k])
            except ValueError:
                pass
    return out


def load(home) -> dict:
    return _clean(_raw(home))


def _store(home, changes: dict) -> dict:
    with _lock:
        raw = _raw(home)
        clean = _clean({**raw, **changes})
        write_json(_file(home), {**raw, **clean})
    return clean


def save(home, changes) -> dict:
    """Übernimmt Änderungen aus der Oberfläche; bei einem ungültigen Wert (ValueError) ändert sich nichts."""
    if not isinstance(changes, dict) or "claude_found" in changes:
        raise ValueError("Ungültige Anfrage.")
    return _store(home, {k: _valid(k, v) for k, v in changes.items()})


def remember_found(home, path: str) -> dict:
    """Merkt sich, wo Claude Code gefunden wurde (nur vom Kern aus)."""
    return _store(home, {"claude_found": path if _path(path) else ""})
