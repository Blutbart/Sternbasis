"""Vorschläge: Die App zeigt erst Vorher und Nachher und schreibt nur auf Klick.

- Ein Vorschlag besteht aus einer oder mehreren Dateien (Change) und liegt höchstens 30 Minuten im Speicher.
  Die Oberfläche schickt beim Übernehmen nur seine Kennung, nie den Text.
- Vor dem Schreiben prüft die App alle Dateien: Hat sich eine seit dem Zeigen geändert, bleibt alles, wie es ist.
- Vorhandene Dateien werden vorher in einem Zug gesichert.
- Dazu Hilfen, die mehrere Bausteine brauchen: Regeln zum Ordner einer Seite, Gegenüberstellung.
"""
import difflib
import secrets
import threading
from pathlib import Path
from typing import NamedTuple

from . import backup
from . import vaultwrite as vw
from .worddiff import add_word_ranges

PROPOSAL_TTL = 30 * 60
PROPOSALS_MAX = 50
RULES_MAX = 20 * 1024
RULE_FILES = ("AGENTS.md", "CLAUDE.md")
BOM = b"\xef\xbb\xbf"


class ProposalError(Exception):
    """Ungültige Antwort von Claude oder ungültige Eingabe. Es wurde nichts geändert."""


class ProposalGone(Exception):
    """Der Vorschlag ist abgelaufen, schon übernommen oder unbekannt."""


class Change(NamedTuple):
    rel: str          # Pfad ab dem eingebundenen Ordner
    expected: "str | None"  # Fingerabdruck beim Zeigen, None = Datei wird neu angelegt
    new: bytes


# --- Lesen ------------------------------------------------------------------------------------------
def read(root, rel: str) -> tuple:
    """(Inhalt, Fingerabdruck) einer vorhandenen Datei im eingebundenen Ordner."""
    p = vw.target(Path(root), rel)
    if not p.is_file() or p.is_symlink():
        raise vw.WriteConflict(f"„{rel}“ gibt es nicht (mehr).")
    return p.read_bytes(), vw.fingerprint(p)


def decode(raw: bytes) -> tuple:
    """(BOM oder leer, Text)."""
    bom = BOM if raw.startswith(BOM) else b""
    try:
        return bom, raw[len(bom):].decode("utf-8")
    except UnicodeDecodeError:
        raise ProposalError("Die Seite ist nicht in UTF-8 gespeichert.") from None


def header_lines(lines: list) -> int:
    """Zahl der Zeilen des Kopfbereichs (mit beiden ---), 0 ohne Kopf."""
    if lines and lines[0].rstrip() == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip() in ("---", "..."):
                return i + 1
    return 0


def rules_for(root, rel: str) -> list:
    """Nächstgelegene AGENTS.md und CLAUDE.md vom Ordner der Seite aufwärts: [(Pfad, Text)].
    Eine CLAUDE.md, die nur auf die AGENTS.md verweist, wird übergangen."""
    root = Path(root)
    parts = vw.check_rel(rel).split("/")[:-1]
    out = []
    for name in RULE_FILES:
        for k in range(len(parts), -1, -1):
            path = "/".join([*parts[:k], name])
            try:
                p = vw.target(root, path)
                if not p.is_file() or p.is_symlink():
                    continue
                with open(p, "rb") as f:
                    text = f.read(RULES_MAX).decode("utf-8", errors="replace")
            except (ValueError, OSError):
                continue
            if text.lstrip("\ufeff").strip() != "@AGENTS.md":
                out.append((path, text))
            break
    return out


# --- Zeigen -----------------------------------------------------------------------------------------
def diff_lines(old: bytes, new: bytes) -> list:
    """Gegenüberstellung: [[Zeichen, Text]], Zeichen ' ', '-', '+' oder '@'; geänderte Zeilenpaare bekommen
    die geänderten Wörter als drittes Element."""
    a, b = (x.decode("utf-8", errors="replace").splitlines() for x in (old, new))
    out = []
    for ln in difflib.unified_diff(a, b, lineterm="", n=3):
        if not ln.startswith(("---", "+++")) or len(out):
            out.append(["@", ln] if ln.startswith("@@") else [ln[:1] or " ", ln[1:]])
    return add_word_ranges(out)


def show(root, changes: list) -> list:
    """Was sich je Datei ändern würde: [{"path", "new", "diff"}]."""
    out = []
    for c in changes:
        old = read(root, c.rel)[0] if c.expected is not None else b""
        out.append({"path": c.rel, "new": c.expected is None, "diff": diff_lines(old, c.new)})
    return out


# --- Merken und Übernehmen ----------------------------------------------------------------------------
_proposals: dict = {}
_lock = threading.Lock()


def _expire(now) -> None:
    for pid in [k for k, p in _proposals.items() if not -60 <= (now - p["created"]).total_seconds() <= PROPOSAL_TTL]:
        del _proposals[pid]
    while len(_proposals) > PROPOSALS_MAX:
        del _proposals[min(_proposals, key=lambda k: _proposals[k]["created"])]


def remember(vault_id: str, changes: list, reason: str, now, info=None) -> str:
    """Merkt sich einen Vorschlag und liefert seine Kennung. `reason` steht später an der Sicherung, `info` kommt
    beim Übernehmen als „meta“ zurück."""
    pid = secrets.token_hex(12)
    with _lock:
        _expire(now)
        _proposals[pid] = {"vault": vault_id, "changes": list(changes), "reason": reason, "created": now,
                           "meta": dict(info or {})}
    return pid


def meta(pid, now) -> dict:
    """Was beim Merken mitgegeben wurde (leer, wenn der Vorschlag weg ist)."""
    with _lock:
        _expire(now)
        p = _proposals.get(pid) if isinstance(pid, str) else None
        return dict(p["meta"]) if p else {}


def cancel(pid) -> None:
    with _lock:
        _proposals.pop(pid, None)


def forget_all() -> None:
    with _lock:
        _proposals.clear()


def _check(root: Path, c: Change) -> None:
    if c.expected is None:
        p = vw.target(root, c.rel)
        if p.exists() or p.is_symlink():
            raise vw.WriteConflict(f"„{c.rel}“ gibt es inzwischen. Nichts geschrieben.")
    elif read(root, c.rel)[1] != c.expected:
        raise vw.WriteConflict(f"„{c.rel}“ wurde inzwischen geändert. Nichts geschrieben.")


def accept(home, vault_id: str, root, pid, clock) -> dict:
    """Übernimmt einen Vorschlag: alles prüfen, sichern, schreiben. Danach gilt er als verbraucht."""
    root = Path(root)
    now = clock()
    with _lock:
        _expire(now)
        p = _proposals.get(pid) if isinstance(pid, str) else None
        if p is None or p["vault"] != vault_id:
            raise ProposalGone("Der Vorschlag ist abgelaufen. Bitte noch einmal anzeigen lassen.")
    for c in p["changes"]:
        _check(root, c)
    old = [c.rel for c in p["changes"] if c.expected is not None]
    saved = backup.create_files(home, vault_id, root, old, p["reason"], clock)["id"] if old else ""
    files = []
    for c in p["changes"]:
        if c.expected is None:
            fp = vw.fingerprint(vw.create_file(root, c.rel, c.new))
        else:
            fp = vw.replace_file(root, c.rel, c.new, c.expected)
        files.append({"path": c.rel, "fp": fp})
    cancel(pid)
    return {"backup": saved, "files": files, "meta": p["meta"]}
