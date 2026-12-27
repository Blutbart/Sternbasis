"""Sperren für Claude Code: was ein Lauf nicht ändern und was er nicht lesen darf.

Die Muster sehen aus wie in einer .gitignore und gelten ab dem Startordner, also ab dem Brain. Mit Claude Code 2.1.355
nachgeprüft:
- Sie gelten auch für Dateien, die es noch nicht gibt, und unterscheiden Groß- und Kleinschreibung nicht.
- „Alles außer wiki“ geht nur über Bereiche von Zeichen: Eine verneinte Klasse wie [!w] versteht Claude Code nicht. Eine
  Liste dessen, was heute daneben liegt, ließe neue Dateien durch, zum Beispiel eine CLAUDE.local.md.
- Was Claude nicht lesen darf, findet es auch beim Suchen nicht und kann es nicht ändern.
- „ü“ als ein Zeichen und „ü“ aus zwei Zeichen (NFC und NFD) sind dort verschiedene Namen, deshalb stehen beide da.

Eine Anweisung im Auftrag ersetzen die Sperren nicht, und die Nachprüfung (pruefung.py) sieht trotzdem hin.
"""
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
WRITE = (*BESIDE_WIKI, "/wiki/**/.*", *(f"/wiki/**/*.{ext}" for ext in ATTACHMENTS))

_CHOICE = re.compile(r"\[[^\]]*\]")
_SPECIAL = re.compile(r"[()\[\]!#$\\\x00-\x1f]")


def hidden(rules, brain: str) -> list:
    """Muster für alles, was unter „Nicht einlesen“ steht (Schreibweise: scan.read_rule), ab dem Ordner des Brains.
    Sonderzeichen werden zu „?“, das für ein beliebiges Zeichen steht: Lieber ist etwas zu viel gesperrt als zu wenig."""
    out, own = [], unicodedata.normalize("NFC", brain).casefold().split("/") if brain else []
    for rule in rules:
        parts, only = read_rule(rule) or ([], False)
        for rest in _inside(parts, own):
            for names in (_SPECIAL.sub("?", "/".join(rest)), _SPECIAL.sub("?", _CHOICE.sub("?", "/".join(rest)))):
                for p in ([f"/{names}"] if not only else []) + [f"/{names}/**"]:
                    out += [p, unicodedata.normalize("NFD", p)]
    return list(dict.fromkeys(out))


def _inside(rule: list, brain: list) -> list:
    """Was von der Regel noch übrig ist, wenn man im Brain steht. Leer, wenn sie dort nichts mehr trifft."""
    if not (rule and brain):
        return [rule] if rule else []
    if rule[0] == "**":
        return _inside(rule[1:], brain) + _inside(rule, brain[1:])
    return _inside(rule[1:], brain[1:]) if fits(brain[0], rule[0].casefold()) else []
