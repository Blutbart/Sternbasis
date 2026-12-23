"""Gesamtlauf: Ordner einlesen, Landkarte, Suchdatenbank, Ansicht der Brains und Katalog erzeugen."""
import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from . import brains, growth
from .catalog import CatalogConflict, render_catalog, write_catalog
from .config import effective_exclude, get_vault, vault_data_dir
from .graph import build_graph, cluster_map, dump_json, resolve_links
from .laufwerk import EmptyFolder, Reading, sentence
from .note import parse_note
from .scan import scan_vault
from .store import build_store


@dataclass
class IndexReport:
    notes: int = 0
    edges: int = 0
    broken: int = 0
    ambiguous: int = 0
    skipped: int = 0
    warnings: list = field(default_factory=list)
    catalog: str = "nicht gewünscht"
    seconds: float = 0.0
    signature: str = ""     # Fingerabdruck der Dateien, die eingelesen wurden


def _write_if_changed(path: Path, content: str) -> bool:
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == content:
                return False
        except (OSError, UnicodeDecodeError):
            pass
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".graph-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return True


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _compact(data) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"


PROGRESS_STEP = 50


def run_index(home: Path, vault_id: str,
              progress: Optional[Callable[[int, int], None]] = None, today=None, write: bool = True) -> IndexReport:
    """Liest den Ordner ein. progress(gelesen, gesamt) kommt am Anfang, alle PROGRESS_STEP Seiten und am Ende.
    Fällt das Laufwerk dabei weg, kommt DriveGone und der letzte Stand bleibt, wie er ist.
    write=False: ohne INDEX.md, es wird also nichts in den Ordner geschrieben."""
    start = time.perf_counter()
    vault = get_vault(home, vault_id)
    root = Path(vault.path)
    extra = [vault.catalog_path] if vault.catalog_path else []
    scan = scan_vault(root, effective_exclude(vault), extra_exclude_files=extra)
    skipped = list(scan.skipped)
    if not (scan.notes or os.listdir(root)) and growth.load(home, vault.id).get("first_seen"):
        raise EmptyFolder()

    total, reading = len(scan.notes), Reading(root)
    if progress:
        progress(0, total)
    notes, warnings, seen = [], [], set()
    for done, rel in enumerate(scan.notes):  # done = bereits fertige Seiten
        if progress and done and done % PROGRESS_STEP == 0:
            progress(done, total)
        disk = root / scan.disk_paths.get(rel, rel)
        raw = reading.attempt(disk, disk.read_bytes)
        if raw is None:
            skipped.append((rel, "unlesbar"))
            continue
        note = parse_note(rel, raw, vault.title_keys, vault.tag_keys)
        note.mtime = scan.stats[rel].st_mtime
        if note.id in seen:
            warnings.append(f"{note.path}: doppelte Kennung „{note.id}“, übersprungen")
            skipped.append((rel, "doppelt"))
            continue
        seen.add(note.id)
        warnings.extend(f"{note.path}: {w}" for w in note.warnings)
        notes.append(note)

    if progress and total:
        progress(total, total)
    res = resolve_links(notes)
    graph = build_graph(vault, notes, res)
    data_dir = vault_data_dir(home, vault.id)
    _write_if_changed(data_dir / "graph.json", dump_json(graph))
    clusters = cluster_map(notes, vault)
    build_store(data_dir / "index.sqlite", notes, clusters, edges=res.edges, assets=scan.assets)
    try:  # Seit wann es eine Seite gibt (für Seiten ohne Datum im Kopf); ein Fehler stört das Einlesen nicht
        seen = growth.update(home, vault.id, [(n.id, n.words) for n in notes], len(res.edges), today or date.today())
    except (OSError, ValueError):
        seen = {}
        warnings.append("Der Wissenszuwachs konnte nicht gespeichert werden")
    data, lage = brains.build(vault, notes, res.edges, scan.originals, seen.get("first_seen", {}), _load(data_dir / "lage.json"))
    _write_if_changed(data_dir / "lage.json", _compact(lage))
    _write_if_changed(data_dir / "brains.json", _compact(data))
    (data_dir / "layout.json").unlink(missing_ok=True)  # gehörte zur früheren Wolke

    catalog = "nicht gewünscht"
    if vault.catalog_path and write:
        try:
            catalog = write_catalog(root, vault.catalog_path, render_catalog(graph, vault.catalog_top_n))
        except CatalogConflict as e:
            catalog = f"Konflikt: {e}"
        except OSError as e:
            catalog = f"Fehler: {sentence(e)}"

    return IndexReport(
        notes=len(notes), edges=len(res.edges), broken=len(res.broken), ambiguous=len(res.ambiguous),
        skipped=len(skipped), warnings=sorted(warnings), catalog=catalog,
        seconds=time.perf_counter() - start, signature=scan.signature(),
    )
