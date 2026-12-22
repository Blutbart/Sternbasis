"""Fundliste ohne KI: rechnet nur aus Suchdatenbank, Landkarte und Ansicht eines Brains und ändert nichts.

Die Liste bekommt der Wochenlauf mit auf den Weg, und die Seite „Pflege“ zeigt sie. Geprüft werden Seiten, Quellen
und Kernseiten, nicht Archiv, Log und Originale. Arten (KINDS): Verweise ins Leere, Seiten, die oft genannt werden und
fehlen, offene Widersprüche, gleiche Titel, Seiten, die der Index nicht nennt, fehlende Quellen, mehrdeutige Verweise,
fast leere Seiten, kurze Seiten mit vielen Verweisen, lange nicht aktualisierte Seiten.

Alle Listen sind sortiert und auf LIST_MAX begrenzt; die Zahlen zählen alles.
"""
import re
import unicodedata
from datetime import date, timedelta
from pathlib import Path, PurePosixPath

from .note import PROP_MAX, parse_frontmatter, split_list
from .store import connect

LIST_MAX = 200
EMPTY_CHARS = 20     # weniger Zeichen Text: fast leer
THIN_CHARS = 400     # kurze Seite …
THIN_MENTIONS = 5    # … auf die so viele andere verweisen
MISSING_MIN = 3      # so viele Seiten nennen eine, die es nicht gibt
STALE_DAYS = 365
CONFLICT_WORD = "widerspr"
SOURCES_FIELD = "quellen"
ITEM_MAX = 200
ITEMS_MAX = 20
TEXT_ITEMS = 15      # so viele Funde je Art stehen im Auftrag an Claude
HEAD_READ = 32 * 1024

KINDS = {
    "broken": "Verweise ins Leere",
    "missing_pages": "Oft genannt, aber ohne Seite",
    "conflicts": "Offene Widersprüche",
    "duplicates": "Gleicher Titel auf mehreren Seiten",
    "unlisted": "Fehlt im Index",
    "sources": "Quelle nicht gefunden",
    "ambiguous": "Verweis passt auf mehrere Seiten",
    "empty": "Fast leere Seiten",
    "thin": "Kurze Seite, auf die viele verweisen",
    "stale": "Über ein Jahr nicht aktualisiert",
}

_EPOCH = date(1970, 1, 1)
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*)$")
_NONE = {"", "keine", "keiner", "keines", "–", "-", "—", "nichts", "n/a"}


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def _sort_key(s: str) -> tuple:
    base = "".join(ch for ch in unicodedata.normalize("NFD", s) if not unicodedata.combining(ch))
    return (base.casefold(), s)


def _by_title(n: dict) -> tuple:
    return (_sort_key(n["title"]), n["id"])


def _rows(db, sql: str, args=()) -> list:
    con = connect(db)
    if con is None:
        return []
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def parse_date(value):
    """JJJJ-MM-TT (auch mit Uhrzeit dahinter) als date, sonst None."""
    m = _DATE.match(str(value or "").strip())
    try:
        return date(*map(int, m.groups())) if m else None
    except ValueError:
        return None


# --- Texte ------------------------------------------------------------------------------------------------
def list_items(text: str) -> list:
    """Listenpunkte eines Abschnitts (gekürzt); ohne Liste die ersten Zeilen als ein Punkt."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    items = []
    for ln in lines:
        m = _LIST_ITEM.match(ln)
        if m and m.group(1).strip() and len(ln) - len(ln.lstrip()) < 2:
            items.append(" ".join(m.group(1).split())[:ITEM_MAX])
    if not items and lines:
        items = [" ".join(" ".join(lines[:3]).split())[:ITEM_MAX]]
    return items[:ITEMS_MAX]


def is_none_marker(text: str) -> bool:
    """Leer oder nur „Keine“ / „_Keine._“ / „–“ (auch als Listenpunkt)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) > 1:
        return False
    s = lines[0] if lines else ""
    m = _LIST_ITEM.match(s)
    s = re.sub(r"[*_`]", "", m.group(1) if m else s).strip().rstrip(".!").strip().casefold()
    return s in _NONE


