"""Suchen, wie man Deutsch schreibt: andere Endungen, hintere Wortteile, ae statt ä, ss statt ß, Tippfehler, ganze Fragen.

Die Suchdatenbank selbst kennt nur Wortanfänge. Dieses Modul sieht in ihrem Wortverzeichnis nach, welche Wörter zur Eingabe
passen, und macht daraus Abfragen in Stufen. Was genau passt, steht so immer oben, alles Weitere kommt danach:
  0      jedes Wort steht so da, vielleicht länger („Konto“ findet „Kontoauszug“)
  1      gleicher Wortstamm oder andere Schreibweise („Impfungen“ findet „Impfung“, „Muellabfuhr“ findet „Müllabfuhr“)
  2      Teil eines Wortes („Pumpe“ findet „Wärmepumpe“), sonst ein Tippfehler
  NEAR   nur, wenn bis dahin nichts da ist: Es fehlt mindestens ein Wort.
Verglichen wird in kleinen Buchstaben ohne Akzente, so stehen die Wörter auch im Verzeichnis.
"""
import os
import re
import sqlite3
import threading

from .auszug import fold

NEAR = 3
WORDS_MAX = 12        # so viele Wörter einer Eingabe zählen
TERMS_MAX = 60        # so viele Wörter aus dem Verzeichnis je Wort der Eingabe, häufige zuerst
PART_MIN = 5          # ab dieser Länge zählt ein Wortteil überall, ein kürzerer nur am Ende („Helm“ in „Fahrradhelm“)
GUESS_START = 8       # so lang muss ein vertippter Wortanfang sein, sonst wird aus „Handy“ ein „Händler“
INDEXES_MAX = 4

# Kleine Wörter, die in einer Frage stehen, aber nicht das Gesuchte sind. Ohne Akzente, wie verglichen wird.
SMALL = frozenset("""
aber alle allem allen aller alles als also am an auch auf aus bei beim bin bis bist da dann das dass dein deine deinem deinen
deiner dem den denn der des dich die dies diese diesem diesen dieser dieses dir doch dort du durch ein eine einem einen einer
eines er es etwas euch fur gab gegen gibt hab habe haben hat hatte hatten heißt heisst hier hinter ich ihm ihn ihr ihre ihrem
ihren ihrer im in ins ist ja jede jedem jeden jeder jedes kann kein keine keinem keinen keiner konnen lauft man mein meine
meinem meinen meiner meines mich mir mit muss nach nicht noch nun nur ob oder ohne sein seine seinem seinen seiner seit sich
sie sind so soll steht uber um und uns unser unsere unserem unseren unserer unter viel viele vom von vor wann war waren warum
was weil welche welchem welchen welcher welches wem wen wenn wer werden wie wieso wieviel wir wird wo woher wohin worauf wurde
zu zum zur zwischen a an and are did do does how is of the to what when where which who why""".split())

_TOKEN = re.compile(r"[^\W_]+")
_E = re.compile(r"(?<![aeiouq])([aou])e")
_ENDINGS = ("ern", "em", "en", "er", "es", "e")
_vocabularies, _lock = {}, threading.Lock()


def tokens(text: str) -> list:
    return _TOKEN.findall(fold(text or ""))


def wanted(text: str) -> list:
    """Die Wörter der Eingabe, auf die es ankommt. Stehen dort nur kleine, dann eben die."""
    words = tokens(text)[:WORDS_MAX]
    return list(dict.fromkeys([w for w in words if w not in SMALL] or words))


def base(word: str) -> str:
    """Eine Schreibweise für ä und ae, ß und ss. „neue“ und „Quelle“ behalten ihr e."""
    return _E.sub(r"\1", word.replace("ß", "ss"))


def stem(word: str) -> str:
    """Wort ohne Endung, damit sich Formen desselben Wortes treffen. Erwartet base(), ein echtes Wort kommt nicht immer heraus."""
    cut = next((word[:-len(end)] for end in _ENDINGS if word.endswith(end) and len(word) - len(end) >= 3), None)
    if cut is None:
        before = word[-2:-1]
        if word.endswith("s") and (before in tuple("bdfghklmnrt") and len(word) > 3 or before in tuple("aoy") and len(word) > 4):
            cut = word[:-1]
        else:
            return word
    if cut.endswith(("inn", "niss")):
        return cut[:-1]
    for end in ("est", "st", "en", "er"):       # „schönsten“, „größeren“
        if cut.endswith(end) and len(cut) - len(end) >= (4 if end in ("en", "er") else 3) and (end != "st" or cut[-3] in "bdfghklmnt"):
            return cut[:-len(end)]
    return cut


def near(one: str, other: str) -> bool:
    """Höchstens ein Tippfehler: ein Buchstabe zu viel, zu wenig, falsch oder zwei vertauscht."""
    if one == other:
        return True
    if abs(len(one) - len(other)) > 1:
        return False
    at = next((i for i, (a, b) in enumerate(zip(one, other)) if a != b), min(len(one), len(other)))
    a, b = one[at:], other[at:]
    return a[1:] == b[1:] or a[1:] == b or a == b[1:] or (a[:2] == b[1::-1] and len(b) > 1 and a[2:] == b[2:])


