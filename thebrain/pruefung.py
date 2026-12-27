"""Nachprüfen: Was ist im Brain anders als in der Sicherung vor dem Lauf, und wer war das?

Hier wird nur gelesen. Es zählt der Vergleich der Dateien, nicht das, was die KI meldet:
- Zum Lauf gehört eine Seite, wenn die KI sie angefasst hat (das steht in den Ereignissen) und seitdem niemand sonst.
- Jede andere geänderte Seite hat inzwischen jemand anders bearbeitet. Sie wird genannt, und „Alles rückgängig“ lässt
  sie in Ruhe.
- Die Originale, die Regeln und alles, was in wiki keine Seite ist, müssen gleich bleiben, egal wer daran war.

Antwortet das Laufwerk zwischendurch nicht, kommt DriveGone und nie ein halbes Ergebnis.
"""
import os
import posixpath
import unicodedata
from pathlib import Path

from . import config
from . import vaultwrite as vw
from .laufwerk import Reading
from .scan import disk_name, rule_matcher, scan_vault

RULE_FILES = ("agents.md", "claude.md")
SHORT_MIN = 400         # Bytes: Kleinere Seiten gelten nie als „stark gekürzt“
COARSE = 2              # Sekunden: So ungenau merken sich manche Laufwerke Zeiten


def join(rel: str, tail: str) -> str:
    return f"{rel}/{tail}" if rel else tail


def key(path: str) -> str:
    """Zwei Schreibweisen, die auf dem Mac dieselbe Datei meinen, haben denselben Schlüssel."""
    return unicodedata.normalize("NFC", path).casefold()


def area(reading: Reading, brain: str, name: str) -> "str | None":
    """Pfad von wiki oder raw, so wie der Ordner wirklich heißt. None, wenn es ihn nicht gibt."""
    found = disk_name(reading, config.on_disk(Path(reading.root, brain)), name, same=key)
    return None if found is None else join(brain, unicodedata.normalize("NFC", found))


def survey(reading: Reading, brain: str, exclude) -> dict:
    """{Pfad: [Größe, Änderungszeit]} von allem, was nicht in die Sicherung kommt und trotzdem gleich bleiben muss: die
    Originale in raw, auch ausgeschlossene, und in wiki alles, was keine Seite ist. Große Dateien werden so nicht gelesen."""
    out, excluded = {}, rule_matcher(exclude)
    for name in ("raw", "wiki"):
        top = area(reading, brain, name)
        skip = excluded if name == "wiki" else lambda rel: False
        for dirpath, dirnames, names in reading.walk(config.on_disk(Path(reading.root, top))) if top else ():
            rel_dir = unicodedata.normalize("NFC", Path(os.path.relpath(dirpath, reading.root)).as_posix())
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and not skip(f"{rel_dir}/{d}/")]
            for n in names:
                rel, full = f"{rel_dir}/{unicodedata.normalize('NFC', n)}", os.path.join(dirpath, n)
                if n.startswith(".") or (name == "wiki" and n.lower().endswith(".md")) or skip(rel):
                    continue
                st = reading.attempt(full, lambda: os.lstat(full))
                if st is not None:
                    out[rel] = [st.st_size, st.st_mtime_ns]
    return out


