"""Schnittstelle für die Oberfläche: die Wege und alles, was nur liest.

Ein Weg ist eine Funktion fn(call). Sie liefert dict oder list (wird zu JSON) oder eine Datei (File). Von HTTP weiß sie
nichts, das macht server.py. Was die Kernmodule melden, übersetzt explain() in eine Meldung mit passendem Status.
Wege mit device=True stehen auch gekoppelten iPhones und iPads offen: Sie lesen nur oder stellen eine Frage.
"""
import functools
import os
import posixpath
import re
import sqlite3
import subprocess
import unicodedata
from datetime import datetime
from html import unescape
from pathlib import Path
from typing import Callable, NamedTuple
from urllib.parse import quote, unquote

from . import (__version__, backup, brains, care, claude_code, comments, config, einarbeiten, einlesen, ki, laufwerk, ort, pdftext,
               pflege, prozess, runs, schluessel, settings, state, trash, vaultwrite, vorschlag, woerter)
from .auszug import extract, plain, plain_start
from .graph import LinkIndex
from .note import Note, parse_note
from .render import RenderContext, render_markdown
from .store import (asset_exists, backlinks, connect, list_notes, load_link_index, note_copy,
                    note_meta, outlinks, schema_version, search)

GONE = "Diese Seite gibt es nicht mehr. Vielleicht wurde sie gerade umbenannt."
NO_DRIVE = "Der Ordner ist gerade nicht erreichbar. Ist das Laufwerk verbunden?"
DOWNLOAD = "application/octet-stream"
# Was ein Browser gefahrlos selbst zeigt. Alles andere, auch HTML, wird nur heruntergeladen.
CONTENT_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
    ".svg": "image/svg+xml", ".heic": "image/heic", ".pdf": "application/pdf", ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}
# Nur solche Dateien startet ein Klick im Standardprogramm. Alles andere (z. B. Skripte) zeigt der Finder.
DOCUMENTS = {".md", ".txt", ".rtf", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".tif", ".tiff", ".doc",
             ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".pages", ".numbers", ".key", ".csv",
             ".eml", ".epub", ".mp3", ".m4a", ".wav", ".mp4", ".mov"}
WORDS_PER_MINUTE = 200
PAGE_HITS, ARCHIVE_HITS, ORIGINAL_HITS, PDF_HITS = 20, 5, 10, 8


# --- Wege -------------------------------------------------------------------------------------------------------
class ApiError(Exception):
    """more: weitere Angaben für die Oberfläche."""

    def __init__(self, status: int, message: str, **more):
        super().__init__(message)
        self.status, self.message, self.more = status, message, more


class File(NamedTuple):
    """Antwort, die eine Datei ausliefert."""
    path: Path
    ctype: str


class Route(NamedTuple):
    method: str
    path: str
    pattern: re.Pattern
    fn: Callable
    device: bool   # auch für iPhone und iPad
    raw: int       # 0 = der Rumpf ist JSON, sonst eine Datei mit höchstens so vielen Bytes


ROUTES: list = []


def route(method: str, path: str, *, device: bool = False, raw: int = 0):
    """Meldet eine Funktion als Weg an. „{name}“ steht für einen Teil des Pfads, „{name...}“ für den ganzen Rest."""
    pattern = re.sub(r"\\\{(\w+)(\\\.\\\.\\\.)?\\\}", lambda m: f"(?P<{m[1]}>{'.+' if m[2] else '[^/]+'})", re.escape(path))

    def add(fn):
        ROUTES.append(Route(method, path, re.compile(pattern), fn, device, raw))
        return fn
    return add


def find(method: str, path: str, device: str = "") -> tuple:
    """(Weg, Teile des Pfads) oder ApiError. device: Kennung des iPhones oder iPads, das fragt."""
    for r in ROUTES:
        m = r.pattern.fullmatch(path) if r.method == method else None
        if m and device and not r.device:
            raise ApiError(403, "Das geht nur am Mac.")
        if m:
            return r, {k: unicodedata.normalize("NFC", unquote(v)) for k, v in m.groupdict().items()}
    raise ApiError(404, "Nicht gefunden.")


