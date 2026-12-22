"""Skills und MCP-Server, die Claude auf diesem Mac kennt, als schlichte Liste in den Einstellungen.

Nur lesen, nur Namen und Beschreibungen. Befehle, Argumente, Adressen und Umgebungsvariablen der MCP-Server werden
nie gelesen oder weitergegeben (dort stehen oft Schlüssel). Quellen:
- Skills: <Ordner>/.claude/skills/*/SKILL.md, dasselbe in Unterordnern (höchstens SUB_DEPTH Ebenen tief, ohne
  ausgeschlossene und versteckte Ordner) und ~/.claude/skills/*/SKILL.md. Skill-Ordner dürfen Verknüpfungen sein.
- MCP: <Ordner>/.mcp.json und in Unterordnern, ~/.claude.json (allgemein, für den Ordner und für Ordner darin),
  Konfiguration der Claude-App
Ein Skill, der über Verknüpfungen an mehreren Stellen liegt, erscheint einmal mit allen Herkünften.
"""
import json
import os
import unicodedata
from pathlib import Path

from .note import parse_frontmatter
from .scan import rule_matcher

MAX_ITEMS = 120
HEAD_READ = 16 * 1024
JSON_MAX = 20 * 1024 * 1024  # ~/.claude.json kann groß werden
DESC_MAX = 300
NAME_MAX = 80
SUB_DEPTH = 4
WALK_MAX_DIRS = 5000
SKIP_DIRS = {"node_modules", "__pycache__"}
DESKTOP_CONFIG = ("Library", "Application Support", "Claude", "claude_desktop_config.json")


def _nfc(s) -> str:
    return unicodedata.normalize("NFC", str(s or "")).strip()


def _clean(s, limit: int) -> str:
    s = " ".join(_nfc(s).split())
    return s[:limit - 1] + "…" if len(s) > limit else s


def _read_json(p: Path):
    try:
        if not p.is_file() or p.is_symlink() or p.stat().st_size > JSON_MAX:
            return None
        return json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def _skills(folder: Path, origin: str) -> list:
    out = []
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name.casefold()) if folder.is_dir() else []
    except OSError:
        return out
    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            if not e.is_dir():  # Verknüpfungen auf Skill-Ordner sind erlaubt (nur gelesen)
                continue
            f = Path(e.path) / "SKILL.md"
            if not f.is_file():
                continue
            with open(f, "rb") as fh:
                head = fh.read(HEAD_READ).decode("utf-8", errors="replace")
            real = os.path.realpath(f)
        except OSError:
            continue
        fm, _, _ = parse_frontmatter(head.lstrip("\ufeff"))
        name = _clean(fm.get("name") or e.name, NAME_MAX)
        desc = fm.get("description")
        out.append({"kind": "skill", "name": name, "origin": origin,
                    "desc": _clean(desc if isinstance(desc, str) else "", DESC_MAX), "_real": real})
    return out


def _subfolders(root: Path, exclude) -> list:
    """Unterordner (relativ, ohne die Wurzel), in denen .claude/skills oder .mcp.json liegt."""
    match = rule_matcher(exclude or [])
    found, seen_dirs = [], 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel = os.path.relpath(dirpath, root)
        rel = "" if rel == "." else Path(rel).as_posix()
        depth = 0 if not rel else rel.count("/") + 1
        seen_dirs += 1
        if rel and (".mcp.json" in filenames or os.path.isdir(os.path.join(dirpath, ".claude", "skills"))):
            found.append(rel)
        if depth >= SUB_DEPTH or seen_dirs >= WALK_MAX_DIRS:
            dirnames[:] = []
            continue
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS
                             and not match(f"{rel}/{d}/x" if rel else f"{d}/x"))
    return found


def _servers(data, origin: str) -> list:
    """Nur die Namen unter „mcpServers“ und die Art (stdio/http/sse), sonst nichts."""
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers"), dict):
        return []
    out = []
    for name, cfg in sorted(data["mcpServers"].items(), key=lambda kv: str(kv[0]).casefold()):
        if not isinstance(name, str) or not name.strip():
            continue
        kind = cfg.get("type") if isinstance(cfg, dict) else None
        if kind not in ("stdio", "http", "sse"):
            kind = "http" if isinstance(cfg, dict) and "url" in cfg else "stdio"
        out.append({"kind": "mcp", "name": _clean(name, NAME_MAX), "origin": origin, "desc": kind})
    return out


def discover(vault_root, home_dir=None, exclude=None) -> list:
    """Skills zuerst, dann MCP-Server, höchstens MAX_ITEMS: [{"kind", "name", "origin", "desc"}]. Gleiche Art und
    gleicher Name aus derselben Datei (oder bei MCP derselben Herkunft) erscheinen einmal. home_dir: Benutzerordner
    (für Tests einstellbar). exclude: Ausschlüsse des Ordners (dort wird nicht gesucht)."""
    root = Path(vault_root)
    home = Path(home_dir) if home_dir is not None else Path.home()
    subs = _subfolders(root, exclude) if root.is_dir() else []
    items = []
    items += _skills(root / ".claude" / "skills", "Dieser Ordner")
    for rel in subs:
        items += _skills(root / rel / ".claude" / "skills", "Ordner " + rel)
    items += _skills(home / ".claude" / "skills", "Persönlich")
    items += _servers(_read_json(root / ".mcp.json"), "Dieser Ordner (.mcp.json)")
    for rel in subs:
        items += _servers(_read_json(root / rel / ".mcp.json"), f"Ordner {rel} (.mcp.json)")
    cfg = _read_json(home / ".claude.json")
    items += _servers(cfg, "Claude Code")
    if isinstance(cfg, dict) and isinstance(cfg.get("projects"), dict):
        try:
            key = str(root.resolve())
        except OSError:
            key = str(root)
        items += _servers(cfg["projects"].get(key), "Claude Code (dieser Ordner)")
        for pkey in sorted(k for k in cfg["projects"] if isinstance(k, str)):
            if pkey.startswith(key.rstrip("/") + "/"):
                rel = _nfc(pkey[len(key.rstrip("/")) + 1:])
                items += _servers(cfg["projects"][pkey], f"Claude Code (Ordner {rel})")
    items += _servers(_read_json(home.joinpath(*DESKTOP_CONFIG)), "Claude-App")
    index, out = {}, []
    for it in items:
        real = it.pop("_real", None)
        k = (it["kind"], it["name"].casefold(), real or it["origin"])
        if k in index:
            prev = index[k]
            if it["origin"] not in prev["origin"].split(" · "):
                prev["origin"] += " · " + it["origin"]
            continue
        index[k] = it
        out.append(it)
    return out[:MAX_ITEMS]
