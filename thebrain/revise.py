"""Korrekturen einarbeiten: Die KI schlägt Ersetzungen in genau einer Seite vor, der Mensch sieht Vorher und
Nachher und übernimmt.

- Die KI liefert nur JSON: Ersetzungen „Zeile von bis bis durch Text“, „bis = von − 1“ fügt ein, leerer Text löscht.
- Der Kern prüft jede Ersetzung (Anzahl, Bereich, keine Überschneidung, Kopf-Begrenzungen bleiben) und setzt sie von
  unten nach oben ein. Zeilenenden und BOM bleiben. Bei einem Fehler wird nichts geändert.
- Geschrieben wird erst beim Übernehmen (vorschlag.accept: prüfen, sichern, ersetzen), danach werden die
  umgesetzten Korrekturen als erledigt markiert.
"""
from pathlib import Path

from . import comments, config, vorschlag
from . import vaultwrite as vw

NOTE_MAX = 100 * 1024
CHANGES_MAX = 10
CHANGE_TEXT_MAX = 20_000
LINK_TITLES_MAX = 50
REASON_MAX = 500

SCHEMA = {
    "type": "object",
    "properties": {
        "aenderungen": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"von_zeile": {"type": "integer"}, "bis_zeile": {"type": "integer"},
                               "text": {"type": "string"}},
                "required": ["von_zeile", "bis_zeile", "text"],
                "additionalProperties": False,
            },
        },
        "erledigt": {"type": "array", "items": {"type": "string"}},
        "nicht_umgesetzt": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "grund": {"type": "string"}},
                "required": ["id", "grund"],
                "additionalProperties": False,
            },
        },
        "hinweis": {"type": "string"},
    },
    "required": ["aenderungen", "erledigt", "nicht_umgesetzt", "hinweis"],
    "additionalProperties": False,
}

SYSTEM = (
    "Du setzt Korrekturen in genau einer Markdown-Seite um. Du darfst Text umformulieren, ergänzen und streichen, "
    "aber nur auf dieser Seite und nur so weit, wie die Korrekturen es verlangen. Halte dich an die Regeln des "
    "Brains. Erfinde keine Inhalte. Antworte nur mit JSON nach dem Schema: "
    "{\"aenderungen\": [{\"von_zeile\": N, \"bis_zeile\": M, \"text\": \"…\"}], \"erledigt\": [\"k-…\"], "
    "\"nicht_umgesetzt\": [{\"id\": \"k-…\", \"grund\": \"…\"}], \"hinweis\": \"kurz auf Deutsch\"}. "
    "Die Zeilen von_zeile bis bis_zeile (einschließlich) werden durch text ersetzt. bis_zeile = von_zeile − 1 heißt: "
    "vor von_zeile einfügen. Ein leerer text löscht die Zeilen. Höchstens 10 Änderungen, ohne Überschneidung, "
    "Zeilennummern beziehen sich immer auf die Seite, wie du sie bekommst. Die Begrenzungen --- des Kopfbereichs "
    "bleiben stehen. Nenne in erledigt nur Korrekturen, die du wirklich umgesetzt hast."
)


class RevisionError(vorschlag.ProposalError):
    """Ungültige Antwort der KI oder ungültige Eingabe. Es wurde nichts geändert."""


# --- Auftrag ---------------------------------------------------------------------------------
def build_request(note_text: str, items: list, rules: list, link_titles: list, extra: str = "") -> str:
    """items: Korrekturen als dict (id, Stelle, Zitat, Text). Seite mit Zeilennummern, Regeln, Titel der Verweise."""
    lines = note_text.splitlines()
    head = vorschlag.header_lines(note_text.splitlines(keepends=True))
    parts = [f"## Regeln aus {path}\n\n{text.strip()}" for path, text in rules]
    numbered = "\n".join(f"{i:>4}| {ln}" for i, ln in enumerate(lines, 1))
    info = (f"Die Zeilen 1 bis {head} sind der Kopfbereich. Die Zeilen 1 und {head} (---) bleiben unverändert."
            if head else "Die Seite hat keinen Kopfbereich.")
    parts.append(f"## Seite ({len(lines)} Zeilen)\n\n{info}\n\n{numbered}")
    if link_titles:
        parts.append("## Verlinkte Seiten (nur Titel)\n\n" + "\n".join(f"- {t}" for t in link_titles[:LINK_TITLES_MAX]))
    out = []
    for c in items:
        place = "ganze Seite" if c["whole"] else ("Stelle nicht mehr gefunden" if c["detached"] else
                                                   f"Zeile {c['line_from']}–{c['line_to']}")
        quote = ("\n" + "\n".join("> " + q for q in c["quote"].split("\n"))) if c["quote"] else ""
        out.append(f"### {c['id']} ({place}){quote}\n\n{c['text']}")
    parts.append("## Korrekturen\n\n" + "\n\n".join(out))
    if extra:
        parts.append(f"## Zusätzlicher Hinweis\n\n{extra}")
    parts.append("Antworte nur mit dem JSON.")
    return "\n\n".join(parts) + "\n"


