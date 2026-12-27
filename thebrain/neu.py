"""„Neues Brain“: alles in einem Schritt anlegen, erst zeigen, dann auf Klick schreiben.

Ein Brain ist ein Ordner mit `raw/` (Originale) und `wiki/` (Wissen: Startseite, Index, Log, Arbeitsregeln), dazu
AGENTS.md mit den Regeln und eine CLAUDE.md, die nur darauf verweist. Mehr Ordner gibt die App nicht vor.

Wohin: in einen eingebundenen Ordner oder an einen eigenen Ort, der danach eingebunden wird. Ein vorhandener Ordner
wird nur ergänzt, nie überschrieben. Im obersten Ordner kommt der Wegweiser dazu, damit die KI die Regeln beim
Start findet.
"""
import os
import re
import unicodedata
from pathlib import Path

from . import config, rules, vorlagen, vorschlag
from . import vaultwrite as vw

NAME_MAX = 80
PURPOSE_MAX = 300
AREAS_MAX = 12
RESERVED = ("quellen", "archiv")
_BAD_NAME = re.compile(r"[/\\:\x00-\x1f\x7f]")
KEY = "neu"   # Vorschläge für einen Ordner, der noch nicht eingebunden ist


def check_areas(names) -> list:
    """[(Name, Ordnername)] ohne Doppelte."""
    if not isinstance(names, (list, tuple)) or not all(isinstance(n, str) for n in names):
        raise ValueError("Bereiche bitte als Liste von Namen angeben.")
    out = {}
    for name in names:
        name = " ".join(unicodedata.normalize("NFC", name).split())
        if not name:
            continue
        slug = config.slugify(name, "")
        if not slug or len(name) > NAME_MAX:
            raise ValueError(f"Aus dem Bereich „{name[:40]}“ lässt sich kein Ordnername bilden.")
        if slug not in RESERVED:
            out.setdefault(slug, name)
    if len(out) > AREAS_MAX:
        raise ValueError(f"Höchstens {AREAS_MAX} Bereiche. Weitere legt die KI bei Bedarf selbst an.")
    return [(name, slug) for slug, name in out.items()]


def _check_name(name, what="Name") -> str:
    name = " ".join(unicodedata.normalize("NFC", name).split()) if isinstance(name, str) else ""
    if not name or len(name) > NAME_MAX or _BAD_NAME.search(name) or name.startswith("."):
        raise ValueError(f"{what}: 1 bis {NAME_MAX} Zeichen, ohne „/“ und nicht mit einem Punkt am Anfang.")
    return name


def _inside(path: str, parent: str) -> bool:
    return path == parent or path.startswith(parent.rstrip(os.sep) + os.sep)


def _place(home, params: dict) -> tuple:
    """(eingebundener Ordner oder None, Wurzel, Pfad des Brains darin, Name)."""
    vaults = config.load_registry(home)
    raw_name, path = params.get("name") or "", params.get("path")
    if path:
        folder = Path(path).expanduser() if isinstance(path, str) else Path("")
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError("Diesen Ordner gibt es nicht.")
        folder = folder.resolve()
        name = _check_name(raw_name) if raw_name.strip() else _check_name(folder.name)
        full = folder / name if raw_name.strip() else folder
        host = next((v for v in vaults if _inside(str(full), v.path)), None)
        if host:
            rel = Path(full).relative_to(host.path).as_posix()
            return host, Path(host.path), "" if rel == "." else vw.check_rel(rel), name
        if any(_inside(v.path, str(full)) for v in vaults):
            raise ValueError("In diesem Ordner liegt schon ein eingebundener Ordner. Bitte einen anderen wählen.")
        return (None, folder, vw.check_rel(name), name) if raw_name.strip() else (None, folder, "", name)
    if not params.get("vault"):
        raise ValueError("Bitte wählen, wo das Brain liegen soll.")
    try:
        v = config.get_vault(home, params["vault"])
    except KeyError:
        raise ValueError("Diesen Ordner gibt es in der App nicht (mehr).") from None
    name = _check_name(raw_name)
    parent = params.get("folder") or ""
    if parent:
        parent = vw.check_folder(parent)
        if not vw.target(Path(v.path), parent).is_dir():
            raise ValueError(f"Den Ordner „{parent}“ gibt es nicht.")
    return v, Path(v.path), vw.check_rel(f"{parent}/{name}" if parent else name), name


