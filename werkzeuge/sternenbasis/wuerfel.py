"""Baut die Kacheln für das Würfelschiff: Maschinen, Schächte, Rohre und Platten, aus denen die App seine Außenseiten zusammensetzt.

    python wuerfel.py ZIELORDNER      (braucht bpy, das ist Blender als Python-Paket)

wuerfel.bin.gz   Formen wie in modelle.py beschrieben
wuerfel.json     Verzeichnis der Formen, je Kachel fein und grob, dazu ihre Kantenlänge in Feldern
Eigener Entwurf. Ein Feld hat die Kantenlänge 1, y zeigt nach außen, der Boden liegt bei 0. Wie das Schiff aus Blöcken
besteht und welche Kachel wo liegt, entscheidet web/wuerfel.js.
Stoffe wie in bauteile.py: 0 Platte, 3 Glut, 4 dunkel, 7 Blinklicht, 9 Bronze, 10 blankes Metall.
"""
import gzip
import json
import random
import sys
from math import cos, pi, sin
from multiprocessing import get_context
from pathlib import Path

import bauteile
import modelle
import numpy as np
from bauteile import DARK, HULL, METAL, PAINT, WARM, BLINK, ball, block, lathe, outward, pipe, rod

GAP = 0.010  # Fuge zwischen zwei Teilen


def fine():
    return bauteile.fine


# --- Flächen aufteilen ------------------------------------------------------------------------------------------------------
def cells(R, x, z, w, d, least, share=0.25):
    """Ein Rechteck immer weiter teilen, unregelmäßig. Liefert (x, z, Breite, Tiefe) der Mitten."""
    if max(w, d) < least * 2 or (max(w, d) < least * 4 and R.random() < share):
        return [(x, z, w - GAP, d - GAP)]
    t = R.choice((0.28, 0.36, 0.5, 0.5, 0.64, 0.72))
    if w > d * R.uniform(0.8, 1.25):
        return cells(R, x - w / 2 + w * t / 2, z, w * t, d, least, share) + cells(R, x + w / 2 - w * (1 - t) / 2, z, w * (1 - t), d, least, share)
    return cells(R, x, z - d / 2 + d * t / 2, w, d * t, least, share) + cells(R, x, z + d / 2 - d * (1 - t) / 2, w, d * (1 - t), least, share)


def shell(x, y, z, w, h, d, kind=HULL):
    block(x, y, z, w, h, d, kind, min(0.012, w * 0.16, d * 0.16, h * 0.4))


def ribs(R, x, y, z, w, h, d, kind=METAL):
    """Kühlrippen quer über ein Feld"""
    along, n = w > d, 3
    long, wide = (w, d) if along else (d, w)
    n = max(3, int(long / 0.022)) if fine() else max(2, int(long / 0.07))
    for i in range(n):
        s = (i + 0.5) / n * long - long / 2
        t = long / n * 0.5
        block(x + (s if along else 0), y, z + (0 if along else s), t if along else wide, h, wide if along else t, kind)


def studs(R, x, y, z, w, d):
    """Reihen kleiner Klötze, wie Anschlüsse"""
    a, b = max(2, int(w / 0.036)), max(2, int(d / 0.036))
    if not fine():
        return
    for i in range(a):
        for k in range(b):
            if R.random() < 0.82:
                block(x - w / 2 + (i + 0.5) * w / a, y, z - d / 2 + (k + 0.5) * d / b, w / a * 0.55, R.choice((0.006, 0.010, 0.014)), d / b * 0.55, R.choice((METAL, DARK, HULL)))


