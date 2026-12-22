"""Markdown-Umwandler: macht aus dem Text einer Seite sicheres HTML für die Leseansicht.

Arbeitet zeilenweise ohne verschachtelte reguläre Ausdrücke, damit auch riesige oder
kaputte Seiten in linearer Zeit fertig werden. Rohes HTML wird nie durchgereicht.
"""
import bisect
import html
import posixpath
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import quote, unquote

from .graph import LinkIndex

MAX_DEPTH = 30
MAX_INLINE_DEPTH = 8
MAX_CANDIDATES = 64
MAX_LINK_SPAN = 2000  # längere Verweise/Links gelten als Text (verhindert quadratische Laufzeit)
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".heic")
FILE_EXT = IMAGE_EXT + (".pdf",)
ALLOWED_TAGS = ("br", "sub", "sup", "kbd", "mark", "u", "details", "summary")


@dataclass
class RenderContext:
    source_id: str
    links: LinkIndex
    file_base: str
    allow_remote_images: bool = False
    title_of: Callable | None = None      # Kennung → Titel, für Verweise ohne eigenen Text


@dataclass
class RenderResult:
    html: str
    headings: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def heading_slug(text: str) -> str:
    s = unicodedata.normalize("NFC", text).lower().strip()
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"[^\w-]", "", s)
    return re.sub(r"-{2,}", "-", s).strip("-")


_FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
_HR = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_LIST = re.compile(r"^( {0,3})([-*+]|\d{1,9}[.)])(?:([ \t]+)(.*))?$")
_TASK = re.compile(r"^\[([ xX])\][ \t]+")
_CALLOUT = re.compile(r"^\[!([A-Za-z0-9][\w-]*)\]([+-]?)[ \t]*(.*)$")
_DELIM_CELL = re.compile(r"^[ \t]*:?-+:?[ \t]*$")
_TAGS = re.compile(r"<[^>]*>")
_SPECIAL = re.compile(r"[\\`*_~=\[!<#]|https?://")
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_AUTOLINK = re.compile(r"<((?:https?://|mailto:)[^\s<>]+)>")
_HTMLTAG = re.compile(r"<(/?)([A-Za-z]+)\s*/?>")
_RENDERED_TAG = re.compile(r"<(/?)([a-z]+)>")
_BAREURL = re.compile(r"https?://[^\s<>\"]+")
_TAG = re.compile(r"#([^\W\d][\w/-]*)")
_PUNCT = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_FINDERS = {
    "**": re.compile(r"\*\*"), "__": re.compile(r"__"), "~~": re.compile(r"~~"), "==": re.compile(r"=="),
    "*": re.compile(r"(?<!\*)\*(?!\*)"), "_": re.compile(r"(?<!_)_(?!_)"),
    "]]": re.compile(r"\]\]"), "]": re.compile(r"\]"), ")": re.compile(r"\)"), "(": re.compile(r"\("),
}


class _Positions:
    """Vorberechnete Fundstellen je Zeichenfolge, damit jede Suche nach dem Gegenstück O(log n) kostet."""

    def __init__(self, text: str):
        self.text = text
        self._cache = {}
        self._ticks = None

    def all(self, key: str) -> list:
        lst = self._cache.get(key)
        if lst is None:
            lst = [m.start() for m in _FINDERS[key].finditer(self.text)]
            self._cache[key] = lst
        return lst

    def after(self, key: str, start: int):
        """Fundstellen ab start (Generator, höchstens MAX_CANDIDATES)."""
        lst = self.all(key)
        k = bisect.bisect_left(lst, start)
        return lst[k:k + MAX_CANDIDATES]

    def next(self, key: str, start: int) -> int:
        c = self.after(key, start)
        return c[0] if c else -1

    def count(self, key: str, start: int, end: int) -> int:
        """Anzahl der Fundstellen in [start, end)."""
        lst = self.all(key)
        return bisect.bisect_left(lst, end) - bisect.bisect_left(lst, start)

    def closing_paren(self, start: int) -> int:
        """Passende „)“ ab start; ausgeglichene Klammern im Link-Ziel zählen mit. Sonst die erste „)“."""
        cands = self.after(")", start)
        for k, c in enumerate(cands):
            if self.count("(", start, c) == k:
                return c
        return cands[0] if cands else -1

    def tick_run(self, length: int, start: int) -> int:
        if self._ticks is None:
            self._ticks = {}
            for m in re.finditer(r"`+", self.text):
                self._ticks.setdefault(len(m.group()), []).append(m.start())
        lst = self._ticks.get(length, [])
        k = bisect.bisect_left(lst, start)
        return lst[k] if k < len(lst) else -1


