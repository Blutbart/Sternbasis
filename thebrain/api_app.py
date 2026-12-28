"""Schnittstelle, dritter Teil: Einstellungen, Ordner, Sicherungen, Löschliste, Skills, Updates, iPhone und iPad.

Diese Wege gibt es nur am Mac, nie auf einem gekoppelten Gerät.
"""
import os
import time
from pathlib import Path

from . import (__version__, backup, brains, codex, config, einarbeiten, einlesen, frage, ki, leitung, ort, pflege, prozess, runs, schluessel,
               settings, skills, trash, update)
from .api import NO_DRIVE, ApiError, Call, route, vault_info

NO_LIMIT = (float("inf"), float("inf"))


# --- Einstellungen der App ------------------------------------------------------------------------------------------
@route("PUT", "/api/settings")
def settings_save(c: Call) -> dict:
    out = settings.save(c.home, c.body)
    if "chatgpt" not in ki.in_use(out):
        ki.sign_in.stop()       # sonst wartete die Anmeldung unsichtbar weiter
    return out


def _asked(c: Call):
    """Die KI, nach der die Oberfläche fragt, sonst die für das Brain."""
    wanted = c.text("ki", True)
    if wanted and wanted not in ki.ALL:
        raise ApiError(400, "Ungültige Anfrage.")
    return ki.ALL[wanted] if wanted else ki.chosen(c.home)


@route("POST", "/api/claude/check")     # so fragt ein Fenster, das noch die Seiten von 1.3.0 zeigt. Fällt mit 1.5.0 weg
@route("POST", "/api/ki/check")
def ki_check(c: Call) -> dict:
    """Body: {"ki"?}. Liegt das Programm bereit, welche Version ist es, ist es angemeldet (None = nicht zu ermitteln)?
    laden: Stand des Ladens, wenn die App es selbst holt, sonst None. anmelden: Stand einer laufenden Anmeldung."""
    ai, needed = _asked(c), ki.programs(c.home)
    program = next((p for p in needed if p is ki.program(ai)), None)
    out = {**ki.describe(c.home, ai), "path": "", "version": "", "angemeldet": None, "error": "",
           "laden": program.state(c.home) if program else None, "anmelden": ki.sign_in.state()}
    try:
        path = ai.locate(c.home)
    except prozess.AiError as e:
        return {**out, "da": False, "error": str(e)}
    out.update(da=True, path=path, version=ai.version(path))
    if ort.on_nas() and ai.ID == "claude":      # ob der Schlüssel gilt, zeigt erst /api/ki/try
        key = schluessel.status(c.home, c.clock().date())
        return {**out, "angemeldet": None if key["da"] else False, "schluessel": key}
    return {**out, "angemeldet": ai.signed_in(c.home, path)}


@route("POST", "/api/claude/try")
@route("POST", "/api/ki/try")
def ki_try(c: Call) -> dict:
    """Body: {"ki"?}. Stellt der KI eine winzige Frage und meldet, ob eine Antwort kam."""
    ai = _asked(c)
    ai.try_out(c.home, ai.locate(c.home), popen=c.services.popen)
    return {"ok": True}


@route("POST", "/api/ki/login")
def ki_login(c: Call) -> dict:
    """Meldet ChatGPT an. Body: {"code"?}. Mit Einmalcode geht es überall, ohne öffnet Codex am Mac
    den Browser selbst. Wie weit es ist, steht in /api/ki/check."""
    if "chatgpt" not in ki.in_use(settings.load(c.home)):
        raise ApiError(400, "Das geht nur mit ChatGPT.")
    return ki.sign_in.start(c.home, codex.locate(c.home), ort.on_nas() or c.body.get("code") is True)


@route("DELETE", "/api/ki/login")
def ki_login_stop(c: Call) -> dict:
    ki.sign_in.stop()
    return ki.sign_in.state()


@route("POST", "/api/ki/logout")
def ki_logout(c: Call) -> dict:
    ki.sign_in.stop()
    codex.sign_out(c.home, codex.locate(c.home))
    return {"ok": True}


@route("GET", "/api/skills")
def skills_view(c: Call) -> list:
    """Skills und MCP-Server, nur Namen und Beschreibungen. ki: Für welche KI, sonst für die gewählte. Läuft Sternbasis auf der
    NAS, antwortet trotzdem der Mac, und welche KI dort gilt, weiß nur das Fenster."""
    v = config.get_vault(c.home, c.q("v"))
    if not einlesen.reachable(v.path):
        raise ApiError(503, NO_DRIVE)
    return skills.discover(v.path, exclude=config.effective_exclude(v), ai=c.q("ki") if c.q("ki") in ki.ALL else ki.chosen(c.home).ID)


