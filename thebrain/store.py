"""Suchdatenbank (SQLite FTS5). Wird bei jedem Lauf komplett neu gebaut."""
import json
import os
import re
import sqlite3
from pathlib import Path

from .graph import LinkIndex

SCHEMA = 5  # 1.0: Schlagwörter als Liste (JSON), damit Leerzeichen darin erhalten bleiben
MARK_START, MARK_END = "\x02", "\x03"


def build_store(db_path: Path, notes: list, clusters: dict, edges=(), assets=()) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    try:
        con.execute(
            "CREATE TABLE notes(id TEXT PRIMARY KEY, path TEXT, title TEXT, cluster TEXT, tags TEXT, "
            "size INTEGER, words INTEGER, mtime REAL, review TEXT, chars INTEGER)"
        )
        con.execute("CREATE TABLE tasks(note_id TEXT, line INTEGER, text TEXT, done INTEGER DEFAULT 0)")
        con.execute("CREATE TABLE props(note_id TEXT, key TEXT, value TEXT)")
        con.execute("CREATE INDEX props_key ON props(key)")
        con.execute("CREATE TABLE sections(note_id TEXT, level INTEGER, heading TEXT, line INTEGER, end_line INTEGER, "
                    "text TEXT)")
        con.execute(
            "CREATE VIRTUAL TABLE notes_fts USING fts5(id UNINDEXED, title, tags, body, "
            "tokenize=\"unicode61 remove_diacritics 2\")"
        )
        con.execute("CREATE TABLE edges(source TEXT, target TEXT)")
        con.execute("CREATE INDEX edges_target ON edges(target)")
        con.execute("CREATE TABLE assets(path TEXT PRIMARY KEY)")
        con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        for n in sorted(notes, key=lambda x: x.id):
            tags = " ".join(n.tags)
            con.execute(
                "INSERT INTO notes VALUES (?,?,?,?,?,?,?,?,?,?)",
                (n.id, n.path, n.title, clusters.get(n.id, ""), json.dumps(n.tags, ensure_ascii=False), n.size,
                 n.words, n.mtime, n.review, n.chars),
            )
            con.executemany("INSERT INTO tasks VALUES (?,?,?,?)", [(n.id, line, text, 0) for line, text in n.tasks]
                            + [(n.id, line, text, 1) for line, text in n.done_tasks])
            con.executemany("INSERT INTO props VALUES (?,?,?)", [(n.id, k, v) for k, v in sorted(n.props.items())])
            con.executemany("INSERT INTO sections VALUES (?,?,?,?,?,?)", [(n.id, *sec) for sec in n.sections])
            con.execute(
                "INSERT INTO notes_fts(id, title, tags, body) VALUES (?,?,?,?)",
                (n.id, n.title, tags, n.body),
            )
        con.executemany("INSERT INTO edges VALUES (?,?)", sorted(set(map(tuple, edges))))
        con.executemany("INSERT OR IGNORE INTO assets VALUES (?)", [(a,) for a in sorted(set(assets))])
        con.execute("INSERT INTO meta VALUES ('schema', ?)", (str(SCHEMA),))
        con.commit()
    except BaseException:
        con.close()
        if tmp.exists():
            tmp.unlink()
        raise
    con.close()
    os.replace(tmp, db_path)


def _connect(db_path: Path):
    """Öffnet die Datenbank nur lesend, wenn sie da ist und das aktuelle Schema hat; sonst None."""
    p = Path(db_path)
    if not p.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        row = con.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if row and int(row[0]) >= SCHEMA:
            return con
    except (sqlite3.Error, ValueError):
        pass
    con.close()
    return None


def schema_version(db_path: Path) -> int:
    con = _connect(db_path)
    if con is None:
        return 0
    con.close()
    return SCHEMA


def load_link_index(db_path: Path) -> LinkIndex:
    con = _connect(db_path)
    if con is None:
        return LinkIndex()
    try:
        ids = [r[0] for r in con.execute("SELECT id FROM notes")]
        assets = [r[0] for r in con.execute("SELECT path FROM assets")]
    finally:
        con.close()
    return LinkIndex(ids, assets)


def backlinks(db_path: Path, note_id: str) -> list:
    con = _connect(db_path)
    if con is None:
        return []
    try:
        rows = con.execute(
            "SELECT n.id, n.title FROM edges e JOIN notes n ON n.id = e.source WHERE e.target = ?", (note_id,)
        ).fetchall()
    finally:
        con.close()
    rows.sort(key=lambda r: (r[1].casefold(), r[0]))
    return [{"id": r[0], "title": r[1]} for r in rows]


