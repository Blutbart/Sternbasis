"""Brains finden und alles zusammenstellen, was die Oberfläche von ihnen zeigt.

Ein Brain ist ein Ordner mit `wiki/` und einer Regeldatei (AGENTS.md oder CLAUDE.md), auch der eingebundene Ordner
selbst. Dazu gibt es für alles Übrige den Eintrag „Ganzer Ordner“: Dort sind die obersten Ordner die Bereiche.
Gerechnet wird beim Einlesen aus den gelesenen Seiten. So bleibt die Ansicht da, wenn ein Netzlaufwerk fehlt.

Eine Ansicht (view) enthält:
  areas      Bereiche: key (Ordnername), name, count, color
  region     je Platz ein Buchstabe: „A“ = erster Bereich, „-“ = keiner
  pages      [Kennung, Titel, Bereich, Platz, angelegt, aktualisiert, Zahl der Verweise, Wörter], Tage seit 1970
  core       Startseite, Index, Log, Arbeitsregeln: [Kennung, Titel, "", 0, angelegt, aktualisiert, Verweise, Wörter]
  sources    Quellenseiten, Platz im Kleinhirn; archive: nur Kennung und Titel
  originals  Dateien in raw/, loose: Nummern derer, die keine Seite nennt, roots: [Seite, Original]
  links      Paare von Nummern in pages + core + sources, hintereinander
"""
import json
import posixpath
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from . import layout, rules, vorlagen
from .care import parse_date, source_entries
from .config import slugify

VERSION = 1
FOLDER = "*"         # Kennung von „Ganzer Ordner“ (ein Brain hat seinen Pfad als Kennung, der Ordner selbst "")
AREAS_MAX = 16
COLORS = 12
REST = "+"
LOOSE_AREA = "wiki"
LINKS_MAX = 6000
ORIGINALS_MAX = 3000
CORE_MAX = 4
CREATED = ("erstellt", "created", "angelegt", "datum", "date")
UPDATED = ("aktualisiert", "updated", "stand", "geändert", "modified")

_NUMBER = re.compile(r"^\d{1,2}[ ._-]+(?=\S)")
_RAW_PATH = re.compile(r"raw/[^\]\"'`|)\n]+")
_LINK = re.compile(r"\[\[([^\]\n|#]+)")
_AREA_LINE = re.compile(r"^[ \t]*[-*][ \t]+`([^`/\n]+)/`[ \t]*[:–-][ \t]*(\S.*)$", re.M)
_LOG_DAY = re.compile(r"\[?(\d{4}-\d{2}-\d{2})\]?")
_EPOCH = date(1970, 1, 1)


def day_of(ts: float) -> int:
    return (datetime.fromtimestamp(ts).date() - _EPOCH).days


def _day(value) -> int:
    """Tage seit 1970, 0 ohne brauchbares Datum."""
    d = parse_date(value)
    return max(0, (d - _EPOCH).days) if d else 0


def plain_name(folder: str) -> str:
    """Ordnername ohne führende Nummer („30 Garten“ → „Garten“)."""
    return _NUMBER.sub("", folder)


# --- Finden -----------------------------------------------------------------------------------------------
def find(notes, vault_name: str) -> list:
    """[{"rel", "name", "purpose"}], nach Pfad sortiert."""
    by_id = {n.id.casefold(): n for n in notes}
    found = {}
    for n in notes:
        parts = n.path.split("/")
        for k, part in enumerate(parts[:-1]):
            rel = "/".join(parts[:k])
            if part.casefold() != "wiki" or rel in found:
                continue
            base = f"{rel}/".casefold() if rel else ""
            files = [by_id[base + f] for f in ("agents", "claude") if base + f in by_id]
            if files:
                info = rules.about(files[0].body)
                found[rel] = {"rel": rel, "purpose": info["purpose"],
                              "name": info["name"] or plain_name(parts[k - 1] if k else vault_name)}
    return [found[rel] for rel in sorted(found, key=str.casefold)]


def owner(rels, path: str):
    """Tiefstes Brain, in dem eine Datei liegt, sonst None."""
    best = None
    for rel in rels:
        if (not rel or path.startswith(rel + "/")) and (best is None or len(rel) > len(best)):
            best = rel
    return best


def within(chosen, path: str) -> bool:
    """Liegt eine Seite, Datei oder ein Brain in einem der ausgewählten Brains? Ein Brain umfasst alles in seinem Ordner,
    auch ein weiteres Brain darin, denn beim Fragen liest die KI dort ebenfalls."""
    return any(rel in ("", FOLDER) or path == rel or path.startswith(rel + "/") for rel in chosen)


