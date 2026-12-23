"""Einlesen steuern: einen Ordner nie zweimal zugleich lesen, Fortschritt zeigen, danach PDF-Text nachziehen.

`gen` ändert sich mit jedem Einlesen, auch über einen Neustart hinweg. Die Oberfläche vergleicht ihn und holt sich
nur dann Neues. Dazu: nachsehen, ob ein Ordner da ist, ohne an einem abgehängten Netzlaufwerk hängen zu bleiben.
"""
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import asdict
from pathlib import Path

from . import config, pdftext
from .indexer import run_index
from .laufwerk import DriveGone, EmptyFolder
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
_known: dict = {}       # Fingerabdruck des letzten Einlesens, solange es geklappt hat
_hollow: set = set()    # Ordner, die plötzlich leer waren
_pdfs: dict = {}        # (App-Daten, Ordner) → [Faden, noch einmal?]


def progress(home, vault_id: str) -> dict:
    """{"running", "done", "total", "gen"}; gen ist leer, solange seit dem Start nichts eingelesen wurde."""
    key = (str(home), vault_id)
    with _guard:
        done, total = _progress.get(key, (0, 0))
        return {"running": key in _running, "done": done, "total": total,
                "gen": f"{_start}-{_count[key]}" if key in _count else ""}


def known(home, vault_id: str) -> "str | None":
    """Fingerabdruck der Dateien beim letzten Einlesen. None, wenn das schiefging oder seit dem Start noch nicht war."""
    with _guard:
        return _known.get((str(home), vault_id))


def reindex(home, vault_id: str, write: bool = True):
    """Liest den Ordner ein und liefert den Bericht. Läuft das schon, kommt None und es läuft danach noch einmal.
    Fällt das Laufwerk dabei weg, kommt DriveGone, und alles bleibt, wie es beim letzten Mal war.
    write=False: Es wird nichts in den Ordner geschrieben."""
    path = str(config.get_vault(home, vault_id).path)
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
            report = asdict(run_index(home, vault_id, progress=step, write=write))
            signature = report.pop("signature")
            config.write_json(config.vault_data_dir(home, vault_id) / "report.json", report)
            with _guard:
                _count[key] = _count.get(key, 0) + 1
                _known[key] = signature
                _hollow.discard(path)
                if key not in _again:
                    break
                _again.discard(key)
    except BaseException as e:
        with _guard:
            _known.pop(key, None)
            if isinstance(e, EmptyFolder):
                _hollow.add(path)
        raise
    finally:
        with _guard:
            _running.discard(key)
            _again.discard(key)
    _pdf_later(home, vault_id)
    return report


def _logged(home, vault_id: str, what: str, job) -> bool:
    """Führt job() aus. Fehler landen im Protokoll, und der Ordner wird bei Gelegenheit neu eingelesen."""
    try:
        job()
        return True
    except DriveGone as e:
        log.warning("%s von %s abgebrochen: %s", what, vault_id, e)
    except Exception:  # noqa: BLE001
        log.exception("%s von %s fehlgeschlagen", what, vault_id)
    with _guard:
        _known.pop((str(home), vault_id), None)
    return False


def later(home, vault_id: str) -> threading.Thread:
    """Einlesen im Hintergrund."""
    t = threading.Thread(target=_logged, args=(home, vault_id, "Einlesen", lambda: reindex(home, vault_id)), daemon=True,
                         name=THREAD)
    t.start()
    return t


def read_in(home, vault_id: str, write: bool = True) -> bool:
    """Liest einen Ordner ein, wenn er da ist und das nicht schon läuft."""
    try:
        path = config.get_vault(home, vault_id).path
    except KeyError:
        return False
    if progress(home, vault_id)["running"] or not reachable(path):
        return False
    return _logged(home, vault_id, "Einlesen", lambda: reindex(home, vault_id, write))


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
        _known.pop(key, None)


# --- Text aus PDFs und Bildern --------------------------------------------------------------------------------
def _pdf_later(home, vault_id: str) -> None:
    """Liest PDF-Text im Hintergrund nach (nur mit Hülle), je Ordner in höchstens einem Faden."""
    runner = PDF_RUNNER or pdftext.default_runner()
    if runner is None:
        return
    key = (str(home), vault_id)

    def run():
        while True:
            _logged(home, vault_id, "PDF-Text", lambda: _pdf_once(home, vault_id, runner))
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
def _is_there(path: str) -> bool:
    """Ein Einhängepunkt ohne sein Laufwerk ist ein leerer Ordner. Der zählt erst wieder, wenn etwas darin liegt."""
    return os.path.isdir(path) and (path not in _hollow or bool(os.listdir(path)))


class Reachable:
    """Fragt nebenher nach und wartet nur kurz. Fragt schon jemand, warten die anderen den Rest der Zeit mit.
    Hängt die Nachfrage länger, gilt der Ordner als weg, bis sie zurückkommt."""

    def __init__(self, timeout: float = 1.5, is_dir=_is_there):
        self.timeout, self.is_dir = timeout, is_dir
        self.asking: dict = {}   # Pfad → (Faden, [Antwort], bis wann gewartet wird)
        self.lock = threading.Lock()

    def check(self, path) -> bool:
        path = str(path)
        with self.lock:
            if path not in self.asking:
                found: list = []
                asker = threading.Thread(target=lambda: found.append(self.is_dir(path)), daemon=True)
                self.asking[path] = (asker, found, time.monotonic() + self.timeout)
                asker.start()
            thread, answer, until = self.asking[path]
        thread.join(max(0, until - time.monotonic()))
        if thread.is_alive():
            return False
        with self.lock:
            if self.asking.get(path, (None,))[0] is thread:
                del self.asking[path]
        return bool(answer and answer[0])


reachable = Reachable().check
