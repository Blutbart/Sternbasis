"""Liest Kopfbereich, Titel, Tags und Verweise aus Markdown-Bytes."""
import html
import posixpath
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Sequence
from urllib.parse import unquote


@dataclass
class LinkRef:
    target: str
    alias: "str | None" = None


@dataclass
class Note:
    id: str
    path: str
    title: str
    tags: list = field(default_factory=list)
    links: list = field(default_factory=list)
    embeds: list = field(default_factory=list)
    size: int = 0
    words: int = 0
    frontmatter: dict = field(default_factory=dict)
    body: str = ""
    warnings: list = field(default_factory=list)
    mtime: float = 0.0  # Änderungszeit der Datei (setzt der Indexer)
    props: dict = field(default_factory=dict)     # Kopf-Felder, Name → kurzer Text (höchstens 200 Zeichen)
    sections: list = field(default_factory=list)  # (Ebene, Überschrift, Zeile, letzte Zeile, Text bis 4 KB)
    chars: int = 0        # Zeichen Text ohne Kopf (ohne Leerraum am Rand)
    body_line: int = 1    # Zeile der Datei, in der der Text nach dem Kopf beginnt


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def _unquote_value(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def split_list(text: str) -> list:
    """Einträge zwischen Kommas. Kommas in Anführungszeichen und in [[Verweisen]] trennen nicht."""
    parts, cur, quote, depth = [], "", "", 0
    for ch in text:
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'" and not cur.strip():
            quote = ch  # nur am Anfang eines Eintrags, damit ein Apostroph im Wort nichts verschluckt
        elif ch in "[]":
            depth = max(0, depth + (1 if ch == "[" else -1))
        elif ch == "," and not depth:
            parts.append(cur)
            cur = ""
            continue
        cur += ch
    parts.append(cur)
    return [p for p in map(_unquote_value, parts) if p]


_KEY = re.compile(r"^([^\s:#][^:]*):(.*)$")


def parse_frontmatter(text: str):
    """Liefert (Daten, Rest, Warnungen)."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n").rstrip() != "---":
        return {}, text, []
    end = None
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r\n").rstrip() in ("---", "..."):
            end = i
            break
    if end is None:
        return {}, text, ["Kopfbereich nicht geschlossen"]
    data: dict = {}
    current_list = None
    for line in lines[1:end]:
        line = line.rstrip("\r\n")
        stripped = line.strip()
        if current_list is not None and stripped.startswith("- "):
            data[current_list].append(_unquote_value(stripped[2:]))
            continue
        m = _KEY.match(line)
        if not m:
            continue
        key = m.group(1).strip().casefold()
        val = m.group(2).strip()
        if val == "":
            data[key] = []
            current_list = key
        elif val.startswith("[[") and not val.startswith("[[[") and val.endswith("]]"):  # Verweise ohne Anführungszeichen
            links = split_list(val)
            data[key] = links[0] if len(links) == 1 else links
            current_list = None
        elif val.startswith("[") and val.endswith("]"):
            data[key] = split_list(val[1:-1])
            current_list = None
        else:
            data[key] = _unquote_value(val)
            current_list = None
    for k, v in list(data.items()):
        if v == []:
            data[k] = ""
    return data, "".join(lines[end + 1:]), []


_FENCE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_WIKI = re.compile(r"(?<!!)\[\[([^\[\]\n]+)\]\]")
_EMBED = re.compile(r"!\[\[([^\[\]\n]+)\]\]")
_MDLINK = re.compile(r"(?<!!)\[[^\[\]\n]*\]\((?:<([^<>\n]{1,2000})>|([^)\s]{1,2000}))(?:\s+\"[^\"]*\")?\)")
_TAG = re.compile(r"(?<![\w#/&])#([^\W\d][\w/-]*)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s")


def _strip_code(body: str, inline: bool = True) -> str:
    """Ersetzt Code-Blöcke und Inline-Code durch Leerzeilen/Leerraum."""
    out, in_fence, marker = [], False, ""
    for line in body.splitlines():
        m = _FENCE.match(line)
        if m:
            if not in_fence:
                in_fence, marker = True, m.group(1)
            elif m.group(1) == marker:
                in_fence = False
            out.append("")
            continue
        out.append("" if in_fence else (_INLINE_CODE.sub(" ", line) if inline else line))
    return "\n".join(out)


_ENTITY_LEFT = re.compile(r"&#\d+;|&#x[0-9a-fA-F]+;|&[a-zA-Z]+;")
_T_WIKI = re.compile(r"\[\[([^\]\n|]*)(?:\|([^\]\n]*))?\]\]")
_T_MDLINK = re.compile(r"\[([^\]\n]*)\]\([^)\n]*\)")


def clean_title(s: str) -> str:
    """HTML-Zeichen auflösen, Markdown entfernen, Leerraum zusammenfassen."""
    s = html.unescape(s)
    if _ENTITY_LEFT.search(s):
        s = html.unescape(s)
    s = _T_WIKI.sub(lambda m: m.group(2) if m.group(2) is not None else m.group(1), s)
    s = _T_MDLINK.sub(lambda m: m.group(1), s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    return " ".join(s.split())


def _tag_values(value) -> list:
    if isinstance(value, list):
        parts = value
    else:
        parts = str(value).split(",")
    result = []
    for p in parts:
        p = p.strip().lstrip("#").strip()
        if p:
            result.append(p)
    return result


PROP_MAX = 200
SECTION_MAX = 4096


def prop_text(v) -> str:
    """Kopf-Feld als kurzer Text (Listen mit Komma), höchstens PROP_MAX Zeichen."""
    if v is None:
        return ""
    s = ", ".join(str(x) for x in v if x is not None) if isinstance(v, list) else str(v)
    return " ".join(s.split())[:PROP_MAX]


def heading(line: str):
    """(Ebene, Text) einer Überschrift mit # oder None. Ohne Suchausdruck: Der rechnet sich an vielen Leerzeichen fest."""
    s = line.lstrip(" ")
    if len(line) - len(s) > 3 or not s.startswith("#"):
        return None
    level = len(s) - len(s.lstrip("#"))
    if level > 6:
        return None
    rest = s[level:]
    if rest and rest[0] not in " \t":
        return None
    content = rest.strip()
    trimmed = content.rstrip("#")
    if trimmed != content and (trimmed == "" or trimmed[-1] in " \t"):
        content = trimmed.rstrip()
    return level, content


def parse_sections(body: str, first_line: int = 1) -> list:
    """Abschnitte mit Überschrift (ATX, außerhalb von Code-Blöcken): [(Ebene, Überschrift, Zeile, letzte Zeile, Text)].

    Ein Abschnitt reicht bis vor die nächste Überschrift gleicher oder höherer Ebene (Unterabschnitte gehören dazu).
    Zeilen zählen in der Datei ab 1. Der Text ist höchstens SECTION_MAX Zeichen lang."""
    lines = body.splitlines()
    heads, in_fence, marker = [], False, ""
    for k, line in enumerate(lines):
        m = _FENCE.match(line)
        if m:
            if not in_fence:
                in_fence, marker = True, m.group(1)
            elif m.group(1) == marker:
                in_fence = False
            continue
        if in_fence:
            continue
        h = heading(line)
        if h:
            heads.append((k, h[0], clean_title(_nfc(h[1]))))
    out = []
    for idx, (k, level, title) in enumerate(heads):
        end = len(lines)
        for k2, level2, _ in heads[idx + 1:]:
            if level2 <= level:
                end = k2
                break
        text = "\n".join(lines[k + 1:end]).strip("\n")
        out.append((level, title, first_line + k, first_line + end - 1, text[:SECTION_MAX]))
    return out


def parse_note(path: str, raw: bytes, title_keys: Sequence[str], tag_keys: Sequence[str]) -> Note:
    path = _nfc(path)
    warnings = []
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
        size_extra = 3
    else:
        size_extra = 0
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
        warnings.append("kein UTF-8")
    fm, body, fm_warn = parse_frontmatter(text)
    warnings.extend(fm_warn)
    head_lines = len(text.splitlines()) - len(body.splitlines()) if body != text else 0

    clean = _strip_code(body)
    note_id = re.sub(r"\.md$", "", path, flags=re.IGNORECASE)

    # Titel
    title = ""
    for key in title_keys:
        val = fm.get(key.casefold())
        if isinstance(val, list):
            val = ", ".join(val)
        if val:
            title = clean_title(_nfc(str(val).strip()))
            break
    if not title:
        for line in _strip_code(body, inline=False).splitlines():
            h = heading(line) if line.startswith("#") else None
            if h and h[0] == 1 and h[1]:
                title = clean_title(_nfc(h[1]))
                break
    if not title:
        title = posixpath.basename(note_id)

    # Verweise
    links, embeds = [], []
    no_links = {str(key).casefold() for key in (*title_keys, *tag_keys)}
    head = [str(x) for key, value in fm.items() if str(key).casefold() not in no_links
            for x in (value if isinstance(value, list) else [value]) if x is not None]
    for m in _WIKI.finditer("\n".join([clean, *head])):
        inner = m.group(1)
        target, _, alias = inner.partition("|")
        target = _nfc(target.split("#", 1)[0].split("^", 1)[0].strip())
        if not target:
            continue
        links.append(LinkRef(target, _nfc(alias.strip()) if alias.strip() else None))
    for m in _EMBED.finditer(clean):
        target = _nfc(m.group(1).split("|", 1)[0].split("#", 1)[0].strip())
        if target:
            embeds.append(target)
    base_dir = posixpath.dirname(path)
    for m in _MDLINK.finditer(clean):
        url = unquote(m.group(1) or m.group(2))
        if "://" in url or url.startswith(("#", "mailto:", "/")):
            continue
        url = url.split("#", 1)[0]
        if not url.lower().endswith(".md"):
            continue
        norm = posixpath.normpath(posixpath.join(base_dir, url))
        if norm.startswith(".."):
            continue
        links.append(LinkRef(_nfc(norm[:-3]), None))

    # Tags
    seen, tags = set(), []
    candidates = []
    for key in tag_keys:
        if key.casefold() in fm:
            candidates.extend(_tag_values(fm[key.casefold()]))
    tag_text = _WIKI.sub(" ", _EMBED.sub(" ", clean))
    tag_text = re.sub(r"\]\([^)\n]{0,2000}\)", "] ", tag_text)
    for line in tag_text.splitlines():
        if _HEADING.match(line):
            continue
        candidates.extend(m.group(1) for m in _TAG.finditer(line))
    for t in candidates:
        t = _nfc(t)
        if t.casefold() not in seen:
            seen.add(t.casefold())
            tags.append(t)
    tags.sort(key=str.casefold)

    return Note(
        id=note_id, path=path, title=title, tags=tags, links=links, embeds=embeds,
        size=len(raw) + size_extra, words=len(body.split()), frontmatter=fm,
        body=body, warnings=warnings,
        props={unicodedata.normalize("NFC", str(k)).casefold(): prop_text(v) for k, v in fm.items()},
        sections=parse_sections(body, head_lines + 1), chars=len(body.strip()), body_line=head_lines + 1,
    )
