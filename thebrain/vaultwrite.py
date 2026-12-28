"""Sichere Schreibschicht: die einzige Stelle, die Dateien in einen eingebundenen Ordner schreibt.

Regeln:
- nur Pfade innerhalb des Ordners, ohne „..“, ohne Symlinks auf dem Weg
- neue Dateien werden exklusiv angelegt (eine vorhandene Datei wird nie überschrieben)
- Ersetzen nur mit Fingerabdruck: die Datei muss seit dem Lesen unverändert sein
- unter dem richtigen Namen steht immer eine ganze Datei, auch wenn beim Schreiben die Verbindung abreißt
- gelöscht wird nur, was bestätigt ist, und nur in den Papierkorb von macOS (über die Hülle),
  vorher legt die App eine Sicherung an. Endgültig gelöscht wird nie etwas.
"""
import functools
import hashlib
import os
import re
import shutil
import tempfile
import threading
import unicodedata
from pathlib import Path

from . import ort

ALLOWED_DOT_PARTS = (".claude",)
MAX_PART_BYTES = 255
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f\x7f]')


_guard = threading.Lock()
_locks: dict = {}        # eingebundener Ordner → Sperre
_left: dict = {}         # was beim Abreißen der Verbindung liegen blieb → nur wegräumen, wenn es leer ist?


class WriteConflict(Exception):
    """Die Datei wurde seit dem Lesen verändert (oder es gibt sie nicht mehr)."""


def _alone(fn):
    """In jedem eingebundenen Ordner schreibt immer nur ein Faden der App. Sonst könnte zwischen Prüfen und Schreiben ein
    anderer dazwischenkommen, und seine Änderung wäre weg, ohne dass es jemand erfährt."""
    @functools.wraps(fn)
    def wrapped(root, *args, **kw):
        with _guard:
            lock = _locks.setdefault(os.fspath(root), threading.RLock())
        with lock:
            return fn(root, *args, **kw)
    return wrapped


def check_rel(rel: str, known: bool = False) -> str:
    """Prüft einen Pfad relativ zum eingebundenen Ordner und liefert ihn in NFC. Wirft ValueError.
    known: Den Namen gibt es schon oder gab es. Dann sind Leerzeichen am Rand erlaubt, neu vergibt die App keine."""
    if not isinstance(rel, str):
        raise ValueError("Ungültiger Pfad.")
    rel = unicodedata.normalize("NFC", rel if known else rel.strip())
    if not rel or rel.startswith("/") or "\\" in rel or _CONTROL.search(rel):
        raise ValueError(f"Ungültiger Pfad „{rel}“.")
    for part in rel.split("/"):
        if part in ("", ".", ".."):
            raise ValueError(f"Ungültiger Pfad „{rel}“.")
        if part.startswith(".") and part not in ALLOWED_DOT_PARTS:
            raise ValueError(f"Ungültiger Pfad „{rel}“: versteckte Ordner sind nicht erlaubt.")
        if (part != part.strip() and not known) or len(part.encode("utf-8")) > MAX_PART_BYTES:
            raise ValueError(f"Ungültiger Pfad „{rel}“.")
    return rel


def check_folder(rel: str, known: bool = False) -> str:
    """Wie check_rel, für Ordner; Schrägstriche am Ende sind erlaubt."""
    if not isinstance(rel, str):
        raise ValueError("Ungültiger Ordner.")
    return check_rel((rel if known else rel.strip()).rstrip("/"), known)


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


def _on_disk(folder: Path, name: str) -> Path:
    """Wo dieser Name liegt. Auf der NAS sind „ü“ als ein Zeichen und als zwei verschiedene Namen, gemeint ist derselbe."""
    if not os.path.lexists(folder / name) and not name.isascii() and folder.is_dir():
        name = next((n for n in sorted(os.listdir(folder)) if unicodedata.normalize("NFC", n) == name), name)
    return folder / name


def _walk(root: Path, rel: str, create: bool) -> Path:
    """Geht Teil für Teil vom eingebundenen Ordner zum Ziel. Kein Teil darf ein Symlink sein. Legt Ordner an, wenn create."""
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"Ordner nicht gefunden: {root}")
    parts = rel.split("/")
    cur = root
    for k, part in enumerate(parts):
        cur = _on_disk(cur, part)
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
    """Geprüfter Pfad im Ordner (legt nichts an)."""
    return _walk(root, check_rel(rel, known=True), create=False)


def make_dirs(root: Path, rel: str) -> Path:
    """Legt einen Unterordner (mit Zwischenordnern) an. Vorhandenes bleibt, wie es ist."""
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
        _drop(tmp)
        raise
    return tmp


