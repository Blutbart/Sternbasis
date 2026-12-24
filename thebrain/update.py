"""Hinweis auf neue Versionen: fragt höchstens einmal am Tag die neueste Freigabe bei GitHub ab.

Ohne Anmeldung (das Repo ist öffentlich). Die App lädt und installiert nichts selbst, sie zeigt nur einen
Hinweis mit Link zur Release-Seite. Abschaltbar. Fehler (kein Netz, unerwartete Antwort) bleiben still.
Zustand in app_home/update.json (eigene Datei, damit die Oberfläche ihn nicht überschreibt).
"""
import json
import os
import re
import tempfile
from pathlib import Path

API_URL = "https://api.github.com/repos/Blutbart/Sternbasis/releases/latest"
RELEASES_PAGE = "https://github.com/Blutbart/Sternbasis/releases"
INTERVAL = 24 * 60 * 60
TIMEOUT = 10
_VERSION = re.compile(r"^v?(\d{1,4})(?:\.(\d{1,4}))?(?:\.(\d{1,4}))?$")


def parse_version(s):
    if not isinstance(s, str):
        return None
    m = _VERSION.match(s.strip())
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups())


def _clean_version(s) -> str:
    v = parse_version(s)
    return ".".join(map(str, v)) if v else ""


def _file(home) -> Path:
    return Path(home) / "update.json"


def _load(home) -> dict:
    try:
        data = json.loads(_file(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    last = data.get("last_check")
    return {
        "enabled": data["enabled"] if isinstance(data.get("enabled"), bool) else True,
        "last_check": float(last) if isinstance(last, (int, float)) and not isinstance(last, bool) else None,
        "latest": _clean_version(data.get("latest")),
        "url": data["url"] if _url_ok(data.get("url")) else RELEASES_PAGE,
        "skipped": _clean_version(data.get("skipped")),
    }


def _save(home, data: dict) -> None:
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=home, prefix=".update-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, sort_keys=True, indent=1)
        os.replace(tmp, _file(home))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _url_ok(url) -> bool:
    return isinstance(url, str) and url.startswith(RELEASES_PAGE + "/") and len(url) < 300 \
        and not re.search(r"[\s\"'<>]", url)


def default_fetch(version: str):
    """Abruf über urllib (Zeitlimit 10 s). Liefert die JSON-Antwort."""
    import urllib.request
    def fetch(url):
        req = urllib.request.Request(url, headers={"User-Agent": f"TheBrain/{version}",
                                                   "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read(256 * 1024).decode("utf-8"))
    return fetch


def _result(data: dict, current: str) -> dict:
    latest = data["latest"]
    newer = bool(latest) and parse_version(latest) > (parse_version(current) or (0, 0, 0))
    available = data["enabled"] and newer and latest != data["skipped"]
    return {"available": available, "version": latest if newer else "", "url": data["url"],
            "enabled": data["enabled"], "skipped": data["skipped"], "current": current}


def check(home, current: str, fetch, clock) -> dict:
    """Prüft (höchstens einmal je 24 h) auf eine neuere Version. clock() liefert Sekunden (Epoche)."""
    data = _load(home)
    if not data["enabled"]:
        return _result(data, current)
    now = clock()
    last = data["last_check"]
    if last is None or not 0 <= now - last < INTERVAL:
        data["last_check"] = now
        try:
            rel = fetch(API_URL)
            tag = _clean_version(rel.get("tag_name")) if isinstance(rel, dict) else ""
            if tag:
                data["latest"] = tag
                data["url"] = rel.get("html_url") if _url_ok(rel.get("html_url")) else RELEASES_PAGE
        except Exception:  # kein Netz, Zeitlimit, kaputte Antwort: still
            pass
        try:
            _save(home, data)
        except OSError:
            pass
    return _result(data, current)


def settings(home, body) -> dict:
    """{"enabled": bool} schaltet die Prüfung; {"skip": "0.6.0"} überspringt diese Version."""
    data = _load(home)
    if not isinstance(body, dict):
        raise ValueError("Ungültige Anfrage.")
    if "enabled" in body:
        if not isinstance(body["enabled"], bool):
            raise ValueError("Nach Updates suchen: nur an oder aus.")
        data["enabled"] = body["enabled"]
    if "skip" in body:
        v = _clean_version(body["skip"]) if body["skip"] else ""
        if body["skip"] and not v:
            raise ValueError("Ungültige Version.")
        data["skipped"] = v
    _save(home, data)
    return data