def _html_tag(rendered: str):
    """(Tag, schließend) für ein durchgereichtes HTML-Tag (außer <br>), sonst None."""
    m = _RENDERED_TAG.match(rendered)
    if not m or m.end() != len(rendered) or m.group(2) == "br":
        return None
    return m.group(2), bool(m.group(1))


def _unbalanced(tags: list) -> list:
    """Tags ohne Gegenstück im selben Block: [(Stelle, Rohtext)]. Sie werden als Text gezeigt."""
    stack, bad, open_count = [], [], {}
    for idx, tag, closing, raw in tags:
        if not closing:
            stack.append((idx, tag, raw))
            open_count[tag] = open_count.get(tag, 0) + 1
            continue
        if not open_count.get(tag):
            bad.append((idx, raw))
            continue
        while stack[-1][1] != tag:  # alles darüber bleibt offen -> Text
            j, t, r = stack.pop()
            open_count[t] -= 1
            bad.append((j, r))
        stack.pop()
        open_count[tag] -= 1
    bad.extend((j, r) for j, _, r in stack)
    return bad


def _is_word(ch: str) -> bool:
    return ch.isalnum()


class _Line(str):
    """Zeile mit ihrer Zeilennummer in der Datei (für data-l, Stufe 7)."""


def _keep(s: str, src) -> str:
    """Neuer Text, gleiche Zeilennummer wie src."""
    ln = getattr(src, "ln", None)
    if ln is None:
        return s
    x = _Line(s)
    x.ln = ln
    return x


def _num(n: int):
    x = _Line("")
    x.ln = n
    return x


def _dl(src) -> str:
    ln = getattr(src, "ln", None)
    return f' data-l="{ln}"' if ln else ""


def _strip_comments(lines: list) -> list:
    """Entfernt Obsidian-Kommentare %% … %% (auch über mehrere Zeilen), nicht in Code-Blöcken."""
    out, in_comment, fence = [], False, None
    for line in lines:
        if not in_comment:
            m = _FENCE.match(line)
            if fence is None and m:
                fence = m.group(2)
                out.append(line)
                continue
            if fence is not None:
                if m and m.group(2)[0] == fence[0] and len(m.group(2)) >= len(fence) and not m.group(3).strip():
                    fence = None
                out.append(line)
                continue
        if "%%" not in line:
            if not in_comment:
                out.append(line)
            continue
        parts = line.split("%%")
        kept = []
        for idx, part in enumerate(parts):
            if idx > 0:
                in_comment = not in_comment
            if not in_comment:
                kept.append(part)
        joined = _keep("".join(kept), line)
        if joined.strip() or not line.strip().startswith("%%"):
            out.append(joined)
    return out


def _split_row(line: str) -> list:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    cells, cur, i = [], [], 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if ch == "|":
            cells.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    if cur and "".join(cur).strip():
        cells.append("".join(cur))
    return [c.strip() for c in cells]


def _is_delim_row(line: str) -> bool:
    if "-" not in line:
        return False
    cells = _split_row(line)
    return bool(cells) and all(_DELIM_CELL.match(c) for c in cells)


def _atx(line: str):
    """(Ebene, Text) für eine ATX-Überschrift oder None."""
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


