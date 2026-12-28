# Sternbasis

**Deutsch** · [English](README.en.md)

Dein Wissen als Raumstation. Sternbasis ist eine App für den Mac, die einen Ordner mit Notizen als Station im Orbit zeigt und ihn zusammen mit Claude oder ChatGPT aktuell hält. Du gibst Neues hinein und stellst Fragen. Um die Ordnung kümmert sich die KI, in jeder Sitzung und einmal pro Woche gründlich. Deine Notizen bleiben gewöhnliche Textdateien.

![Die Station: Jeder farbige Abschnitt ist ein Bereich, jede Leuchte eine Seite](docs/bilder/station.webp)

| Fragen | Pflegen |
|---|---|
| ![Eine Antwort nennt die Seiten, auf denen sie steht. Auf der Station leuchten sie auf.](docs/bilder/fragen.webp) | ![Der letzte Wochenlauf, der Zeitplan und eine offene Frage](docs/bilder/pflege.webp) |
| **Regeln** | **Unterwegs lesen** |
| ![Die zwölf Regeln eines Brains und ihre Prüfung](docs/bilder/regeln.webp) | ![Dasselbe Brain auf dem iPhone](docs/bilder/iphone.webp) |

![Das Ereignis „Das Würfelschiff“: Zwölf Schildfelder halten den Angreifer ab, jedes steht für eine Regel](docs/bilder/ereignis.webp)

<sub>Zu sehen ist ein erfundenes Beispiel. Die Bilder stammen aus der laufenden App. Früher hieß sie „The Brain 2.0“.</sub>

## Was die App kann

- **Ansehen und lesen:** Bereiche, Seiten und ihre Verweise auf der Station, im Gehirn oder als Liste. Die Suche findet auch Text in PDFs, Fotos und Scans, dazu andere Wortformen, Wortteile und Vertipptes.
- **Zwei Welten:** Ein Knopf wechselt zwischen der Raumstation und einem künstlichen Gehirn, auf dem eine Stadt leuchtet. Dort ist jede Seite ein Haus, und aus der Nähe hängt ihr Titel als Reklame daran.
- **Claude oder ChatGPT:** Du wählst, wer in deinem Brain arbeitet, und stellst jederzeit um. Mit zwei Abos beantwortet eine KI deine Fragen, die andere pflegt dein Brain. Ist das Kontingent der einen leer, springt auf Nachfrage die andere ein. Originale und Regeln schützt die App bei beiden auf dieselbe Weise.
- **Frag dein Brain:** Die KI liest nur in deinem Brain und nennt die Seiten, auf denen die Antwort steht. Gute Antworten übernimmst du mit einem Klick.
- **Regeln:** Zwölf Sätze, nach denen die KI in jeder Sitzung arbeitet. Die App prüft, ob sie gefunden werden und ob sie sich widersprechen.
- **Wochenlauf:** Die KI prüft alte Seiten, arbeitet Neues ein, klärt Widersprüche und fragt, wo sie nicht weiterweiß. Die App sichert vorher, prüft danach und nimmt auf Wunsch alles zurück.
- **Ereignisse:** Sechs Rundflüge erklären, was Regeln, Wochenlauf, Sicherungen, Skills und MCP-Server sind, einzeln oder als große Reise. Auf Wunsch liest eine ruhige Stimme vor. Im Alltag zeigen kurze Szenen, wenn wirklich etwas geschieht. Beides lässt sich überspringen oder abschalten.
- **Zeitreise:** Station und Gehirn wachsen von der ersten Seite bis heute.
- **iPhone und iPad:** Im Heimnetz liest und fragst du auch von dort. Du wählst, welche Brains ein Gerät sieht.
- **Auf der NAS:** Auf Wunsch läuft der Kern in Docker auf deiner NAS. Dann gehen iPhone, iPad und Wochenlauf ohne laufenden Mac. So geht es: [nas/README.md](nas/README.md).

## Was du brauchst

