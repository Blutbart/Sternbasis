"""Katalog INDEX.md: einzige Datei, die das Einlesen im Ordner schreibt."""
import os
import tempfile
from pathlib import Path

MARKER = "<!-- Automatisch erzeugt von Sternbasis. Nicht von Hand bearbeiten, wird bei jedem Lauf neu geschrieben. -->"
FORMER = "<!-- Automatisch erzeugt von The Brain 2.0."  # so hieß die App bis Version 1.1, ihre Übersichten werden weitergeführt


class CatalogConflict(Exception):
    pass


def render_catalog(graph: dict, top_n: int) -> str:
    st = graph["stats"]
    lines = [
        MARKER,
        "",
        f"# Katalog: {graph['vault']['name']}",
        "",
        f"{st['notes']} Seiten · {st['edges']} Verweise · {st['broken']} kaputte Verweise · {st['clusters']} Cluster",
    ]
    by_cluster: dict = {}
    for n in graph["nodes"]:
        by_cluster.setdefault(n["cluster"], []).append(n)
    for c in sorted(graph["clusters"], key=lambda c: c["id"]):
        top = sorted(by_cluster.get(c["id"], []), key=lambda n: (-n["in"], n["id"]))[:max(top_n, 0)]
        lines += ["", f"## {c['label']}", "", f"`{c['id']}` · {c['count']} Seiten", ""]
        lines += [f"- [[{n['id']}|{n['title']}]] – {n['in']} Verweise" for n in top]
    return "\n".join(lines) + "\n"


def write_catalog(root: Path, rel_path: str, content: str) -> str:
    rel = Path(rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise CatalogConflict(
            f"Der Katalogpfad {rel_path} liegt nicht im eingebundenen Ordner. Erlaubt sind nur relative Pfade ohne „..“."
        )
    target = Path(root) / rel
    if target.is_symlink():
        raise CatalogConflict(f"Am Katalogpfad {rel_path} liegt eine Verknüpfung. Sie wird nicht überschrieben.")
    if target.exists():
        try:
            existing = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            existing = None
        if existing is None or not existing.startswith((MARKER, FORMER)):
            raise CatalogConflict(
                f"Die Datei {rel_path} existiert schon und stammt nicht von Sternbasis. "
                "Sie wird nicht überschrieben. Bitte umbenennen oder einen anderen Katalogpfad wählen."
            )
        if existing == content:
            return "unveraendert"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".katalog-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return "geschrieben"
