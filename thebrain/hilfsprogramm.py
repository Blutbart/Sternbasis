#!/usr/bin/env -S python3 -I
"""Was am Mac die App selbst erledigt, auf der NAS als eigenes Programm: Text aus PDFs und Bildern, dazu der Papierkorb.

    hilfsprogramm.py --pdf-text <Datei>                       → {"pages": [Text je Seite]}
    hilfsprogramm.py --pdf-text <Datei> --ocr [--ocr-max N]   → {"pages": […], "ocr": [Seitennummern ab 1]}
    hilfsprogramm.py --image-text <Datei>                     → {"text": "…"}
    hilfsprogramm.py --trash <Datei>                          → {"ok": true, "trashed": "…"} oder {"ok": false, "error": "…"}

Antworten und Rückgabewerte sind dieselben wie in mac/Sources/main.swift, der Kern merkt keinen Unterschied. Es braucht
pdfinfo, pdftotext, pdftoppm (Paket poppler-utils) und tesseract mit deutscher Sprache. Alles bleibt auf der NAS.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PAGES_MAX, PAGES_READ = 2000, 500
EMPTY_CHARS = 20            # Seite mit weniger Zeichen gilt als leer (Scan)
DPI, PIXELS_MAX = 300, 4000  # Tesseract liest bei 300 Punkten je Zoll am besten. Die lange Kante bleibt begrenzt.
AT_ONCE = 4                 # so viele Seiten zugleich
PATIENCE = 100              # Sekunden für einen einzelnen Schritt
FROM = "Woher die Dateien stammen.txt"


class Problem(Exception):
    """Der Satz geht als „error“ an den Kern."""


def _run(*cmd) -> subprocess.CompletedProcess:
    # Je Seite ein Rechenkern: Tesseract bremst sich sonst selbst aus, wenn mehrere Seiten zugleich laufen.
    # Fremde PDFs und Bilder gehen durch diese Programme. Den Schlüssel für Claude sollen sie nicht in die Hand bekommen.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "TESSDATA_PREFIX") if k in os.environ} | {"OMP_THREAD_LIMIT": "1", "LC_ALL": "C.UTF-8"}
    try:
        return subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=PATIENCE, env=env)
    except subprocess.TimeoutExpired:
        raise Problem("Zeitlimit beim Auslesen") from None
    except OSError as e:
        raise Problem(f"{cmd[0]} fehlt: {e.strerror}") from None


def _facts(path: str) -> tuple:
    """(Zahl der Seiten, {Seite: lange Kante in Punkt})"""
    r = _run("pdfinfo", "-f", "1", "-l", str(PAGES_READ), path)
    if r.returncode:
        raise Problem("PDF ist verschlüsselt" if b"password" in r.stderr.lower() else "PDF nicht lesbar")
    text = r.stdout.decode("utf-8", errors="replace")
    count = re.search(r"^Pages:\s+(\d+)", text, re.M)
    if not count:
        raise Problem("PDF nicht lesbar")
    edges = {int(n): max(float(w), float(h)) for n, w, h in re.findall(r"^Page\s+(\d+) size:\s+([\d.]+) x ([\d.]+)", text, re.M)}
    return int(count[1]), edges


def _recognize(picture: str) -> str:
    """--psm 1 erkennt auch, wie herum das Blatt liegt."""
    r = _run("tesseract", picture, "stdout", "-l", "deu+eng", "--psm", "1")
    if r.returncode:
        raise Problem("Texterkennung fehlgeschlagen")
    return r.stdout.decode("utf-8", errors="replace").replace("\f", "").strip()


def pdf_text(path: str, ocr: bool = False, ocr_max: int = 50) -> dict:
    count, edges = _facts(path)
    if count > PAGES_MAX:
        raise Problem("zu viele Seiten")
    count = min(count, PAGES_READ)
    r = _run("pdftotext", "-enc", "UTF-8", "-l", str(count), path, "-")
    if r.returncode not in (0, 3):   # 3: Das Dokument lässt sich lesen, aber nicht kopieren. Dann bleibt die Texterkennung.
        raise Problem("PDF nicht lesbar")
    pages = r.stdout.decode("utf-8", errors="replace").split("\f")
    pages = [(pages[i] if i < len(pages) else "").strip() for i in range(count)]
    if not ocr:
        return {"pages": pages}
    empty = [n for n, text in enumerate(pages, 1) if len("".join(text.split())) < EMPTY_CHARS][:ocr_max]

    def look(n: int) -> str:
        dpi = max(1, int(min(DPI, PIXELS_MAX / (max(edges.get(n, 842.0), 1.0) / 72))))
        base = os.path.join(folder, f"s{n}")
        if _run("pdftoppm", "-gray", "-r", str(dpi), "-f", str(n), "-l", str(n), "-singlefile", path, base).returncode:
            raise Problem("Seite nicht darstellbar")
        try:
            return _recognize(base + ".pgm")
        finally:
            os.unlink(base + ".pgm")

    with tempfile.TemporaryDirectory(prefix="thebrain-") as folder, ThreadPoolExecutor(AT_ONCE) as pool:
        for n, text in zip(empty, pool.map(look, empty)):
            pages[n - 1] = text or pages[n - 1]
    return {"pages": pages, "ocr": empty}


def image_text(path: str) -> dict:
    return {"text": _recognize(path)}


def _checksum(path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def to_trash(path: str, trash: str) -> dict:
    """Kopiert die Datei in den Papierkorb, liest die Kopie zur Probe und entfernt erst dann die Datei selbst. Verschieben
    ginge nicht: Der Papierkorb liegt in einem anderen Ordner der NAS, für den Container ist das ein anderes Laufwerk."""
    folder, before = Path(trash), os.lstat(path)
    if not trash or not folder.is_absolute() or not folder.is_dir():
        raise Problem("Auf der NAS ist kein Papierkorb eingerichtet.")
    if not stat.S_ISREG(before.st_mode):
        raise Problem("Nur einzelne Dateien, keine Ordner oder Verknüpfungen")
    name, n = Path(path), 1
    while True:
        goal = folder / (name.name if n == 1 else f"{name.stem} {n}{name.suffix}")
        try:
            out = open(goal, "xb")
            break
        except FileExistsError:
            n += 1
    try:
        with out, open(path, "rb") as source:
            shutil.copyfileobj(source, out, 1024 * 1024)
            out.flush()
            os.fsync(out.fileno())
        os.utime(goal, ns=(before.st_atime_ns, before.st_mtime_ns))
        now = os.lstat(path)
        if (now.st_ino, now.st_size, now.st_mtime_ns) != (before.st_ino, before.st_size, before.st_mtime_ns):
            raise Problem("Die Datei wurde inzwischen geändert.")
        if _checksum(goal) != _checksum(path):
            raise Problem("Die Kopie im Papierkorb ist nicht vollständig.")
        os.unlink(path)
    except BaseException:
        goal.unlink(missing_ok=True)
        raise
    try:
        with open(folder / FROM, "a", encoding="utf-8") as notes:
            notes.write(f"{time.strftime('%d.%m.%Y %H:%M')}  {goal.name}  aus  {path}\n")
    except OSError:     # die Datei liegt sicher im Papierkorb, nur die Notiz fehlt
        pass
    return {"ok": True, "trashed": str(goal)}


def main(args: list) -> int:
    trash = args[:1] == ["--trash"]
    try:
        if len(args) < 2 or args[0] not in ("--trash", "--image-text", "--pdf-text"):
            raise Problem("Datei fehlt")
        path = os.path.abspath(args[1])     # so fängt kein Dateiname mit „-“ an
        if trash:
            answer = to_trash(path, os.environ.get("THEBRAIN_PAPIERKORB", ""))
        elif args[0] == "--image-text":
            answer = image_text(path)
        else:
            most = args[args.index("--ocr-max") + 1:][:1] if "--ocr-max" in args else []
            answer = pdf_text(path, "--ocr" in args, int(most[0]) if most and most[0].isdigit() else 50)
        code = 0
    except (Problem, OSError) as e:
        text = str(e) if isinstance(e, Problem) else e.strerror or "Datei nicht lesbar"
        answer, code = {"ok": False, "error": text} if trash else {"error": text}, 1
    print(json.dumps(answer, ensure_ascii=False), flush=True)
    return code


if __name__ == "__main__":
    os.nice(10)     # wer gerade liest oder fragt, geht vor
    sys.exit(main(sys.argv[1:]))