def preview(home, params, brains: list, today, clock) -> dict:
    """params: vault und folder oder path, dazu name, purpose, kind, areas. brains: vorhandene Brains im Ordner.
    Liefert {id, files, folder, exists, outside}; id ist None, wenn nichts fehlt."""
    if not isinstance(params, dict):
        raise ValueError("Ungültige Anfrage.")
    v, root, rel, name = _place(home, params)
    if not root.is_dir():
        raise ValueError("Der Ordner ist gerade nicht erreichbar.")
    kind = params.get("kind") or "allgemein"
    if kind not in vorlagen.KINDS:
        raise ValueError("Unbekannte Art.")
    purpose = params.get("purpose") or ""
    purpose = " ".join(purpose.split()) if isinstance(purpose, str) else ""
    if len(purpose) > PURPOSE_MAX:
        raise ValueError(f"Der Zweck darf höchstens {PURPOSE_MAX} Zeichen haben.")
    areas = check_areas(params.get("areas") or [])
    folder = config.on_disk(root / rel) if rel else root
    if folder.exists() and not folder.is_dir():
        raise ValueError(f"„{name}“ gibt es schon und ist kein Ordner.")
    join = lambda f: f"{rel}/{f}" if rel else f
    day = today.isoformat()
    files = {f"wiki/{page}.md": vorlagen.core_page(page, name, purpose, areas, day) for page in vorlagen.CORE_PAGES}
    if not (folder / "CLAUDE.md").is_file() or (folder / "AGENTS.md").is_file():  # sonst stehen eigene Regeln darin
        files = {"AGENTS.md": vorlagen.agents(name, purpose, areas, kind), "CLAUDE.md": vorlagen.IMPORT + "\n", **files}
    changes = [vorschlag.Change(join(f), None, text.encode("utf-8")) for f, text in files.items()
               if not vw.target(root, join(f)).exists()]
    if v and rel:
        me = {"rel": rel, "name": name, "purpose": purpose}
        changes += rules.fixes(root, rel, ["wegweiser"], [*(b for b in brains if b["rel"] != rel), me], v.name)
    raw_missing = not (folder / "raw").is_dir()
    meta = {"root": str(root), "rel": rel, "vault": v.id if v else "", "name": name}
    pid = None
    if changes or raw_missing:
        pid = vorschlag.remember(v.id if v else KEY, changes, f"vor „{name}“", clock(), meta)
    return {"id": pid, "files": vorschlag.show(root, changes), "folder": str(folder), "exists": folder.is_dir(),
            "outside": vorlagen.outside(str(folder), name, purpose)}


def create(home, pid, clock) -> dict:
    """Legt an, was die Vorschau gezeigt hat: {"vault", "rel", "folder", "files"}."""
    meta = vorschlag.meta(pid, clock())
    if not meta or "root" not in meta:
        raise vorschlag.ProposalGone("Die Vorschau ist abgelaufen. Bitte noch einmal anzeigen lassen.")
    root, rel = Path(meta["root"]), meta["rel"]
    res = vorschlag.accept(home, meta["vault"] or KEY, root, pid, clock)
    vw.make_dirs(root, f"{rel}/raw" if rel else "raw")
    folder = config.on_disk(root / rel) if rel else root
    if meta["vault"]:
        return {"vault": meta["vault"], "rel": rel, "folder": str(folder), "files": res["files"]}
    v = config.add_vault(home, folder, _free_name(home, meta["name"]))
    return {"vault": v.id, "rel": "", "folder": str(folder), "files": res["files"]}


def _free_name(home, name: str) -> str:
    """Name, dessen Kennung noch frei ist (zwei Brains dürfen gleich heißen)."""
    taken = {v.id for v in config.load_registry(home)}
    n = 1
    while config.slugify(name if n == 1 else f"{name} {n}") in taken:
        n += 1
    return name if n == 1 else f"{name} {n}"
