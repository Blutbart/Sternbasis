"""Die Werkbank: fünf Werkzeuge, mit denen ChatGPT im Brain liest und schreibt. Etwas anderes hat es nicht.

Codex startet dieses Programm für jeden Lauf neu und spricht mit ihm über Standardein- und -ausgabe (Model Context
Protocol, eine JSON-Zeile je Nachricht). Eine Befehlszeile bekommt Codex nicht (codex.py). Was hier abgelehnt wird,
geschieht also nicht, ganz gleich, was die KI versucht oder was in einem Original steht.

- Gelesen wird nur im Brain. Versteckte Dateien, Verknüpfungen und was unter „Nicht einlesen“ steht, gibt es hier nicht.
- Geschrieben wird nur auf der Stufe „bearbeiten“, nur in `wiki/`, nur Seiten (`.md`).
- Eine vorhandene Seite lässt sich erst ändern, wenn sie in diesem Lauf gelesen wurde und seitdem niemand sonst daran war.
- Verglichen werden die Namen so, wie die Dateien auf der Platte heißen, ohne Groß- und Kleinschreibung.
"""
import base64
import fcntl
import fnmatch
import json
import os
import re
import signal
import stat
import sys
import threading
import unicodedata
from pathlib import Path

from . import __version__, buero, config, laufwerk, pdftext
from . import vaultwrite as vw
from .pruefung import key
from .scan import rule_matcher

OUT_MAX = 22_000            # Zeichen je Antwort: mehr als rund 10.000 Wortstücke schneidet Codex mitten im Text ab
LINE_MAX = 4_000            # Längere Zeilen kommen umbrochen, außer auf Seiten, die hier jemand ändern darf
LIST_MAX = 400
HITS_MAX = 100
HIT_CHARS = 300
TEXT_MAX = 20 * 1024 * 1024
SEARCH_MAX = 2 * 1024 * 1024        # größere Textdateien durchsucht niemand
PAGE_MAX = 1024 * 1024
IMAGE_MAX = 5 * 1024 * 1024
SEARCH_SECONDS = 30
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
OFFICE = (".docx", ".xlsx", ".pptx")
RULE_NAMES = ("AGENTS.md", "CLAUDE.md", "CLAUDE.local.md")
LOCKED = "Gesperrt: "         # damit beginnt jede Antwort auf etwas Verbotenes
UNSURE = "Vielleicht steht es trotzdem schon auf der Seite, sieh nach. "     # beim Schreiben brach etwas ab
ENOUGH = "Die Obergrenze an Schritten ist erreicht. Lies nichts mehr, sondern schließ jetzt ab: "
PROTOCOL = "2025-06-18"
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

_TEXT = {"type": "string"}
_SEITE = {"type": "string", "description": "Pfad ab dem Ordner des Brains, zum Beispiel wiki/start.md"}


def _tool(name: str, what: str, needed: tuple, reads: bool = True, **props) -> dict:
    return {"name": name, "description": what, "annotations": {"readOnlyHint": reads, "destructiveHint": False, "openWorldHint": False},
            "inputSchema": {"type": "object", "properties": props, "required": list(needed), "additionalProperties": False}}


READ_TOOLS = (
    _tool("lesen", "Liest eine Datei im Brain: Seiten, Text, PDF, Word, Excel, PowerPoint und Bilder. Lange Dateien kommen in Stücken, am "
          "Ende steht dann, mit welcher Zeile es weitergeht.", ("seite",), seite=_SEITE,
          ab={"type": "integer", "description": "Erste Zeile, ab 1"}),
    _tool("auflisten", "Zeigt, was in einem Ordner liegt. Mit muster alle passenden Dateien, auch in Unterordnern.", (),
          ordner={"type": "string", "description": "Leer für den ganzen Ordner"},
          muster={"type": "string", "description": "Zum Beispiel *.md oder *ofen*"}),
    _tool("suchen", "Sucht in allen Texten und in schon gelesenen PDFs, ohne Groß- und Kleinschreibung.", ("text",), text=_TEXT, ordner=_TEXT,
          regex={"type": "boolean", "description": "text ist ein regulärer Ausdruck"}),
)
WRITE_TOOLS = (
    _tool("aendern", "Ersetzt auf einer Seite in wiki/ eine Stelle. alt muss genau so dastehen, mit Umbrüchen, und nur einmal vorkommen.",
          ("seite", "alt", "neu"), False, seite=_SEITE, alt=_TEXT, neu=_TEXT,
          alle={"type": "boolean", "description": "alle Stellen ersetzen, an denen alt vorkommt"}),
    _tool("schreiben", "Legt eine neue Seite in wiki/ an oder ersetzt eine, die vorher ganz gelesen wurde.", ("seite", "inhalt"), False,
          seite=_SEITE, inhalt=_TEXT),
)