def fitted(R, x, z, w, d, high, base=0.0):
    """Ein Feld füllen: Platte, Stufe, Rippen, Anschlüsse, Schlitz mit Glut oder ein liegender Behälter"""
    r, small = R.random(), min(w, d)
    spare = random.Random(R.random())  # die feine Fassung würfelt mehr: Danach soll die grobe trotzdem gleich weitergehen
    if high < 0.012:
        return
    if r < 0.30 or small < 0.05:
        shell(x, base, z, w, high, d, HULL if r < 0.24 else PAINT)
        if fine() and small > 0.05:
            if spare.random() < 0.55:
                block(x, base + high, z, w * 0.62, 0.005, d * 0.62, spare.choice((DARK, METAL, HULL)), 0.002)
            for sx in (-1, 1):
                for sz in (-1, 1):
                    block(x + sx * w * 0.42, base + high, z + sz * d * 0.42, 0.010, 0.004, 0.010, DARK)
    elif r < 0.50:
        shell(x, base, z, w, high * 0.6, d)
        shell(x + w * 0.08, base + high * 0.6, z - d * 0.06, w * 0.66, high * 0.4, d * 0.7, spare.choice((HULL, DARK, PAINT)))
        studs(spare, x + w * 0.08, base + high, z - d * 0.06, w * 0.5, d * 0.5)
    elif r < 0.63:
        shell(x, base, z, w, high * 0.45, d, DARK)
        ribs(spare, x, base + high * 0.45, z, w * 0.88, high * 0.55, d * 0.88)
    elif r < 0.76:
        shell(x, base, z, w, high * 0.8, d)
        studs(spare, x, base + high * 0.8, z, w * 0.84, d * 0.84)
    elif r < 0.88:
        along = w > d
        shell(x, base, z, w, high * 0.72, d, HULL)
        for s in ((-1, 1) if fine() else (0,)):
            o = s * small * 0.2
            block(x + (0 if along else o), base + high * 0.72, z + (o if along else 0), w * 0.8 if along else small * 0.13, 0.003, small * 0.13 if along else d * 0.8, WARM)
        if fine():
            block(x, base + high * 0.72, z, w * 0.86 if along else small * 0.16, high * 0.28, small * 0.16 if along else d * 0.86, DARK)
    else:
        along, q = w > d, small * 0.36
        shell(x, base, z, w, high * 0.3, d, DARK)
        a, b = ((x - w * 0.42, base + high * 0.3 + q * 0.8, z), (x + w * 0.42, base + high * 0.3 + q * 0.8, z)) if along else ((x, base + high * 0.3 + q * 0.8, z - d * 0.42), (x, base + high * 0.3 + q * 0.8, z + d * 0.42))
        rod(a, b, q, METAL, 14)
        for t in ((0.12, 0.38, 0.62, 0.88) if fine() else ()):
            c = [p + (o - p) * t for p, o in zip(a, b)]
            e = [p + (o - p) * (t + 0.05 / max(w, d) * 0.4) for p, o in zip(a, b)]
            rod(c, e, q * 1.1, DARK, 14)


def heights(R, low=0.03, high=0.16):
    return low + (high - low) * R.random() ** 1.6


# --- Kacheln -----------------------------------------------------------------------------------------------------------------
def platten(R):
    for x, z, w, d in cells(R, 0, 0, 1, 1, 0.11):
        fitted(R, x, z, w, d, heights(R))


def dicht(R):
    for x, z, w, d in cells(R, 0, 0, 1, 1, 0.065, 0.12):
        fitted(R, x, z, w, d, heights(R, 0.02, 0.13))


def leitungen(R):
    """Ein Bündel Rohre läuft quer durch, mit Schellen und einem Knick"""
    for x, z, w, d in cells(R, 0, -0.36, 1, 0.28, 0.09) + cells(R, 0, 0.38, 1, 0.24, 0.09):
        fitted(R, x, z, w, d, heights(R, 0.05, 0.16))
    block(0, 0, 0.02, 1, 0.016, 0.47, DARK)
    turn = R.uniform(-0.12, 0.12)
    for i in range(6):
        z, r = -0.165 + i * 0.075, R.choice((0.018, 0.024, 0.031))
        if not fine() and i % 2:
            continue
        y = 0.022 + r + (0.045 if i in (2, 3) else 0)
        shift = turn if i > 2 else 0
        pipe([(-0.5, y, z), (-0.14 + i * 0.03, y, z), (-0.02 + i * 0.03, y, z + shift * 0.5), (0.5, y, z + shift * 0.5)], r if fine() else r * 1.5, R.choice((METAL, METAL, PAINT, DARK)), 10)
    for x in (-0.38, 0.06, 0.34):
        block(x, 0, 0.02, 0.035, 0.115, 0.46, HULL, 0.008)
        block(x, 0.115, 0.02, 0.020, 0.010, 0.38, DARK)


