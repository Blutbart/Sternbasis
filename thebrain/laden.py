"""Lädt die Programme der KIs, geprüft gegen hier festgeschriebene Prüfsummen: Codex von OpenAI, auf der NAS auch Claude Code.

Beide gehören nicht in ein öffentliches Abbild. Sie kommen beim ersten Bedarf aus den offiziellen Paketen der Hersteller.
Die Fassungen sind die, mit denen die Sperren in claude_code.py und codex.py geprüft sind. Eine neue kommt mit einer neuen
Version von Sternbasis, von allein aktualisiert sich hier nichts (DISABLE_UPDATES im Dockerfile, Schalter in codex.py).
Am Mac lädt die App nur Codex. Claude Code hat dort jeder selbst eingerichtet.

Neue Fassung eintragen: „npm view @anthropic-ai/claude-code-linux-x64@<Version> dist.integrity“ und
„npm view @openai/codex@<Version>-linux-x64 dist.integrity“, dasselbe für die übrigen Rechner.
"""
import base64
import hashlib
import http.client
import json
import logging
import os
import platform
import shutil
import tarfile
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from . import config, ort

log = logging.getLogger("thebrain")
SIZE_MAX = 1024 * 1024 * 1024
PIECE = 1024 * 1024
LOOK = 3                    # Sekunden zwischen zwei Blicken, welche KI gewünscht ist
AGAIN = (60, 600, 3600)     # Sekunden bis zum nächsten Versuch
WHOLE = "fertig.json"


def here() -> str:
    """Dieser Rechner, zum Beispiel „darwin-arm64“."""
    return f"{platform.system()}-{platform.machine()}".lower()


