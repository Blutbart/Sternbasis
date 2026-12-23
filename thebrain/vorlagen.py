"""Alle Texte, die die App in ein Brain schreibt: Regeln, Startseite, Index, Log, Wegweiser.

Nur Text, keine Logik. Das Datum kommt immer als Parameter. Keine Ordner außer `raw/` und `wiki/`, keine Nummern.
"""

KINDS = ("privat", "dienstlich", "allgemein")
GROUPS = ("In jeder Sitzung", "Einmal pro Woche", "Immer")
GROUP_NOTES = {GROUPS[1]: "Das übernimmt der Wochenlauf, in anderen Sitzungen nur, was gerade anliegt."}
OWN_GROUP = "Eigene Regeln"
QUESTIONS = "Fragen an dich"
CORE_PAGES = ("start", "index", "log", "meine-arbeitsregeln")
IMPORT = "@AGENTS.md"

# Die zwölf Regeln: Nummer → (Gruppe, Überschrift, Text)
RULES = {
    1: (GROUPS[0], "Erst lesen, dann antworten.",
        "Lies `wiki/start.md`, dann `wiki/index.md`, dann nur die Seiten, die passen. In `raw/` siehst du nach, wenn es "
        "auf den genauen Wortlaut ankommt oder das Wiki nicht reicht. Nenne in der Antwort die Seiten, auf die du dich "
        "stützt."),
    2: (GROUPS[0], "Neues sofort eintragen.",
        "Erfährst du etwas, das ich wieder brauche, trägst du es ohne Rückfrage ein: auf die passende Seite oder auf "
        "eine neue, mit Datum und Quelle. Gebe ich dir eine Datei, legst du sie zuerst unverändert in `raw/` ab."),
    3: (GROUPS[0], "Sammelseiten mitziehen.",
        "Betrifft es auch eine andere Seite, zum Beispiel eine Person, ein Gerät, einen Vertrag oder eine Übersicht, "
        "änderst du sie im selben Zug."),
    4: (GROUPS[0], "Zum Schluss nachführen.",
        "Neue Seiten kommen in `wiki/index.md`, jede Änderung bekommt einen Eintrag in `wiki/log.md`, und "
        "`wiki/start.md` zeigt den aktuellen Stand. Sag mir in einem Satz, was du geändert hast."),
    5: (GROUPS[1], "Alte Seiten prüfen.",
        "Nimm die Seiten, die am längsten nicht aktualisiert wurden, und vergleiche sie mit ihren Quellen."),
    6: (GROUPS[1], "Ordnung schaffen.",
        "Suche Widersprüche, kaputte Verweise und Doppeltes. Eindeutiges richtest du, auch durch Umbenennen. Unklares "
        f"kommt als Frage auf die Startseite unter „{QUESTIONS}“."),
    7: (GROUPS[1], "Erledigtes ins Archiv.",
        "Was erledigt oder überholt ist, verschiebst du nach `wiki/archiv/` und nimmst es aus dem Index."),
    8: (GROUPS[1], "Startseite kurz halten.",
        "Sie passt auf eine Bildschirmseite: aktueller Stand, was ansteht, offene Fragen."),
    9: (GROUPS[2], "Nichts löschen, Originale nie ändern.",
        "Überholtes bleibt im Archiv. In `raw/` kommt nur Neues dazu."),
    10: (GROUPS[2], "Keine Zugangsdaten.",
         "Passwörter, PINs, Codes und Schlüssel schreibst du nie auf. Du vermerkst nur, in welchem Original sie stehen."),
    11: (GROUPS[2], "Jede Aussage mit Quelle.",
         "Fehlt sie, steht „ungeprüft“ dabei. Widersprechen sich zwei Quellen, nennst du beide. Was sich ändern kann, "
         "bekommt ein Stand-Datum."),
    12: (GROUPS[2], "Diese Regeln ändern sich nur mit meinem Ja.",
         "Schlag Änderungen vor und schreib sie erst nach meiner Zustimmung hier hinein. Die `CLAUDE.md` daneben enthält "
         f"nur `{IMPORT}` und bleibt so."),
}

