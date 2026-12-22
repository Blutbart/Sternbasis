"""Sicherungen: Kopien der Markdown-Dateien eines Ordners, bevor sich etwas ändern kann.

Regeln:
- Sicherungen liegen in den App-Daten (app_home/sicherungen/<Kennung>/<Stand>/), nie im eingebundenen Ordner.
- Gesichert werden nur .md-Dateien, mit denselben Ausschlussregeln wie beim Einlesen; Verknüpfungen nie.
- Lässt sich eine Seite nicht lesen, gibt es keine Sicherung: Eine unvollständige wäre schlimmer als keine.
- Zurückholen schreibt nur über vaultwrite (Fingerabdruck), vorher wird der aktuelle Stand gesichert.
- Neben den Seiten kann ein Stand Angaben für die Nachprüfung tragen (EXTRA). Ältere Versionen übergehen sie.
- Im eingebundenen Ordner wird nichts gelöscht, nur alte Sicherungen über der eingestellten Anzahl.
"""
import difflib
import hashlib
import json
import os
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path

from . import config
from . import vaultwrite as vw
from .laufwerk import Reading, sentence
from .scan import ScanResult, scan_vault

LIMITS = (300 * 1024 * 1024, 20_000)  # Bytes, Dateien: darüber fragt die App nach
SINGLE_KEEP = 50   # Einzelsicherungen (z. B. vor dem Übernehmen eines Vorschlags)
DIFF_MAX_BYTES = 2 * 1024 * 1024
EXTRA = "daneben.json"
_ID = re.compile(r"^\d{4}-\d{2}-\d{2} \d{6}(?:-\d{1,3})?$")
_VAULT_ID = re.compile(r"^[a-z0-9-]{1,200}$")


class BackupTooLarge(Exception):
    def __init__(self, size: int, count: int):
        super().__init__(f"Die Sicherung wäre sehr groß ({size // (1024 * 1024)} MB, {count} Dateien).")
        self.size = size
        self.count = count


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def base_dir(home, vault_id: str) -> Path:
    if not isinstance(vault_id, str) or not _VAULT_ID.match(vault_id):
        raise ValueError("Unbekannter Ordner.")
    return Path(home) / "sicherungen" / vault_id


def backup_dir(home, vault_id: str, backup_id: str) -> Path:
    if not isinstance(backup_id, str) or not _ID.match(backup_id):
        raise ValueError("Ungültige Sicherung.")
    d = base_dir(home, vault_id) / backup_id
    if d.is_symlink() or not d.is_dir():
        raise FileNotFoundError("Diese Sicherung gibt es nicht (mehr).")
    return d


def _check_outside(home, root) -> None:
    real_home = os.path.realpath(home)
    real_root = os.path.realpath(root)
    if real_home == real_root or real_home.startswith(real_root + os.sep):
        raise ValueError("Die App-Daten liegen im eingebundenen Ordner. Sicherungen werden dort nicht angelegt.")


def _mkdir_private(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)
    os.chmod(p, 0o700)


def _new_dir(home, vault_id: str, now: datetime) -> Path:
    base = base_dir(home, vault_id)
    _mkdir_private(base.parent)
    _mkdir_private(base)
    stamp = now.strftime("%Y-%m-%d %H%M%S")
    for n in range(1, 1000):
        name = stamp if n == 1 else f"{stamp}-{n}"
        d = base / name
        try:
            d.mkdir()
        except FileExistsError:
            continue
        os.chmod(d, 0o700)
        return d
    raise OSError("Kein freier Name für die Sicherung.")


def _find(root: Path, folder: str, exclude, skip_files=()) -> ScanResult:
    """Alle Seiten unter folder, ohne Ausgeschlossenes und Verknüpfungen.
    skip_files: einzelne Pfade, die nie gesichert werden (z. B. der abgeleitete Katalog INDEX.md)."""
    return scan_vault(root, exclude or (), extra_exclude_files=[f for f in skip_files if f], top=folder.rstrip("/"))


