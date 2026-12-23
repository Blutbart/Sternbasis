"""Baut die Schiffe der Sternenbasis und das Lager in ihrem Frachtgitter. Eigene Entwürfe, keine Vorlage aus Film oder Serie.

    python schiffe.py ZIELORDNER      (braucht bpy, das ist Blender als Python-Paket)

schiffe.bin.gz   Formen wie in modelle.py beschrieben
schiffe.json     je Schiff (fein und grob): Beginn und Zahl der Punkte und Dreiecke, Maßstab, Triebwerke (Ort und Radius in m)
Gebaut wird in Metern: z zeigt nach vorn, y nach oben. Auf der Station ist eine Einheit 230 m.
Auf dem Rumpf sitzen dieselben Luken, Lüfter und Antennen wie auf der Station (bauteile.py), nur kleiner.
Stoffe wie in modelle.py und bauteile.py, dazu 12 zweiter Lack, 13 Triebwerk von innen und 14 dunkles Glas.
"""
import sys
from math import cos, pi, sin
from pathlib import Path

import modelle  # zuerst: lädt Blender
import bauteile
import lotse
import numpy as np
from bauteile import DARK, HULL, METAL, PAINT, ROOM, STRIPE, WARM
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from modelle import both, box, part, rings, tube

BLUE, LENS, BLINK, SECOND, FIRE, GLASS = 1, 5, 7, 12, 13, 14
UNIT = 230  # Meter je Einheit der Station


def few(a, b):
    return a if bauteile.fine else b


# --- Formen ---------------------------------------------------------------------------------------------------------------------
def smooth(rows, step):
    """Zwischenwerte einer Tabelle (erste Spalte: Lage), ohne überzuschwingen. Vorgegebene Stellen bleiben erhalten."""
    rows = np.array(rows, float)
    x, y = rows[:, 0], rows[:, 1:]
    h = np.diff(x)[:, None]
    d = np.diff(y, axis=0) / h
    m = np.zeros_like(y)
    m[0], m[-1] = d[0], d[-1]
    same = d[:-1] * d[1:] > 0
    m[1:-1][same] = (2 * d[:-1] * d[1:] / np.where(same, d[:-1] + d[1:], 1))[same]
    out = []
    for i in range(len(h)):
        n = max(1, int(round(abs(h[i, 0]) / step)))
        for t in np.arange(n) / n:
            a, b, c, e = 2 * t**3 - 3 * t * t + 1, t**3 - 2 * t * t + t, 3 * t * t - 2 * t**3, t**3 - t * t
            out.append([x[i] + h[i, 0] * t, *(a * y[i] + b * h[i] * m[i] + c * y[i + 1] + e * h[i] * m[i + 1])])
    return out + [rows[-1].tolist()]


def girth(z, wide, top, low, power=2.6, y=0.0, x=0.0, n=48):
    """Querschnitt eines Rumpfs: halbe Breite, Höhe und Tiefe ab der breitesten Stelle"""
    out = []
    for k in range(n):
        a = -2 * pi * (k + 0.5) / n
        c, s = cos(a), sin(a)
        out.append((x + wide * np.sign(c) * abs(c) ** (2 / power), y + (top if s > 0 else low) * np.sign(s) * abs(s) ** (2 / power), z))
    return out


def nose(tip, base, wide, top, low, power=2.0, y=0.0, drop=0.0):
    """Runder Bug: Querschnitte von der Spitze bis zur vollen Breite. drop: so viel tiefer liegt die Spitze"""
    out = []
    for t in (0.02, 0.10, 0.22, 0.38, 0.56, 0.74, 0.90, 1.0):
        r = sin(pi / 2 * t)
        out.append((base + (tip - base) * cos(pi / 2 * t), wide * r, top * r, low * r, 2 + (power - 2) * t, y - drop * (1 - t) ** 2))
    return out


