"""Bauteile für die Außenhaut: Luken, Lüfter, Rohre, Tanks, Antennen, Schüsseln, Andocktore, Laufstege, Erker und mehr.

station.py ruft verteilen() und write() auf. Jedes Teil gibt es fein und grob. Auf der Station steht jedes viele hundert Mal:
Die Grafikkarte bekommt die Form einmal und dazu eine Liste mit Ort, Drehung und Größe.

bauteile.bin.gz   Formen wie in modelle.py beschrieben, danach die Liste, Spalte für Spalte: Ort 3 × int16, Normale 2 × int8, Drehung uint8,
                  Größe uint8, freier Himmel uint8, Platz der Station uint16. Die Liste ist nach Teilen sortiert
bauteile.json     je Teil: Formen fein und grob, Radius, Beginn und Zahl in der Liste
Maße in Einheiten der Station (1 = etwa 230 m, ein Deck = 0,013). y zeigt von der Außenhaut weg, x läuft mit dem Ring.
Stoffe wie in modelle.py, dazu 8 Fenster mit Raum dahinter, 9 Lack in der Farbe des Bereichs, 10 blankes Metall, 11 Warnstreifen.
"""
import gzip
import json
from math import cos, pi, sin
from multiprocessing import get_context

import modelle
import numpy as np
from mathutils import Matrix, Vector
from modelle import part, rings

HULL, WARM, DARK, BLINK, ROOM, PAINT, METAL, STRIPE = 0, 3, 4, 7, 8, 9, 10, 11
SUNK = 0.005  # so tief stecken die Füße in der Hülle, damit an Kanten kein Spalt bleibt
fine = True  # wird gerade die feine oder die grobe Fassung gebaut?


def few(a, b):
    return a if fine else b


def block(x, y, z, w, h, d, kind=HULL, edge=0.0, spin=0.0):
    """Kasten auf Höhe y, oben mit schräger Kante. Ohne Boden, den sieht niemand. Was aufliegt, reicht ein Stück in die Hülle."""
    edge, sunk = edge if fine else 0, -SUNK if y == 0 else 0
    rows = [(1, 1, sunk), (1, 1, h - edge), ((w - 2 * edge) / w, (d - 2 * edge) / d, h)] if edge else [(1, 1, sunk), (1, 1, h)]
    sections = [[(sx * w / 2 * a, y + up, sz * d / 2 * b) for sx, sz in ((1, 1), (1, -1), (-1, -1), (-1, 1))] for a, b, up in rows]
    rings(sections, kind, close=(False, True), angle=25, matrix=Matrix.Translation((x, 0, z)) @ Matrix.Rotation(spin, 4, "Y"))


def lathe(profile, x=0.0, z=0.0, n=24, kind=HULL, y=0.0, close=False, angle=35, low=8):
    """Drehteil um die Hochachse, von außen unten nach innen oben. kind darf eine Liste je Abschnitt sein."""
    n = few(n, low)
    if not fine and len(profile) > 4:
        keep = sorted({0, len(profile) - 1, *np.linspace(0, len(profile) - 1, 4).round().astype(int)})
        kind = [kind[min(i, len(kind) - 1)] for i in keep] if isinstance(kind, list) else kind
        profile = [profile[i] for i in keep]
    if y == 0 and profile[0][1] == 0:
        profile = [(profile[0][0], -SUNK), *profile[1:]]
    rows = [[(x + r * sin(a), y + h, z + r * cos(a)) for a in np.linspace(0, 2 * pi, n, endpoint=False)] for r, h in profile]
    rings(rows, (lambda s, k: kind[min(s, len(kind) - 1)]) if isinstance(kind, list) else kind, close=(False, close), angle=angle)


def pipe(points, r, kind=METAL, n=8):
    """Rohr entlang einer Linie, in den Ecken gerundet"""
    n, p = few(n, 4), [Vector(q) for q in points]
    path = [p[0]]
    for a, b, c in zip(p, p[1:], p[2:]):
        cut = min((b - a).length, (c - b).length, r * 3.2) * 0.5
        start, end = b + (a - b).normalized() * cut, b + (c - b).normalized() * cut
        path += [start, (start + end) / 4 + b / 2, end] if fine else [b]
    path.append(p[-1])
    rows, up = [], None
    for i, q in enumerate(path):
        d = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
        up = (d.orthogonal() if up is None else up - d * up.dot(d)).normalized()
        side = d.cross(up)
        rows.append([tuple(q + (up * cos(2 * pi * k / n) + side * sin(2 * pi * k / n)) * r) for k in range(n)])
    rings(rows, kind, angle=60)


def rod(a, b, r, kind=METAL, n=6, end=None):
    modelle.tube(a, b, r, kind, few(n, 3), end)


def ball(x, y, z, r, kind=HULL, n=9, squash=1.0):
    modelle.ball((x, y, z), r, kind, few(n, 4), squash)


def bolts(places, y, r=0.00045):
    if fine:
        for x, z in places:
            lathe([(r, 0), (r, r), (0.0001, r)], x, z, 6, METAL, y, True)


# --- Teile -------------------------------------------------------------------------------------------------------------------
def luke():
    lathe([(0.0118, 0), (0.0116, 0.0016), (0.0106, 0.0024), (0.0094, 0.0024), (0.0088, 0.0010), (0.0082, 0.0010), (0.0078, 0.0016), (0.0036, 0.0020), (0.0001, 0.0021)], n=28,
          kind=[HULL, HULL, HULL, DARK, DARK, PAINT, PAINT, PAINT], close=True)
    if fine:
        lathe([(0.0024, 0.0020), (0.0024, 0.0030), (0.0018, 0.0033), (0.0001, 0.0033)], n=12, kind=METAL, close=True)
        for i in range(6):
            a = pi * i / 3
            block(0.0052 * sin(a), 0.0018, 0.0052 * cos(a), 0.0010, 0.0008, 0.0040, METAL, 0.0002, a)
        bolts([(0.0100 * sin(a), 0.0100 * cos(a)) for a in np.linspace(0, 2 * pi, 12, endpoint=False)], 0.0024)
        block(0, 0, 0.0140, 0.0050, 0.0016, 0.0012, WARM, 0.0003)


