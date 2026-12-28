"""Läufe, die im Brain arbeiten: vorher sichern, danach nachprüfen, alles zurücknehmen können.

- Die KI kann nur Seiten in `wiki/` schreiben, alles daneben ist gesperrt (sperren.py, werkbank.py).
- Umbenennen und ins Archiv legen erledigt die App nach dem Lauf, ohne etwas zu überschreiben.
- Das Ergebnis kommt aus dem Vergleich der Dateien mit der Sicherung (pruefung.py), nicht aus dem, was die KI meldet.
  Von ihr stammen nur die Worte dazu.
- „Alles rückgängig“ lässt stehen, was außer der KI jemand geändert hat, während des Laufs oder danach.
- Wird die App mittendrin beendet oder fällt das Laufwerk weg, bleibt die Prüfung offen und wird nachgeholt: beim
  nächsten Start der App (catch_up), vor dem nächsten Lauf oder vor dem Zurücknehmen. Prüfen und Zurücknehmen lassen
  sich jederzeit wiederholen und machen dort weiter, wo der letzte Versuch aufgehört hat.

In den Angaben zum Lauf (meta) stehen danach „ergebnis“ (für die Oberfläche) und „stand“ (Fingerabdrücke der
berührten Seiten, fürs Zurücknehmen), davor „pruefen“, solange die Prüfung aussteht, mit dem Grund in „hinweis“. Alle
Pfade gelten dort ab dem eingebundenen Ordner.
"""
import hashlib
import os
import posixpath
import subprocess
import threading
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from . import auftraege, backup, comments, config, einlesen, ki, laufwerk, prozess, pruefung, runs, settings, trash
from . import vaultwrite as vw
from .pruefung import join, key
from .scan import disk_name, rule_matcher

TITLES = {"pflege": "Wochenlauf", "eingang": "Neues einarbeiten", "antwort": "Antwort eintragen",
          "uebernehmen": "Ins Brain übernehmen"}
TURNS = {"pflege": 200}
TURNS_OTHER = 100
QUESTIONS_MAX = 3
CLOCKS_APART = timedelta(minutes=5)    # So weit dürfen die Uhren von Mac und Laufwerk auseinandergehen.
NO_FOLDER = "Den Ordner dieses Brains gibt es gerade nicht."
CHECK_LATER = "Nach dem Lauf war das Laufwerk nicht erreichbar. Die App prüft nach, sobald es wieder da ist."
CHANGED_SINCE = "Seitdem geändert."
PLACE_TAKEN = "Der alte Platz ist belegt."

_files = threading.Lock()   # Sicherung vor einem Lauf, Nachholen und Zurücknehmen nie gleichzeitig


# --- Starten ------------------------------------------------------------------------------------------------
def start(home, clock, vault, brain: str, kind: str, prompt: str, *, reindex, corrections=None, meta=None, needs=(),
          helper: str = "", popen=subprocess.Popen) -> dict:
    """Startet eine Arbeit in einem Brain und liefert die Zusammenfassung des Laufs.
    reindex(Kennung) liest den Ordner danach neu ein, corrections: {Kennung: Seite} offener Korrekturen im Auftrag,
    needs: Dateien, die die KI lesen soll, auch wenn sie unter „Nicht einlesen“ fallen. helper: Kennung der KI, die diesmal
    für die andere einspringt."""
    root = Path(vault.path)
    folder = config.on_disk(root / vw.check_folder(brain, known=True)) if brain else root
    if not folder.is_dir():
        raise FileNotFoundError(NO_FOLDER)
    ai, stored = ki.chosen(home, "care", helper), settings.load(home)
    path = ai.locate(home)
    exclude, made = config.effective_exclude(vault), []

    def save_first():
        with _files:
            _check_open(home, clock, vault)
            made.append(backup.create(home, vault.id, root, brain, f"vor: {TITLES[kind]}", clock, exclude=exclude, keep=None,
                                      skip_files=[vault.catalog_path or ""])["id"])
            backup.save_extra(home, vault.id, made[0], {
                "ausschluss": exclude, "dateien": pruefung.survey(laufwerk.Reading(root), brain, exclude)})
        return made[0]

    def check(run):
        try:
            _check(home, clock, vault, run.record())
        except laufwerk.DriveGone:
            run.meta["hinweis"] = CHECK_LATER
        finally:
            if run.status != "cut":      # sonst endet gerade die App und liest beim nächsten Start ohnehin alles ein
                _again(reindex, vault.id)

    try:
        order = prozess.Order("bearbeiten", str(root), vault.id, brain, tuple(exclude), tuple(needs), turns=TURNS.get(kind, TURNS_OTHER),
                              schema=auftraege.WORK_SCHEMA, model=ki.model(stored, ai.ID, "care"))
        run = runs.start(home, clock, ai, path, vault=vault.id, brain=brain, folder=folder, title=TITLES[kind], prompt=prompt,
                         kind=kind, order=order, minutes=stored["run_minutes"], before=save_first, after=check,
                         meta={**(meta or {}), "pruefen": True, **({"korrekturen": corrections} if corrections else {}),
                               **({"statt": ki.other(helper)} if helper else {})},
                         popen=popen)
    except BaseException:
        for backup_id in made:
            backup.remove(home, vault.id, backup_id)
        raise
    backup.prune(home, vault.id, vault.backup_keep, run["backup"])
    return run


