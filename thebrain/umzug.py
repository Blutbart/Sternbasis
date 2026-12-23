"""Umzug auf die NAS: eine Kopie der App-Daten, in der die Ordner so heißen wie im Container.
Aufruf am Mac: python3 -m thebrain umzug ZIEL [--ordner /Volumes=/brains] [--ohne-sicherungen]

Das Original wird nur gelesen. Die Kopie entsteht unter anderem Namen und bekommt ihren richtigen erst, wenn sie ganz da
ist. Mit kommt, was sich nicht neu gewinnen lässt: Ordnerliste, Einstellungen, Wochenpläne, Läufe, Fragen, Sicherungen und
erkannte Texte. Zugänge bleiben hier: Mac, iPhone und iPad werden auf der NAS neu gekoppelt. Dort startet nichts von
allein, bis ein Mac auf die NAS umschaltet (pflege.rest), sonst liefe der Wochenlauf doppelt.
"""
import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from . import config, leitung

FOLDERS = ("/Volumes=/brains",)
TAKE = ("fragen.json", "laeufe", "pdftext", "pflege.json", "settings.json", "sicherungen", "ui-state.json",
        "vaults", "vaults.json")
OF_THE_MAC = ("claude_path", "claude_found")            # in settings.json: Wege, die es nur am Mac gibt
READ_AGAIN = ("index.sqlite", "report.json")            # in vaults/: entsteht beim ersten Einlesen neu


class MoveError(ValueError):
    """Der Umzug geht so nicht, mit Satz für den Menschen."""


def table(rules) -> list:
    """[(Anfang am Mac, Anfang im Container)] aus „VON=NACH“."""
    out = []
    for rule in rules:
        here, sep, there = rule.partition("=")
        if not sep or not here.startswith("/") or not there.startswith("/"):
            raise MoveError(f"„{rule}“ verstehe ich nicht. So sieht es richtig aus: /Volumes/Notizen=/brains/Notizen")
        out.append((here.rstrip("/") or "/", there.rstrip("/") or "/"))
    return out


def move(home, goal, rules=FOLDERS, backups: bool = True) -> dict:
    """Legt die Kopie an. Liefert {"ordner": [(Name, Pfad im Container)], "dateien": Anzahl, "hier": [was hier bleibt]}."""
    home, goal, places = Path(home), Path(goal).expanduser().absolute(), table(rules)
    take = [name for name in TAKE if backups or name != "sicherungen"]
    vaults = config.load_registry(home)
    if not vaults:
        raise MoveError(f"In {home} ist kein Ordner eingebunden. Es gibt nichts umzuziehen.")
    paths = {v.id: leitung.translate(v.path, places) for v in vaults}
    lost = [v.path for v in vaults if not paths[v.id]]
    if lost:
        raise MoveError(f"Für {', '.join(lost)} fehlt der Platz im Container. Gib ihn mit --ordner an, zum Beispiel "
                        f"--ordner {lost[0]}=/brains/{Path(lost[0]).name}")
    if home.resolve() in (goal.resolve(), *goal.resolve().parents):
        raise MoveError("Das Ziel liegt in den App-Daten selbst. Nimm einen anderen Ordner.")
    if any(Path(v.path) in (goal.resolve(), *goal.resolve().parents) for v in vaults):
        raise MoveError("Das Ziel liegt in einem deiner eingebundenen Ordner. Die App-Daten gehören daneben, nicht hinein.")
    if goal.exists() and (not goal.is_dir() or any(goal.iterdir())):
        raise MoveError(f"{goal} gibt es schon, und es ist etwas darin. Nimm einen neuen Ordner.")
    part = goal.with_name(goal.name + "-wird-geschrieben")
    if part.exists():
        raise MoveError(f"{part} ist von einem abgebrochenen Umzug übrig. Lösch den Ordner und versuch es noch einmal.")
    part.mkdir(parents=True, mode=0o700)
    try:
        count = sum(_copy(home / name, part / name) for name in take if (home / name).exists())
        _change(part / "vaults.json", lambda data: [item.update(path=paths[item["id"]]) for item in data["vaults"]])
        _change(part / "settings.json", lambda data: [data.pop(key, None) for key in OF_THE_MAC])
        # Eine Sitzung von Claude gibt es nur auf dem Rechner, auf dem sie lief. Ohne sie steht die alte Frage im Auftrag.
        _change(part / "fragen.json", lambda data: [e.update(session="") for e in data["fragen"]])
        (part / "ruht").touch()
        if goal.exists():
            goal.rmdir()
        os.replace(part, goal)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    return {"ordner": [(v.name, paths[v.id]) for v in vaults], "dateien": count,
            "hier": sorted(p.name for p in home.iterdir() if p.name not in take and not p.name.startswith("."))}


def _copy(source: Path, goal: Path) -> int:
    """Kopiert eine Datei oder einen Ordner mit Änderungszeiten. Liefert die Zahl der Dateien. Verknüpfungen bleiben hier."""
    if source.is_symlink() or source.name.startswith(".") or source.name.endswith(("-journal", "-wal", "-shm", ".tmp")):
        return 0
    if source.is_dir():
        goal.mkdir()
        inside = [p for p in sorted(source.iterdir()) if not (source.parent.name == "vaults" and p.name in READ_AGAIN)]
        return sum(_copy(p, goal / p.name) for p in inside)
    if source.suffix == ".sqlite":      # auch dann ganz, wenn die App gerade hineinschreibt
        with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as old, closing(sqlite3.connect(goal)) as new:
            old.backup(new)
    else:
        shutil.copyfile(source, goal)
    st = source.stat()
    os.chmod(goal, 0o600)
    os.utime(goal, ns=(st.st_atime_ns, st.st_mtime_ns))
    return 1


def _change(file: Path, work) -> None:
    """Ändert eine kopierte JSON-Datei. Was nicht passt, bleibt, wie es ist: Der Kern kommt auch damit zurecht."""
    if not file.is_file():
        return
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        work(data)
    except (ValueError, KeyError, TypeError, AttributeError):
        if file.name == "vaults.json":
            raise
        return
    config.write_json(file, data, private=True)
