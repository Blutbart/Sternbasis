"""Holt Claude Code auf die NAS, geprüft gegen eine hier festgeschriebene Prüfsumme.

Claude Code gehört nicht in ein öffentliches Abbild, darum lädt der Container es beim ersten Start selbst, aus dem
offiziellen Paket von Anthropic. VERSION ist die, mit der die Sperren in claude_code.py geprüft sind. Eine neue kommt mit
einer neuen Version von Sternbasis, von allein aktualisiert sich hier nichts (DISABLE_UPDATES im Dockerfile).

Neue Version eintragen: „npm view @anthropic-ai/claude-code-linux-x64@<Version> dist.integrity“, dasselbe für arm64.
"""
import base64
import hashlib
import json
import logging
import os
import platform
import shutil
import tarfile
import threading
import urllib.request
from pathlib import Path

from . import config

log = logging.getLogger("thebrain")
VERSION = "2.1.355"
PACKAGES = {
    "x86_64": ("linux-x64", "CSrXimA9mQr3AwlocgHq2Z0lIgEx23ISql434RXyrbVCVShcg5UWKJc0whjK9r5rrqsnTHjNV8lUPGOm6u+tjQ=="),
    "aarch64": ("linux-arm64", "gNPofWp8akdE9/EkbIW+KE+Ib1lLcmmFZ0DatuU1LU4JxlPlVY8omN4Oxq/JfhqzUgCao64spdrxzQCP3jqxag=="),
}
URL = "https://registry.npmjs.org/@anthropic-ai/claude-code-{0}/-/claude-code-{0}-{1}.tgz"
INSIDE = "package/claude"
SIZE_MAX = 1024 * 1024 * 1024
PIECE = 1024 * 1024
AGAIN = (60, 600, 3600)     # Sekunden bis zum nächsten Versuch
problem = ""                # Satz für die Einstellungen, solange es nicht geklappt hat


def place(home) -> Path:
    return Path(home) / "claude" / VERSION / "claude"


def load(home, machine: str = "", fetch=urllib.request.urlopen) -> Path:
    """Lädt Claude Code, wenn es noch fehlt, und liefert den Pfad. Ältere Fassungen fallen danach weg."""
    goal = place(home)
    if not _whole(goal):
        machine = machine or platform.machine()
        if machine not in PACKAGES:
            raise OSError(f"Für diesen Prozessor ({machine}) gibt es hier kein Claude Code.")
        name, wanted = PACKAGES[machine]
        base = goal.parent.parent
        packed, fresh = base / "laden.tgz", base / "neu"
        shutil.rmtree(fresh, ignore_errors=True)
        fresh.mkdir(parents=True)
        try:
            _download(URL.format(name, VERSION), packed, wanted, fetch)
            with tarfile.open(packed) as archive, open(fresh / "claude", "wb") as out:
                member = archive.getmember(INSIDE)
                if not member.isreg() or member.size > SIZE_MAX:
                    raise OSError("Das Paket ist anders aufgebaut als erwartet.")
                shutil.copyfileobj(archive.extractfile(member), out, PIECE)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(fresh / "claude", 0o755)
            shutil.rmtree(goal.parent, ignore_errors=True)
            os.rename(fresh, goal.parent)
            config.write_json(goal.with_name("fertig.json"), {"groesse": goal.stat().st_size})
        finally:
            packed.unlink(missing_ok=True)
            shutil.rmtree(fresh, ignore_errors=True)
    for old in goal.parent.parent.iterdir():
        if old != goal.parent and old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
    return goal


def _whole(goal: Path) -> bool:
    """Fiel beim ersten Start der Strom aus, liegt vielleicht nur ein Rest da."""
    try:
        return goal.stat().st_size == json.loads(goal.with_name("fertig.json").read_text(encoding="utf-8"))["groesse"]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _download(url: str, goal: Path, wanted: str, fetch) -> None:
    total, found = 0, hashlib.sha512()
    with fetch(url, timeout=60) as source, open(goal, "wb") as out:
        while piece := source.read(PIECE):
            total += len(piece)
            if total > SIZE_MAX:
                raise OSError("Das Paket ist viel zu groß.")
            found.update(piece)
            out.write(piece)
    if base64.b64encode(found.digest()).decode("ascii") != wanted:
        raise OSError("Die Prüfsumme stimmt nicht. Es wurde nichts eingerichtet.")


def keep(home, done: threading.Event, fetch=urllib.request.urlopen) -> None:
    """Versucht es, bis es geklappt hat. Bis dahin geht alles außer Fragen und Pflege."""
    global problem
    tries = 0
    problem = "Der Container lädt es gerade, das dauert ein paar Minuten."
    while not done.is_set():
        try:
            log.info("Claude Code %s liegt bereit: %s", VERSION, load(home, fetch=fetch))
            problem = ""
            return
        except (OSError, tarfile.TarError, KeyError, EOFError) as e:
            log.error("Claude Code ließ sich nicht laden: %s", e)
            problem = f"Der Container konnte es nicht laden: {str(e).rstrip('.')}. Er versucht es weiter."
        done.wait(AGAIN[min(tries, len(AGAIN) - 1)])
        tries += 1