def _again(reindex, vault_id: str) -> None:
    try:
        reindex(vault_id)
    except Exception:  # noqa: BLE001 – das Beobachten der Dateien holt es nach
        pass


# --- Antwort lesen: Sie ist nur ein Vorschlag und kann alles enthalten -------------------------------------------
def _items(answer, key: str, kind) -> list:
    value = answer.get(key) if isinstance(answer, dict) else None
    return [x for x in value if isinstance(x, kind)] if isinstance(value, list) else []


def _line(value, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _page(brain: str, wiki: str, value) -> str:
    """Pfad einer Seite aus der Antwort, ab dem eingebundenen Ordner. Unbrauchbares ergibt ""."""
    text = unicodedata.normalize("NFC", _line(value, 500)).strip("`").replace("\\", "/")
    if not text:
        return ""
    if not text.lower().endswith(".md"):
        text += ".md"
    if not (brain and text.startswith(brain + "/")):
        text = join(brain, text)
    text = posixpath.normpath(text)
    in_wiki = key(text[:len(wiki) + 1]) == key(wiki + "/")
    return wiki + text[len(wiki):] if in_wiki else text      # der Ordner kann auch „Wiki“ heißen


# --- Nachprüfen ----------------------------------------------------------------------------------------------
def catch_up(home, clock, reindex) -> None:
    """Holt nach, was beim Abreißen der Verbindung oder beim Ende der App liegen blieb, sobald das Laufwerk da ist und
    die KI nicht arbeitet."""
    vw.tidy(einlesen.reachable)
    for data in _open_checks(home):
        try:
            vault = config.get_vault(home, data["vault"])
        except KeyError:
            continue     # nicht mehr eingebunden
        if not einlesen.reachable(vault.path):
            continue
        with _files:
            if runs.busy("arbeit"):
                return
            data = runs.status(home, data["id"])
            if not data["meta"].get("pruefen"):
                continue
            try:
                _check_late(home, clock, vault, data)
            except laufwerk.DriveGone:
                continue
        _again(reindex, vault.id)


def _open_checks(home, vault_id=None) -> list:
    """Beendete Läufe, deren Prüfung noch aussteht, älteste zuerst."""
    return [r for r in reversed(runs.list_runs(home)) if (r.get("meta") or {}).get("pruefen") and r["status"] != "running"
            and vault_id in (None, r["vault"])]


def _check_open(home, clock, vault) -> None:
    """Vor einem neuen Lauf muss feststehen, was die früheren getan haben. Danach ließe es sich nicht mehr trennen."""
    for data in _open_checks(home, vault.id):
        try:
            _check_late(home, clock, vault, data)
        except laufwerk.DriveGone:
            laufwerk.Reading(vault.path).still_there(os.path.join(vault.path, "."))   # sonst fehlt nur der Ordner dieses Brains


def _check_late(home, clock, vault, data: dict) -> dict:
    """Prüft nachträglich und liefert den neuen Stand des Laufs. Kommt DriveGone, bleibt die Prüfung offen."""
    until = datetime.fromisoformat(data["ended"] or data["started"]) + CLOCKS_APART
    try:
        _check(home, clock, vault, data, until.timestamp())
    except laufwerk.DriveGone:
        raise
    except Exception as e:  # noqa: BLE001 – sonst scheitert dieselbe Prüfung jede Minute aufs Neue
        runs.set_meta(home, data["id"], pruefen=False,
                      hinweis=f"Dieser Lauf ließ sich nicht mehr nachprüfen: {laufwerk.sentence(e)}")
    return runs.status(home, data["id"])


def _check(home, clock, vault, data: dict, until: "float | None" = None) -> None:
    """Prüft einen beendeten Lauf. Lag ein Fehler am Laufwerk, kommt DriveGone. until: siehe pruefung.compare."""
    try:
        _check_now(home, clock, vault, data, until)
    except Exception:
        laufwerk.Reading(vault.path).still_there(os.path.join(vault.path, "."))
        raise


def _check_now(home, clock, vault, data: dict, until) -> None:
    """Verschiebt, was die KI verschieben will, vergleicht das Brain mit der Sicherung und trägt das Ergebnis beim Lauf ein."""
    brain, corrections = data["brain"], data["meta"].get("korrekturen") or {}
    saved = {f["path"]: f for f in backup.info(home, vault.id, data["backup"])["files"]}
    extra = backup.load_extra(home, vault.id, data["backup"])
    since = (backup.backup_dir(home, vault.id, data["backup"]) / backup.EXTRA).stat().st_mtime
    reading = laufwerk.Reading(vault.path)
    wiki, touched = _wiki(reading, brain), [join(brain, p) for p in data["changed"]]
    answer = data["answer"] if data["status"] == "done" else None
    came, why, refused = _move(reading, vault, brain, wiki, _items(answer, "verschieben", dict), saved, touched)
    found = pruefung.compare(reading, brain, wiki, saved, extra["dateien"], extra["ausschluss"], touched, came, since, until,
                             vault.catalog_path or "")
    told = {key(_page(brain, wiki, i.get("seite"))): _line(i.get("was"), 300) for i in _items(answer, "seiten", dict)}
    went = {old: new for new, old in came.items()}
    check = {k: found[k] for k in ("fehlt", "originale", "regeln", "gekuerzt", "daneben")}
    summary = answer.get("zusammenfassung") if isinstance(answer, dict) else ""
    runs.set_meta(home, data["id"], pruefen=False, hinweis="", stand=found["stand"], ergebnis={
        "zusammenfassung": summary.strip()[:4000] if isinstance(summary, str) else "",
        "seiten": [{"seite": r["seite"], "was": told.get(key(r["seite"])) or told.get(key(r["vorher"])) or "", "neu": r["neu"]}
                   for r in found["seiten"]],
        "andere": found["andere"],
        "verschoben": [{"von": old, "nach": new, "warum": why[new]} for old, new in sorted(went.items())
                       if old != new and old in saved],
        "nicht_verschoben": refused,
        "korrekturen": _tick(reading, vault, clock, _items(answer, "korrekturen", str), corrections, went),
        "fragen": [q for q in (_line(f, 500) for f in _items(answer, "fragen", str)) if q][:QUESTIONS_MAX],
        "pruefung": {"ok": not any(check.values()), **check}})


def _wiki(reading: laufwerk.Reading, brain: str) -> str:
    wiki = pruefung.area(reading, brain, "wiki")
    if wiki is None:
        raise laufwerk.DriveGone(NO_FOLDER)
    return wiki


def _there(reading: laufwerk.Reading, rel: str) -> bool:
    path = config.on_disk(Path(reading.root, rel))
    return reading.attempt(path, lambda: os.lstat(path)) is not None


def _asked(reading: laufwerk.Reading, rel: str, e: Exception) -> str:
    """Der Fehler als Satz. Lag es am Laufwerk, kommt DriveGone."""
    reading.still_there(os.path.join(reading.root, rel), e if isinstance(e, OSError) else None)
    return CHANGED_SINCE if isinstance(e, vw.WriteConflict) else laufwerk.sentence(e)[:300]


def _as_on_disk(reading: laufwerk.Reading, rel: str) -> str:
    """Derselbe Pfad, aber mit den Namen vorhandener Ordner: „wiki/archiv“ ist „wiki/Archiv“, auch auf der NAS."""
    *folders, name = rel.split("/")
    done, cur = [], reading.root
    for part in folders:
        found = disk_name(reading, cur, part, same=key)
        if found is None:
            break
        done.append(unicodedata.normalize("NFC", found))
        cur = os.path.join(cur, found)
    return "/".join([*done, *folders[len(done):], name])


def _move(reading: laufwerk.Reading, vault, brain: str, wiki: str, wanted, saved, touched) -> tuple:
    """Verschiebt, was die KI nennt. Liefert ({Pfad jetzt: Pfad vorher}, {Pfad jetzt: warum}, abgelehnt). Was ein früherer
    Versuch schon verschoben hat, zählt mit."""
    root, came, why, refused = Path(vault.path), {}, {}, []
    hidden = rule_matcher(config.effective_exclude(vault))
    names = {key(p): p for p in [*touched, *saved]}      # so heißen die Seiten wirklich, die KI schreibt sie manchmal anders
    for item in wanted:
        old, new = (_page(brain, wiki, item.get(k)) for k in ("von", "nach"))
        old, new = names.get(key(old), old), _as_on_disk(reading, new)
        try:
            if not (old.startswith(wiki + "/") and new.startswith(wiki + "/")):
                raise ValueError("Verschoben wird nur innerhalb von wiki.")
            if "/." in new:
                raise ValueError("In versteckte Ordner wird nichts verschoben.")
            if hidden(old) or hidden(new):        # sonst käme eine gesperrte Seite so ans Licht
                raise ValueError("Das steht unter „Nicht einlesen“.")
            if trash.is_protected(old) or trash.is_protected(new):
                raise ValueError("Die Grundseiten bleiben, wo sie sind.")
            if _there(reading, old):
                if names.get(key(new), new) != new and key(new) != key(old):    # die NAS nähme beide, der Mac nicht
                    raise FileExistsError(f"„{names[key(new)]}“ gibt es schon.")
                vw.move_file(root, old, new, vw.fingerprint(config.on_disk(root / old)), wiki)
            elif key(old) not in names or new in saved or not _there(reading, new):
                raise ValueError("Diese Seite gibt es nicht.")
        except (ValueError, OSError, vw.WriteConflict) as e:
            refused.append({"von": _line(item.get("von"), 300), "nach": _line(item.get("nach"), 300), "grund": _asked(reading, old, e)})
            continue
        _correct(reading, lambda: comments.move(root, vault.comment_dir, old, new))
        names.pop(key(old), None)
        names[key(new)] = new
        came[new], why[new] = came.pop(old, old), _line(item.get("warum"), 300)
    return came, why, refused


def _correct(reading: laufwerk.Reading, change):
    """Ändert Korrekturen zu einer Seite. Klappt das nicht, bleiben sie, wie sie sind. Lag es am Laufwerk, kommt DriveGone."""
    try:
        done = change()
    except (comments.CommentError, vw.WriteConflict, ValueError, OSError):
        done = None
    if not done:
        reading.still_there(os.path.join(reading.root, "."))
    return done


def _tick(reading: laufwerk.Reading, vault, clock, ids, corrections: dict, went: dict) -> list:
    """Hakt die umgesetzten Korrekturen ab. Nur solche, die im Auftrag standen."""
    root, done = Path(vault.path), []

    def tick(page: str, kid: str) -> bool:
        return bool(comments.mark_done(root, vault.comment_dir, page, [kid], clock())) or any(
            c.id == kid and c.status == "erledigt" for c in comments.load(root, vault.comment_dir, page)[0].comments)

    for kid in dict.fromkeys(i for i in ids if i in corrections):
        if _correct(reading, lambda: tick(went.get(corrections[kid], corrections[kid]), kid)):
            done.append(kid)
    return done


# --- Zurücknehmen ----------------------------------------------------------------------------------------------
def undo(home, clock, vault, run_id: str, helper, *, reindex) -> dict:
    """„Alles rückgängig“: {"zurueck": [Seiten], "geblieben": [{"seite", "grund"}]}. Fällt das Laufwerk dabei weg, kommt
    DriveGone, und der nächste Versuch macht den Rest. helper: Papierkorb des Macs für neue Seiten oder None."""
    if runs.status(home, run_id)["vault"] != vault.id:
        raise LookupError("Diesen Lauf gibt es hier nicht.")
    root, reading = Path(vault.path), laufwerk.Reading(vault.path)
    with _files:
        data = runs.status(home, run_id)
        if data["meta"].get("rueckgaengig"):
            raise ValueError("Dieser Lauf ist schon zurückgenommen.")
        if runs.busy("arbeit"):
            raise runs.RunBusy(f"{runs.worker(home)} arbeitet gerade. Zurücknehmen geht danach.")
        if data["meta"].get("pruefen"):
            data = _check_late(home, clock, vault, data)
        result, stand = data["meta"].get("ergebnis"), data["meta"].get("stand") or {}
        if not result:
            raise ValueError("Für diesen Lauf gibt es kein geprüftes Ergebnis. Vergleich ihn mit der Sicherung.")
        backup.info(home, vault.id, data["backup"])  # fehlt die Sicherung, geht gar nichts
        here = [p for p in stand if _usable(p) and _there(reading, p)]
        try:
            backup.create_files(home, vault.id, root, here, "vor dem Zurücknehmen", clock)
        except OSError as e:
            _asked(reading, ".", e)
            raise
        back, stayed = _take_back(home, vault, reading, data, result, stand, helper)
        _reopen(reading, vault, result, data["meta"].get("korrekturen") or {}, {s["seite"] for s in stayed})
        reading.still_there(root / ".")
    out = {"zurueck": sorted(back), "geblieben": sorted(stayed, key=lambda s: s["seite"])}
    runs.set_meta(home, run_id, rueckgaengig={"zeit": clock().isoformat(timespec="seconds"), **out})
    _again(reindex, vault.id)
    return out


def _usable(rel: str) -> bool:
    try:
        return bool(vw.check_rel(rel, known=True))
    except ValueError:
        return False


def _take_back(home, vault, reading: laufwerk.Reading, data: dict, result: dict, stand: dict, helper) -> tuple:
    """Erst die verschobenen Seiten, dann die Inhalte, dann neue und fehlende Seiten. Was schon wieder so ist wie vorher,
    gilt als erledigt."""
    root, wiki, back, stayed = Path(vault.path), _wiki(reading, data["brain"]), [], []
    hashes = {f["path"]: f["sha256"] for f in backup.info(home, vault.id, data["backup"])["files"]}
    saved = lambda rel: backup.read_file(home, vault.id, data["backup"], rel)

    def as_before(rel: str) -> bool:
        path = config.on_disk(root / rel)
        content = reading.attempt(path, path.read_bytes)
        return content is not None and hashlib.sha256(content).hexdigest() == hashes.get(rel)

    def attempt(rel: str, fn) -> bool:
        try:
            fn()
        except (vw.WriteConflict, ValueError, KeyError, OSError) as e:
            stayed.append({"seite": rel, "grund": _asked(reading, rel, e)})
            return False
        return True

    todo, place = [(m["nach"], m["von"]) for m in result["verschoben"]], {}
    while todo:                     # mehrere Durchgänge: Ein Platz kann erst durch den vorigen Schritt frei werden
        wait = []
        for new, old in todo:
            taken = _there(reading, old) and key(old) != key(new)
            place_now = config.on_disk(root / old)
            there = taken and (as_before(old) or reading.attempt(place_now, lambda: vw.fingerprint(place_now)) == stand.get(new))
            if there and _there(reading, new):      # vielleicht kam ein früherer Versuch nur bis zur Hälfte
                try:
                    vw.move_file(root, new, old, stand.get(new, ""), wiki, known=True)
                except (vw.WriteConflict, ValueError, OSError) as e:
                    _asked(reading, new, e)
            if taken and not there:
                wait.append((new, old))
            elif there or attempt(new, lambda: vw.move_file(root, new, old, stand.get(new, ""), wiki, known=True)):
                _correct(reading, lambda: comments.move(root, vault.comment_dir, new, old))
                place[new] = old
        if len(wait) == len(todo):
            stayed += [{"seite": new, "grund": PLACE_TAKEN} for new, _ in wait]
            break
        todo = wait
    left = {s["seite"] for s in stayed}
    for row in result["seiten"]:
        rel = row["seite"]
        old = place.get(rel, rel)
        if rel in left:
            continue
        if not row["neu"]:
            ok = as_before(old) or attempt(old, lambda: vw.replace_file(root, old, saved(old), stand.get(rel, "")))
        elif not _there(reading, rel):
            ok = True
        elif helper is None:
            stayed.append({"seite": rel, "grund": f"Neue Seite. {vw.no_trash()}"})
            continue
        else:
            ok = attempt(rel, lambda: vw.move_to_trash(root, rel, stand.get(rel, ""), helper))
        if ok:
            back.append(old)
    back += [old for old in place.values() if old not in back and old not in {s["seite"] for s in stayed}]
    for rel in result["pruefung"]["fehlt"]:
        if as_before(rel) or attempt(rel, lambda: vw.create_file(root, rel, saved(rel), known=True)):
            back.append(rel)
    return back, stayed


def _reopen(reading: laufwerk.Reading, vault, result: dict, corrections: dict, stayed: set) -> None:
    """Öffnet die abgehakten Korrekturen wieder, außer die Seite ist geblieben, wie sie nach dem Lauf war."""
    moved = {m["von"]: m["nach"] for m in result["verschoben"]}
    for kid in result["korrekturen"]:
        page = corrections.get(kid)
        if page and page not in stayed and moved.get(page) not in stayed:
            _correct(reading, lambda: comments.reopen(Path(vault.path), vault.comment_dir, page, [kid]))