class Services:
    """Was von außen kommt und in Tests ersetzt wird."""

    def __init__(self, clock=datetime.now, opener=None, revealer=None, trash=None, read_again=einlesen.later,
                 update_fetch=None, popen=subprocess.Popen, devices=None, nas=None):
        self.clock, self.opener, self.revealer = clock, opener, revealer
        self.trash = trash                # Papierkorb des Macs oder None
        self.read_again = read_again      # (App-Daten, Ordner) nach jedem Schreiben
        self.update_fetch, self.popen, self.devices = update_fetch, popen, devices
        self.nas = nas                    # Leitung zur NAS, wenn dieser Kern nur vermittelt


class Call:
    """Ein Aufruf: wohin, womit und mit welchen Diensten."""

    def __init__(self, home, services: Services, args: dict, query: dict, body, raw: bytes, device: str):
        self.home, self.services, self.clock = Path(home), services, services.clock
        self.args, self.query, self.body, self.raw, self.device = args, query, body if body is not None else {}, raw, device

    def q(self, name: str) -> str:
        return unicodedata.normalize("NFC", self.query.get(name, [""])[0])

    def number(self, name: str) -> int:
        text = self.q(name)
        return int(text) if re.fullmatch(r"\d{1,9}", text) else 0

    def text(self, name: str, optional: bool = False) -> str:
        """Text aus dem Rumpf. Fehlt er, gilt die Anfrage als ungültig."""
        value = self.body.get(name)
        if isinstance(value, str):
            return unicodedata.normalize("NFC", value)
        if optional and value is None:
            return ""
        raise ApiError(400, "Ungültige Anfrage.")

    def texts(self, name: str, optional: bool = False) -> list:
        value = self.body.get(name)
        if optional and value is None:
            return []
        if not isinstance(value, list) or len(value) > 5000 or not all(isinstance(x, str) for x in value):
            raise ApiError(400, "Ungültige Anfrage.")
        return [unicodedata.normalize("NFC", x) for x in value]

    # Ein iPhone oder iPad sieht nur die Brains, die am Mac für es ausgewählt sind. Jeder Weg mit device=True holt Ordner,
    # Brain, Seiten und Dateien über diese Funktionen; tests/test_auswahl.py versucht es bei allen mit einem gesperrten Brain.
    @functools.cached_property
    def _chosen(self):
        """{Ordner: [Brain, …]} oder None = alles."""
        rows = self.services.devices.brains(self.device) if self.device else None
        return None if rows is None else {vid: [b for v, b in rows if v == vid] for vid, _ in rows}

    @property
    def fenced(self) -> bool:
        """Für diesen Anrufer ist nicht alles zu sehen."""
        return self._chosen is not None

    def sees(self, vid: str, path=None) -> bool:
        """Darf der Anrufer diese Seite, diese Datei oder dieses Brain sehen? Ohne Pfad: irgendetwas aus dem Ordner?"""
        chosen = self._chosen
        return chosen is None or (vid in chosen if path is None else brains.within(chosen.get(vid, ()), path))

    def vaults(self) -> list:
        return [v for v in config.load_registry(self.home) if self.sees(v.id)]

    def vault(self) -> config.VaultConfig:
        v = config.get_vault(self.home, self.args["vid"])
        if not self.sees(v.id):
            raise KeyError(f"Kein Ordner mit der Kennung „{v.id}“ eingebunden.")      # derselbe Satz, als gäbe es ihn nicht
        return v

    def brains(self, vid: str) -> list:
        return [b for b in brains.load(self.home, vid)["list"] if self.sees(vid, b["id"])]

    def links(self, vid: str) -> LinkIndex:
        """Ziele für Verweise. Was der Anrufer nicht sehen darf, gibt es für ihn nicht."""
        return load_link_index(db_of(self.home, vid), (lambda path: self.sees(vid, path)) if self._chosen is not None else None)

    def root(self, vault: config.VaultConfig) -> Path:
        """Der Ordner auf der Platte. Ist er weg, kommt sofort eine Meldung, statt dass die App hängt."""
        if not einlesen.reachable(vault.path):
            raise ApiError(503, NO_DRIVE)
        return Path(vault.path)

    def brain(self, vault: config.VaultConfig, whole: bool = False) -> str:
        """Kennung des Brains aus der Anfrage. whole: „Ganzer Ordner“ ist auch erlaubt."""
        brain = self.text("brain") if "brain" in self.body else self.q("b")
        view = brains.load(self.home, vault.id)["views"].get(brain)
        if view is None or (view["kind"] != "brain" and not whole) or not self.sees(vault.id, brain):
            raise ApiError(404, "Dieses Brain gibt es nicht (mehr).")
        return brain


