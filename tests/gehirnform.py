"""Eine ausgedachte Form für das Gehirn: ein glattes halbes Ei mit Rillen, im Format der Dateien in thebrain/web/gehirn/.

Sie ist glatt und einfach. Geht hier etwas schief, liegt es an der Rechnung und nicht an den Windungen. Die Plätze folgen denen des Kerns (plaetze.json),
Nachbarn bleiben also Nachbarn.
"""
import gzip
import json
import math
from array import array
from functools import lru_cache
from pathlib import Path

SEATS = Path(__file__).resolve().parent.parent / "thebrain" / "plaetze.json"
AXES = (0.6, 0.86, 0.62)          # Halbmesser: zur Seite, nach vorn, nach oben
HIGH = 0.12                       # so weit liegt die Mitte über der des Kleinhirns
TYPES = {"int16": "h", "int8": "b", "uint8": "B", "uint16": "H"}


def unit(v):
    long = math.sqrt(sum(x * x for x in v)) or 1
    return tuple(x / long for x in v)


def on_egg(v):
    """Eine Richtung → Ort auf dem Ei und Richtung nach außen"""
    d = unit([x / a for x, a in zip(v, AXES)])
    return (d[0] * AXES[0], d[1] * AXES[1], d[2] * AXES[2] + HIGH), unit([x / a for x, a in zip(d, AXES)])


def egg(around, along):
    """Ein Punkt der Fläche: around von unten (0) über die Seite nach oben (1), along von hinten (0) nach vorn (1)"""
    a, b = (around - 0.5) * math.pi, (along - 0.5) * math.pi
    return on_egg((AXES[0] * math.cos(a) * math.cos(b), AXES[1] * math.sin(b), AXES[2] * math.sin(a) * math.cos(b)))


@lru_cache(1)
def build():
    """Liefert den Kopf (form.json) und alle Zahlen hintereinander."""
    old = json.loads(SEATS.read_text(encoding="utf-8"))["plaetze"]
    seats = [on_egg((row[0] - 0.12, row[2], row[1])) for row in old]
    head = {"version": 1, "einheit": 95.0, "plaetze": len(seats), "weit": 620, "teile": {}, "linien": {}}
    data = bytearray()

    def put(name, kind, numbers):
        data.extend(b"\0" * (-len(data) % 4))
        head["teile"][name] = [len(data), len(numbers), kind]
        data.extend(array(TYPES[kind], numbers).tobytes())

    def place(p, more=0):
        return [*(round(x * 32767) for x in p), more]

    def nearest(p):
        return min(range(len(seats)), key=lambda i: math.dist(p, seats[i][0]))

    def pointing(v, more=0):
        return [*(round(x * 127) for x in v), more]

    flat = lambda rows: [x for row in rows for x in row]
    # Lichtlinien: sieben von hinten nach vorn, eine quer darüber
    lines = [[egg(k / 6, i / 39) for i in range(1, 39)] for k in range(7)] + [[egg(i / 39, 0.5) for i in range(40)]]
    points = flat(lines)
    put("haupt", "int16", flat(place(p, nearest(p)) for p, _ in points))
    put("haupt_n", "int8", flat(pointing(n) for _, n in points))
    head["linien"]["haupt"] = [len(line) for line in lines]
    cross = [(k * 38 + 18, 7 * 38 + round(k / 6 * 39)) for k in range(7)]   # wo die quer liegende Linie die anderen trifft
    put("bruecken", "uint16", flat(cross))
    head["ueber"] = [i for i, (p, _) in enumerate(points) if p[0] < 0.05][::6]
    side = [[egg((k + 0.5) / 6, i / 19) for i in range(1, 19)] for k in range(6)]
    put("neben", "int16", flat(place(p, nearest(p)) for p, _ in flat(side)))
    head["linien"]["neben"] = [len(line) for line in side]
    for name, rows, columns in (("fein", 24, 18), ("grob", 16, 12)):
        net = [egg(k / columns, i / rows) for i in range(rows + 1) for k in range(columns + 1)]
        put(f"{name}_p", "int16", flat(place(p, nearest(p)) for p, _ in net))
        put(f"{name}_n", "int8", flat(pointing(n) for _, n in net))
        put(f"{name}_m", "uint8", [40, 200, 60, 0] * len(net))
        put(f"{name}_q", "int8", [0, 127, 0, 20] * len(net))
        wide = columns + 1
        put(f"{name}_i", "uint16", flat((a, a + 1, a + wide + 1, a, a + wide + 1, a + wide) for i in range(rows) for a in range(i * wide, i * wide + columns)))
    put("platz", "int16", flat(place(p) for p, _ in seats))
    put("platz_t", "int8", flat(pointing(n) for _, n in seats))
    put("platz_x", "int8", flat(pointing(unit((n[1], -n[0], 0))) for _, n in seats))
    skin = [egg((k + 0.5) / 14, (i + 0.5) / 20) for i in range(20) for k in range(14)]
    put("huelle", "int16", flat(place(p) for p, _ in skin))
    put("huelle_n", "int8", flat(pointing(n) for _, n in skin))
    return head, bytes(data)


def write(folder: Path, packed: bool = True):
    """Legt die beiden Dateien in folder. packed: so gepackt, wie der Kern sie ausliefert, sonst roh für node."""
    head, data = build()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "form.json").write_text(json.dumps(head), encoding="utf-8")
    (folder / "form.bin.gz").write_bytes(gzip.compress(data, 1, mtime=0) if packed else data)
