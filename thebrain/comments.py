"""Korrekturen zu Seiten: eine Markdown-Datei je Seite im Ordner „Kommentare“ des eingebundenen Ordners.

Die Seite selbst wird dabei nie verändert. Geschrieben wird nur über vaultwrite.write_comment_file (mit Fingerabdruck).
Format je Korrektur:

    ## 2026-11-30 17:12 · offen · k-7f3a
    Stelle: Zeile 12–14
    > Zitat
    <!-- umfeld: {"vor": "…", "nach": "…"} -->

    Text der Korrektur

Text vor der ersten Korrektur und alles, was von Hand in einem Abschnitt steht, bleibt beim Schreiben erhalten:
unveränderte Abschnitte werden Byte für Byte übernommen.
"""
import hashlib
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import vaultwrite

QUOTE_MAX = 500
CONTEXT_CHARS = 40
TEXT_MAX = 10_000
FILES_MAX = 2000
NOTE_MAX = 1024 * 1024
STATUSES = ("offen", "erledigt", "verworfen")

_HEAD = re.compile(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) · (offen|(?:erledigt|verworfen) (\d{4}-\d{2}-\d{2})) · "
                   r"(k-[0-9a-f]{4})[ \t]*$")
_PLACE = re.compile(r"^Stelle:\s*(?:ganze Notiz|Zeile (\d{1,7})(?:\s*[–-]\s*(\d{1,7}))?)\s*$")
_CONTEXT = re.compile(r"^<!-- umfeld: (\{.*\}) -->\s*$")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class CommentError(Exception):
    """Ungültige Eingabe (Meldung für die Oberfläche)."""


@dataclass
class Comment:
    id: str
    created: str                 # „JJJJ-MM-TT HH:MM“
    status: str = "offen"        # offen | erledigt | verworfen
    status_date: str = ""        # bei erledigt/verworfen
    line_from: "int | None" = None
    line_to: "int | None" = None
    quote: str = ""
    before: str = ""
    after: str = ""
    text: str = ""
    raw: "str | None" = None     # Original-Abschnitt, solange unverändert

    def heading(self) -> str:
        st = self.status if self.status == "offen" else f"{self.status} {self.status_date}"
        return f"## {self.created} · {st} · {self.id}"


@dataclass
class CommentFile:
    preamble: str = ""           # Kopf und Text vor der ersten Korrektur, unverändert
    comments: list = field(default_factory=list)


# --- Datei lesen und schreiben ---------------------------------------------------------------
def header(note_rel: str) -> str:
    return f"---\ntyp: kommentare\nnotiz: {note_rel}\n---\n"


def parse_file(text: str) -> CommentFile:
    text = text.lstrip("﻿").replace("\r\n", "\n")
    lines = text.split("\n")
    starts = [i for i, ln in enumerate(lines) if _HEAD.match(ln)]
    if not starts:
        return CommentFile(preamble=text)
    out = CommentFile(preamble="\n".join(lines[:starts[0]]) + "\n")
    for k, s in enumerate(starts):
        e = starts[k + 1] if k + 1 < len(starts) else len(lines)
        block = lines[s:e]
        raw = "\n".join(block)
        if e == len(lines):
            raw = raw.rstrip("\n")
        out.comments.append(_parse_block(block, raw + "\n"))
    return out


def _parse_block(block: list, raw: str) -> Comment:
    m = _HEAD.match(block[0])
    st = m.group(2).split(" ")[0]
    c = Comment(id=m.group(4), created=m.group(1), status=st, status_date=m.group(3) or "", raw=raw)
    i = 1
    if i < len(block) and _PLACE.match(block[i]):
        pm = _PLACE.match(block[i])
        if pm.group(1):
            c.line_from = int(pm.group(1))
            c.line_to = int(pm.group(2) or pm.group(1))
        i += 1
        quote = []
        while i < len(block) and block[i].startswith(">"):
            quote.append(block[i][2:] if block[i].startswith("> ") else block[i][1:])
            i += 1
        c.quote = "\n".join(quote)
        if i < len(block):
            cm = _CONTEXT.match(block[i])
            if cm:
                try:
                    ctx = json.loads(cm.group(1))
                    c.before, c.after = str(ctx.get("vor", ""))[:200], str(ctx.get("nach", ""))[:200]
                except (ValueError, AttributeError):
                    pass
                i += 1
    c.text = "\n".join(block[i:]).strip("\n")
    return c


