"""Wo läuft dieser Kern: in der Mac-App oder in einem Container auf der NAS?

Die Mac-App setzt nichts. Der Container (nas/compose.yml) setzt:
- THEBRAIN_ORT=nas
- THEBRAIN_NAMEN: Namen der NAS im Heimnetz, mit Komma getrennt, zum Beispiel „nas.fritz.box“
- THEBRAIN_ADRESSE: ihre Adresse im Heimnetz. Von innen sieht der Container nur seine eigene.
- THEBRAIN_ABSTAND: so viele Sekunden liegen mindestens zwischen zwei Blicken auf geänderte Dateien
- THEBRAIN_CLAUDE: vollständiger Pfad zu Claude Code
"""
import os
import re

_NAME = re.compile(r"[a-z0-9-]{1,63}(\.[a-z0-9-]{1,63})*")


def on_nas() -> bool:
    return os.environ.get("THEBRAIN_ORT") == "nas"


def wording(mac: str, nas: str) -> str:
    """Der Satz, der hier stimmt."""
    return nas if on_nas() else mac


def names() -> list:
    """Namen, unter denen die NAS im Heimnetz zu finden ist. Was kein Rechnername sein kann, zählt nicht."""
    found = (n.strip().lower() for n in os.environ.get("THEBRAIN_NAMEN", "").split(","))
    return [n for n in dict.fromkeys(found) if _NAME.fullmatch(n)]


def address() -> str:
    return os.environ.get("THEBRAIN_ADRESSE", "").strip()


def interval(usual: float) -> float:
    """Mindestabstand zwischen zwei Blicken auf die Dateien, höchstens zehn Minuten."""
    text = os.environ.get("THEBRAIN_ABSTAND", "")
    return min(600.0, max(usual, float(text))) if re.fullmatch(r"\d{1,4}", text) else usual
