"""Neues einarbeiten und Antworten eintragen: Auftrag zusammenstellen und die Arbeit starten.

Arbeitet die KI gerade an etwas anderem, merkt sich die App den Wunsch „Neues einarbeiten“ (einarbeiten.json in den
App-Daten) und startet ihn, sobald Platz ist. Andere Arbeiten warten nicht, sie melden, dass sie beschäftigt ist.
"""
import json
import threading
from datetime import timedelta
from pathlib import Path

from . import arbeit, auftraege, brains, config, eingang, ki, runs

LOOK_AGAIN = timedelta(minutes=10)
TEXT_MAX = 4000
_lock = threading.RLock()
_look: dict = {}      # (Ordner, Brain) → wann ein gescheiterter Start wieder dran ist


# --- Merken, was wartet ----------------------------------------------------------------------------------------
def _file(home) -> Path:
    return Path(home) / "einarbeiten.json"


def waiting(home) -> list:
    """[{"vault", "brain", "dateien", "grund"}]"""
    try:
        rows = json.loads(_file(home).read_text(encoding="utf-8"))["wartet"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    ok = lambda r: (isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("vault", "brain", "grund"))
                    and isinstance(r.get("dateien"), list) and all(isinstance(p, str) for p in r["dateien"]))
    return [r for r in rows if ok(r)] if isinstance(rows, list) else []


def _write(home, rows: list) -> None:
    config.write_json(_file(home), {"wartet": rows}, private=True)


def _put(home, vid: str, brain: str, paths, reason: str) -> None:
    with _lock:
        _write(home, [r for r in waiting(home) if (r["vault"], r["brain"]) != (vid, brain)]
               + [{"vault": vid, "brain": brain, "dateien": sorted(set(paths)), "grund": reason}])


def _drop(home, vid: str, brain: str) -> None:
    with _lock:
        _look.pop((vid, brain), None)
        _write(home, [r for r in waiting(home) if (r["vault"], r["brain"]) != (vid, brain)])


def remember(home, vid: str, brain: str, paths) -> None:
    """Merkt sich Dateien zum Einarbeiten, zusätzlich zu denen, die schon warten."""
    with _lock:
        old = [p for r in waiting(home) if (r["vault"], r["brain"]) == (vid, brain) for p in r["dateien"]]
        _look.pop((vid, brain), None)
        _put(home, vid, brain, [*old, *paths], "")


def forget(home, vid: str) -> None:
    """Der Ordner ist nicht mehr eingebunden."""
    with _lock:
        if waiting(home):
            _write(home, [r for r in waiting(home) if r["vault"] != vid])


def forget_all(home) -> None:
    """Hier arbeitet jetzt ein anderer Kern. Die Dateien liegen weiter in raw/ und stehen dort unter „Neues“."""
    with _lock:
        if waiting(home):
            _write(home, [])


# --- Starten -----------------------------------------------------------------------------------------------------
def _loose(home, vid: str, brain: str) -> list:
    view = brains.load(home, vid)["views"].get(brain)
    return [view["originals"][i] for i in view["loose"]] if view else []


def _launch(home, clock, vault, brain: str, paths, reindex, helper: str) -> dict:
    text = eingang.describe(vault.path, brain, paths)
    if not text.strip():
        raise ValueError("Es gibt nichts Neues zum Einarbeiten.")
    prompt = auftraege.inbox(clock().date().isoformat(), text)
    return arbeit.start(home, clock, vault, brain, "eingang", prompt, reindex=reindex, needs=paths, helper=helper,
                        meta={"dateien": list(paths)})


def request(home, clock, vault, brain: str, paths=None, *, reindex, helper: str = "") -> dict:
    """Arbeitet Dateien aus raw/ ein, ohne Angabe alle, die noch keine Seite nennt.
    Liefert {"run", "wartet"}; wartet = Die KI ist beschäftigt, es geht danach von selbst los. helper: siehe arbeit.start. Wer
    einspringt, wartet nicht: Bis dahin kann die andere wieder Kontingent haben."""
    if not Path(vault.path).is_dir():
        raise FileNotFoundError("Der Ordner ist gerade nicht erreichbar.")
    paths = list(paths) if paths else _loose(home, vault.id, brain)
    if not eingang.describe(vault.path, brain, paths).strip():
        raise ValueError("Es gibt nichts Neues zum Einarbeiten.")
    ki.chosen(home, "care", helper).locate(home)
    try:
        return {"run": _launch(home, clock, vault, brain, paths, reindex, helper), "wartet": False}
    except runs.RunBusy:
        if helper:
            raise
        remember(home, vault.id, brain, paths)
        return {"run": None, "wartet": True}


def tick(home, clock, launch) -> str:
    """Startet den ersten wartenden Wunsch, wenn die KI frei ist. launch(Ordner, Brain, Dateien) startet und liefert
    die Zusammenfassung des Laufs oder None. Liefert die Kennung des Laufs oder ""."""
    for r in waiting(home):
        key = (r["vault"], r["brain"])
        if runs.busy("arbeit"):
            return ""
        if clock() < _look.get(key, clock()):
            continue
        try:
            run = launch(*key, r["dateien"])
        except (ValueError, LookupError):
            _drop(home, *key)      # die Dateien sind weg oder der Ordner ist nicht mehr eingebunden
        except Exception as e:  # noqa: BLE001 – der Grund steht in der Oberfläche, die App läuft weiter
            _put(home, *key, r["dateien"], str(e)[:300])
            _look[key] = clock() + LOOK_AGAIN
        else:
            if run:
                _drop(home, *key)
                return run["id"]
    return ""


def reply(home, clock, vault, brain: str, question, answer, *, reindex, helper: str = "") -> dict:
    """Trägt die Antwort auf eine Frage der Startseite ein."""
    texts = [t.strip() if isinstance(t, str) else "" for t in (question, answer)]
    if not all(texts) or max(map(len, texts)) > TEXT_MAX:
        raise ValueError(f"Bitte eine Antwort eingeben (höchstens {TEXT_MAX} Zeichen).")
    return arbeit.start(home, clock, vault, brain, "antwort", auftraege.reply(clock().date().isoformat(), *texts), reindex=reindex,
                        helper=helper, meta=dict(zip(("frage", "antwort"), texts)))