# --- Quellenangaben ------------------------------------------------------------------------------------------
_EXT = re.compile(r"\.[A-Za-z0-9]{1,6}$")
_REF_ID = re.compile(r"^[\w-]+#\w+$")  # z. B. archiv#1114


def source_entries(value) -> list:
    """Einträge eines Quellen-Felds (Liste oder Text mit Kommas)."""
    items = value if isinstance(value, list) else split_list(str(value or ""))
    return [x for x in (str(x or "").strip().strip("\"'").strip() for x in items) if x]


def is_path_like(entry: str) -> bool:
    """Sieht wie ein Pfad aus: enthält „/“ oder endet auf eine Dateiendung; keine Adresse, kein Verweis wie
    „archiv#12“, kein Wikilink, kein Satz mit Leerzeichen ohne Endung."""
    e = entry.strip()
    if not e or "://" in e or e.startswith(("[[", "mailto:")) or _REF_ID.match(e):
        return False
    ends = bool(_EXT.search(e)) or e.endswith("/")
    return ends or ("/" in e and " " not in e)


def resolve_source(root, note_rel: str, entry: str):
    """Sucht den Pfad vom Ordner der Seite aufwärts bis zum eingebundenen Ordner. Rückgabe: Pfad relativ dazu oder
    None (nicht gefunden). Was außerhalb liegt, gilt als nicht gefunden."""
    root = Path(root)
    e = entry.split("#", 1)[0].strip()
    if not e:
        return None
    try:
        base_root = root.resolve()
    except OSError:
        return None
    if e.startswith("/"):
        bases, e = [PurePosixPath("")], e.lstrip("/")
    else:
        parent = PurePosixPath(_nfc(note_rel)).parent
        bases = [parent, *parent.parents]
    for base in bases:
        cand = root / str(base) / e if str(base) not in ("", ".") else root / e
        try:
            if cand.exists():
                real = cand.resolve()
                if real == base_root or base_root in real.parents:
                    return real.relative_to(base_root).as_posix()
        except (OSError, ValueError):
            continue
    return None


# --- Die Listen -------------------------------------------------------------------------------------------------
def _duplicates(titles: dict) -> list:
    groups: dict = {}
    for nid, title in titles.items():
        groups.setdefault(_nfc(title).casefold().strip(), []).append({"id": nid, "title": title})
    out = [{"title": g[0]["title"], "notes": sorted(g, key=lambda n: _sort_key(n["id"]))}
           for key, g in groups.items() if key and len(g) > 1]
    return sorted(out, key=lambda g: (_sort_key(g["title"]), g["notes"][0]["id"]))


def _conflicts(db, titles: dict) -> list:
    """Abschnitte (jede Ebene), deren Überschrift nach Widerspruch klingt. Verschachteltes zählt einmal."""
    out, open_until = [], {}
    for nid, heading, line, end, text in _rows(db, "SELECT note_id, heading, line, end_line, text FROM sections "
                                                   "ORDER BY note_id, line"):
        if (nid not in titles or CONFLICT_WORD not in _nfc(heading).casefold() or open_until.get(nid, 0) >= line
                or is_none_marker(text)):
            continue
        open_until[nid] = end
        out.append({"id": nid, "title": titles[nid], "heading": heading, "line": line, "items": list_items(text)})
    return sorted(out, key=lambda n: (*_by_title(n), n["line"]))


def _target_key(target: str) -> str:
    t = _nfc(target).strip().split("#", 1)[0].split("|", 1)[0].strip()
    return (t[:-3] if t.lower().endswith(".md") else t).casefold()


def _broken(graph: dict, titles: dict) -> tuple:
    """(Verweise ins Leere, Ziele, die so oft genannt werden, dass eine Seite fehlt)."""
    groups: dict = {}
    for src, target in graph.get("broken", ()):
        if src in titles and _target_key(target):
            groups.setdefault(_target_key(target), {}).setdefault(src, target.split("#", 1)[0].split("|", 1)[0].strip())
    single, missing = [], []
    for srcs in groups.values():
        notes = sorted(({"id": s, "title": titles[s]} for s in srcs), key=_by_title)
        if len(srcs) >= MISSING_MIN:
            missing.append({"target": srcs[notes[0]["id"]], "count": len(srcs), "notes": notes[:ITEMS_MAX]})
        else:
            single += [{**n, "target": srcs[n["id"]]} for n in notes]
    return (sorted(single, key=lambda n: (*_by_title(n), n["target"])),
            sorted(missing, key=lambda g: (-g["count"], _sort_key(g["target"]))))