def _fetch(c: Call):
    return c.services.update_fetch or update.default_fetch(__version__)


@route("GET", "/api/update")
def update_view(c: Call) -> dict:
    return update.check(c.home, __version__, _fetch(c), time.time)


@route("PUT", "/api/update")
def update_save(c: Call) -> dict:
    update.settings(c.home, c.body)
    return update_view(c)


# --- Ordner -----------------------------------------------------------------------------------------------------------
@route("POST", "/api/vaults")
def folder_add(c: Call) -> dict:
    """Bindet einen Ordner ein. Es wird nichts hineingeschrieben. Body: {"path", "name"?}."""
    if not c.text("path").strip():
        raise ApiError(400, "Bitte einen Ordner wählen.")
    v = config.add_vault(c.home, Path(c.body["path"].strip()), c.text("name", True).strip() or None)   # so, wie er auf der Platte heißt
    c.services.read_again(c.home, v.id)
    return {"id": v.id}


@route("PATCH", "/api/v/{vid}")
def folder_change(c: Call) -> dict:
    v = config.update_vault(c.home, c.args["vid"], c.body)
    if einlesen.reachable(v.path):
        c.services.read_again(c.home, v.id)
    return vault_info(c, v)


@route("DELETE", "/api/v/{vid}")
def folder_remove(c: Call) -> dict:
    """Trägt den Ordner aus. In ihm ändert sich nichts, nur die App vergisst, was sie sich dazu gemerkt hat."""
    vid = c.vault().id
    if any(r.spec["vault"] == vid for r in runs.active()):
        raise runs.RunBusy(f"{runs.worker(c.home)} arbeitet gerade in diesem Ordner. Bitte warten oder den Lauf abbrechen.")
    config.remove_vault(c.home, vid)
    for part in (pflege, frage, einarbeiten, einlesen):
        part.forget(c.home, vid)
    if c.services.devices:
        c.services.devices.forget(vid)
    return {"ok": True}


@route("POST", "/api/v/{vid}/index")
def folder_read(c: Call) -> dict:
    v = c.vault()
    c.root(v)
    c.services.read_again(c.home, v.id)
    return {"ok": True}


# --- Sicherungen ---------------------------------------------------------------------------------------------------------
def _scope(v: config.VaultConfig) -> dict:
    """Was nie gesichert oder verglichen wird."""
    return {"exclude": config.effective_exclude(v), "skip_files": [v.catalog_path or ""]}


@route("GET", "/api/v/{vid}/backups")
def backups_view(c: Call) -> dict:
    v = c.vault()
    return {"keep": v.backup_keep, "backups": backup.list_backups(c.home, v.id), "papierkorb": ort.trash()}


@route("POST", "/api/v/{vid}/backups")
def backup_create(c: Call) -> dict:
    """Body: {"force"?}. Ein sehr großer Ordner wird erst nach Rückfrage gesichert."""
    v = c.vault()
    limits = NO_LIMIT if c.body.get("force") is True else backup.LIMITS
    try:
        made = backup.create(c.home, v.id, c.root(v), "", "von Hand", c.clock, limits=limits, keep=v.backup_keep, **_scope(v))
    except backup.BackupTooLarge as e:
        return {"ask": "too_large", "size": e.size, "count": e.count}
    return {"id": made["id"], "count": len(made["files"]), "size": sum(f["size"] for f in made["files"])}


@route("GET", "/api/v/{vid}/backups/{id}")
def backup_compare(c: Call) -> dict:
    v = c.vault()
    return backup.compare(c.home, v.id, c.args["id"], c.root(v), **_scope(v))


@route("GET", "/api/v/{vid}/backups/{id}/diff")
def backup_diff(c: Call) -> dict:
    v = c.vault()
    return backup.diff(c.home, v.id, c.args["id"], c.root(v), c.q("path"))


@route("POST", "/api/v/{vid}/backups/{id}/restore")
def backup_restore(c: Call) -> dict:
    """Body: {"files": {Pfad: Fingerabdruck beim Vergleichen, None = fehlte}}."""
    v = c.vault()
    res = backup.restore(c.home, v.id, c.args["id"], c.root(v), c.body.get("files"), c.clock)
    c.services.read_again(c.home, v.id)
    return res


