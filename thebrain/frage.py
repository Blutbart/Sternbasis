"""„Frag dein Brain“: Claude liest in einem Brain und antwortet nur aus dem, was dort steht.

Der Lauf darf nur lesen (runs, Stufe „lesen“). Fragen und Antworten stehen in fragen.json in den App-Daten, nie im
Brain. Erst „Ins Brain übernehmen“ macht aus einer Antwort dauerhaftes Wissen (arbeit.py).
"""
import json
import re
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from . import arbeit, auftraege, brains, claude_code, config, runs, settings, sperren
from . import vaultwrite as vw
from .render import RenderContext
from .store import load_link_index, note_meta

QUESTION_MAX = 2000
KEEP = 60                              # so viele Fragen bleiben stehen, über alle Brains
MINUTES = 10
TURNS = 40
SESSION_FOR = timedelta(days=1)        # so lange geht eine Nachfrage in derselben Sitzung weiter
FIELDS = ("id", "vault", "brain", "frage", "antwort", "gelesen", "zeit", "session", "nach", "uebernommen")
_LINK = re.compile(r"\[\[([^\]\n|#]+)")
_lock = threading.RLock()


# --- Verlauf ----------------------------------------------------------------------------------------------------
def _file(home) -> Path:
    return Path(home) / "fragen.json"


def _ok(e) -> bool:
    return (isinstance(e, dict) and all(isinstance(e.get(k), list if k == "gelesen" else str) for k in FIELDS)
            and all(isinstance(p, str) for p in e["gelesen"]))