def _ambiguous(graph: dict, titles: dict) -> list:
    out = [{"id": a["source"], "title": titles[a["source"]], "target": a["target"], "chosen": a["chosen"],
            "candidates": a["candidates"][:ITEMS_MAX]} for a in graph.get("ambiguous", ()) if a["source"] in titles]
    return sorted(out, key=lambda n: (*_by_title(n), n["target"]))


def _unlisted(graph: dict, view: dict) -> list:
    """Seiten, auf die der Index nicht verweist (nur, wenn er überhaupt mit Verweisen arbeitet)."""
    index = next((r[0] for r in view["core"] if r[0].rsplit("/", 1)[-1].casefold() == "index"), None)
    listed = {t for s, t in graph.get("edges", ()) if s == index}
    if not listed:
        return []
    return sorted(({"id": r[0], "title": r[1]} for r in view["pages"] if r[0] not in listed), key=_by_title)


def _short(db, titles: dict, pages: set) -> tuple:
    """(fast leere Seiten, kurze Seiten mit vielen Verweisen darauf). Quellen und Kernseiten dürfen kurz sein."""
    mentions = dict(_rows(db, "SELECT target, COUNT(DISTINCT source) FROM edges WHERE source != target GROUP BY target"))
    empty, thin = [], []
    for nid, chars in _rows(db, "SELECT id, chars FROM notes WHERE chars < ?", (THIN_CHARS,)):
        if nid not in titles:
            continue
        item = {"id": nid, "title": titles[nid], "chars": chars}
        if chars < EMPTY_CHARS:
            empty.append(item)
        elif nid in pages and mentions.get(nid, 0) >= THIN_MENTIONS:
            thin.append({**item, "mentions": mentions[nid]})
    return sorted(empty, key=_by_title), sorted(thin, key=lambda n: (-n["mentions"], *_by_title(n)))


def _bases(note_rel: str) -> list:
    """Ordner der Seite und alle darüber, als Anfang eines Pfads."""
    return ["" if str(p) == "." else f"{p}/" for p in PurePosixPath(_nfc(note_rel)).parents]


def _known(known: set, note_rel: str, entry: str) -> bool:
    """Gab es diese Quelle beim letzten Einlesen?"""
    e = _nfc(entry.split("#", 1)[0].strip()).rstrip("/")
    return any(b + e.lstrip("/") in known for b in ([""] if e.startswith("/") else _bases(note_rel)))


def _dead_sources(db, root, titles: dict) -> list:
    """Pfade im Feld „quellen“, die es nicht gibt. Auf dem Laufwerk sieht die App nur nach, was sie nicht schon kennt."""
    files = {_nfc(r[0]) for r in _rows(db, "SELECT path FROM notes UNION SELECT path FROM assets")}
    known, out = files.union(*(map(str, PurePosixPath(f).parents) for f in files)) - {"."}, []
    for nid, rel, short in _rows(db, "SELECT n.id, n.path, p.value FROM notes n JOIN props p ON p.note_id = n.id "
                                     "WHERE p.key = ? AND p.value != ''", (SOURCES_FIELD,)):
        if nid not in titles:
            continue
        if len(short) < PROP_MAX and all(_known(known, rel, e) for e in source_entries(short) if is_path_like(e)):
            continue
        try:
            with open(Path(root) / rel, "rb") as fh:
                head = fh.read(HEAD_READ).decode("utf-8", errors="replace")
        except OSError:
            continue
        fields, _, _ = parse_frontmatter(head.lstrip("\ufeff"))
        for entry in source_entries(fields.get(SOURCES_FIELD)):
            if is_path_like(entry) and not _known(known, rel, entry) and resolve_source(root, rel, entry) is None:
                out.append({"id": nid, "title": titles[nid], "source": entry[:ITEM_MAX]})
    return sorted(out, key=lambda n: (*_by_title(n), n["source"]))


