"""Automatisches Neu-Einlesen: erkennt Dateiänderungen in den Ordnern, ohne Inhalte zu lesen.

Der Kern fragt in festen Abständen nur Verzeichnisse und Dateiangaben (Größe, Änderungszeit) ab. Eingelesen wird, wenn
sie anders sind als beim letzten gelungenen Einlesen und eine Runde lang Ruhe ist (so wird eine Datei, die gerade
geschrieben wird, nicht halb eingelesen). Ging das Einlesen schief, etwa weil die NAS weggefallen ist, wird es wiederholt.
"""
import logging
import threading
import time
from pathlib import Path
from typing import Callable

from . import ort
from .config import effective_exclude, get_vault, load_registry
from .scan import scan_vault

INTERVAL = 4.0
PAUSE_MAX = 120.0   # auch über eine langsame Verbindung wird spätestens so oft nachgesehen
RETRY_MAX = 600.0   # so lange wartet die App höchstens, bis sie ein misslungenes Einlesen wiederholt
GONE = "fehlt"
log = logging.getLogger("thebrain")


def signature(root: Path, exclude, extra=()) -> str:
    """Fingerabdruck des Ordners (scan.ScanResult.signature) oder GONE, wenn er nicht (ganz) zu lesen ist."""
    try:
        return scan_vault(Path(root), exclude, extra_exclude_files=extra).signature()
    except OSError:
        return GONE


class Watcher:
    """Beobachtet einen Ordner. read(Kennung) liest ihn ein, known(Kennung) ist sein Fingerabdruck beim letzten Einlesen
    oder None, wenn das schiefging oder noch nicht war."""

    def __init__(self, home: Path, vault_id: str, read: Callable, known: Callable, sig=None, now=time.monotonic):
        self.home, self.vault_id = Path(home), vault_id
        self.read, self.known, self.sig, self.now = read, known, sig or signature, now
        self.seen = None        # Fingerabdruck beim letzten Blick
        self.look = 0.0         # So viele Sekunden hat er gedauert
        self.tries, self.wait_until = 0, 0.0

    def tick(self) -> bool:
        """Sieht einmal nach. True, wenn dabei eingelesen wurde. KeyError, wenn der Ordner nicht mehr eingebunden ist."""
        try:
            v = get_vault(self.home, self.vault_id)
        except ValueError:      # Liste der Ordner beschädigt, die Oberfläche zeigt das an
            return False
        known = self.known(v.id)
        if known is not None and not v.watch:
            return False
        start = self.now()
        sig = self.sig(Path(v.path), effective_exclude(v), [v.catalog_path] if v.catalog_path else [])
        self.look = self.now() - start
        first, changed = self.seen is None, sig != self.seen
        self.seen = sig
        if changed:
            self.tries, self.wait_until = 0, 0.0
        if sig in (GONE, known) or changed and not (first and known is None) or self.now() < self.wait_until:
            return False
        self.read(v.id)
        if self.known(v.id) is not None:
            self.tries = 0
            return True
        self.tries += 1
        self.wait_until = self.now() + min(RETRY_MAX, INTERVAL * 2 ** self.tries)
        return False


def pause(seconds: float) -> float:
    """Wartezeit bis zum nächsten Blick: das Zehnfache dessen, was der letzte gedauert hat (schont eine NAS). Läuft der
    Kern auf der NAS, liegt mehr dazwischen, sonst schliefen ihre Platten nie."""
    usual = ort.interval(INTERVAL)
    return max(usual, min(PAUSE_MAX, 10 * seconds))


def run(watcher: Watcher, stop: threading.Event) -> None:
    """Beobachtet einen Ordner, bis er nicht mehr eingebunden ist."""
    wait = 0.0
    while not stop.wait(wait):
        try:
            if watcher.tick():
                log.info("Ordner %s eingelesen", watcher.vault_id)
        except KeyError:
            return
        except Exception:  # noqa: BLE001 – der Wächter läuft weiter
            log.exception("Fehler beim Prüfen auf Dateiänderungen in %s", watcher.vault_id)
        wait = pause(watcher.look)


def follow(home, read: Callable, known: Callable, stop: threading.Event) -> None:
    """Beobachtet alle eingebundenen Ordner, jeden in einem eigenen Faden. So hält eine NAS, die nicht antwortet, die
    anderen nicht auf."""
    threads, problem = {}, ""
    while True:
        try:
            ids = [v.id for v in load_registry(home)]
        except ValueError as e:
            ids = []
            if str(e) != problem:
                problem = str(e)
                log.error("%s", e)
        for vid in ids:
            if vid not in threads or not threads[vid].is_alive():
                watcher = Watcher(home, vid, read, known)
                threads[vid] = threading.Thread(target=run, args=(watcher, stop), daemon=True, name=f"thebrain-ordner-{vid}")
                threads[vid].start()
        if stop.wait(INTERVAL):
            return