- einen Mac mit Apple-Chip (M1 oder neuer) und macOS 14 oder neuer
- für alles mit KI eines von beiden. Ansehen, lesen und suchen geht auch ohne.
  - **Claude:** ein Claude-Abo und das Programm [Claude Code](https://code.claude.com/docs/en/setup)
  - **ChatGPT:** ein ChatGPT-Abo, zu dem [Codex](https://learn.chatgpt.com/docs/pricing) gehört. Das Programm lädt die App selbst.

## Installieren

1. Lade unter [Releases](https://github.com/Blutbart/Sternbasis/releases) die Datei `Sternbasis-<Version>.zip`.
2. Entpacke sie mit einem Doppelklick und zieh **Sternbasis** in den Ordner **Programme**.
3. Öffne die App. Sie ist nicht von Apple beglaubigt, deshalb fragt macOS beim ersten Mal nach:
   - **macOS 15 und neuer:** Schließ den Hinweis. Öffne *Systemeinstellungen → Datenschutz & Sicherheit*, scroll nach unten und klick bei „Sternbasis“ auf **Trotzdem öffnen**.
   - **macOS 14:** Rechtsklick auf die App, dann **Öffnen** und noch einmal **Öffnen**.
4. Leg ein neues Brain an oder binde einen Ordner ein, den du schon hast. In vorhandenen Ordnern ändert die App dabei nichts.

Alles Weitere erklärt die Hilfe in der App (⌘?).

## So ist ein Brain aufgebaut

```
Mein Wissen/
├── CLAUDE.md            Wegweiser: welche Brains es hier gibt
└── Zuhause/
    ├── AGENTS.md        die Regeln, nach denen die KI arbeitet
    ├── CLAUDE.md        enthält nur „@AGENTS.md“, damit Claude die Regeln beim Start findet
    ├── raw/             Originale, unverändert: PDFs, Fotos, Mitschriften
    └── wiki/            das Wissen: eine Sache je Seite, mit Verweisen und Quellen
        ├── start.md     der aktuelle Stand
        ├── index.md     alle Seiten, jede mit einer Zeile
        ├── log.md       jede Änderung mit Datum
        ├── haus/ …      deine Bereiche
        ├── quellen/     eine Seite je Original
        └── archiv/      Erledigtes
```

Das folgt der Idee [„LLM Wiki“](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) von Andrej Karpathy: Die KI beantwortet Fragen nicht jedes Mal neu aus den Originalen, sondern pflegt daraus ein Wiki, das mit jeder Quelle besser wird. Andere Ordner funktionieren auch, etwa ein Tresor aus Obsidian. Die App zeigt sie an und ergänzt auf Wunsch die Regeln.

## Deine Daten

- Deine Seiten liegen nur in deinem Ordner. Ohne die App kannst du sie mit jedem Schreibprogramm weiter nutzen.
- Suche, Sicherungen und Einstellungen liegen auf deinem Mac unter `~/Library/Application Support/The Brain 2.0`.
- Stellst du eine Frage oder startest einen Lauf, gehen die nötigen Seiten über dein eigenes Konto an den Anbieter, den du dafür gewählt hast: mit Claude an Anthropic, mit ChatGPT an OpenAI. Bevor eine KI für die andere einspringt, fragt dich die App. Einmal am Tag fragt die App bei GitHub nach einer neuen Version, das lässt sich abschalten. Programme, die sie für die KI selbst holt (Codex für ChatGPT, auf der NAS auch Claude Code), lädt sie von registry.npmjs.org. Sonst schickt sie nichts ins Netz.
- Die App speichert keine Passwörter. Mit Claude meldest du dich in Claude Code an, auf der NAS steht der Schlüssel dafür nur in deiner `.env`. Mit ChatGPT meldest du dich auf der Seite von OpenAI an, die Anmeldung bleibt auf deinem Mac oder deiner NAS.
- Die KI führt in den Läufen der App keine Befehle aus und sucht nicht im Internet. Originale und Regeln sind dabei gesperrt.

## Umstieg

**Von „The Brain 2.0“:** Zieh Sternbasis in den Ordner Programme und leg die alte App in den Papierkorb. Deine Ordner, Einstellungen und Sicherungen findet die neue von selbst, denn der Datenordner heißt weiter wie bisher.

**Von 0.10:** Version 1.0 konzentriert sich auf das Brain selbst. Vorplanung, Prompt-Generator, Paperless, Kalender, Aufgaben, Wiedervorlage, Tagesnotiz und die Figuren gibt es nicht mehr. Deine Ordner sind nach dem Start sofort da, in ihnen wird nichts geändert. Einzelheiten stehen in der Hilfe unter „Umstieg“. Die alte Version bleibt unter Releases und startet mit ihren Einstellungen weiter.

## Selbst bauen

Nötig sind nur die Command Line Tools (`xcode-select --install`), kein Xcode.

```
sh mac/build.sh install    # baut die App und legt sie in /Applications
sh mac/smoke.sh            # prüft die gebaute App
```

Das Skript lädt ein festes Python (Version und Prüfsumme in `mac/python.env`), übersetzt die Hülle mit `swiftc` und signiert sie ad hoc. Mit `--zip` entsteht die ZIP-Datei. Eine neue Version erscheint, wenn ein Tag wie `v1.0.0` gepusht wird, der zu `__version__` in `thebrain/__init__.py` passt.

## Kommandozeile

Der Kern läuft auch ohne Fenster, mit Python 3.11 oder neuer aus dem Quellordner:

```
python3 -m thebrain vault add <Pfad> [--name NAME]        # Ordner einbinden
python3 -m thebrain vault list                            # eingebundene Ordner
python3 -m thebrain vault exclude <Kennung> --add REGEL   # „/Haus/Archiv/“, „Entwürfe/“ oder „*.tmp.md“ nicht einlesen
python3 -m thebrain vault remove <Kennung>                # austragen, der Ordner bleibt
python3 -m thebrain index <Kennung>                       # einlesen
python3 -m thebrain search <Kennung> <Suchtext>           # suchen
python3 -m thebrain serve --open                          # Oberfläche im Browser
python3 -m thebrain umzug <Ziel>                          # Kopie der App-Daten für die NAS
python3 -m thebrain hilfe <Ziel>                          # die Hilfe als einzelne HTML-Seite
```

Zum Ausprobieren legt `python3 werkzeuge/beispiel.py <Ziel>` ein erfundenes Brain mit rund 230 Seiten an.

## Technik

| Teil | Womit |
|---|---|
| Kern (`thebrain/`) | Python, nur Standardbibliothek |
| Oberfläche (`thebrain/web/`) | JavaScript und WebGL 2 ohne fremde Bibliotheken, ohne Build-Schritt |
| Station, Schiffe, Ereignisse (`thebrain/web/sternenbasis/`) | eigene Entwürfe, mit Blender gebaut. Die Bauprogramme liegen in `werkzeuge/sternenbasis/` |
| Form des Gehirns (`thebrain/web/gehirn/`) | aus freien Aufnahmen gemischt und vereinfacht, die Stadt darauf baut die App selbst. Die Bauprogramme liegen in `werkzeuge/gehirn/` |
| Hülle (`mac/Sources/main.swift`) | eine Swift-Datei |
| NAS (`nas/`) | ein Dockerfile und eine Compose-Datei, derselbe Kern |

Tests: `python3 -m unittest discover -s tests -v`

## Mitmachen

Fehler und Wünsche bitte über die Vorlagen unter **Issues** melden, Fragen und Ideen in den **Discussions**. Wie du mithelfen kannst und welche Grundsätze gelten, steht in [CONTRIBUTING.md](CONTRIBUTING.md).

## Lizenz

Sternbasis ist freie Software unter der [MIT-Lizenz](LICENSE). Die Faltung des Gehirns geht auf frei verfügbare Aufnahmen der Amsterdam Open MRI Collection zurück (CC0). Das App-Paket enthält zusätzlich eine Python-Laufzeit, das Abbild für die NAS außerdem Programme aus Debian, alle mit eigenen, ebenfalls freien Lizenzen. Einzelheiten stehen in [DRITTANBIETER.md](DRITTANBIETER.md).

## Unterstützen

Die App kostet nichts. Wer die Entwicklung unterstützen möchte, kann das über [GitHub Sponsors](https://github.com/sponsors/Blutbart) tun. Danke!