# --- Ersetzungen einsetzen -------------------------------------------------------------
def _is_fence(line: str) -> bool:
    return line.rstrip("\r\n").rstrip() in ("---", "...")


def apply_changes(raw: bytes, changes) -> bytes:
    """Setzt die Ersetzungen ein und liefert den neuen Inhalt. Ungültiges → RevisionError, nichts wird geändert."""
    bom, text = vorschlag.decode(raw)
    lines = text.splitlines(keepends=True)
    n = len(lines)
    if not isinstance(changes, list) or not changes:
        raise RevisionError("Die KI hat keine Änderung vorgeschlagen.")
    if len(changes) > CHANGES_MAX:
        raise RevisionError(f"Die KI hat zu viele Änderungen vorgeschlagen (höchstens {CHANGES_MAX}). Nichts geändert.")
    nl = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    head = vorschlag.header_lines(lines)
    parsed = []
    for item in changes:
        if not isinstance(item, dict):
            raise RevisionError("Die Antwort der KI ist ungültig. Nichts geändert.")
        a, b, t = item.get("von_zeile"), item.get("bis_zeile"), item.get("text")
        if any(isinstance(x, bool) or not isinstance(x, int) for x in (a, b)) or not isinstance(t, str):
            raise RevisionError("Die Antwort der KI ist ungültig. Nichts geändert.")
        if "\x00" in t or len(t) > CHANGE_TEXT_MAX:
            raise RevisionError("Die KI hat einen zu langen Text vorgeschlagen. Nichts geändert.")
        insert = b == a - 1
        if a < 1 or a > n + (1 if insert else 0) or b < a - 1 or b > n:
            raise RevisionError(f"Die KI wollte Zeile {a} bis {b} ändern, die Seite hat nur {n} Zeilen. Nichts geändert.")
        body = t.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        if insert and not body.strip():
            raise RevisionError("Die KI wollte leeren Text einfügen. Nichts geändert.")
        if head:
            touches_fence = (not insert and (a <= 1 <= b or a <= head <= b)) or (insert and a == 1)
            if touches_fence:
                raise RevisionError("Die KI wollte die Begrenzung --- des Kopfbereichs ändern. Nichts geändert.")
            in_head = (a < head) if not insert else (a <= head)
            if in_head and any(_is_fence(x) for x in body.split("\n")):
                raise RevisionError("Die KI wollte eine Zeile --- in den Kopfbereich schreiben. Nichts geändert.")
        parsed.append((a, b, insert, body))
    # keine Überschneidung: Ersetzungen belegen Zeilen, Einfügungen eine Lücke zwischen Zeilen
    used, gaps = set(), set()
    for a, b, insert, _ in parsed:
        if insert:
            if a - 1 in gaps:
                raise RevisionError("Zwei Einfügungen an derselben Stelle. Nichts geändert.")
            gaps.add(a - 1)
        else:
            rng = set(range(a, b + 1))
            if rng & used:
                raise RevisionError("Die KI hat sich überschneidende Änderungen vorgeschlagen. Nichts geändert.")
            used |= rng
    for a, b, insert, _ in parsed:
        if insert and any(lo <= a - 1 < hi for lo, hi in _spans(parsed)):
            raise RevisionError("Eine Einfügung liegt mitten in einer Ersetzung. Nichts geändert.")
    out = list(lines)
    if out and not out[-1].endswith(("\n", "\r")):
        out[-1] += nl
        had_end = False
    else:
        had_end = True
    # von unten nach oben, damit die Zeilennummern stimmen
    for a, b, insert, body in sorted(parsed, key=lambda x: (x[0], 0 if x[2] else 1), reverse=True):
        new = [ln + nl for ln in body.split("\n")] if body else []
        if insert:
            out[a - 1:a - 1] = new
        else:
            out[a - 1:b] = new
    result = "".join(out)
    if not had_end and result.endswith(nl):
        result = result[:-len(nl)]
    new_lines = result.splitlines(keepends=True)
    if head:
        if not new_lines or not _is_fence(new_lines[0]) or vorschlag.header_lines(new_lines) == 0:
            raise RevisionError("Der Kopfbereich wäre kaputt gegangen. Nichts geändert.")
    elif new_lines and new_lines[0].rstrip("\r\n").rstrip() == "---" and vorschlag.header_lines(new_lines):
        raise RevisionError("Die KI wollte einen Kopfbereich anlegen. Nichts geändert.")
    return bom + result.encode("utf-8")