def schott():
    block(0, 0, 0, 0.034, 0.0030, 0.022, HULL, 0.0010)
    block(0, 0.0030, 0, 0.026, 0.0004, 0.015, DARK)
    for s in (-1, 1):
        block(s * 0.0064, 0.0032, 0, 0.0118, 0.0012, 0.0136, STRIPE if s > 0 else PAINT, 0.0005)
        block(s * 0.0146, 0.0030, 0, 0.0022, 0.0026, 0.018, METAL, 0.0004)
        if fine:
            for z in (-0.004, 0, 0.004):
                block(s * 0.0064, 0.0044, z, 0.0090, 0.0005, 0.0010, METAL)
    block(0, 0.0030, -0.0096, 0.020, 0.0024, 0.0016, WARM, 0.0003)


def gitter():
    block(0, 0, -0.0088, 0.030, 0.0034, 0.0024, HULL, 0.0006)
    block(0, 0, 0.0088, 0.030, 0.0034, 0.0024, HULL, 0.0006)
    for s in (-1, 1):
        block(s * 0.0138, 0, 0, 0.0024, 0.0034, 0.0152, HULL, 0.0006)
    block(0, 0, 0, 0.0252, 0.0006, 0.0152, DARK)
    count = few(9, 3)
    for z in np.linspace(-0.0064, 0.0064, count):
        t = 0.0009 if fine else 0.0026
        part([(x, y, z + d) for x in (-0.0126, 0.0126) for y, d in ((0.0006, -t), (0.0028, t * 0.4), (0.0030, t), (0.0008, -t * 0.4))],
             [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6)], METAL)
    bolts([(x, z) for x in (-0.0138, 0.0138) for z in (-0.0088, 0.0088)], 0.0034)


def luefter():
    lathe([(0.0150, 0), (0.0146, 0.0030), (0.0136, 0.0042), (0.0124, 0.0042), (0.0118, 0.0010), (0.0001, 0.0008)], n=32, kind=[HULL, HULL, METAL, DARK, DARK], close=True, low=10)
    lathe([(0.0034, 0.0008), (0.0034, 0.0030), (0.0024, 0.0038), (0.0001, 0.0040)], n=16, kind=METAL, close=True)
    for i in range(few(11, 4)):
        a = 2 * pi * i / few(11, 4)
        c, s = cos(a), sin(a)
        blade = [(0.0030, 0.0014, -0.0010), (0.0030, 0.0030, 0.0008), (0.0114, 0.0024, 0.0030), (0.0114, 0.0012, -0.0004)]
        quad = [(x * c - z * s, y, x * s + z * c) for x, y, z in blade]
        part(quad, [(0, 1, 2, 3), (3, 2, 1, 0)], METAL)
    if fine:
        for i in range(3):
            a = pi * i / 3
            rod((-0.0126 * cos(a), 0.0040, -0.0126 * sin(a)), (0.0126 * cos(a), 0.0040, 0.0126 * sin(a)), 0.0004, DARK)


def rohre():
    for i, z in enumerate((-0.0060, -0.0024, 0.0016, 0.0060)):
        r, long = (0.0013, 0.0011, 0.0016, 0.0010)[i], (0.040, 0.034, 0.038, 0.030)[i]
        pipe([(-long, -SUNK, z), (-long, 0.0034, z), (long, 0.0034, z), (long, -SUNK, z)], r, (METAL, PAINT, METAL, DARK)[i])
    for x in few((-0.026, -0.009, 0.009, 0.026), (-0.02, 0.02)):
        block(x, 0, 0, 0.0030, 0.0058, 0.0170, DARK, 0.0006)
        bolts([(x, -0.0075), (x, 0.0075)], 0.0058)


def rohrknoten():
    pipe([(-0.022, -SUNK, -0.006), (-0.022, 0.0040, -0.006), (0.004, 0.0040, -0.006), (0.004, 0.0040, 0.012), (0.004, -SUNK, 0.012)], 0.0019)
    pipe([(-0.016, -SUNK, 0.008), (-0.016, 0.0032, 0.008), (-0.004, 0.0032, 0.008), (-0.004, 0.0032, -0.012), (0.020, 0.0032, -0.012), (0.020, -SUNK, -0.012)], 0.0013, PAINT)
    pipe([(0.012, -SUNK, -0.004), (0.012, 0.0070, -0.004), (0.012, 0.0070, 0.010), (0.022, 0.0070, 0.010), (0.022, -SUNK, 0.010)], 0.0011, DARK)
    block(-0.009, 0, -0.006, 0.0070, 0.0074, 0.0066, HULL, 0.0010)
    if fine:
        rod((-0.009, 0.0074, -0.006), (-0.009, 0.0104, -0.006), 0.0006, METAL)
        lathe([(0.0030, 0.0098), (0.0033, 0.0102), (0.0030, 0.0106), (0.0026, 0.0102), (0.0030, 0.0098)], -0.009, -0.006, 16, STRIPE)
        for x in (-0.0185, -0.001):
            block(x, 0, -0.006, 0.0018, 0.0062, 0.0052, METAL, 0.0004)


