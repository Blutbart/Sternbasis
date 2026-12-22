"""Kurztexte aus Seiten: schlichter Text ohne Markdown-Zeichen, Anfang einer Seite, Ausschnitt um einen Treffer."""
import re
import unicodedata
from html import escape

START_CHARS = 300
EXTRACT_CHARS = 160
BEFORE = 90          # so weit vor dem Treffer darf der Ausschnitt beginnen

# Zwischen den Zeichen steht nie \s: Das springt über Zeilen, und an vielen leeren Zeilen rechnet der Ausdruck sich fest.
_RULES = [(re.compile(pattern, flags), new) for pattern, flags, new in (
    (r"```.*?```", re.S, " "),
    (r"!\[\[[^\[\]]*\]\]|!\[[^\[\]]*\]\([^)\n]{0,2000}\)", 0, ""),      # Bilder
    (r"\[\[[^\[\]|]*\|([^\[\]]*)\]\]|\[\[([^\[\]]*)\]\]", 0, r"\1\2"),  # [[Seite|Text]], [[Seite]]
    (r"\[([^\[\]]*)\]\([^)\n]{0,2000}\)", 0, r"\1"),                   # [Text](Adresse)
    (r"^[ \t]*(?:\|[ \t]*)?:?-{2,}:?[ \t]*(?:\|[ \t]*:?-{2,}:?[ \t]*)*(?:\|[ \t]*)?$", re.M, ""),  # Linie unter dem Tabellenkopf
    (r"\|", 0, " "),
    (r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?", re.M, ""),  # Listen
    (r"^[ \t]*>[ \t]?", re.M, ""),                                     # Zitate
    (r"</?[A-Za-z][^>\n]{0,1000}>|[*`]+|~~|(?<!\w)_+|_+(?!\w)", 0, ""))]
_TITLE = re.compile(r"\A\s*#\s+.*$", re.M)
_HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.*)$", re.M)
_FOLD = {c: ord(base) for c in (*range(0xC0, 0x250), *range(0x1E00, 0x1F00))
         if (base := unicodedata.normalize("NFD", chr(c))[0]) != chr(c)}


def _heading(m) -> str:
    text = m[1].rstrip().rstrip("#").rstrip()
    return text if text.endswith((".", ":", "!", "?")) else text + ":"


def plain(body: str, headings: bool = False) -> str:
    """Text einer Seite in einer Zeile, ohne den Titel. headings: Zwischenüberschriften bleiben, mit Doppelpunkt."""
    text = _TITLE.sub("", unicodedata.normalize("NFC", body), count=1)
    text = _HEADING.sub(_heading if headings else " ", text)
    for pattern, new in _RULES:
        text = pattern.sub(new, text)
    return " ".join(text.split())


def plain_start(body: str, limit: int = START_CHARS) -> str:
    text = plain(body)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"


def fold(text: str) -> str:
    """Kleine Buchstaben ohne Akzente, so sucht auch die Datenbank. Gleich lang wie der Text."""
    low = text.lower()
    return (low if len(low) == len(text) else "".join(c.lower()[0] for c in text)).translate(_FOLD)


def extract(text: str, query, marks: tuple = ("<mark>", "</mark>"), quote=escape) -> str:
    """Ausschnitt um den ersten Treffer, möglichst ab dem Anfang des Satzes. Ohne Treffer der Anfang des Textes.
    query: Eingabe oder Liste von Wortanfängen. Als HTML: Hervorgehoben sind nur die gesuchten Wörter, alles andere ist maskiert."""
    words = re.findall(r"[^\W_]+", fold(query if isinstance(query, str) else " ".join(query)))
    hits = [m.span() for m in re.finditer(rf"(?<!\w)(?:{'|'.join(words)})\w*", fold(text))] if words else []
    first, last = hits[0] if hits else (0, 0)
    sentence = max(text.rfind(end, 0, first) for end in (". ", "! ", "? ", ": ")) + 2 if first else 0
    start = 0 if first <= BEFORE else sentence if 1 < sentence and first - sentence <= BEFORE else text.find(" ", first - BEFORE) + 1
    if first > BEFORE and start > first:
        start = first
    stop = max(start + EXTRACT_CHARS, last)
    if stop < len(text):
        stop = max(text.rfind(" ", start, stop), last)
    out, at = ["… " if start and start != sentence else ""], start
    for a, b in hits:
        if a < at or b > stop:
            continue
        out += [quote(text[at:a]), marks[0], quote(text[a:b]), marks[1]]
        at = b
    rest = text[at:stop]
    return "".join(out) + quote(rest.rstrip(" ,;:") if stop < len(text) else rest) + (" …" if stop < len(text) else "")