def handle(home, services: Services, method: str, path: str, query: dict, body=None, raw: bytes = b"", device: str = ""):
    """Führt einen Aufruf aus. Fehler kommen immer als ApiError."""
    r, args = find(method, path, device)
    if body is not None and not isinstance(body, dict):
        raise ApiError(400, "Ungültige Anfrage.")
    try:
        return r.fn(Call(home, services, args, query, body, raw, device))
    except Exception as e:
        known = explain(e)
        if known is None:
            raise
        raise known from e


# --- Fehler übersetzen ------------------------------------------------------------------------------------------
def explain(e: Exception):
    """ApiError mit einer Meldung für den Menschen oder None, wenn es ein Programmfehler ist."""
    if isinstance(e, ApiError):
        return e
    text = str(e.args[0]) if e.args else ""
    if isinstance(e, vorschlag.ProposalGone):
        return ApiError(410, text)
    if isinstance(e, vorschlag.ProposalError):
        return ApiError(422, text)
    if isinstance(e, (vaultwrite.WriteConflict, runs.RunBusy, trash.TrashError)):
        return ApiError(409, text)
    if isinstance(e, prozess.AiError):
        return ApiError(502, text)
    if isinstance(e, (backup.BackupTooLarge, comments.CommentError)):
        return ApiError(400, str(e))
    if isinstance(e, OSError):
        if laufwerk.lost(e):
            return ApiError(503, laufwerk.sentence(e))
        if e.errno is None:   # mit eigenem Satz ausgelöst
            return ApiError(404 if isinstance(e, FileNotFoundError) else 409 if isinstance(e, FileExistsError) else 500, text)
        return ApiError(500, f"Dateifehler: {laufwerk.sentence(e)}")
    # Ein Satz kommt aus dem Kern, ein einzelnes Wort (KeyError: 'vault') ist ein Programmfehler.
    if isinstance(e, LookupError) and " " in text:
        return ApiError(404, text)
    if type(e) is ValueError and " " in text:
        return ApiError(400, text)
    return None


# --- Start, Puls und Merkzettel ------------------------------------------------------------------------------------
def db_of(home, vid: str) -> Path:
    return Path(home) / "vaults" / vid / "index.sqlite"


def vault_info(c: Call, v: config.VaultConfig) -> dict:
    out = {"id": v.id, "name": v.name, "reachable": einlesen.reachable(v.path), "indexed": schema_version(db_of(c.home, v.id)) > 0,
           **einlesen.progress(c.home, v.id), "brains": c.brains(v.id)}
    if not c.device:
        out.update(path=v.path, report=einlesen.report(c.home, v.id), pdf=pdftext.status(c.home, v.id),
                   settings={**{k: getattr(v, k) for k in config.SETTING_KEYS}, "catalog": bool(v.catalog_path)})
    return out


def _oldest_read(c: Call, vaults: list) -> str:
    """Von wann ist das, was dieser Mac zeigt? Zählt der Ordner, der am längsten nicht eingelesen wurde."""
    files = [db_of(c.home, v.id) for v in vaults]
    times = [f.stat().st_mtime for f in files if f.is_file()]
    return datetime.fromtimestamp(min(times)).isoformat(timespec="seconds") if times else ""


def _notes(c: Call) -> dict:
    """Der Merkzettel. Ein Gerät bekommt daraus nur Seiten, die es sehen darf."""
    out = state.load(c.home)
    if c.device:
        for key in state.LISTS:
            out[key] = {vid: [e for e in rows if c.sees(vid, e)] for vid, rows in out[key].items() if c.sees(vid)}
        if not c.sees(out["active_vault"], out["active_brain"]):
            out["active_vault"] = out["active_brain"] = ""
    return out