def tanks():
    for z in (-0.0072, 0.0072):
        profile = [(-0.024, 0.0006), (-0.0232, 0.0034), (-0.021, 0.0054), (-0.018, 0.0062), (0.018, 0.0062), (0.021, 0.0054), (0.0232, 0.0034), (0.024, 0.0006)]
        n = few(18, 7)
        rings([[(x, 0.0070 + r * cos(2 * pi * k / n), z + r * sin(2 * pi * k / n)) for k in range(n)] for x, r in (profile if fine else (profile[0], profile[3], profile[4], profile[7]))],
              HULL, angle=40)
        for x in few((-0.0125, 0, 0.0125), ()):
            rings([[(x + d, 0.0070 + r * cos(2 * pi * k / n), z + r * sin(2 * pi * k / n)) for k in range(n)] for d, r in ((-0.0009, 0.0062), (-0.0009, 0.0067), (0.0009, 0.0067), (0.0009, 0.0062))],
                  METAL, close=(False, False), angle=30)
    for x in (-0.0125, 0.0125):
        block(x, 0, 0, 0.0026, 0.0040, 0.0250, DARK, 0.0005)
    pipe([(-0.0255, 0.0070, -0.0072), (-0.0285, 0.0070, -0.0072), (-0.0285, 0.0070, 0.0072), (-0.0255, 0.0070, 0.0072)], 0.0010, METAL)
    pipe([(-0.0285, 0.0070, 0), (-0.0285, -SUNK, 0)], 0.0010, METAL)


def kugeltank():
    ball(0, 0.0104, 0, 0.0094, HULL, 14)
    lathe([(0.0098, 0.0092), (0.0102, 0.0096), (0.0102, 0.0112), (0.0098, 0.0116)], n=28, kind=PAINT)
    lathe([(0.0112, 0), (0.0108, 0.0014), (0.0070, 0.0024), (0.0062, 0.0030)], n=20, kind=DARK)
    for i in range(few(6, 3)):
        a = 2 * pi * i / few(6, 3)
        rod((0.0104 * sin(a), -SUNK, 0.0104 * cos(a)), (0.0100 * sin(a), 0.0104, 0.0100 * cos(a)), 0.0006)
    if fine:
        lathe([(0.0018, 0.0194), (0.0018, 0.0212), (0.0010, 0.0218), (0.0001, 0.0218)], n=10, kind=METAL, close=True)
        pipe([(0.0012, 0.0206, 0), (0.0120, 0.0206, 0), (0.0136, 0.0150, 0), (0.0136, -SUNK, 0)], 0.0006, METAL)


def mast():
    lathe([(0.0062, 0), (0.0056, 0.0026), (0.0034, 0.0038), (0.0020, 0.0052)], n=12, kind=HULL)
    rod((0, 0.004, 0), (0, 0.044, 0), 0.0011, METAL, 8, 0.0008)
    rod((0, 0.042, 0), (0, 0.070, 0), 0.0006, DARK, 6, 0.0002)
    for y, w in few(((0.018, 0.0110), (0.026, 0.0090), (0.033, 0.0070), (0.040, 0.0050)), ((0.022, 0.0100), (0.036, 0.0060))):
        rod((-w, y, 0), (w, y, 0), 0.00045, METAL)
        if fine:
            for x in (-w, w):
                rod((x, y - 0.0016, 0), (x, y + 0.0016, 0), 0.0004, METAL)
    if fine:
        for i in range(3):
            a = 2 * pi * i / 3
            rod((0.0110 * sin(a), -SUNK, 0.0110 * cos(a)), (0, 0.030, 0), 0.0002, DARK, 3)
        lathe([(0.0026, 0.0440), (0.0026, 0.0452), (0.0006, 0.0456)], n=12, kind=METAL)
    ball(0, 0.0705, 0, 0.0009, BLINK, 5)


def antennen():
    block(0, 0, 0, 0.018, 0.0040, 0.010, HULL, 0.0010)
    for x, h in ((-0.0060, 0.030), (-0.0020, 0.042), (0.0022, 0.036), (0.0062, 0.022)):
        rod((x, 0.0040, 0), (x, 0.0040 + h, 0), 0.0006, DARK, 6, 0.00015)
        if fine:
            lathe([(0.0011, 0.0040), (0.0011, 0.0072), (0.0006, 0.0080)], x, 0, 8, METAL)
    if fine:
        block(0, 0.0040, 0.0034, 0.013, 0.0012, 0.0016, METAL, 0.0003)


def schuessel():
    lathe([(0.0070, 0), (0.0066, 0.0030), (0.0040, 0.0044), (0.0036, 0.0080)], n=16, kind=HULL)
    start = len(modelle.parts)
    bowl = [(0.0006, 0), (0.0070, 0.0014), (0.0124, 0.0046), (0.0164, 0.0092), (0.0168, 0.0092), (0.0130, 0.0040), (0.0072, 0.0004), (0.0020, -0.0014), (0.0001, -0.0014)]
    n = few(32, 10)
    rows = [[(r * sin(a), y, r * cos(a)) for a in np.linspace(0, 2 * pi, n, endpoint=False)] for r, y in bowl]
    rings(rows, lambda s, k: HULL if s < 3 else METAL if s == 3 else DARK, close=(True, True), angle=40)
    for i in range(3):
        a = 2 * pi * i / 3
        rod((0.0120 * sin(a), 0.0044, 0.0120 * cos(a)), (0, 0.0150, 0), 0.00035, METAL)
    lathe([(0.0014, 0.0138), (0.0016, 0.0150), (0.0010, 0.0166), (0.0001, 0.0168)], n=10, kind=DARK, close=True)
    turn = Matrix.Translation((0, 0.0130, 0.0030)) @ Matrix.Rotation(0.62, 4, "X")
    for i in range(start, len(modelle.parts)):
        v, f, k, a = modelle.parts[i]
        modelle.parts[i] = ([tuple(turn @ Vector(p)) for p in v], f, k, a)
    for x in (-0.0036, 0.0036):
        block(x, 0.0060, 0.0006, 0.0014, 0.0068, 0.0040, METAL, 0.0004)


