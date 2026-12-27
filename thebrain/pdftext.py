"""PDF-Text: Zwischenspeicher für den Text von PDFs mit Textebene.

Das Auslesen macht die Mac-Hülle (PDFKit) im Modus „--pdf-text <Datei>“, auf der NAS hilfsprogramm.py. Der Kern ruft sie auf
(Pfad über THEBRAIN_PDF_HELPER). Ohne Helfer (Tests) passiert nichts, die Suche hat dann keine PDF-Treffer.

Der Text liegt in den App-Daten (pdftext/<Kennung>.sqlite), nie im eingebundenen Ordner. Neu gelesen werden nur neue oder
geänderte PDFs (Pfad, Größe, Änderungszeit). Fehler (kaputt, verschlüsselt, zu groß) werden gemerkt, damit
nicht jeder Lauf es neu versucht. Ein Laufwerk, das gerade nicht antwortet, zählt nicht als Fehler der Datei.

Stufe 6 (V26–V28, K1): Texterkennung mit Apple Vision über dieselbe Hülle. Erst werden alle PDFs normal gelesen,
danach (eine Datei nach der anderen) nur PDFs mit leeren Seiten per „--ocr“ und Bilder ab 30 KB per
„--image-text“. Die Version der Texterkennung steht je Datei im Zwischenspeicher; steigt sie, werden bisher leere
Scans einmal neu gelesen. Fehler werden gemerkt und nicht wiederholt, bis sich die Datei ändert.
"""
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path

from . import ort, woerter
from .laufwerk import DriveGone, Reading

MAX_BYTES = 50 * 1024 * 1024
MAX_PAGES = 500
TIMEOUT = 30
PAGE_CHARS = 200_000
OCR_VERSION = 1
OCR_TIMEOUT = 120
OCR_TIMEOUT_NAS = 600            # ein Scan mit 50 Seiten braucht dort länger als auf dem Mac
OCR_MAX_PAGES = 50
EMPTY_CHARS = 20                 # Seite mit weniger Zeichen gilt als leer (Scan)
IMAGE_EXT = (".png", ".jpg", ".jpeg")
IMAGE_MIN_BYTES = 30 * 1024      # kleiner: meist Symbole, wird übersprungen
IMAGE_MAX_BYTES = 30 * 1024 * 1024
SF_DATALESS = 0x40000000  # macOS: Datei liegt nur in iCloud, ist nicht geladen
CLOSE = 0.002                    # Sekunden: Über das Netzlaufwerk kommt eine Änderungszeit gerundet an, auf der NAS genau
_VAULT_ID = re.compile(r"^[a-z0-9-]{1,200}$")


class PdfError(Exception):
    pass


def _same(known, st) -> bool:
    """Ist die Datei noch die, deren Text hier steht? known: (Größe, Änderungszeit, …) oder None."""
    return bool(known) and known[0] == st.st_size and known[1] is not None and abs(known[1] - st.st_mtime) < CLOSE


def db_path(home, vault_id: str) -> Path:
    if not isinstance(vault_id, str) or not _VAULT_ID.match(vault_id):
        raise ValueError("Ungültige Kennung des Ordners.")
    return Path(home) / "pdftext" / f"{vault_id}.sqlite"


def helper_args(path: str, mode: str = "pdf") -> list:
    p = str(Path(path).absolute())
    if mode == "ocr":
        return ["--pdf-text", p, "--ocr", "--ocr-max", str(OCR_MAX_PAGES)]
    if mode == "image":
        return ["--image-text", p]
    return ["--pdf-text", p]