def _stale(view: dict, today: date) -> list:
    limit = (today - timedelta(days=STALE_DAYS) - _EPOCH).days
    old = sorted((r[5], r[0], r[1]) for r in view["pages"] if 0 < r[5] < limit)
    return [{"id": nid, "title": title, "date": (_EPOCH + timedelta(days=day)).isoformat()} for day, nid, title in old]


def hide_key(kind: str, item: dict) -> str:
    """Womit ein Fund beim Ausblenden wiedererkannt wird, innerhalb seiner Art."""
    if kind == "duplicates":
        return "t:" + _nfc(item["title"]).casefold().strip()
    if kind in ("broken", "ambiguous"):
        return f"{item['id']}→{item['target']}"
    if kind == "missing_pages":
        return _target_key(item["target"])
    if kind == "sources":
        return f"{item['id']}→{item['source']}"
    if kind == "conflicts":
        return f"{item['id']}#{item['heading']}"
    return item["id"]


def findings(db, graph, view: dict, root, today: date, hidden=()) -> dict:
    """{Art: {"label", "count", "items", "hidden"}} für ein Brain; Arten ohne Fund fehlen. view: Ansicht aus brains.py,
    graph: Landkarte aus dem Einlesen, hidden: ausgeblendete Funde, wie sie in „hide“ standen."""
    graph = graph or {}
    rows = [r for r in (*view["pages"], *view["core"], *view["sources"]) if r[0].rsplit("/", 1)[-1].casefold() != "log"]
    titles = {r[0]: r[1] for r in rows}
    broken, missing = _broken(graph, titles)
    empty, thin = _short(db, titles, {r[0] for r in view["pages"]})
    lists = {"broken": broken, "missing_pages": missing, "conflicts": _conflicts(db, titles), "duplicates": _duplicates(titles),
             "unlisted": _unlisted(graph, view), "sources": _dead_sources(db, root, titles),
             "ambiguous": _ambiguous(graph, titles), "empty": empty, "thin": thin, "stale": _stale(view, today)}
    hidden = set(hidden)
    out = {}
    for kind, label in KINDS.items():
        items = [{**i, "hide": f"{kind}|{hide_key(kind, i)}"} for i in lists[kind]]
        keep = [i for i in items if i["hide"] not in hidden]
        if items:
            out[kind] = {"label": label, "count": len(keep), "items": keep[:LIST_MAX], "hidden": len(items) - len(keep)}
    return out


# --- Als Text für den Auftrag an Claude ---------------------------------------------------------------------------
def _line(kind: str, i: dict, base: str) -> str:
    page = lambda nid: f"`{nid.removeprefix(base)}.md`"
    if kind == "duplicates":
        return f"„{i['title']}“: " + ", ".join(page(n["id"]) for n in i["notes"])
    if kind == "missing_pages":
        return f"„{i['target']}“, genannt in " + ", ".join(page(n["id"]) for n in i["notes"][:5])
    if kind == "broken":
        return f"{page(i['id'])}: `[[{i['target']}]]`"
    if kind == "ambiguous":
        return f"{page(i['id'])}: `[[{i['target']}]]` passt auf " + ", ".join(page(c) for c in i["candidates"][:5])
    if kind == "sources":
        return f"{page(i['id'])}: `{i['source']}`"
    if kind == "conflicts":
        return f"{page(i['id'])}, Abschnitt „{i['heading']}“"
    if kind == "stale":
        return f"{page(i['id'])}, zuletzt {i['date']}"
    return page(i["id"])


def as_text(found: dict, limit: int = TEXT_ITEMS, brain: str = "") -> str:
    """Pfade gelten ab dem Ordner des Brains, dort startet Claude."""
    base, parts = f"{brain}/" if brain else "", []
    for kind, label in KINDS.items():
        items = found.get(kind, {}).get("items") or []
        if not items:
            continue
        lines = ["- " + _line(kind, i, base) for i in items[:limit]]
        if found[kind]["count"] > limit:
            lines.append(f"- … und {found[kind]['count'] - limit} weitere")
        parts.append(f"{label}:\n" + "\n".join(lines))
    return "\n\n".join(parts)