# Zusätze je Art des Brains, sie stehen unter „Eigene Regeln“
KIND_RULES = {
    "privat": (
        ("Hier steht nur Privates.",
         "Dienstliches bleibt draußen, auch wenn es in einem Original steht. Sag mir dann kurz, was du ausgelassen hast."),
        ("Andere Menschen.",
         "Über andere trägst du nur ein, was aus meinen eigenen Quellen stammt, nie aus Websuchen oder fremden Profilen. "
         "Besonders sensible Angaben (Gesundheit, Religion, Politik) nur, wenn ich es ausdrücklich will."),
    ),
    "dienstlich": (
        ("Hier steht nur Dienstliches.",
         "Privates bleibt draußen, auch wenn es in einem Original steht. Sag mir dann kurz, was du ausgelassen hast."),
        ("Kolleginnen, Kollegen und Ansprechpartner.",
         "Nur Sachliches zur Zusammenarbeit: Rolle, Zuständigkeit, Erreichbarkeit, gemeinsame Vorgänge. Keine "
         "Bewertungen, nichts Privates, nichts über Gesundheit, Religion oder Politik."),
    ),
    "allgemein": (),
}


def rule_line(nr, title: str, text: str) -> str:
    return f"{nr}. **{title}** {text}"


def agents(name: str, purpose: str, areas, kind: str = "allgemein") -> str:
    """AGENTS.md eines Brains. areas: [(Name, Ordnername)]."""
    if kind not in KIND_RULES:
        raise ValueError("Unbekannte Art.")
    zweck = purpose.strip() or "(Bitte in einem Satz ergänzen, worum es in diesem Brain geht.)"
    area_lines = "".join(f"  - `{slug}/`: {title}\n" for title, slug in areas)
    parts = []
    for group in GROUPS:
        lines = [rule_line(nr, title, text) for nr, (g, title, text) in RULES.items() if g == group]
        note = GROUP_NOTES[group] + "\n\n" if group in GROUP_NOTES else ""
        parts.append(f"### {group}\n\n{note}" + "\n".join(lines) + "\n")
    own = [rule_line(13 + i, title, text) for i, (title, text) in enumerate(KIND_RULES[kind])]
    if own:
        parts.append(f"### {OWN_GROUP}\n\n" + "\n".join(own) + "\n")
    return f"""# {name}: Regeln für Claude

Dieser Ordner ist ein Brain nach dem Prinzip „LLM Wiki“ von Andrej Karpathy: Die Originale liegen unverändert in `raw/`, das Wissen daraus pflegst du in `wiki/`. Ich lese, frage und gebe dir Neues, du hältst Ordnung. Schreib einfach und auf Deutsch.

**Worum es geht:** {zweck}

## Aufbau

- `raw/`: Originale, so wie sie kamen
- `wiki/`: das Wissen. Direkt darin liegen nur vier Seiten:
  - `start.md`: Startseite mit aktuellem Stand und offenen Fragen
  - `index.md`: Verzeichnis nach Bereichen, jede Seite mit einer Zeile
  - `log.md`: Chronik, neue Einträge kommen ans Ende
  - `meine-arbeitsregeln.md`: was du über meine Arbeitsweise gelernt hast
- Bereiche in `wiki/`, je ein Ordner ohne Unterordner:
{area_lines}  - `quellen/`: eine Seite je Original mit Zusammenfassung
  - `archiv/`: Erledigtes und Überholtes

Einen neuen Bereich legst du an, wenn mehrere Seiten sonst nirgends passen.

## Was ins Brain gehört

Was ich wieder brauche: Fakten, Entscheidungen, Abläufe, Fristen, Erfahrungen. Nicht hinein gehören allgemeines Wissen, das jede Suche liefert, einmalige Fragen und ganze Chat-Mitschnitte.

## Die Regeln

{chr(10).join(parts)}
## Form

- Eine Sache je Seite, lieber viele kurze Seiten mit Verweisen als wenige lange.
- Dateinamen klein, mit Bindestrichen, ohne Umlaute, im ganzen Wiki nur einmal vergeben.
- Verweise schreibst du als `[[dateiname]]` oder `[[dateiname|Text]]`, ohne Ordner davor.
- Jede Seite beginnt mit diesem Kopf:

```
---
titel: Stromvertrag
erstellt: JJJJ-MM-TT
aktualisiert: JJJJ-MM-TT
quellen: ["raw/stromvertrag.pdf"]
tags: [vertrag]
---
```

- Ein Eintrag im Log: `## [JJJJ-MM-TT] art | Was`, mit den Arten `neu`, `frage`, `aufräumen` und `regel`.
- Größere Entscheidungen bekommen eine eigene Seite: Ausgangslage, Möglichkeiten, „offen“ oder „entschieden“.
"""