def _escape_text(text: str) -> str:
    """Zeilen, die wie die Überschrift einer Korrektur aussehen, bekommen einen Rückstrich (sonst zerfällt die Datei)."""
    return "\n".join("\\" + ln if _HEAD.match(ln) else ln for ln in text.split("\n"))


def render_comment(c: Comment) -> str:
    parts = [c.heading()]
    if c.line_from is None:
        parts.append("Stelle: ganze Notiz")
    else:
        rng = str(c.line_from) if c.line_to in (None, c.line_from) else f"{c.line_from}–{c.line_to}"
        parts.append(f"Stelle: Zeile {rng}")
    if c.quote:
        parts.extend(("> " + q) if q else ">" for q in c.quote.split("\n"))
        ctx = json.dumps({"vor": c.before, "nach": c.after}, ensure_ascii=False).replace("-->", "--\\u003e")
        parts.append(f"<!-- umfeld: {ctx} -->")
    parts.append("")
    parts.append(_escape_text(c.text))
    return "\n".join(parts) + "\n"


def render_file(f: CommentFile) -> str:
    out = f.preamble if f.preamble.endswith("\n") else f.preamble + "\n"
    for c in f.comments:
        if c.raw is not None:
            out += c.raw  # unverändert: Byte für Byte wie gelesen
            continue
        if not out.endswith("\n\n"):
            out += "\n"
        out += render_comment(c)
    return out


# --- Verankerung ----------------------------------------------------------------------------------
_PREFIX = re.compile(r"^[ \t]{0,3}(?:(?:#{1,6}|>)[ \t]*)*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?(?:\[[ xX]\][ \t]+)?")
_LINK_TARGET = re.compile(r"\]\([^)\n]*\)")
_DROP = set("*_~[]`|#>=")


def _norm_char(ch: str) -> bool:
    return not ch.isspace() and ch not in _DROP


def normalize(text: str) -> str:
    """Leerraum und Markdown-Zeichen ausgeblendet (für Zitate aus der Anzeige)."""
    text = unicodedata.normalize("NFC", text or "")
    return "".join(ch for ch in _LINK_TARGET.sub("]", text) if _norm_char(ch))


def _body_start(lines: list) -> int:
    """Index der ersten Zeile nach dem Kopfbereich."""
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() in ("---", "..."):
                return i + 1
    return 0


def _norm_map(note_text: str):
    """Normalisierter Text der Seite (ohne Kopf) und je Zeichen die Zeile (ab 1) und die Stelle im Original."""
    lines = unicodedata.normalize("NFC", note_text.lstrip("﻿")).splitlines()
    chars, where = [], []
    for i in range(_body_start(lines), len(lines)):
        ln = lines[i]
        pre = _PREFIX.match(ln)
        rest = ln[pre.end():] if pre else ln
        offset = len(ln) - len(rest)
        drop = set()
        for m in _LINK_TARGET.finditer(rest):
            drop.update(range(m.start() + 1, m.end()))
        for j, ch in enumerate(rest):
            if j not in drop and _norm_char(ch):
                chars.append(ch)
                where.append((i + 1, offset + j))
    return "".join(chars), where, lines


def find_quote(note_text: str, quote: str, near: int):
    """Stelle des Zitats: (von, bis, vor, nach) oder None. Bei mehreren Treffern die Stelle nächst `near`."""
    q = normalize(quote)
    if not q:
        return None
    norm, where, lines = _norm_map(note_text)
    best = None
    i = norm.find(q)
    while i >= 0:
        lf, lt = where[i][0], where[i + len(q) - 1][0]
        dist = abs(lf - (near or 0))
        if best is None or dist < best[0]:
            best = (dist, i, lf, lt)
        i = norm.find(q, i + 1)
    if best is None:
        return None
    _, i, lf, lt = best
    (l1, c1), (l2, c2) = where[i], where[i + len(q) - 1]
    before = _context(lines, l1, c1, -1)
    after = _context(lines, l2, c2 + 1, 1)
    return lf, lt, before, after


