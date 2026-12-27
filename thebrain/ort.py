"""Wo läuft dieser Kern: in der Mac-App oder in einem Container auf der NAS?

Die Mac-App setzt nichts. Der Container (nas/compose.yml) setzt:
- THEBRAIN_ORT=nas
- THEBRAIN_NAMEN: Namen der NAS im Heimnetz, mit Komma getrennt, zum Beispiel „nas.fritz.box“
- THEBRAIN_ADRESSE: ihre Adresse im Heimnetz. Von innen sieht der Container nur seine eigene.
- THEBRAIN_ABSTAND: so viele Sekunden liegen mindestens zwischen zwei Blicken auf geänderte Dateien
- THEBRAIN_CLAUDE: vollständiger Pfad zu Claude Code (für ChatGPT holt die App ihr Programm selbst, siehe laden.py)
- THEBRAIN_PAPIERKORB: Ordner für gelöschte Dateien, so wie der Container ihn sieht
- THEBRAIN_PAPIERKORB_NAS: derselbe Ordner, so wie er auf der NAS heißt. Nur zum Anzeigen.
"""
import os
import re

TRASH_NOTES = "Woher die Dateien stammen.txt"     # so heißt die Liste auch in hilfsprogramm.py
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


def trash():
    """{"ort", "dateien", "groesse"} des Papierkorbs oder None. Er leert sich nie von selbst, darum zeigt ihn die Oberfläche."""
    folder = os.environ.get("THEBRAIN_PAPIERKORB", "")
    if not os.path.isabs(folder) or not os.path.isdir(folder):
        return None
    with os.scandir(folder) as found:
        sizes = [f.stat(follow_symlinks=False).st_size for f in found if f.is_file(follow_symlinks=False) and f.name != TRASH_NOTES]
    return {"ort": os.environ.get("THEBRAIN_PAPIERKORB_NAS", "") or folder, "dateien": len(sizes), "groesse": sum(sizes)}


def interval(usual: float) -> float:
    """Mindestabstand zwischen zwei Blicken auf die Dateien, höchstens zehn Minuten."""
    text = os.environ.get("THEBRAIN_ABSTAND", "")
    return min(600.0, max(usual, float(text))) if re.fullmatch(r"\d{1,4}", text) else usual
