"""Löschliste: vorgemerkte Seiten nach Bestätigung in den Papierkorb von macOS.

Regeln:
- nur Seiten, die zum Löschen vorgemerkt sind (ui-state.json, trash_marks)
- nur Dateien mit dem Fingerabdruck aus der Vorschau (sonst „inzwischen geändert“, übersprungen)
- Anhänge nur auf Wunsch und nur, wenn keine andere Seite sie einbindet oder auf sie verweist; vorsichtig:
  auch ausgeschlossene, noch nicht eingelesene Seiten, Canvas- und HTML-Dateien, die den Dateinamen nennen, zählen
- vorher eine Sicherung „Vor dem Löschen“; misslingt sie, wird nichts entfernt
- entfernt wird nur über vaultwrite.move_to_trash (Papierkorb über die Hülle), nie endgültig
- 5 Minuten lang lässt sich das Löschen zurücknehmen (Dateien werden exklusiv neu angelegt)
- geschützt sind Anweisungen und Überblicksdateien (CLAUDE.md, AGENTS.md, README.md …) und die Grundseiten eines
  Brains (Startseite, Index, Log, meine Arbeitsregeln)
- offene Korrekturen zu gelöschten Seiten werden verworfen und beim Zurücknehmen wieder geöffnet
"""
import json
import os
import re
import secrets
import subprocess
import threading
import unicodedata
from pathlib import Path
from urllib.parse import quote

from . import backup, comments, config, laufwerk, state, vaultwrite, vorlagen
from .note import parse_note
from .store import backlinks, load_link_index, note_meta

REASON = "Vor dem Löschen"
PROTECTED = {"claude.md", "agents.md", "gemini.md", "status.md", "readme.md", "uebergabe.md", "entscheidungen.md",
             "ideen.md"}
UNDO_SECONDS = 300
HELPER_TIMEOUT = 30
_MDLINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_UNDO: dict = {}             # Kennung -> {vault, backup, files, notes, at}; nur im Speicher, nur 5 Minuten
_UNDO_LOCK = threading.Lock()


class TrashError(Exception):
    """Löschen bzw. Zurücknehmen geht nicht (keine Hülle, abgelaufen, …)."""