def schacht(R):
    """Tiefer Schacht mit Glut am Grund, darüber Streben"""
    for x, z, w, d in cells(R, 0, -0.42, 1, 0.16, 0.08) + cells(R, 0, 0.42, 1, 0.16, 0.08) + cells(R, -0.42, 0, 0.16, 0.68, 0.08) + cells(R, 0.42, 0, 0.16, 0.68, 0.08):
        fitted(R, x, z, w, d, heights(R, 0.09, 0.20))
    block(0, 0, 0, 0.66, 0.004, 0.66, WARM)
    n = 7 if fine() else 3
    for i in range(n):
        s = (i + 0.5) / n * 0.66 - 0.33
        block(s, 0.004, 0, 0.66 / n * 0.62, 0.045, 0.66, DARK)
    for i in range(3):
        s = (i - 1) * 0.22
        block(0, 0.05, s, 0.68, 0.05, 0.05, HULL, 0.010)
    for s in (-1, 1):
        block(s * 0.17, 0.10, 0, 0.055, 0.045, 0.68, METAL, 0.010)
        for z in ((-0.24, 0.0, 0.24) if fine() else ()):
            block(s * 0.17, 0.145, z, 0.075, 0.018, 0.075, HULL, 0.006)


def rad(R):
    """Runde Öffnung mit Schaufeln"""
    for sx in (-1, 1):
        for sz in (-1, 1):
            fitted(R, sx * 0.41, sz * 0.41, 0.17, 0.17, heights(R, 0.06, 0.16))
    block(0, 0, 0, 1, 0.020, 1, HULL)
    lathe([(0.47, 0.02), (0.47, 0.085), (0.45, 0.10), (0.41, 0.10), (0.395, 0.085), (0.39, 0.03), (0.02, 0.022)], n=48, kind=[HULL, HULL, METAL, HULL, DARK, WARM], close=True, low=14)
    lathe([(0.13, 0.02), (0.13, 0.09), (0.11, 0.115), (0.06, 0.12), (0.05, 0.10), (0.001, 0.10)], n=32, kind=[METAL, HULL, HULL, DARK, WARM], close=True, low=10)
    n = 18 if fine() else 9
    for i in range(n):
        a = 2 * pi * i / n
        block(0.255 * sin(a), 0.022, 0.255 * cos(a), 0.034 if fine() else 0.07, 0.052, 0.275, METAL if i % 3 else PAINT, 0.004, a + 0.10)
    for i in range(12 if fine() else 0):
        a = 2 * pi * i / 12
        block(0.43 * sin(a), 0.10, 0.43 * cos(a), 0.030, 0.014, 0.026, DARK, 0.003, a)


def behaelter(R):
    """Liegender Tank mit Bändern und Zuleitungen"""
    for x, z, w, d in cells(R, 0, -0.41, 1, 0.18, 0.08) + cells(R, 0, 0.41, 1, 0.18, 0.08):
        fitted(R, x, z, w, d, heights(R, 0.05, 0.17))
    block(0, 0, 0, 1, 0.018, 0.64, DARK)
    for z, r in ((-0.15, 0.105), (0.13, 0.085)):
        rod((-0.45, 0.03 + r, z), (0.45, 0.03 + r, z), r, HULL if z < 0 else PAINT, 24)
        for x in np.linspace(-0.40, 0.40, 7 if fine() else 3):
            rod((x - 0.012, 0.03 + r, z), (x + 0.012, 0.03 + r, z), r * 1.06, METAL, 24)
        for x in ((-0.27, 0.0, 0.27) if fine() else ()):
            block(x, 0.03 + 2 * r - 0.006, z, 0.09, 0.022, 0.05, DARK, 0.005)
            pipe([(x, 0.05 + 2 * r, z), (x, 0.065 + 2 * r, z), (x + 0.05, 0.065 + 2 * r, z + 0.09), (x + 0.05, 0.02, z + 0.13)], 0.009, METAL, 8)