@route("GET", "/api/app", device=True)
def app_view(c: Call) -> dict:
    """Was die Oberfläche beim Start und nach einer Änderung braucht."""
    try:
        vaults, error = c.vaults(), ""
    except ValueError as e:
        vaults, error = [], str(e)
    out = {"version": __version__, "ort": ort.wording("mac", "nas"), "device": c.device, "state": _notes(c), "error": error,
           "vaults": [vault_info(c, v) for v in vaults], "ki": ki.about(c.home)}
    if c.services.nas:      # Der Mac antwortet nur selbst, wenn die NAS gerade weg ist.
        out.update(notstand=_oldest_read(c, vaults), nas_grund=c.services.nas.refused)
    if not c.device:
        out.update(settings=settings.load(c.home), trash=c.services.trash is not None,
                   claude=claude_code.known(c.home))    # fragt ein Fenster, das noch die Seiten von 1.3.0 zeigt. Fällt mit 1.5.0 weg
        if ort.on_nas():
            out.update(ruht=pflege.resting(c.home))
            if "claude" in ki.in_use(out["settings"]):     # ChatGPT meldet sich ohne Schlüssel an
                out.update(schluessel=schluessel.status(c.home, c.clock().date()))
    return out


def _running(run) -> dict:
    s = run.spec
    page = lambda rel: posixpath.splitext(f"{s['brain']}/{rel}" if s["brain"] not in ("", brains.FOLDER) else rel)[0]
    return {"id": run.id, "vault": s["vault"], "brain": s["brain"], "kind": s["kind"], "title": s["title"], "ki": s["ki"],
            "started": run.started.isoformat(timespec="seconds"), "checking": run.status != "running",
            "step": runs.step(run.events), "read": [page(p) for p in run.read[-200:]],
            "changed": [page(p) for p in run.changed[-200:]]}


@route("GET", "/api/pulse", device=True)
def pulse(c: Call) -> dict:
    """Kleine, häufige Frage der Oberfläche: Gibt es Neues, und was tut die KI gerade?"""
    return {"vaults": {v.id: {**einlesen.progress(c.home, v.id), "reachable": einlesen.reachable(v.path)}
                       for v in c.vaults()},
            "runs": [_running(r) for r in runs.active() if c.sees(r.spec["vault"], r.spec["brain"])], "ort": ort.wording("mac", "nas"), "notstand": c.services.nas is not None,
            "waiting": [{"vault": w["vault"], "brain": w["brain"], "count": len(w["dateien"]), "grund": w["grund"]}
                        for w in einarbeiten.waiting(c.home) if c.sees(w["vault"], w["brain"])],
            **_who(c)}


def _who(c: Call) -> dict:
    """Wer im Brain arbeitet und wer Fragen beantwortet. da: Ihr Programm liegt bereit."""
    now = ki.about(c.home)
    return {"ki": now["id"], "fragen": now["fragen"]["id"], "beide": now["beide"], **({} if c.device else {"da": now["da"], "fragen_da": now["fragen"]["da"]})}


@route("PUT", "/api/state")
def state_save(c: Call) -> dict:
    return state.save(c.home, c.body)


@route("GET", "/api/v/{vid}/brain", device=True)
def brain_view(c: Call) -> dict:
    v = c.vault()
    return {**brains.load(c.home, v.id)["views"][c.brain(v, whole=True)], "gen": einlesen.progress(c.home, v.id)["gen"]}


# --- Dateien im Ordner finden ------------------------------------------------------------------------------------
def disk_path(root: Path, rel: str):
    """Findet die Datei auf der Platte, auch wenn ihr Name dort anders zusammengesetzt ist (ä als a + ¨). Sonst None."""
    direct = root / rel
    if direct.exists() or direct.is_symlink():
        return direct
    cur = root
    for part in rel.split("/"):
        try:
            match = next((x for x in os.listdir(cur) if unicodedata.normalize("NFC", x) == part), None)
        except OSError:
            return None
        if match is None:
            return None
        cur = cur / match
    return cur


def safe_file(root: Path, rel: str):
    """Pfad einer Datei, die wirklich im Ordner liegt (nicht über eine Verknüpfung), sonst None."""
    p = disk_path(root, rel)
    if p is None or not p.is_file():
        return None
    real, base = os.path.realpath(p), os.path.realpath(root)
    inside = real.startswith(base.rstrip(os.sep) + os.sep)
    links = any(q.is_symlink() for q in (p, *p.parents) if q != root and root in q.parents)
    return p if inside and not links else None