class _Renderer:
    def __init__(self, ctx: RenderContext):
        self.ctx = ctx
        self.headings = []
        self.warnings = []
        self._slugs = {}

    # --- Inline ----------------------------------------------------------------
    def inline(self, text: str, depth: int = 0) -> str:
        if depth > MAX_INLINE_DEPTH:
            return esc(text)
        pos = _Positions(text)
        out, i, n = [], 0, len(text)
        tags = []  # (Stelle in out, Tag, schließend, Rohtext)
        while i < n:
            m = _SPECIAL.search(text, i)
            if not m:
                out.append(esc(text[i:]))
                break
            j = m.start()
            if j > i:
                out.append(esc(text[i:j]))
                i = j
            res = self._token(text, i, pos, depth)
            if res is None:
                out.append(esc(text[i]))
                i += 1
            else:
                ht = _html_tag(res[0])
                if ht:
                    tags.append((len(out), ht[0], ht[1], text[i:res[1]]))
                out.append(res[0])
                i = res[1]
        if tags:
            for idx, raw in _unbalanced(tags):
                out[idx] = esc(raw)
        return "".join(out)

    def _token(self, text: str, i: int, pos: _Positions, depth: int):
        c = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        prev = text[i - 1] if i > 0 else ""
        if c == "\\":
            if nxt and nxt in _PUNCT:
                return esc(nxt), i + 2
            return None
        if c == "`":
            k = i
            while k < len(text) and text[k] == "`":
                k += 1
            run = k - i
            close = pos.tick_run(run, k)
            if close < 0:
                return esc(text[i:k]), k
            code = text[k:close].replace("\n", " ")
            if len(code) > 2 and code[0] == " " and code[-1] == " " and code.strip():
                code = code[1:-1]
            return f"<code>{esc(code)}</code>", close + run
        if c == "!" and text.startswith("![[", i):
            return self._embed(text, i, pos)
        if c == "!" and nxt == "[":
            return self._mdlink(text, i + 1, pos, depth, image=True)
        if c == "[" and nxt == "[":
            return self._wikilink(text, i, pos)
        if c == "[":
            return self._mdlink(text, i, pos, depth, image=False)
        if c == "<":
            m = _AUTOLINK.match(text, i)
            if m:
                url = m.group(1)
                return self._ext(url, esc(url)), m.end()
            m = _HTMLTAG.match(text, i)
            if m and m.group(2).lower() in ALLOWED_TAGS:
                tag = m.group(2).lower()
                if tag == "br":
                    return "<br>", m.end()
                return f"<{m.group(1)}{tag}>", m.end()
            return None
        if c == "#":
            if prev and (prev.isalnum() or prev in "_#/&"):
                return None
            m = _TAG.match(text, i)
            if m:
                return f'<span class="tag">{esc(m.group())}</span>', m.end()
            return None
        if c == "h":
            if prev and (prev.isalnum() or prev in "/:"):
                return None
            m = _BAREURL.match(text, i)
            if not m:
                return None
            url = m.group().rstrip(".,;:!?'")
            while url.endswith(")") and url.count("(") < url.count(")"):
                url = url[:-1]
            return self._ext(url, esc(url)), i + len(url)
        if c in "*_~=":
            return self._emphasis(text, i, pos, depth)
        return None

    def _emphasis(self, text: str, i: int, pos: _Positions, depth: int):
        c = text[i]
        double = text.startswith(c * 2, i)
        if c in "~=" and not double:
            return None
        key = c * 2 if double else c
        width = len(key)
        prev = text[i - 1] if i > 0 else ""
        if c == "_" and prev and _is_word(prev):
            return None
        start = i + width
        if start >= len(text) or text[start].isspace():
            return None
        for close in pos.after(key, start + 1 if not double else start):
            content = text[start:close]
            if not content or content[-1].isspace():
                continue
            after = text[close + width] if close + width < len(text) else ""
            if c == "_" and after and _is_word(after):
                continue
            tag = {"**": "strong", "__": "strong", "*": "em", "_": "em", "~~": "del", "==": "mark"}[key]
            return f"<{tag}>{self.inline(content, depth + 1)}</{tag}>", close + width
        return None

    def _ext(self, url: str, inner_html: str, title: str = "") -> str:
        t = f' title="{esc(title)}"' if title else ""
        return f'<a class="ext" href="{esc(url)}" rel="noopener"{t}>{inner_html}</a>'

    def _note_href(self, note_id: str, anchor: str) -> str:
        h = "#/seite/" + quote(note_id, safe="/")
        slug = heading_slug(anchor) if anchor else ""
        return h + (f"?a={slug}" if slug else "")

    def _note_link(self, note_id: str, anchor: str, label_html: str, cls: str = "wl") -> str:
        return (f'<a class="{cls}" href="{esc(self._note_href(note_id, anchor))}" '
                f'data-note="{esc(note_id)}">{label_html}</a>')

    def _file_url(self, rel: str) -> str:
        return self.ctx.file_base + quote(rel, safe="/")

    @staticmethod
    def _broken(label: str, what: str = "Seite") -> str:
        return f'<span class="wl broken" title="{what} nicht gefunden">{esc(label)}</span>'

    def _wikilink(self, text: str, i: int, pos: _Positions):
        close = pos.next("]]", i + 2)
        if close < 0 or close - i > MAX_LINK_SPAN or text.find("\n", i, close) >= 0 or text.find("[[", i + 2, close) >= 0:
            return None
        inner = text[i + 2:close]
        if not inner.strip():
            return None
        target, _, alias = inner.partition("|")
        target, _, anchor = target.partition("#")
        target, anchor, alias = target.strip(), anchor.strip(), alias.strip()
        if not target:
            label = alias or anchor
            return self._note_link(self.ctx.source_id, anchor, esc(label)), close + 2
        label = alias or (f"{target} > {anchor}" if anchor else target)
        if target.lower().endswith(FILE_EXT):
            asset = self.ctx.links.resolve_asset(self.ctx.source_id, target)
            if asset:
                return f'<a class="file" href="{esc(self._file_url(asset))}">{esc(label)}</a>', close + 2
            return self._broken(label, "Anhang"), close + 2
        chosen, _ = self.ctx.links.resolve_note(self.ctx.source_id, target)
        if chosen is None:
            return self._broken(label), close + 2
        if self.ctx.title_of and not alias:
            title = self.ctx.title_of(chosen)
            label = f"{title} > {anchor}" if anchor else title
        return self._note_link(chosen, anchor, esc(label)), close + 2

    def _image(self, asset: str, alt: str, width: str = "") -> str:
        w = f' width="{width}"' if width else ""
        return f'<img src="{esc(self._file_url(asset))}" alt="{esc(alt)}" loading="lazy"{w}>'

    @staticmethod
    def _size(spec: str):
        """„300“ oder „300x200“ → ("300", ""), sonst ("", spec) als Alternativtext."""
        m = re.match(r"^\s*(\d{1,5})(?:x\d{1,5})?\s*$", spec)
        return (m.group(1), "") if m else ("", spec.strip())

    def _embed(self, text: str, i: int, pos: _Positions):
        close = pos.next("]]", i + 3)
        if close < 0 or close - i > MAX_LINK_SPAN or text.find("\n", i, close) >= 0 or text.find("[[", i + 3, close) >= 0:
            return None
        inner = text[i + 3:close]
        if not inner.strip():
            return None
        target, _, spec = inner.partition("|")
        target = target.split("#", 1)[0].strip()
        if not target:
            return None
        end = close + 2
        low = target.lower()
        if low.endswith(FILE_EXT):
            asset = self.ctx.links.resolve_asset(self.ctx.source_id, target)
            if not asset:
                return self._broken(target, "Anhang"), end
            if low.endswith(".pdf"):
                return f'<a class="file" href="{esc(self._file_url(asset))}">{esc(posixpath.basename(asset))}</a>', end
            width, alt = self._size(spec)
            return self._image(asset, alt or posixpath.basename(target), width), end
        chosen, _ = self.ctx.links.resolve_note(self.ctx.source_id, target)
        if chosen is None:
            return self._broken(target), end
        label = spec.strip() or posixpath.basename(chosen)
        return self._note_link(chosen, "", "↪ " + esc(label), cls="embed-note wl"), end

    def _mdlink(self, text: str, i: int, pos: _Positions, depth: int, image: bool):
        close = pos.next("]", i + 1)
        if close < 0 or close - i > MAX_LINK_SPAN or close + 1 >= len(text) or text[close + 1] != "(":
            return None
        pclose = pos.closing_paren(close + 2)
        if pclose < 0 or pclose - close > MAX_LINK_SPAN or text.find("\n", close, pclose) >= 0:
            return None
        label = text[i + 1:close]
        spec = text[close + 2:pclose].strip()
        if "\n" in spec:
            return None
        title = ""
        if spec.startswith("<") and ">" in spec:
            url, rest = spec[1:spec.index(">")], spec[spec.index(">") + 1:].strip()
        else:
            url, _, rest = spec.partition(" ")
            rest = rest.strip()
        if rest:
            if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in "\"'":
                title = rest[1:-1]
            else:
                return None
        end = pclose + 1
        sm = _SCHEME.match(url)
        if sm:
            scheme = sm.group(1).lower()
            if scheme in ("http", "https") and image:
                if self.ctx.allow_remote_images:
                    return f'<img src="{esc(url)}" alt="{esc(label)}" loading="lazy">', end
                return (f'<a class="ext remote-img" href="{esc(url)}" rel="noopener">'
                        f'Externes Bild öffnen: {esc(label)}</a>'), end
            if scheme in ("http", "https", "mailto"):
                return self._ext(url, self.inline(label, depth + 1), title), end
            return (esc(label) if image else self.inline(label, depth + 1)), end
        raw_path, _, anchor = url.partition("#")
        path = unquote(raw_path)
        anchor = unquote(anchor)
        src = self.ctx.source_id
        if image:
            alt, _, spec2 = label.partition("|")
            width, _ = self._size(spec2) if spec2 else ("", "")
            asset = self.ctx.links.resolve_asset(src, path) if path else None
            if not asset:
                return self._broken(alt or path, "Anhang"), end
            return self._image(asset, alt, width), end
        label_html = self.inline(label, depth + 1)
        if not path:
            if anchor:
                return self._note_link(src, anchor, label_html), end
            return None
        if path.startswith("/"):
            target = path.lstrip("/")
        else:
            target = posixpath.normpath(posixpath.join(posixpath.dirname(src), path))
        if path.lower().endswith(".md") or not path.lower().endswith(FILE_EXT):
            if target.startswith("../") or target == "..":
                chosen = None
            else:
                chosen, _ = self.ctx.links.resolve_note(src, target)
            if chosen:
                return self._note_link(chosen, anchor, label_html), end
            if path.lower().endswith(".md"):
                return f'<span class="wl broken" title="Seite nicht gefunden">{label_html}</span>', end
        asset = self.ctx.links.resolve_asset(src, path)
        if asset:
            return f'<a class="file" href="{esc(self._file_url(asset))}">{label_html}</a>', end
        return f'<span class="wl broken" title="Datei nicht gefunden">{label_html}</span>', end

    # --- Hilfen ----------------------------------------------------------------
    def _heading(self, level: int, raw: str, src=None) -> str:
        inner = self.inline(raw)
        plain = html.unescape(_TAGS.sub("", inner)).strip()
        base = heading_slug(plain) or "abschnitt"
        n = self._slugs.get(base, 0) + 1
        self._slugs[base] = n
        slug = base if n == 1 else f"{base}-{n}"
        self.headings.append((level, plain, slug))
        return f'<h{level} id="h-{esc(slug)}"{_dl(src)}>{inner}</h{level}>'

    def _paragraph(self, para: list, tight: bool) -> str:
        text = "\n".join(line.strip() for line in para)
        h = self.inline(text).replace("\n", "<br>\n")
        return h if tight else f"<p{_dl(para[0])}>{h}</p>"

    # --- Blöcke ----------------------------------------------------------------
    def blocks(self, lines: list, depth: int = 0, tight: bool = False, indented_code: bool = True) -> str:
        if depth > MAX_DEPTH:
            if "Verschachtelung zu tief, Rest als Text" not in self.warnings:
                self.warnings.append("Verschachtelung zu tief, Rest als Text")
            return "<p>" + esc("\n".join(lines)).replace("\n", "<br>\n") + "</p>"
        out, para = [], []
        i, n = 0, len(lines)

        def flush():
            if para:
                out.append(self._paragraph(para, tight))
                para.clear()

        while i < n:
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                flush()
                i += 1
                continue
            indent = len(line) - len(line.lstrip(" "))

            if indent >= 4:
                if para:
                    para.append(line)
                    i += 1
                    continue
                if indented_code:
                    code, first = [], lines[i]
                    while i < n and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip(" ")) >= 4):
                        code.append(lines[i][4:])
                        i += 1
                    while code and not code[-1].strip():
                        code.pop()
                    out.append(f"<pre{_dl(first)}><code>" + esc("\n".join(code)) + "\n</code></pre>")
                    continue

            m = _FENCE.match(line)
            if m and not (m.group(2)[0] == "`" and "`" in m.group(3)):
                flush()
                fence, pad, first = m.group(2), len(m.group(1)), line
                lang = re.sub(r"[^\w+#.-]", "", m.group(3).strip().split(" ")[0]) if m.group(3).strip() else ""
                i += 1
                code = []
                closed = False
                while i < n:
                    cm = _FENCE.match(lines[i])
                    if cm and cm.group(2)[0] == fence[0] and len(cm.group(2)) >= len(fence) and not cm.group(3).strip():
                        closed = True
                        i += 1
                        break
                    ln = lines[i]
                    k = 0
                    while k < pad and k < len(ln) and ln[k] == " ":
                        k += 1
                    code.append(ln[k:])
                    i += 1
                if not closed:
                    self.warnings.append("Code-Block nicht geschlossen")
                cls = f' class="lang-{esc(lang)}"' if lang else ""
                body = esc("\n".join(code)) + ("\n" if code else "")
                out.append(f"<pre{_dl(first)}><code{cls}>{body}</code></pre>")
                continue

            atx = _atx(line)
            if atx:
                flush()
                out.append(self._heading(*atx, src=line))
                i += 1
                continue

            if para and _SETEXT.match(line):
                level = 1 if stripped[0] == "=" else 2
                raw = " ".join(p.strip() for p in para)
                src = para[0]
                para.clear()
                out.append(self._heading(level, raw, src))
                i += 1
                continue

            if _HR.match(line):
                flush()
                out.append("<hr>")
                i += 1
                continue

            if stripped.startswith(">"):
                flush()
                inner, first = [], line
                while i < n and lines[i].lstrip(" ").startswith(">") and len(lines[i]) - len(lines[i].lstrip(" ")) < 4:
                    s = lines[i].lstrip(" ")[1:]
                    if s.startswith(" "):
                        s = s[1:]
                    inner.append(_keep(s, lines[i]))
                    i += 1
                out.append(self._quote(inner, depth, first))
                continue

            lm = _LIST.match(line)
            if lm:
                flush()
                html_list, i = self._list(lines, i, depth)
                out.append(html_list)
                continue

            if "|" in line and i + 1 < n and _is_delim_row(lines[i + 1]):
                flush()
                html_table, i = self._table(lines, i)
                out.append(html_table)
                continue

            para.append(line)
            i += 1
        flush()
        return "\n".join(out)

    def _quote(self, inner: list, depth: int, src=None) -> str:
        first = inner[0].strip() if inner else ""
        cm = _CALLOUT.match(first)
        if not cm:
            return f"<blockquote{_dl(src)}>\n" + self.blocks(inner, depth + 1) + "\n</blockquote>"
        kind = cm.group(1).lower()
        title_raw = cm.group(3).strip() or kind.capitalize()
        title = self.inline(title_raw)
        body = self.blocks(inner[1:], depth + 1)
        cls = f"callout callout-{esc(kind)}"
        if cm.group(2):
            opened = " open" if cm.group(2) == "+" else ""
            return (f'<details class="{cls}"{opened}{_dl(src)}><summary class="callout-title">{title}</summary>'
                    f'<div class="callout-body">{body}</div></details>')
        return (f'<div class="{cls}"{_dl(src)}><div class="callout-title">{title}</div>'
                f'<div class="callout-body">{body}</div></div>')

    def _list(self, lines: list, i: int, depth: int):
        n = len(lines)
        first = _LIST.match(lines[i])
        kind = first.group(2)[-1]
        ordered = kind in ".)"

        def same(ln):
            mm = _LIST.match(ln)
            return mm if mm and mm.group(2)[-1] == kind and not _HR.match(ln) else None

        items, loose = [], False
        while i < n:
            m = same(lines[i])
            if not m:
                break
            marker_end = len(m.group(1)) + len(m.group(2))
            spaces = len(m.group(3) or "")
            if spaces > 4 or not m.group(4):
                width = marker_end + 1
            else:
                width = marker_end + spaces
            content, src = [_keep(m.group(4) or "", lines[i])], lines[i]
            start_num = int(m.group(2)[:-1]) if ordered else None
            i += 1
            blank_seen = False
            while i < n:
                ln = lines[i]
                if not ln.strip():
                    blank_seen = True
                    content.append("")
                    i += 1
                    continue
                ind = len(ln) - len(ln.lstrip(" "))
                if ind >= width:
                    if blank_seen:
                        loose = True
                    content.append(_keep(ln[width:], ln))
                    blank_seen = False
                    i += 1
                    continue
                if (not blank_seen and not _LIST.match(ln) and not ln.lstrip().startswith((">", "#", "```", "~~~"))
                        and not _HR.match(ln)):
                    content.append(_keep(ln.strip(), ln))
                    i += 1
                    continue
                break
            while content and not content[-1].strip():
                content.pop()
            items.append((start_num, content, src))
            # Leerzeilen zwischen Punkten machen die Liste locker
            if i < n and not lines[i - 1].strip() and same(lines[i]):
                loose = True
        parts = []
        for _, content, src in items:
            task = _TASK.match(content[0]) if content else None
            cls, prefix = "", ""
            if task:
                content = [_keep(content[0][task.end():], content[0])] + content[1:]
                checked = " checked" if task.group(1) in "xX" else ""
                cls = ' class="task"'
                prefix = f'<input type="checkbox" disabled{checked}> '
            body = self.blocks(content, depth + 1, tight=not loose, indented_code=False)
            parts.append(f"<li{cls}{_dl(src)}>{prefix}{body}</li>")
        if ordered:
            start = items[0][0]
            tag_open = "<ol>" if start == 1 else f'<ol start="{start}">'
            return tag_open + "\n" + "\n".join(parts) + "\n</ol>", i
        return "<ul>\n" + "\n".join(parts) + "\n</ul>", i

    def _table(self, lines: list, i: int):
        header = _split_row(lines[i])
        aligns = []
        for c in _split_row(lines[i + 1]):
            c = c.strip()
            if c.startswith(":") and c.endswith(":"):
                aligns.append(' class="al-c"')
            elif c.endswith(":"):
                aligns.append(' class="al-r"')
            elif c.startswith(":"):
                aligns.append(' class="al-l"')
            else:
                aligns.append("")
        cols = len(header)
        aligns = (aligns + [""] * cols)[:cols]
        out = ['<div class="table-wrap"><table>', f"<thead><tr{_dl(lines[i])}>"]
        out += [f"<th{aligns[k]}>{self.inline(header[k])}</th>" for k in range(cols)]
        out.append("</tr></thead><tbody>")
        i += 2
        while i < len(lines) and lines[i].strip() and "|" in lines[i]:
            cells = (_split_row(lines[i]) + [""] * cols)[:cols]
            out.append(f"<tr{_dl(lines[i])}>" + "".join(f"<td{aligns[k]}>{self.inline(cells[k])}</td>"
                                                          for k in range(cols)) + "</tr>")
            i += 1
        out.append("</tbody></table></div>")
        return "".join(out[:2]) + "".join(out[2:]), i


def render_markdown(body: str, ctx: RenderContext, first_line: "int | None" = None) -> RenderResult:
    """first_line: Zeile der Datei, in der body beginnt. Dann tragen die Blöcke data-l="<Startzeile>" (Stufe 7)."""
    text = unicodedata.normalize("NFC", body).replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "�")
    lines = [ln.expandtabs(4).rstrip() for ln in text.split("\n")]
    if first_line:
        lines = [_keep(ln, _num(first_line + k)) for k, ln in enumerate(lines)]
    lines = _strip_comments(lines)
    r = _Renderer(ctx)
    out = r.blocks(lines)
    return RenderResult(html=out, headings=r.headings, warnings=r.warnings)