def kuppel():
    lathe([(0.0150, 0), (0.0146, 0.0022), (0.0128, 0.0032), (0.0122, 0.0032), (0.0118, 0.0044), (0.0110, 0.0078), (0.0086, 0.0112), (0.0050, 0.0132), (0.0001, 0.0140)], n=30,
          kind=[HULL, HULL, WARM, HULL, HULL, HULL, HULL, HULL], close=True, angle=40, low=10)
    if fine:
        for i in range(10):
            a = 2 * pi * i / 10
            rod((0.0121 * sin(a), 0.0040, 0.0121 * cos(a)), (0.0088 * sin(a), 0.0114, 0.0088 * cos(a)), 0.0004, METAL)
        rod((0, 0.0138, 0), (0, 0.0190, 0), 0.0004, DARK)
        ball(0, 0.0192, 0, 0.0007, BLINK, 5)


def duesen():
    block(0, 0, 0, 0.016, 0.0070, 0.016, HULL, 0.0024)
    for i in range(4):
        a = pi / 2 * i
        d = Vector((sin(a), 0.35, cos(a))).normalized()
        base = Vector((0, 0.0034, 0)) + d * 0.0070
        side = d.orthogonal().normalized()
        up, n = d.cross(side), few(14, 6)
        prof = ((0.0014, 0), (0.0017, 0.0016), (0.0027, 0.0052), (0.0029, 0.0060), (0.0025, 0.0060), (0.0012, 0.0012))
        rings([[tuple(base + d * l + (side * cos(2 * pi * k / n) + up * sin(2 * pi * k / n)) * r) for k in range(n)] for r, l in prof],
              lambda s, k: METAL if s < 4 else DARK, close=(False, True), angle=40)
    if fine:
        lathe([(0.0030, 0.0070), (0.0030, 0.0080), (0.0001, 0.0082)], n=12, kind=PAINT, close=True)
        for x in (-0.0095, 0.0095):
            pipe([(x, -SUNK, 0.0095), (x, 0.0030, 0.0095), (x * 0.7, 0.0030, 0.0070)], 0.0006, METAL)


def kasten():
    block(0, 0, 0, 0.034, 0.0070, 0.020, HULL, 0.0014)
    for x in few((-0.0125, -0.0075, -0.0025, 0.0025), ()):
        block(x, 0.0070, 0, 0.0030, 0.0014, 0.0150, METAL, 0.0004)
    block(0.0105, 0.0070, -0.0030, 0.0090, 0.0040, 0.0090, DARK, 0.0010)
    if fine:
        lathe([(0.0028, 0.0110), (0.0028, 0.0118), (0.0001, 0.0118)], 0.0105, -0.0030, 14, METAL, 0, True)
        block(0.0105, 0.0070, 0.0062, 0.0080, 0.0009, 0.0030, PAINT, 0.0002)
        for x in (-0.0182, 0.0182):
            block(x, 0.0010, 0, 0.0030, 0.0036, 0.0120, METAL, 0.0008)
        pipe([(-0.0100, -SUNK, 0.0118), (-0.0100, 0.0044, 0.0118), (0.0100, 0.0044, 0.0118), (0.0100, -SUNK, 0.0118)], 0.0008, METAL)
        for x in (-0.011, -0.004, 0.003):
            block(x, 0.0026, -0.0102, 0.0040, 0.0018, 0.0008, WARM)


def stufen():
    block(0, 0, 0, 0.030, 0.0040, 0.026, HULL, 0.0010)
    block(-0.0030, 0.0040, 0.0010, 0.020, 0.0040, 0.0180, HULL, 0.0010)
    block(-0.0050, 0.0080, 0.0010, 0.0110, 0.0040, 0.0120, HULL, 0.0010)
    block(0.0110, 0.0040, -0.0070, 0.0050, 0.0026, 0.0070, DARK, 0.0006)
    block(0.0110, 0.0040, 0.0060, 0.0050, 0.0018, 0.0090, PAINT, 0.0004)
    if fine:
        for z in (-0.0040, 0.0010, 0.0060):
            block(-0.0050, 0.0120, z, 0.0070, 0.0008, 0.0022, METAL, 0.0002)
        for x in np.linspace(-0.0095, 0.0035, 5):
            block(x, 0.0050, 0.0102, 0.0016, 0.0018, 0.0006, WARM)
        rod((0.0110, 0.0066, -0.0070), (0.0110, 0.0230, -0.0070), 0.0005, DARK, 6, 0.0002)
        bolts([(x, z) for x in (-0.0135, 0.0135) for z in (-0.0115, 0.0115)], 0.0040)


def kuehler():
    block(0, 0, 0, 0.036, 0.0022, 0.018, DARK, 0.0006)
    for x in np.linspace(-0.0155, 0.0155, few(13, 5)):
        block(x, 0.0022, 0, 0.0008 if fine else 0.0020, 0.0100, 0.0156, METAL)
    for z in (-0.0060, 0.0060):
        rod((-0.0175, 0.0070, z), (0.0175, 0.0070, z), 0.0009, PAINT)
    for x in (-0.0176, 0.0176):
        block(x, 0, 0, 0.0018, 0.0136, 0.0180, HULL, 0.0004)


def steg():
    block(0, 0.0030, 0, 0.060, 0.0006, 0.0090, METAL)
    for z in (-0.0044, 0.0044):
        for x in np.linspace(-0.029, 0.029, few(9, 3)):
            rod((x, -SUNK, z), (x, 0.0094, z), 0.00035, METAL, 5)
        for y in few((0.0066, 0.0094), (0.0094,)):
            rod((-0.030, y, z), (0.030, y, z), 0.00035 if fine else 0.0005, STRIPE if y > 0.009 else METAL, 5)
    if fine:
        for x in np.linspace(-0.028, 0.028, 15):
            block(x, 0.0036, 0, 0.0006, 0.0003, 0.0084, DARK)
        for x in (-0.020, 0, 0.020):
            block(x, 0, 0, 0.0014, 0.0030, 0.0070, DARK)


