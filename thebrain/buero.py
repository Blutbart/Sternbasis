"""Text aus Word-, Excel- und PowerPoint-Dateien, weil Claude Code diese Formate nicht selbst lesen kann.

Nur die Standardbibliothek. Die Dateien kommen von außen: feste Grenzen beim Auspacken, keine XML-Vorspänne.
Was sich nicht lesen lässt, liefert None.
"""
import re
import zipfile
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree

EXTENSIONS = (".docx", ".xlsx", ".pptx")
PART_MAX = 20 * 1024 * 1024   # Bytes je Teil nach dem Auspacken
TEXT_MAX = 60_000             # Zeichen je Datei
ROWS_MAX = 2000               # Zeilen je Tabellenblatt
DATE_FORMATS = {*range(14, 18), 22}
_HEADING = re.compile(r"(?:heading|berschrift)\s*([1-6])$", re.I)
_CELL = re.compile(r"([A-Z]{1,3})\d+$")


class _Bad(Exception):
    pass


def _name(e) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _attr(e, name: str) -> str:
    return next((v for k, v in e.attrib.items() if k.rsplit("}", 1)[-1] == name), "")


def _xml(z: zipfile.ZipFile, name: str):
    """Ein Teil der Datei als XML, None wenn er fehlt."""
    try:
        with z.open(name) as f:
            data = f.read(PART_MAX + 1)
    except KeyError:
        return None
    if len(data) > PART_MAX or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise _Bad
    return ElementTree.fromstring(data)


# --- Word -----------------------------------------------------------------------------------------
def _paragraph(p) -> str:
    out, level = [], 0
    for e in p.iter():
        n = _name(e)
        if n == "t":
            out.append(e.text or "")
        elif n == "tab":
            out.append(" ")
        elif n in ("br", "cr"):
            out.append("\n")
        elif n == "pStyle":
            m = _HEADING.search(_attr(e, "val"))
            level = int(m.group(1)) if m else 0
    text = "".join(out).strip()
    return "#" * level + " " + text if level and text else text


def _word(z) -> str:
    root = _xml(z, "word/document.xml")
    if root is None:
        raise _Bad
    lines = []

    def walk(e):
        for c in e:
            n = _name(c)
            if n == "p":
                lines.append(_paragraph(c))
            elif n == "tr":
                cells = (" ".join(_paragraph(p) for p in t.iter() if _name(p) == "p") for t in c if _name(t) == "tc")
                lines.append(" | ".join(cells))
            else:
                walk(c)
    walk(root)
    return "\n".join(ln for ln in lines if ln.strip())


# --- Excel ----------------------------------------------------------------------------------------
def _date_styles(z) -> set:
    """Nummern der Zellformate, die ein Datum zeigen."""
    root = _xml(z, "xl/styles.xml")
    if root is None:
        return set()
    own = {_attr(e, "numFmtId") for e in root.iter()
           if _name(e) == "numFmt" and re.search(r"[yjd]", re.sub(r'"[^"]*"|\[[^\]]*\]', "", _attr(e, "formatCode")), re.I)}
    xfs = next((e for e in root.iter() if _name(e) == "cellXfs"), ())
    return {str(i) for i, x in enumerate(xfs)
            if _attr(x, "numFmtId") in own or _attr(x, "numFmtId") in map(str, DATE_FORMATS)}


def _value(c, shared: list, dates: set) -> str:
    kind = c.get("t", "")
    if kind == "inlineStr":
        return "".join(e.text or "" for e in c.iter() if _name(e) == "t")
    v = next((e.text or "" for e in c if _name(e) == "v"), "")
    if kind == "s":
        return shared[int(v)] if v.isdigit() and int(v) < len(shared) else ""
    if not kind and c.get("s") in dates:
        try:
            return (date(1899, 12, 30) + timedelta(days=int(float(v)))).isoformat()
        except (ValueError, OverflowError):
            pass
    return v


def _column(ref: str) -> int:
    m = _CELL.match(ref)
    n = 0
    for ch in m.group(1) if m else "":
        n = n * 26 + ord(ch) - 64
    return n - 1


def _excel(z) -> str:
    book, rels, strings = (_xml(z, n) for n in ("xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/sharedStrings.xml"))
    if book is None or rels is None:
        raise _Bad
    shared = ["".join(t.text or "" for t in si.iter() if _name(t) == "t") for si in (strings if strings is not None else ())]
    dates, target = _date_styles(z), {_attr(r, "Id"): _attr(r, "Target") for r in rels}
    parts = []
    for sheet in (e for e in book.iter() if _name(e) == "sheet"):
        path = target.get(_attr(sheet, "id"), "")
        root = _xml(z, path.lstrip("/") if path.startswith("/") else "xl/" + path)
        lines = []
        for row in (e for e in (root.iter() if root is not None else ()) if _name(e) == "row"):
            cells = []
            for c in (e for e in row if _name(e) == "c"):
                at = _column(c.get("r", ""))
                cells += [""] * (min(at, 200) - len(cells))
                cells.append(_value(c, shared, dates))
            if any(cells):
                lines.append(" | ".join(cells))
            if len(lines) >= ROWS_MAX:
                break
        if lines:
            parts.append(f"## Tabelle „{_attr(sheet, 'name')}“\n" + "\n".join(lines))
    return "\n\n".join(parts)


# --- PowerPoint -----------------------------------------------------------------------------------
def _slides(z) -> str:
    found = sorted((int(m.group(1)), n) for n in z.namelist() if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n)))
    parts = []
    for nr, name in found:
        paras = ("".join(t.text or "" for t in p.iter() if _name(t) == "t") for p in _xml(z, name).iter() if _name(p) == "p")
        parts.append(f"## Folie {nr}\n" + "\n".join(t for t in paras if t.strip()))
    return "\n\n".join(parts)


def text(path):
    """Der Text der Datei (höchstens TEXT_MAX Zeichen) oder None, wenn sie sich nicht lesen lässt."""
    reader = {".docx": _word, ".xlsx": _excel, ".pptx": _slides}.get(Path(path).suffix.lower())
    if reader is None:
        return None
    try:
        with zipfile.ZipFile(path) as z:
            out = reader(z)
    except (_Bad, OSError, ValueError, zipfile.BadZipFile, ElementTree.ParseError, RuntimeError, NotImplementedError,
            EOFError, IndexError):
        return None
    if not out.strip():
        return None
    return out if len(out) <= TEXT_MAX else out[:TEXT_MAX].rstrip() + "\n(gekürzt)"