@dataclass
class Program:
    title: str
    folder: str             # in den App-Daten
    version: str
    url: str
    packages: dict          # Rechner → (Name im Paketverzeichnis, SHA-512 des Pakets in Base64, Ordner im Paket)
    files: dict             # Dateiname hier → Pfad im Paket; die erste ist das Programm selbst
    problem: str = ""       # Satz für die Einstellungen, solange es nicht da ist
    share: "int | None" = None      # so viel Prozent sind geladen, None = es lädt gerade nicht

    def place(self, home) -> Path:
        return Path(home) / self.folder / self.version / next(iter(self.files))

    def ready(self, home) -> bool:
        """Ist es ganz da? Fiel beim Einrichten der Strom aus, liegt vielleicht nur ein Rest da."""
        folder = self.place(home).parent
        try:
            data = json.loads((folder / WHOLE).read_text(encoding="utf-8"))
            sizes = data["dateien"] if "dateien" in data else {next(iter(self.files)): data["groesse"]}      # 1.3.0 und älter
            return all((folder / name).stat().st_size == sizes[name] for name in self.files)
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def load(self, home, machine: str = "", fetch=urllib.request.urlopen) -> Path:
        """Lädt das Programm, wenn es noch fehlt, und liefert den Pfad. Ältere Fassungen fallen danach weg."""
        goal = self.place(home).parent
        if not self.ready(home):
            machine = machine or here()
            if machine not in self.packages:
                raise OSError(f"Für diesen Rechner ({machine}) gibt es hier kein {self.title}.")
            name, digest, inside = self.packages[machine]
            packed, fresh = goal.parent / "laden.tgz", goal.parent / "neu"
            shutil.rmtree(fresh, ignore_errors=True)
            fresh.mkdir(parents=True)
            try:
                self._download(self.url.format(name, self.version), packed, digest, fetch)
                with tarfile.open(packed) as archive:
                    sizes = {file: _unpack(archive, path.format(inside), fresh / file) for file, path in self.files.items()}
                shutil.rmtree(goal, ignore_errors=True)
                os.rename(fresh, goal)
                config.write_json(goal / WHOLE, {"dateien": sizes})
            finally:
                self.share = None
                packed.unlink(missing_ok=True)
                shutil.rmtree(fresh, ignore_errors=True)
        for old in goal.parent.iterdir():
            if old != goal and old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
        return self.place(home)

    def _download(self, url: str, goal: Path, digest: str, fetch) -> None:
        total, found, self.share = 0, hashlib.sha512(), 0
        with fetch(url, timeout=60) as source, open(goal, "wb") as out:
            length = getattr(source, "length", None) or 0
            while piece := source.read(PIECE):
                total += len(piece)
                if total > SIZE_MAX:
                    raise OSError("Das Paket ist viel zu groß.")
                found.update(piece)
                out.write(piece)
                self.share = min(99, total * 100 // length) if length else 0
        if base64.b64encode(found.digest()).decode("ascii") != digest:
            raise OSError("Die Prüfsumme stimmt nicht. Es wurde nichts eingerichtet.")

    def state(self, home) -> dict:
        """Für die Einstellungen: {"da", "version", "anteil", "problem"}."""
        return {"da": self.ready(home), "version": self.version, "anteil": self.share, "problem": self.problem}


def _unpack(archive: tarfile.TarFile, inside: str, goal: Path) -> int:
    """Holt genau eine Datei aus dem Paket und liefert ihre Größe."""
    member = archive.getmember(inside)
    if not member.isreg() or member.size > SIZE_MAX:
        raise OSError("Das Paket ist anders aufgebaut als erwartet.")
    with open(goal, "wb") as out:
        shutil.copyfileobj(archive.extractfile(member), out, PIECE)
        out.flush()
        os.fsync(out.fileno())
    os.chmod(goal, 0o755)
    return goal.stat().st_size


CLAUDE = Program("Claude Code", "claude", "2.1.355", "https://registry.npmjs.org/@anthropic-ai/claude-code-{0}/-/claude-code-{0}-{1}.tgz", {
    "linux-x86_64": ("linux-x64", "CSrXimA9mQr3AwlocgHq2Z0lIgEx23ISql434RXyrbVCVShcg5UWKJc0whjK9r5rrqsnTHjNV8lUPGOm6u+tjQ==", ""),
    "linux-aarch64": ("linux-arm64", "gNPofWp8akdE9/EkbIW+KE+Ib1lLcmmFZ0DatuU1LU4JxlPlVY8omN4Oxq/JfhqzUgCao64spdrxzQCP3jqxag==", ""),
}, {"claude": "package/claude"})

CODEX = Program("Codex", "codex/programm", "0.180.0", "https://registry.npmjs.org/@openai/codex/-/codex-{1}-{0}.tgz", {
    "darwin-arm64": ("darwin-arm64", "19IG8fNGmwNPqdkP9EusfDJKCP1iexr+WqpgUMSBD5fSstK25p4G+g4w43G1Mlu286PI+nFEDWyA1bjVSTxAJA==", "aarch64-apple-darwin"),
    "linux-x86_64": ("linux-x64", "J4NDVus5omTCK+onN+a8KFUcXmP2ddc3FB/FPikrGQfIU5eJyMZ/5gu5bvp49+9pbbvx2YwO6VDMqmT+arcyQg==", "x86_64-unknown-linux-musl"),
    "linux-aarch64": ("linux-arm64", "8biBqj5XLrjfB1PKB5/WlZjKUGhQ8koRBVi5CIRwg97ZXlcd039vizJ3gOfr/3z/0sUaI+9Rx8GVEtS+fsQ5sA==", "aarch64-unknown-linux-musl"),
}, {"codex": "package/vendor/{0}/bin/codex", "codex-code-mode-host": "package/vendor/{0}/bin/codex-code-mode-host"})


def keep(home, done: threading.Event, wanted, fetch=urllib.request.urlopen, machine: str = "") -> None:
    """Hält das Programm der gewählten KI bereit, bis `done`. wanted() nennt es, None = es gibt nichts zu laden. Klappt es
    nicht, versucht er es weiter. Bis dahin geht alles außer Fragen und Pflege."""
    whole, failed, again = None, None, 0.0      # was zuletzt fertig war, was nicht ging, in wie vielen Sekunden der nächste Versuch kommt
    tries = 0
    while not done.is_set():
        program = wanted()
        if program is not failed:
            failed, tries, again = None, 0, 0.0
        if program is not None and program is not whole and again <= 0:
            program.problem = ort.wording("Die App lädt es gerade.", "Der Container lädt es gerade, das dauert ein paar Minuten.")
            try:
                log.info("%s %s liegt bereit: %s", program.title, program.version, program.load(home, machine, fetch))
                program.problem, whole, failed = "", program, None
            except (OSError, http.client.HTTPException, tarfile.TarError, KeyError, EOFError) as e:
                who, again_who = ort.wording("Die App", "Der Container"), ort.wording("Sie", "Er")
                if offline := isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError):
                    program.problem = f"{who} erreicht {urlsplit(program.url).hostname} gerade nicht. {again_who} versucht es jede Minute wieder."
                else:
                    program.problem = f"{who} konnte es nicht laden: {str(e).rstrip('.')}. {again_who} versucht es weiter."
                if not (offline and failed is program):     # ohne Netz stünde sonst jede Minute dasselbe im Protokoll
                    log.error("%s ließ sich nicht laden: %s", program.title, e)
                # Ohne Verbindung kostet ein Versuch nichts. Alles andere hat vielleicht schon hundert Megabyte geladen.
                failed, again = program, AGAIN[0 if offline else min(tries, len(AGAIN) - 1)]
                tries += not offline
        done.wait(LOOK)
        again -= LOOK