def andocktor():
    lathe([(0.0300, 0), (0.0296, 0.0040), (0.0270, 0.0062), (0.0246, 0.0062), (0.0238, 0.0110), (0.0214, 0.0120), (0.0198, 0.0120), (0.0186, 0.0070), (0.0170, 0.0040), (0.0060, 0.0052), (0.0001, 0.0054)],
          n=40, kind=[HULL, HULL, HULL, METAL, METAL, DARK, DARK, DARK, HULL, HULL], close=True, low=12)
    for i in range(3):  # Führungsblätter
        a = 2 * pi * i / 3
        rows = [[((r + t) * sin(a + s * w), y, (r + t) * cos(a + s * w)) for s, t in ((-1, 0.0008), (1, 0.0008), (1, -0.0008), (-1, -0.0008))]
                for y, w, r in ((0.0118, 0.36, 0.0206), (0.0160, 0.26, 0.0196), (0.0190, 0.12, 0.0180))]
        rings(rows, METAL, angle=25)
    for i in range(few(12, 6)):
        a = 2 * pi * (i + 0.5) / few(12, 6)
        block(0.0258 * sin(a), 0.0060, 0.0258 * cos(a), 0.0024, 0.0014, 0.0016, WARM if i % 3 else BLINK, 0.0003, a)
    if fine:
        for i in range(6):
            a = 2 * pi * i / 6
            block(0.0120 * sin(a), 0.0044, 0.0120 * cos(a), 0.0014, 0.0014, 0.0090, STRIPE, 0.0003, a)
        lathe([(0.0044, 0.0052), (0.0044, 0.0070), (0.0030, 0.0076), (0.0001, 0.0076)], n=16, kind=METAL, close=True)


def traeger():
    w, h, long = 0.0050, 0.0100, 0.040
    for y, z in ((0.0020, -w), (0.0020, w), (h, 0)):
        rod((-long, y, z), (long, y, z), 0.0008, METAL, 6)
    steps = np.linspace(-long, long, few(11, 5))
    for i, (a, b) in enumerate(zip(steps, steps[1:])):
        for y, z in ((0.0020, -w), (0.0020, w)):
            rod((a, y, z), ((a + b) / 2, h, 0), 0.0005, METAL, 4)
            rod(((a + b) / 2, h, 0), (b, y, z), 0.0005, METAL, 4)
        if fine:
            rod((a, 0.0020, -w if i % 2 else w), (b, 0.0020, w if i % 2 else -w), 0.0004, DARK, 4)
    for x in (-long * 0.9, 0, long * 0.9):
        block(x, 0, 0, 0.0040, 0.0024, 0.0140, HULL, 0.0006)


def erker():
    """Ausguck: vorspringender Raum mit großen Scheiben"""
    front = [(-0.019, 0.0010), (-0.0145, 0.0085), (0.0145, 0.0085), (0.019, 0.0010)]
    def band(y0, y1, kind, grow=0.0):
        pts = [(x * (1 + grow), z0 + (0.0006 if grow else 0)) for x, z0 in front]
        part([(x, d, z) for z in (y0, y1) for x, d in pts], [(i, i + 1, i + 5, i + 4) for i in range(3)], kind, angle=10)
    band(-0.0075, 0.0075, ROOM)
    for z, h in ((-0.0095, 0.0044), (0.0095, 0.0044)):
        rows = [[(x * 1.04, -SUNK, z + d * h / 2) for x, _ in front] + [(x * 1.04, y + 0.0012, z + d * h / 2) for x, y in reversed(front)] for d in (-1, 1)]
        rings(rows, HULL, angle=20)
    for x, y in few([(-0.019, 0.0012), (-0.0145, 0.0088), (-0.0050, 0.0088), (0.0050, 0.0088), (0.0145, 0.0088), (0.019, 0.0012)], [(-0.0145, 0.0088), (0.0145, 0.0088)]):
        rod((x, y, -0.0080), (x, y, 0.0080), 0.0008, METAL, 6)
    if fine:
        block(0, 0.0090, -0.0095, 0.020, 0.0020, 0.0030, DARK, 0.0005)
        block(0, 0.0090, 0.0095, 0.012, 0.0008, 0.0024, PAINT, 0.0002)


def strahler():
    lathe([(0.0040, 0), (0.0036, 0.0018), (0.0014, 0.0026)], n=12, kind=HULL)
    rod((0, 0.002, 0), (0, 0.0150, 0), 0.0008, METAL)
    rod((-0.0070, 0.0150, 0), (0.0070, 0.0150, 0), 0.0006, METAL)
    for x in (-0.0060, 0, 0.0060):
        block(x, 0.0136, 0.0010, 0.0044, 0.0040, 0.0030, DARK, 0.0006)
        part([(x + sx * 0.0018, 0.0156 + sy * 0.0015, 0.0026) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))], [(0, 1, 2, 3)], WARM)