def _context(lines: list, line: int, col: int, direction: int) -> str:
    """Bis zu CONTEXT_CHARS Zeichen vor (direction -1) bzw. nach (1) der Stelle, Zeilenumbrüche als Leerzeichen."""
    if direction < 0:
        text = " ".join(lines[max(0, line - 3):line - 1] + [lines[line - 1][:col]])
        return " ".join(text.split())[-CONTEXT_CHARS:]
    text = " ".join([lines[line - 1][col:]] + lines[line:line + 2])
    return " ".join(text.split())[:CONTEXT_CHARS]


def anchor(note_text: str, c: Comment):
    """Aktuelle Stelle (von, bis) einer Korrektur, ("ganze", None) für die ganze Seite, None = losgelöst."""
    if c.line_from is None:
        return "ganze", None
    if not c.quote:
        n = len(note_text.splitlines())
        if c.line_from > n:
            return None
        return c.line_from, min(c.line_to or c.line_from, n)
    hit = find_quote(note_text, c.quote, c.line_from)
    return None if hit is None else (hit[0], hit[1])


# --- Ablage ----------------------------------------------------------------------------------
def comment_rel(comment_dir: str, note_rel: str) -> str:
    return f"{vaultwrite.check_folder(comment_dir)}/{vaultwrite.check_rel(note_rel, known=True)}"


def _read(root: Path, rel: str):
    """(Inhalt, Fingerabdruck) einer Datei mit Korrekturen oder (None, "") wenn es sie nicht gibt."""
    try:
        p = vaultwrite.target(root, rel)
    except (ValueError, OSError):
        return None, ""
    if not p.is_file() or p.is_symlink():
        return None, ""
    data = p.read_bytes()
    if not vaultwrite.is_comment_file(data):
        raise CommentError(f"„{rel}“ ist keine Datei mit Korrekturen (im Kopf fehlt „typ: kommentare“).")
    return data.decode("utf-8", errors="replace"), vaultwrite.fingerprint(p)


def load(root: Path, comment_dir: str, note_rel: str):
    """(CommentFile, Fingerabdruck); ohne Datei eine leere mit Kopf und Fingerabdruck ""."""
    rel = comment_rel(comment_dir, note_rel)
    text, fp = _read(Path(root), rel)
    if text is None:
        return CommentFile(preamble=header(note_rel)), ""
    return parse_file(text), fp


def _save(root: Path, comment_dir: str, note_rel: str, f: CommentFile, expected: str) -> str:
    data = render_file(f).encode("utf-8")
    return vaultwrite.write_comment_file(Path(root), comment_dir, comment_rel(comment_dir, note_rel), data, expected)


def _check_text(text, required: bool = True) -> str:
    if not isinstance(text, str):
        raise CommentError("Schreib zuerst, was nicht stimmt.")
    text = _CONTROL.sub("", unicodedata.normalize("NFC", text.replace("\r\n", "\n"))).strip()
    if required and not text:
        raise CommentError("Schreib zuerst, was nicht stimmt.")
    if len(text) > TEXT_MAX:
        raise CommentError(f"Die Korrektur ist zu lang (höchstens {TEXT_MAX:,} Zeichen).".replace(",", "."))
    return text


def _check_expected(f_fp: str, expected) -> None:
    if (expected or "") != (f_fp or ""):
        raise vaultwrite.WriteConflict("Die Korrekturen wurden inzwischen geändert. Öffne die Seite neu.")


def new_id(note_rel: str, created: str, text: str, taken: set) -> str:
    """Kennung k-xxxx, eindeutig in der Datei (auch bei gleicher Uhrzeit)."""
    n = 0
    while True:
        h = hashlib.sha256(f"{note_rel}\n{created}\n{text}\n{n}".encode("utf-8")).hexdigest()[:4]
        kid = "k-" + h
        if kid not in taken:
            return kid
        n += 1