def _drop(path: str, empty: bool = False) -> None:
    """Räumt eine Zwischendatei weg (empty: nur wenn sie leer ist). Geht das gerade nicht, holt tidy es nach."""
    _left.pop(path, None)
    try:
        if not empty or os.stat(path).st_size == 0:
            os.unlink(path)
    except OSError as e:
        if not isinstance(e, FileNotFoundError) or not os.path.isdir(os.path.dirname(path)):
            _left[path] = empty


def tidy(reachable) -> None:
    """Räumt weg, was beim Abreißen der Verbindung liegen blieb. reachable(Ordner): Kommt man gerade dran?"""
    for path, empty in list(_left.items()):
        if reachable(os.path.dirname(path)):
            _drop(path, empty)


def _default_mode() -> int:
    """Rechte einer neuen Datei wie bei jedem anderen Programm: 0666 ohne die umask des Benutzers."""
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


@_alone
def create_file(root: Path, rel: str, data: bytes, known: bool = False) -> Path:
    """Legt eine neue Datei an. Gibt es sie schon, kommt FileExistsError und nichts wird verändert.
    known: Sie war schon einmal da und kommt aus einer Sicherung zurück."""
    rel = check_rel(rel, known)
    p = _walk(root, rel, create=True)
    tidy(lambda folder: folder == os.fspath(p.parent))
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
        except OSError as e:
            if _same_file(tmp, p):
                pass  # sie liegt schon da, nur die Antwort des Netzlaufwerks ging verloren
            elif isinstance(e, FileExistsError):
                raise FileExistsError(f"„{rel}“ gibt es schon.") from None
            else:
                _take_place(tmp, p, rel, mode)
    finally:
        _drop(tmp)
    return p


def _same_file(tmp: str, p: Path) -> bool:
    try:
        return os.path.samefile(tmp, p)
    except OSError:
        return False


def _take_place(tmp: str, p: Path, rel: str, mode: int) -> None:
    """Dateisystem ohne harte Verknüpfungen (Netzlaufwerke): erst den Namen belegen, dann in einem Zug die fertige Datei."""
    try:
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode))
    except FileExistsError:
        raise FileExistsError(f"„{rel}“ gibt es schon.") from None
    try:
        os.replace(tmp, p)
    except BaseException:
        _drop(os.fspath(p), empty=True)
        raise


@_alone
def replace_file(root: Path, rel: str, data: bytes, expected: str) -> str:
    """Ersetzt eine vorhandene Datei atomar, wenn ihr Fingerabdruck noch `expected` ist. Liefert den neuen."""
    rel = check_rel(rel, known=True)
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
        _drop(tmp)
        raise
    return fingerprint(p)


@_alone
def move_file(root: Path, rel: str, new_rel: str, expected: str, inside: str, known: bool = False) -> Path:
    """Verschiebt eine Seite innerhalb von `inside` (umbenennen, ins Archiv legen). Das Ziel muss frei sein.
    known: Dort lag sie früher schon einmal."""
    rel, new_rel, inside = check_rel(rel, known=True), check_rel(new_rel, known), check_folder(inside, known=True)
    for r in (rel, new_rel):
        if not r.startswith(inside + "/") or not r.lower().endswith(".md"):
            raise ValueError(f"„{r}“: Verschoben werden nur Seiten innerhalb von „{inside}“.")
    src = _walk(root, rel, create=False)
    if src.is_symlink() or not src.is_file():
        raise WriteConflict(f"„{rel}“ gibt es nicht mehr.")
    if fingerprint(src) != expected:
        raise WriteConflict("Die Datei wurde inzwischen geändert.")
    dst = _walk(root, new_rel, create=True)
    if dst.is_symlink() or dst.exists():
        if rel.casefold() == new_rel.casefold() and os.path.samefile(src, dst):
            os.rename(src, dst)  # nur Groß- und Kleinschreibung, auf dem Mac dieselbe Datei
            return dst
        if os.path.samefile(src, dst) and os.stat(src).st_nlink > 1 and fingerprint(dst) == expected:
            os.unlink(src)       # ein früherer Versuch kam nur bis zur Hälfte
            return dst
        raise FileExistsError(f"„{new_rel}“ gibt es schon.")
    try:
        os.link(src, dst)  # scheitert, wenn es das Ziel inzwischen gibt: nie überschreiben
    except FileExistsError:
        raise FileExistsError(f"„{new_rel}“ gibt es schon.") from None
    except OSError:
        os.rename(src, dst)  # Dateisystem ohne harte Verknüpfungen
    else:
        os.unlink(src)
    return dst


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


# --- Dateien der Korrekturen --------------------------------------------------------------------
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