def _has_symlink(root: Path, rel: str, known: dict) -> bool:
    """Führt der Weg über eine Verknüpfung? known merkt sich die Antwort je Ordner, auf einem Netzlaufwerk lohnt das."""
    cur = root
    for part in rel.split("/"):
        cur = cur / part
        if cur not in known:
            known[cur] = cur.is_symlink()
        if known[cur]:
            return True
    return False


def _copy(src: Path, dest: Path) -> dict:
    """Kopiert eine Datei (ohne Verknüpfungen zu folgen) und liefert Größe, Zeit und Prüfsumme."""
    fd = os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        data = f.read()
    _mkdir_private(dest.parent)
    out = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(out, "wb") as f:
        f.write(data)
    return {"size": len(data), "mtime": st.st_mtime, "sha256": hashlib.sha256(data).hexdigest()}


def _write_info(d: Path, info: dict) -> None:
    f = d / "inhalt.json"
    tmp = d / ".inhalt.tmp"
    tmp.write_text(json.dumps(info, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)


def _store(home, vault_id: str, root: Path, files: list, folder: str, reason: str, clock, single: bool) -> dict:
    now = clock()
    d = _new_dir(home, vault_id, now)
    reading, links = Reading(root), {}
    try:
        entries = []
        for rel, disk in files:
            src = root / disk
            try:
                if _has_symlink(root, disk, links):
                    continue
                meta = _copy(src, d / "dateien" / rel)
            except OSError as e:
                reading.still_there(src, e)
                if isinstance(e, FileNotFoundError):
                    continue  # inzwischen verschwunden
                raise OSError(f"„{rel}“ ließ sich nicht sichern: {sentence(e)}") from e
            entries.append({"path": rel, **meta})
        info = {"id": d.name, "created": now.isoformat(timespec="seconds"), "reason": str(reason)[:200],
                "folder": folder, "single": single, "files": entries}
        _write_info(d, info)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    return info


def prune(home, vault_id: str, keep: int, spare: str = "", single: bool = False) -> None:
    """Behält die neuesten `keep` Stände. spare bleibt in jedem Fall: Ging die Uhr einmal vor, heißt der neueste Stand
    älter als die anderen."""
    infos = [i for i in list_backups(home, vault_id) if bool(i.get("single")) == single]
    for info in infos[keep:]:
        if info["id"] != spare:
            remove(home, vault_id, info["id"])


def remove(home, vault_id: str, backup_id: str) -> None:
    try:
        d = backup_dir(home, vault_id, backup_id)
    except FileNotFoundError:
        return
    shutil.rmtree(d, ignore_errors=True)


def save_extra(home, vault_id: str, backup_id: str, data: dict) -> None:
    config.write_json(backup_dir(home, vault_id, backup_id) / EXTRA, data, private=True)


def load_extra(home, vault_id: str, backup_id: str) -> dict:
    try:
        data = json.loads((backup_dir(home, vault_id, backup_id) / EXTRA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def create(home, vault_id: str, root, folder_rel: str, reason: str, clock, *, exclude=(), limits=LIMITS,
           keep: "int | None" = 10, skip_files=()) -> dict:
    """Sichert alle .md unter folder_rel ('' = alles). Über limits kommt BackupTooLarge. Danach räumt sie ältere Stände
    weg, außer keep ist None: Dann ruft später jemand prune() auf."""
    root = Path(root)
    _check_outside(home, root)
    folder = vw.check_folder(folder_rel, known=True) if folder_rel else ""
    found = _find(root, folder, exclude, skip_files)
    size = sum(found.stats[rel].st_size for rel in found.notes)
    max_bytes, max_files = limits
    if size > max_bytes or len(found.notes) > max_files:
        raise BackupTooLarge(size, len(found.notes))
    files = [(rel, found.disk_paths.get(rel, rel)) for rel in found.notes]
    info = _store(home, vault_id, root, files, folder, reason, clock, single=False)
    if keep is not None:
        prune(home, vault_id, keep, info["id"])
    return info


def create_files(home, vault_id: str, root, rels, reason: str, clock, keep: int = SINGLE_KEEP) -> dict:
    """Sichert genau diese Dateien (vorhandene .md-Dateien; fehlende werden übergangen)."""
    root = Path(root)
    _check_outside(home, root)
    files = []
    for rel in rels:
        rel = vw.check_rel(rel, known=True)
        p = root / rel
        if p.is_file() and not p.is_symlink():
            files.append((rel, rel))
    info = _store(home, vault_id, root, files, "", reason, clock, single=True)
    prune(home, vault_id, keep, info["id"], single=True)
    return info


def create_single(home, vault_id: str, root, rel: str, reason: str, clock, keep: int = SINGLE_KEEP) -> dict:
    return create_files(home, vault_id, root, [rel], reason, clock, keep)


def _load_info(d: Path):
    try:
        info = json.loads((d / "inhalt.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict) or not isinstance(info.get("files"), list):
        return None
    info["id"] = d.name
    return info


def list_backups(home, vault_id: str) -> list:
    """Alle Stände, neueste zuerst: id, created, reason, folder, single, count, size."""
    base = base_dir(home, vault_id)
    if not base.is_dir():
        return []
    out = []
    for d in base.iterdir():
        if not _ID.match(d.name) or d.is_symlink() or not d.is_dir():
            continue
        info = _load_info(d)
        if info is None:
            continue
        files = info["files"]
        out.append({"id": d.name, "created": info.get("created", ""), "reason": info.get("reason", ""),
                    "folder": info.get("folder", ""), "single": bool(info.get("single")),
                    "count": len(files), "size": sum(int(f.get("size", 0)) for f in files)})
    # Name enthält Datum und Uhrzeit; „-2“ usw. für mehrere in derselben Sekunde
    def key(i):
        n = i["id"][18:]
        return (i["id"][:17], int(n) if n.isdigit() else 1)
    out.sort(key=key, reverse=True)
    return out


def info(home, vault_id: str, backup_id: str) -> dict:
    d = backup_dir(home, vault_id, backup_id)
    data = _load_info(d)
    if data is None:
        raise FileNotFoundError("Die Sicherung ist beschädigt.")
    return data


def _current(root: Path, rel: str):
    """Aktuelle Datei (Pfad) oder None, wenn sie fehlt oder eine Verknüpfung ist."""
    try:
        p = vw.target(root, rel)
    except (ValueError, FileNotFoundError):
        return None
    if not p.is_file() or p.is_symlink():
        return None
    return p


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def compare(home, vault_id: str, backup_id: str, root, exclude=(), skip_files=()) -> dict:
    """Vergleicht einen Stand mit dem Ordner: geändert (mit Fingerabdruck), neu, fehlend, gleich."""
    root = Path(root)
    data = info(home, vault_id, backup_id)
    changed, missing, same = [], [], 0
    saved = set()
    for f in data["files"]:
        rel = f["path"]
        saved.add(rel)
        p = _current(root, rel)
        if p is None:
            missing.append(rel)
            continue
        if _sha(p) == f.get("sha256"):
            same += 1
        else:
            changed.append({"path": rel, "fp": vw.fingerprint(p)})
    new = []
    if not data.get("single"):
        new = [rel for rel in _find(root, data.get("folder", ""), exclude, skip_files).notes if rel not in saved]
    return {"id": data["id"], "created": data.get("created", ""), "reason": data.get("reason", ""),
            "folder": data.get("folder", ""), "single": bool(data.get("single")),
            "changed": changed, "new": sorted(new), "missing": sorted(missing), "same": same}


def _entry(data: dict, rel: str) -> dict:
    rel = _nfc(rel or "")
    for f in data["files"]:
        if f["path"] == rel:
            return f
    raise KeyError("Diese Datei ist nicht in der Sicherung.")


def _saved_bytes(home, vault_id: str, backup_id: str, entry: dict) -> bytes:
    d = backup_dir(home, vault_id, backup_id)
    rel = vw.check_rel(entry["path"], known=True)
    p = d / "dateien" / rel
    if p.is_symlink() or not p.is_file():
        raise FileNotFoundError("Die gesicherte Datei fehlt.")
    data = p.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
        raise ValueError("Die gesicherte Datei ist verändert oder beschädigt.")
    return data


def read_file(home, vault_id: str, backup_id: str, rel: str) -> bytes:
    """Inhalt einer Datei aus einer Sicherung, geprüft gegen ihre Prüfsumme."""
    return _saved_bytes(home, vault_id, backup_id, _entry(info(home, vault_id, backup_id), rel))


def _text(data: bytes) -> list:
    return data.decode("utf-8", errors="replace").splitlines()


def diff(home, vault_id: str, backup_id: str, root, rel: str) -> dict:
    """Zeilen-Gegenüberstellung Sicherung → jetzt: [[op, text]], op ist ' ', '-', '+' oder '@' (Abschnitt)."""
    data = info(home, vault_id, backup_id)
    entry = _entry(data, rel)
    old = _saved_bytes(home, vault_id, backup_id, entry)
    p = _current(Path(root), entry["path"])
    new = p.read_bytes() if p is not None else b""
    if len(old) > DIFF_MAX_BYTES or len(new) > DIFF_MAX_BYTES:
        return {"path": entry["path"], "lines": [], "too_large": True, "exists": p is not None}
    lines = []
    for ln in list(difflib.unified_diff(_text(old), _text(new), lineterm="", n=3))[2:]:  # ohne die zwei Kopfzeilen
        if ln.startswith("@@"):
            lines.append(["@", ln])
        else:
            lines.append([ln[:1] or " ", ln[1:]])
    from .worddiff import add_word_ranges
    return {"path": entry["path"], "lines": add_word_ranges(lines), "too_large": False, "exists": p is not None}


def undo(home, vault_id: str, backup_id: str, root, rel: str, expected: str, clock, keep: int = SINGLE_KEEP) -> dict:
    """Zurücknehmen: holt die Datei aus einer Einzelsicherung zurück, aber nur, wenn sie seit dem
    Schreiben unverändert ist (Fingerabdruck). Vorher wird der jetzige Stand gesichert."""
    root = Path(root)
    if not isinstance(expected, str) or not expected:
        raise ValueError("Ungültiger Fingerabdruck.")
    data = info(home, vault_id, backup_id)
    entry = _entry(data, rel)
    p = _current(root, entry["path"])
    if p is None or vw.fingerprint(p) != expected:
        raise vw.WriteConflict("Die Datei wurde seitdem geändert. Nicht zurückgenommen.")
    content = _saved_bytes(home, vault_id, backup_id, entry)
    before = create_single(home, vault_id, root, entry["path"], "vor Zurücknehmen", clock, keep)
    fp = vw.replace_file(root, entry["path"], content, expected)
    return {"fp": fp, "backup": before["id"], "path": entry["path"]}


def restore(home, vault_id: str, backup_id: str, root, expected: dict, clock, keep: int = SINGLE_KEEP) -> dict:
    """Holt Dateien aus einem Stand zurück. expected: {Pfad: Fingerabdruck beim Anzeigen, None = fehlte}.

    Vorher wird der aktuelle Stand dieser Dateien gesichert. Ergebnis je Datei: ok, konflikt oder fehler.
    """
    root = Path(root)
    if not isinstance(expected, dict) or not expected:
        raise ValueError("Keine Dateien gewählt.")
    data = info(home, vault_id, backup_id)
    entries = []
    for rel, fp in expected.items():
        if fp is not None and not isinstance(fp, str):
            raise ValueError("Ungültiger Fingerabdruck.")
        entries.append((_entry(data, rel), fp))  # KeyError: nicht in der Sicherung (z. B. neue Datei)
    before = create_files(home, vault_id, root, [e["path"] for e, _ in entries],
                          f"vor Zurückholen aus {backup_id}", clock, keep)
    results = []
    for entry, fp in entries:
        rel = entry["path"]
        try:
            content = _saved_bytes(home, vault_id, backup_id, entry)
            if fp is None:
                vw.create_file(root, rel, content, known=True)
            else:
                vw.replace_file(root, rel, content, fp)
            results.append({"path": rel, "status": "ok"})
        except (vw.WriteConflict, FileExistsError):
            results.append({"path": rel, "status": "konflikt",
                            "message": "Die Datei wurde inzwischen geändert. Nichts überschrieben."})
        except (ValueError, OSError) as e:
            results.append({"path": rel, "status": "fehler", "message": sentence(e)})
    return {"backup": before["id"], "results": results}