@route("POST", "/api/v/{vid}/backups/folder")
def backup_folder(c: Call) -> dict:
    if c.services.revealer is None:
        raise ApiError(409, "Das geht nur am Mac.")
    d = backup.base_dir(c.home, c.vault().id)
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    c.services.revealer(str(d))
    return {"ok": True}


# --- Löschliste ------------------------------------------------------------------------------------------------------------
@route("POST", "/api/v/{vid}/trash/preview")
def trash_preview(c: Call) -> dict:
    v = c.vault()
    c.root(v)
    return {**trash.candidates(c.home, v.id, c.texts("ids")), "available": c.services.trash is not None}


@route("POST", "/api/v/{vid}/trash/remove")
def trash_remove(c: Call) -> dict:
    """Body: {"ids", "attachments"?, "expected": {Pfad: Fingerabdruck}} aus der bestätigten Vorschau."""
    v = c.vault()
    c.root(v)
    res = trash.remove(c.home, v.id, c.texts("ids"), c.body.get("attachments") is True, c.body.get("expected"), c.services.trash,
                       c.clock, time.monotonic)
    if res["deleted"]:
        c.services.read_again(c.home, v.id)
    return res


@route("POST", "/api/v/{vid}/trash/undo")
def trash_undo(c: Call) -> dict:
    v = c.vault()
    c.root(v)
    res = trash.undo(c.home, v.id, c.text("token"), time.monotonic)
    if res["restored"]:
        c.services.read_again(c.home, v.id)
    return res


# --- NAS --------------------------------------------------------------------------------------------------------------------
@route("GET", "/api/nas")
def nas_view(c: Call) -> dict:
    return leitung.state(c.home, c.services.nas)


@route("POST", "/api/nas/pair")
def nas_pair(c: Call) -> dict:
    """Body: {"zeile"} aus dem Container. Gilt ab dem nächsten Start."""
    return leitung.pair(c.home, c.text("zeile"), c.clock())


@route("PUT", "/api/nas")
def nas_switch(c: Call) -> dict:
    """Body: {"an": bool}. Gilt ab dem nächsten Start."""
    if not isinstance(c.body.get("an"), bool):
        raise ApiError(400, "Ungültige Anfrage.")
    return leitung.switch(c.home, c.body["an"], c.clock())


@route("PUT", "/api/care/rest")
def care_rest(c: Call) -> dict:
    """Body: {"ruht": bool}. Nur auf der NAS: Solange der Mac selbst arbeitet, startet hier nichts von allein."""
    if not ort.on_nas() or not isinstance(c.body.get("ruht"), bool):
        raise ApiError(400, "Ungültige Anfrage.")
    pflege.rest(c.home, c.body["ruht"], c.clock())
    if c.body["ruht"]:
        einarbeiten.forget_all(c.home)
    return {"ok": True}


# --- iPhone und iPad --------------------------------------------------------------------------------------------------------
@route("GET", "/api/devices")
def devices_view(c: Call) -> dict:
    return c.services.devices.status()


@route("PUT", "/api/devices")
def devices_switch(c: Call) -> dict:
    """Body: {"an": bool, "port"?}."""
    if not isinstance(c.body.get("an"), bool):
        raise ApiError(400, "Ungültige Anfrage.")
    return c.services.devices.switch(c.body["an"], c.body.get("port"))


def _chosen(c: Call) -> list:
    rows = c.body.get("brains")
    known = {(v.id, b["id"]) for v in config.load_registry(c.home) for b in brains.load(c.home, v.id)["list"]}
    if not isinstance(rows, list) or not all(isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p) for p in rows):
        raise ApiError(400, "Ungültige Anfrage.")
    if any(tuple(p) not in known for p in rows):
        raise ApiError(404, "Dieses Brain gibt es nicht (mehr).")
    return [list(p) for p in dict.fromkeys(map(tuple, rows))]


@route("POST", "/api/devices/code")
def devices_code(c: Call) -> dict:
    """Body: {"brains": [[Ordner, Brain], …]}."""
    return c.services.devices.new_code(_chosen(c))


@route("PUT", "/api/devices/{id}")
def devices_choose(c: Call) -> dict:
    """Welche Brains sieht dieses Gerät? Body wie beim Koppeln, die Liste darf leer sein."""
    c.services.devices.choose(c.args["id"], _chosen(c))
    return c.services.devices.status()


@route("DELETE", "/api/devices/{id}")
def devices_remove(c: Call) -> dict:
    c.services.devices.remove(c.args["id"])
    return c.services.devices.status()
