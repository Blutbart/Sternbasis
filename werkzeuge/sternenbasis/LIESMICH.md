# Bilder und Modelle der Sternenbasis

Diese Programme erzeugen alles, was in `thebrain/web/sternenbasis/` liegt, dazu das App-Symbol. Die App braucht sie nicht, sie lädt nur die fertigen Dateien. Ausgeführt werden sie nur, wenn sich am Aussehen etwas ändern soll.

| Programm | Ergebnis | Dauer |
|---|---|---|
| `huelle.py` | Außenhaut: Platten, Fenster, Lack | unter 1 Minute |
| `planet.py` | Planet bei Nacht mit Städten und Wolken, Saum der Lufthülle | etwa 5 Minuten |
| `wolken.py` | Wolkenmeer für die helle Ansicht | etwa 5 Minuten |
| `himmel.py` | Nebel, Mond, Ringplanet | etwa 1 Minute |
| `station.py` | die Ringstation mit den Plätzen für Seiten und Quellen | unter 1 Minute |
| `bauteile.py` | feine Teile auf der Hülle: Luken, Antennen, Leitungen, Geländer (nach `station.py`) | unter 1 Minute |
| `schiffe.py` | die sieben Schiffe: Fernschiff, Frachter, Fähre, Eilbote, Fachschiff, Beiboot, Drohne, dazu das Lager im Frachtgitter, die Kiste der Drohnen und der Bootshafen | etwa 2 Minuten |
| `lotse.py` | die Stücke des Lotsen, des kleinen Würfels, der durch die Reise führt. `schiffe.py` baut sie mit | wird mitgebaut |
| `wuerfel.py` | die Kacheln des Würfelschiffs | unter 1 Minute |
| `symbol.py` | das App-Symbol: `mac/icon.png` und `thebrain/web/symbol.png` (nach `station.py`) | etwa 3 Minuten |

Aufruf, zum Beispiel aus dem Hauptordner:

    python3 -m venv /tmp/basis
    /tmp/basis/bin/pip install numpy scipy numba pillow bpy
    /tmp/basis/bin/python werkzeuge/sternenbasis/huelle.py thebrain/web/sternenbasis

`modelle.py` ist das gemeinsame Werkzeug von `bauteile.py`, `schiffe.py` und `wuerfel.py` und wird nicht selbst aufgerufen. `schiffe.py` nimmt hinter dem Ordner auch einzelne Namen an, dann baut es nur diese zum Ausprobieren.

`planet.py` und `wolken.py` nehmen als zweite Angabe die Kantenlänge in Bildpunkten. 1200 reicht zum Ausprobieren, ausgeliefert werden 4096. Der Zufall ist fest, zweimal gerechnet kommt dasselbe heraus.

`station.py` liest `thebrain/plaetze.json`: Zu jedem Platz auf dem Gehirn sucht es genau einen auf der Station, möglichst so, dass Nachbarn Nachbarn bleiben. Ändert sich die Zahl der Plätze oder ihre Reihenfolge, muss es neu laufen. Stehen Ringe, Brücken oder Arme danach woanders, gehören dieselben Maße in `thebrain/web/stationsbau.js`, denn dort laufen die Verbindungen hindurch.

Alle Formen sind eigene Entwürfe. Es stecken keine fremden Bilder, Modelle, Zeichen oder Schriften darin.
