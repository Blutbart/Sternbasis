# Bilder und Modelle der Sternenbasis

Diese Programme erzeugen alles, was in `thebrain/web/sternenbasis/` liegt. Die App braucht sie nicht, sie lädt nur die fertigen Dateien. Ausgeführt werden sie nur, wenn sich am Aussehen etwas ändern soll.

| Programm | Ergebnis | Dauer |
|---|---|---|
| `huelle.py` | Außenhaut: Platten, Fenster, Lack | unter 1 Minute |
| `planet.py` | Planet bei Nacht mit Städten und Wolken, Saum der Lufthülle | etwa 5 Minuten |
| `wolken.py` | Wolkenmeer für die helle Ansicht | etwa 5 Minuten |
| `himmel.py` | Nebel, Mond, Ringplanet | etwa 1 Minute |
| `modelle.py` | Dockring und Schiffe | unter 1 Minute |

Aufruf, zum Beispiel aus dem Hauptordner:

    python3 -m venv /tmp/basis
    /tmp/basis/bin/pip install numpy scipy numba pillow bpy
    /tmp/basis/bin/python werkzeuge/sternenbasis/huelle.py thebrain/web/sternenbasis

`planet.py` und `wolken.py` nehmen als zweite Angabe die Kantenlänge in Bildpunkten. 1200 reicht zum Ausprobieren, ausgeliefert werden 4096. Der Zufall ist fest, zweimal gerechnet kommt dasselbe heraus.

Alle Formen sind eigene Entwürfe. Es stecken keine fremden Bilder, Modelle, Zeichen oder Schriften darin.