def outlinks(db_path: Path, note_id: str) -> list:
    con = _connect(db_path)
    if con is None:
        return []
    try:
        rows = con.execute(
            "SELECT n.id, n.title FROM edges e JOIN notes n ON n.id = e.target WHERE e.source = ?", (note_id,)
        ).fetchall()
    finally:
        con.close()
    rows.sort(key=lambda r: (r[1].casefold(), r[0]))
    return [{"id": r[0], "title": r[1]} for r in rows]


def note_paths(db_path: Path) -> list:
    """Dateipfade aller Notizen (relativ zum Tresor)."""
    con = _connect(db_path)
    if con is None:
        return []
    try:
        return [r[0] for r in con.execute("SELECT path FROM notes ORDER BY path")]
    finally:
        con.close()


def asset_paths(db_path: Path, limit: int) -> list:
    """Pfade der Anhänge (relativ zum Tresor), sortiert, höchstens limit."""
    con = _connect(db_path)
    if con is None:
        return []
    try:
        return [r[0] for r in con.execute("SELECT path FROM assets ORDER BY path LIMIT ?", (limit,))]
    finally:
        con.close()


def asset_count(db_path: Path) -> int:
    con = _connect(db_path)
    if con is None:
        return 0
    try:
        return con.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
    finally:
        con.close()


def note_meta(db_path: Path, note_id: str):
    con = _connect(db_path)
    if con is None:
        return None
    try:
        r = con.execute("SELECT id, path, title, cluster, tags FROM notes WHERE id = ?", (note_id,)).fetchone()
    finally:
        con.close()
    if r is None:
        return None
    return {"id": r[0], "path": r[1], "title": r[2], "cluster": r[3], "tags": json.loads(r[4] or "[]")}


def list_notes(db_path: Path) -> list:
    con = _connect(db_path)
    if con is None:
        return []
    try:
        rows = con.execute("SELECT id, title FROM notes ORDER BY id").fetchall()
    finally:
        con.close()
    return [{"id": r[0], "title": r[1]} for r in rows]


def asset_exists(db_path: Path, rel_path: str) -> bool:
    con = _connect(db_path)
    if con is None:
        return False
    try:
        return con.execute("SELECT 1 FROM assets WHERE path = ?", (rel_path,)).fetchone() is not None
    finally:
        con.close()


def _fts_query(query: str) -> str:
    words = re.findall(r"\w+", query)
    return " ".join(f'"{w}"*' for w in words)


def search(db_path: Path, query: str, limit: int = 20) -> list:
    q = _fts_query(query)
    if not q or not Path(db_path).exists():
        return []
    con = sqlite3.connect(db_path)
    try:
        rows = con.execute(
            "SELECT id, title, snippet(notes_fts, 3, ?, ?, '…', 12) FROM notes_fts "
            "WHERE notes_fts MATCH ? ORDER BY bm25(notes_fts, 0, 5.0, 3.0, 1.0), id LIMIT ?",
            (MARK_START, MARK_END, q, limit),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()
    return [{"id": r[0], "title": r[1], "snippet": r[2]} for r in rows]


def open_tasks(db_path: Path, done: bool = False) -> list:
    """Alle offenen (oder mit done=True alle erledigten) Aufgaben: [(Notiz-Kennung, Titel, Zeile, Text)]."""
    con = _connect(db_path)
    if con is None:
        return []
    try:
        return con.execute("SELECT t.note_id, n.title, t.line, t.text FROM tasks t JOIN notes n ON n.id = t.note_id "
                           "WHERE t.done = ? ORDER BY t.note_id, t.line", (1 if done else 0,)).fetchall()
    finally:
        con.close()


def connect(db_path: Path):
    """Nur lesende Verbindung (aktuelles Schema) oder None. Für Auswertungen in care.py und check.py."""
    return _connect(db_path)


def recent_notes(db_path: Path, since: float, limit: int = 500) -> list:
    """Notizen mit Änderungszeit ab since, neueste zuerst: [(id, title, mtime)]."""
    con = _connect(db_path)
    if con is None:
        return []
    try:
        return con.execute("SELECT id, title, mtime FROM notes WHERE mtime >= ? ORDER BY mtime DESC, id LIMIT ?",
                           (since, limit)).fetchall()
    finally:
        con.close()