def read_text(root: Path, rel: str):
    """Text einer Seite für die Korrekturen oder None (fehlt oder zu groß)."""
    p = safe_file(root, rel)
    if p is None or p.stat().st_size > comments.NOTE_MAX:
        return None
    return p.read_bytes().decode("utf-8", errors="replace")


def page_file(c: Call, v: config.VaultConfig, note_id: str) -> tuple:
    """(Pfad im Ordner, Pfad auf der Platte) einer eingelesenen Seite."""
    meta = note_meta(db_of(c.home, v.id), note_id)
    p = safe_file(c.root(v), meta["path"]) if meta and c.sees(v.id, meta["path"]) else None
    if p is None:
        raise ApiError(404, GONE)
    return meta["path"], p


def any_file(c: Call, v: config.VaultConfig, rel: str) -> Path:
    """Eine Datei, die beim Einlesen gesehen wurde: Bild, PDF oder ein Original in raw/."""
    root = c.root(v)
    known = asset_exists(db_of(c.home, v.id), rel) or any(
        rel in view["originals"] for view in brains.load(c.home, v.id)["views"].values())
    p = safe_file(root, rel) if known and c.sees(v.id, rel) else None
    if p is None:
        raise ApiError(404, "Datei nicht gefunden.")
    return p


@route("GET", "/api/v/{vid}/file/{path...}", device=True)
def file_view(c: Call) -> File:
    p = any_file(c, c.vault(), c.args["path"])
    return File(p, CONTENT_TYPES.get(p.suffix.lower(), DOWNLOAD))


def _chosen(c: Call, v: config.VaultConfig) -> Path:
    """Seite (id), Datei (path) oder Brain (brain) aus dem Rumpf als Pfad auf der Platte."""
    if "id" in c.body:
        return page_file(c, v, c.text("id"))[1]
    if "path" in c.body:
        return any_file(c, v, c.text("path"))
    brain = c.brain(v, whole=True)
    return c.root(v) / ("" if brain == brains.FOLDER else brain)


def hand_over(fn, path: Path, message: str) -> None:
    if fn is None:
        raise ApiError(409, "Das geht nur am Mac.")
    try:
        fn(str(Path(path).absolute()))
    except (OSError, subprocess.SubprocessError):
        raise ApiError(500, message) from None


@route("POST", "/api/v/{vid}/open")
def open_file(c: Call) -> dict:
    """Öffnet ein Dokument im Standardprogramm. Andere Dateien zeigt der Finder, damit ein Klick nichts startet."""
    p = _chosen(c, c.vault())
    document = p.suffix.lower() in DOCUMENTS
    hand_over(c.services.opener if document else c.services.revealer, p, "Die Datei ließ sich nicht öffnen.")
    return {"opened": document}


@route("POST", "/api/v/{vid}/where")
def where(c: Call) -> dict:
    """Wo liegt das im Ordner? So öffnet die Mac-App eine Datei, die der Kern auf der NAS kennt, über ihr eigenes Laufwerk."""
    v = c.vault()
    p = _chosen(c, v)
    return {"rel": unicodedata.normalize("NFC", p.relative_to(v.path).as_posix()), "document": p.suffix.lower() in DOCUMENTS}


@route("POST", "/api/v/{vid}/reveal")
def reveal(c: Call) -> dict:
    hand_over(c.services.revealer, _chosen(c, c.vault()), "Der Finder konnte das nicht zeigen.")
    return {"ok": True}


# --- Seiten --------------------------------------------------------------------------------------------------------
def read_page(c: Call, v: config.VaultConfig, note_id: str) -> tuple:
    """(Seite, Fingerabdruck). Ist der Ordner weg, kommt die Seite vom letzten Einlesen, ohne Fingerabdruck."""
    db = db_of(c.home, v.id)
    if schema_version(db) == 0:
        raise ApiError(409, "Dieser Ordner ist noch nicht eingelesen.")
    if einlesen.reachable(v.path):
        rel, p = page_file(c, v, note_id)
        return parse_note(rel, p.read_bytes(), v.title_keys, v.tag_keys), vaultwrite.fingerprint(p)
    old = note_copy(db, note_id)
    if old is None or not c.sees(v.id, old["path"]):
        raise ApiError(404, GONE)
    note = Note(id=note_id, path=old["path"], title=old["title"], tags=old["tags"], words=old["words"], body=old["body"],
                frontmatter=old["props"], body_line=None)
    return note, ""


