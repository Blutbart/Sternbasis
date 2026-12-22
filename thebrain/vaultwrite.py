"""Sichere Schreibschicht: die einzige Stelle, die Dateien in einen Tresor schreibt.

Regeln:
- nur Pfade innerhalb des Tresors, ohne „..“, ohne Symlinks auf dem Weg
- neue Dateien werden exklusiv angelegt (eine vorhandene Datei wird nie überschrieben)
- Ersetzen nur mit Fingerabdruck: die Datei muss seit dem Lesen unverändert sein
- gelöscht wird nur, was in der Löschliste bestätigt ist, und nur in den Papierkorb von macOS (über die Hülle),
  vorher legt die App eine Sicherung an (Stufe 8a). Endgültig gelöscht wird nie etwas.
"""
import hashlib
import os
import re
import tempfile
import unicodedata
from pathlib import Path

ALLOWED_DOT_PARTS = (".claude",)
MAX_PART_BYTES = 255
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f\x7f]')


class WriteConflict(Exception):
    """Die Datei wurde seit dem Lesen verändert (oder es gibt sie nicht mehr)."""


def check_rel(rel: str) -> str:
    """Prüft einen Pfad relativ zum Tresor und liefert ihn in NFC. Wirft ValueError."""
    if not isinstance(rel, str):
        raise ValueError("Ungültiger Pfad.")
    rel = unicodedata.normalize("NFC", rel.strip())
    if not rel or rel.startswith("/") or "\\" in rel or _CONTROL.search(rel):
        raise ValueError(f"Ungültiger Pfad „{rel}“.")
    for part in rel.split("/"):
        if part in ("", ".", ".."):
            raise ValueError(f"Ungültiger Pfad „{rel}“.")
        if part.startswith(".") and part not in ALLOWED_DOT_PARTS:
            raise ValueError(f"Ungültiger Pfad „{rel}“: versteckte Ordner sind nicht erlaubt.")
        if part != part.strip() or len(part.encode("utf-8")) > MAX_PART_BYTES:
            raise ValueError(f"Ungültiger Pfad „{rel}“.")
    return rel


def check_folder(rel: str) -> str:
    """Wie check_rel, für Ordner-Einstellungen (Posteingang usw.); Schrägstriche am Ende sind erlaubt."""
    if not isinstance(rel, str):
        raise ValueError("Ungültiger Ordner.")
    return check_rel(rel.strip().rstrip("/"))


def safe_stem(text: str, limit: int = 80, fallback: str = "Ohne Titel") -> str:
    """Macht aus beliebigem Text einen Dateinamen ohne Endung, der auch als Wikilink taugt."""
    s = unicodedata.normalize("NFC", str(text or ""))
    s = _UNSAFE_NAME.sub(" ", s)
    s = " ".join(s.split()).strip(" .")
    if len(s) > limit:
        cut = s[:limit]
        if " " in cut[limit // 2:]:
            cut = cut[:cut.rindex(" ")]
        s = cut.strip(" .")
    return s or fallback


def _walk(root: Path, rel: str, create: bool) -> Path:
    """Geht Teil für Teil vom Tresor zum Ziel. Kein Teil darf ein Symlink sein. Legt Ordner an, wenn create."""
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"Tresor-Ordner nicht gefunden: {root}")
    parts = rel.split("/")
    cur = root
    for k, part in enumerate(parts):
        cur = cur / part
        last = k == len(parts) - 1
        if cur.is_symlink():
            raise ValueError(f"Ungültiger Pfad „{rel}“: Verknüpfungen werden nicht beschrieben.")
        if not last:
            if cur.exists():
                if not cur.is_dir():
                    raise ValueError(f"Ungültiger Pfad „{rel}“: „{part}“ ist kein Ordner.")
            elif create:
                cur.mkdir()
            else:
                return root / rel
    real_root = os.path.realpath(root)
    real = os.path.realpath(cur)
    if not (real == real_root or real.startswith(real_root + os.sep)):
        raise ValueError(f"Ungültiger Pfad „{rel}“.")
    return cur


def target(root: Path, rel: str) -> Path:
    """Geprüfter Pfad im Tresor (legt nichts an)."""
    return _walk(root, check_rel(rel), create=False)


