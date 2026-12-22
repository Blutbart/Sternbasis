"""Einlesen steuern: einen Ordner nie zweimal zugleich lesen, Fortschritt zeigen, danach PDF-Text nachziehen.

`gen` ändert sich mit jedem Einlesen, auch über einen Neustart hinweg. Die Oberfläche vergleicht ihn und holt sich
nur dann Neues. Dazu: nachsehen, ob ein Ordner da ist, ohne an einem abgehängten Netzlaufwerk hängen zu bleiben.
"""
import json
import logging
import os
import secrets
import threading
from dataclasses import asdict
from pathlib import Path

from . import config, pdftext
from .indexer import run_index
from .store import asset_paths

log = logging.getLogger("thebrain")
PDF_RUNNER = None      # für Tests ersetzbar; None = Hülle aus THEBRAIN_PDF_HELPER
THREAD = "thebrain-einlesen"

_start = secrets.token_hex(3)
_guard = threading.Lock()
_running: set = set()   # (App-Daten, Ordner)
_again: set = set()     # Während des Einlesens kam ein neuer Wunsch
_progress: dict = {}
_count: dict = {}
_pdfs: dict = {}        # (App-Daten, Ordner) → [Faden, noch einmal?]


def progress(home, vault_id: str) -> dict:
    """{"running", "done", "total", "gen"}; gen ist leer, solange seit dem Start nichts eingelesen wurde."""
    key = (str(home), vault_id)
    with _guard:
        done, total = _progress.get(key, (0, 0))
        return {"running": key in _running, "done": done, "total": total,
                "gen": f"{_start}-{_count[key]}" if key in _count else ""}


def reindex(home, vault_id: str):
    """Liest den Ordner ein und liefert den Bericht. Läuft das schon, kommt None und es läuft danach noch einmal."""
    config.get_vault(home, vault_id)
    key = (str(home), vault_id)

    def step(done: int, total: int) -> None:
        with _guard:
            _progress[key] = (done, total)

    with _guard:
        if key in _running:
            _again.add(key)
            return None
        _running.add(key)
        _progress[key] = (0, _progress.get(key, (0, 0))[1])
    try:
        while True:
            report = asdict(run_index(home, vault_id, progress=step))
            config.write_json(config.vault_data_dir(home, vault_id) / "report.json", report)
            with _guard:
                _count[key] = _count.get(key, 0) + 1
                if key not in _again:
                    break
                _again.discard(key)
    finally:
        with _guard:
            _running.discard(key)
            _again.discard(key)
    _pdf_later(home, vault_id)
    return report


def later(home, vault_id: str) -> threading.Thread:
    """Einlesen im Hintergrund, Fehler landen im Protokoll."""
    def run():
        try:
            reindex(home, vault_id)
        except Exception:  # noqa: BLE001
            log.exception("Einlesen von %s fehlgeschlagen", vault_id)
    t = threading.Thread(target=run, daemon=True, name=THREAD)
    t.start()
    return t


def report(home, vault_id: str):
    """Bericht des letzten Einlesens oder None."""
    try:
        return json.loads((Path(home) / "vaults" / vault_id / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def forget(home, vault_id: str) -> None:
    """Der Ordner ist nicht mehr eingebunden."""
    pdftext.remove(home, vault_id)
    key = (str(home), vault_id)
    with _guard:
        _progress.pop(key, None)
        _count.pop(key, None)


# --- Text aus PDFs und Bildern --------------------------------------------------------------------------------
def _pdf_later(home, vault_id: str) -> None:
    """Liest PDF-Text im Hintergrund nach (nur mit Hülle), je Ordner in höchstens einem Faden."""
    runner = PDF_RUNNER or pdftext.default_runner()
    if runner is None:
        return
    key = (str(home), vault_id)

    def run():
        while True:
            try:
                _pdf_once(home, vault_id, runner)
            except Exception:  # noqa: BLE001
                log.exception("PDF-Text für %s fehlgeschlagen", vault_id)
            with _guard:
                if not _pdfs[key][1]:
                    del _pdfs[key]
                    return
                _pdfs[key][1] = False

    with _guard:
        if key in _pdfs:
            _pdfs[key][1] = True
            return
        t = threading.Thread(target=run, daemon=True, name=THREAD + "-pdf")
        _pdfs[key] = [t, False]
    t.start()


def _pdf_once(home, vault_id: str, runner) -> None:
    v = config.get_vault(home, vault_id)
    if not (v.pdf_search or v.ocr):
        return
    assets = asset_paths(Path(home) / "vaults" / vault_id / "index.sqlite", 10**6)
    pdfs = [p for p in assets if p.lower().endswith(".pdf")] if v.pdf_search else []
    images = [p for p in assets if p.lower().endswith(pdftext.IMAGE_EXT)]
    pdftext.update(home, vault_id, Path(v.path), pdfs, runner, ocr=v.ocr, image_paths=images)


def wait_for_pdfs(timeout: float) -> None:
    """Wartet, bis kein PDF-Text mehr gelesen wird (für Tests)."""
    with _guard:
        threads = [t for t, _ in _pdfs.values()]
    for t in threads:
        t.join(timeout)


# --- Ist der Ordner da? ----------------------------------------------------------------------------------------
class Reachable:
    """Fragt nebenher nach und wartet nur kurz. Solange die letzte Nachfrage hängt, gilt der Ordner als weg."""

    def __init__(self, timeout: float = 1.5, is_dir=os.path.isdir):
        self.timeout, self.is_dir = timeout, is_dir
        self.asking: dict = {}   # Pfad → (Faden, [Antwort])
        self.lock = threading.Lock()

    def check(self, path) -> bool:
        path = str(path)
        with self.lock:
            thread, answer = self.asking.get(path, (None, None))
            if thread is None:
                answer = []
                thread = threading.Thread(target=lambda: answer.append(self.is_dir(path)), daemon=True)
                self.asking[path] = (thread, answer)
                thread.start()
                wait = self.timeout
            else:
                wait = 0
        thread.join(wait)
        if thread.is_alive():
            return False
        with self.lock:
            if self.asking.get(path, (None,))[0] is thread:
                del self.asking[path]
        return bool(answer and answer[0])


reachable = Reachable().check