def place(rel: str, path: str) -> tuple:
    """(Art, Bereich) einer Seite in ihrem Brain: page, core, source, archive, original oder other."""
    parts = (path[len(rel) + 1:] if rel else path).split("/")
    top = parts[0].casefold() if len(parts) > 1 else ""
    if top == "raw":
        return "original", ""
    if top != "wiki":
        return "other", ""
    if len(parts) == 2:
        return ("core", "") if parts[1][:-3].casefold() in vorlagen.CORE_PAGES else ("page", LOOSE_AREA)
    kind = {"quellen": "source", "archiv": "archive"}.get(parts[1].casefold())
    return (kind, "") if kind else ("page", parts[1])


# --- Namen der Bereiche --------------------------------------------------------------------------------------
def _umlauts(notes) -> dict:
    """Wörter mit Umlauten aus den Titeln, nach ihrer Schreibweise als Ordnername („kueche“ → „Küche“)."""
    out = {}
    for n in notes:
        for word in re.findall(r"\w+", n.title):
            if re.search(r"[äöüß]", word.casefold()):
                out.setdefault(slugify(word, ""), word)
                for k in range(1, len(word) - 2):   # auch Wortteile: „Lieblingsbücher“ → „bücher“
                    out.setdefault(slugify(word[k:], ""), word[k:])
    return out


def _pretty(key: str, words: dict) -> str:
    text = " ".join(words.get(w.casefold(), w) for w in re.split(r"[-_ ]+", key) if w)
    return text[:1].upper() + text[1:] if text else key


def _area_names(rel: str, notes, keys: list) -> list:
    """[(Ordnername, Anzeigename)] in der Reihenfolge des Index, dazu leere Bereiche aus den Regeln."""
    base = f"{rel}/" if rel else ""
    by_id = {n.id.casefold(): n for n in notes}
    index = by_id.get(f"{base}wiki/index".casefold())
    agents = by_id.get(f"{base}AGENTS".casefold())
    heads = {slugify(s[1], ""): s[1] for s in (index.sections if index else ())}
    listed = {m.group(1): m.group(2).rstrip().rstrip(".") for m in _AREA_LINE.finditer(agents.body if agents else "")}
    listed = {k: v for k, v in listed.items() if k not in ("raw", "wiki", "quellen", "archiv") and len(v) <= 60}
    words = _umlauts(notes)
    order = {slug: k for k, slug in enumerate(heads)}
    out = []
    for key in sorted({*keys, *listed}, key=lambda k: (k == LOOSE_AREA, order.get(slugify(k, ""), 999), k not in keys, k)):
        name = "Ohne Bereich" if key == LOOSE_AREA else heads.get(slugify(key, "")) or listed.get(key) or _pretty(key, words)
        out.append((key, name))
    return out


# --- Tage ------------------------------------------------------------------------------------------------------
def _first_mentions(log) -> dict:
    """Aus dem Log: Name einer Seite → frühester Tag, an dem sie dort steht."""
    out: dict = {}
    for _, heading, _, _, text in (log.sections if log else ()):
        m = _LOG_DAY.search(heading)
        day = _day(m.group(1)) if m else 0
        for target in _LINK.findall(heading + "\n" + text) if day else ():
            key = posixpath.basename(target.strip()).casefold()
            out[key] = min(day, out.get(key, day))
    return out


def _dates(n, mentions: dict, first_seen: dict) -> list:
    first = lambda keys: next((d for d in (_day(n.frontmatter.get(k)) for k in keys) if d), 0)
    born, updated = first(CREATED), first(UPDATED)
    born = (born or updated or mentions.get(posixpath.basename(n.id).casefold(), 0) or _day(first_seen.get(n.id))
            or day_of(n.mtime))
    return [born, max(born, updated)]


# --- Ansicht ---------------------------------------------------------------------------------------------------
def _merge_small(areas: list, pages: dict) -> list:
    """Höchstens AREAS_MAX Bereiche, die kleinsten kommen zusammen in „Weitere“."""
    if len(areas) <= AREAS_MAX:
        return areas
    small = {k for k, _ in sorted(areas, key=lambda a: (-len(pages.get(a[0], ())), a[0]))[AREAS_MAX - 1:]}
    pages[REST] = [n for k, _ in areas if k in small for n in pages.pop(k, ())]
    return [a for a in areas if a[0] not in small] + [(REST, "Weitere")]


def _colors(areas: list, old) -> dict:
    old = old if isinstance(old, dict) else {}
    out = {REST: -1}
    for key, _ in areas:
        if type(old.get(key)) is int and 0 <= old[key] < COLORS and old[key] not in out.values():
            out[key] = old[key]
    for key, _ in areas:
        if key not in out:
            used = Counter(out.values())
            out[key] = min(range(COLORS), key=lambda c: (used[c], c))
    return out


