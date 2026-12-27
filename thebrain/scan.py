"""Scanner: findet Seiten, Anhänge und Originale (alles in einem Ordner `raw`). Liest nur Verzeichnisse, nie Inhalte.

Fällt das Laufwerk dabei weg, kommt DriveGone (laufwerk.py) und nie eine halbe Liste.
"""
import fnmatch
import hashlib
import os
import re
import stat
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .laufwerk import Reading

_WILD = re.compile(r"[*?\[]")
ASSET_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".heic", ".pdf")


@dataclass
class ScanResult:
    notes: list = field(default_factory=list)
    assets: list = field(default_factory=list)
    originals: list = field(default_factory=list)  # alle Dateien unter einem Ordner „raw“, jede Art
    skipped: list = field(default_factory=list)
    # NFC-Pfad -> echter Pfad auf der Platte, nur wo beide verschieden sind (Linux; macOS liefert NFD)
    disk_paths: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)  # NFC-Pfad -> os.stat_result aller gefundenen Dateien

    def signature(self) -> str:
        """Fingerabdruck über Pfad, Größe und Änderungszeit aller gefundenen Dateien."""
        h = hashlib.sha256()
        for rel, st in sorted(self.stats.items()):
            h.update(f"{rel}\0{st.st_size}\0{st.st_mtime_ns}\n".encode("utf-8", "surrogatepass"))
        return h.hexdigest()


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def read_rule(rule: str) -> "tuple | None":
    """Ein Eintrag aus „Nicht einlesen“ als (Teile, nur Ordner?), None ohne Inhalt. Die Schreibweise ist die einer .gitignore, nur
    ein Schrägstrich in der Mitte bindet nicht an den Anfang: Lieber ist etwas zu viel ausgeschlossen als zu wenig.

    „/pfad/“ = nur ab dem eingebundenen Ordner, „name“ und „pfad/name“ = überall, mit „/“ am Ende nur Ordner. In den Teilen steht
    „**“ für beliebig viele Ordner, * ? und [ ] gelten innerhalb eines Namens."""
    rule = _nfc(rule.strip())
    parts, only = [p for p in rule.split("/") if p not in ("", ".")], rule.endswith("/")
    if not parts:
        return None
    while len(parts) > 1 and parts[-1] == "**":
        parts, only = parts[:-1], True
    return (parts if rule.startswith("/") or parts[0] == "**" else ["**", *parts]), only


def fits(name: str, wanted: str) -> bool:
    """Ein Ordner darf auch wirklich „Notizen [alt]“ heißen. Groß- und Kleinschreibung zählt nicht: Auf dem Mac ist „privat“
    derselbe Ordner wie „Privat“, und eine Regel, die nur auf der NAS nicht greift, fiele niemandem auf."""
    return any(n == w or fnmatch.fnmatchcase(n, w) for n, w in ((name, wanted), (name.casefold(), wanted.casefold())))


def _along(parts: list, rule: list) -> bool:
    """Passt die Regel auf diesen Pfad oder auf einen Ordner darüber?"""
    if not rule:
        return True
    if rule[0] == "**":
        return any(_along(parts[k:], rule[1:]) for k in range(len(parts) + 1))
    return bool(parts) and fits(parts[0], rule[0]) and _along(parts[1:], rule[1:])


def rule_matcher(rules: Sequence[str]):
    """Prüffunktion für Pfade im eingebundenen Ordner nach den Einträgen von „Nicht einlesen“, siehe read_rule. Ein Ordner endet
    dabei mit „/“. Was in einem ausgeschlossenen Ordner liegt, ist es auch."""
    folders, names, other = set(), set(), []
    for rule in rules:
        parts, only = isinstance(rule, str) and read_rule(rule) or ([], False)
        if len(parts) == 2 and parts[0] == "**" and not _WILD.search(parts[1]):
            (folders if only else names).add(parts[1].casefold())   # fast alle Einträge sehen so aus, und es gibt sehr viele Dateien
        elif parts:
            other.append((parts, only))

    def match(rel: str) -> bool:
        parts = _nfc(rel).split("/")
        dirs, low = parts[:-1], [p.casefold() for p in parts]
        if not (folders.isdisjoint(low[:-1]) and names.isdisjoint(low)):
            return True
        return any(_along(dirs if only or not parts[-1] else parts, rule) for rule, only in other)
    return match