def _all(home) -> list:
    """Älteste zuerst."""
    try:
        rows = json.loads(_file(home).read_text(encoding="utf-8"))["fragen"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [e for e in rows if _ok(e)] if isinstance(rows, list) else []


def _write(home, rows: list) -> None:
    config.write_json(_file(home), {"fragen": rows[-KEEP:]}, private=True)


def _store(home, entry: dict) -> None:
    with _lock:
        _write(home, [e for e in _all(home) if e["id"] != entry["id"]] + [entry])


def load(home, vid=None, brain=None) -> list:
    """Neueste zuerst."""
    return [e for e in reversed(_all(home)) if vid in (None, e["vault"]) and brain in (None, e["brain"])]


def get(home, entry_id: str) -> dict:
    for e in _all(home):
        if e["id"] == entry_id:
            return e
    raise LookupError("Diese Frage gibt es nicht (mehr).")


def remove(home, entry_id: str) -> None:
    with _lock:
        _write(home, [e for e in _all(home) if e["id"] != entry_id])


def forget(home, vid: str) -> None:
    """Der Ordner ist nicht mehr eingebunden."""
    with _lock:
        _write(home, [e for e in _all(home) if e["vault"] != vid])


# --- Fragen --------------------------------------------------------------------------------------------------------
def _folder(vault, brain: str) -> tuple:
    """(Startordner, Pfad davor)."""
    root = Path(vault.path)
    rel = "" if brain in ("", brains.FOLDER) else vw.check_folder(brain, known=True)
    folder = root / rel if rel else root
    if not folder.is_dir():
        raise FileNotFoundError("Den Ordner dieses Brains gibt es gerade nicht.")
    return folder, f"{rel}/" if rel else ""


def ask(home, clock, vault, brain: str, question, *, previous: str = "", alone: bool = False, popen=subprocess.Popen) -> dict:
    """Stellt eine Frage und liefert die Zusammenfassung des Laufs. previous: Kennung der Frage davor (Nachfrage).
    alone: Der Fragende darf nur dieses Brain sehen. Claude liest dann auch die Regeldateien der Ordner darüber nicht, in denen
    die übrigen Brains stehen, und setzt keine Sitzung fort, in der sie schon vorkamen."""
    question = question.strip() if isinstance(question, str) else ""
    if not question or len(question) > QUESTION_MAX:
        raise ValueError(f"Bitte eine Frage eingeben (höchstens {QUESTION_MAX} Zeichen).")
    folder, prefix = _folder(vault, brain)
    today, whole, resume = clock().date().isoformat(), brain == brains.FOLDER, None
    if previous:
        old = get(home, previous)
        if (old["vault"], old["brain"]) != (vault.id, brain):
            raise LookupError("Diese Frage gehört zu einem anderen Brain.")
        if old["session"] and not alone and clock() - datetime.fromisoformat(old["zeit"]) < SESSION_FOR:
            resume, prompt = old["session"], auftraege.follow_up(question)
        else:
            prompt = auftraege.ask(today, question, whole, (old["frage"], old["antwort"]))
    else:
        prompt = auftraege.ask(today, question, whole)
    path, stored = claude_code.locate(home), settings.load(home)
    hide = sperren.hidden(config.effective_exclude(vault), prefix.rstrip("/"))

    def keep(run):
        if run.status == "done" and run.result:
            _store(home, {"id": run.id, "vault": vault.id, "brain": brain, "frage": question, "antwort": run.result,
                          "gelesen": [prefix + p for p in run.read], "zeit": run.started.isoformat(timespec="seconds"),
                          "session": run.session, "nach": previous, "uebernommen": ""})

    return runs.start(home, clock, path, vault=vault.id, brain=brain, folder=folder, title=question, prompt=prompt,
                      kind="frage", level="lesen", resume=resume, model=stored["model_ask"], max_turns=TURNS,
                      minutes=MINUTES, hide=hide, skip=_rules_above(folder) if alone else (), after=keep, meta={"frage": question, "nach": previous}, popen=popen)


def _rules_above(folder) -> list:
    """Regeldateien, die Claude Code von selbst aus den Ordnern über dem Startordner lädt. Klammern und andere Zeichen, die in
    einem Muster etwas bedeuten, ersetzt ein Stern: Mit Schrägstrich davor findet Claude Code 2.1.355 solche Ordner nicht."""
    above = [re.sub(r"[^\w/. -]+", "*", str(p)).rstrip("/") for p in Path(folder).absolute().parents]
    return [f"{p}/{name}" for p in above for name in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md", ".claude/rules/**")]


def context(home, vid: str, brain: str, links=None) -> RenderContext:
    """Verweise in einer Antwort gelten von der Startseite des Brains aus und zeigen die Titel der Seiten.
    links: mögliche Ziele, sonst alle Seiten des Ordners."""
    db = Path(home) / "vaults" / vid / "index.sqlite"
    source = "wiki/start" if brain in ("", brains.FOLDER) else f"{brain}/wiki/start"
    return RenderContext(source, links or load_link_index(db), f"/api/v/{quote(vid, safe='')}/file/",
                         title_of=lambda note_id: (note_meta(db, note_id) or {}).get("title") or note_id)


def cited(home, vid: str, brain: str, answer: str, links=None) -> list:
    """Pfade der Seiten, die eine Antwort nennt, in ihrer Reihenfolge."""
    db, ctx = Path(home) / "vaults" / vid / "index.sqlite", context(home, vid, brain, links)
    found = (ctx.links.resolve_note(ctx.source_id, m.group(1).strip())[0] for m in _LINK.finditer(answer))
    return [note_meta(db, nid)["path"] for nid in dict.fromkeys(n for n in found if n)]


def with_titles(answer: str, ctx: RenderContext) -> str:
    """Für die Vorschau im Verlauf: „[[dach]]“ wird „[[dach|Das Dach]]“."""
    def named(m):
        page = ctx.links.resolve_note(ctx.source_id, m.group(1).strip())[0]
        return f"[[{m.group(1)}|{ctx.title_of(page)}]]" if page else m.group(0)
    return re.sub(r"\[\[([^\]\n|#]+)\]\]", named, answer)


def adopt(home, clock, vault, entry_id: str, *, reindex) -> dict:
    """„Ins Brain übernehmen“: startet die Arbeit und merkt sich bei der Frage, welcher Lauf es war."""
    entry = get(home, entry_id)
    if entry["vault"] != vault.id:
        raise LookupError("Diese Frage gehört zu einem anderen Ordner.")
    brain = entry["brain"]
    if brain == brains.FOLDER:
        raise ValueError("Im ganzen Ordner ist nicht klar, wohin damit. Stell die Frage in einem Brain.")
    prefix = f"{brain}/" if brain else ""
    pages = [p[len(prefix):] for p in cited(home, vault.id, brain, entry["antwort"]) if p.startswith(prefix)]
    prompt = auftraege.adopt(clock().date().isoformat(), entry["frage"], entry["antwort"], pages)
    run = arbeit.start(home, clock, vault, brain, "uebernehmen", prompt, reindex=reindex, meta={"frage": entry_id})
    _store_adopted(home, entry_id, run["id"])
    return run


def _store_adopted(home, entry_id: str, run_id: str) -> None:
    with _lock:
        _write(home, [{**e, "uebernommen": run_id} if e["id"] == entry_id else e for e in _all(home)])