def fits(text: str, name: str) -> bool:
    """Passt ein Dateiname zur Eingabe? Jedes Wort muss darin vorkommen, auch in anderer Form."""
    words, name = [base(w) for w in wanted(text)], base(fold(name))
    return bool(words) and all(w in name or (len(stem(w)) >= 4 and stem(w) in name) for w in words)


class _Vocabulary:
    def __init__(self, terms):
        self.terms = [(term, b := base(term), stem(b)) for term in terms]

    def like(self, word: str) -> tuple:
        """(gleicher Stamm oder andere Schreibweise, Wortteile). Was mit dem Wort anfängt, findet die Datenbank selbst."""
        b = base(word)
        s = stem(b)
        verb = b[2:-1] if b.startswith("ge") and b.endswith("t") and len(b) >= 7 else ""        # „gekündigt“, „kündigen“
        same, parts = [], []
        for term, tb, ts in self.terms:
            if term.startswith(word):
                continue
            if ts == s or tb.startswith(b) or (len(s) >= PART_MIN and tb.startswith(s)):
                same.append(term)
            elif (s in tb if len(s) >= PART_MIN else len(s) == PART_MIN - 1 and ts.endswith(s)) or (verb and ts == verb) or (
                    len(s) >= PART_MIN and tb == f"ge{s}t"):
                parts.append(term)
        return same[:TERMS_MAX], parts[:TERMS_MAX]

    def has(self, word: str) -> bool:
        return any(term.startswith(word) for term, _, _ in self.terms)

    def guess(self, word: str) -> list:
        """Für ein Wort, das es nicht gibt: vertippt, sonst der hintere Teil („Firmenwagengarage“ findet „Garage“)."""
        b = base(word)
        if len(b) < PART_MIN or re.search(r"\d", b):      # eine Nummer ist nie vertippt gemeint
            return []
        s, size = stem(b), len(b)
        typos = [term for term, tb, _ in self.terms if -2 < len(tb) - size < 2 and near(b, tb)] or [
            term for term, tb, _ in self.terms
            if size >= GUESS_START and tb[0] == b[0] and any(near(b, tb[:size + n]) for n in (-1, 0, 1))]
        return (typos or [term for term, _, ts in self.terms if len(ts) >= PART_MIN and s.endswith(ts)])[:TERMS_MAX]


def _vocabulary(con, path, table: str) -> _Vocabulary:
    """Das Wortverzeichnis bleibt im Speicher, bis die Datei eine andere ist."""
    st = os.stat(path)
    key, now = (str(path), table), (st.st_mtime_ns, st.st_size, st.st_ino)
    with _lock:
        if key in _vocabularies and _vocabularies[key][0] == now:
            return _vocabularies[key][1]
    con.execute(f"CREATE VIRTUAL TABLE temp.verzeichnis USING fts5vocab(main, {table}, row)")
    found = _Vocabulary([row[0] for row in con.execute("SELECT term FROM temp.verzeichnis ORDER BY doc DESC, term")])
    with _lock:
        _vocabularies.pop(key, None)
        _vocabularies[key] = (now, found)
        while len(_vocabularies) > INDEXES_MAX:
            _vocabularies.pop(next(iter(_vocabularies)))
    return found


def rows(con, path, table: str, text: str, sql: str, params, limit: int) -> list:
    """Treffer in Stufen: [(Stufe, Wortanfänge zum Markieren, Zeile)]. sql hat zuerst die Abfrage und zuletzt die Höchstzahl
    als Platzhalter. path: die Datei, aus der con liest."""
    every, words = list(dict.fromkeys(tokens(text)[:WORDS_MAX])), wanted(text)
    if not words:
        return []
    known = _vocabulary(con, path, table)
    starts, same, wide, marks = [f'"{w}"*' for w in every], [], [], list(words)
    for w in words:
        forms, parts = known.like(w)
        if not (forms or parts or known.has(w)):
            parts = known.guess(w)
        same.append(_any(w, forms))
        wide.append(_any(w, forms + parts))
        marks += [term for term in forms + parts if term not in marks]
    stages = [" AND ".join(starts), " AND ".join(same), " AND ".join(wide), " OR ".join(wide)]
    out, seen, asked = [], set(), set()
    for stage, query in enumerate(stages):
        if query in asked or len(out) >= limit or (stage == NEAR and out):
            continue
        asked.add(query)
        for row in con.execute(sql, (query, *params, limit)):
            if row not in seen and len(out) < limit:
                seen.add(row)
                out.append((stage, marks if stage else words, row))
    return out


def _any(word: str, terms: list) -> str:
    return "(" + " OR ".join([f'"{word}"*', *(f'"{t}"' for t in terms)]) + ")"