def body(rows, kind=HULL, n=48, step=2.0, x=0.0, close=(True, True), angle=26, stern=False):
    """Rumpf aus Querschnitten (z, halbe Breite, Höhe, Tiefe, Kantigkeit, Lage y). kind darf von z und Winkel abhängen."""
    if stern:  # das Heck ist eine dunkle Platte, ein Stück in den Rand gesetzt
        z, w, t, l, p, y = rows[-1]
        m, deep = few(n, max(12, n // 3)), w * 0.08
        rings([girth(z, w * q, t * q, l * q, p, y, x, m) for z, q in ((z, 1), (z, 0.93), (z + deep, 0.92), (z + deep, 0.3))], lambda s, k: HULL if s < 2 else DARK, close=(False, True), angle=20)
        close = (close[0], False)
    n = few(n, max(12, n // 3))
    rows = smooth(rows, step if bauteile.fine else step * 4)
    of = (lambda s, k: kind((rows[s][0] + rows[s + 1][0]) / 2, -2 * pi * (k + 1) / n)) if callable(kind) else kind
    rings([girth(z, w, t, l, p, y, x, n) for z, w, t, l, p, y in rows], of, close=close, angle=angle)


def tier(y0, y1, z0, z1, wide, lean=0.5, power=3.4, kind=HULL, x=0.0, slope=0.0, edge=0.25):
    """Aufbau: ein Stockwerk mit rundem Grundriss. lean: wie weit die Wand nach innen kippt, slope: der Bug kippt stärker"""
    n, rows = few(56, 20), []
    for y, inset in ((y0, 0), (y1 - edge, lean), (y1, lean + edge)):
        row = []
        for k in range(n):
            a = 2 * pi * k / n
            s, c = sin(a), cos(a)
            front = slope * max(0, c) * (inset / max(lean, 0.01))
            row.append((x + (wide - inset) * np.sign(s) * abs(s) ** (2 / power), y, (z0 + z1) / 2 + ((z1 - z0) / 2 - inset) * np.sign(c) * abs(c) ** (2 / power) - front))
        rows.append(row)
    rings(rows, kind, close=(False, True), angle=26)


def wing(spots, kind=HULL, n=12, edge=None):
    """Tragfläche oder Kühlblatt entlang von Stellen (x, y, z vorn, z hinten, Dicke)"""
    n, rows = few(n, 6), []
    p = [Vector((x, y, 0)) for x, y, *_ in spots]
    for i, (x, y, front, back, thick) in enumerate(spots):
        way = (p[min(i + 1, len(p) - 1)] - p[max(i - 1, 0)]).normalized()
        up = Vector((-way.y, way.x, 0))
        row = []
        for k in range(n):
            a = 2 * pi * k / n
            along, high = cos(a), sin(a)
            high = np.sign(high) * abs(high) ** 0.8 * (1 - 0.35 * along)
            q = Vector((x, y, (front + back) / 2 + (front - back) / 2 * along)) + up * high * thick / 2
            row.append(tuple(q))
        rows.append(row)
    mid = n // 2
    rings(rows, (lambda s, k: edge if k in (mid, mid - 1) else kind) if edge is not None else kind, angle=50)


def turned(build, matrix):
    """Was build baut, gedreht und verschoben"""
    start = len(modelle.parts)
    build()
    for i in range(start, len(modelle.parts)):
        v, f, k, a = modelle.parts[i]
        modelle.parts[i] = ([tuple(matrix @ Vector(p)) for p in v], f, k, a)


def around(build, count, first=0.0):
    """Dasselbe Teil mehrmals um die Längsachse"""
    for i in range(count):
        turned(build, Matrix.Rotation(first + 2 * pi * i / count, 4, "Z"))


def bell(x, y, z, r, long, ribs=16):
    """Triebwerk: Glocke nach hinten, innen glüht es"""
    n = few(40, 14)
    ring = lambda q, d: [(x + q * cos(2 * pi * k / n), y + q * sin(2 * pi * k / n), z - d) for k in range(n)]
    shape = [(0.50, -0.05), (0.56, 0.0), (0.56, 0.16), (0.66, 0.20), (0.66, 0.27), (0.72, 0.32), (0.86, 0.62), (0.97, 0.94), (1.0, 1.0), (0.955, 1.0), (0.90, 0.92), (0.78, 0.60), (0.60, 0.34), (0.42, 0.24)]
    rings([ring(r * q, long * d) for q, d in shape], lambda s, k: DARK if s < 2 else METAL if s < 9 else FIRE if s > 10 else DARK, close=(False, False), angle=24)
    rings([ring(r * q, long * d) for q, d in ((0.43, 0.24), (0.30, 0.22), (0.24, 0.30), (0.10, 0.44), (0.01, 0.48))], BLUE, close=(False, False), angle=40)
    if bauteile.fine:
        for i in range(ribs):  # Kühlrippen längs der Glocke
            a = 2 * pi * i / ribs
            c, s = cos(a), sin(a)
            tube((x + c * r * 0.72, y + s * r * 0.72, z - long * 0.31), (x + c * r * 0.99, y + s * r * 0.99, z - long * 0.94), r * 0.022, DARK, 5)
        for d, q in ((0.50, 0.835), (0.78, 0.94)):
            hoop((x, y, z - long * d), r * q, r * 0.028, METAL, n)


def hoop(center, r, thick, kind=METAL, n=40, m=6, turn=None):
    """Reif um die Längsachse"""
    n = few(n, 14)
    rows = []
    for k in range(n):
        a = 2 * pi * k / n
        way = Vector((cos(a), sin(a), 0))
        rows.append([tuple(Vector(center) + way * (r + thick * cos(2 * pi * j / m)) + Vector((0, 0, thick * sin(2 * pi * j / m)))) for j in range(m)])
    rings(rows, kind, loop=True, angle=60, matrix=turn)


# --- Auf den Rumpf setzen --------------------------------------------------------------------------------------------------------
class Skin:
    """Der Rumpf, wie er bis hierher gebaut ist. Findet Stellen und setzt Teile darauf."""

    def __init__(self, seed):
        self.R, self.taken = np.random.default_rng(seed), []
        v, f = [], []
        for verts, faces, *_ in modelle.parts:
            f += [[i + len(v) for i in q] for q in faces]
            v += verts
        self.tree = BVHTree.FromPolygons(v, f)
        self.low, self.high = np.min(v, axis=0), np.max(v, axis=0)

    def hit(self, start, way):
        p, n, *_ = self.tree.ray_cast(Vector(start), Vector(way).normalized())
        return (None, None) if p is None else (p, n if n.dot(Vector(way)) < 0 else -n)

    def free(self, p, r):
        return all((p - q).length > r + s for q, s in self.taken)

    def put(self, name, p, n, size, way=(0, 0, 1)):
        """Ein Bauteil der Station auf den Rumpf, x läuft mit way. size: Anteil der Größe auf der Station"""
        n = n.normalized()
        x = Vector(way) - n * n.dot(Vector(way))
        x = (x if x.length > 0.1 else n.orthogonal()).normalized()
        z, s = x.cross(n), size * UNIT
        start = len(modelle.parts)
        bauteile.PARTS[name][0]()
        spot = Matrix(((x.x * s, n.x * s, z.x * s, p.x), (x.y * s, n.y * s, z.y * s, p.y), (x.z * s, n.z * s, z.z * s, p.z), (0, 0, 0, 1)))
        for i in range(start, len(modelle.parts)):
            v, f, k, a = bauteile.outward(*modelle.parts[i])
            modelle.parts[i] = ([tuple(spot @ Vector(q)) for q in v], f, k, a)
        self.taken.append((p, max(bauteile.PARTS[name][1:3]) * s))

    def even(self, p, n, wide, high):
        """Liegt die Wand hier so glatt, dass ein Fenster hineinpasst?"""
        for dz, dy in ((wide, 0), (-wide, 0), (0, high), (0, -high)):
            q, m = self.hit(p + Vector((0, dy * 0.6, dz * 0.7)) + n * 2, -n)
            if q is None or abs((q - p).dot(n)) > 0.12 * wide or m.dot(n) < 0.95:
                return False
        return True

    def window(self, p, n, wide=1.0, high=1.1):
        """Fenster mit Rahmen, dahinter liegt ein Raum"""
        up = Vector((0, 1, 0)) - n * n.y
        up = up.normalized() if up.length > 0.1 else Vector((0, 0, 1))
        x = up.cross(n)
        rect = lambda grow, out: [tuple(p + n * out + x * sx * (wide / 2 + grow) + up * sy * (high / 2 + grow)) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        if bauteile.fine:
            rings([rect(0.17, -0.10), rect(0.15, 0.10), rect(0.02, 0.10), rect(0.0, 0.03)], METAL, close=(False, False), angle=20)
        part(rect(0.0, 0.03 if bauteile.fine else 0.05), [(0, 1, 2, 3)], ROOM)
        self.taken.append((p, max(wide, high) * 0.62))

    def row(self, y, z0, z1, step, side=1, wide=1.0, high=1.1, skip=0.12, far=200.0):
        """Eine Fensterreihe an der Seite, einzelne fehlen"""
        for z in np.arange(z0, z1 + 0.01, step):
            if self.R.random() < skip:
                continue
            p, n = self.hit((side * far, y, z), (-side, 0, 0))
            if p is not None and abs(n.y) < 0.75 and self.even(p, n, wide, high) and self.free(p, wide * 0.6):
                self.window(p, n, wide, high)

    def scatter(self, wishes, size=(0.3, 0.5), z=None, flat=0.93, tries=40, center=(0, 0)):
        """Teile verteilen. wishes: Name → Zahl. Was nicht aufliegt oder sich drängt, entfällt."""
        z0, z1 = z or (self.low[2], self.high[2])
        for name, count in wishes.items():
            left = few(count, count if name in LARGE else 0)
            for _ in range(count * tries):
                if not left:
                    break
                a, at, s = self.R.random() * 2 * pi, self.R.uniform(z0, z1), self.R.uniform(*size)
                way, off = Vector((cos(a), sin(a), 0)), self.R.uniform(-1, 1) * (self.high[0] - self.low[0]) * 0.5
                side = Vector((-way.y, way.x, 0))
                p, n = self.hit(Vector((*center, at)) + way * 300 + side * off, -way)
                if p is None:
                    continue
                a, b = bauteile.PARTS[name][1] * s * UNIT, bauteile.PARTS[name][2] * s * UNIT
                if not self.free(p, max(a, b) * 0.8):
                    continue
                x = Vector((0, 0, 1)) - n * n.z
                if x.length < 0.2:
                    continue
                x.normalize()
                across = x.cross(n)
                good = True
                for i, j in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                    q, m, _, far = self.tree.ray_cast(p + x * a * i + across * b * j + n * 2, -n, 4)
                    if q is None or abs(far - 2) > 0.10 + 0.05 * a or m.dot(n) < flat:
                        good = False
                        break
                if good:
                    self.put(name, p, n, s)
                    left -= 1


LARGE = {"tanks", "kuehler", "schuessel", "kasten", "stufen", "panzer", "andocktor"}


# --- Schiffe -----------------------------------------------------------------------------------------------------------------------
def explorer():
    """Fernschiff, 118 m: ein Schiff mit drei Rümpfen. Der mittlere trägt Decks und Brücke, die äußeren halten an zwei Flügeln."""
    paint = lambda z, a: PAINT if 38.5 < z < 41.5 or -31.5 < z < -30 else DARK if -9 < z < -8 or 22 < z < 22.6 else HULL
    body([(58, 2.6, 2.4, 2.4, 2.2, -1.0), (56, 3.3, 2.9, 2.9, 2.2, -1.0), (50, 4.6, 3.6, 3.6, 2.4, -0.8), (40, 7.0, 4.6, 4.8, 2.8, -0.4), (24, 9.8, 5.6, 6.6, 3.2, 0), (4, 11.2, 6.2, 7.8, 3.4, 0),
          (-14, 10.6, 6.0, 7.4, 3.4, 0), (-28, 9.4, 5.6, 6.2, 3.2, 0.2), (-40, 9.8, 5.4, 5.4, 3.2, 0.4), (-46, 9.2, 4.8, 4.8, 3.0, 0.4)], paint, 64, 2.0, stern=True)
    # Kiel mit offenem Beiboothangar
    body([(20, 1.0, 0.5, 1.0, 3, -7.4), (15, 3.6, 1, 2.6, 3.4, -7.2), (0, 4.4, 1, 3.8, 3.6, -7.2), (-16, 4.2, 1, 3.6, 3.6, -7.0), (-26, 2.8, 1, 2.0, 3.2, -6.0), (-30, 0.8, 0.5, 0.6, 3, -5.6)],
         lambda z, a: STRIPE if -17.6 < z < -16.6 else HULL, 40, 2.0)
    # Decksaufbau in Stufen, vorn die Brücke
    tier(5.0, 8.6, -30, 22, 7.6, 0.9, 3.0, slope=3.0)
    tier(8.6, 11.6, -24, 14, 5.8, 0.7, 3.0, slope=2.4)
    tier(11.6, 14.4, -10, 8.5, 4.6, 0.5, 3.0, slope=1.6)
    tier(14.4, 15.2, -7, 5.0, 3.4, 0.4, 3.0, DARK)
    tier(11.6, 13.4, -22, -13, 3.0, 0.4, 3.0)

    def side():
        # äußerer Rumpf, schlank wie ein Schwimmer, mit eigenem Triebwerk
        body([(30, 0.3, 0.3, 0.3, 2, -8.0), (27, 1.0, 1.1, 1.2, 2.2, -8.2), (18, 2.5, 2.6, 2.8, 2.6, -8.6), (0, 3.4, 3.4, 3.6, 3.0, -9.0), (-24, 3.5, 3.4, 3.6, 3.0, -9.0), (-42, 3.0, 3.0, 3.0, 2.8, -8.8),
              (-50, 2.4, 2.4, 2.4, 2.4, -8.6)], lambda z, a: PAINT if 12 < z < 14 else DARK if -36.8 < z < -36 else HULL, 36, 2.0, x=26, stern=True)
        # zwei Bogenflügel
        for front, back, thick in ((16, 4, 2.6), (-20, -34, 2.8)):
            spots = [(8 + 18 * t, 1.6 + 5.4 * sin(pi * min(1, t * 1.02)) ** 0.8 - 8.6 * t**2.2, front - 5 * t, back - 3 * t, thick * (1 - 0.35 * sin(pi * t))) for t in np.linspace(0, 1, few(15, 6))]
            wing(spots, HULL, 16)
        # Kühlblätter zwischen den Flügeln: schmale, innen glühende Lamellen
        for i in range(few(7, 3)):
            z = 0.5 - (2.9 if bauteile.fine else 8.0) * i
            box((21.4, -6.4, z), (0.16, 4.4, 2.1 if bauteile.fine else 6), DARK, 0, Matrix.Rotation(0.75, 4, "Z"))
            box((22.55, -7.45, z), (0.10, 1.1, 1.9 if bauteile.fine else 5.8), WARM, 0, Matrix.Rotation(0.75, 4, "Z"))
        tube((20.0, -5.0, 3), (20.0, -5.0, -20), 0.36, METAL, 8)
        tube((22.9, -7.9, 3), (22.9, -7.9, -20), 0.36, METAL, 8)
        bell(26, -8.6, -49.4, 2.5, 5.2, 14)
        bell(5.6, 0.5, -45.4, 3.1, 6.4)
    both(side)
    bell(0, 3.4, -45.4, 2.3, 4.6, 14)
    bell(0, -2.4, -45.4, 2.3, 4.6, 14)
    hoop((0, -1.0, 57.6), 2.9, 0.34, METAL)
    skin = Skin(11)
    skin.put("andocktor", Vector((0, -1.0, 58)), Vector((0, 0, 1)), 0.34, (1, 0, 0))
    for s in (1, -1):
        for y in (13.1,):  # Brücke: hohe Scheiben, dicht an dicht
            skin.row(y, -2, 6.4, 1.55, s, 1.35, 1.5, 0)
        for y, z0, z1, step in ((10.1, -21, 11, 2.0), (6.9, -27, 18, 2.0), (2.7, -36, 34, 2.3), (-0.4, -26, 46, 2.3), (-3.5, -20, 26, 2.3)):
            skin.row(y, z0, z1, step, s)
        skin.row(-8.6, -30, 12, 3.4, s, 0.9, 0.9, 0.2)
    for x in np.arange(-3.2, 3.3, 1.6):
        p, n = skin.hit((x, 13.1, 60), (0, 0, -1))
        if p is not None and p.y > 12:
            skin.window(p, n, 1.35, 1.5)
    for x in np.arange(-4, 4.1, 2.0):
        p, n = skin.hit((x, 10.1, 60), (0, 0, -1))
        if p is not None:
            skin.window(p, n, 1.3, 1.2)
    for name, x, z, size in (("schuessel", 0, -17.5, 0.5), ("mast", 0, -3, 0.62), ("antennen", 2.2, -8, 0.5), ("kuppel", 0, 30, 0.55), ("duesen", 5, 44, 0.45), ("duesen", -5, 44, 0.45), ("duesen", 6, -36, 0.5), ("duesen", -6, -36, 0.5),
                             ("luefter", 26, -16, 0.6), ("luefter", -26, -16, 0.6), ("tanks", 26, -4, 0.52), ("tanks", -26, -4, 0.52)):
        p, n = skin.hit((x, 90, z), (0, -1, 0))
        if p is not None:
            skin.put(name, p, n, size)
    skin.scatter(dict(kuehler=8, tanks=4, stufen=8, kasten=12, panzer=20, erker=0, rohre=14, rohrknoten=8, schott=8, luefter=10, platte=30, gitter=26, luke=22, strahler=8, kapseln=8), (0.30, 0.50))


def freighter():
    """Frachter, 92 m: vorn der Schlepper, dann das Gerüst mit 30 Behältern, hinten Tanks und Triebwerke."""
    body([(45, 3.0, 1.6, 2.6, 4, 0), (43.5, 4.4, 2.4, 3.6, 4, 0), (38, 5.4, 4.8, 4.4, 4.4, 0), (30, 5.6, 5.0, 4.6, 4.4, 0), (27.5, 4.6, 4.0, 3.8, 4, 0)], lambda z, a: PAINT if 28.6 < z < 30 else HULL, 44, 1.5)
    tier(4.4, 7.4, 29.5, 38.0, 4.3, 0.5, 4.0, slope=1.8)
    tier(7.4, 8.0, 31, 35.0, 3.0, 0.3, 4.0, DARK)
    # Gerüst
    w, back, front = 1.5, -21.0, 28.0
    for x in (-w, w):
        for y in (-w, w):
            tube((x, y, back), (x, y, front), 0.22, METAL, few(8, 4))
    steps = np.linspace(back, front, few(18, 7))
    for i, (a, b) in enumerate(zip(steps, steps[1:])):
        c, d = (a, b) if i % 2 else (b, a)
        for s in (-w, w):
            tube((s, -w, c), (s, w, d), 0.11, METAL, few(5, 3))
            tube((-w, s, c), (w, s, d), 0.11, METAL, few(5, 3))
        if bauteile.fine:
            for s in (-w, w):
                tube((s, -w, a), (s, w, a), 0.11, METAL, 5)
                tube((-w, s, a), (w, s, a), 0.11, METAL, 5)
    tube((0, 0, back), (0, 0, front), 0.55, DARK, 10)
    # Behälter: drei Buchten, je fünf oben und fünf unten
    R = np.random.default_rng(5)
    colors = [HULL, PAINT, SECOND, HULL, DARK, PAINT, SECOND, HULL]
    for bay in range(3):
        middle = 20.2 - 16.0 * bay
        for y0, up in ((1.95, 1), (-1.95, -1)):
            for i, (x, level) in enumerate(((-4.35, 0), (0, 0), (4.35, 0), (-2.2, 1), (2.2, 1))):
                crate(x, y0 + up * (2.05 + 4.25 * level), middle, colors[int(R.integers(len(colors)))])
        for z in (-6.7, 6.7):  # Klammern
            for up in (1, -1):
                box((0, up * 1.75, middle + z), (13.4, 0.34, 0.5), DARK, 0.06 if bauteile.fine else 0)
                for x in (-6.7, 6.7):
                    box((x, up * 3.9, middle + z), (0.3, 4.4, 0.5), STRIPE, 0)
                    tube((x, up * 6.0, middle + z), (x * 0.66, up * 10.5, middle + z), 0.16, STRIPE, few(6, 3))
    # Kugeltanks und Triebwerksblock
    for x in (-1, 1):
        for y in (-1, 1):
            modelle.ball((x * 3.7, y * 3.7, -25.4), 3.4, HULL, few(18, 7))
            hoop((x * 3.7, y * 3.7, -25.4), 3.42, 0.16, PAINT, 32)
            tube((0, 0, -25.4), (x * 3.7, y * 3.7, -25.4), 0.4, METAL, 6)
    body([(-28.6, 3.4, 3.4, 3.4, 5, 0), (-29.2, 6.6, 6.2, 6.2, 5, 0), (-38, 7.0, 6.6, 6.6, 5, 0), (-40, 6.0, 5.6, 5.6, 5, 0)], lambda z, a: STRIPE if -30.6 < z < -29.8 else HULL, 44, 2.0, stern=True)

    def fins():
        wing([(6.4 + 7.5 * t, 0, -29.5 - 4 * t, -39 - 2.5 * t, 0.5 - 0.2 * t) for t in np.linspace(0, 1, few(6, 2))], DARK, 8, WARM)
        if bauteile.fine:
            for t in np.linspace(0.12, 0.95, 6):
                box((6.4 + 7.5 * t, 0, -34.6 - 3.2 * t), (0.14, 0.66, 8.6), METAL)
    for a in (0.62, pi - 0.62, pi + 0.62, -0.62):
        turned(fins, Matrix.Rotation(a, 4, "Z"))
    for x in (-3.0, 3.0):
        for y in (-2.9, 2.9):
            bell(x, y, -39.4, 2.55, 6.0)
    skin = Skin(23)
    skin.put("andocktor", Vector((0, -0.5, 45)), Vector((0, 0, 1)), 0.30, (1, 0, 0))
    for s in (1, -1):
        skin.row(5.9, 31, 37, 1.5, s, 1.25, 1.4, 0)
        skin.row(1.4, 30.5, 42, 2.1, s)
    for x in np.arange(-3, 3.1, 1.5):
        p, n = skin.hit((x, 6.0, 60), (0, 0, -1))
        skin.window(p, n, 1.3, 1.5)
    for name, x, z, size in (("schuessel", 0, 33, 0.40), ("mast", 2.6, 31, 0.40), ("strahler", -2.5, 40.4, 0.5), ("strahler", 2.5, 40.4, 0.5), ("tanks", 0, -34.5, 0.5)):
        p, n = skin.hit((x, 90, z), (0, -1, 0))
        if p is not None:
            skin.put(name, p, n, size)
    skin.scatter(dict(kasten=5, stufen=3, panzer=4, rohrknoten=6, luefter=6, schott=3, gitter=10, luke=8, platte=10, duesen=4), (0.26, 0.42), (-40, -29))
    skin.scatter(dict(kasten=2, duesen=4, rohrknoten=3, luefter=2, gitter=6, luke=6, platte=8, strahler=3), (0.24, 0.36), (27, 44))


def crate(x, y, z, kind, w=4.1, h=4.0, long=12.6):
    """Frachtbehälter mit gewellten Wänden, Eckstücken und Türen"""
    box((x, y, z), (w - 0.24, h - 0.24, long - 0.2), kind)
    if not bauteile.fine:
        return
    for sx in (-1, 1):
        for sy in (-1, 1):
            box((x + sx * (w / 2 - 0.14), y + sy * (h / 2 - 0.14), z), (0.28, 0.28, long), kind)
            for sz in (-1, 1):
                box((x + sx * (w / 2 - 0.16), y + sy * (h / 2 - 0.16), z + sz * (long / 2 - 0.2)), (0.40, 0.40, 0.44), METAL)
    for sz in (-1, 1):
        for sy in (-1, 1):
            box((x, y + sy * (h / 2 - 0.14), z + sz * (long / 2 - 0.12)), (w - 0.5, 0.26, 0.26), kind)
    ribs = 9
    for i in range(ribs):
        at = z + (i - (ribs - 1) / 2) * (long - 1.6) / (ribs - 1)
        for s in (-1, 1):
            box((x + s * (w / 2 - 0.10), y, at), (0.14, h - 0.6, 0.62), kind)
            box((x, y + s * (h / 2 - 0.10), at), (w - 0.6, 0.14, 0.62), kind)
        for d in (-1, 1):  # zwei Türflügel
            box((x + d * (w - 0.6) / 4, y, z + sz * (long / 2 - 0.09)), ((w - 0.7) / 2, h - 0.6, 0.12), kind)
    for s in (-0.42, 0.42):
        tube((x + s, y - h / 2 + 0.4, z + long / 2 + 0.02), (x + s, y + h / 2 - 0.4, z + long / 2 + 0.02), 0.06, METAL, 5)


def shuttle():
    """Fähre, 14 m: rundlicher Rumpf mit großer Frontscheibe und vier Schwenktriebwerken."""
    glass = lambda z, a: GLASS if 4.3 < z < 6.25 and sin(a) > 0.2 else PAINT if -3.4 < z < -2.8 or (sin(a) < -0.05 and sin(a) > -0.30 and -5 < z < 5.8) else HULL
    body([*nose(7.2, 3.6, 2.18, 2.1, 1.28, 3.2, -0.2, 0.35), (2.0, 2.3, 2.25, 1.4, 3.4, -0.1), (-3.0, 2.3, 2.2, 1.4, 3.4, -0.1),
          (-5.4, 1.95, 1.8, 1.2, 3.2, 0), (-6.2, 1.5, 1.3, 0.9, 3.0, 0.1)], glass, 64, 0.30, angle=30, stern=True)
    box((0, 0.2, -6.3), (2.2, 1.7, 0.16), DARK, 0.05)
    if bauteile.fine:
        for x in (-0.55, 0.55):
            box((x, 0.2, -6.42), (1.02, 1.5, 0.12), STRIPE, 0.04)
        hoop((0, 0.2, -6.4), 0.24, 0.05, METAL, 16)

    def side():
        for z, y in ((3.0, 0.9), (-4.4, 1.2)):
            wing([(2.0 + 1.3 * t, y + 0.25 * t, z + 0.6 - 0.1 * t, z - 0.6 - 0.1 * t, 0.36) for t in np.linspace(0, 1, few(5, 2))], HULL, 10)
            body([(z + 1.7, 0.30, 0.30, 0.30, 2.2, y + 0.3), (z + 1.45, 0.52, 0.52, 0.52, 2.3, y + 0.3), (z + 0.6, 0.68, 0.68, 0.68, 2.6, y + 0.3), (z - 0.9, 0.66, 0.66, 0.66, 2.6, y + 0.3), (z - 1.3, 0.5, 0.5, 0.5, 2.2, y + 0.3)],
                 lambda q, a, z=z: DARK if q > z + 1.5 else PAINT if z - 0.8 < q < z - 0.4 else HULL, 28, 0.3, x=3.75)
            bell(3.75, y + 0.3, z - 1.2, 0.58, 1.0, 10)
        # Kufe
        for z in (2.6, -3.2):
            tube((1.3, -1.2, z), (1.75, -2.05, z - 0.2), 0.10, METAL, 7)
        bauteile_pipe([(1.75, -1.75, 4.4), (1.75, -2.05, 3.9), (1.75, -2.05, -4.4)], 0.13)
        box((2.26, 0.35, -0.6), (0.14, 1.9, 1.5), STRIPE, 0.05)
        box((2.31, 0.35, -0.6), (0.14, 1.65, 1.25), PAINT, 0.05)
    both(side)
    skin = Skin(31)
    for x in (-1.0, 0, 1.0):  # Streben der Frontscheibe, vorn laufen sie zusammen
        path = [skin.hit((x * (0.62 + 0.1 * i), 40, 6.3 - 0.35 * i), (0, -1, 0))[0] for i in range(7)]
        if bauteile.fine:
            bauteile_pipe([p for p in path if p is not None], 0.05, METAL)
    for s in (1, -1):
        skin.row(0.75, 1.0, 1.9, 0.95, s, 0.62, 0.62, 0)
        skin.row(0.75, -3.8, -2.0, 0.95, s, 0.62, 0.62, 0)
    for name, x, z, size in (("andocktor", 0, 0.4, 0.105), ("schuessel", 0, -3.9, 0.12), ("antennen", 0.9, -2.6, 0.10), ("luefter", -0.9, -2.5, 0.12), ("strahler", 0, 3.2, 0.12)):
        p, n = skin.hit((x, 90, z), (0, -1, 0))
        skin.put(name, p, n, size)
    skin.scatter(dict(gitter=6, luke=5, platte=9, rohrknoten=3, duesen=5, kasten=2), (0.06, 0.09), (-5.5, 4), flat=0.86)


def bauteile_pipe(points, r, kind=METAL):
    bauteile.pipe(points, r, kind, 8)


def courier():
    """Eilbote, 34 m: ein schlanker Leib und drei lange Blätter, die sich nach vorn strecken. Er kommt durch den Kanal."""
    body([(17, 0.15, 0.15, 0.15, 2, 0), (15.5, 0.55, 0.5, 0.5, 2.1, 0), (12, 1.25, 1.1, 1.1, 2.3, 0), (7, 1.9, 1.65, 1.65, 2.6, 0), (0, 2.1, 1.9, 1.9, 2.8, 0), (-6, 1.8, 1.7, 1.7, 2.6, 0), (-10, 1.9, 1.9, 1.9, 2.2, 0),
          (-12.5, 1.6, 1.6, 1.6, 2, 0)], lambda z, a: GLASS if 8.4 < z < 11.4 and sin(a) > 0.45 else PAINT if 13 < z < 14 or -5.6 < z < -4.8 else DARK if -8 < z < -7.4 else HULL, 44, 0.7)

    def blade():
        wing([(1.4 + 6.6 * t, 0.5 * sin(pi * t), -7 + 9.5 * t**1.3 + 1.6 * (1 - t), -12.0 + 9.0 * t**1.3 - 1.0 * (1 - t), 0.75 * (1 - 0.72 * t)) for t in np.linspace(0, 1, few(14, 5))], HULL, 14, BLUE)
        body([(9.5, 0.06, 0.06, 0.06, 2, 0), (6, 0.32, 0.32, 0.32, 2, 0), (0, 0.42, 0.42, 0.42, 2.2, 0), (-3.5, 0.30, 0.30, 0.30, 2, 0), (-5, 0.08, 0.08, 0.08, 2, 0)], lambda z, a: PAINT if 4 < z < 5 else DARK if z > 7 else HULL, 20, 1.0, x=8.0)
        if bauteile.fine:
            for t in (0.25, 0.45, 0.65):
                x, z = 1.4 + 6.6 * t, -9.0 + 9.2 * t**1.3
                box((x, 0.5 * sin(pi * t) + 0.24, z), (0.9, 0.16, 2.4), DARK, 0.04)
                for k in range(5):
                    box((x, 0.5 * sin(pi * t) + 0.33, z - 0.9 + 0.45 * k), (0.8, 0.10, 0.08), METAL)
    around(blade, 3, pi / 2)
    hoop((0, 0, -11.4), 1.75, 0.16, METAL)
    bell(0, 0, -12.2, 1.55, 3.6, 18)
    skin = Skin(41)
    for s in (1, -1):
        skin.row(0.3, -3.5, 6, 1.15, s, 0.6, 0.6, 0.1)
    skin.scatter(dict(gitter=8, luke=8, platte=14, rohre=5, rohrknoten=5, duesen=6, luefter=4, antennen=2), (0.09, 0.15), (-10, 9), flat=0.84)


def workshop():
    """Fachschiff, 22 m: vorn die Schleuse, in der Mitte sechs Werkzeugkammern wie in einer Trommel, hinten die Kabine."""
    body([(11, 1.3, 1.3, 1.3, 2, 0), (9.6, 1.45, 1.45, 1.45, 2, 0), (8.6, 2.6, 2.6, 2.6, 2.2, 0), (7.6, 3.0, 3.0, 3.0, 2.2, 0), (7.0, 2.2, 2.2, 2.2, 2, 0), (-2.5, 2.2, 2.2, 2.2, 2, 0)], lambda z, a: STRIPE if 9.7 < z < 10.4 else HULL, 40, 0.8)
    body([(-2.0, 2.2, 2.2, 2.2, 2.2, 0), (-2.6, 3.7, 3.4, 3.0, 3.0, 0), (-4.0, 4.0, 3.8, 3.2, 3.4, 0), (-8.0, 3.8, 3.6, 3.1, 3.4, 0), (-9.6, 2.8, 2.6, 2.4, 3.0, 0)], lambda z, a: PAINT if -8.0 < z < -7.3 else HULL, 48, 0.7, stern=True)
    tier(3.3, 5.0, -7.6, -3.6, 2.3, 0.35, 3.0, slope=0.7, edge=0.15)

    def chamber():
        body([(6.6, 0.7, 0.7, 0.7, 2, 0), (6.2, 1.18, 1.18, 1.18, 2.2, 0), (-1.0, 1.22, 1.22, 1.22, 2.4, 0), (-1.6, 0.8, 0.8, 0.8, 2, 0)], lambda z, a: PAINT if z > 5.4 else STRIPE if -0.3 < z < 0.1 else HULL, 24, 0.9, x=3.35)
        for z in (5.0, 2.2, 0.6):
            hoop((3.35, 0, z), 1.22, 0.07, METAL, 24)
        if bauteile.fine:
            box((4.62, 0, 3.6), (0.12, 1.0, 1.9), DARK, 0.04)
            box((4.68, 0, 3.6), (0.10, 0.8, 1.7), PAINT, 0.03)
            tube((4.70, -0.62, 4.6), (4.70, -0.62, 2.6), 0.05, METAL, 6)
            tube((4.70, 0.62, 4.6), (4.70, 0.62, 2.6), 0.05, METAL, 6)
    around(chamber, 6, pi / 6)
    both(lambda: (wing([(3.4 + 1.8 * t, 0, -5.0, -7.6, 0.6) for t in (0, 0.5, 1)], HULL, 10),
                  body([(-3.6, 0.5, 0.5, 0.5, 2, 0), (-4.2, 0.9, 0.9, 0.9, 2.3, 0), (-8.4, 0.95, 0.95, 0.95, 2.5, 0), (-9.2, 0.7, 0.7, 0.7, 2, 0)], lambda z, a: PAINT if -5.6 < z < -5.0 else HULL, 28, 0.8, x=5.9),
                  bell(5.9, 0, -9.0, 0.85, 1.7, 12)))
    bell(0, 0, -9.3, 1.5, 2.6, 14)
    skin = Skin(53)
    skin.put("andocktor", Vector((0, 0, 11)), Vector((0, 0, 1)), 0.17, (1, 0, 0))
    for s in (1, -1):
        skin.row(4.15, -6.6, -4.2, 0.95, s, 0.75, 0.8, 0)
        skin.row(1.6, -7.0, -3.6, 1.1, s, 0.65, 0.65, 0)
    for x in (-1.3, -0.45, 0.45, 1.3):
        p, n = skin.hit((x, 4.15, 40), (0, 0, -1))
        if p is not None and p.z < 0:
            skin.window(p, n, 0.75, 0.85)
    for x in (-1.1, 1.1):  # zwei angelegte Greifarme
        p, n = skin.hit((x * 2.2, 90, -3.5), (0, -1, 0))
        skin.put("greifarm", p, n, 0.36)
    skin.scatter(dict(gitter=6, luke=5, platte=8, rohrknoten=4, kasten=3, duesen=6, luefter=3, antennen=2), (0.09, 0.15), (-9.4, -2.8), flat=0.86)


def lifeboat():
    """Beiboot, 11 m: gedrungene Kapsel in Warnfarbe, vorn der Hitzeschild, hinten vier kleine Triebwerke."""
    body([*nose(5.9, 4.6, 2.2, 2.2, 2.2), (4.45, 2.2, 2.2, 2.2, 2, 0)], DARK, 56, 0.2, close=(True, False))
    for r, z in ((0.75, 5.80), (1.38, 5.56), (1.86, 5.20), (2.14, 4.78)):
        hoop((0, 0, z), r, 0.028, METAL, 48)
    body([(4.45, 2.2, 2.2, 2.2, 2, 0), (4.4, 2.0, 2.0, 2.0, 2, 0), (4.2, 2.0, 2.0, 2.0, 2, 0), (4.1, 2.12, 2.12, 2.12, 2.1, 0), (0.5, 2.3, 2.3, 2.3, 2.6, 0), (-2.8, 2.2, 2.2, 2.2, 2.6, 0), (-4.0, 1.6, 1.6, 1.6, 2.2, 0),
          (-4.4, 1.2, 1.2, 1.2, 2, 0)], lambda z, a: METAL if 4.15 < z else HULL if 1.0 < z < 1.7 or z < -3.0 else PAINT, 52, 0.45, stern=True)
    for z in (3.3, -1.9):
        hoop((0, 0, z), 2.27, 0.10, METAL)

    def grip():  # Haltebügel und Triebwerk
        box((2.42, 0, 0.1), (0.36, 0.9, 1.0), METAL, 0.08)
        box((2.60, 0, 0.1), (0.16, 0.6, 0.7), STRIPE, 0.04)
        body([(-2.4, 0.2, 0.2, 0.2, 2, 0), (-2.8, 0.42, 0.42, 0.42, 2.2, 0), (-4.0, 0.44, 0.44, 0.44, 2.2, 0)], HULL, 20, 0.5, x=2.05)
        bell(2.05, 0, -3.9, 0.42, 0.9, 8)
        if bauteile.fine:
            bauteile_pipe([(2.15, 0.7, 2.6), (2.5, 0.7, 2.6), (2.5, 0.7, 1.9), (2.2, 0.7, 1.9)], 0.045)
    around(grip, 4, pi / 4)
    bell(0, 0, -4.3, 0.95, 1.5, 12)
    skin = Skin(67)
    for s in (1, -1):
        skin.row(0.35, 2.2, 3.0, 0.8, s, 0.5, 0.5, 0)
        p, n = skin.hit((s * 90, 0.1, -0.9), (-s, 0, 0))
        skin.put("schott", p, n, 0.18)
    for name, x, z, size in (("andocktor", 0, 0.9, 0.105), ("strahler", 0, 3.4, 0.10), ("antennen", 0.6, -2.4, 0.09)):
        p, n = skin.hit((x, 90, z), (0, -1, 0))
        skin.put(name, p, n, size)
    skin.scatter(dict(gitter=5, luke=4, platte=8, rohrknoten=3, luefter=2), (0.06, 0.09), (-3.6, 4), flat=0.84)


def drone():
    """Wartungsdrohne, 3,4 m: runder Leib mit einem Auge, vier Schubdüsen und drei Armen mit Werkzeug."""
    modelle.ball((0, 0, 0), 0.80, HULL, few(22, 9))
    hoop((0, 0, 0), 0.82, 0.10, PAINT, 40)
    for z, r in ((0.45, 0.68), (-0.45, 0.68)):
        hoop((0, 0, z), r, 0.035, METAL)
    n = few(36, 14)
    ring = lambda r, z: [(r * cos(2 * pi * k / n), r * sin(2 * pi * k / n), z) for k in range(n)]
    rings([ring(0.50, 0.55), ring(0.50, 0.84), ring(0.44, 0.88), ring(0.37, 0.88), ring(0.34, 0.80)], lambda s, k: METAL if s < 3 else DARK, close=(False, False), angle=30)
    rings([ring(0.34, 0.80), ring(0.26, 0.86), ring(0.14, 0.90), ring(0.01, 0.91)], LENS, close=(False, False), angle=80)

    def pod():
        tube((0.7, 0, -0.1), (1.18, 0, -0.1), 0.07, METAL, few(8, 4))
        body([*nose(0.40, 0.20, 0.205, 0.205, 0.205), (-0.34, 0.21, 0.21, 0.21, 2.3, 0), (-0.42, 0.15, 0.15, 0.15, 2, 0)], lambda z, a: PAINT if 0.0 < z < 0.12 else HULL, 24, 0.12, x=1.32)
        bell(1.32, 0, -0.40, 0.19, 0.34, 8)
    around(pod, 4, pi / 4)

    def arm():
        joints = [Vector((0.45, 0, 0.55)), Vector((0.98, 0, 0.95)), Vector((0.62, 0, 1.55)), Vector((0.42, 0, 1.80))]
        for a, b, r in zip(joints, joints[1:], (0.060, 0.050, 0.036)):
            tube(a, b, r, HULL if r > 0.055 else METAL, few(8, 4))
        for j, r in zip(joints, (0.11, 0.095, 0.07, 0.05)):
            modelle.ball(tuple(j), r, METAL, few(8, 4))
        for s in (-1, 1):
            bauteile.pipe([joints[3], joints[3] + Vector((0.05, s * 0.10, 0.10)), joints[3] + Vector((-0.02, s * 0.04, 0.26))], 0.022, STRIPE, 6)
    around(arm, 3, pi / 2)
    for x in (-0.42, 0.42):
        tube((x, 0.62, 0.30), (x, 0.72, 0.52), 0.09, DARK, few(12, 5))
        tube((x, 0.72, 0.52), (x, 0.725, 0.53), 0.075, WARM, few(12, 5))
    tube((0, 0.75, -0.25), (0, 1.35, -0.45), 0.018, METAL, 5, 0.008)
    modelle.ball((0, 1.36, -0.45), 0.035, BLINK, 5)
    skin = Skin(71)
    skin.scatter(dict(gitter=5, luke=4, platte=4), (0.016, 0.022), (-0.7, 0.3), flat=0.75)


def box_of_news():
    """Kiste, 3,4 m: Was die Drohnen tragen. Rahmen mit Griffen, vorn ein Leuchtstreifen."""
    box((0, 0, 0), (2.9, 2.0, 2.0), PAINT, 0.10)
    for x in (-1.45, 1.45):
        for y, z in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
            box((x, y, z), (0.34, 0.34, 0.34), METAL, 0.05)
    for y, z in ((-1.02, -1.02), (-1.02, 1.02), (1.02, -1.02), (1.02, 1.02)):
        tube((-1.45, y, z), (1.45, y, z), 0.075, METAL, few(10, 4))
    for x in (-1.52, 1.52) if bauteile.fine else ():
        for a, b in (((-1, -1), (-1, 1)), ((-1, 1), (1, 1)), ((1, 1), (1, -1)), ((1, -1), (-1, -1))):
            tube((x, *a), (x, *b), 0.075, METAL, few(10, 4))
    for z in (-1.0, 1.0):
        box((0, 0, z), (1.5, 0.22, 0.10), WARM, 0.02)
        for x in (-0.95, 0.95):
            box((x, 0, z), (0.10, 1.7, 0.12), STRIPE, 0.02)
    for y in (-1.0, 1.0):
        for x in (-0.7, 0.7):
            box((x, y, 0), (0.12, 0.14, 1.7), DARK, 0.03)
    skin = Skin(83)
    skin.scatter(dict(gitter=2, luke=2, platte=5), (0.016, 0.024), (-0.9, 0.9), flat=0.8)


def store():
    """Lager im Frachtgitter unter dem Kern: fünf Decks um einen Mast, darauf Behälter mit der Tür nach außen. Mitte bei y = -0,785.
    Je Deck zwölf Plätze, je Platz zwei Lagen (stationsbau.js legt die Originale auf die Türen)."""
    tube((0, -28, 0), (0, 32, 0), 1.5, METAL, few(20, 8))
    for y in (-26.5, 25.5):
        tube((0, y, 0), (0, y + 1.2, 0), 2.6, DARK, few(24, 8))

    def gate():  # Gang zum Tor, an dem der Frachter festmacht: durch den Ring des Gitters hinaus
        tube((0, 0, 1.0), (0, 0, 38.4), 1.35, HULL, few(24, 8))
        for z in np.linspace(5, 36.5, few(12, 3)):
            hoop((0, 0, z), 1.42, 0.14, METAL, few(24, 8), few(6, 4))
        rings([[(r * cos(a), r * sin(a), z) for a in np.linspace(0, 2 * pi, few(40, 12), endpoint=False)] for r, z in ((1.35, 37.2), (2.5, 38.0), (2.9, 38.6), (2.9, 39.8), (2.45, 40.2), (2.1, 40.2), (2.0, 39.4), (0.6, 39.3))],
              lambda i, k: STRIPE if i == 2 else DARK if i > 4 else METAL, angle=30)
        if bauteile.fine:
            for i in range(8):
                a = 2 * pi * i / 8 + pi / 8
                modelle.ball((2.68 * cos(a), 2.68 * sin(a), 40.1), 0.16, WARM, 6)
                tube((1.3 * cos(a), 1.3 * sin(a), 31), (2.6 * cos(a), 2.6 * sin(a), 38.3), 0.10, METAL, 5)
    turned(gate, Matrix.Rotation(0.75 * pi, 4, "Y"))
    for deck in range(5):
        y = -22.0 + 9.4 * deck
        for r in (8.4, 15.0, 22.4):
            hoop((0, y, 0), r, 0.26, METAL, few(48, 16), few(6, 4), Matrix.Rotation(pi / 2, 4, "X"))
        if bauteile.fine:
            hoop((0, y + 1.5, 0), 22.9, 0.07, METAL, 60, 5, Matrix.Rotation(pi / 2, 4, "X"))
        for i in range(12):
            t = 2 * pi * i / 12 + pi / 12
            tube((1.4 * sin(t), y, 1.4 * cos(t)), (22.6 * sin(t), y, 22.6 * cos(t)), 0.24, METAL, few(8, 4))
            if bauteile.fine:
                tube((22.9 * sin(t), y, 22.9 * cos(t)), (22.9 * sin(t), y + 1.5, 22.9 * cos(t)), 0.07, METAL, 5)
                modelle.ball((22.9 * sin(t), y + 1.68, 22.9 * cos(t)), 0.20, BLINK if (i + deck) % 4 == 0 else WARM, 6)
                tube((8.4 * sin(t), y, 8.4 * cos(t)), (1.4 * sin(t), y - 3.4, 1.4 * cos(t)), 0.13, METAL, 5)
            if i % 3 == 0:  # Streben hinaus zum Gitter
                reach = 27.5 + 1.2 * deck if deck < 3 else 30.5 - 1.6 * (deck - 3)
                tube((22.6 * sin(t), y, 22.6 * cos(t)), (reach * sin(t), y, reach * cos(t)), 0.30, DARK, few(8, 4))
        for i in range(12):
            for level in range(2):
                pick = (i * 7 + deck * 5 + level * 11 + i * deck) % 13
                if pick in (3, 8):  # ein paar Plätze sind noch frei
                    continue
                kind = (PAINT, HULL, SECOND, HULL, PAINT, SECOND, HULL)[pick % 7]
                turned(lambda k=kind, h=y + 2.3 + 4.05 * level: crate(0, h, 15.4, k), Matrix.Rotation(2 * pi * i / 12, 4, "Y"))


def harbour():
    """Bootshafen, 58 m hoch: ein Turm mit zwei Kränzen aus je fünf Andockarmen für die Beiboote, abwechselnd unten und oben.
    Arm i zeigt nach i · 36 Grad, die ungeraden liegen oben. Ein Boot liegt mit dem Bug bei 12,2 m."""
    upright = Matrix.Rotation(-pi / 2, 4, "X")  # gebaut wird liegend, dann steht z nach oben

    def tower():
        body([(-19.5, 0.5, 0.5, 0.5, 2, 0), (-18.6, 1.7, 1.7, 1.7, 2, 0), (-16.5, 2.3, 2.3, 2.3, 2, 0), (-13.2, 2.3, 2.3, 2.3, 2, 0), (-12.4, 4.4, 4.4, 4.4, 2, 0), (-10.8, 5.0, 5.0, 5.0, 2, 0), (-2.6, 5.0, 5.0, 5.0, 2, 0), (-1.7, 3.9, 3.9, 3.9, 2, 0),
              (1.7, 3.9, 3.9, 3.9, 2, 0), (2.6, 5.0, 5.0, 5.0, 2, 0), (10.8, 5.0, 5.0, 5.0, 2, 0), (12.0, 4.6, 4.6, 4.6, 2, 0), (12.6, 6.9, 6.9, 6.9, 2, 0), (13.6, 7.6, 7.6, 7.6, 2, 0), (16.2, 7.6, 7.6, 7.6, 2, 0), (17.2, 6.4, 6.4, 6.4, 2, 0),
              (18.6, 4.2, 4.2, 4.2, 2, 0), (19.4, 1.6, 1.6, 1.6, 2, 0)],
             lambda z, a: DARK if abs(z) < 1.75 or -13.3 < z < -12.3 else PAINT if 9.6 < abs(z) < 10.5 or 17.2 < z < 18.0 else HULL, 72, 0.7, angle=24)
        for z in (-10.9, -2.5, 2.5, 10.9):
            hoop((0, 0, z), 5.05, 0.16, METAL, 72)
        for z in np.linspace(-1.2, 1.2, few(5, 2)):
            hoop((0, 0, z), 3.95, 0.10, METAL, 60)
        for z, r in ((12.9, 7.35), (16.8, 7.1)):
            hoop((0, 0, z), r, 0.09, METAL, 72)
        for z in (-15.6, -14.2):
            hoop((0, 0, z), 2.35, 0.12, METAL, 40)
        bell(0, 0, -18.7, 1.1, 2.2, 14)
        tube((0, 0, 19), (0, 0, 29), 0.16, METAL, few(8, 4))
        if bauteile.fine:
            for z, r in ((22, 1.3), (24, 0.95), (26, 0.6)):
                hoop((0, 0, z), r, 0.05, METAL, 28, 5)
                for a in (0, pi / 2):
                    tube((-r * cos(a), -r * sin(a), z), (r * cos(a), r * sin(a), z), 0.04, METAL, 5)
        modelle.ball((0, 0, 29.1), 0.30, BLINK, 8)
    turned(tower, upright)

    def arm():
        tube((0, 0, 4.6), (0, 0, 11), 0.95, HULL, few(24, 8))
        for z in np.linspace(5.4, 9.8, few(6, 2)):
            hoop((0, 0, z), 1.0, 0.10, METAL, 28)
        rings([[(r * cos(a), r * sin(a), z) for a in np.linspace(0, 2 * pi, few(40, 12), endpoint=False)] for r, z in ((0.95, 10.0), (1.75, 10.5), (2.1, 10.9), (2.1, 11.9), (1.8, 12.2), (1.45, 12.2), (1.38, 11.6), (0.4, 11.5))],
              lambda i, k: STRIPE if i == 2 else DARK if i > 4 else METAL, angle=30)
        for s in (-1, 1):  # Stützen und Haltearme
            tube((0, s * 3.2, 4.4), (0, s * 0.9, 9.4), 0.17, METAL, few(8, 4))
            tube((s * 1.8, 0, 11.0), (s * 3.1, 0, 12.4), 0.16, METAL, few(8, 4))
            tube((s * 3.1, 0, 12.4), (s * 3.1, 0, 15.2), 0.13, METAL, few(8, 4))
            box((s * 2.85, 0, 15.2), (0.5, 0.7, 0.5), DARK, 0.06)
        if bauteile.fine:
            for i in range(8):
                a = 2 * pi * i / 8 + pi / 8
                modelle.ball((1.95 * cos(a), 1.95 * sin(a), 12.1), 0.11, WARM, 6)
            box((0, 1.25, 8.6), (0.8, 0.5, 1.6), PAINT, 0.05)
            box((0, -1.2, 8.0), (0.7, 0.4, 1.9), DARK, 0.05)
            bauteile_pipe([(0.6, 0.9, 5.2), (0.6, 1.1, 7.0), (0.6, 1.1, 9.4), (0.6, 0.8, 10.2)], 0.07)
            bauteile_pipe([(-0.6, 0.9, 5.2), (-0.6, 1.1, 7.0), (-0.6, 1.1, 9.4), (-0.6, 0.8, 10.2)], 0.07)
    for i in range(10):
        turned(lambda: turned(arm, Matrix.Translation((0, 6.5 if i % 2 else -6.5, 0))), Matrix.Rotation(2 * pi * i / 10, 4, "Y"))

    def sail():  # Kühlfläche am Fuß
        tube((2.2, -15, 0), (5.2, -15, 0), 0.28, METAL, few(12, 5))
        box((10.2, -15, 0), (10.2, 5.4, 0.16), DARK, 0.03)
        for y in (-17.75, -12.25):
            tube((5, y, 0), (15.4, y, 0), 0.13, METAL, few(8, 4))
        if bauteile.fine:
            for k in range(17):
                box((5.4 + 0.6 * k, -15, 0), (0.12, 5.2, 0.34), METAL if k % 4 == 0 else HULL, 0.02)
            for y in (-16.4, -15, -13.6):
                tube((5, y, 0.2), (15.3, y, 0.2), 0.06, PAINT, 5)
        modelle.ball((15.5, -15, 0), 0.24, BLINK, 6)
    for i in range(4):
        turned(sail, Matrix.Rotation(pi / 4 + pi / 2 * i, 4, "Y"))

    skin = Skin(91)
    for y, r in ((14.4, 7.6), (15.5, 7.6), (8.6, 5.0), (4.4, 5.0), (-4.4, 5.0), (-8.6, 5.0)):  # Fenster rundum
        count = int(2 * pi * r / 1.35)
        for k in range(count):
            a = 2 * pi * (k + 0.5) / count
            if skin.R.random() < 0.16:
                continue
            p, n = skin.hit((60 * sin(a), y, 60 * cos(a)), (-sin(a), 0, -cos(a)))
            if p is not None and abs(Vector((p.x, 0, p.z)).length - r) < 0.12 and skin.free(p, 0.5):
                skin.window(p, n, 0.72, 0.66)
    R = skin.R
    for name, count, size in (("luke", 9, 0.05), ("platte", 26, 0.05), ("gitter", 14, 0.05), ("rohre", 8, 0.05), ("rohrknoten", 10, 0.06), ("luefter", 7, 0.05), ("kasten", 6, 0.05), ("antennen", 5, 0.05)):
        for _ in range(few(count, 0) * 12):
            if not count:
                break
            a, y, s = R.random() * 2 * pi, R.uniform(-17, 18), size * R.uniform(0.8, 1.25)
            p, n = skin.hit((60 * sin(a), y, 60 * cos(a)), (-sin(a), 0, -cos(a)))
            if p is None or Vector((p.x, 0, p.z)).length > 7.8 or abs(n.y) > 0.8 or Vector((n.x, 0, n.z)).normalized().dot(Vector((sin(a), 0, cos(a)))) < 0.97:
                continue
            if skin.free(p, max(bauteile.PARTS[name][1:3]) * s * UNIT * 0.8):
                skin.put(name, p, n, s, (0, 1, 0))
                count -= 1


SHIPS = {  # Bau, Maßstab der Zahlen (halbe Länge in m), Reichweite der Umgebungsschatten
    "fernschiff": (explorer, 62, 14), "frachter": (freighter, 48, 9), "faehre": (shuttle, 8, 2.4), "eilbote": (courier, 18, 4), "fachschiff": (workshop, 12.5, 3), "beiboot": (lifeboat, 6.5, 1.8), "drohne": (drone, 2.4, 0.7), "kiste": (box_of_news, 2, 0.7),
    "lager": (store, 42, 9), "hafen": (harbour, 30, 6), **lotse.PIECES,
}


def engines(parts):
    """Wo die Triebwerke sitzen: Ort der Öffnung innen und Radius der Glocke, abgelesen an den glühenden Teilen"""
    out = []
    for verts, _, kinds, _ in parts:
        if kinds and all(k == BLUE for k in kinds):
            ring = np.array(verts[:len(verts) // 5])
            middle = ring.mean(0)
            out.append([round(float(c), 3) for c in (*middle, np.linalg.norm(ring - middle, axis=1).max() / 0.43)])
    return out


def models(names=SHIPS):
    out = []
    for name in names:
        build, scale, reach = SHIPS[name]
        for bauteile.fine in (True, False):
            modelle.parts.clear()
            build()
            modelle.parts[:] = [bauteile.outward(*p) if len(p[1]) > 5 else p for p in modelle.parts if p[1]]
            jets = engines(modelle.parts)
            out.append(modelle.finish(name + ("" if bauteile.fine else "-grob"), scale, reach, inward=0.15))
            out[-1]["info"] = dict(duesen=jets)
    bauteile.fine = True
    return out


if __name__ == "__main__":
    modelle.write(Path(sys.argv[1]), models(sys.argv[2:] or SHIPS), "schiffe")