def disk_name(reading: Reading, folder: str, name: str, same=_nfc) -> "str | None":
    """Wie ein Eintrag in diesem Ordner auf der Platte heißt, None, wenn es ihn nicht gibt. same macht aus einem Namen das,
    was verglichen wird, sonst zählt nur „ü“ als ein Zeichen und als zwei gleich."""
    names = reading.attempt(folder, lambda: os.listdir(folder)) or []
    return name if name in names else next((n for n in sorted(names) if same(n) == same(name)), None)


def _inner_folder(reading: Reading, rel: str) -> "str | None":
    """Ein Unterordner auf der Platte. None, wenn es ihn nicht gibt oder ein Teil davon eine Verknüpfung ist."""
    cur = reading.root
    for part in rel.split("/"):
        name = disk_name(reading, cur, _nfc(part))
        if name is None or os.path.islink(os.path.join(cur, name)):
            return None
        cur = os.path.join(cur, name)
    return cur


def scan_vault(root: Path, exclude: Sequence[str], extra_exclude_files: Sequence[str] = (), top: str = "") -> ScanResult:
    """top: nur dieser Unterordner, mit denselben Regeln und Pfaden wie beim ganzen Ordner."""
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"Ordner nicht gefunden: {root}")
    hidden = rule_matcher(exclude)
    extra = {_nfc(e) for e in extra_exclude_files}
    notes, assets, originals, skipped, disk_paths, stats = [], [], [], [], {}, {}
    reading, start = Reading(root), None
    if top:
        start = None if hidden(f"{top}/") else _inner_folder(reading, top)
        if start is None:
            return ScanResult()

    for dirpath, dirnames, filenames in reading.walk(start):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir_disk = "" if rel_dir == "." else Path(rel_dir).as_posix()
        rel_dir = _nfc(rel_dir_disk)
        kept = []
        for d in sorted(dirnames):
            rel = f"{rel_dir}/{_nfc(d)}" if rel_dir else _nfc(d)
            if hidden(rel + "/"):
                continue
            full = os.path.join(dirpath, d)
            if os.path.islink(full):
                skipped.append((rel, "symlink"))
                continue
            kept.append(d)
        dirnames[:] = kept
        in_raw = "raw" in rel_dir.casefold().split("/")
        for f in sorted(filenames):
            nf = _nfc(f)
            rel = f"{rel_dir}/{nf}" if rel_dir else nf
            if rel in extra or hidden(rel):
                continue
            if f.endswith(".icloud"):
                skipped.append((rel, "icloud-platzhalter"))
                continue
            low = f.lower()
            is_note = low.endswith(".md")
            is_asset = low.endswith(ASSET_EXT)
            is_original = in_raw and not nf.startswith(".")
            if not (is_note or is_asset or is_original):
                continue
            full = os.path.join(dirpath, f)
            st = reading.attempt(full, lambda: os.lstat(full))
            if st is None:
                skipped.append((rel, "unlesbar"))
                continue
            if not stat.S_ISREG(st.st_mode):
                skipped.append((rel, "symlink" if stat.S_ISLNK(st.st_mode) else "keine-datei"))
                continue
            stats[rel] = st
            if is_note or is_asset:
                (notes if is_note else assets).append(rel)
            if is_original:
                originals.append(rel)
            real = f"{rel_dir_disk}/{f}" if rel_dir_disk else f
            if real != rel:
                disk_paths[rel] = real
    return ScanResult(notes=sorted(notes), assets=sorted(assets), originals=sorted(originals), skipped=sorted(skipped),
                      disk_paths=disk_paths, stats=stats)
