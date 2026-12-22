"""Hilfsfunktionen für Tests."""
from datetime import datetime, timedelta
from pathlib import Path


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