def _letters(region: list, keys: list) -> str:
    """Bereich je Platz als Buchstabe: „A“ = erster Bereich, „-“ = keiner."""
    return "".join(chr(65 + keys.index(k)) if k else "-" for k in region)


def sketch(areas: list) -> dict:
    """So teilt sich ein Brain auf, das es noch nicht gibt. areas: [(Name, Ordnername)] wie in neu.check_areas."""
    keys = [key for _, key in areas]
    colors = _colors([(key, "") for key in keys], None)
    region = layout.arrange([(key, []) for key in keys])["region"]
    return {"areas": [{"key": key, "name": name, "count": 0, "color": colors[key]} for name, key in areas],
            "region": _letters(region, keys)}


def _view(info: dict, areas: list, pages: dict, core: list, sources: list, archive: list, originals: list, notes,
          edges, first_seen: dict, old) -> tuple:
    """areas: [(key, Name)], pages: key → Seiten. Liefert (Ansicht, was davon gemerkt wird)."""
    old = old if isinstance(old, dict) else {}
    areas = _merge_small(areas, pages)
    shown = {n.id for group in (*pages.values(), core, sources) for n in group}
    quiet = {n.id for n in core if posixpath.basename(n.id).casefold() in ("log", "meine-arbeitsregeln")}
    links = [(a, b) for a, b in edges if a in shown and b in shown and a not in quiet and b not in quiet]
    degree = Counter(x for pair in links for x in pair)
    log = next((n for n in core if posixpath.basename(n.id).casefold() == "log"), None)
    mentions = _first_mentions(log)

    keys = [k for k, _ in areas]
    before = old.get("region")
    if isinstance(before, str) and isinstance(old.get("keys"), list):
        names = [str(k) for k in old["keys"]]
        before = [names[ord(c) - 65] if 0 <= ord(c) - 65 < len(names) else "" for c in before]
    ranked = [(k, [n.id for n in sorted(pages.get(k, ()), key=lambda n: (-degree[n.id], n.id))]) for k in keys]
    seats = layout.arrange(ranked, {"region": before, "pages": old.get("pages")})
    back = layout.spread(sorted(n.id for n in sources), layout.back_seats(),
                         old.get("back") if isinstance(old.get("back"), dict) else {})
    colors = _colors(areas, old.get("colors"))
    region = _letters(seats["region"], keys)

    row = lambda n, area, seat: [n.id, n.title, area, seat, *_dates(n, mentions, first_seen), degree[n.id], n.words]
    view = {
        "id": info["id"], "kind": info["kind"], "name": info["name"], "purpose": info["purpose"],
        "areas": [{"key": k, "name": name, "count": len(pages.get(k, ())), "color": colors[k]} for k, name in areas],
        "region": region,
        "pages": [row(n, k, seats["pages"][n.id]) for k, key in enumerate(keys) for n in sorted(pages.get(key, ()), key=lambda n: n.id)],
        "core": [row(n, "", 0) for n in core],
        "sources": [row(n, "", back[n.id]) for n in sorted(sources, key=lambda n: n.id)],
        "archive": [[n.id, n.title] for n in sorted(archive, key=lambda n: n.id)],
        "originals": originals[:ORIGINALS_MAX], "original_count": len(originals),
    }
    number = {r[0]: i for i, r in enumerate(view["pages"] + view["core"] + view["sources"])}
    view["links"] = _pairs(links, number, len(view["pages"]))
    view["roots"], view["loose"] = _roots(view["originals"], [n for n in notes if n.id in shown or n in archive], number)
    return view, {"keys": keys, "region": region, "pages": seats["pages"], "back": back, "colors": {k: colors[k] for k in keys}}


def _pairs(links: list, number: dict, n_pages: int) -> list:
    """Verweise als Nummern, jede Verbindung einmal. Wird es zu viel, fallen die zu Startseite und Index zuerst weg."""
    seen, out = set(), []
    for a, b in sorted(links, key=lambda x: (number[x[0]] >= n_pages or number[x[1]] >= n_pages, x)):
        pair = frozenset((a, b))
        if pair not in seen and len(out) < 2 * LINKS_MAX:
            seen.add(pair)
            out += [number[a], number[b]]
    return out


