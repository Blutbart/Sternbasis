"""Hilfsfunktionen für Tests."""
import builtins
import errno
import io
import os
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock


def make_vault(root: Path, files: dict) -> Path:
    """Legt Dateien unter root an (Unterordner automatisch)."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    return root


class Clock:
    """Feste Uhr: steht, bis der Test sie weiterstellt."""

    def __init__(self, t=datetime(2030, 1, 6, 9, 0, 0)):
        self.t = t

    def __call__(self):
        return self.t

    def forward(self, **kw):
        self.t += timedelta(**kw)
        return self.t


def pdf_helper(*pages, calls=None):
    """Ersatz für das Hilfsprogramm der Mac-Hülle: Jedes PDF hat diese Seiten."""
    def run(path, mode="pdf"):
        if calls is not None:
            calls.append((Path(path).name, mode))
        return {"pdf": list(pages), "ocr": {"pages": list(pages), "ocr": []}, "image": ""}[mode]
    return run


class Drive:
    """Ein Netzlaufwerk, das wegfallen kann. Ab dann scheitert jeder Zugriff unter root mit dem gewählten Fehler, so wie bei
    einer abgerissenen Verbindung. only: nur Pfade, für die only(Pfad) gilt (eine einzelne defekte Datei)."""
    CALLS = ((os, "stat"), (os, "lstat"), (os, "scandir"), (os, "listdir"), (os, "open"), (os, "access"), (os, "mkdir"),
             (os, "link"), (os, "rename"), (os, "replace"), (os, "unlink"), (os, "utime"), (io, "open"), (builtins, "open"))

    def __init__(self, case, root):
        # Auf dem Mac ist der Ordner für Temporäres ein Verweis, die App kennt den aufgelösten Pfad.
        self.roots, self.calls = {os.fspath(root), os.path.realpath(root)}, []   # calls: (Name, Pfad) der Zugriffe darin
        self.back()
        for owner, name in self.CALLS:
            patch = mock.patch.object(owner, name, self._watched(name, getattr(owner, name)))
            patch.start()
            case.addCleanup(patch.stop)

    def drop(self, after: int = 0, error: int = errno.EIO, only=None, times: "int | None" = None, call: str = "") -> None:
        """after: So viele Zugriffe gehen noch gut. times: So oft scheitert es, danach geht es wieder. call: nur dieser Zugriff."""
        self.good, self.error, self.only, self.bad, self.call = after, error, only, times, call

    def back(self) -> None:
        self.good, self.error, self.only, self.bad, self.call = 0, None, None, None, ""

    def _watched(self, name, real):
        def call(path, *args, **kw):
            text = os.fspath(path) if isinstance(path, (str, os.PathLike)) else ""
            if any(text == root or text.startswith(root + os.sep) for root in self.roots):
                self.calls.append((name, text))
                if self.error is not None and self.call in ("", name) and (self.only is None or self.only(text)):
                    if self.good > 0:
                        self.good -= 1
                    elif self.bad != 0:
                        self.bad = None if self.bad is None else self.bad - 1
                        if name == "access":
                            return False
                        raise OSError(self.error, os.strerror(self.error), text)
            return real(path, *args, **kw)
        return call


NAS = {"THEBRAIN_ORT": "nas", "THEBRAIN_NAMEN": "nas.fritz.box, NAS", "THEBRAIN_ADRESSE": "192.168.1.5", "THEBRAIN_ABSTAND": "60"}


def on_nas(test, **more):
    """Bis zum Ende des Tests läuft der Kern „auf der NAS“."""
    patch = mock.patch.dict("os.environ", {**NAS, **more})
    patch.start()
    test.addCleanup(patch.stop)
