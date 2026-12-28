# Die Form des Gehirns

Diese Programme erzeugen, was in `thebrain/web/gehirn/` liegt: die Hirnrinde mit ihren Straßen und die Plätze für die Häuser. Die App braucht sie nicht, sie lädt nur die fertigen Dateien. Kleinhirn und Hirnstamm (`gehirnform.js`), Häuser (`gehirnstadt.js`), Reklame (`gehirnwerbung.js`, `gehirnplakat.js`) und alles Licht (`gehirnlinien.js`, `gehirnbild.js`) baut die App selbst.

## Woher die Faltung kommt

Windungen und Furchen gehen auf echte Aufnahmen zurück, auf die Hirnoberflächen aus **AOMIC-PIOP2** (OpenNeuro ds002790, Version 2.0.0, Lizenz CC0). Einzelheiten und Aufsatz: [DRITTANBIETER.md](../../DRITTANBIETER.md).

Hinter solchen Daten stehen Menschen. Darum gilt hier:

- Die Form ist eine Mischung aus zwei Personen, geglättet, geöffnet und vereinfacht. So ein Gehirn hat niemand.
- Welche beiden es waren, steht nirgends, auch nicht in den Programmen. Bitte dabei belassen.
- Aufnahmen und Angaben zu den Personen gehören nicht ins Projekt.

## Ablauf

| Programm | Ergebnis | Dauer |
|---|---|---|
| `mischen.py` | mischt die rechte Hirnoberfläche zweier Personen | wenige Sekunden |
| `glaetten.py` | glättet, öffnet die Furchen, misst ihre Tiefe und zieht darin die Straßen | wenige Sekunden |
| `form.py` | setzt 1.684 Plätze auf die Kuppen, verbindet die Straßen und packt alles für die App | etwa 20 Sekunden |

Aufruf aus dem Hauptordner. In `a` und `b` liegen je die Dateien `rh.pial` und `rh.sphere.reg` einer Person:

    python3 -m venv /tmp/gehirn
    /tmp/gehirn/bin/pip install numpy scipy bpy
    /tmp/gehirn/bin/python werkzeuge/gehirn/mischen.py a b misch.npz
    /tmp/gehirn/bin/python werkzeuge/gehirn/glaetten.py misch.npz form.npz
    /tmp/gehirn/bin/python werkzeuge/gehirn/form.py form.npz thebrain/plaetze.json thebrain/web/gehirn

Der Zufall ist fest, zweimal gerechnet kommt dasselbe heraus. `form.py` liest `thebrain/plaetze.json`: Ändert sich die Zahl der Plätze oder ihre Reihenfolge, muss es neu laufen, ebenso wie `station.py` für die Station. Darüber wacht ein Test.
