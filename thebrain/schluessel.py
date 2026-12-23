"""Wie alt ist der Schlüssel, mit dem sich Claude Code auf der NAS anmeldet?

„claude setup-token“ erzeugt einen Schlüssel, der ein Jahr gilt. Er steht nur in der .env auf der NAS und kommt als
CLAUDE_CODE_OAUTH_TOKEN in den Container. Wann er abläuft, verrät er nicht. Deshalb merkt sich die App den Tag, an dem sie
ihn zum ersten Mal sah, und daneben eine Prüfsumme, um einen neuen zu erkennen. Der Schlüssel selbst wird nie gespeichert.
"""
import hashlib
import json
import os
from datetime import date, timedelta
from pathlib import Path

from .config import write_json

VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
VALID = timedelta(days=365)
REMIND = timedelta(days=30)     # so lange vorher erinnert die App


def status(home, today: date, env=None) -> dict:
    """{"da", "seit", "bis", "bald"}. bald: Es ist Zeit für einen neuen."""
    token = (os.environ if env is None else env).get(VARIABLE, "").strip()
    if not token:
        return {"da": False, "seit": "", "bis": "", "bald": False}
    file, mark = Path(home) / "schluessel.json", hashlib.sha256(token.encode("utf-8")).hexdigest()
    try:
        known = json.loads(file.read_text(encoding="utf-8"))
        since = min(today, date.fromisoformat(known["seit"])) if known["pruefsumme"] == mark else None
    except (OSError, ValueError, KeyError, TypeError):
        since = None
    if since is None:
        since = today
        try:
            write_json(file, {"pruefsumme": mark, "seit": since.isoformat()}, private=True)
        except OSError:     # dann eben beim nächsten Mal
            pass
    until = since + VALID
    return {"da": True, "seit": since.isoformat(), "bis": until.isoformat(), "bald": today >= until - REMIND}
