# Mithelfen

Danke, dass du Sternbasis besser machen willst! *English version below.*

## Wie du helfen kannst

- **Fehler melden:** unter *Issues → New issue → Fehler melden*. Bitte App-Version, macOS-Version, Schritte und den Text der Meldung angeben.
- **Wünsche und Ideen:** konkrete Vorschläge als Issue *Wunsch oder Idee*, lose Ideen und Fragen in den **Discussions**.
- **Zeig dein Brain:** Bildschirmfotos deiner Station oder deiner Regeln in den Discussions helfen anderen beim Einstieg. Mit dem Auge oben rechts blendest du die Namen aus.
- **Code und Doku:** Pull Requests sind willkommen. Bei größeren Änderungen bitte vorher ein Issue oder eine Diskussion eröffnen, damit wir die Richtung abstimmen.

**Keine persönlichen Daten:** Notizinhalte, Namen, Zugangsdaten, Tokens und Server-Adressen gehören nicht in Issues, Bildschirmfotos oder Commits. Sicherheitslücken bitte privat melden (Reiter *Security*).

## Grundsätze der App

Änderungen sollten zu diesen Grundsätzen passen:

1. **Markdown ist die einzige Wahrheit.** Station, Suche und Zeitreise sind daraus abgeleitet und jederzeit neu erzeugbar. Originale in `raw/` ändert niemand, gelöscht wird nur auf Klick und nur in einen Papierkorb.
2. **Füttern, fragen, pflegen.** Was nicht dazu beiträgt, dass ein Brain gut wird und gut bleibt, gehört nicht in die App.
3. **Lokal.** Keine eigene Cloud, kein Konto bei uns. KI läuft nur über Claude Code oder Codex und das Abo des Nutzers.
4. **Der Mensch entscheidet, die KI pflegt.** Vor jedem Lauf und jeder Änderung entsteht eine Sicherung, danach lässt sich alles zurücknehmen. Regeln ändern sich nur mit Vorher/Nachher und einem Klick.
5. **Nur macOS 14 oder neuer mit Apple-Chip.** Auf Wunsch läuft derselbe Kern in Docker auf der eigenen NAS (`nas/`).
6. **Einfache Technik.** Kern nur mit der Python-Standardbibliothek (ab 3.11), Oberfläche ohne Fremdbibliotheken und ohne Build-Schritt, Hülle in einer Swift-Datei. Neue Abhängigkeiten bitte nur nach Absprache.
7. **Externe Dienste nur lesen.** Die App ändert nichts bei anderen Diensten und schickt nichts dorthin. Zugangsdaten für andere Dienste speichert sie nicht, und in Protokollen stehen auch keine.

## Entwickeln

```
git clone https://github.com/Blutbart/Sternbasis.git
cd Sternbasis
python3 -m unittest discover -s tests -v   # Tests
python3 werkzeuge/beispiel.py ~/Beispiel    # erfundenes Brain zum Ausprobieren
python3 -m thebrain vault add ~/Beispiel
python3 -m thebrain serve --open           # Oberfläche im Browser
sh mac/build.sh install                    # App bauen (Command Line Tools nötig)
docker build -f nas/Dockerfile -t the-brain . && python3 nas/pruefen.py the-brain   # Abbild für die NAS bauen und prüfen
```

Für einen Pull Request:

- Tests ergänzen und alle Tests grün halten. Tests dürfen nicht von Uhrzeit oder Datum abhängen.
- Neue Funktionen in der Hilfe (`thebrain/web/hilfe.html`) beschreiben. `tests/test_hilfe.py` vergleicht sie mit dem Programm.
- Commit-Nachrichten kurz und aussagekräftig, gern auf Deutsch.
- Mit deinem Beitrag stimmst du zu, dass er unter der [MIT-Lizenz](LICENSE) steht.

---

# Contributing (English)

Thanks for helping to improve Sternbasis! The app and its documentation are mainly in German, but issues, discussions and pull requests in English are welcome.

- **Bugs:** *Issues → New issue → Bug report*, with app version, macOS version, steps and the on-screen message.
- **Ideas:** concrete proposals as a *Feature request*, loose ideas and questions in **Discussions**.
- **Code:** pull requests are welcome; for larger changes please open an issue or discussion first.
- **No personal data** in issues, screenshots or commits. Report security issues privately (*Security* tab).

Principles: Markdown files are the single source of truth and originals never change; feed, ask, maintain, and nothing else; the app runs locally, AI only through Claude Code or Codex and the user's own subscription; a backup before every run or change, and everything can be undone; macOS 14+ on Apple silicon only, optionally with the same core in Docker on your own NAS; Python standard library only, no build step for the UI; the app stores no credentials for other services and changes nothing in other services.

Run the tests with `python3 -m unittest discover -s tests -v` (Python 3.11+). Tests must not depend on the current date or time. By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