def compare(reading: Reading, brain: str, wiki: str, saved: dict, before: dict, exclude, touched, came: dict,
            since: float, until: "float | None" = None, catalog: str = "") -> dict:
    """Vergleicht den Ordner mit der Sicherung.

    saved: Angaben der Sicherung je Pfad. before: survey() von damals, exclude: die Ausschlüsse von damals. touched: was
    die KI angefasst hat. came: {Pfad jetzt: Pfad vorher} der Seiten, die nach dem Lauf verschoben wurden. since: Beginn des
    Laufs. until: Was später geändert wurde, war jemand anders (None = der Lauf ist eben erst zu Ende). catalog: Pfad des
    Katalogs, den die App selbst schreibt.

    Liefert die Listen seiten [{seite, vorher, neu}], andere [{seite, neu, von}], fehlt, originale, regeln, gekuerzt und
    daneben, dazu stand: {Pfad: Fingerabdruck} der Seiten, die der Lauf berührt hat."""
    root, found = Path(reading.root), scan_vault(reading.root, exclude, top=wiki)
    stats = {p: found.stats[p] for p in found.notes}
    disk = lambda rel: root / found.disk_paths.get(rel, rel)
    look = lambda path: reading.attempt(path, lambda: os.lstat(path))
    fingerprint = lambda path: reading.attempt(path, lambda: vw.fingerprint(path))
    same = lambda fp, entry: fp.rsplit("-", 1)[1] == entry["sha256"][:32]
    late = lambda mtime: until is not None and mtime > until
    names, hands = {key(p): p for p in stats}, {key(p) for p in touched}
    went = {old: new for new, old in came.items()}

    pages = {p: f for p, f in saved.items() if p.startswith(wiki + "/")}
    rows, others, missing, shorter, stand, known = [], [], [], [], {}, set()
    for old, entry in pages.items():
        now = went.get(old, old)
        if now not in stats and names.get(key(now), now) not in pages:
            now = names.get(key(now), now)          # nur Groß- und Kleinschreibung ist anders
        if now not in stats:
            missing.append(old)
            continue
        known.add(now)
        st, moved = stats[now], now in came
        mine = key(old) in hands and not late(st.st_mtime)
        if not mine and not moved and (st.st_size, st.st_mtime) == (entry["size"], entry["mtime"]):
            continue
        fp = fingerprint(disk(now))
        if fp is None:
            continue
        if moved or (mine and not same(fp, entry)):
            stand[now] = fp
        if same(fp, entry):
            continue
        if not mine:
            others.append({"seite": now, "neu": False, "von": ""})
            continue
        rows.append({"seite": now, "vorher": old, "neu": False})
        if entry["size"] > SHORT_MIN and st.st_size * 2 < entry["size"] and key(posixpath.basename(now)) != "start.md":
            shorter.append({"seite": now, "vorher": entry["size"], "nachher": st.st_size})

    missing = [p for p in missing if look(config.on_disk(root / p)) is None]
    for now, st in stats.items():
        fp = None if now in known else fingerprint(disk(now))
        if fp is None:
            continue
        old = came.get(now, now)
        if key(old) in hands and not late(st.st_mtime):
            rows.append({"seite": now, "vorher": old, "neu": True})
            stand[now] = fp
            continue
        was = next((p for p in missing if same(fp, pages[p])), "")     # umbenannt, nur nicht von diesem Lauf
        if was:
            missing.remove(was)
        others.append({"seite": now, "neu": True, "von": was})

    after = survey(reading, brain, exclude)
    broken = [p for p, was in before.items() if p not in after or (after[p] != was and not late(after[p][1] / 1e9))]
    rules = [p for p in saved if posixpath.dirname(p) == brain and key(posixpath.basename(p)) in RULE_FILES]

    def changed(rel: str) -> bool:
        path = config.on_disk(root / rel)
        st = look(path)
        if st is None:
            return True
        fp = None if late(st.st_mtime) else fingerprint(path)
        return fp is not None and not same(fp, saved[rel])

    checked = {*names, *map(key, pages), *map(key, before), *map(key, rules), key(catalog)}
    strange = []
    for rel in touched:
        if key(rel) in checked:
            continue
        st = look(config.on_disk(root / rel))
        if st is not None and (changed(rel) if rel in saved else st.st_mtime > since - COARSE and not late(st.st_mtime)):
            strange.append(rel)
    # Eine CLAUDE.md liest Claude Code auch aus einem Unterordner als Anweisung. „claude.md“ kann eine Seite über Claude sein.
    own = [r["seite"] for r in rows if posixpath.basename(r["seite"]) == "CLAUDE.md"]
    return {"seiten": sorted(rows, key=lambda r: r["seite"]), "andere": sorted(others, key=lambda r: r["seite"]),
            "fehlt": sorted(missing), "originale": sorted(p for p in broken if not p.startswith(wiki + "/")),
            "regeln": sorted({*filter(changed, rules), *own}), "gekuerzt": sorted(shorter, key=lambda r: r["seite"]),
            "daneben": sorted({p for p in broken if p.startswith(wiki + "/")} | set(strange)), "stand": stand}
