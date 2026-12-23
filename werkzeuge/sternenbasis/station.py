"""Baut die Ringstation, die in der Ansicht „Sternenbasis“ das Gehirn ersetzt. Eigener Entwurf: Kern mit Kommandokuppel,
Wohnring, Andockring, sechs Brücken, drei Andockarme nach oben und drei versetzt nach unten.

    python station.py ZIELORDNER        (braucht bpy, das ist Blender als Python-Paket, und scipy)

Jede Seite behält ihre Nummer aus layout.py. Zu jedem Platz auf dem Gehirn gibt es genau einen auf der Station, und
Nachbarn bleiben möglichst Nachbarn. So wird aus jedem Bereich ein Abschnitt der Station.

station.bin.gz   Spalten, je Wert der Unterschied zum Vorgänger, Bytes nach Stellenwert sortiert: Punkte (Ort 3 × int16, Platz uint16,
                 Normale 2 × int8, freie Richtung 2 × int8, Schatten uint8, Stoff uint8), Dreiecke (uint32), Plätze (Ort und
                 Richtung 6 × int16)
station.json     Zahl der Punkte, Dreiecke und Plätze, Maßstab
Dazu bauteile.bin.gz und bauteile.json (siehe bauteile.py): die feinen Teile auf der Außenhaut.
Platz: 0 bis 3367 wie in layout.py, 65534 Lager der Quellen, 65535 ohne Bereich. Stoffe wie in modelle.py.
"""
import gzip
import json
import sys
from math import cos, pi, radians, sin
from pathlib import Path

import modelle  # zuerst: lädt bpy
import bauteile
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
SCALE = 1.3
STORE, NONE = 65534, 65535
DOCKING, LIVING = 1.10, 0.60  # Radien der beiden Ringe

sections = []   # zu welchem Abschnitt ein Teil gehört, eine Angabe je Eintrag in solids
solids = []     # (Ecken, Flächen, Stoffe, Kante in Grad, Zelle je Fläche: ab 0 gezählt, -1 = die nächste, STORE oder NONE)
cells = 0       # so viele Zellen sind vergeben. Jede wird höchstens ein Platz
stores = []     # Zellen des Lagers: (Nummer der Fläche ...) je Platz


def solid(verts, faces, kinds, angle=28, cell=-1):
    v, f = np.array(verts, float), [tuple(q) for q in faces]
    volume = sum(np.dot(v[q[0]], np.cross(v[q[i]], v[q[i + 1]])) for q in f for i in range(1, len(q) - 1))
    if volume < 0:
        f = [q[::-1] for q in f]
    solids.append((v, f, kinds if isinstance(kinds, list) else [kinds] * len(f), angle, cell if isinstance(cell, list) else [cell] * len(f)))


def simple(build, cell=-1, *args, **more):
    """Ein Teil mit den Helfern aus modelle.py bauen."""
    build(*args, **more)
    for v, f, k, a in modelle.parts:
        solid(v, f, k, a, cell)
    modelle.parts.clear()