def make_dirs(root: Path, rel: str) -> Path:
    """Legt einen Ordner (mit Zwischenordnern) im Tresor an. Vorhandenes bleibt, wie es ist."""
    rel = check_rel(rel)
    p = _walk(root, rel + "/x", create=True).parent
    if p.is_symlink():
        raise ValueError(f"Ungültiger Pfad „{rel}“.")
    if not p.exists():
        p.mkdir()
    elif not p.is_dir():
        raise ValueError(f"„{rel}“ ist kein Ordner.")
    return p


def fingerprint(path: Path) -> str:
    """Größe, Änderungszeit und Inhalt: ändert sich, sobald jemand die Datei anfasst."""
    st = os.stat(path)
    h = hashlib.sha256(Path(path).read_bytes()).hexdigest()[:32]
    return f"{st.st_size}-{st.st_mtime_ns}-{h}"


def _tmp_in(folder: Path, data: bytes) -> str:
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".thebrain-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        os.unlink(tmp)
        raise
    return tmp


def _default_mode() -> int:
    """Rechte einer neuen Datei wie bei jedem anderen Programm: 0666 ohne die umask des Benutzers."""
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def create_file(root: Path, rel: str, data: bytes) -> Path:
    """Legt eine neue Datei an. Gibt es sie schon, kommt FileExistsError und nichts wird verändert."""
    rel = check_rel(rel)
    p = _walk(root, rel, create=True)
    if p.exists() or p.is_symlink():
        raise FileExistsError(f"„{rel}“ gibt es schon.")
    mode = _default_mode()
    tmp = _tmp_in(p.parent, data)
    try:
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass  # manche Netzlaufwerke kennen keine Rechte
        try:
            os.link(tmp, p)  # scheitert, wenn es das Ziel inzwischen gibt: nie überschreiben
        except FileExistsError:
            raise FileExistsError(f"„{rel}“ gibt es schon.") from None
        except OSError:
            # Dateisystem ohne harte Verknüpfungen: exklusiv anlegen und direkt schreiben
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
    finally:
        os.unlink(tmp)
    return p


def replace_file(root: Path, rel: str, data: bytes, expected: str) -> str:
    """Ersetzt eine vorhandene Datei atomar, wenn ihr Fingerabdruck noch `expected` ist. Liefert den neuen."""
    rel = check_rel(rel)
    p = _walk(root, rel, create=False)
    if not p.is_file() or p.is_symlink():
        raise WriteConflict(f"„{rel}“ gibt es nicht mehr.")
    if fingerprint(p) != expected:
        raise WriteConflict("Die Datei wurde inzwischen geändert.")
    tmp = _tmp_in(p.parent, data)
    try:
        os.chmod(tmp, os.stat(p).st_mode & 0o777)
        os.replace(tmp, p)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return fingerprint(p)


def unique_name(root: Path, folder: str, stem: str, ext: str) -> str:
    """Freier Pfad „folder/stem.ext“, sonst „stem 2.ext“, „stem 3.ext“ … (Groß/Klein egal wie bei macOS)."""
    folder = check_folder(folder) if folder else ""
    base = Path(root) / folder if folder else Path(root)
    try:
        taken = {unicodedata.normalize("NFC", n).casefold() for n in os.listdir(base)}
    except OSError:
        taken = set()
    n = 1
    while True:
        name = f"{stem}{ext}" if n == 1 else f"{stem} {n}{ext}"
        if name.casefold() not in taken:
            return f"{folder}/{name}" if folder else name
        n += 1


_HEADER_KEY = re.compile(r"^[A-Za-zÄÖÜäöüß0-9_-]{1,40}$")
_HEADER_VALUE = re.compile(r"^[^\r\n:#]{0,200}$")


def _split_lines(text: str) -> list:
    return text.splitlines(keepends=True)