def _render(c: Call, v: config.VaultConfig, note: Note):
    ctx = RenderContext(note.id, c.links(v.id), f"/api/v/{quote(v.id, safe='')}/file/")
    return render_markdown(note.body, ctx, first_line=note.body_line)


def _wikilink(note_id: str, ids) -> str:
    """[[Name]]; gibt es den Namen mehrfach, [[Pfad/Name]]."""
    name = posixpath.basename(note_id)
    same = sum(1 for i in ids if posixpath.basename(i).casefold() == name.casefold())
    return f"[[{name}]]" if same <= 1 else f"[[{note_id}]]"


_LINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")


def _sources(c: Call, v: config.VaultConfig, note: Note, here: bool) -> list:
    """Einträge des Quellen-Felds. kind: note (Seite), file (Original), found (Ordner o. Ä.), missing, text (kein Pfad)."""
    db, originals, out = db_of(c.home, v.id), set(), []
    for view in brains.load(c.home, v.id)["views"].values():
        originals.update(view["originals"])
    folder, index = posixpath.dirname(note.path), c.links(v.id)
    for text in care.source_entries(note.frontmatter.get(care.SOURCES_FIELD))[:50]:
        if link := _LINK.fullmatch(text):
            target, label = link[1].strip(), (link[2] or "").strip()
            page, _ = index.resolve_note(note.id, target)
            path = None if page else index.resolve_asset(note.id, target)
            if page:
                out.append({"text": label or note_meta(db, page)["title"], "kind": "note", "id": page})
            else:
                out.append({"text": label or target, **({"kind": "file", "path": path} if path else {"kind": "missing"})})
            continue
        if not care.is_path_like(text):
            out.append({"text": text, "kind": "text"})
            continue
        if here:
            rel = care.resolve_source(v.path, note.path, text)
        else:   # ohne den Ordner zählt, was beim letzten Einlesen da war
            parents = [folder, *(folder[:k] for k in range(len(folder) - 1, 0, -1) if folder[k] == "/"), ""]
            places = [posixpath.normpath(posixpath.join(p, text)) for p in parents]
            rel = next((p for p in places if p in originals or asset_exists(db, p) or note_meta(db, p.removesuffix(".md"))), None)
        if rel is None or not c.sees(v.id, rel):
            out.append({"text": text, "kind": "missing"})
        elif rel.lower().endswith(".md") and note_meta(db, rel[:-3]):
            out.append({"text": text, "kind": "note", "id": rel[:-3]})
        elif rel in originals or asset_exists(db, rel):
            out.append({"text": text, "kind": "file", "path": rel})
        else:
            out.append({"text": text, "kind": "found", "path": rel})
    return out


def _kind(home, vid: str, path: str) -> str:
    """page, core, source, archive, original oder other (in keinem Brain)."""
    rel = brains.owner([b["id"] for b in brains.load(home, vid)["list"] if b["kind"] == "brain"], path)
    return "other" if rel is None else brains.place(rel, path)[0]