def greifarm():
    lathe([(0.0080, 0), (0.0078, 0.0030), (0.0054, 0.0044), (0.0050, 0.0074), (0.0001, 0.0078)], n=20, kind=[HULL, HULL, METAL, HULL], close=True)
    joints = [Vector((0, 0.0080, 0)), Vector((0.016, 0.026, 0.002)), Vector((0.040, 0.020, 0.004)), Vector((0.050, 0.0100, 0.006))]
    for a, b, r in zip(joints, joints[1:], (0.0026, 0.0021, 0.0015)):
        rod(a, b, r, STRIPE if r > 0.0025 else HULL, 10, r * 0.8)
        ball(*b, r * 1.35, METAL, 8)
        if fine:
            rod(a + Vector((0, 0.0030, 0)), a + (b - a) * 0.7 + Vector((0, 0.0024, 0)), r * 0.4, METAL)
    ball(*joints[0], 0.0036, METAL, 8)
    for s in (-1, 1):
        pipe([joints[3], joints[3] + Vector((0.003, -0.0030, s * 0.0030)), joints[3] + Vector((0.001, -0.0074, s * 0.0014))], 0.0006, METAL, 6)


def platte():
    block(0, 0, 0, 0.044, 0.0022, 0.026, HULL, 0.0008)
    block(0.0070, 0.0022, 0, 0.0260, 0.0008, 0.0200, PAINT, 0.0003)
    block(-0.0145, 0.0022, 0, 0.0100, 0.0012, 0.0200, HULL, 0.0004)
    bolts([(x, z) for x in (-0.0205, 0.0205) for z in (-0.0115, -0.004, 0.004, 0.0115)], 0.0022)
    if fine:
        for z in (-0.0060, 0, 0.0060):
            block(-0.0145, 0.0034, z, 0.0060, 0.0005, 0.0030, DARK)


def panzer():
    block(0, 0, 0, 0.056, 0.0026, 0.034, HULL, 0.0010)
    for x in (-0.0140, 0.0140):
        block(x, 0.0026, 0, 0.0230, 0.0014, 0.0270, HULL, 0.0006)
    if fine:
        block(0, 0.0026, 0, 0.0030, 0.0008, 0.0300, DARK)
        for x in (-0.0140, 0.0140):
            block(x, 0.0040, 0.0080, 0.0150, 0.0006, 0.0040, METAL, 0.0002)
            block(x, 0.0040, -0.0075, 0.0060, 0.0009, 0.0060, DARK, 0.0002)
        bolts([(x, z) for x in (-0.0262, 0.0262) for z in (-0.0150, -0.005, 0.005, 0.0150)], 0.0026)


def kabel():
    for i, (z, bow) in enumerate(((-0.0040, 0.0030), (-0.0016, -0.0022), (0.0012, 0.0026), (0.0040, -0.0030))):
        xs = np.linspace(-0.030, 0.030, few(12, 5))
        pipe([(-0.031, -SUNK, z)] + [(x, 0.0016 + 0.0003 * i, z + bow * sin((x + 0.03) * pi / 0.03)) for x in xs] + [(0.031, -SUNK, z)], 0.0008, (DARK, PAINT, DARK, METAL)[i], 5)
    for x in (-0.030, 0.030):
        block(x, 0, 0, 0.0060, 0.0040, 0.0130, HULL, 0.0010)


def kapseln():
    """Rettungskapseln: vier Deckel in einer Reihe"""
    block(0, 0, 0, 0.056, 0.0020, 0.015, HULL, 0.0008)
    for i in range(4):
        x = -0.0204 + 0.0136 * i
        lathe([(0.0056, 0.0020), (0.0056, 0.0032), (0.0050, 0.0036), (0.0044, 0.0028), (0.0040, 0.0040), (0.0024, 0.0052), (0.0001, 0.0056)], x, 0, 20, [METAL, METAL, DARK, PAINT, PAINT, PAINT], 0, True)
        if fine:
            block(x, 0.0020, 0.0062, 0.0036, 0.0008, 0.0010, WARM)


def kisten():
    R = np.random.default_rng(12)
    block(0, 0, 0, 0.040, 0.0010, 0.024, METAL)
    for i, (x, z) in enumerate([(x, z) for x in (-0.0135, 0, 0.0135) for z in (-0.0056, 0.0056)]):
        for j in range(int(R.integers(1, 3))):
            y = 0.0010 + j * 0.0062
            block(x, y, z, 0.0122, 0.0060, 0.0098, (HULL, PAINT, STRIPE, HULL, DARK, PAINT)[(i + j) % 6], 0.0005)
            if fine:
                for d in (-0.0036, 0, 0.0036):
                    block(x + d, y + 0.0006, z, 0.0010, 0.0048, 0.0102, METAL)


PARTS = {  # Teil: halbe Länge, halbe Breite, Höhe, wie dicht das Umfeld liegen darf
    "andocktor": (andocktor, 0.031, 0.031, 0.020), "schuessel": (schuessel, 0.018, 0.018, 0.030), "greifarm": (greifarm, 0.054, 0.010, 0.030), "traeger": (traeger, 0.041, 0.008, 0.011),
    "tanks": (tanks, 0.030, 0.015, 0.014), "erker": (erker, 0.021, 0.013, 0.011), "panzer": (panzer, 0.029, 0.018, 0.0045), "kisten": (kisten, 0.021, 0.013, 0.014),
    "steg": (steg, 0.031, 0.006, 0.010), "rohre": (rohre, 0.042, 0.009, 0.007), "kapseln": (kapseln, 0.029, 0.009, 0.006), "platte": (platte, 0.023, 0.014, 0.004),
    "kabel": (kabel, 0.034, 0.008, 0.004), "kuehler": (kuehler, 0.019, 0.010, 0.014), "stufen": (stufen, 0.016, 0.014, 0.013), "kasten": (kasten, 0.020, 0.013, 0.012),
    "rohrknoten": (rohrknoten, 0.024, 0.014, 0.011), "schott": (schott, 0.018, 0.012, 0.006), "kuppel": (kuppel, 0.016, 0.016, 0.020), "luefter": (luefter, 0.016, 0.016, 0.005),
    "gitter": (gitter, 0.016, 0.011, 0.004), "kugeltank": (kugeltank, 0.013, 0.013, 0.022), "luke": (luke, 0.013, 0.015, 0.004), "duesen": (duesen, 0.014, 0.014, 0.010),
    "strahler": (strahler, 0.009, 0.005, 0.018), "antennen": (antennen, 0.010, 0.006, 0.046), "mast": (mast, 0.012, 0.012, 0.071),
}
FLAT = {"panzer", "platte", "gitter", "luke", "luefter", "schott", "kapseln"}  # liegen auf und brauchen eine ebene Stelle