def set_header_field(root: Path, rel: str, key: str, value, expected: str) -> str:
    """Setzt, ändert oder entfernt (value=None) genau eine Zeile „key: value“ im Kopfbereich einer Notiz.

    Der Rest der Datei bleibt Byte für Byte gleich (Zeilenenden, BOM, Kommentare im Kopf).
    Ohne Kopf wird einer angelegt. Nur mit Fingerabdruck; liefert den neuen (oder alten, wenn nichts zu tun war).
    """
    if not isinstance(key, str) or not _HEADER_KEY.match(key):
        raise ValueError("Ungültiger Feldname.")
    if value is not None and (not isinstance(value, str) or not _HEADER_VALUE.match(value) or not value.strip()):
        raise ValueError("Ungültiger Wert.")
    rel = check_rel(rel)
    p = _walk(root, rel, create=False)
    if not p.is_file() or p.is_symlink():
        raise WriteConflict(f"„{rel}“ gibt es nicht mehr.")
    if fingerprint(p) != expected:
        raise WriteConflict("Die Datei wurde inzwischen geändert.")
    raw = p.read_bytes()
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    try:
        text = raw[len(bom):].decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Die Notiz ist nicht in UTF-8 gespeichert.") from None
    lines = _split_lines(text)
    nl = "\r\n" if (lines and lines[0].endswith("\r\n")) else "\n"
    new_line = f"{key}: {value}" if value is not None else None
    if lines and lines[0].rstrip("\r\n").rstrip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].rstrip("\r\n").rstrip() in ("---", "...")), None)
        if end is None:
            raise ValueError("Der Kopfbereich der Notiz ist nicht geschlossen.")
        found = None
        for i in range(1, end):
            m = re.match(r"^([^\s:#][^:]*?)\s*:", lines[i])
            if m and m.group(1).strip().casefold() == key.casefold():
                found = i
                break
        if found is not None:
            stop = found + 1  # eingerückte Fortsetzungszeilen (Liste) gehören dazu
            while stop < end and (lines[stop][:1] in (" ", "\t") or lines[stop].startswith("- ")):
                stop += 1
            if new_line is None:
                del lines[found:stop]
            else:
                old_key = re.match(r"^([^:]*?)\s*:", lines[found]).group(1)
                ending = lines[found][len(lines[found].rstrip("\r\n")):] or nl
                lines[found:stop] = [f"{old_key}: {value}{ending}"]
        elif new_line is None:
            return expected
        else:
            lines.insert(end, new_line + nl)
        text = "".join(lines)
    else:
        if new_line is None:
            return expected
        text = f"---{nl}{new_line}{nl}---{nl}" + text
    return replace_file(root, rel, bom + text.encode("utf-8"), expected)


_TASK_BOX = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+\[) \]")
_TASK_BOX_DONE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+\[)[xX]\]")


def set_task_done(root: Path, rel: str, line: int, text: str, expected: str) -> str:
    """Hakt die offene Aufgabe in Zeile `line` (ab 1) ab: „[ ]“ wird „[x]“, sonst bleibt alles Byte für Byte.

    Nur, wenn dort noch genau diese Aufgabe steht (gleicher Text, nicht in einem Code-Block) und der
    Fingerabdruck passt. Liefert den neuen Fingerabdruck."""
    return _set_task(root, rel, line, text, expected, True)


def set_task_open(root: Path, rel: str, line: int, text: str, expected: str) -> str:
    """Öffnet die erledigte Aufgabe in Zeile `line` wieder (K1): „[x]“ oder „[X]“ wird „[ ]“, ein Zeichen."""
    return _set_task(root, rel, line, text, expected, False)


def _set_task(root: Path, rel: str, line: int, text: str, expected: str, done: bool) -> str:
    from .note import done_tasks, open_tasks
    if isinstance(line, bool) or not isinstance(line, int) or line < 1:
        raise ValueError("Ungültige Zeile.")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Ungültiger Aufgabentext.")
    rel = check_rel(rel)
    p = _walk(root, rel, create=False)
    if not p.is_file() or p.is_symlink():
        raise WriteConflict(f"„{rel}“ gibt es nicht mehr.")
    if fingerprint(p) != expected:
        raise WriteConflict("Die Datei wurde inzwischen geändert.")
    raw = p.read_bytes()
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    try:
        body = raw[len(bom):].decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Die Notiz ist nicht in UTF-8 gespeichert.") from None
    want = " ".join(text.split())
    if (line, want) not in (open_tasks(body) if done else done_tasks(body)):
        raise WriteConflict("Die Aufgabe steht nicht mehr in dieser Zeile.")
    lines = _split_lines(body)
    m = (_TASK_BOX if done else _TASK_BOX_DONE).match(lines[line - 1])
    if not m:
        raise WriteConflict("Die Aufgabe steht nicht mehr in dieser Zeile.")
    pos = m.end(1)
    lines[line - 1] = lines[line - 1][:pos] + ("x" if done else " ") + lines[line - 1][pos + 1:]
    return replace_file(root, rel, bom + "".join(lines).encode("utf-8"), expected)