def _roots(originals: list, notes: list, number: dict) -> tuple:
    """([[Seite, Original]] aus dem Feld „quellen“, Nummern der Originale, die keine Seite nennt)."""
    where = {posixpath.basename(p).casefold(): i for i, p in enumerate(originals)}
    if not where:
        return [], []
    stems = {posixpath.splitext(name)[0]: i for name, i in where.items()}

    def hit(ref: str):
        name = posixpath.basename(ref.strip().rstrip("/")).casefold()
        return where.get(name, stems.get(name))
    roots, used = set(), set()
    for n in notes:
        for ref in source_entries(n.frontmatter.get("quellen")):
            i = hit(ref.strip("[]"))
            if i is not None:
                used.add(i)
                if n.id in number:
                    roots.add((number[n.id], i))
        for ref in (*_RAW_PATH.findall(n.body), *(link.target for link in n.links if "raw/" in link.target), *n.embeds):
            i = hit(ref)
            if i is not None:
                used.add(i)
    return [list(r) for r in sorted(roots)], [i for i in range(len(originals)) if i not in used]


def _folder_groups(kinds: list) -> tuple:
    """Seiten des ganzen Ordners nach obersten Ordnern: ([(key, Name)], key → Seiten, lose Seiten)."""
    depth = 0
    while True:
        tops = {n.path.split("/")[depth] if n.path.count("/") > depth else "" for n in kinds}
        if len(tops) != 1 or tops == {""}:
            break
        depth += 1
    pages, single = {}, []
    for n in kinds:
        if n.path.count("/") > depth:
            pages.setdefault(n.path.split("/")[depth], []).append(n)
        else:
            single.append(n)
    if single and (len(single) > CORE_MAX or not pages):
        pages["."], single = single, []
    clean = Counter(plain_name(k) for k in pages)
    label = lambda k: "Einzelne Seiten" if k == "." else plain_name(k) if clean[plain_name(k)] == 1 else k
    return [(k, label(k)) for k in sorted(pages, key=lambda k: (k == ".", label(k).casefold()))], pages, single


def build(vault, notes: list, edges, originals: list, first_seen: dict, old=None) -> tuple:
    """Alle Brains eines Ordners: ({"version", "list", "views"}, gemerkte Lage für das nächste Mal)."""
    old = old if isinstance(old, dict) and old.get("version") == VERSION and isinstance(old.get("views"), dict) else {"views": {}}
    found = find(notes, vault.name)
    rels = [b["rel"] for b in found]
    home = {n.id: owner(rels, n.path) for n in notes}
    out, lage, entries = {}, {}, []
    outside = 0
    everything = {"page": [], "source": [], "archive": [], "original": []}
    for b in found:
        groups: dict = {k: [] for k in ("core", "source", "archive")}
        pages: dict = {}
        for n in notes:
            if home[n.id] != b["rel"]:
                continue
            kind, area = place(b["rel"], n.path)
            if kind == "page":
                pages.setdefault(area, []).append(n)
            elif kind in groups:
                groups[kind].append(n)
            elif kind == "other" and posixpath.basename(n.id).casefold() not in ("agents", "claude"):
                outside += 1
            everything["page" if kind in ("core", "other") else kind].append(n)
        info = {"id": b["rel"], "kind": "brain", "name": b["name"], "purpose": b["purpose"]}
        core = sorted(groups["core"], key=lambda n: vorlagen.CORE_PAGES.index(posixpath.basename(n.id).casefold()))
        prefix = f"{b['rel']}/raw/" if b["rel"] else "raw/"
        raw = [p for p in originals if p.startswith(prefix)]
        view, keep = _view(info, _area_names(b["rel"], notes, list(pages)), pages, core, groups["source"],
                           groups["archive"], raw, notes, edges, first_seen, old["views"].get(b["rel"]))
        out[b["rel"]], lage[b["rel"]] = view, keep
        entries.append({**info, "pages": len(view["pages"])})
    free = [n for n in notes if home[n.id] is None]
    if len(found) != 1 or free or outside:
        info = {"id": FOLDER, "kind": "folder", "name": "Ganzer Ordner", "purpose": ""}
        areas, pages, single = _folder_groups(everything["page"] + free)
        view, keep = _view(info, areas, pages, sorted(single, key=lambda n: n.id), everything["source"],
                           everything["archive"], [p for p in originals if owner(rels, p) is not None], notes, edges,
                           first_seen, old["views"].get(FOLDER))
        out[FOLDER], lage[FOLDER] = view, keep
        entries.append({**info, "pages": len(view["pages"])})
    return {"version": VERSION, "list": entries, "views": out}, {"version": VERSION, "views": lage}


def load(home, vault_id: str) -> dict:
    """Was beim letzten Einlesen entstanden ist (siehe build). Ohne brauchbare Datei ist die Liste leer."""
    try:
        data = json.loads((Path(home) / "vaults" / vault_id / "brains.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    ok = isinstance(data, dict) and data.get("version") == VERSION
    return data if ok else {"version": VERSION, "list": [], "views": {}}