def rippen(R):
    side = 1 if R.random() < 0.5 else -1
    for x, z, w, d in cells(R, side * 0.32, 0, 0.36, 1, 0.09):
        fitted(R, x, z, w, d, heights(R, 0.05, 0.18))
    block(-side * 0.18, 0, 0, 0.62, 0.025, 0.98, DARK)
    n = 22 if fine() else 7
    for i in range(n):
        z = (i + 0.5) / n * 0.96 - 0.48
        block(-side * 0.18, 0.02, z, 0.56, 0.105 + 0.03 * (i % 4 == 0), 0.96 / n * 0.42, METAL if i % 4 else HULL)
    for s in (-1, 1):
        rod((-side * 0.18 + s * 0.16, 0.14, -0.49), (-side * 0.18 + s * 0.16, 0.14, 0.49), 0.016, PAINT, 8)


def tuerme(R):
    """Gruppe niedriger Türme und Masten"""
    for x, z, w, d in cells(R, 0, 0, 1, 1, 0.13, 0.3):
        high = heights(R, 0.03, 0.12)
        fitted(R, x, z, w, d, high)
        if R.random() < 0.5 and min(w, d) > 0.1:
            up, spin = R.uniform(0.06, 0.13), R.random()
            shell(x, high, z, min(w, 0.14) * 0.55, up, min(d, 0.14) * 0.55, DARK if spin < 0.5 else HULL)
            if fine():
                block(x, high + up, z, 0.03, 0.02, 0.03, METAL, 0.004)
                if spin < 0.35:
                    rod((x, high + up, z), (x, high + up + 0.08, z), 0.004, METAL, 5, 0.0015)
                elif spin < 0.55:
                    ball(x, high + up + 0.022, z, 0.008, BLINK, 6)


def waben(R):
    """Sechseckige Zellen, manche glimmen"""
    block(0, 0, 0, 1, 0.012, 1, DARK)
    r = 0.105
    for row in range(-3, 4):
        for col in range(-4, 5):
            x, z = (col + (row % 2) * 0.5) * r * 1.79, row * r * 1.55
            if abs(x) > 0.42 or abs(z) > 0.43:
                continue
            high, inner = R.uniform(0.05, 0.12), R.random()
            lathe([(r, 0.012), (r, high), (r * 0.94, high + 0.008), (r * 0.74, high + 0.008), (r * 0.70, high), (r * 0.70, 0.035), (0.001, 0.035)], x, z, 6,
                  [HULL, HULL, METAL, DARK, DARK, WARM if inner < 0.28 else DARK], y=0, close=True, low=6, angle=20)
            if fine() and inner >= 0.28:
                lathe([(r * 0.42, 0.03), (r * 0.42, high * 0.8), (r * 0.30, high * 0.9), (0.001, high * 0.9)], x, z, 6, [METAL, PAINT, METAL], close=True, angle=20)
    for s in (-1, 1):
        for x, z, w, d in cells(R, s * 0.47, 0, 0.06, 1, 0.05):
            shell(x, 0, z, w, heights(R, 0.05, 0.13), d)


# Große Kacheln, 2 × 2 Felder: Sie brechen das Raster
def werk(R):
    for x, z, w, d in cells(R, 0, 0, 2, 2, 0.16, 0.2):
        high = heights(R, 0.03, 0.19)
        fitted(R, x, z, w, d, high)
        if w > 0.3 and d > 0.3:
            for a, b, c, e in cells(R, x, z, w * 0.72, d * 0.72, 0.07):
                fitted(R, a, b, c, e, heights(R, 0.02, 0.06), high * 0.8)