@route("GET", "/api/v/{vid}/note", device=True)
def note_view(c: Call) -> dict:
    v, db = c.vault(), db_of(c.home, c.args["vid"])
    note, fp = read_page(c, v, c.q("id"))
    html = _render(c, v, note)
    text = lambda value: ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    seen = lambda rows: [n for n in rows if c.sees(v.id, n["id"])]
    corrections = {"open": 0, "comments": [], "fp": "", "path": ""}
    if fp:
        corrections = comments.list_for(Path(v.path), v.comment_dir, note.path, read_text(Path(v.path), note.path) or "")
    return {"id": note.id, "title": note.title, "path": note.path, "kind": _kind(c.home, v.id, note.path), "tags": note.tags,
            "words": note.words, "minutes": max(1, -(-note.words // WORDS_PER_MINUTE)),
            "properties": [[k, text(value)] for k, value in note.frontmatter.items()],
            "html": html.html, "headings": [list(h) for h in html.headings], "warnings": note.warnings + html.warnings,
            "links": seen(outlinks(db, note.id)), "backlinks": seen(backlinks(db, note.id)), "sources": _sources(c, v, note, bool(fp)),
            "wikilink": _wikilink(note.id, (n["id"] for n in seen(list_notes(db)))), "fp": fp, "cached": not fp,
            "corrections": corrections}


# --- Kurztext für einen Verweis ------------------------------------------------------------------------------------
@route("GET", "/api/v/{vid}/preview", device=True)
def preview(c: Call) -> dict:
    note, _ = read_page(c, c.vault(), c.q("id"))
    return {"id": note.id, "title": note.title, "text": plain_start(note.body)}


# --- Suche -----------------------------------------------------------------------------------------------------------
def _page_with(db: Path, path: str, sees) -> str:
    """Seite, die ein Bild einbindet und die der Anrufer sehen darf, sonst ""."""
    name = posixpath.basename(path)
    words, con = re.findall(r"\w+", posixpath.splitext(name)[0]), connect(db)
    if con is None or not words:
        return ""
    try:
        rows = con.execute("SELECT id, body FROM notes_fts WHERE notes_fts MATCH ? LIMIT 20", (f'body:"{" ".join(words)}"',))
        return next((nid for nid, body in rows if name in (body or "") and sees(nid)), "")
    except sqlite3.Error:
        return ""
    finally:
        con.close()


@route("GET", "/api/v/{vid}/search", device=True)
def search_view(c: Call) -> list:
    """Erst die Seiten, dann das Archiv und die Originale (auch nach Dateiname), zuletzt Text aus PDFs und Bildern."""
    v, q = c.vault(), c.q("q")
    brain, db = c.brain(v, whole=True), db_of(c.home, v.id)
    known = brains.load(c.home, v.id)
    rels = [b["id"] for b in known["list"] if b["kind"] == "brain"]
    mine = lambda path: brain == brains.FOLDER or brains.owner(rels, path) == brain
    pages, archive, originals, texts = [], [], [], []
    for h in search(db, q, limit=300, folder="" if brain == brains.FOLDER else brain):
        rel = brains.owner(rels, h["id"] + ".md")
        if not mine(h["id"] + ".md"):
            continue
        kind = "other" if rel is None else brains.place(rel, h["id"] + ".md")[0]
        {"original": originals, "archive": archive}.get(kind, pages).append({**h, "kind": kind})
    for h in pdftext.search(c.home, v.id, q, limit=100) if v.pdf_search or v.ocr else ():
        image = h["kind"] == "image"
        if (v.ocr if image else v.pdf_search) and mine(h["path"]) and asset_exists(db, h["path"]) and len(texts) < PDF_HITS:
            texts.append({"kind": h["kind"], "path": h["path"], "page": h["page"], "title": posixpath.basename(h["path"]),
                          "snippet": extract(" ".join(h["text"].split()), h["marks"]), "id": _page_with(db, h["path"], lambda nid: c.sees(v.id, nid)) if image else "",
                          "stage": h["stage"]})
    shown = {t["path"] for t in texts}
    files = [p for p in known["views"].get(brain, {}).get("originals", []) if p not in shown and not p.lower().endswith(".md")]
    named = [{"kind": "file", "id": "", "path": p, "title": posixpath.basename(p), "snippet": ""} for p in files
             if woerter.fits(q, posixpath.basename(p))]
    shown = pages[:PAGE_HITS] + archive[:ARCHIVE_HITS] + originals[:ORIGINAL_HITS]
    for h in shown:
        h["snippet"] = extract(plain(h.pop("body"), headings=True), h.pop("marks"))
    found = shown + named[:ORIGINAL_HITS] + texts
    if any(h.get("stage", 0) != woerter.NEAR for h in found):       # etwas passt ganz, dann braucht es die halben Treffer nicht
        found = [h for h in found if h.get("stage", 0) != woerter.NEAR]
    for h in found:
        stage = h.pop("stage", 0)
        if stage:     # die Wörter stehen anders da als eingegeben
            h["wort"] = " ".join(dict.fromkeys(unescape(w) for w in re.findall(r"<mark>(.*?)</mark>", h["snippet"])))
        if stage == woerter.NEAR:
            h["nah"] = True
    return found