def add(root: Path, comment_dir: str, note_rel: str, note_text: str, quote: str, line, line_end, text: str,
        now, expected) -> dict:
    """Neue Korrektur. quote leer und line None = ganze Seite. Schreibt nur die Datei mit den Korrekturen."""
    text = _check_text(text)
    quote = _CONTROL.sub("", unicodedata.normalize("NFC", (quote or "").replace("\r\n", "\n"))).strip()
    quote = "\n".join(" ".join(q.split()) for q in quote.split("\n") if q.strip())[:QUOTE_MAX]
    f, fp = load(root, comment_dir, note_rel)
    _check_expected(fp, expected)
    created = now.strftime("%Y-%m-%d %H:%M")
    c = Comment(id=new_id(note_rel, created, text, {x.id for x in f.comments}), created=created, text=text)
    hint = _int_or_none(line)
    hint_end = _int_or_none(line_end)
    if quote or hint:
        hit = find_quote(note_text, quote, hint or 0) if quote else None
        if hit:
            c.line_from, c.line_to, c.before, c.after = hit
            c.quote = quote
        elif hint:
            # Zitat nicht im Quelltext (z. B. über Blöcke hinweg markiert): die Zeilen der Blöcke merken
            c.line_from, c.line_to = hint, max(hint, hint_end or hint)
    f.comments.append(c)
    new_fp = _save(root, comment_dir, note_rel, f, fp)
    return {"comment": comment_dict(c, note_text), "fp": new_fp}


def _int_or_none(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int) and 0 < v < 10_000_000:
        return v
    if isinstance(v, str) and v.isdigit() and 0 < int(v) < 10_000_000:
        return int(v)
    return None


def _find(f: CommentFile, kid: str) -> Comment:
    for c in f.comments:
        if c.id == kid:
            return c
    raise CommentError("Diese Korrektur gibt es nicht (mehr).")


def update_text(root: Path, comment_dir: str, note_rel: str, kid: str, text: str, expected) -> str:
    text = _check_text(text)
    f, fp = load(root, comment_dir, note_rel)
    _check_expected(fp, expected)
    c = _find(f, kid)
    c.text, c.raw = text, None
    return _save(root, comment_dir, note_rel, f, fp)


def set_status(root: Path, comment_dir: str, note_rel: str, kids, status: str, now, expected) -> str:
    """Status setzen (auch für mehrere Kennungen). Gelöscht wird nie; nur die Überschrift ändert sich."""
    if status not in STATUSES:
        raise CommentError("Unbekannter Status.")
    f, fp = load(root, comment_dir, note_rel)
    _check_expected(fp, expected)
    kids = [kids] if isinstance(kids, str) else list(kids)
    for kid in kids:
        c = _find(f, kid)
        c.status = status
        c.status_date = "" if status == "offen" else now.strftime("%Y-%m-%d")  # now nur für erledigt/verworfen
        if c.raw is not None:
            rest = c.raw.split("\n", 1)
            c.raw = c.heading() + ("\n" + rest[1] if len(rest) > 1 else "\n")
    return _save(root, comment_dir, note_rel, f, fp)


def mark_done(root: Path, comment_dir: str, note_rel: str, kids, now) -> list:
    """Nach dem Übernehmen einer Umsetzung: bekannte, offene Kennungen als erledigt markieren (frisch gelesen)."""
    f, fp = load(root, comment_dir, note_rel)
    known = [c.id for c in f.comments if c.id in set(kids or ()) and c.status == "offen"]
    if known:
        set_status(root, comment_dir, note_rel, known, "erledigt", now, fp)
    return known


def dismiss_open(root: Path, comment_dir: str, note_rel: str, now) -> list:
    """Alle offenen Korrekturen zu einer Seite verwerfen, weil sie gelöscht wurde. Nur die Überschriften ändern
    sich, die Datei bleibt. Liefert die verworfenen Kennungen."""
    f, fp = load(root, comment_dir, note_rel)
    ids = [c.id for c in f.comments if c.status == "offen"]
    if ids:
        set_status(root, comment_dir, note_rel, ids, "verworfen", now, fp)
    return ids


def reopen(root: Path, comment_dir: str, note_rel: str, kids) -> list:
    """Erledigte oder verworfene Korrekturen wieder öffnen (nach dem Zurücknehmen). Liefert die geöffneten Kennungen."""
    f, fp = load(root, comment_dir, note_rel)
    want = set(kids or ())
    ids = [c.id for c in f.comments if c.id in want and c.status != "offen"]
    if ids:
        set_status(root, comment_dir, note_rel, ids, "offen", None, fp)
    return ids