# --- Stufe 7: Kommentar-Dateien (V11) ------------------------------------------------------
_COMMENT_TYPE = re.compile(r"^typ:\s*kommentare\s*$", re.IGNORECASE)


def is_comment_file(data: bytes) -> bool:
    """Kopf mit `typ: kommentare` (nur der Kopfbereich zählt)."""
    text = data.decode("utf-8", errors="replace").lstrip("﻿")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    for ln in lines[1:60]:
        if ln.strip() in ("---", "..."):
            return False
        if _COMMENT_TYPE.match(ln.strip()):
            return True
    return False


def write_comment_file(root: Path, comment_dir: str, rel: str, data: bytes, expected) -> str:
    """Schreibt eine Kommentar-Datei: nur im Kommentar-Ordner, nur mit `typ: kommentare`, immer mit Fingerabdruck.
    expected None oder "" = neu anlegen (nie überschreiben). Liefert den neuen Fingerabdruck."""
    folder = check_folder(comment_dir)
    rel = check_rel(rel)
    if not rel.startswith(folder + "/") or not rel.lower().endswith(".md"):
        raise ValueError("Kommentare dürfen nur in den Kommentar-Ordner geschrieben werden.")
    if not is_comment_file(data):
        raise ValueError("Eine Kommentar-Datei braucht im Kopf „typ: kommentare“.")
    if not expected:
        try:
            p = create_file(root, rel, data)
        except FileExistsError:
            raise WriteConflict("Die Kommentar-Datei wurde inzwischen angelegt.") from None
        return fingerprint(p)
    p = _walk(root, rel, create=False)
    if not p.is_file() or p.is_symlink():
        raise WriteConflict(f"„{rel}“ gibt es nicht mehr.")
    if not is_comment_file(p.read_bytes()):
        raise ValueError("Die Datei ist keine Kommentar-Datei (im Kopf fehlt „typ: kommentare“).")
    return replace_file(root, rel, data, expected)


TRASH_EXT = (".md", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".heic", ".pdf")  # Notizen und Anhänge


def move_to_trash(root: Path, rel: str, expected: str, helper, protected=()) -> None:
    """Legt eine Datei des Tresors in den Papierkorb von macOS (Stufe 8a). Nur nach Bestätigung in der Löschliste.

    helper(Pfad) -> (ok, Meldung) ist die Mac-Hülle („--trash“). Nur Dateien (keine Ordner, keine Verknüpfungen),
    nur Notizen und Anhänge, nichts in versteckten Ordnern oder in protected (Kommentar-Ordner, Katalog).
    Die Datei muss den erwarteten Fingerabdruck haben. Endgültig gelöscht wird hier nie etwas.
    """
    rel = check_rel(rel)
    if any(part.startswith(".") for part in rel.split("/")):
        raise ValueError(f"„{rel}“ liegt in einem versteckten Ordner und wird nicht gelöscht.")
    for prot in protected:
        prot = (prot or "").strip("/")
        if prot and (rel == prot or rel.startswith(prot + "/")):
            raise ValueError(f"„{rel}“ gehört der App und wird nicht gelöscht.")
    if not rel.lower().endswith(TRASH_EXT):
        raise ValueError(f"„{rel}“ ist weder Notiz noch Anhang.")
    p = _walk(root, rel, create=False)
    if p.is_symlink():
        raise ValueError(f"„{rel}“ ist eine Verknüpfung und wird nicht gelöscht.")
    if not p.is_file():
        raise FileNotFoundError(f"„{rel}“ gibt es nicht (mehr).")
    if fingerprint(p) != expected:
        raise WriteConflict(f"„{rel}“ wurde inzwischen geändert.")
    if helper is None:
        raise ValueError("In den Papierkorb geht es nur in der Mac-App.")
    ok, msg = helper(str(p))
    if not ok:
        raise OSError(msg or "Der Papierkorb hat die Datei nicht angenommen.")
    if p.exists() or p.is_symlink():
        raise OSError(f"„{rel}“ liegt noch am alten Ort.")