def _page(title: str, today: str, body: str) -> str:
    return (f"---\ntitel: {title}\nerstellt: {today}\naktualisiert: {today}\nquellen: []\ntags: []\n---\n\n"
            f"# {title}\n\n{body}")


def core_page(page: str, name: str, purpose: str, areas, today: str) -> str:
    """Inhalt einer der vier Kernseiten."""
    if page == "start":
        zweck = purpose.strip() or "Worum es hier geht, steht in den Regeln (`AGENTS.md`)."
        return _page("Start", today, f"{zweck}\n\n## Stand\n\n- Noch leer. Gib Claude eine erste Datei oder Notiz.\n\n"
                                     f"## Was ansteht\n\n- Nichts.\n\n## {QUESTIONS}\n\n- Keine.\n\n"
                                     "Alles im Überblick: [[index]]. Chronik: [[log]]. Arbeitsweise: "
                                     "[[meine-arbeitsregeln]].\n")
    if page == "index":
        heads = "".join(f"## {title}\n\n" for title, _ in areas)
        return ("# Index\n\nAlle Seiten nach Bereichen, jede mit einer Zeile. Was im Archiv liegt, steht hier nicht.\n\n"
                f"{heads}## Quellen\n")
    if page == "log":
        return (f"# Log\n\nChronik, neue Einträge kommen ans Ende.\n\n## [{today}] regel | {name} angelegt\n\n"
                "Regeln, Startseite, Index und Log sind angelegt.\n")
    if page == "meine-arbeitsregeln":
        return _page("Meine Arbeitsregeln", today, "Was Claude über meine Arbeitsweise gelernt hat. Jede Regel mit Datum, "
                                                   "neue ersetzen ältere zum selben Thema.\n\n- Noch keine.\n")
    raise ValueError("Unbekannte Seite.")


# Unsichtbare Marken im Ordner des Nutzers. Sie behalten den früheren Namen der App, damit vorhandene Wegweiser gefunden werden.
SIGN_START = "<!-- The Brain: Wegweiser -->"
SIGN_END = "<!-- The Brain: Ende -->"


def signpost(brains) -> str:
    """Abschnitt für die CLAUDE.md im obersten Ordner. brains: [{"rel", "name", "purpose"}]."""
    lines = []
    for b in brains:
        about = b["purpose"].strip().rstrip(".")
        lines.append(f"- **{b['name']}**" + (f" ({about})" if about else "") + f": Regeln in `{b['rel']}/AGENTS.md`")
    return (f"{SIGN_START}\n## Brains in diesem Ordner\n\nHier liegt Wissen, das du pflegst. Geht es um eines dieser Themen "
            "oder erfährst du etwas Neues dazu, lies zuerst die Regeln des Brains und arbeite danach:\n\n"
            + "\n".join(lines) + f"\n{SIGN_END}\n")


def outside(path: str, name: str, purpose: str) -> str:
    """Text zum Kopieren für Sitzungen, die ganz woanders starten (die App schreibt ihn nie selbst)."""
    about = purpose.strip().rstrip(".")
    return (f"Mein Wissen „{name}“" + (f" ({about})" if about else "") + f" liegt in `{path}`. Geht es darum, lies zuerst "
            f"`{path}/AGENTS.md` und arbeite nach den Regeln dort.")