def _spans(parsed):
    """Ersetzte Bereiche (erste Zeile, letzte Zeile): eine Lücke g liegt darin, wenn erste <= g < letzte."""
    return [(a, b) for a, b, insert, _ in parsed if not insert and b >= a]


# --- Vorschlag und Übernehmen ----------------------------------------------------------------
def selected_comments(root, comment_dir: str, rel: str, note_text: str, ids) -> list:
    """Offene Korrekturen mit den gewünschten Kennungen (unbekannte werden ignoriert), als dict mit Stelle."""
    data = comments.list_for(root, comment_dir, rel, note_text)
    want = set(ids or ())
    return [c for c in data["comments"] if c["status"] == "offen" and c["id"] in want]


def propose(home, vault_id: str, root, rel: str, comment_dir: str, ids, extra, link_titles, ask, clock) -> dict:
    """ask(prompt, schema, system, cwd) → Antwort als dict. Liefert {id, diff, hinweis, erledigt, nicht_umgesetzt}."""
    root = Path(root)
    rel = vw.check_rel(rel)
    raw, fp = vorschlag.read(root, rel)
    if len(raw) > NOTE_MAX:
        raise RevisionError("Die Seite ist zu groß für einen Vorschlag (höchstens 100 KB). Der Wochenlauf arbeitet die Korrektur ein.")
    _, text = vorschlag.decode(raw)
    items = selected_comments(root, comment_dir, rel, text, ids)
    if not items:
        raise RevisionError("Keine offene Korrektur ausgewählt.")
    extra = " ".join(str(extra or "").split())[:2000]
    prompt = build_request(text, items, vorschlag.rules_for(root, rel), list(link_titles or []), extra)
    answer = ask(prompt, SCHEMA, SYSTEM, config.on_disk(root / rel).parent)
    if not isinstance(answer, dict):
        raise RevisionError("Die Antwort der KI ist ungültig. Nichts geändert.")
    known = {c["id"] for c in items}
    done = [k for k in dict.fromkeys(answer.get("erledigt") or []) if isinstance(k, str) and k in known]
    skipped = [{"id": x["id"], "grund": str(x.get("grund") or "")[:REASON_MAX]}
               for x in (answer.get("nicht_umgesetzt") or [])
               if isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"] in known]
    hint = answer.get("hinweis") if isinstance(answer.get("hinweis"), str) else ""
    base = {"hinweis": hint[:2000], "erledigt": done, "nicht_umgesetzt": skipped, "comments": [c["id"] for c in items]}
    if not answer.get("aenderungen"):
        return dict(base, id=None, diff=[])
    change = vorschlag.Change(rel, fp, apply_changes(raw, answer.get("aenderungen")))
    pid = vorschlag.remember(vault_id, [change], "vor Korrektur", clock(), {"comments": done, "comment_dir": comment_dir})
    return dict(base, id=pid, diff=vorschlag.diff_lines(raw, change.new))


def accept(home, vault_id: str, root, proposal_id, clock) -> dict:
    """Schreibt den Vorschlag (mit Sicherung davor) und markiert die umgesetzten Korrekturen als erledigt."""
    root = Path(root)
    res = vorschlag.accept(home, vault_id, root, proposal_id, clock)
    meta, page = res.pop("meta"), res.pop("files")[0]
    res.update(page, done=[])
    if meta.get("comments"):
        try:
            res["done"] = comments.mark_done(root, meta["comment_dir"], page["path"], meta["comments"], clock())
        except (vw.WriteConflict, comments.CommentError, ValueError, OSError):
            res["hint"] = "Die Seite ist geändert, die Korrektur konnte aber nicht als erledigt markiert werden."
    return res