def outward(verts, faces, kinds, angle):
    """Alle Flächen eines Teils nach außen drehen"""
    v = np.array(verts) - np.mean(verts, axis=0)
    volume = sum(v[q[0]] @ np.cross(v[q[i]], v[q[i + 1]]) for q in faces for i in range(1, len(q) - 1))
    return verts, [q[::-1] for q in faces] if volume < 0 else faces, kinds, angle


def models():
    global fine
    out = []
    for name, (build, *_size) in PARTS.items():
        for fine in (True, False):
            modelle.parts.clear()
            build()
            modelle.parts[:] = [outward(*p) for p in modelle.parts if p[1]]
            out.append(modelle.finish(name + ("" if fine else "-grob"), 0.075, 0.02, ground=True))
    fine = True
    return out


# --- Verteilen -----------------------------------------------------------------------------------------------------------------
# Je Abschnitt der Station: Teil → wie viele es höchstens werden. Große zuerst, dann füllen die kleinen die Lücken
PLAN = {
    "docking_ring": dict(andocktor=24, schuessel=8, greifarm=10, traeger=40, tanks=36, erker=60, panzer=150, kisten=26, steg=44, rohre=90, kapseln=70, platte=260, kabel=50, kuehler=40, stufen=70, kasten=90,
                         rohrknoten=60, schott=60, luefter=60, gitter=170, kugeltank=14, luke=170, duesen=24, strahler=60, antennen=18, mast=10),
    "living_ring": dict(schuessel=6, traeger=16, tanks=20, erker=150, panzer=120, kisten=10, steg=60, rohre=60, kapseln=70, platte=240, kabel=40, kuehler=36, stufen=60, kasten=70, rohrknoten=40, schott=40,
                        kuppel=14, luefter=50, gitter=170, luke=150, strahler=60, antennen=16, mast=10),
    "core": dict(schuessel=8, tanks=16, erker=90, panzer=90, steg=24, rohre=40, kapseln=40, platte=160, kabel=24, kuehler=20, stufen=36, kasten=40, rohrknoten=24, schott=30, kuppel=5, luefter=30, gitter=110,
                 luke=110, strahler=30, antennen=12, mast=4),
    "bridges": dict(traeger=12, tanks=12, erker=36, panzer=70, steg=36, rohre=50, platte=110, kabel=24, kuehler=10, stufen=20, kasten=30, rohrknoten=20, schott=16, luefter=24, gitter=90, luke=70, strahler=30,
                    antennen=6),
    "arms": dict(greifarm=6, schuessel=4, traeger=18, tanks=12, erker=50, panzer=70, kisten=8, steg=18, rohre=50, kapseln=30, platte=110, kabel=24, kuehler=24, stufen=24, kasten=36, rohrknoten=24, schott=30,
                 luefter=24, gitter=100, luke=80, duesen=18, strahler=24, antennen=8, mast=6),
}
ROWS = {"erker": 5, "luke": 4, "gitter": 4, "platte": 3, "panzer": 3, "tanks": 2, "kasten": 3, "luefter": 3, "kuehler": 3, "schott": 2, "kapseln": 2, "rohre": 2, "steg": 3, "strahler": 3}  # stehen gern in einer Reihe


