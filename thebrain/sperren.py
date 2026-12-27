"""Sperren für Claude Code: was ein Lauf nicht ändern und was er nicht lesen darf.

Die Muster sehen aus wie in einer .gitignore und gelten ab dem Startordner, also ab dem Brain. Mit Claude Code 2.1.355
nachgeprüft:
- Sie gelten auch für Dateien, die es noch nicht gibt, und unterscheiden Groß- und Kleinschreibung nicht.
- „Alles außer wiki“ geht nur über Bereiche von Zeichen: Eine verneinte Klasse wie [!w] versteht Claude Code nicht. Eine
  Liste dessen, was heute daneben liegt, ließe neue Dateien durch, zum Beispiel eine CLAUDE.local.md.
- Was Claude nicht lesen darf, findet es auch beim Suchen nicht und kann es nicht ändern.
- „ü“ als ein Zeichen und „ü“ aus zwei Zeichen (NFC und NFD) sind dort verschiedene Namen, deshalb stehen beide da, und zwar
  für jeden Ordner einzeln: Auf der NAS kann der obere so heißen und der untere anders.

Eine Anweisung im Auftrag ersetzen die Sperren nicht, und die Nachprüfung (pruefung.py) sieht trotzdem hin.
"""
import itertools
import re
import unicodedata

from .scan import fits, read_rule

_LAST = "\uffee"      # bis hierher reichen die Bereiche, danach kommen nur noch Sonderzeichen
BESIDE_WIKI = (
    "/raw/**", "/AGENTS.md", "/CLAUDE.md",      # deckt der nächste Eintrag schon ab, steht hier zur Sicherheit
    f"/[ -VX-vx-{_LAST}]*",                     # fängt nicht mit w an
    f"/w[ -HJ-hj-{_LAST}]*", f"/wi[ -JL-jl-{_LAST}]*", f"/wik[ -HJ-hj-{_LAST}]*", "/wiki?*", "/w", "/wi", "/wik")
# In wiki/ schreibt Claude nur Seiten. „Alles außer .md“ lässt sich nicht ausdrücken, deshalb die üblichen Endungen.
ATTACHMENTS = ("png", "jpg", "jpeg", "gif", "webp", "svg", "heic", "heif", "tif", "tiff", "bmp", "ico", "pdf", "doc", "docx", "xls",
               "xlsx", "ppt", "pptx", "pages", "numbers", "key", "odt", "ods", "odp", "rtf", "csv", "tsv", "txt", "json", "jsonl",
               "yaml", "yml", "toml", "xml", "html", "htm", "css", "js", "ts", "py", "sh", "sql", "tex", "bib", "canvas", "base",
               "excalidraw", "drawio", "eml", "msg", "ics", "vcf", "gpx", "epub", "mp3", "m4a", "wav", "mp4", "mov", "zip")
# Eine CLAUDE.local.md liest Claude Code beim nächsten Lauf als Anweisung.
WRITE = (*BESIDE_WIKI, "/wiki/**/.*", "/wiki/**/CLAUDE.local.md", *(f"/wiki/**/*.{ext}" for ext in ATTACHMENTS))

_MARK = "[\u0300-\u036f\ud7ff-\ue000]"      # die Punkte eines „ü“ aus zwei Zeichen oder die zweite Hälfte eines Emojis
MARKS_MAX = 6                             # so viele „?“ in einer Regel, sonst werden es zu viele Muster
_CHOICE = re.compile(r"\[[^\]]*\]")
_SPECIAL = re.compile(r"[()\[\]!#$\\\x00-\x1f]")


def hidden(rules, brain: str) -> list:
    """Muster für alles, was unter „Nicht einlesen“ steht (Schreibweise: scan.read_rule), ab dem Ordner des Brains.
    Sonderzeichen werden zu „?“, das für ein beliebiges Zeichen steht: Lieber ist etwas zu viel gesperrt als zu wenig."""
    out, own = [], unicodedata.normalize("NFC", brain).split("/") if brain else []
    for rule in rules:
        parts, only = read_rule(rule) or ([], False)
        for rest in _inside(parts, own):
            few = _CHOICE.sub("?", "/".join(rest)).count("?") <= MARKS_MAX
            for names in itertools.product(*(_spellings(name, few) for name in rest)):
                path = "/".join(names)
                out += ([f"/{path}"] if not only else []) + [f"/{path}/**"]
    return list(dict.fromkeys(out))


def _spellings(name: str, marks: bool) -> list:
    """Alle Schreibweisen, in denen ein Name auf der Platte stehen kann. marks: Auch hinter einem „?“ kann ein „ü“ aus zwei
    Zeichen stehen."""
    out = []
    for text in (name, _CHOICE.sub("?", name)):
        for form in ("NFC", "NFD"):
            head, *rest = (_SPECIAL.sub("?", part) for part in unicodedata.normalize(form, text).split("?"))
            for any_one in itertools.product(("?", "?" + _MARK) if marks else ("?",), repeat=len(rest)):
                out.append(head + "".join(map("".join, zip(any_one, rest))))
    return list(dict.fromkeys(out))


def _inside(rule: list, brain: list) -> list:
    """Was von der Regel noch übrig ist, wenn man im Brain steht. Leer, wenn sie dort nichts mehr trifft."""
    if not (rule and brain):
        return [rule] if rule else []
    if rule[0] == "**":
        return _inside(rule[1:], brain) + _inside(rule, brain[1:])
    return _inside(rule[1:], brain[1:]) if fits(brain[0], rule[0]) else []
