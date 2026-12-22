"""Läufe, die im Brain arbeiten: vorher sichern, danach nachprüfen, alles zurücknehmen können.

- Claude kann nur in `wiki/` schreiben, alles daneben ist gesperrt (locks).
- Umbenennen und ins Archiv legen erledigt die App nach dem Lauf, ohne etwas zu überschreiben.
- Das Ergebnis kommt aus dem Vergleich der Dateien mit der Sicherung, nicht aus dem, was Claude meldet. Von Claude
  stammen nur die Worte dazu.
- „Alles rückgängig“ lässt stehen, was nach dem Lauf jemand geändert hat.

In den Angaben zum Lauf (meta) stehen danach „ergebnis“ (für die Oberfläche) und „stand“ (Fingerabdrücke der
berührten Seiten, fürs Zurücknehmen). Alle Pfade gelten dort ab dem eingebundenen Ordner.
"""
import hashlib
import os
import posixpath
import re
import subprocess
import threading
import unicodedata
from pathlib import Path

from . import auftraege, backup, claude_code, comments, config, runs, settings, trash
from . import vaultwrite as vw
from .claude_code import ClaudeCodeError  # noqa: F401 – gehört zur Schnittstelle

TITLES = {"pflege": "Wochenlauf", "eingang": "Neues einarbeiten", "antwort": "Antwort eintragen",
          "uebernehmen": "Ins Brain übernehmen"}
TURNS = {"pflege": 200}
TURNS_OTHER = 100
RULE_FILES = ("AGENTS.md", "CLAUDE.md")
SHORT_MIN = 400         # Bytes: Kleinere Seiten gelten nie als „stark gekürzt“
QUESTIONS_MAX = 3
CHANGED_SINCE = "Seitdem geändert."
PLACE_TAKEN = "Der alte Platz ist belegt."
TRASH_ONLY_IN_APP = "Neue Seite. In den Papierkorb geht es nur in der Mac-App."

_PATTERN = re.compile(r"[()\[\]*?!#\\\x00-\x1f]")
_files = threading.Lock()   # Sicherung vor einem Lauf und Zurücknehmen nie gleichzeitig


# --- Starten ------------------------------------------------------------------------------------------------
def _join(rel: str, tail: str) -> str:
    return f"{rel}/{tail}" if rel else tail


def _wiki(folder: Path) -> str:
    """Wie der Ordner wiki wirklich heißt (Groß- und Kleinschreibung)."""
    return next((n for n in sorted(os.listdir(folder)) if n.casefold() == "wiki"), "wiki")


def locks(folder, comment_dir: str = "") -> list:
    """Alles neben `wiki/`, als Muster für die Sperre. Sonderzeichen werden zu „?“ (ein beliebiges Zeichen)."""
    out = ["raw/**", *RULE_FILES] + ([f"{comment_dir}/**"] if comment_dir else [])
    for name in sorted(os.listdir(folder)):
        if name.casefold() in ("wiki", "raw") or name in RULE_FILES or name == comment_dir:
            continue
        out.append(_PATTERN.sub("?", name) + ("/**" if (Path(folder) / name).is_dir() else ""))
    return out


