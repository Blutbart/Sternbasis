# Bausteine von Dritten

Sternbasis selbst steht unter der MIT-Lizenz (siehe `LICENSE`). Der Quellcode nutzt nur die Python-Standardbibliothek, eigene Oberflächen-Dateien ohne Fremdbibliotheken und die Swift-Hülle mit den Systembibliotheken von macOS. Im Repository liegt kein fremder Code.

Die Stimme des Lotsen (`thebrain/web/stimme/`) ist künstlich. Die Aufnahmen hat das Sprachmodell Qwen3-TTS (Apache License 2.0) erzeugt. Auch die Stimme selbst hat es nach einer Beschreibung entworfen, sie ahmt keinen bestimmten Menschen nach. Das Modell liegt nicht bei und wird von der App nicht gebraucht.

Die Faltung des Gehirns (`thebrain/web/gehirn/`) geht auf echte Aufnahmen zurück:

| Vorlage | Lizenz | Quelle |
|---|---|---|
| AOMIC-PIOP2, Teil der Amsterdam Open MRI Collection, daraus Hirnoberflächen von zwei Personen | CC0 1.0 (gemeinfrei) | OpenNeuro ds002790, Version 2.0.0, doi:[10.18112/openneuro.ds002790.v2.0.0](https://doi.org/10.18112/openneuro.ds002790.v2.0.0) |

Der Aufsatz dazu: L. Snoek, M. M. van der Miesen, T. Beemsterboer, A. van der Leij, A. Eigenhuis, H. S. Scholte: The Amsterdam Open MRI Collection, a set of multimodal MRI datasets for individual difference analyses. Scientific Data 8, 85 (2021), doi:[10.1038/s41597-021-00870-6](https://doi.org/10.1038/s41597-021-00870-6).

Verändert wurde fast alles: Beide Oberflächen sind zu einer gemischt, geglättet, geöffnet, vereinfacht und gespiegelt. Aufnahmen, Nummern oder Angaben zu den Personen liegen nicht bei. Wie die Form entsteht, steht in `werkzeuge/gehirn/LIESMICH.md`.

In das fertige App-Paket kommt zusätzlich eine Python-Laufzeit. Sie behält ihre eigenen Lizenzen:

| Baustein | Lizenz | Hinweis |
|---|---|---|
| CPython 3.13 (aus python-build-standalone) | Python Software Foundation License 2.0 | Lizenztext liegt in der App unter `Contents/Resources/python/lib/python3.13/LICENSE.txt` und nennt auch die Teile, die Python selbst enthält. |
| python-build-standalone (Bauskripte) | BSD-3-Clause / MPL-2.0 | nur der Bauweg, kein Code in der App |
| OpenSSL 3 (in Python eingebaut) | Apache License 2.0 | |
| SQLite (in Python eingebaut) | gemeinfrei | |
| libffi, expat, mpdecimal, zlib, bzip2, xz | MIT, BSD oder ähnlich freizügig | |
| Tcl/Tk 9 (Bibliotheksdateien) | Tcl/Tk-Lizenz (BSD-ähnlich) | von der App nicht genutzt |
| pip mit mitgelieferten Paketen | MIT und weitere freie Lizenzen (u. a. Apache 2.0, MPL-2.0) | von der App nicht genutzt; Lizenztexte unter `site-packages/pip-*.dist-info/licenses/` |

Alle diese Lizenzen erlauben, die Bausteine zusammen mit einer MIT-lizenzierten App weiterzugeben, solange ihre Lizenztexte erhalten bleiben. Das Bauskript `mac/build.sh` löscht diese Texte nicht und legt `LICENSE` sowie diese Datei zusätzlich ins App-Paket.

Ausnahme: Das Python-Modul `_dbm` meldet, dass es mit GNU gdbm gebaut ist (GPL). Die App braucht es nicht, darum entfernt das Bauskript es aus dem App-Paket.

Die Zeile `readline` nutzt die `libedit` von macOS selbst (BSD-Lizenz), es wird keine GNU-readline mitgeliefert.

## Im Abbild für die NAS

Das Abbild (`nas/Dockerfile`) baut auf `python:3.13-slim-trixie` auf und bringt neben Python die Grundausstattung von Debian 13 mit. Dazu kommen diese Programme, unverändert aus den Debian-Paketen und als eigene Programme aufgerufen:

| Baustein | Lizenz | Wofür |
|---|---|---|
| poppler-utils (`pdftotext`, `pdftoppm`) | GPL-2.0 oder GPL-3.0 | Text aus PDFs, Seiten von Scans als Bild |
| Tesseract mit Sprachdaten für Deutsch und Englisch | Apache License 2.0 | Texterkennung |
| Leptonica | BSD-2-Clause | von Tesseract genutzt |

Die Lizenztexte aller Pakete liegen im Abbild unter `/usr/share/doc/<Paket>/copyright`. Den Quellcode zu jeder Version bieten [sources.debian.org](https://sources.debian.org) und [snapshot.debian.org](https://snapshot.debian.org).

Claude Code und Codex sind **nicht** im Abbild, siehe unten.

## Programme der KI-Anbieter

Beide liegen weder im App-Paket noch im Abbild. Sternbasis lädt sie bei Bedarf aus der offiziellen Paketquelle (`registry.npmjs.org`), in einer festen Version mit geprüfter Prüfsumme.

| Programm | Wann | Bedingungen |
|---|---|---|
| Codex (`@openai/codex`) | wenn du ChatGPT wählst, am Mac und auf der NAS | Programm: Apache License 2.0. Für den Dienst gelten die Bedingungen von OpenAI. |
| Claude Code (`@anthropic-ai/claude-code`) | auf der NAS, wenn du Claude wählst. Am Mac richtest du es selbst ein. | Es gelten die Bedingungen von Anthropic. |