def move(root: Path, comment_dir: str, note_rel: str, new_rel: str) -> bool:
    """Die Seite heißt jetzt anders: Ihre Korrekturen ziehen mit um. False, wenn es keine gibt.
    Kam ein früherer Versuch nur bis zur Hälfte, macht dieser den Rest."""
    old = comment_rel(comment_dir, note_rel)
    text, fp = _read(Path(root), old)
    if text is not None:
        vaultwrite.move_file(root, old, comment_rel(comment_dir, new_rel), fp, comment_dir, known=True)
    f, fp = load(root, comment_dir, new_rel)
    if not fp:
        return False
    preamble = re.sub(r"(?m)^notiz:.*$", lambda _: f"notiz: {new_rel}", f.preamble, count=1)
    if preamble != f.preamble:
        f.preamble = preamble
        _save(root, comment_dir, new_rel, f, fp)
    return True


def comment_dict(c: Comment, note_text) -> dict:
    a = anchor(note_text, c) if note_text is not None else (c.line_from, c.line_to)
    whole = c.line_from is None
    detached = a is None
    return {"id": c.id, "created": c.created, "status": c.status, "status_date": c.status_date,
            "quote": c.quote, "before": c.before, "after": c.after, "text": c.text, "whole": whole,
            "detached": detached, "line_from": None if whole or detached else a[0],
            "line_to": None if whole or detached else a[1], "stored_from": c.line_from, "stored_to": c.line_to}


def list_for(root: Path, comment_dir: str, note_rel: str, note_text: str) -> dict:
    f, fp = load(root, comment_dir, note_rel)
    items = [comment_dict(c, note_text) for c in f.comments]
    return {"fp": fp, "path": comment_rel(comment_dir, note_rel), "comments": items,
            "open": sum(1 for c in items if c["status"] == "offen")}


def _note_of(text: str, rel_in_dir: str) -> str:
    """Pfad der Seite: aus `notiz:` im Kopf, sonst aus dem Dateipfad im Ordner der Korrekturen."""
    for ln in text.splitlines()[1:40]:
        if ln.strip() in ("---", "..."):
            break
        m = re.match(r"^notiz:\s*(.+?)\s*$", ln)
        if m:
            return unicodedata.normalize("NFC", m.group(1).strip("\"'"))
    return rel_in_dir


def list_all(root: Path, comment_dir: str, status: str, note_text_for) -> dict:
    """Alle Korrekturen im eingebundenen Ordner, nach Seite gruppiert. note_text_for(rel) liefert den Text oder None (fehlt)."""
    root = Path(root)
    try:
        base = vaultwrite.target(root, vaultwrite.check_folder(comment_dir))
    except (ValueError, OSError):
        return {"groups": [], "open": 0, "total": 0}
    groups, n_open, total, files = [], 0, 0, 0
    if base.is_dir() and not base.is_symlink():
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".")
                                 and not os.path.islink(os.path.join(dirpath, d)))
            for name in sorted(filenames):
                if not name.lower().endswith(".md") or name.startswith("."):
                    continue
                p = Path(dirpath) / name
                if p.is_symlink() or files >= FILES_MAX:
                    continue
                files += 1
                try:
                    data = p.read_bytes()
                except OSError:
                    continue
                if not vaultwrite.is_comment_file(data):
                    continue
                text = data.decode("utf-8", errors="replace")
                rel_in = unicodedata.normalize("NFC", p.relative_to(base).as_posix())
                note_rel = _note_of(text, rel_in)
                note_text = note_text_for(note_rel)
                items = [comment_dict(c, note_text) for c in parse_file(text).comments]
                n_open += sum(1 for c in items if c["status"] == "offen")
                total += len(items)
                shown = [c for c in items if status == "alle" or c["status"] == status]
                if shown:
                    groups.append({"note": note_rel, "missing": note_text is None, "comments": shown})
    groups.sort(key=lambda g: (g["note"].casefold(), g["note"]))
    return {"groups": groups, "open": n_open, "total": total}
