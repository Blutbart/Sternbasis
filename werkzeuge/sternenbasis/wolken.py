"""Rechnet das Wolkenmeer für die helle Fassung der Sternenbasis: die Station schwebt über den Wolken.

    python wolken.py ZIELORDNER [Kantenlänge]        (braucht numpy, numba, pillow)

planet-tag.webp  Blick nach unten: Mitte des Bilds = senkrecht unten, Rand = REACH Grad davon, gleiche Winkelschritte
rand-tag.webp    Himmel darüber: quer die Richtung, hoch der Winkel über dem Rand
Die Wolken sind ein Raum voller Dichte, durch den jeder Strahl schrittweise läuft, mit Licht und Schatten der Sonne.
"""
import sys
from math import cos, exp, pi, sin, sqrt
from pathlib import Path

import numpy as np
from numba import njit, prange

from planet import FAST, fbm, noise, save, step

REACH = 97 * pi / 180   # so weit reicht das Bild, etwas über den Horizont
EYE = 3.1               # Höhe des Auges über dem Boden der Wolken
TOP = 2.45              # höher reicht keine Wolke
ROUND = 900.0           # Halbmesser der Welt in diesem Maß
SUN = (33 * pi / 180, 118 * pi / 180)  # Höhe und Richtung in der Bildebene


@njit(**FAST)
def billow(x, y, z, octaves):
    s, a = 0.0, 1.0
    for o in range(octaves):
        s += a * abs(noise(x + 13.1 * o, y + 7.7 * o, z - 3.3 * o))
        a *= 0.5
        x, y, z = x * 2.1, y * 2.1, z * 2.1
    return s


@njit(**FAST)
def crown(x, z):
    """Höhe der Wolkendecke an diesem Ort, grob."""
    wide = fbm(x * 0.085 + 3.3, 0.5, z * 0.085, 3, 0.5)
    lump = billow(x * 0.33, 1.7, z * 0.33, 3)
    tower = step(0.16, 0.62, fbm(x * 0.17 + 20, 3.1, z * 0.17, 3, 0.5)) * step(4.0, 9.0, sqrt(x * x + z * z))
    high = 0.30 + 0.80 * wide + 0.95 * lump + 1.25 * tower * (0.45 + lump)
    return high if high < 1.35 else 1.35 + 0.70 * (1 - exp(-(high - 1.35) / 0.70))  # Türme laufen rund aus


@njit(**FAST)
def density(x, y, z, octaves):
    if y < 0 or y > TOP:
        return 0.0
    base = crown(x, z) - y
    if base < -0.05:
        return 0.0
    puff = billow(x * 1.25, y * 1.45, z * 1.25, octaves) - 0.42
    d = base + puff * 0.62 * min(1.0, 0.35 + y)
    return min(1.0, max(0.0, d * 3.2))


@njit(**FAST)
def sky(dx, dy, dz, sun):
    """Himmelsfarbe: oben kräftiger, am Horizont hell."""
    up = max(0.0, dy)
    c = max(0.0, dx * sun[0] + dy * sun[1] + dz * sun[2])
    out = np.zeros(3)
    fade = exp(-up * 8.0)
    for k in range(3):
        out[k] = (0.105, 0.265, 0.60)[k] * (1 - fade) + (0.56, 0.71, 0.88)[k] * fade + (1.0, 0.93, 0.80)[k] * (0.10 * c ** 6 + 0.22 * c ** 60)
    return out


@njit(parallel=True, **FAST)
def look(size, sun, steps):
    out = np.zeros((size, size, 3))
    for j in prange(size):
        for i in range(size):
            u, v = (i + 0.5) / size * 2 - 1, 1 - (j + 0.5) / size * 2
            r = sqrt(u * u + v * v)
            if r > 1.004:
                continue
            a = min(r, 1.0) * REACH
            s = sin(a) / max(r, 1e-9)
            dx, dy, dz = u * s, -cos(a), v * s
            back = sky(dx, dy, dz, sun)
            # Weg durch die Schicht. Die Welt ist gewölbt: Höhe = y + (x² + z²) / 2 ROUND
            flat = dx * dx + dz * dz
            A, B = flat / (2 * ROUND), dy
            def_ = B * B - 4 * A * (EYE - TOP)
            if def_ <= 0 or (dy >= 0 and A < 1e-12):
                out[j, i] = back
                continue
            t0 = (EYE - TOP) * 2 / (-B + sqrt(def_)) if B < 0 else -1.0
            if t0 < 0:
                out[j, i] = back
                continue
            low = B * B - 4 * A * EYE
            t1 = EYE * 2 / (-B + sqrt(low)) if low > 0 else (-B + sqrt(def_)) / (2 * A)
            t1 = min(t1, t0 + 60)
            light, clear, mean = np.zeros(3), 1.0, 0.0
            cs = dx * sun[0] + dy * sun[1] + dz * sun[2]
            phase = 0.72 + 0.75 * max(0.0, cs) ** 5 + 0.10 * cs
            t = t0 + (noise(u * 911.3, v * 733.7, 0.5) * 0.5 + 0.5) * 0.03
            for _ in range(steps):
                if t > t1 or clear < 0.012:
                    break
                x, z = dx * t, dz * t
                y = EYE + dy * t + flat * t * t / (2 * ROUND)
                gap = crown(x, z) - y
                if gap < -0.42:  # noch weit über der Decke: größere Schritte
                    t += max(0.02, -gap * 0.45) * (1 + 0.02 * t)
                    continue
                h = 0.022 * (1 + t * 0.085)
                d = density(x, y, z, 6 if t < 9 else 5 if t < 20 else 4)
                if d > 0.004:
                    shade, w = 0.0, 0.05
                    for q in range(5):
                        shade += density(x + sun[0] * w, y + sun[1] * w, z + sun[2] * w, 3) * w * 0.62
                        w *= 1.95
                    beam = 0.72 * exp(-shade * 5.2) + 0.28 * exp(-shade * 1.3)
                    edge = 1 - 0.42 * exp(-d * 4.5)
                    high = min(1.0, max(0.0, y / 1.7))
                    part = 1 - exp(-d * h * 17)
                    far = 1 - exp(-t * 0.026)
                    for k in range(3):
                        c = (1.0, 0.955, 0.89)[k] * beam * phase * edge * 1.42 + (0.40, 0.50, 0.63)[k] * (0.25 + 0.75 * high) * 0.52
                        light[k] += clear * part * (c * (1 - far) + back[k] * far)
                    clear *= 1 - part
                t += h
            for k in range(3):
                out[j, i, k] = light[k] + clear * back[k]
    return out


@njit(parallel=True, **FAST)
def dome(cols, rows, sun):
    out = np.zeros((rows, cols, 3))
    for i in prange(cols):
        w = (i + 0.5) / cols * 2 * pi
        for j in range(rows):
            a = REACH + (pi - REACH) * ((j + 0.25) / rows) ** 1.6
            out[j, i] = sky(sin(a) * cos(w), -cos(a), sin(a) * sin(w), sun)
    return out


if __name__ == "__main__":
    target, size = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 4096
    e, w = SUN
    sun = np.array([cos(e) * cos(w), sin(e), cos(e) * sin(w)])
    save(target / "planet-tag.webp", look(size, sun, 420), 90)
    save(target / "rand-tag.webp", dome(1024, 64, sun), 95)
