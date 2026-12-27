"""Skills und MCP-Server, die Claude oder ChatGPT auf diesem Mac kennt, als schlichte Liste in den Einstellungen.

Nur lesen, nur Namen und Beschreibungen. Befehle, Argumente, Adressen und Umgebungsvariablen der MCP-Server werden
nie weitergegeben (dort stehen oft Schlüssel). Quellen bei Claude:
- Skills: <Ordner>/.claude/skills/*/SKILL.md, dasselbe in Unterordnern (höchstens SUB_DEPTH Ebenen tief, ohne
  ausgeschlossene und versteckte Ordner) und ~/.claude/skills/*/SKILL.md. Skill-Ordner dürfen Verknüpfungen sein.
- MCP: <Ordner>/.mcp.json und in Unterordnern, ~/.claude.json (allgemein, für den Ordner und für Ordner darin),
  Konfiguration der Claude-App
Bei ChatGPT dasselbe Bild: Skills in .agents/skills, MCP-Server unter [mcp_servers] in .codex/config.toml, im Ordner, in
Unterordnern und im Benutzerordner. Was jemand auf chatgpt.com verbunden hat, ist von hier aus nicht zu sehen.
Ein Skill, der über Verknüpfungen an mehreren Stellen liegt, erscheint einmal mit allen Herkünften.
"""
import json
import os
import tomllib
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


def _read_toml(p: Path):
    """Die MCP-Server aus einer config.toml, in der Form einer .mcp.json."""
    try:
        if not p.is_file() or p.is_symlink() or p.stat().st_size > JSON_MAX:
            return None
        return {"mcpServers": tomllib.loads(p.read_text(encoding="utf-8", errors="replace")).get("mcp_servers")}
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


def _subfolders(root: Path, exclude, skills_dir: str, servers_file: str) -> list:
    """Unterordner (relativ, ohne die Wurzel), in denen Skills oder MCP-Server eingetragen sind."""
    match = rule_matcher(exclude or [])
    found, seen_dirs = [], 0
    for dirpath, dirnames, _ in os.walk(root, followlinks=False):
        rel = os.path.relpath(dirpath, root)
        rel = "" if rel == "." else Path(rel).as_posix()
        depth = 0 if not rel else rel.count("/") + 1
        seen_dirs += 1
        if rel and any(os.path.exists(os.path.join(dirpath, name)) for name in (skills_dir, servers_file)):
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


def discover(vault_root, home_dir=None, exclude=None, ai: str = "claude") -> list:
    """Skills zuerst, dann MCP-Server, höchstens MAX_ITEMS: [{"kind", "name", "origin", "desc"}]. Gleiche Art und
    gleicher Name aus derselben Datei (oder bei MCP derselben Herkunft) erscheinen einmal. home_dir: Benutzerordner
    (für Tests einstellbar). exclude: Ausschlüsse des Ordners (dort wird nicht gesucht). ai: „claude“ oder „chatgpt“."""
    root = Path(vault_root)
    home = Path(home_dir) if home_dir is not None else Path.home()
    return _merged(_of_chatgpt(root, home, exclude) if ai == "chatgpt" else _of_claude(root, home, exclude))


def _all_skills(root: Path, home: Path, subs: list, folder: str) -> list:
    out = _skills(root / folder, "Dieser Ordner")
    for rel in subs:
        out += _skills(root / rel / folder, "Ordner " + rel)
    return out + _skills(home / folder, "Persönlich")


def _of_chatgpt(root: Path, home: Path, exclude) -> list:
    skills_dir, servers_file = ".agents/skills", ".codex/config.toml"
    subs = _subfolders(root, exclude, skills_dir, servers_file) if root.is_dir() else []
    items = _all_skills(root, home, subs, skills_dir)
    items += _servers(_read_toml(root / servers_file), f"Dieser Ordner ({servers_file})")
    for rel in subs:
        items += _servers(_read_toml(root / rel / servers_file), f"Ordner {rel} ({servers_file})")
    return items + _servers(_read_toml(home / servers_file), "Codex")


def _of_claude(root: Path, home: Path, exclude) -> list:
    subs = _subfolders(root, exclude, ".claude/skills", ".mcp.json") if root.is_dir() else []
    items = _all_skills(root, home, subs, ".claude/skills")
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
    return items + _servers(_read_json(home.joinpath(*DESKTOP_CONFIG)), "Claude-App")


def _merged(items: list) -> list:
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