@_alone
def write_comment_file(root: Path, comment_dir: str, rel: str, data: bytes, expected) -> str:
    """Schreibt eine Datei mit Korrekturen: nur in deren Ordner, nur mit `typ: kommentare`, immer mit Fingerabdruck.
    expected None oder "" = neu anlegen (nie überschreiben). Liefert den neuen Fingerabdruck."""
    folder = check_folder(comment_dir)
    rel = check_rel(rel, known=True)     # heißt wie die Seite, die es schon gibt
    if not rel.startswith(folder + "/") or not rel.lower().endswith(".md"):
        raise ValueError("Korrekturen dürfen nur in ihren Ordner geschrieben werden.")
    if not is_comment_file(data):
        raise ValueError("Eine Datei mit Korrekturen braucht im Kopf „typ: kommentare“.")
    if not expected:
        try:
            p = create_file(root, rel, data, known=True)
        except FileExistsError:
            raise WriteConflict("Die Datei mit den Korrekturen wurde inzwischen angelegt.") from None
        return fingerprint(p)
    p = _walk(root, rel, create=False)
    if not p.is_file() or p.is_symlink():
        raise WriteConflict(f"„{rel}“ gibt es nicht mehr.")
    if not is_comment_file(p.read_bytes()):
        raise ValueError("Die Datei enthält keine Korrekturen (im Kopf fehlt „typ: kommentare“).")
    return replace_file(root, rel, data, expected)


TRASH_EXT = (".md", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".heic", ".pdf")  # Seiten und Anhänge


def no_trash() -> str:
    return ort.wording("In den Papierkorb geht es nur in der Mac-App.", "Auf der NAS ist kein Papierkorb eingerichtet.")


def _by_copy(p: Path, rel: str, expected: str, helper, why: str) -> None:
    """Legt eine Kopie in den Papierkorb des Macs. Erst wenn sie dort liegt und die Datei noch dieselbe ist, wird die Datei
    selbst entfernt. So wie Verschieben von einem Laufwerk auf ein anderes, verloren geht nichts."""
    with tempfile.TemporaryDirectory(prefix="thebrain-") as folder:
        copy = Path(folder) / p.name
        shutil.copyfile(p, copy)
        st = p.stat()
        os.utime(copy, ns=(st.st_atime_ns, st.st_mtime_ns))
        if fingerprint(copy).split("-")[-1] != expected.split("-")[-1]:  # nur der Inhalt, Zeiten rundet jedes Laufwerk anders
            raise WriteConflict(f"„{rel}“ wurde inzwischen geändert.")
        ok, _ = helper(str(copy))
        if not ok or copy.exists():
            raise OSError(why or "Der Papierkorb hat die Datei nicht angenommen.")
    if fingerprint(p) != expected:
        raise WriteConflict(f"„{rel}“ wurde inzwischen geändert.")
    os.unlink(p)


@_alone
def move_to_trash(root: Path, rel: str, expected: str, helper, protected=()) -> None:
    """Legt eine Datei in den Papierkorb von macOS. Nur nach Bestätigung.

    helper(Pfad) -> (ok, Meldung) ist die Mac-Hülle („--trash“). Lehnt sie ab, weil das Laufwerk keinen Papierkorb hat
    (im Netz üblich), geht es über eine Kopie, siehe _by_copy. Nur Dateien (keine Ordner, keine Verknüpfungen),
    nur Seiten und Anhänge, nichts in versteckten Ordnern oder in protected (Ordner der Korrekturen, Katalog).
    Die Datei muss den erwarteten Fingerabdruck haben. Endgültig gelöscht wird hier nie etwas.
    """
    rel = check_rel(rel, known=True)
    if any(part.startswith(".") for part in rel.split("/")):
        raise ValueError(f"„{rel}“ liegt in einem versteckten Ordner und wird nicht gelöscht.")
    for prot in protected:
        prot = (prot or "").strip("/")
        if prot and (rel == prot or rel.startswith(prot + "/")):
            raise ValueError(f"„{rel}“ gehört der App und wird nicht gelöscht.")
    if not rel.lower().endswith(TRASH_EXT):
        raise ValueError(f"„{rel}“ ist weder Seite noch Anhang.")
    p = _walk(root, rel, create=False)
    if p.is_symlink():
        raise ValueError(f"„{rel}“ ist eine Verknüpfung und wird nicht gelöscht.")
    if not p.is_file():
        raise FileNotFoundError(f"„{rel}“ gibt es nicht (mehr).")
    if fingerprint(p) != expected:
        raise WriteConflict(f"„{rel}“ wurde inzwischen geändert.")
    if helper is None:
        raise ValueError(no_trash())
    ok, msg = helper(str(p))
    if not ok:
        _by_copy(p, rel, expected, helper, msg)
    if p.exists() or p.is_symlink():
        raise OSError(f"„{rel}“ liegt noch am alten Ort.")