def skin(sections, kind=0, groups=None, step=4, loop=(True, True), angle=28, cell=-1, store=False):
    """Haut über Querschnitte. groups: je Kante des Querschnitts die Nummer der Zellenreihe (-1 = keine), step: Querschnitte je Zelle.
    loop: läuft im Kreis (entlang, im Querschnitt). kind: Zahl oder Funktion (Querschnitt, Kante)."""
    global cells
    m, n = len(sections), len(sections[0])
    verts, faces, kinds, ids, known = [p for s in sections for p in s], [], [], [], {}
    for s in range(m if loop[0] else m - 1):
        t = (s + 1) % m
        for k in range(n if loop[1] else n - 1):
            q = (k + 1) % n
            faces.append((s * n + k, s * n + q, t * n + q, t * n + k))
            kinds.append(kind(s, k) if callable(kind) else kind)
            g = -1 if groups is None else groups[k]
            if g < 0:
                ids.append(cell)
                continue
            key = (s // step, g)
            if key not in known:
                known[key] = cells
                cells += 1
                if store:
                    stores.append(known[key])
            ids.append(known[key])
    if not loop[0] and loop[1]:
        for end in (0, m - 1):
            faces.append(tuple(end * n + k for k in (range(n) if end else reversed(range(n)))))
            kinds.append(kind if isinstance(kind, int) else 0)
            ids.append(cell)
    solid(verts, faces, kinds, angle, ids)


polar = lambda r, y, a: (r * sin(a), y, r * cos(a))


def turned(profile, n, radius=0.0, start=0.0, end=2 * pi, **more):
    """Querschnitt (Abstand, Höhe) um die Hochachse drehen."""
    whole = end - start > 2 * pi - 1e-6
    angles = np.linspace(start, end, n, endpoint=not whole)
    skin([[polar(radius + r, y, a) for r, y in profile] for a in angles], loop=(whole, more.pop("closed", True)), **more)


def rib(profile, radius, a, w, grow, cell=-1):
    """Spante um einen Ring, mit schrägen Flanken"""
    slope = 0.0035 / max(radius, 0.2)
    skin([[polar(radius + r * g, y * g, a + d) for r, y in profile] for d, g in ((-w - slope, 0.985), (-w, grow), (w, grow), (w + slope, 0.985))],
         loop=(False, True), angle=25, cell=cell)


def beam(centers, sides, ups, sizes, groups=(0, 1, 1, 2, 2, 3, 4, 4, 5, 5), **more):
    """Balken mit abgeschrägten Kanten entlang einer Linie. sizes: halbe Breite und Höhe je Stelle."""
    rows = []
    for c, s, u, (w, h) in zip(centers, sides, ups, sizes):
        e = min(w, h) * 0.45
        ring = [(w, e - h), (w, h - e), (w - e, h), (0, h), (e - w, h), (-w, h - e), (-w, e - h), (e - w, -h), (0, -h), (w - e, -h)]
        rows.append([tuple(np.array(c) + np.array(s) * x + np.array(u) * y) for x, y in ring])
    skin(rows, groups=list(groups), loop=(False, True), **more)


# --- Teile -----------------------------------------------------------------------------------------------------------------
def docking_ring():
    profile = [(0.080, 0.014), (0.068, 0.034), (0.050, 0.047), (0.024, 0.051), (0.021, 0.042), (-0.021, 0.042), (-0.024, 0.051), (-0.050, 0.047), (-0.070, 0.031),
               (-0.080, 0.012), (-0.080, -0.012), (-0.070, -0.031), (-0.050, -0.045), (-0.017, -0.051), (0.017, -0.051), (0.050, -0.045), (0.068, -0.034), (0.080, -0.014)]
    groups = [0, 1, 1, -1, -1, -1, 2, 3, 3, 4, 5, 5, 6, 7, 8, 9, 9, 10]
    turned(profile, 384, DOCKING, groups=groups, step=3, kind=lambda s, k: 4 if k in (3, 4, 5) else 0)
    for i in range(32):  # Spanten
        a, w = 2 * pi * (i + 0.5) / 32, 0.006 if i % 4 else 0.011
        rib([q for q in profile if not (abs(q[0]) < 0.022 and q[1] > 0)], DOCKING, a, w, 1.08)
    for i in range(96):  # Lichter in der Rinne
        a = 2 * pi * (i + 0.25) / 96
        turned([(0.009, 0.046), (-0.009, 0.046), (-0.009, 0.040), (0.009, 0.040)], 3, DOCKING, a - 0.008, a + 0.008, kind=3)
    for r, y in ((0.012, 0.047), (-0.012, 0.047)):
        turned([(r + 0.003 * cos(t), y + 0.003 * sin(t)) for t in np.linspace(0, 2 * pi, 6, endpoint=False)], 192, DOCKING, kind=0, angle=60)
    for i in range(24):  # Andockstellen nach außen, dazwischen kleine Aufbauten
        a = 2 * pi * (i + 0.5) / 24
        if i % 2 == 0:
            m = Matrix.Rotation(a, 4, "Y")
            simple(modelle.box, -1, polar(DOCKING + 0.090, 0, a), (0.080, 0.050, 0.040), 0, 0.007, m)
            simple(modelle.box, -1, polar(DOCKING + 0.114, 0, a), (0.052, 0.032, 0.016), 4, 0.004, m)
            simple(modelle.box, -1, polar(DOCKING + 0.123, 0, a), (0.034, 0.018, 0.004), 3, 0.001, m)
            simple(modelle.ball, -1, polar(DOCKING + 0.098, 0.028, a), 0.0032, 7, 5)
        else:
            m = Matrix.Rotation(a, 4, "Y")
            simple(modelle.box, -1, polar(DOCKING - 0.040, 0.054, a), (0.036, 0.016, 0.026), 0, 0.004, m)
            simple(modelle.tube, -1, polar(DOCKING - 0.040, 0.058, a), polar(DOCKING - 0.040, 0.098, a), 0.0014, 4, 6, 0.0006)
            simple(modelle.box, -1, polar(DOCKING + 0.036, -0.050, a), (0.050, 0.014, 0.030), 4, 0.004, m)


def living_ring():
    profile = [(0.120, 0.013), (0.120, 0.031), (0.100, 0.050), (0.071, 0.057), (0.067, 0.076), (0.030, 0.082), (-0.030, 0.082), (-0.067, 0.076), (-0.071, 0.057), (-0.100, 0.048),
               (-0.118, 0.025), (-0.118, -0.025), (-0.100, -0.046), (-0.058, -0.059), (0.0, -0.064), (0.058, -0.059), (0.100, -0.046), (0.120, -0.031), (0.120, -0.013), (0.110, -0.010), (0.110, 0.010)]
    groups = [0, 0, 1, -1, 2, 3, 4, -1, 5, 5, 6, 7, 7, 8, 9, 10, 11, 11, -1, -1, -1]
    turned(profile, 288, LIVING, groups=groups, step=4, kind=lambda s, k: 4 if k in (18, 20) else 3 if k == 19 and s % 6 not in (0, 5) else 4 if k == 19 else 0)
    for i in range(36):
        a, w = 2 * pi * (i + 0.5) / 36, 0.008 if i % 3 else 0.015
        rib(profile[:19], LIVING, a, w, 1.05)
    for i in range(12):  # Kuppeln und Aufbauten auf dem Dach
        a = 2 * pi * (i + 0.5) / 12
        m = Matrix.Rotation(a, 4, "Y")
        if i % 2:
            simple(modelle.ball, -1, polar(LIVING, 0.080, a), 0.026, 0, 12, 0.6)
            simple(modelle.ball, -1, polar(LIVING, 0.097, a), 0.0030, 7, 5)
        else:
            simple(modelle.box, -1, polar(LIVING + 0.012, 0.088, a), (0.085, 0.018, 0.046), 0, 0.005, m)
            simple(modelle.box, -1, polar(LIVING - 0.004, 0.100, a), (0.040, 0.012, 0.024), 4, 0.003, m)
            for x in (-0.05, 0.05):
                simple(modelle.tube, -1, polar(LIVING + 0.03, 0.088, a + x), polar(LIVING + 0.03, 0.135, a + x), 0.0014, 4, 6, 0.0006)


def core():
    top = [(0.003, 0.492), (0.034, 0.488), (0.062, 0.474), (0.081, 0.452), (0.088, 0.432), (0.090, 0.420), (0.138, 0.411), (0.156, 0.398), (0.156, 0.382), (0.138, 0.371), (0.092, 0.360),
           (0.076, 0.338), (0.074, 0.302), (0.086, 0.282), (0.128, 0.262), (0.186, 0.246), (0.206, 0.226), (0.208, 0.196), (0.208, 0.164), (0.196, 0.158), (0.196, 0.140), (0.214, 0.134),
           (0.228, 0.112), (0.230, 0.070), (0.230, 0.020), (0.230, -0.030), (0.226, -0.072), (0.208, -0.092), (0.184, -0.098), (0.184, -0.132), (0.206, -0.138), (0.212, -0.150)]
    bottom = [(0.212, -0.150), (0.212, -0.168)] + [(0.204, y) for y in np.linspace(-0.176, -0.432, 9)] + [(0.212, -0.440), (0.212, -0.462), (0.176, -0.492), (0.120, -0.512), (0.098, -0.540),
              (0.096, -0.606), (0.130, -0.622), (0.138, -0.640), (0.120, -0.654), (0.085, -0.656), (0.003, -0.640)]
    rows = [-1, -1, 1, 2, -1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, -1, -1, -1, 16, 17, 18, 19, 20, 21, -1, -1, -1, -1]
    turned(top, 112, groups=rows, step=4, closed=False, angle=25, kind=lambda s, k: 4 if k in (18, 27, 29) else 3 if k == 19 and s % 7 not in (0, 6) else 1 if k == 28 else 3 if k == 7 and s % 4 != 3 else 0)
    low = [-1, -1, *range(8), *([-1] * 12)]
    turned(bottom, 128, groups=[-1, *low][: len(bottom) - 1], step=4, closed=False, angle=25, cell=STORE, store=True, kind=lambda s, k: 3 if k == 11 and s % 8 not in (0, 7) else 0)
    for i in range(16):  # Rippen vor Lager und Hauptteil
        a = 2 * pi * (i + 0.5) / 16
        turned([(0.217, -0.170), (0.205, -0.170), (0.200, -0.440), (0.217, -0.440)], 3, 0, a - 0.012, a + 0.012, cell=STORE, angle=25)
        turned([(0.237, 0.108), (0.222, 0.118), (0.222, -0.075), (0.237, -0.066)], 3, 0, a - 0.014, a + 0.014, angle=25)
    for i in range(6):
        a = 2 * pi * i / 6
        turned([(0.214, 0.232), (0.180, 0.255), (0.070, 0.300), (0.070, 0.250), (0.200, 0.160), (0.214, 0.160)], 3, 0, a - 0.045, a + 0.045, angle=25)
        simple(modelle.box, -1, polar(0.145, 0.391, a + pi / 6), (0.030, 0.030, 0.026), 0, 0.004, Matrix.Rotation(a + pi / 6, 4, "Y"))
        simple(modelle.tube, -1, polar(0.120, 0.408, a), polar(0.128, 0.470, a), 0.0015, 4, 6, 0.0006)
    for r, y0, y1 in ((0.010, 0.485, 0.530), (0.0055, 0.525, 0.590), (0.0022, 0.585, 0.670)):
        simple(modelle.tube, NONE, (0, y0, 0), (0, y1, 0), r, 0, 10, r * 0.6)
    for y, r in ((0.530, 0.020), (0.560, 0.013)):
        turned([(r, y), (r, y + 0.004), (0.004, y + 0.005), (0.004, y - 0.001)], 24, cell=NONE)
    simple(modelle.ball, NONE, (0, 0.672, 0), 0.0040, 7, 6)


def bridges():
    side = lambda a: (cos(a), 0, -sin(a))
    for i in range(6):
        a = 2 * pi * i / 6
        # Brücke vom Wohnring zum Andockring
        r = np.linspace(LIVING + 0.10, DOCKING - 0.065, 21)
        beam([polar(x, 0, a) for x in r], [side(a)] * 21, [(0, 1, 0)] * 21, [(0.043, 0.026)] * 21, step=3)
        for x in np.linspace(LIVING + 0.125, DOCKING - 0.09, 5):
            beam([polar(x + d, 0, a) for d in (-0.010, -0.007, 0.007, 0.010)], [side(a)] * 4, [(0, 1, 0)] * 4, [(0.0425, 0.0255), (0.048, 0.031), (0.048, 0.031), (0.0425, 0.0255)], groups=[-1] * 10)
        for x in (-0.062, 0.062):  # Leitungen daneben
            s = np.array(side(a)) * x
            simple(modelle.tube, -1, tuple(np.array(polar(LIVING + 0.10, -0.012, a)) + s), tuple(np.array(polar(DOCKING - 0.06, -0.012, a)) + s), 0.0055, 4, 8)
        for x in np.linspace(LIVING + 0.16, DOCKING - 0.11, 4):
            simple(modelle.box, -1, polar(x, -0.010, a), (0.138, 0.010, 0.010), 4, 0.002, Matrix.Rotation(a, 4, "Y"))
        # Speiche vom Kern zum Wohnring, versetzt
        a += pi / 6
        r = np.linspace(0.20, LIVING - 0.10, 17)
        beam([polar(x, 0.004, a) for x in r], [side(a)] * 17, [(0, 1, 0)] * 17, [(0.062 - 0.012 * sin(pi * j / 16), 0.046 - 0.014 * sin(pi * j / 16)) for j in range(17)], step=4)
        for y0, y1 in ((0.150, 0.045), (-0.160, -0.040)):
            simple(modelle.tube, -1, polar(0.205, y0, a), polar(LIVING - 0.095, y1, a), 0.0060, 0, 8)


def arms():
    def line(points, count):
        """Weiche Linie durch Stützpunkte (Catmull-Rom)."""
        p = np.array([2 * np.array(points[0]) - points[1], *points, 2 * np.array(points[-1]) - points[-2]])
        out = []
        for u in np.linspace(0, len(points) - 1 - 1e-9, count):
            i, f = int(u), u - int(u)
            q = p[i:i + 4]
            out.append(0.5 * (2 * q[1] + (q[2] - q[0]) * f + (2 * q[0] - 5 * q[1] + 4 * q[2] - q[3]) * f * f + (3 * q[1] - q[0] - 3 * q[2] + q[3]) * f ** 3))
        return np.array(out)

    up = [(1.105, 0.02), (1.185, 0.16), (1.205, 0.34), (1.150, 0.52), (1.035, 0.67), (0.880, 0.780)]
    down = [(1.105, -0.02), (1.180, -0.14), (1.185, -0.29), (1.115, -0.44), (0.990, -0.56), (0.845, -0.640)]
    n = 61
    for i in range(6):
        a, points = 2 * pi * i / 6, line(down if i % 2 else up, n)
        side = (cos(a), 0, -sin(a))
        way = np.gradient(points, axis=0)
        way /= np.linalg.norm(way, axis=1)[:, None]
        at = [polar(r, y, a) for r, y in points]
        ups = [polar(-w[1], w[0], a) for w in way]
        t = np.linspace(0, 1, n)
        wide, thick = 0.074 - 0.040 * t ** 0.8, 0.060 - 0.032 * t ** 0.7
        size = list(zip(wide, thick))
        beam(at, [side] * n, ups, size, step=3)
        for j in range(3, n - 3, 6):  # Spanten
            c, w = np.array(at[j]), np.array(polar(*way[j], a)) * (0.010 if j % 4 == 1 else 0.006)
            b, h = size[j]
            beam([tuple(c + w * d) for d in (-1.4, -1, 1, 1.4)], [side] * 4, [ups[j]] * 4, [(b * 0.985, h * 0.985), (b + 0.005, h + 0.005), (b + 0.005, h + 0.005), (b * 0.985, h * 0.985)], groups=[-1] * 10)
        spin = Matrix.Rotation(a, 4, "Y")
        turn = 1 if not i % 2 else -1
        # Fuß auf dem Andockring
        simple(modelle.box, -1, polar(DOCKING, 0.0, a), (0.250, 0.124, 0.176), 0, 0.016, spin)
        simple(modelle.box, -1, polar(DOCKING + 0.012, 0.070 * turn, a), (0.180, 0.030, 0.140), 0, 0.010, spin)
        simple(modelle.box, -1, polar(DOCKING - 0.040, -0.066 * turn, a), (0.120, 0.016, 0.070), 4, 0.005, spin)
        for x in (-0.09, 0.09):
            simple(modelle.box, -1, polar(DOCKING + 0.086, 0, a + x), (0.036, 0.060, 0.016), 3, 0.003, Matrix.Rotation(a + x, 4, "Y"))
        # Leiste auf dem Rücken des Arms
        for j in range(6, n - 4, 6):
            c, u, w = np.array(at[j]), np.array(ups[j]), np.array(polar(*way[j], a))
            tilt = Matrix((side, tuple(u), tuple(w))).transposed().to_4x4()
            for f in (1, -1):
                for x in (-0.38, 0, 0.38):
                    simple(modelle.box, -1, tuple(c + u * f * size[j][1] + np.array(side) * x * size[j][0]), (size[j][0] * 0.30, 0.0024, 0.044), 4 if x else 3, 0, tilt)
        # Kopf mit Andockstelle
        c, w, u, s = np.array(at[-1]), np.array(polar(*way[-1], a)), np.array(ups[-1]), np.array(side)
        frame = Matrix((s, u, w)).transposed().to_4x4()
        head = lambda x, y, z, size, kind, bevel: simple(modelle.box, -1, tuple(c + s * x + u * y + w * z), size, kind, bevel, frame)
        head(0, 0, 0.008, (0.104, 0.082, 0.062), 0, 0.010)
        head(0, 0, 0.044, (0.074, 0.056, 0.020), 4, 0.006)
        head(0, 0, 0.056, (0.044, 0.030, 0.006), 3, 0.002)
        for x in (-0.043, 0.043):
            head(x, 0, 0.056, (0.012, 0.032, 0.052), 0, 0.003)
            simple(modelle.ball, -1, tuple(c + s * x + u * 0.044 + w * 0.008), 0.0036, 7, 5)


def hold():
    """Frachtgitter unter dem Kern: Darin liegen die Originale."""
    for i in range(12):
        t = 2 * pi * i / 12
        a, m, b = polar(0.104, -0.650, t), polar(0.160, -0.775, t), polar(0.142, -0.905, t)
        simple(modelle.tube, NONE, a, m, 0.0030, 0, 6)
        simple(modelle.tube, NONE, m, b, 0.0030, 0, 6)
    for r, y, thick in ((0.160, -0.775, 0.0050), (0.142, -0.905, 0.0062)):
        ring = [(thick * cos(t), y + thick * sin(t)) for t in np.linspace(0, 2 * pi, 10, endpoint=False)]
        turned(ring, 96, r, cell=NONE, angle=60, kind=lambda s, k: 3 if k in (9, 0) and s % 8 in (3, 4) else 0)
    for i in range(3):
        a = pi * i / 3
        simple(modelle.tube, NONE, polar(0.142, -0.905, a), polar(-0.142, -0.905, a), 0.0024, 4, 6)
    simple(modelle.ball, NONE, (0, -0.912, 0), 0.0045, 7, 6)


# --- Plätze ------------------------------------------------------------------------------------------------------------------
def brain_places():
    """Plätze des Gehirns auf einer halben Scheibe je Hälfte: innen, was zur Mitte zeigt, außen die Seite. Um die Hälfte herum
    läuft es von unten über vorn, oben und hinten wieder nach unten, das wird der halbe Kreis der Station."""
    rows = np.array([r[:3] for r in json.loads((ROOT / "thebrain" / "plaetze.json").read_text(encoding="utf-8"))["plaetze"]])
    d = (rows - np.median(rows, axis=0)) / rows.std(axis=0)
    way = (np.arctan2(d[:, 1], d[:, 2]) + pi / 2) % (2 * pi) / 2  # 0 bis pi
    side = d[:, 0] / np.linalg.norm(d, axis=1)
    rank, turn = np.argsort(np.argsort(side)) / len(rows), np.argsort(np.argsort(way)) / len(rows) * pi
    turn = 0.5 * turn + 0.5 * way
    return np.sqrt(rank + 0.02), turn


def match(p):
    """Zellen der Station (Orte p) an die Plätze des Gehirns verteilen, Ergebnis: Zelle je Platz (Nummer wie in layout.py)."""
    r, a = np.hypot(p[:, 0], p[:, 2]), np.arctan2(p[:, 0], p[:, 2])
    level = r + 0.55 * np.clip(np.abs(p[:, 1]) - 0.06, 0, None) * (r > 0.8) - 0.15 * np.clip(p[:, 1], 0, None) * (r < 0.3)
    rank = np.sqrt(np.argsort(np.argsort(level)) / len(p) + 0.02)
    rho, turn = brain_places()
    out = np.zeros(2 * len(rho), int)
    right = a >= 0
    # beide Hälften gleich viele Zellen
    for half, own in ((0, np.flatnonzero(right)), (1, np.flatnonzero(~right))):
        assert len(own) >= len(rho), (half, len(own), len(rho))
        t = np.abs(a[own])
        x, y = rank[own] * np.sin(t), rank[own] * np.cos(t)
        cost = (x[:, None] - rho * np.sin(turn)) ** 2 + (y[:, None] - rho * np.cos(turn)) ** 2
        c, s = linear_sum_assignment(cost)
        out[2 * s + half] = own[c]
    return out


# --- Ausgabe -----------------------------------------------------------------------------------------------------------------
def finish():
    middle, facing, size = np.zeros((cells, 3)), np.zeros((cells, 3)), np.zeros(cells)
    for v, f, _, _, ids in solids:
        for q, c in zip(f, ids):
            if 0 <= c < STORE:
                cross = np.cross(v[q[2]] - v[q[0]], v[q[3 % len(q)]] - v[q[1]]) / 2
                area = np.linalg.norm(cross)
                middle[c] += v[list(q)].mean(0) * area
                facing[c] += cross
                size[c] += area
    middle /= size[:, None]
    facing /= np.linalg.norm(facing, axis=1)[:, None]
    whole_v, whole_f, base = [], [], 0
    for v, f, *_ in solids:
        whole_v += [tuple(p) for p in v]
        whole_f += [tuple(base + i for i in q) for q in f]
        base += len(v)
    tree = BVHTree.FromPolygons(whole_v, whole_f, all_triangles=False)
    # Zellen, auf denen etwas anderes steht (Kuppeln, Füße der Arme), bekommen keinen Platz. Plätze sitzen auf der Haut
    owner, free = [c for *_, ids in solids for c in ids], np.zeros(cells, bool)
    for c in range(cells):
        n = Vector(facing[c])
        spot, _, face, _ = tree.ray_cast(Vector(middle[c]) + n * 0.012, -n, 0.03)
        if spot is not None and owner[face] == c:
            middle[c] = spot
            free[c] = tree.ray_cast(spot + n * 0.0015, n, 0.03)[0] is None
    store = np.array(stores)
    pages = np.setdiff1d(np.flatnonzero(free), store)
    print(cells, "Zellen,", len(pages), "frei für Seiten,", len(store), "im Lager")
    chosen = pages[match(middle[pages])]
    count = len(chosen)
    R = np.random.default_rng(5)
    held = store[R.permutation(len(store))[:248]]
    seat = np.full(cells, -1)
    seat[chosen] = np.arange(count)
    seat[store] = STORE
    near = cKDTree(middle[chosen])
    left = np.flatnonzero(seat < 0)
    seat[left] = near.query(middle[left])[1]

    rays = []
    for i in range(64):
        y, a = 1 - (i + 0.5) / 64, i * 2.39996
        rays.append(Vector((cos(a) * (1 - y * y) ** 0.5, sin(a) * (1 - y * y) ** 0.5, y)))
    total, reach = sum(r.z for r in rays), 0.34
    P, N, K, S, fields, tris, known = [], [], [], [], [], [], {}
    for number, (v, f, kinds, angle, ids) in enumerate(solids):
        limit = cos(radians(angle))
        cross = [np.cross(v[q[len(q) // 2]] - v[q[0]], v[q[-1]] - v[q[1]]) for q in f]
        normal = [c / (np.linalg.norm(c) or 1) for c in cross]
        around = [[] for _ in v]
        for i, q in enumerate(f):
            for k in q:
                around[k].append(i)
        loose = [i for i, c in enumerate(ids) if c < 0]
        if loose:
            where = near.query(np.mean([v[list(f[i])].mean(0) for i in loose], axis=0) if len(f) < 200 else [v[list(f[i])].mean(0) for i in loose])[1]
        spots = dict(zip(loose, np.broadcast_to(where, len(loose)))) if loose else {}
        for i, q in enumerate(f):
            c = ids[i]
            place = int(spots[i]) if c < 0 else c if c >= STORE else int(seat[c])
            corners = []
            for k in q:
                n = sum((cross[j] for j in around[k] if normal[j] @ normal[i] >= limit), np.zeros(3))
                n = n / (np.linalg.norm(n) or 1)
                key = (number, k, kinds[i], place, *np.round(n, 2))
                if key not in known:
                    known[key] = len(P)
                    P.append(v[k]); N.append(n); K.append(kinds[i]); S.append(place); fields.append([])
                fields[known[key]].append(v[list(q)].mean(0))
                corners.append(known[key])
            tris += [(corners[0], corners[j], corners[j + 1]) for j in range(1, len(corners) - 1)]
    shade, sky, seen = [], [], {}
    for p, n, others in zip(P, N, fields):
        p = p * 0.7 + np.mean(others, axis=0) * 0.3  # etwas ins Feld hinein: Ecken stecken oft im Nachbarteil
        key = (*np.round(p, 4), *np.round(n, 2))
        if key not in seen:
            nn = Vector(n)
            turn, open_, way, start = nn.to_track_quat("Z", "Y").to_matrix(), 0.0, Vector((0, 0, 0)), Vector(p) + nn * 0.0022
            for ray in rays:
                d = turn @ ray
                hit = tree.ray_cast(start, d, reach)
                f = 1 if hit[0] is None else min(1, hit[3] / reach) ** 0.7
                open_ += ray.z * f
                way += d * f
            seen[key] = (open_ / total, way.normalized() if way.length > 1e-6 else nn)
        shade.append(seen[key][0])
        sky.append(seen[key][1])
    print(len(P), "Punkte", len(tris), "Dreiecke, Reichweite", np.abs(np.array(P)).max(0))
    places = [(middle[c], facing[c]) for c in (*chosen, *held)]
    return dict(p=np.array(P), n=np.array(N), k=np.array(K), s=np.array(S), t=np.array(tris), shade=np.array(shade), sky=np.array([tuple(d) for d in sky]), places=places,
                tree=tree, near=lambda p: int(near.query(p)[1]) if p[1] > -0.17 or np.hypot(p[0], p[2]) > 0.3 else STORE)


def small(values, kind):
    steps = np.diff(np.asarray(values).astype(kind), prepend=np.zeros(1, kind)).astype(kind)
    return steps.view(np.uint8).reshape(len(steps), -1).T.tobytes()


def write(target, m):
    """Spalte für Spalte und als Unterschied zum Vorgänger, erst alle unteren, dann alle oberen Bytes: So packt es sich klein."""
    order, fresh = np.full(len(m["p"]), -1), []  # Punkte in der Reihenfolge, in der die Dreiecke sie brauchen
    for v in m["t"].ravel():
        if order[v] < 0:
            order[v] = len(fresh)
            fresh.append(v)
    p, n, sky = np.round(m["p"][fresh] / SCALE * 32767), modelle.oct8(m["n"][fresh]), modelle.oct8(m["sky"][fresh])
    columns = [small(p[:, c], "<i2") for c in range(3)] + [small(m["s"][fresh], "<u2")]
    columns += [small(x, "u1") for x in (n[:, 0], n[:, 1], sky[:, 0], sky[:, 1], np.round(m["shade"][fresh] * 255), m["k"][fresh])]
    places = np.array([(*(a / SCALE), *b) for a, b in m["places"]])
    data = b"".join(columns) + small(order[m["t"]].ravel(), "<u4") + small(np.round(places * 32767).T.ravel(), "<i2")
    (target / "station.bin.gz").write_bytes(gzip.compress(data, 9, mtime=0))
    (target / "station.json").write_text(json.dumps(dict(points=len(fresh), indices=int(m["t"].size), places=len(places), scale=SCALE)), encoding="utf-8")


if __name__ == "__main__":
    for build in (docking_ring, living_ring, core, bridges, arms, hold):
        build()
        sections += [build.__name__] * (len(solids) - len(sections))
    station, target = finish(), Path(sys.argv[1])
    write(target, station)
    placed = bauteile.verteilen(solids, sections, station["tree"], station["near"])
    bauteile.write(target, bauteile.models(), placed, SCALE, small)