def graben(R):
    """Breiter Graben mit Glut, Brücken und Leitungen an den Wänden"""
    for x, z, w, d in cells(R, -0.70, 0, 0.60, 2, 0.12) + cells(R, 0.70, 0, 0.60, 2, 0.12):
        fitted(R, x, z, w, d, heights(R, 0.12, 0.22))
    block(0, 0, 0, 0.16, 0.004, 2, WARM)
    for s in (-1, 1):
        block(s * 0.17, 0, 0, 0.15, 0.022, 2, DARK)
        pipe([(s * 0.30, 0.05, -1), (s * 0.30, 0.05, 1)], 0.028, METAL, 10)
        pipe([(s * 0.345, 0.125, -1), (s * 0.345, 0.125, 1)], 0.018, PAINT, 8)
        for z in np.linspace(-0.92, 0.92, 24 if fine() else 6):
            block(s * 0.17, 0.022, z, 0.13, 0.018, 0.045, METAL if s > 0 else HULL)
    for i in range(6):
        z = -0.84 + i * 0.335 + R.uniform(-0.05, 0.05)
        block(0, 0.10, z, 0.86, 0.050, 0.075, HULL, 0.014)
        if fine():
            block(0, 0.15, z, 0.60, 0.012, 0.030, DARK)
            for x in (-0.24, 0, 0.24):
                block(x, 0.15, z, 0.04, 0.026, 0.055, METAL, 0.006)
            for s in (-1, 1):
                rod((s * 0.08, 0.10, z), (s * 0.20, 0.02, z), 0.010, METAL, 6)


def turbine(R):
    for sx in (-1, 1):
        for sz in (-1, 1):
            for x, z, w, d in cells(R, sx * 0.80, sz * 0.80, 0.40, 0.40, 0.09):
                fitted(R, x, z, w, d, heights(R, 0.05, 0.18))
    block(0, 0, 0, 2, 0.022, 2, HULL)
    lathe([(0.95, 0.02), (0.95, 0.10), (0.92, 0.13), (0.86, 0.13), (0.84, 0.11), (0.835, 0.045), (0.60, 0.04), (0.595, 0.10), (0.56, 0.12), (0.50, 0.12), (0.48, 0.10), (0.475, 0.04), (0.02, 0.03)], n=72,
          kind=[HULL, HULL, METAL, HULL, DARK, DARK, HULL, METAL, HULL, HULL, DARK, WARM], close=True, low=20)
    n = 40 if fine() else 14
    for i in range(n):
        a = 2 * pi * i / n
        block(0.717 * sin(a), 0.04, 0.717 * cos(a), 0.05 if fine() else 0.14, 0.03 + 0.03 * (i % 5 == 0), 0.20, METAL if i % 5 else PAINT, 0.004, a)
    n = 11
    for i in range(n):
        a = 2 * pi * i / n
        block(0.30 * sin(a), 0.03, 0.30 * cos(a), 0.10, 0.060, 0.36, HULL, 0.016, a + 0.22)
        if fine():
            block(0.33 * sin(a), 0.09, 0.33 * cos(a), 0.035, 0.012, 0.22, DARK, 0.003, a + 0.22)
    lathe([(0.17, 0.03), (0.17, 0.13), (0.14, 0.16), (0.09, 0.17), (0.08, 0.14), (0.001, 0.14)], n=36, kind=[METAL, HULL, HULL, DARK, WARM], close=True, low=12)
    for i in range(6):
        a = 2 * pi * (i + 0.5) / 6
        block(0.89 * sin(a), 0.10, 0.89 * cos(a), 0.16, 0.07, 0.15, DARK, 0.016, a)


def gitterwerk(R):
    """Offenes Tragwerk über der Glut"""
    for x, z, w, d in cells(R, 0, -0.88, 2, 0.24, 0.10) + cells(R, 0, 0.88, 2, 0.24, 0.10) + cells(R, -0.88, 0, 0.24, 1.52, 0.10) + cells(R, 0.88, 0, 0.24, 1.52, 0.10):
        fitted(R, x, z, w, d, heights(R, 0.12, 0.22))
    for x, z, w, d in cells(R, 0, 0, 1.5, 1.5, 0.13, 0.3):
        if R.random() < 0.55:
            fitted(R, x, z, w, d, heights(R, 0.02, 0.07))
        else:
            block(x, 0, z, w * 0.8, 0.004, d * 0.8, WARM)
    for i in range(4):
        s = -0.57 + i * 0.38
        block(s, 0.12, 0, 0.055, 0.055, 1.54, HULL, 0.012)
        block(0, 0.085, s, 1.54, 0.045, 0.045, METAL, 0.010)
    for i in range(3):
        for k in range(3):
            x, z = -0.38 + i * 0.38, -0.38 + k * 0.38
            if (i + k) % 2 or not fine():
                continue
            for s in (-1, 1):
                rod((x - 0.17, 0.14, z - 0.17 * s), (x + 0.17, 0.14, z + 0.17 * s), 0.013, METAL, 6)
            lathe([(0.05, 0.12), (0.05, 0.165), (0.035, 0.175), (0.001, 0.175)], x, z, 14, HULL, y=0.0001, close=True)