class Refused(Exception):
    """Das geht hier nicht, mit Satz für die KI. locked: Es ist verboten und nicht nur misslungen."""

    def __init__(self, text: str, locked: bool = False):
        super().__init__(text)
        self.locked = locked


class Bench:
    """Ein Lauf an der Werkbank. job: siehe codex.py. stop: Gibt es diese Datei, wird nichts mehr geschrieben."""

    def __init__(self, job: dict, stop: "Path | None" = None):
        self.root, self.brain = Path(job["root"]), unicodedata.normalize("NFC", job["brain"])
        self.folder = config.on_disk(self.root / job["brain"]) if job["brain"] else self.root
        self.may_write, self.most = job["level"] == "bearbeiten", int(job["calls"])
        self.home, self.vault, self.stop = job["home"], job["vault"], stop
        self._matches = rule_matcher(job["hidden"])
        self._needs = set(map(key, job["needs"]))       # hat der Mensch selbst übergeben
        self.calls, self.seen = 0, {}       # seen: Schlüssel der Seite → [Fingerabdruck, gelesen bis Zeile, Zeilen]
        self.tools = (*READ_TOOLS, *(WRITE_TOOLS if self.may_write else ()))

    # --- Aufrufen ---------------------------------------------------------------------------------------------------
    def call(self, name: str, args) -> tuple:
        """(Inhalt der Antwort, ist es ein Fehler?)"""
        tool = next((t for t in self.tools if t["name"] == name), None)
        if tool is None:
            return _say(f"Das Werkzeug „{str(name)[:40]}“ gibt es hier nicht."), True
        try:
            args = _checked(tool["inputSchema"], args)
            self.calls += 1
            if self.calls > self.most and tool in READ_TOOLS or self.calls > 2 * self.most:
                raise Refused(ENOUGH + ("Trag ein, was noch fehlt, und antworte dann nach dem Schema." if self.may_write else
                                        "Antworte mit dem, was du weißt, und sag, was offen bleibt."))
            return getattr(self, "_" + name)(**args), False
        except Refused as e:
            return _say((LOCKED if e.locked else "") + str(e)), True
        except vw.WriteConflict:
            return _say("Die Seite hat inzwischen jemand anders geändert. Lies sie noch einmal und ändere dann."), True
        except (ValueError, FileExistsError) as e:
            return _say(laufwerk.sentence(e)), True
        except Exception as e:  # noqa: BLE001 – eine einzige kaputte Datei darf nicht den ganzen Lauf beenden
            told = laufwerk.sentence(e) if isinstance(e, OSError) else "Das ging nicht. Versuch es anders oder lass es weg."
            return _say(("" if tool in READ_TOOLS else UNSURE) + told), True

    # --- Pfade ------------------------------------------------------------------------------------------------------
    def _parts(self, value: str) -> list:
        text = unicodedata.normalize("NFC", value).strip()
        if _CONTROL.search(text) or "\\" in text:
            raise Refused("Dieser Pfad ist ungültig.")
        parts = [p for p in text.split("/") if p not in ("", ".")]
        own = self.brain.split("/") if self.brain else []
        if own and [key(p) for p in parts[:len(own)]] == [key(p) for p in own] and not os.path.lexists(self.folder / parts[0]):
            parts = parts[len(own):]        # ab dem eingebundenen Ordner statt ab dem Brain
        if any(p.startswith(".") for p in parts):
            raise Refused("Außerhalb des Brains und in versteckten Ordnern gibt es hier nichts.", locked=True)
        return parts

    def _find(self, value: str) -> tuple:
        """(Pfad ab dem Brain, voller Pfad, was davon fehlt). Die Namen sind die von der Platte, denn an ihnen hängen die Sperren."""
        parts, found, cur = self._parts(value), [], self.folder
        for k, part in enumerate(parts):
            names = os.listdir(cur) if cur.is_dir() else []
            name = part if part in names else next((n for n in sorted(names) if unicodedata.normalize("NFC", n) == part), None)
            # „Quellen“ und „quellen“ sind auf dem Mac dasselbe. Auf der NAS entstünde sonst ein zweiter Ordner daneben.
            name = name or next((n for n in sorted(names) if key(n) == key(part)), None)
            if name is None and os.path.lexists(cur / part):
                raise Refused("Dieser Pfad ist ungültig.", locked=True)
            if name is None:
                return "/".join([*found, *parts[k:]]), cur.joinpath(*parts[k:]), parts[k:]
            cur /= name
            found.append(unicodedata.normalize("NFC", name))
            if cur.is_symlink():
                raise Refused("Verknüpfungen werden hier nicht verfolgt.", locked=True)
        return "/".join(found), cur, []

    def where(self, value: str) -> str:
        """Derselbe Pfad, so wie er auf der Platte heißt, für das Protokoll."""
        try:
            return self._find(value)[0] or value
        except (Refused, OSError):
            return value

    def _in_vault(self, rel: str) -> str:
        return f"{self.brain}/{rel}" if self.brain and rel else self.brain or rel

    def _hidden(self, rel: str, folder: bool = False) -> bool:
        path = self._in_vault(rel)
        return key(path) not in self._needs and self._matches(path + ("/" if folder else ""))

    def _existing(self, value: str, folder: bool = False) -> tuple:
        rel, path, missing = self._find(value)
        if self._hidden(rel, folder) or (missing and self._hidden(rel, True)):
            raise Refused("Das steht unter „Nicht einlesen“.", locked=True)
        if missing:
            raise Refused(f"„{rel}“ gibt es nicht. Sieh mit auflisten nach, wie es heißt.")
        if folder != path.is_dir():
            raise Refused(f"„{rel}“ ist {'kein Ordner' if folder else 'ein Ordner. Nimm auflisten'}.")
        if not folder and not stat.S_ISREG(os.lstat(path).st_mode):
            raise Refused(f"„{rel}“ ist keine gewöhnliche Datei.", locked=True)
        return rel, path

    def _walk(self, rel: str, top: Path):
        """(Pfad ab dem Brain, voller Pfad) aller sichtbaren Dateien darin."""
        for dirpath, dirs, names in os.walk(top):
            here = unicodedata.normalize("NFC", Path(os.path.relpath(dirpath, self.folder)).as_posix())
            here = "" if here == "." else here + "/"
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(dirpath, d))
                             and not self._hidden(here + d, True))
            for name in sorted(names):
                path, inside = os.path.join(dirpath, name), here + unicodedata.normalize("NFC", name)
                if (not name.startswith(".") and not os.path.islink(path) and os.path.isfile(path)      # Fehlt das Recht, ist sie nicht da.
                        and not self._hidden(inside)):
                    yield inside, Path(path)

    # --- Lesen -------------------------------------------------------------------------------------------------------
    def _lesen(self, seite: str, ab: int = 1) -> list:
        rel, path = self._existing(seite)
        kind, st = path.suffix.lower(), path.stat()
        if kind in IMAGES:
            return self._image(rel, path, st, IMAGES[kind])
        if kind == ".pdf":
            text = self._pdf(rel, path, st)
        elif kind in OFFICE:
            text = buero.text(path)
            if text is None:
                raise Refused(f"„{rel}“ ließ sich nicht lesen.")
        else:
            if st.st_size > TEXT_MAX:
                raise Refused(f"„{rel}“ ist zu groß zum Lesen.")
            before = vw.fingerprint(path)
            data = path.read_bytes()
            if b"\x00" in data[:8192]:
                raise Refused(f"„{rel}“ ist keine Textdatei. Für dieses Format gibt es hier kein Werkzeug.")
            text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
            if self._may_change(rel):
                self._remember(rel, before, ab, text)
        return self._piece(rel, self._lines_of(rel, text), ab)

    def _may_change(self, rel: str) -> bool:
        return self.may_write and key(rel).startswith("wiki/") and key(rel).endswith(".md")

    def _lines_of(self, rel: str, text: str) -> list:
        """Die Zeilen, wie sie hier zählen. Ein Mitschnitt ist oft eine einzige lange Zeile und wäre sonst nie ganz zu lesen. Wer
        eine Seite ändert, braucht sie dagegen Zeichen für Zeichen."""
        lines = text.split("\n")
        return lines if self._may_change(rel) else [piece for line in lines for piece in _folded(line)]

    def _remember(self, rel: str, fp: str, start: int, text: str) -> None:
        """Bis zu welcher Zeile kennt die KI diese Fassung? Nur was sie ganz kennt, darf sie ersetzen. Eine gekürzte Zeile kennt sie
        nicht."""
        known, lines = self.seen.get(key(rel)), text.split("\n")
        until = known[1] if known and known[0] == fp else 0
        last = self._last(lines, start)
        last = next((n - 1 for n in range(start, last + 1) if len(lines[n - 1]) > OUT_MAX), last)
        self.seen[key(rel)] = [fp, max(until, last) if start <= until + 1 else until, len(lines)]

    @staticmethod
    def _last(lines: list, start: int) -> int:
        """Die letzte Zeile, die ab start noch in eine Antwort passt."""
        size, last = 0, start - 1
        for line in lines[start - 1:]:
            size += min(len(line), OUT_MAX) + 1
            if size > OUT_MAX and last >= start:
                break
            last += 1
        return last

    def _piece(self, rel: str, lines: list, start: int) -> list:
        if not any(map(str.strip, lines)):
            return _say(f"(„{rel}“ ist leer.)")
        if not 1 <= start <= len(lines):
            raise Refused(f"„{rel}“ hat {len(lines)} Zeilen.")
        last = self._last(lines, start)
        out = _say("\n".join(line[:OUT_MAX] for line in lines[start - 1:last]))
        if len(lines[start - 1]) > OUT_MAX:     # eine so lange Zeile kommt immer allein
            out += _say(f"(Zeile {start} ist zu lang und steht hier nur bis zum {OUT_MAX}. Zeichen.)")
        if last < len(lines):
            out += _say(f"(Zeile {start} bis {last} von {len(lines)}. Weiter mit ab={last + 1}.)")
        return out

    def _pdf(self, rel: str, path: Path, st) -> str:
        pages = pdftext.pages_of(self.home, self.vault, self._in_vault(rel), st)
        if not pages:
            runner = pdftext.default_runner()
            if runner is None:
                raise Refused("PDF lesen geht hier gerade nicht.")
            try:
                found = runner(str(path))
                if not any(p.strip() for p in found):
                    found = runner(str(path), "ocr")["pages"]
            except pdftext.PdfError as e:
                raise Refused(f"„{rel}“ ließ sich nicht lesen: {e}.") from None
            pages = list(enumerate(found, 1))
        text = "\n\n".join(f"(Seite {n})\n{t.strip()}" for n, t in pages if t.strip())
        if not text:
            raise Refused(f"In „{rel}“ steht kein lesbarer Text.")
        return text

    def _image(self, rel: str, path: Path, st, mime: str) -> list:
        text = "\n".join(t for _, t in pdftext.pages_of(self.home, self.vault, self._in_vault(rel), st) or [])
        found = _say(f"Text in diesem Bild:\n{text[:OUT_MAX]}") if text.strip() else []
        if st.st_size > IMAGE_MAX:
            if not found:
                raise Refused(f"„{rel}“ ist zu groß zum Ansehen.")
            return found
        return [{"type": "image", "data": base64.b64encode(path.read_bytes()).decode("ascii"), "mimeType": mime}, *found]

    def _auflisten(self, ordner: str = "", muster: str = "") -> list:
        rel, top = self._existing(ordner, folder=True)
        if muster:
            wanted = key(muster.strip().removeprefix("**/"))
            match = lambda p: fnmatch.fnmatchcase(key(p), wanted) or fnmatch.fnmatchcase(key(p.rpartition("/")[2]), wanted)
            rows = [p for p, _ in self._walk(rel, top) if match(p)]
        else:
            count, rows = {}, []
            skip = len(rel) + 1 if rel else 0
            for p, _ in self._walk(rel, top):
                name, deeper, _ = p[skip:].partition("/")
                if deeper:
                    count[name] = count.get(name, 0) + 1
                else:
                    rows.append(p)
            rows = [f"{p[:skip]}{name}/ ({n} {'Datei' if n == 1 else 'Dateien'})" for p in [f"{rel}/" if rel else ""]
                    for name, n in sorted(count.items())] + rows
        if not rows:
            return _say("Nichts gefunden." if muster else "Der Ordner ist leer.")
        return _say("\n".join(rows[:LIST_MAX]) + (f"\n(und {len(rows) - LIST_MAX} weitere)" if len(rows) > LIST_MAX else ""))

    def _suchen(self, text: str, ordner: str = "", regex: bool = False) -> list:
        if not text.strip():
            raise Refused("Wonach soll gesucht werden?")
        try:
            hit = re.compile(text if regex else re.escape(unicodedata.normalize("NFC", text)), re.I).search
        except re.error as e:
            raise Refused(f"Diesen regulären Ausdruck versteht die Suche nicht: {e}.") from None
        rel, top = self._existing(ordner, folder=True)
        rows, more = [], 0
        with _limit(SEARCH_SECONDS):
            for place, line in self._lines(rel, top):
                found = hit(line)
                if found and len(rows) < HITS_MAX:
                    start = max(0, found.start() - HIT_CHARS // 3) if len(line) > HIT_CHARS else 0
                    rows.append(f"{place(found.start())}: {'…' * bool(start)}{' '.join(line[start:start + HIT_CHARS].split())}")
                elif found:
                    more += 1
        if not rows:
            return _say("Nichts gefunden.")
        return _say("\n".join(rows)[:OUT_MAX] + (f"\n(und {more} weitere Stellen)" if more else ""))

    def _lines(self, rel: str, top: Path):
        """(Stelle, Zeile) aller Texte in diesem Ordner. Stelle macht aus der Fundstelle in der Zeile „Datei:Zeile“, so gezählt wie
        in lesen."""
        for p, path in self._walk(rel, top):
            try:
                if path.suffix.lower() in (*IMAGES, *OFFICE, ".pdf") or path.stat().st_size > SEARCH_MAX:
                    continue
                data = path.read_bytes()
            except OSError:
                continue
            if b"\x00" not in data[:8192]:
                count = 1
                for line in unicodedata.normalize("NFC", data.decode("utf-8-sig", errors="replace")).replace("\r\n", "\n").split("\n"):
                    pieces = self._lines_of(p, line)
                    yield lambda at, first=count, pieces=pieces: f"{p}:{first + _piece_at(pieces, at)}", line
                    count += len(pieces)
        skip = len(self.brain) + 1 if self.brain else 0
        for path, page, body in pdftext.all_pages(self.home, self.vault, self._in_vault(rel)):
            p = path[skip:]
            if not self._hidden(p) and not any(part.startswith(".") for part in p.split("/")):
                for line in body.splitlines():
                    yield lambda at: f"{p} (Seite {page})" if page else p, line

    # --- Schreiben ---------------------------------------------------------------------------------------------------
    def _page(self, value: str) -> tuple:
        """Wie _find, aber nur für das, was sich hier schreiben lässt."""
        rel, path, missing = self._find(value)
        if key(rel.partition("/")[0]) != "wiki" or "/" not in rel:
            raise Refused("Geschrieben wird nur auf Seiten in wiki/. Originale und Regeln bleiben, wie sie sind.", locked=True)
        if not rel.lower().endswith(".md"):
            raise Refused("Geschrieben werden nur Seiten mit der Endung .md.", locked=True)
        if self._hidden(rel) or self._hidden(rel, True):
            raise Refused("Das steht unter „Nicht einlesen“.", locked=True)
        if not missing and not stat.S_ISREG(os.lstat(path).st_mode):
            raise Refused(f"„{rel}“ ist keine Seite.", locked=True)
        # Solche Dateien liest eine KI von selbst als Anweisung. „claude.md“ kann dagegen eine Seite über Claude sein.
        if path.name in RULE_NAMES or missing and key(path.name) in map(key, RULE_NAMES):
            raise Refused("Regeln für die KI ändert nur der Mensch.", locked=True)
        if self.stop is not None and (self.stop.exists() or not self.stop.parent.exists()):
            raise Refused("Der Lauf ist zu Ende.", locked=True)
        return rel, path, bool(missing)

    def _known(self, rel: str, whole: bool) -> str:
        known = self.seen.get(key(rel))
        if not known:
            raise Refused(f"Lies „{rel}“ zuerst.")
        if whole and known[1] < known[2]:
            raise Refused(f"Von „{rel}“ kennst du erst {known[1]} von {known[2]} Zeilen. Lies den Rest, oder nimm aendern für einzelne Stellen.")
        return known[0]

    def _text(self, rel: str, data: bytes) -> str:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Refused(f"„{rel}“ enthält Zeichen, die sich nicht sicher ändern lassen.") from None

    def _put(self, rel: str, path: Path, text: str, expected: str) -> None:
        """Ersetzt den Inhalt. Zeilenenden und BOM bleiben, wie sie waren."""
        old = path.read_bytes()
        self._text(rel, old)        # was sich nicht lesen lässt, ginge beim Ersetzen verloren
        if b"\r\n" in old:
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        data = (b"\xef\xbb\xbf" if old.startswith(b"\xef\xbb\xbf") else b"") + text.encode("utf-8")
        _small(data)
        fp = vw.replace_file(self.root, self._in_vault(rel), data, expected)
        lines = text.count("\n") + 1
        self.seen[key(rel)] = [fp, lines, lines] if self.seen[key(rel)][1] >= self.seen[key(rel)][2] else [fp, 0, lines]

    def _aendern(self, seite: str, alt: str, neu: str, alle: bool = False) -> list:
        rel, path, new = self._page(seite)
        if new:
            raise Refused(f"„{rel}“ gibt es noch nicht. Nimm schreiben.")
        expected = self._known(rel, whole=False)
        text = self._text(rel, path.read_bytes()).replace("\r\n", "\n")
        alt, neu = alt.replace("\r\n", "\n"), neu.replace("\r\n", "\n")
        count = text.count(alt) if alt else 0
        if not count:
            raise Refused(f"Diese Stelle steht nicht genau so auf „{rel}“. Lies nach und nimm den Text Zeichen für Zeichen.")
        if count > 1 and not alle:
            raise Refused(f"Diese Stelle kommt auf „{rel}“ {count}-mal vor. Nimm mehr Text davor und danach dazu, oder alle=true.")
        if alt == neu:
            raise Refused("alt und neu sind gleich.")
        self._put(rel, path, text.replace(alt, neu), expected)
        return _say(f"Geändert: {rel}" + (f", {count} Stellen" if count > 1 else ""))

    def _schreiben(self, seite: str, inhalt: str) -> list:
        rel, path, new = self._page(seite)
        if not inhalt.strip():
            raise Refused("Eine leere Seite schreibt hier niemand. Gelöscht wird nichts.")
        if new:
            text = inhalt.replace("\r\n", "\n")
            data = text.encode("utf-8")
            _small(data)
            made = vw.create_file(self.root, self._in_vault(rel), data)
            lines = text.count("\n") + 1
            self.seen[key(rel)] = [vw.fingerprint(made), lines, lines]
            return _say(f"Angelegt: {rel}")
        self._put(rel, path, inhalt, self._known(rel, whole=True))
        return _say(f"Ersetzt: {rel}")


def _say(text: str) -> list:
    return [{"type": "text", "text": text}]


def _folded(line: str) -> list:
    """Eine zu lange Zeile in Stücken, möglichst an einem Leerzeichen getrennt. Es geht kein Zeichen verloren."""
    out = []
    while len(line) > LINE_MAX:
        cut = line.rfind(" ", LINE_MAX // 2, LINE_MAX) + 1 or LINE_MAX
        out.append(line[:cut])
        line = line[cut:]
    return [*out, line]


def _piece_at(pieces: list, at: int) -> int:
    """In welchem Stück liegt dieses Zeichen?"""
    for n, piece in enumerate(pieces):
        at -= len(piece)
        if at < 0:
            return n
    return len(pieces) - 1


def _small(data: bytes) -> None:
    if len(data) > PAGE_MAX:
        raise Refused("Die Seite würde zu groß. Teil sie auf.")
    if b"\x00" in data:
        raise Refused("Der Text enthält ein ungültiges Zeichen.")


def _checked(schema: dict, args) -> dict:
    """Nur die Angaben aus dem Schema, mit dem richtigen Typ."""
    if not isinstance(args, dict):
        raise Refused("Die Angaben fehlen.")
    kinds, props = {"string": str, "integer": int, "boolean": bool}, schema["properties"]
    args = {k: v for k, v in args.items() if v is not None}
    for name in schema["required"]:
        if name not in args:
            raise Refused(f"Die Angabe „{name}“ fehlt.")
    for name, value in args.items():
        if name not in props:
            raise Refused(f"Die Angabe „{str(name)[:40]}“ gibt es nicht. Erlaubt: {', '.join(props)}.")
        if type(value) is not kinds[props[name]["type"]]:
            raise Refused(f"Die Angabe „{name}“ hat den falschen Typ.")
    return args


class _limit:
    """Bricht nach so vielen Sekunden ab. Ein ungeschickter regulärer Ausdruck rechnet sonst ewig."""

    def __init__(self, seconds: float):
        self.seconds, self.on = seconds, threading.current_thread() is threading.main_thread()

    def _late(self, *_):
        raise Refused("Diese Suche dauert zu lange. Such nach einem einfacheren Text oder in einem kleineren Ordner.")

    def __enter__(self):
        if self.on:
            self.before = signal.signal(signal.SIGALRM, self._late)
            signal.setitimer(signal.ITIMER_REAL, self.seconds)

    def __exit__(self, *_):
        if self.on:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self.before)


# --- Gespräch mit Codex -------------------------------------------------------------------------------------------------
def answer(bench: Bench, message) -> "dict | None":
    """Die Antwort auf eine Nachricht. None, wenn keine erwartet wird."""
    if not isinstance(message, dict) or "id" not in message or "method" not in message:
        return None
    method, params = message["method"], message.get("params")
    params = params if isinstance(params, dict) else {}
    out = {"jsonrpc": "2.0", "id": message["id"]}
    if method == "initialize":
        version = params.get("protocolVersion")
        return {**out, "result": {"protocolVersion": version if isinstance(version, str) else PROTOCOL, "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "sternbasis", "version": __version__}}}
    if method == "ping":
        return {**out, "result": {}}
    if method == "tools/list":
        return {**out, "result": {"tools": list(bench.tools)}}
    if method == "tools/call":
        content, failed = bench.call(params.get("name"), params.get("arguments") or {})
        return {**out, "result": {"content": content, "isError": failed}}
    return {**out, "error": {"code": -32601, "message": "Das gibt es hier nicht."}}


def serve(bench: Bench, source, goal) -> None:
    for line in source:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        reply = answer(bench, message)
        if reply is not None:
            goal.write(json.dumps(reply, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
            goal.flush()


def main(job_file: str) -> None:
    """Aufruf durch Codex, siehe codex.py. Der Ordner des Auftrags zeigt der App mit einer Sperre, dass hier noch jemand
    arbeitet. Auf SIGTERM hört die Werkbank nicht: Was sie gerade schreibt, schreibt sie fertig. Danach fehlt Codex am
    anderen Ende, und sie hört auf."""
    folder = Path(job_file).parent
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    with open(folder / BUSY, "w", encoding="utf-8") as busy:
        fcntl.flock(busy, fcntl.LOCK_EX)
        job = json.loads(Path(job_file).read_text(encoding="utf-8"))
        os.environ.update(job["umgebung"])
        try:
            serve(Bench(job, folder / STOP), sys.stdin.buffer, sys.stdout.buffer)
        except BrokenPipeError:
            pass


BUSY, STOP = "offen", "ende"        # Dateien im Ordner des Auftrags