# --- Hülle ------------------------------------------------------------------------------------
def run_helper(cmd: list, path: str):
    """Ruft die Hülle mit „--trash <Datei>“ auf. Antwort: (ok, Meldung)."""
    try:
        r = subprocess.run(cmd + ["--trash", path], capture_output=True, timeout=HELPER_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"Papierkorb nicht erreichbar: {e}"
    try:
        data = json.loads(r.stdout.decode("utf-8", errors="replace") or "{}")
    except ValueError:
        data = {}
    if r.returncode == 0 and data.get("ok") is True:
        return True, ""
    return False, str(data.get("error") or "Papierkorb hat die Datei nicht angenommen.")[:300]


def helper_runner(env=None):
    """Runner über die Hülle, wenn THEBRAIN_TRASH_HELPER auf ein ausführbares Programm zeigt; sonst None."""
    env = os.environ if env is None else env
    helper = env.get("THEBRAIN_TRASH_HELPER", "")
    if not helper or not os.path.isabs(helper) or not os.access(helper, os.X_OK):
        return None
    return lambda path: run_helper([helper], path)


# --- Vorschau ---------------------------------------------------------------------------------
def _db(home, vid: str) -> Path:
    return Path(home) / "vaults" / vid / "index.sqlite"


def _all_notes(db: Path) -> list:
    import sqlite3
    if not db.is_file():
        return []
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute("SELECT id, path, title, size, mtime FROM notes ORDER BY id").fetchall()
    finally:
        con.close()


def _asset_refs(root: Path, v, rel: str, nid: str, index) -> set:
    """Anhänge, auf die eine Seite verweist (eingebunden, als Wikilink oder Markdown-Verweis)."""
    p = root / rel
    try:
        raw = p.read_bytes()
    except OSError:
        return set()
    note = parse_note(rel, raw, v.title_keys, v.tag_keys)
    targets = list(note.embeds) + [link.target for link in note.links]
    text = raw.decode("utf-8", errors="replace")
    targets += [m.group(1) for m in _MDLINK.finditer(text) if "://" not in m.group(1)]
    out = set()
    for t in targets:
        from urllib.parse import unquote
        a = index.resolve_asset(nid, unquote(t).split("#", 1)[0])
        if a:
            out.add(a)
    return out


def _fp(root: Path, rel: str) -> str:
    try:
        p = vaultwrite.target(root, rel)
        return vaultwrite.fingerprint(p) if p.is_file() and not p.is_symlink() else ""
    except (OSError, ValueError):
        return ""


_REF_EXT = (".md", ".canvas", ".html", ".htm")
_REF_READ_MAX = 5 * 1024 * 1024


def _named_elsewhere(root: Path, skip: set, assets: set) -> set:
    """Anhänge, deren Dateiname in einer anderen Datei (Seite, Canvas, HTML) auf der Platte vorkommt, auch in
    ausgeschlossenen oder noch nicht eingelesenen. Grob und deshalb vorsichtig: im Zweifel bleibt der Anhang, auch wenn
    sich irgendetwas nicht lesen lässt."""
    names = {a: {os.path.basename(a), quote(os.path.basename(a))} for a in assets}
    used, unread = set(), []
    for dirpath, dirnames, filenames in os.walk(root, onerror=unread.append, followlinks=False):
        if unread:
            break
        dirnames[:] = [d for d in dirnames if d + "/" not in config.NEVER and not os.path.islink(os.path.join(dirpath, d))]
        for f in filenames:
            if not f.lower().endswith(_REF_EXT):
                continue
            full = os.path.join(dirpath, f)
            rel = unicodedata.normalize("NFC", Path(os.path.relpath(full, root)).as_posix())
            if rel in skip or os.path.islink(full):
                continue
            try:
                with open(full, "rb") as fh:
                    text = unicodedata.normalize("NFC", fh.read(_REF_READ_MAX).decode("utf-8", errors="replace"))
            except OSError:
                return set(assets)
            for a in [a for a in names if a not in used]:
                if any(n in text for n in names[a]):
                    used.add(a)
            if len(used) == len(names):
                return used
    return set(assets) if unread else used


def _exclusive_assets(root: Path, v, db: Path, chosen: set, rows: list) -> list:
    """Anhänge, die nur in den gewählten Seiten vorkommen (sonst in keiner Seite und keiner anderen Datei)."""
    index = load_link_index(db)
    mine, others, skip = set(), set(), set()
    for nid, rel, *_ in rows:
        refs = _asset_refs(root, v, rel, nid, index)
        if nid in chosen:
            mine.update(refs)
            skip.add(rel)
        else:
            others.update(refs)
    left = mine - others
    if left:
        left -= _named_elsewhere(root, skip, left)
    return sorted(left)


def _open_comments(root: Path, v, rel: str) -> int:
    try:
        f, _ = comments.load(root, v.comment_dir, rel)
    except (comments.CommentError, OSError, ValueError):
        return 0
    return sum(1 for c in f.comments if c.status == "offen")


def candidates(home, vid: str, ids) -> dict:
    """Spalten der Löschliste: Titel, Ordner, Größe, Änderungszeit, Zahl der Seiten, die hierher verweisen,
    Fingerabdruck; dazu die Anhänge, die nur in diesen Seiten vorkommen."""
    v = config.get_vault(home, vid)
    root, db = Path(v.path), _db(home, vid)
    rows = _all_notes(db)
    by_id = {r[0]: r for r in rows}
    chosen = [i for i in dict.fromkeys(ids) if isinstance(i, str) and i in by_id]
    chosen_set = set(chosen)
    notes, dangling = [], 0
    for nid in chosen:
        _, rel, title, size, mtime = by_id[nid]
        refs = [b["id"] for b in backlinks(db, nid)]
        outside = [r for r in refs if r not in chosen_set]
        dangling += len(outside)
        notes.append({"id": nid, "path": rel, "title": title, "folder": os.path.dirname(rel), "size": size or 0,
                      "mtime": mtime or 0, "incoming": len(refs), "incoming_outside": len(outside),
                      "fp": _fp(root, rel), "protected": is_protected(rel), "comments_open": _open_comments(root, v, rel)})
    attachments = []
    for a in (_exclusive_assets(root, v, db, chosen_set, rows) if chosen else []):
        fp = _fp(root, a)
        if fp:
            try:
                size = (root / a).stat().st_size
            except OSError:
                size = 0
            attachments.append({"path": a, "size": size, "fp": fp})
    return {"notes": notes, "attachments": attachments, "dangling": dangling,
            "comments_open": sum(n["comments_open"] for n in notes if not n["protected"]),
            "total_size": sum(n["size"] for n in notes), "missing": [i for i in ids if i not in by_id]}


# --- Löschen ----------------------------------------------------------------------------------
def is_protected(rel: str) -> bool:
    """Anweisungen, Überblicksdateien und Grundseiten eines Brains (ohne Groß/Klein)."""
    parts = unicodedata.normalize("NFC", rel).casefold().split("/")
    return parts[-1] in PROTECTED or (parts[-2:-1] == ["wiki"] and parts[-1][:-3] in vorlagen.CORE_PAGES)


def remove(home, vid: str, ids, with_attachments: bool, expected: dict, runner, clock, now) -> dict:
    """Legt die bestätigten Seiten (und auf Wunsch ihre Anhänge) in den Papierkorb. Ergebnis je Datei:
    deleted, changed, missing, unmarked, error. clock: Uhr für die Sicherung, now: Sekunden fürs Zurücknehmen."""
    if runner is None:
        raise TrashError("In den Papierkorb geht es nur in der Mac-App.")
    v = config.get_vault(home, vid)
    root, db = Path(v.path), _db(home, vid)
    marks = set(state.load(home)["trash_marks"].get(vid, []))
    expected = expected if isinstance(expected, dict) else {}
    results, todo, keep_ids = [], [], []
    for nid in dict.fromkeys(ids):
        meta = note_meta(db, nid)
        rel = meta["path"] if meta else nid
        if nid not in marks:
            results.append({"id": nid, "path": rel, "kind": "note", "status": "unmarked",
                            "message": "Nicht zum Löschen vorgemerkt."})
            continue
        if meta is None or not _fp(root, rel):
            results.append({"id": nid, "path": rel, "kind": "note", "status": "missing", "message": "Gibt es nicht mehr."})
            continue
        if is_protected(rel):
            results.append({"id": nid, "path": rel, "kind": "note", "status": "protected",
                            "message": "Gehört zum Grundgerüst des Brains und wird nicht gelöscht."})
            continue
        if expected.get(rel) != _fp(root, rel):
            results.append({"id": nid, "path": rel, "kind": "note", "status": "changed",
                            "message": "Inzwischen geändert, übersprungen."})
            continue
        todo.append({"id": nid, "path": rel, "kind": "note", "fp": expected[rel]})
        keep_ids.append(nid)
    if todo and with_attachments:
        for a in _exclusive_assets(root, v, db, set(keep_ids), _all_notes(db)):
            if a not in expected:
                continue  # nicht in der bestätigten Vorschau
            if expected[a] != _fp(root, a):
                results.append({"id": "", "path": a, "kind": "attachment", "status": "changed",
                                "message": "Inzwischen geändert, übersprungen."})
                continue
            todo.append({"id": "", "path": a, "kind": "attachment", "fp": expected[a]})
    if not todo:
        return {"results": results, "deleted": 0, "backup": "", "undo": "", "undo_seconds": UNDO_SECONDS}
    info = backup.create_files(home, vid, root, [t["path"] for t in todo], REASON, clock)  # Fehler: nichts entfernt
    saved = {f["path"] for f in info["files"]}
    protected = (v.comment_dir, v.catalog_path or "")
    done, done_notes = [], {}
    for t in todo:
        item = {"id": t["id"], "path": t["path"], "kind": t["kind"]}
        if t["path"] not in saved:
            results.append({**item, "status": "error", "message": "Keine Sicherung, nicht gelöscht."})
            continue
        try:
            vaultwrite.move_to_trash(root, t["path"], t["fp"], runner, protected=protected)
        except vaultwrite.WriteConflict:
            results.append({**item, "status": "changed", "message": "Inzwischen geändert, übersprungen."})
            continue
        except FileNotFoundError:
            results.append({**item, "status": "missing", "message": "Gibt es nicht mehr."})
            continue
        except (OSError, ValueError) as e:
            results.append({**item, "status": "error", "message": laufwerk.sentence(e)[:300]})
            continue
        results.append({**item, "status": "deleted", "message": ""})
        done.append(t["path"])
        if t["id"]:
            done_notes[t["id"]] = t["path"]
    warning = ""
    if done_notes:
        try:  # die Dateien liegen schon im Papierkorb: ein Fehler hier darf Ergebnis und Zurücknehmen nicht verschlucken
            state.unmark_trash(home, vid, list(done_notes))
        except (OSError, ValueError) as e:
            warning = f"Gelöscht, aber die Vormerkung ließ sich nicht aufheben: {laufwerk.sentence(e)}"[:300]
    dismissed = {}
    for rel in done_notes.values():
        try:
            kids = comments.dismiss_open(root, v.comment_dir, rel, clock())
        except (comments.CommentError, vaultwrite.WriteConflict, OSError, ValueError) as e:
            warning = warning or f"Gelöscht, aber Korrekturen zu {rel} ließen sich nicht verwerfen: {laufwerk.sentence(e)}"[:300]
            continue
        if kids:
            dismissed[rel] = kids
    token = ""
    if done:
        token = secrets.token_urlsafe(16)
        with _UNDO_LOCK:
            for k in [k for k, e in _UNDO.items() if not 0 <= now() - e["at"] <= UNDO_SECONDS]:
                _UNDO.pop(k, None)
            _UNDO[token] = {"vault": vid, "backup": info["id"], "files": done, "notes": done_notes, "at": now(),
                            "comments": dismissed}
    return {"results": results, "deleted": len(done), "backup": info["id"], "undo": token,
            "undo_seconds": UNDO_SECONDS, "warning": warning,
            "comments_dismissed": sum(len(k) for k in dismissed.values())}


def undo(home, vid: str, token: str, now) -> dict:
    """Nimmt ein Löschen zurück (höchstens 5 Minuten danach). Legt die Dateien aus der Sicherung nur wieder an,
    wenn der Pfad frei ist; vorhandene Dateien werden nie überschrieben."""
    with _UNDO_LOCK:
        entry = _UNDO.get(token) if isinstance(token, str) else None
        if entry is None or entry["vault"] != vid:
            raise TrashError("Zurücknehmen geht nicht mehr. Die Dateien liegen im Papierkorb und unter Sicherungen.")
        if not 0 <= now() - entry["at"] <= UNDO_SECONDS:
            _UNDO.pop(token, None)
            raise TrashError("Die 5 Minuten sind vorbei. Die Dateien liegen im Papierkorb und unter Sicherungen.")
        _UNDO.pop(token, None)
    v = config.get_vault(home, vid)
    root = Path(v.path)
    backup.info(home, vid, entry["backup"])  # fehlt die Sicherung, geht gar nichts
    results = []
    for rel in entry["files"]:
        try:
            vaultwrite.create_file(root, rel, backup.read_file(home, vid, entry["backup"], rel), known=True)
        except FileExistsError:
            results.append({"path": rel, "status": "taken", "message": "Der Platz ist schon belegt, nicht angelegt."})
            continue
        except (OSError, ValueError, KeyError) as e:
            results.append({"path": rel, "status": "error", "message": laufwerk.sentence(e)[:300]})
            continue
        results.append({"path": rel, "status": "restored", "message": ""})
    restored = {r["path"] for r in results if r["status"] == "restored"}
    back_ids = [nid for nid, rel in entry["notes"].items() if rel in restored]  # nur Seiten, die selbst zurückkamen
    reopened = 0
    for rel, kids in (entry.get("comments") or {}).items():
        if rel in restored:
            try:
                reopened += len(comments.reopen(root, v.comment_dir, rel, kids))
            except (comments.CommentError, vaultwrite.WriteConflict, OSError, ValueError):
                pass
    if back_ids:
        marks = state.load(home)["trash_marks"].get(vid, [])
        state.save(home, {"trash_marks": {vid: marks + [i for i in back_ids if i not in marks]}})
    return {"results": results, "restored": len(restored), "backup": entry["backup"], "comments_reopened": reopened}
