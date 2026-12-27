"""Die Regeln eines Brains: lesen, prüfen, ändern.

Die Regeln stehen an genau einer Stelle, der AGENTS.md im Ordner des Brains; die CLAUDE.md daneben verweist nur
darauf. Diese Datei liest beliebige, auch selbst geschriebene Regeln und findet heraus, ob eine KI sie beim Start
findet, ob Wichtiges fehlt und ob sich etwas widerspricht. Geschrieben wird hier nichts: `fixes` und die
Änderungen liefern neue Texte (vorschlag.Change), die der Mensch erst als Vorher und Nachher sieht.
"""
import re
import unicodedata
from pathlib import Path

from . import config, vorlagen, vorschlag
from . import vaultwrite as vw
from .note import heading
from .scan import rule_matcher

LINES_MAX = 200      # darüber hält sich keine KI mehr zuverlässig an die Regeln
IMPORT_DEPTH = 4     # so tief folgt Claude Code Verweisen wie @AGENTS.md
TEXT_MAX = 4000      # eine Regel
FILE_MAX = 100_000
LOADED_MAX = 60_000  # mehr Regeln bekommt keine KI mit

_ITEM = re.compile(r"^ {0,3}(\d{1,3}[a-z]?)[.)]\s+(\S.*)$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_BULLET = re.compile(r"^ {0,3}[-*+]\s")
_LEADING_NR = re.compile(r"^\s*\d{1,3}[a-z]?[.)]\s+")
_IMPORT = re.compile(r"(?<![\w`])@([^\s`]+)")
_NAME = re.compile(r"\s*(?:[:–—-]\s*)?Regeln für (?:die KI|Claude).*$")
_PURPOSE = re.compile(r"^\*\*Worum es geht:\*\*\s*(.+)$", re.M)

# Woran man erkennt, dass eine Regeldatei ein Thema schon behandelt (Text klein geschrieben)
TOPICS = {
    1: r"start\.md|startseite",
    2: r"ohne (?:rück|nach)frage|ohne zu fragen|sofort ein|von selbst ein|unaufgefordert",
    3: r"sammelseite|mitzieh|nachzieh|im selben (?:zug|arbeitsgang)|auch dort",
    4: r"(?s)\A(?=.*\bindex)(?=.*\blog\b)",
    5: r"am längsten|älteste|wochen(?:lauf|prüfung)|wöchentlich|(?:einmal|jede) (?:pro |in der )?woche",
    6: r"widerspr|doppel\w* (?:titel|seiten|einträge)|doppeltes|ins leere|kaputte verweise",
    7: r"archiv",
    8: r"bildschirmseite|startseite\b.{0,80}(?:kurz|kürz)|(?:kurz|kürz).{0,60}startseite",
    9: r"(?s)\A(?=.*lösch)(?=.*(?:\braw\b|original))",
    10: r"passw|zugangsdaten",
    11: r"quelle",
    12: r"(?s)diese[rn]? (?:regeln|datei)\b.{0,250}(?:zustimm|rückfrage|freigabe|\bnur\b|mein\w* ja\b)",
}

# Paare, die sich ausschließen: (Kennung, was die eine verbietet oder verlangt, was die andere will, Erklärung)
CONFLICTS = (
    ("verschieben",
     r"verschieb\w*\s+nichts|nichts\s+verschieb|\b(?:nicht|nie|niemals|keine?)\b[^.;:]{0,40}\bverschieb",
     r"verschieb\w*[^.]{0,60}archiv|archiv[^.]{0,60}verschieb|(?:ins|nach)\s+[`„]?(?:wiki/)?archiv",
     "Eine Regel verbietet das Verschieben, die andere verlangt es."),
    ("fragen",
     r"\bfrag(?:st|e)?\s+(?:du\s+)?(?:mich\s+)?(?:kurz|erst|vorher|immer|zuerst)\b|\bnur\s+nach\s+rückfrage",
     r"ohne\s+(?:rückfrage|nachfrage|zu\s+fragen)",
     "Eine Regel verlangt eine Rückfrage, die andere will keine."),
)
_ABOUT_RULES = re.compile(r"diese[rn]? (?:regeln|datei)\b")
# Bekannte Sätze aus früheren Vorlagen dieser App und ihr Ersatz
KNOWN_FIXES = {
    "verschieben": (("du löschst und verschiebst nichts",
                     "du löschst nichts. Verschieben darfst du nur ins Archiv"),),
    "fragen": (("Bist du unsicher, fragst du kurz: „Ins Brain oder nicht?“",
                "Bist du unsicher, trägst du es ein und sagst mir am Ende in einem Satz, worum es ging."),),
}


def _head(line: str) -> "tuple | None":
    """(Ebene, Text) einer Überschrift am Zeilenanfang."""
    found = heading(line) if line.startswith("#") else None
    return found if found and found[1] else None


# --- Lesen --------------------------------------------------------------------------------------------
def parse(text: str) -> dict:
    """{"rules": [{nr, text, line, end, group}], "statements": [{nr, text}]}.

    Regeln sind nummerierte Punkte unter einer Überschrift mit „Regel“; gibt es keine solche Überschrift, zählen
    alle nummerierten Punkte. line und end sind die erste und letzte Zeile (ab 1). statements enthält zusätzlich
    alle übrigen Absätze (nr leer), für die Suche nach Widersprüchen."""
    items, others = [], []
    heads = {}      # Ebene → Überschrift
    current = None  # laufender Punkt oder Absatz
    in_code = blank = False
    for n, line in enumerate(text.splitlines(), 1):
        if _FENCE.match(line):
            in_code, current = not in_code, None
            continue
        if in_code:
            continue
        head, item = _head(line), _ITEM.match(line)
        if head:
            level = head[0]
            heads = {k: v for k, v in heads.items() if k < level}
            heads[level] = head[1]
            current = None
        elif not line.strip():
            blank = True
            continue
        elif item:
            current = {"nr": item.group(1), "text": item.group(2).rstrip(), "line": n, "end": n,
                       "group": heads[max(heads)] if heads else "",
                       "in_rules": any("regel" in v.casefold() for k, v in heads.items() if k > 1)}
            items.append(current)
        elif current is not None and (line.startswith(("  ", "\t")) or (not blank and not _BULLET.match(line))):
            current["text"] += "\n" + line.strip()
            current["end"] = n
        else:
            current = {"nr": "", "text": line.strip(), "line": n, "end": n}
            others.append(current)
        blank = False
    if any(i["in_rules"] for i in items):
        others += [dict(i, nr="") for i in items if not i["in_rules"]]
        items = [i for i in items if i["in_rules"]]
    for i in items:
        del i["in_rules"]
    both = sorted(items + others, key=lambda s: s["line"])
    return {"rules": items, "statements": [{"nr": s["nr"], "text": s["text"]} for s in both]}


def about(text: str) -> dict:
    """Name und Zweck eines Brains aus seiner Regeldatei (leer, wenn nichts dasteht)."""
    head = next(filter(None, map(_head, text.splitlines())), None)
    name = _NAME.sub("", head[1]).strip() if head and _NAME.search(head[1]) else ""
    m = _PURPOSE.search(text)
    purpose = m.group(1).strip() if m and not m.group(1).startswith("(") else ""
    return {"name": name, "purpose": purpose}


# --- Inhalt prüfen --------------------------------------------------------------------------------------
def missing_topics(text: str) -> list:
    """Welche der zwölf Grundregeln in dieser Datei nirgends vorkommen."""
    low = text.casefold()
    return [{"nr": nr, "title": vorlagen.RULES[nr][1]} for nr, rx in TOPICS.items() if not re.search(rx, low)]


def shield(text: str, rules: list) -> dict:
    """Welche Regel deckt welche der zwölf Grundregeln ab? Für das Ereignis „Das Würfelschiff“ (web/angriff.js).

    fields: je Grundregel {title, there, rule}. rule ist die Stelle in rules oder None, wenn sie nur im übrigen Text
    vorkommt. extra: Stellen der Regeln, die zu keiner Grundregel gehören. Jede Regel zählt nur einmal, solange
    es geht; sonst steht sie in mehreren Feldern."""
    low = [r["text"].casefold() for r in rules]
    gone = {t["nr"] for t in missing_topics(text)}
    fits = {nr: [i for i, t in enumerate(low) if re.search(rx, t)] for nr, rx in TOPICS.items()}
    found = {}
    same = (lambda nr, i: vorlagen.RULES[nr][1].casefold() in low[i],            # gleiche Überschrift
            lambda nr, i: rules[i]["nr"] == str(nr) and i in fits[nr],           # gleiche Nummer und das Thema passt
            lambda nr, i: i in fits[nr])
    for test in same:
        for nr in TOPICS:
            if nr not in found and nr not in gone:
                hit = next((i for i in range(len(rules)) if i not in found.values() and test(nr, i)), None)
                if hit is not None:
                    found[nr] = hit
    for nr, hits in fits.items():
        if nr not in found and nr not in gone and hits:
            found[nr] = hits[0]
    return {"fields": [{"title": vorlagen.RULES[nr][1], "there": nr not in gone, "rule": found.get(nr)} for nr in TOPICS],
            "extra": [i for i in range(len(rules)) if i not in found.values()]}


def contradictions(doc: dict) -> list:
    """[{id, a, b, why, fix}]: a verbietet, was b verlangt. fix: Die App kennt eine passende Änderung."""
    out = []
    for cid, no, yes, why in CONFLICTS:
        a = b = None
        for s in doc["statements"]:
            low = s["text"].casefold()
            wants = bool(re.search(yes, low))
            if a is None and not wants and re.search(no, low) and not _ABOUT_RULES.search(low):
                a = s
            elif b is None and wants:
                b = s
        if a is None:  # Verbot und Auftrag im selben Punkt, aber in verschiedenen Sätzen
            a = next((s for s in doc["statements"] if any(old.casefold() in " ".join(s["text"].split()).casefold()
                                                          for old, _ in KNOWN_FIXES[cid])), None)
        if a is not None and b is not None:
            flat = " ".join(a["text"].split())
            out.append({"id": cid, "a": a, "b": b, "why": why, "fix": any(old in flat for old, _ in KNOWN_FIXES[cid])})
    return out


def fix_contradiction(text: str, cid: str) -> str:
    for old, new in KNOWN_FIXES.get(cid, ()):
        text = re.sub(r"\s+".join(map(re.escape, old.split())), lambda _: new, text)
    return text


# --- Text ändern ------------------------------------------------------------------------------------------
def _clean_rule(text) -> list:
    """Zeilen einer Regel ohne mitgetippte Nummer und ohne Leerzeilen."""
    if not isinstance(text, str) or len(text) > TEXT_MAX or "\x00" in text:
        raise ValueError(f"Eine Regel darf höchstens {TEXT_MAX} Zeichen haben.")
    lines = [ln.rstrip() for ln in unicodedata.normalize("NFC", text).replace("\r\n", "\n").split("\n") if ln.strip()]
    if not lines:
        raise ValueError("Bitte einen Text für die Regel eingeben.")
    lines[0] = _LEADING_NR.sub("", lines[0]).strip()
    return [lines[0]] + ["   " + ln.strip() for ln in lines[1:]]


def change_rule(text: str, line: int, old: str, new: str) -> str:
    """Ersetzt die Regel ab Zeile `line`, wenn dort noch genau `old` steht. Leerer neuer Text entfernt sie."""
    lines = text.split("\n")
    before = old.split("\n")
    m = _ITEM.match(before[0])
    if not isinstance(line, int) or line < 1 or not m or lines[line - 1:line - 1 + len(before)] != before:
        raise ValueError("Die Regel steht nicht mehr an dieser Stelle. Bitte die Seite neu öffnen.")
    after = []
    if new.strip():
        after = _clean_rule(new)
        after[0] = f"{m.group(1)}. {after[0]}"
    return "\n".join(lines[:line - 1] + after + lines[line - 1 + len(before):])


def _insert(text: str, group: str, new_rules: list) -> str:
    """Hängt Regeln (je eine Liste von Zeilen) an die Gruppe an; fehlt die Überschrift, kommt sie nach der letzten
    Regel dazu."""
    rules = parse(text)["rules"]
    nr = max((int(re.match(r"\d+", r["nr"]).group()) for r in rules), default=0)
    block = []
    for lines in new_rules:
        nr += 1
        block += [f"{nr}. {lines[0]}", *lines[1:]]
    out = text.rstrip("\n").split("\n") if text.strip() else []
    same = [r for r in rules if r["group"].casefold() == group.casefold()]
    if same:
        out[same[-1]["end"]:same[-1]["end"]] = block
    else:
        level = min((h[0] for h in map(_head, out) if h and "regel" in h[1].casefold() and h[0] > 1), default=2)
        at = rules[-1]["end"] if rules else len(out)
        out[at:at] = ["", "#" * min(level + 1, 6) + " " + group, "", *block]
    return "\n".join(out) + "\n"


def add_rule(text: str, new: str) -> str:
    return _insert(text, vorlagen.OWN_GROUP, [_clean_rule(new)])


def add_topics(text: str, numbers) -> str:
    """Ergänzt fehlende Grundregeln in ihrer Gruppe."""
    for group in vorlagen.GROUPS:
        lines = [[f"**{title}** {body}"] for nr, (g, title, body) in vorlagen.RULES.items() if g == group and nr in numbers]
        if lines:
            text = _insert(text, group, lines)
    return text


# --- Dateien ------------------------------------------------------------------------------------------------
class _Draft:
    """Sammelt Änderungen an mehreren Dateien, jede höchstens einmal. Zeilenenden und BOM bleiben erhalten."""

    def __init__(self, root):
        self.root = Path(root)
        self.old = {}   # Pfad → (Fingerabdruck, BOM, CRLF, Text) oder None
        self.new = {}

    def text(self, rel: str) -> "str | None":
        if rel in self.new:
            return self.new[rel]
        if rel not in self.old:
            self.old[rel] = None
            p = vw.target(self.root, rel)
            if p.is_file() and not p.is_symlink():
                raw, fp = vorschlag.read(self.root, rel)
                bom, text = vorschlag.decode(raw)
                self.old[rel] = (fp, bom, "\r\n" in text, text.replace("\r\n", "\n"))
        return self.old[rel][3] if self.old[rel] else None

    def set(self, rel: str, text: str) -> None:
        self.text(rel)
        self.new[rel] = text

    def changes(self) -> list:
        out = []
        for rel, text in self.new.items():
            old = self.old[rel]
            if old is None:
                out.append(vorschlag.Change(rel, None, text.encode("utf-8")))
            elif text != old[3]:
                out.append(vorschlag.Change(rel, old[0], old[1] + (text.replace("\n", "\r\n") if old[2] else text).encode("utf-8")))
        return out


def _join(rel: str, name: str) -> str:
    return f"{rel}/{name}" if rel else name


def _without_code(text: str) -> str:
    out, in_code = [], False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_code = not in_code
        elif not in_code:
            out.append(re.sub(r"`[^`]*`", " ", line))
    return "\n".join(out)


def _with_imports(d: _Draft, rel: str, depth: int = 0, seen=None, closed=lambda rel: False) -> str:
    """Text einer Datei samt allem, was Claude Code beim Start über @Pfad mitlädt (nur innerhalb des Ordners). closed: Was
    dabei nicht gelesen werden darf."""
    seen = seen if seen is not None else set()
    if rel in seen or depth > IMPORT_DEPTH or closed(rel):
        return ""
    seen.add(rel)
    try:
        text = d.text(rel) or ""
    except (ValueError, OSError, vorschlag.ProposalError, vw.WriteConflict):
        return ""
    folder = rel.rpartition("/")[0]
    parts = [text]
    for name in _IMPORT.findall(_without_code(text)):
        name = name.rstrip(".,;:)")
        if not name.startswith(("/", "~")):
            parts.append(_with_imports(d, _join(folder, name.removeprefix("./")), depth + 1, seen, closed))
    return "\n".join(parts)


def loaded(root, rel: str, exclude=(), alone: bool = False) -> str:
    """Die Regeltexte für eine KI, die sie nicht selbst lädt: von außen nach innen je Ordner AGENTS.md und CLAUDE.md mit allem,
    worauf sie verweisen, so wie Claude Code es hält. alone: nur, was in diesem Brain selbst liegt."""
    hidden, d, seen, out = rule_matcher(list(exclude)), _Draft(root), set(), []
    closed = lambda p: hidden(p) or ".." in p.split("/") or alone and bool(rel) and not p.startswith(f"{rel}/")
    parts = rel.split("/") if rel else []
    for n in range(len(parts) if alone else 0, len(parts) + 1):
        for name in ("AGENTS.md", "CLAUDE.md", "CLAUDE.local.md"):
            path = _join("/".join(parts[:n]), name)
            text = _with_imports(d, path, 0, seen, closed).strip()
            if text and _without_code(text).strip("@ \n") != "AGENTS.md":
                out.append(f"## Aus {path}\n\n{text}")
    return "\n\n".join(out)[:LOADED_MAX]


def _files(d: _Draft, rel: str) -> tuple:
    """(Pfad der Regeldatei, ihr Text): AGENTS.md, sonst eine CLAUDE.md mit eigenen Regeln, sonst leer."""
    agents, claude = _join(rel, "AGENTS.md"), _join(rel, "CLAUDE.md")
    if d.text(agents) is not None:
        return agents, d.text(agents)
    if (d.text(claude) or "").strip():
        return claude, d.text(claude)
    return "", ""


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def check(root, rel: str, brains: list) -> dict:
    """Regeln eines Brains und was daran zu tun ist. brains: alle Brains im Ordner ([{rel, name, purpose}])."""
    root = Path(root)
    d = _Draft(root)
    path, text = _files(d, rel)
    doc = parse(text)
    lines = text.split("\n")
    checks = []

    def add(cid, ok, fix=False, **more):
        checks.append({"id": cid, "ok": ok, "fix": bool(fix and not ok), **more})

    if rel:
        start = _norm(_with_imports(d, "CLAUDE.md"))
        add("wegweiser", any(f"{rel}/{part}" in start for part in ("AGENTS.md", "CLAUDE.md", "wiki")), True)
    if not path:
        add("regeln", False, True)
    else:
        if path.endswith("AGENTS.md"):
            claude = _without_code(d.text(_join(rel, "CLAUDE.md")) or "")
            if "AGENTS.md" not in {x.removeprefix("./").rstrip(".,;:)") for x in _IMPORT.findall(claude)}:
                add("claude", False, True)
        bad = contradictions(doc)
        add("widerspruch", not bad, any(c["fix"] for c in bad), items=bad)
        gone = missing_topics(text)
        add("themen", not gone, True, items=gone)
    core = [n for n in vorlagen.CORE_PAGES[:3] if not config.on_disk(root / _join(rel, f"wiki/{n}.md")).is_file()]
    add("kern", not core, True, items=core)
    count = len(text.splitlines())
    if path:
        add("laenge", count <= LINES_MAX, lines=count, limit=LINES_MAX)
    rules = [{**r, "old": "\n".join(lines[r["line"] - 1:r["end"]])} for r in doc["rules"]]
    return {"file": path, "lines": count, "rules": rules, "checks": checks, "shield": shield(text, rules), **about(text)}


def _signpost(d: _Draft, brains: list, vault_name: str) -> None:
    section = vorlagen.signpost([b for b in brains if b["rel"]])
    text = d.text("CLAUDE.md")
    if text is None:
        intro = vorlagen.IMPORT + "\n" if d.text("AGENTS.md") is not None else f"# {vault_name}\n"
        d.set("CLAUDE.md", f"{intro}\n{section}")
        return
    a, b = text.find(vorlagen.SIGN_START), text.find(vorlagen.SIGN_END)
    if 0 <= a < b:
        text = text[:a] + section + text[b + len(vorlagen.SIGN_END):].removeprefix("\n")
    else:
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + section
    d.set("CLAUDE.md", text)


def fixes(root, rel: str, ids, brains: list, vault_name: str, today: str = "", areas=()) -> list:
    """Änderungen zu den gewünschten Punkten aus `check`, je Datei zusammengefasst ([vorschlag.Change])."""
    root = Path(root)
    d = _Draft(root)
    ids = set(ids)
    me = next((b for b in brains if b["rel"] == rel), None) or {"rel": rel, "name": rel.rpartition("/")[2] or vault_name,
                                                                "purpose": ""}
    path, text = _files(d, rel)
    if "regeln" in ids and not path:
        d.set(_join(rel, "AGENTS.md"), vorlagen.agents(me["name"], me["purpose"], areas))
    if ids & {"claude", "regeln"} and (path.endswith("AGENTS.md") or not path):
        claude = d.text(_join(rel, "CLAUDE.md")) or ""
        d.set(_join(rel, "CLAUDE.md"), vorlagen.IMPORT + "\n" + (f"\n{claude}" if claude.strip() else ""))
    if path and ids & {"widerspruch", "themen"}:
        if "widerspruch" in ids:
            for c in contradictions(parse(text)):
                text = fix_contradiction(text, c["id"])
        if "themen" in ids:
            text = add_topics(text, [t["nr"] for t in missing_topics(text)])
        d.set(path, text)
    if "kern" in ids:
        for page in vorlagen.CORE_PAGES[:3]:
            if d.text(_join(rel, f"wiki/{page}.md")) is None:
                d.set(_join(rel, f"wiki/{page}.md"), vorlagen.core_page(page, me["name"], me["purpose"], areas, today))
    if "wegweiser" in ids and rel:
        _signpost(d, brains if any(b["rel"] == rel for b in brains) else [*brains, me], vault_name)
    return d.changes()


def edit(root, rel: str, change) -> list:
    """Änderung an der Regeldatei von Hand: {"line", "old", "new"} (eine Regel), {"add": Text} oder {"text": ganze
    Datei}. Liefert [vorschlag.Change]."""
    if not isinstance(change, dict):
        raise ValueError("Ungültige Anfrage.")
    d = _Draft(root)
    path, text = _files(d, rel)
    path = path or _join(rel, "AGENTS.md")
    if isinstance(change.get("text"), str):
        new = change["text"].replace("\r\n", "\n")
        if not new.strip() or len(new) > FILE_MAX or "\x00" in new:
            raise ValueError("Die Regeldatei darf nicht leer und nicht zu lang sein.")
        text = new if new.endswith("\n") else new + "\n"
    elif isinstance(change.get("add"), str):
        text = add_rule(text, change["add"])
    elif isinstance(change.get("old"), str) and isinstance(change.get("new"), str):
        text = change_rule(text, change.get("line"), change["old"], change["new"])
    else:
        raise ValueError("Ungültige Anfrage.")
    d.set(path, text)
    return d.changes()