def kante(R):
    """Ein Feld lange Kante, die zwei Seiten eines Blocks fasst. Läuft mit x, die Ecke zeigt nach +y und +z."""
    s = 0.095
    rows = [[(x, y, z) for y, z in ((-s, -s), (s * 0.95, -s), (s * 0.95, s * 0.45), (s * 0.45, s * 0.95), (-s, s * 0.95))] for x in (-0.5, 0.5)]
    modelle.rings(rows, HULL, close=(True, True), angle=20)
    for i in range(5 if fine() else 0):
        x = -0.4 + i * 0.2
        w = R.choice((0.08, 0.11, 0.14))
        block(x, s * 0.95, -0.02, w, 0.010, 0.105, R.choice((DARK, METAL, HULL)), 0.004)
        modelle.box((x, -0.02, s * 0.95), (w, 0.105, 0.020), R.choice((DARK, METAL, HULL)), 0.004)
        modelle.box((x + 0.1, s * 0.71, s * 0.71), (0.020, 0.044, 0.044), METAL, 0.004)
    modelle.box((0, s * 0.72, s * 0.72), (0.30, 0.010, 0.010), WARM)


def ecke(R):
    s = 0.112
    modelle.box((0, 0, 0), (2 * s, 2 * s, 2 * s), HULL, 0.03)
    if fine():
        for a, b, c in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            modelle.box((a * s, b * s, c * s), (0.02 if a else 0.12, 0.02 if b else 0.12, 0.02 if c else 0.12), DARK, 0.008)
            modelle.box((a * (s + 0.008), b * (s + 0.008), c * (s + 0.008)), (0.02 if a else 0.055, 0.02 if b else 0.055, 0.02 if c else 0.055), METAL, 0.008)


def boden(R):
    part = [(-0.5, 0, -0.5), (-0.5, 0, 0.5), (0.5, 0, 0.5), (0.5, 0, -0.5)]
    modelle.part(part, [(0, 1, 2, 3)], DARK)


TILES = {"platten-a": (platten, 1), "platten-b": (platten, 1), "dicht-a": (dicht, 1), "dicht-b": (dicht, 1), "leitungen": (leitungen, 1), "schacht": (schacht, 1), "rad": (rad, 1), "behaelter": (behaelter, 1),
         "rippen": (rippen, 1), "tuerme": (tuerme, 1), "waben": (waben, 1), "werk-a": (werk, 2), "werk-b": (werk, 2), "graben": (graben, 2), "turbine": (turbine, 2), "gitterwerk": (gitterwerk, 2),
         "kante": (kante, 1), "ecke": (ecke, 1), "boden": (boden, 1)}


def built(job):
    name, bauteile.fine = job
    build, size = TILES[name]
    modelle.parts.clear()
    build(random.Random(name))
    if name != "boden":
        modelle.parts[:] = [outward(*p) for p in modelle.parts if p[1]]
    return modelle.finish(name + ("" if bauteile.fine else "-grob"), 1.3 if size == 2 else 0.8, 0.22, ground=name not in ("kante", "ecke", "boden"))


if __name__ == "__main__":
    target = Path(sys.argv[1])
    with get_context("fork").Pool() as pool:
        shapes = pool.map(built, [(name, f) for name in TILES for f in (True, False)], chunksize=1)
    head, points, indices = modelle.packed(shapes)
    head["felder"] = {name: size for name, (_, size) in TILES.items()}
    (target / "wuerfel.bin.gz").write_bytes(gzip.compress(points + indices, 9, mtime=0))
    (target / "wuerfel.json").write_text(json.dumps(head), encoding="utf-8")
    print(head["points"], "Punkte", head["indices"] // 3, "Dreiecke", (target / "wuerfel.bin.gz").stat().st_size, "Byte")
