"""Neues hineingeben: Dateien und Notizen landen unverändert in `raw/`, das Einarbeiten übernimmt die KI (arbeit.py).

- Eine vorhandene Datei wird nie überschrieben; liegt derselbe Inhalt schon in `raw/`, kommt keine zweite dazu.
- Office-Dateien kann die KI nicht lesen: Ihr Text kommt über buero.py in den Auftrag.
"""
import hashlib
import os
import re
import unicodedata
from pathlib import Path

from . import buero, config
from . import vaultwrite as vw

SIZE_MAX = 100 * 1024 * 1024
NOTE_MAX = 200_000            # Zeichen einer eingetippten Notiz
TITLE_MAX = 60
TEXTS_MAX = 150_000           # Zeichen aus Office-Dateien je Auftrag
SEEN_BY_CLAUDE = (".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ipynb")
_EXT = re.compile(r"^\.[A-Za-z0-9]{1,16}$")


def _join(rel: str, tail: str) -> str:
    return f"{rel}/{tail}" if rel else tail


def _brain(root, rel: str) -> Path:
    folder = config.on_disk(Path(root) / vw.check_folder(rel)) if rel else Path(root)
    if not folder.is_dir():
        raise FileNotFoundError("Den Ordner dieses Brains gibt es gerade nicht.")
    return folder


def safe_name(name: str) -> str:
    """Dateiname ohne Ordner, ohne Zeichen, die Verweise stören, nie versteckt."""
    name = unicodedata.normalize("NFC", str(name or "")).replace("\\", "/").rsplit("/", 1)[-1].lstrip(". ")
    stem, ext = os.path.splitext(name)
    if not _EXT.match(ext):
        stem, ext = name, ""
    return vw.safe_stem(stem, 120, "Datei") + ext.lower()


def _same(folder: Path, data: bytes) -> str:
    """Pfad (ab folder) einer Datei mit genau diesem Inhalt oder ""."""
    want = hashlib.sha256(data).digest()
    for dirpath, dirnames, names in os.walk(folder):
        dirnames.sort()
        for n in sorted(names):
            p = Path(dirpath) / n
            try:
                if not p.is_symlink() and p.stat().st_size == len(data) and hashlib.sha256(p.read_bytes()).digest() == want:
                    return unicodedata.normalize("NFC", p.relative_to(folder).as_posix())
            except OSError:
                continue
    return ""


def put_file(root, rel: str, name: str, data: bytes, limit: int = SIZE_MAX) -> dict:
    """Legt eine Datei in `raw/` ab: {"path", "known"}. known = Der Inhalt lag schon da, path zeigt darauf."""
    if not isinstance(data, bytes) or not data:
        raise ValueError("Die Datei ist leer.")
    if len(data) > limit:
        raise ValueError(f"Die Datei ist zu groß (höchstens {limit // (1024 * 1024)} MB). Leg sie selbst in den Ordner raw.")
    raw = _brain(root, rel) / "raw"
    if raw.is_dir():
        old = _same(raw, data)
        if old:
            return {"path": _join(rel, f"raw/{old}"), "known": True}
    stem, ext = os.path.splitext(safe_name(name))
    path = vw.unique_name(root, _join(rel, "raw"), stem, ext)
    vw.create_file(root, path, data)
    return {"path": path, "known": False}


def put_note(root, rel: str, title: str, text: str, today) -> dict:
    """Legt eine eingetippte Notiz als Original ab: `raw/JJJJ-MM-TT Titel.md`."""
    text = str(text or "").replace("\r\n", "\n").strip()
    title = " ".join(str(title or "").split())
    if not text:
        raise ValueError("Schreib zuerst etwas hinein.")
    if len(text) > NOTE_MAX:
        raise ValueError("Der Text ist zu lang. Gib ihn als Datei hinein.")
    _brain(root, rel)
    stem = vw.safe_stem(title or text.split("\n", 1)[0].lstrip("#-* "), TITLE_MAX, "Notiz")
    path = vw.unique_name(root, _join(rel, "raw"), f"{today.isoformat()} {stem}", ".md")
    vw.create_file(root, path, ((f"# {title}\n\n" if title else "") + text + "\n").encode("utf-8"))
    return {"path": path, "known": False}


def _is_text(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return b"\0" not in f.read(8192)
    except OSError:
        return False


def describe(root, rel: str, paths) -> str:
    """Liste der Originale für den Auftrag, dahinter der Text der Office-Dateien. Fehlendes fällt weg."""
    lines, texts, left = [], [], TEXTS_MAX
    prefix = _join(rel, "")
    for path in paths:
        if not path.startswith(prefix + "raw/"):
            continue
        p, short = config.on_disk(Path(root) / path), path[len(prefix):]
        if not p.is_file():
            continue
        ext, note = p.suffix.lower(), ""
        if ext in buero.EXTENSIONS:
            text = buero.text(p)
            if text:
                texts.append(f"### Text aus `{short}`\n\n{text[:left]}" + ("\n(gekürzt)" if len(text) > left else ""))
                left, note = max(0, left - len(text)), " (Text steht unten)"
            else:
                note = " (dieses Format kannst du nicht lesen)"
        elif ext not in SEEN_BY_CLAUDE and not _is_text(p):
            note = " (dieses Format kannst du nicht lesen)"
        lines.append(f"- `{short}`{note}")
    return "\n".join(lines) + "\n" + ("\n" + "\n\n".join(texts) + "\n" if texts else "")