def run_helper(cmd: list, path: str, mode: str = "pdf"):
    """Ruft das Hilfsprogramm auf. pdf → Liste der Seitentexte; ocr → {"pages", "ocr"}; image → Text.
    Fehler → PdfError."""
    try:
        r = subprocess.run([*cmd, *helper_args(path, mode)], capture_output=True,
                           timeout=TIMEOUT if mode == "pdf" else ort.wording(OCR_TIMEOUT, OCR_TIMEOUT_NAS), stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise PdfError("Zeitlimit beim Auslesen") from None
    except OSError as e:
        raise PdfError(f"Hilfsprogramm nicht startbar: {e.strerror or e}") from None
    try:
        data = json.loads(r.stdout.decode("utf-8", errors="replace") or "null")
    except ValueError:
        raise PdfError("Antwort des Hilfsprogramms unlesbar") from None
    if not isinstance(data, dict):
        raise PdfError("Antwort des Hilfsprogramms unlesbar")
    if r.returncode != 0 or "error" in data:
        raise PdfError(str(data.get("error") or "Auslesen fehlgeschlagen")[:200])
    if mode == "image":
        if not isinstance(data.get("text"), str):
            raise PdfError("Antwort des Hilfsprogramms unlesbar")
        return data["text"]
    pages = data.get("pages")
    if not isinstance(pages, list) or not all(isinstance(p, str) for p in pages):
        raise PdfError("Antwort des Hilfsprogramms unlesbar")
    if mode == "ocr":
        ocr = [n for n in data.get("ocr") or [] if isinstance(n, int) and not isinstance(n, bool)]
        return {"pages": pages, "ocr": ocr}
    return pages


def default_runner(env=None):
    """Runner über die Hülle, wenn THEBRAIN_PDF_HELPER auf ein ausführbares Programm zeigt; sonst None."""
    env = os.environ if env is None else env
    helper = env.get("THEBRAIN_PDF_HELPER", "")
    if not helper or not os.path.isabs(helper) or not os.access(helper, os.X_OK):
        return None
    return lambda path, mode="pdf": run_helper([helper], path, mode)


def _open(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE IF NOT EXISTS pdfs(path TEXT PRIMARY KEY, size INTEGER, mtime REAL, "
                "pages INTEGER, error TEXT)")
    cols = {r[1] for r in con.execute("PRAGMA table_info(pdfs)")}
    for col, decl in (("kind", "TEXT DEFAULT 'pdf'"), ("ocr", "INTEGER DEFAULT 0"), ("empty", "INTEGER"),
                      ("ocr_error", "TEXT")):
        if col not in cols:  # Zwischenspeicher aus Stufe 5 weiterverwenden
            con.execute(f"ALTER TABLE pdfs ADD COLUMN {col} {decl}")
    con.execute("CREATE TABLE IF NOT EXISTS ocr_pages(path TEXT, page INTEGER)")
    con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS pdf_fts USING fts5(path UNINDEXED, page UNINDEXED, body, "
                "tokenize=\"unicode61 remove_diacritics 2\")")
    return con


def _stat(p: Path):
    try:
        st = os.lstat(p)
    except OSError:
        return None
    if p.is_symlink() or not p.is_file():
        return None
    return st


def _put_text(con, rel: str, pages: list, ocr_pages=()) -> None:
    con.execute("DELETE FROM pdf_fts WHERE path = ?", (rel,))
    con.execute("DELETE FROM ocr_pages WHERE path = ?", (rel,))
    con.executemany("INSERT INTO pdf_fts(path, page, body) VALUES (?,?,?)",
                    [(rel, i + 1, text[:PAGE_CHARS]) for i, text in enumerate(pages) if text.strip()])
    con.executemany("INSERT INTO ocr_pages VALUES (?,?)", [(rel, n) for n in sorted(set(ocr_pages))])


def _read_through(p: Path) -> bool:
    with open(p, "rb") as f:
        while f.read(1024 * 1024):
            pass
    return True


def _run(runner, reading: Reading, p: Path, *mode):
    """(Ergebnis, Fehler). Ob ein Fehler an der Datei liegt oder am Laufwerk, sagt das Hilfsprogramm nicht. Deshalb liest
    die App die Datei dann selbst einmal ganz und versucht es noch einmal. Ist das Laufwerk weg, kommt DriveGone."""
    for last in (False, True):
        try:
            return runner(str(p), *mode), None
        except DriveGone:
            raise
        except (PdfError, OSError, ValueError) as e:
            if last or not reading.attempt(p, lambda: _read_through(p)):
                return None, str(e)[:200] or "Fehler"


def _empty_pages(pages: list) -> int:
    return sum(1 for t in pages if len(t.strip()) < EMPTY_CHARS)


def update(home, vault_id: str, root, pdf_paths: list, runner, *, max_bytes: int = MAX_BYTES,
           max_pages: int = MAX_PAGES, ocr: bool = False, image_paths=()) -> dict:
    """Bringt den Zwischenspeicher auf den Stand der PDFs (und mit ocr der Bilder) im Ordner.
    Pfade ab dem eingebundenen Ordner. runner(path) liest normal, runner(path, "ocr") und runner(path, "image") erkennen."""
    out = {"read": 0, "errors": 0, "skipped": 0, "removed": 0, "ocr": 0, "images": 0}
    if runner is None:
        return out
    root, reading = Path(root), Reading(root)
    images = sorted(p for p in image_paths if p.lower().endswith(IMAGE_EXT)) if ocr else []
    con = _open(db_path(home, vault_id))
    try:
        known = {r[0]: (r[1], r[2]) for r in con.execute("SELECT path, size, mtime FROM pdfs")}
        wanted = set(pdf_paths) | set(images)
        for gone in sorted(set(known) - wanted):
            con.execute("DELETE FROM pdfs WHERE path = ?", (gone,))
            con.execute("DELETE FROM pdf_fts WHERE path = ?", (gone,))
            con.execute("DELETE FROM ocr_pages WHERE path = ?", (gone,))
            out["removed"] += 1
        con.commit()
        # 1. Normal auslesen (schnell, Textebene)
        for rel in sorted(set(pdf_paths)):
            p = root / rel
            st = _stat(p)
            if st is None:
                continue
            if getattr(st, "st_flags", 0) & SF_DATALESS:
                out["skipped"] += 1  # nicht geladen: später noch einmal
                continue
            if _same(known.get(rel), st):
                continue
            pages, error = [], None
            if st.st_size > max_bytes:
                error = "zu groß"
                out["skipped"] += 1
            else:
                found, error = _run(runner, reading, p)
                pages = (found or [])[:max_pages]
                out["errors" if error else "read"] += 1
            con.execute("INSERT OR REPLACE INTO pdfs(path, size, mtime, pages, error, kind, ocr, empty, ocr_error) "
                        "VALUES (?,?,?,?,?,'pdf',0,?,NULL)",
                        (rel, st.st_size, st.st_mtime, len(pages), error, _empty_pages(pages)))
            _put_text(con, rel, pages)
            con.commit()
        if not ocr:
            return out
        # 2. Texterkennung für PDFs mit leeren Seiten (V26–V28)
        rows = con.execute("SELECT path, pages, empty FROM pdfs WHERE kind = 'pdf' AND error IS NULL "
                           "AND COALESCE(ocr, 0) < ? ORDER BY path", (OCR_VERSION,)).fetchall()
        for rel, npages, empty in rows:
            if empty is None:  # Eintrag aus Stufe 5: leere Seiten aus dem Volltext ableiten
                have = con.execute("SELECT COUNT(*) FROM pdf_fts WHERE path = ?", (rel,)).fetchone()[0]
                empty = max(0, (npages or 0) - have) or (1 if not npages else 0)
            if not empty:
                con.execute("UPDATE pdfs SET ocr = ?, empty = 0 WHERE path = ?", (OCR_VERSION, rel))
                con.commit()
                continue
            p = root / rel
            if _stat(p) is None:
                continue
            found, error = _run(runner, reading, p, "ocr")
            if error:
                con.execute("UPDATE pdfs SET ocr = ?, ocr_error = ? WHERE path = ?", (OCR_VERSION, error, rel))
                out["errors"] += 1
            else:
                pages = found["pages"][:max_pages]
                _put_text(con, rel, pages, [n for n in found["ocr"] if 1 <= n <= len(pages)])
                con.execute("UPDATE pdfs SET ocr = ?, pages = ?, empty = ?, ocr_error = NULL WHERE path = ?",
                            (OCR_VERSION, len(pages), _empty_pages(pages), rel))
                out["ocr"] += 1
            con.commit()
        # 3. Text in Bildern (K1)
        state = {r[0]: (r[1], r[2], r[3]) for r in con.execute("SELECT path, size, mtime, ocr FROM pdfs "
                                                               "WHERE kind = 'image'")}
        for rel in images:
            p = root / rel
            st = _stat(p)
            if st is None or getattr(st, "st_flags", 0) & SF_DATALESS:
                continue
            if st.st_size < IMAGE_MIN_BYTES or st.st_size > IMAGE_MAX_BYTES:
                if rel in state:
                    con.execute("DELETE FROM pdfs WHERE path = ?", (rel,))
                    con.execute("DELETE FROM pdf_fts WHERE path = ?", (rel,))
                out["skipped"] += 1
                continue
            if _same(state.get(rel), st) and state[rel][2] == OCR_VERSION:
                continue
            found, error = _run(runner, reading, p, "image")
            text = (found or "")[:PAGE_CHARS]
            out["errors" if error else "images"] += 1
            con.execute("INSERT OR REPLACE INTO pdfs(path, size, mtime, pages, error, kind, ocr, empty, ocr_error) "
                        "VALUES (?,?,?,1,?,'image',?,0,NULL)", (rel, st.st_size, st.st_mtime, error, OCR_VERSION))
            con.execute("DELETE FROM pdf_fts WHERE path = ?", (rel,))
            if text.strip():
                con.execute("INSERT INTO pdf_fts(path, page, body) VALUES (?,?,?)", (rel, 0, text))
            con.commit()
    finally:
        con.close()
    return out


def search(home, vault_id: str, query: str, limit: int = 8) -> list:
    """PDF-Seiten zur Suche: [{path, page, text}], beste zuerst, stage und marks wie in store.search. Ohne Zwischenspeicher leer."""
    p = db_path(home, vault_id)
    if not p.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error:
        return []
    try:
        rows = woerter.rows(
            con, p, "pdf_fts", query,
            "SELECT path, page, body FROM pdf_fts WHERE pdf_fts MATCH ? ORDER BY bm25(pdf_fts), path, page LIMIT ?", (), limit)
        try:
            marked = {(r[0], r[1]) for r in con.execute("SELECT path, page FROM ocr_pages")}
        except sqlite3.Error:
            marked = set()  # Zwischenspeicher aus Stufe 5
    except (OSError, sqlite3.Error):
        return []
    finally:
        con.close()
    return [{"path": r[0], "page": int(r[1]), "text": r[2], "kind": "image" if int(r[1]) == 0 else "pdf",
             "ocr": int(r[1]) == 0 or (r[0], int(r[1])) in marked, "stage": stage, "marks": marks} for stage, marks, r in rows]


def _known(home, vault_id: str, sql: str, values=()) -> list:
    """Zeilen aus dem Zwischenspeicher, nur lesend. Fehlt er oder ist er gerade nicht lesbar, sind es keine."""
    p = db_path(home, vault_id)
    if not p.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        try:
            return con.execute(sql, values).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []


def pages_of(home, vault_id: str, rel: str, st) -> "list | None":
    """Schon gelesener Text einer Datei: [(Seite, Text)], bei Bildern ist die Seite 0. st: os.stat der Datei. None, wenn der
    Zwischenspeicher sie nicht oder nur in einer älteren Fassung kennt."""
    known = _known(home, vault_id, "SELECT size, mtime FROM pdfs WHERE path = ? AND error IS NULL", (rel,))
    if not known or not _same(known[0], st):
        return None
    return [(int(page), text) for page, text in
            _known(home, vault_id, "SELECT page, body FROM pdf_fts WHERE path = ? ORDER BY CAST(page AS INTEGER)", (rel,))]


def all_pages(home, vault_id: str, folder: str) -> list:
    """[(Pfad, Seite, Text)] aller gelesenen PDFs und Bilder in diesem Ordner."""
    start = f"{folder}/" if folder else ""
    return [(path, int(page), text) for path, page, text in
            _known(home, vault_id, "SELECT path, page, body FROM pdf_fts ORDER BY path, CAST(page AS INTEGER)") if path.startswith(start)]


def status(home, vault_id: str) -> dict:
    """Wie viele PDFs gelesen, mit Fehler übergangen; für die Einstellungen."""
    p = db_path(home, vault_id)
    if not p.is_file():
        return {"pdfs": 0, "errors": 0}
    con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    try:
        n, e = con.execute("SELECT COUNT(*), COUNT(error) FROM pdfs").fetchone()
    except sqlite3.Error:
        n, e = 0, 0
    finally:
        con.close()
    return {"pdfs": n, "errors": e}


def remove(home, vault_id: str) -> None:
    try:
        db_path(home, vault_id).unlink(missing_ok=True)
    except (OSError, ValueError):
        pass