def fill(section, solids, tree, near):
    """Einen Abschnitt der Station bestücken"""
    R, taken, out, plan = np.random.default_rng(2063 + list(PLAN).index(section)), {}, [], PLAN[section]
    grid = lambda p: tuple(int(c // 0.06) for c in p)
    around = [(i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)]
    dome = []
    for i in range(24):
        y, a = 1 - (i + 0.5) / 24, i * 2.39996
        dome.append(Vector((cos(a) * (1 - y * y) ** 0.5, sin(a) * (1 - y * y) ** 0.5, y)))
    whole = sum(d.z for d in dome)
    quads, weights = [], []
    for v, f, kinds, *_ in solids:
        for q, k in zip(f, kinds):
            if k == 0 and len(q) in (3, 4):
                c = v[list(q)]
                n = np.cross(c[2] - c[0], c[-1] - c[1])
                size = np.linalg.norm(n)
                if size > 2e-5:
                    quads.append((c, n / size))
                    weights.append(size)
    weights = np.array(weights) / np.sum(weights)
    def place(name, p, n, x, size):
        """Prüft eine Stelle und stellt das Teil auf, wenn es dort passt"""
        _, long, wide, high = PARTS[name]
        uneven, slant = (0.0024, 0.95) if name in FLAT else (0.0042, 0.84)
        a, b, z = long * size, wide * size, np.cross(x, n)
        for q, qx, qz, qa, qb in (r for d in around for r in taken.get(tuple(g + e for g, e in zip(grid(p), d)), ())):
            d = q - p
            # zwei Rechtecke in einer Ebene überlappen, wenn keine der vier Richtungen sie trennt
            if abs(d @ n) < 0.03 and all(abs(d @ u) < a * abs(x @ u) + b * abs(z @ u) + qa * abs(qx @ u) + qb * abs(qz @ u) + 0.0010 for u in (x, z, qx, qz)):
                return False
        spot, face = Vector(p), Vector(n)
        for i, j in ((0, 0), (-1, -1), (1, -1), (-1, 1), (1, 1), (0, 1), (0, -1), (1, 0), (-1, 0)):
            _, normal, _, far = tree.ray_cast(spot + Vector(x * a * i + z * b * j) + face * 0.012, -face, 0.02)
            if normal is None or abs(far - 0.012) > uneven or normal.dot(face) < slant:
                return False
        if tree.ray_cast(spot + face * 0.003, face, max(0.03, high * 1.4))[0] is not None:
            return False
        taken.setdefault(grid(p), []).append((p, x, z, a, b))
        turn = face.to_track_quat("Z", "Y").to_matrix()
        free = sum(d.z for d in dome if tree.ray_cast(spot + face * 0.004, turn @ d, 0.34)[0] is None) / whole
        out.append((name, p, n, x, size, free, near(p)))
        return True

    flat = lambda way, n: (lambda w: w / (np.linalg.norm(w) or 1))(way - n * (way @ n))
    for name in PARTS:
        wish, start, long = plan.get(name, 0), len(out), PARTS[name][1]
        for pick in R.choice(len(quads), wish * 14, p=weights):
            if len(out) - start >= wish:
                break
            c, n = quads[pick]
            s, t = R.random(2)
            p = (c[0] * (1 - s) + c[1] * s) * (1 - t) + (c[-1] * (1 - s) + c[-2 if len(c) == 4 else 1] * s) * t
            size = float(R.uniform(0.72, 1.12)) if name not in ("andocktor", "steg", "erker") else float(R.uniform(0.9, 1))
            # x läuft mit dem Ring, am Arm und auf den Brücken mit deren Richtung
            away = np.array([p[0], 0, p[2]]) / (np.hypot(p[0], p[2]) or 1)
            way = away if section == "bridges" else np.array([away[2], 0, -away[0]])
            if section == "arms":
                way = np.array([0, 1.0, 0]) + away * -np.sign(p[1]) * np.clip((abs(p[1]) - 0.30) * 2.4, -1.5, 6)
            if np.linalg.norm(way - n * (way @ n)) < 0.2:
                continue
            x = flat(way, n)
            if name not in ("steg", "erker", "rohre", "traeger") and R.random() < 0.2:
                x = np.cross(n, x)
            if not place(name, p, n, x, size):
                continue
            for side in (1, -1):  # gleiche Teile daneben, der Rundung nach
                q, m, y = p, n, x
                for _ in range(int(R.integers(0, ROWS.get(name, 1)))):
                    spot, normal, face, _ = tree.ray_cast(Vector(q + y * side * (2 * long * size + 0.0040) + m * 0.012), Vector(-m), 0.03)
                    if spot is None or len(out) - start >= wish:
                        break
                    q, m = np.array(spot), np.array(normal)
                    y = flat(y, m)
                    if not place(name, q, m, y, size):
                        break
    return out


def verteilen(solids, sections, tree, near):
    """solids: Teile der Station (siehe station.py), sections: Abschnitt je Teil, tree: alle Flächen, near: nächster Platz zu einem
    Ort. Liefert die Liste der Bauteile. Steht eines auf dem Platz einer Seite, blendet die App es aus."""
    work = lambda section, pipe: pipe.send(fill(section, [s for s, own in zip(solids, sections) if own == section], tree, near))
    fork, jobs = get_context("fork"), []
    for section in PLAN:
        here, there = fork.Pipe()
        fork.Process(target=work, args=(section, there), daemon=True).start()
        jobs.append(here)
    out = [part for job in jobs for part in job.recv()]
    print(len(out), "Bauteile:", {name: sum(o[0] == name for o in out) for name in PARTS})
    return out


def frame(n):
    """Zwei Richtungen quer zur Normalen, genauso gerechnet wie in bauteile.js"""
    ref = np.where(np.abs(n[:, 1:2]) < 0.9, [[0, 1, 0]], [[1, 0, 0]])
    x = np.cross(ref, n)
    x /= np.linalg.norm(x, axis=1)[:, None]
    return x, np.cross(x, n)


def write(target, shapes, placed, scale, column):
    names = list(PARTS)
    placed = sorted(placed, key=lambda o: names.index(o[0]))
    head, points, indices = modelle.packed(shapes)
    n8 = modelle.oct8(np.array([o[2] for o in placed]))
    e = n8 / 127
    v = np.concatenate([e, 1 - np.abs(e).sum(1, keepdims=True)], 1)
    under = v[:, 2] < 0
    v[under, :2] = (1 - np.abs(v[under][:, [1, 0]])) * np.where(v[under][:, :2] >= 0, 1, -1)
    n = v / np.linalg.norm(v, axis=1)[:, None]
    x, z = frame(n)
    own = np.array([o[3] for o in placed])
    turn = np.arctan2((own * z).sum(1), (own * x).sum(1)) % (2 * pi)
    p = np.round(np.array([o[1] for o in placed]) / scale * 32767)
    rows = b"".join([*(column(p[:, c], "<i2") for c in range(3)), column(n8[:, 0], "u1"), column(n8[:, 1], "u1"), column(np.round(turn / (2 * pi) * 256) % 256, "u1"),
                     column(np.round([o[4] * 128 for o in placed]), "u1"), column(np.round([o[5] * 255 for o in placed]), "u1"), column([o[6] for o in placed], "<u2")])
    (target / "bauteile.bin.gz").write_bytes(gzip.compress(points + indices + rows, 9, mtime=0))
    table, at = {}, 0
    for name in names:
        count = sum(o[0] == name for o in placed)
        reach = float(np.linalg.norm(np.concatenate([s["p"] for s in shapes if s["name"] == name]), axis=1).max())
        table[name] = dict(reach=round(reach, 4), size=PARTS[name][1:], first=at, count=count)
        at += count
    (target / "bauteile.json").write_text(json.dumps(dict(**head, liste=len(placed), teile=table)), encoding="utf-8")


if __name__ == "__main__":  # nur die Formen bauen und zählen
    models()