def _originals(root: Path, brain: str) -> dict:
    """{Pfad: (Größe, Änderungszeit)} aller Dateien in raw/. Große Originale werden so nicht ganz gelesen."""
    out = {}
    for dirpath, _, names in os.walk(root / _join(brain, "raw")):
        for n in names:
            p = os.path.join(dirpath, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            out[unicodedata.normalize("NFC", Path(os.path.relpath(p, root)).as_posix())] = (st.st_size, st.st_mtime_ns)
    return out


def start(home, clock, vault, brain: str, kind: str, prompt: str, *, reindex, corrections=None, meta=None,
          popen=subprocess.Popen) -> dict:
    """Startet eine Arbeit in einem Brain und liefert die Zusammenfassung des Laufs.
    reindex(Kennung) liest den Ordner danach neu ein, corrections: {Kennung: Seite} offener Korrekturen im Auftrag."""
    root = Path(vault.path)
    folder = root / vw.check_folder(brain) if brain else root
    if not folder.is_dir():
        raise FileNotFoundError("Den Ordner dieses Brains gibt es gerade nicht.")
    path, stored = claude_code.locate(home), settings.load(home)
    before: dict = {}

    def save_first():
        with _files:
            info = backup.create(home, vault.id, root, brain, f"vor: {TITLES[kind]}", clock,
                                 exclude=config.effective_exclude(vault), keep=vault.backup_keep,
                                 skip_files=[vault.catalog_path or ""])
            before["pages"] = {f["path"]: (f["sha256"], f["size"]) for f in info["files"]}
            before["originals"] = _originals(root, brain)
        return info["id"]

    def check(run):
        try:
            _check(run, vault, root, brain, clock, before, corrections or {})
        finally:
            _again(reindex, vault.id)

    return runs.start(home, clock, path, vault=vault.id, brain=brain, folder=folder, title=TITLES[kind], prompt=prompt,
                      kind=kind, level="bearbeiten", model=stored["model_care"], minutes=stored["run_minutes"],
                      max_turns=TURNS.get(kind, TURNS_OTHER), schema=auftraege.WORK_SCHEMA,
                      protect=locks(folder, "" if brain else vault.comment_dir), before=save_first, after=check,
                      meta={**(meta or {}), **({"korrekturen": corrections} if corrections else {})}, popen=popen)


def _again(reindex, vault_id: str) -> None:
    try:
        reindex(vault_id)
    except Exception:  # noqa: BLE001 – das Beobachten der Dateien holt es nach
        pass


# --- Antwort lesen: Sie ist nur ein Vorschlag und kann alles enthalten -------------------------------------------
def _items(answer, key: str, kind) -> list:
    value = answer.get(key) if isinstance(answer, dict) else None
    return [x for x in value if isinstance(x, kind)] if isinstance(value, list) else []


def _line(value, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _page(brain: str, value) -> str:
    """Pfad einer Seite aus der Antwort, ab dem eingebundenen Ordner. Unbrauchbares ergibt ""."""
    text = unicodedata.normalize("NFC", _line(value, 500)).strip("`").replace("\\", "/")
    if not text:
        return ""
    if not text.lower().endswith(".md"):
        text += ".md"
    if not (brain and text.startswith(brain + "/")):
        text = _join(brain, text)
    return posixpath.normpath(text)


# --- Nachprüfen ----------------------------------------------------------------------------------------------
def _pages(root: Path, rels) -> dict:
    """{Pfad: (Prüfsumme, Größe)} der vorhandenen Dateien."""
    out = {}
    for rel in rels:
        p = root / rel
        if p.is_file() and not p.is_symlink():
            data = p.read_bytes()
            out[rel] = (hashlib.sha256(data).hexdigest(), len(data))
    return out


def _md_in(root: Path, folder: str) -> list:
    out = []
    for dirpath, dirnames, names in os.walk(root / folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        out += [unicodedata.normalize("NFC", Path(os.path.relpath(os.path.join(dirpath, n), root)).as_posix())
                for n in names if n.lower().endswith(".md") and not n.startswith(".")]
    return out


def _move(root: Path, vault, brain: str, wiki: str, wanted) -> tuple:
    """Verschiebt, was Claude nennt. Liefert (erledigt, abgelehnt)."""
    done, refused = [], []
    for item in wanted:
        old, new, why = _page(brain, item.get("von")), _page(brain, item.get("nach")), _line(item.get("warum"), 300)
        try:
            if not (old.startswith(wiki + "/") and new.startswith(wiki + "/")):
                raise ValueError("Verschoben wird nur innerhalb von wiki.")
            if trash.is_protected(old) or trash.is_protected(new):
                raise ValueError("Die Grundseiten bleiben, wo sie sind.")
            if not (root / old).is_file():
                raise ValueError("Diese Seite gibt es nicht.")
            vw.move_file(root, old, new, vw.fingerprint(root / old), wiki)
        except (ValueError, OSError, vw.WriteConflict) as e:
            refused.append({"von": _line(item.get("von"), 300), "nach": _line(item.get("nach"), 300), "grund": str(e)[:300]})
            continue
        _move_corrections(root, vault, old, new)
        done.append({"von": old, "nach": new, "warum": why})
    return done, refused


def _move_corrections(root: Path, vault, old: str, new: str) -> None:
    try:
        comments.move(root, vault.comment_dir, old, new)
    except (comments.CommentError, vw.WriteConflict, ValueError, OSError):
        pass  # sie bleiben unter dem alten Namen stehen


def _check(run, vault, root: Path, brain: str, clock, before: dict, corrections: dict) -> None:
    """Vergleicht das Brain mit dem Stand davor und trägt das Ergebnis in den Lauf ein."""
    folder = root / brain if brain else root
    if not (folder.is_dir() and (folder / _wiki(folder)).is_dir()):
        run.status, run.error, run.reason = "error", ("Der Ordner war nach dem Lauf nicht erreichbar, deshalb fehlt die "
                                                      "Prüfung. Die Sicherung von vorher ist da."), ""
        return
    wiki = _join(brain, _wiki(folder))
    pages = {p: v for p, v in before["pages"].items() if p.startswith(wiki + "/")}
    answer = run.answer if run.status == "done" else None
    moved, refused = _move(root, vault, brain, wiki, _items(answer, "verschieben", dict))
    where = {p: p for p in pages}             # Pfad vorher → Pfad jetzt, auch nach mehreren Schritten
    for m in moved:
        for p, q in where.items():
            if q == m["von"]:
                where[p] = m["nach"]
                break
    now = _pages(root, [*_md_in(root, wiki), *(p for p in pages)])
    told = {_page(brain, i.get("seite")): _line(i.get("was"), 300) for i in _items(answer, "seiten", dict)}
    rows, missing, shorter = [], [], []
    for old, new in where.items():
        if new not in now:
            missing.append(old)
        elif now[new][0] != pages[old][0]:
            rows.append({"seite": new, "was": told.get(new) or told.get(old) or "", "neu": False})
            size, size_now = pages[old][1], now[new][1]
            if size > SHORT_MIN and size_now * 2 < size and posixpath.basename(new).casefold() != "start.md":
                shorter.append({"seite": new, "vorher": size, "nachher": size_now})
    known = set(where.values())
    rows += [{"seite": p, "was": told.get(p, ""), "neu": True} for p in now if p not in known]
    originals = _originals(root, brain)
    rules = [_join(brain, n) for n in RULE_FILES if _join(brain, n) in before["pages"]]
    rules_now = _pages(root, rules)
    check = {"fehlt": sorted(missing), "originale": sorted(p for p, v in before["originals"].items() if originals.get(p) != v),
             "regeln": [r for r in rules if rules_now.get(r) != before["pages"][r]],
             "gekuerzt": sorted(shorter, key=lambda s: s["seite"])}
    summary = answer.get("zusammenfassung") if isinstance(answer, dict) else ""
    run.meta["ergebnis"] = {
        "zusammenfassung": summary.strip()[:4000] if isinstance(summary, str) else "",
        "seiten": sorted(rows, key=lambda r: r["seite"]),
        "verschoben": [{"von": old, "nach": new, "warum": next((m["warum"] for m in reversed(moved) if m["nach"] == new), "")}
                       for old, new in where.items() if old != new],
        "nicht_verschoben": refused,
        "korrekturen": _tick(root, vault, clock, _items(answer, "korrekturen", str), corrections),
        "fragen": [q for q in (_line(f, 500) for f in _items(answer, "fragen", str)) if q][:QUESTIONS_MAX],
        "pruefung": {"ok": not any(check.values()), **check}}
    touched = {r["seite"] for r in rows} | {new for old, new in where.items() if old != new}
    run.meta["stand"] = {p: vw.fingerprint(root / p) for p in sorted(touched) if p in now}


def _tick(root: Path, vault, clock, ids, corrections: dict) -> list:
    """Hakt die umgesetzten Korrekturen ab. Nur solche, die im Auftrag standen."""
    done = []
    for kid in dict.fromkeys(i for i in ids if i in corrections):
        try:
            done += comments.mark_done(root, vault.comment_dir, corrections[kid], [kid], clock())
        except (comments.CommentError, vw.WriteConflict, ValueError, OSError):
            pass
    return done


# --- Zurücknehmen ----------------------------------------------------------------------------------------------
def undo(home, clock, vault, run_id: str, helper, *, reindex) -> dict:
    """„Alles rückgängig“: {"zurueck": [Seiten], "geblieben": [{"seite", "grund"}]}.
    helper: Papierkorb des Macs für neue Seiten oder None."""
    data = runs.status(home, run_id)
    if data["vault"] != vault.id:
        raise LookupError("Diesen Lauf gibt es hier nicht.")
    meta = data["meta"]
    result, stand = meta.get("ergebnis"), meta.get("stand") or {}
    if meta.get("rueckgaengig"):
        raise ValueError("Dieser Lauf ist schon zurückgenommen.")
    if not result:
        raise ValueError("Für diesen Lauf gibt es kein geprüftes Ergebnis. Vergleich ihn mit der Sicherung.")
    root = Path(vault.path)
    with _files:
        if runs.busy("arbeit"):
            raise runs.RunBusy("Claude arbeitet gerade. Zurücknehmen geht danach.")
        backup.info(home, vault.id, data["backup"])  # fehlt die Sicherung, geht gar nichts
        backup.create_files(home, vault.id, root, [p for p in stand if (root / p).is_file()], "vor dem Zurücknehmen", clock)
        back, stayed = _take_back(home, vault, root, data, result, stand, helper)
        _reopen(root, vault, result, meta.get("korrekturen") or {}, {s["seite"] for s in stayed})
    out = {"zurueck": sorted(back), "geblieben": sorted(stayed, key=lambda s: s["seite"])}
    runs.set_meta(home, run_id, "rueckgaengig", {"zeit": clock().isoformat(timespec="seconds"), **out})
    _again(reindex, vault.id)
    return out


def _take_back(home, vault, root: Path, data: dict, result: dict, stand: dict, helper) -> tuple:
    """Erst die verschobenen Seiten, dann die Inhalte, dann neue und fehlende Seiten."""
    wiki = _join(data["brain"], _wiki(root / data["brain"]))
    back, stayed = [], []
    saved = lambda rel: backup.read_file(home, vault.id, data["backup"], rel)

    def attempt(rel: str, fn) -> bool:
        try:
            fn()
        except vw.WriteConflict:
            stayed.append({"seite": rel, "grund": CHANGED_SINCE})
        except (ValueError, KeyError, OSError) as e:
            stayed.append({"seite": rel, "grund": str(e)[:300]})
        else:
            return True
        return False

    todo, place = [(m["nach"], m["von"]) for m in result["verschoben"]], {}
    while todo:                     # mehrere Durchgänge: Ein Platz kann erst durch den vorigen Schritt frei werden
        wait = [(new, old) for new, old in todo if (root / old).exists()]
        if len(wait) == len(todo):
            stayed += [{"seite": new, "grund": PLACE_TAKEN} for new, _ in wait]
            break
        for new, old in todo:
            if (new, old) not in wait and attempt(new, lambda: vw.move_file(root, new, old, stand[new], wiki)):
                _move_corrections(root, vault, new, old)
                place[new] = old
        todo = wait
    left = {s["seite"] for s in stayed}
    for row in result["seiten"]:
        rel = row["seite"]
        old = place.get(rel, rel)
        if rel in left or (row["neu"] and not (root / rel).exists()):
            continue
        if not row["neu"]:
            ok = attempt(rel, lambda: vw.replace_file(root, old, saved(old), stand[rel]))
        elif helper is None:
            stayed.append({"seite": rel, "grund": TRASH_ONLY_IN_APP})
            continue
        else:
            ok = attempt(rel, lambda: vw.move_to_trash(root, rel, stand[rel], helper))
        if ok:
            back.append(old)
    back += [old for old in place.values() if old not in back and old not in {s["seite"] for s in stayed}]
    for rel in result["pruefung"]["fehlt"]:
        if not (root / rel).exists() and attempt(rel, lambda: vw.create_file(root, rel, saved(rel))):
            back.append(rel)
    return back, stayed


def _reopen(root: Path, vault, result: dict, corrections: dict, stayed: set) -> None:
    """Öffnet die abgehakten Korrekturen wieder, außer die Seite ist geblieben, wie sie nach dem Lauf war."""
    moved = {m["von"]: m["nach"] for m in result["verschoben"]}
    for kid in result["korrekturen"]:
        page = corrections.get(kid)
        if page and page not in stayed and moved.get(page) not in stayed:
            try:
                comments.reopen(root, vault.comment_dir, page, [kid])
            except (comments.CommentError, vw.WriteConflict, ValueError, OSError):
                pass
