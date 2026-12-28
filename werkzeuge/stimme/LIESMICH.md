# Die Stimme des Lotsen

Der Lotse spricht mit fertigen Aufnahmen aus `thebrain/web/stimme/`. Die App braucht diese Programme nicht. Sie laufen nur, wenn sich ein Satz ändert. Fehlt eine Aufnahme, wird der Test `test_every_sentence_has_its_recording` rot, und die App bleibt an dieser Stelle stumm.

Bei Sätzen, in denen „ChatGPT“ vorkommt, bleibt der Test auch ohne Aufnahme grün. Sie stehen in `saetze.json` ganz am Ende. Seit dem 28.12.2026 sind alle elf gesprochen. Ändert sich einer, muss er ebenso neu gesprochen werden, der Test erinnert nur nicht daran.

| Schritt | Programm | Was geschieht |
|---|---|---|
| 1 | `node werkzeuge/stimme/saetze.mjs > saetze.json` | sammelt alle Sätze, auch jede Fassung mit eigenen Zahlen. Die Kennung hängt nur am Wortlaut |
| 2 | Sprachmodell, siehe unten | spricht je Satz `<Kennung>.wav` |
| 3 | `python3 werkzeuge/stimme/fertigen.py ORDNER` | schneidet Stille ab, gleicht die Lautstärke an, gibt einen Hauch Raum dazu, schreibt MP3 und `stimme.json`. Es genügen Aufnahmen der neuen Sätze, die übrigen bleiben |

Schritt 2 lief auf einem Mac mit Apple-Chip mit [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) (Apache License 2.0): Das Modell `VoiceDesign` hat die Stimme nach einer Beschreibung entworfen. Das Modell `Base` spricht mit dieser einen Aufnahme als Vorlage alle Sätze, damit sie überall gleich klingt. Für neue Sätze genügt als Vorlage eine der vorhandenen Aufnahmen, am besten `e34a052eb8.mp3`.

Was sich dabei bewährt hat:

- Nur den Stimmabdruck der Vorlage verwenden, nicht auch ihren Wortlaut. Sonst spricht das Modell zu schnell und ohne Pausen.
- Je Satz mehrere Fassungen sprechen lassen und die behalten, deren Tonhöhe der Vorlage am nächsten liegt.
- Die Anfänge prüfen: Manche Fassung beginnt mit einem überzähligen Laut.
- „ChatGPT“ unverändert schreiben. Das Modell spricht es englisch aus („Dschi-Pi-Ti“), so soll es auch klingen.
- Mit einer Spracherkennung gegenlesen und zum Schluss selbst anhören. Ein abgeschnittenes erstes Wort oder ein fehlendes Schluss-t merkt sie nicht, das zeigt das Klangbild.

Sätze mit Namen oder Zahlen, für die es keine Aufnahme geben kann, bekommen in ihrer Zeile einen vierten Eintrag: den Wortlaut, den die Stimme stattdessen spricht.
