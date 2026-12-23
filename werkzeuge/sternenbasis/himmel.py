"""Rechnet, was am Himmel der Sternenbasis steht.

    python himmel.py ZIELORDNER        (braucht numpy, numba, pillow)

nebel.webp        ferner Nebel mit Staubbahnen, rundum (Länge × Breite)
mond.webp         ein Mond mit Kratern
ringplanet.webp   ein Gasriese mit Ringen: links die Farbe, rechts die Deckung
Helligkeit steht wie beim Planeten als Wurzel im Bild.
"""
import sys
from math import cos, pi, sin, sqrt
from pathlib import Path

import numpy as np
from numba import njit, prange

from planet import FAST, fbm, noise, ridge, save, step


@njit(parallel=True, **FAST)
def nebula(w, h):
    out = np.zeros((h, w, 3))
    for j in prange(h):
        for i in range(w):
            a, b = (i + 0.5) / w * 2 * pi, pi / 2 - (j + 0.5) / h * pi
            x, y, z = cos(b) * cos(a), sin(b), cos(b) * sin(a)
            # Band der Milchstraße, schräg über den Himmel
            band = 0.42 * x + 0.80 * y - 0.43 * z + 0.10 * fbm(x * 2, y * 2, z * 2, 4, 0.5)
            glow = np.exp(-(band / 0.20) ** 2)
            wx, wy, wz = fbm(x * 2.4 + 4, y * 2.4, z * 2.4, 5, 0.55), fbm(x * 2.4, y * 2.4 + 8, z * 2.4, 5, 0.55), fbm(x * 2.4, y * 2.4, z * 2.4 + 2, 5, 0.55)
            gas = max(0.0, fbm(x * 2.6 + wx * 1.1, y * 2.6 + wy * 1.1, z * 2.6 + wz * 1.1, 9, 0.56) + 0.10 + 0.25 * glow)
            veil = ridge(x * 4 + wx * 1.4, y * 4 + wy * 1.4, z * 4 + wz * 1.4, 8)
            dust = step(0.10, 0.62, fbm(x * 5 + wx * 1.6, y * 5 + wy * 1.6, z * 5 + 3 + wz * 1.6, 9, 0.60) + 0.42 * glow * step(0.13, 0.0, abs(band)))
            warm = step(-0.25, 0.35, fbm(x * 1.6 + 5, y * 1.6, z * 1.6, 4, 0.5))
            bright = (0.006 + 0.050 * gas ** 1.7 * (0.35 + 1.5 * veil) + 0.022 * glow) * (1 - 0.86 * dust)
            for c in range(3):
                out[j, i, c] = bright * ((0.34, 0.62, 1.0)[c] * (1 - warm) + (1.0, 0.60, 0.50)[c] * warm) + dust * gas * 0.006 * (1.0, 0.55, 0.32)[c]
    return out


@njit(**FAST)
def craters(x, y, z, scale, seed):
    """Krater einer Größe: Rand hoch, Boden tief."""
    x, y, z = x * scale + seed, y * scale, z * scale
    i, j, k, h = np.floor(x), np.floor(y), np.floor(z), 0.0
    for a in range(-1, 2):
        for b in range(-1, 2):
            for c in range(-1, 2):
                p, q, r = i + a, j + b, k + c
                s = sin(p * 127.1 + q * 311.7 + r * 74.7) * 43758.5453
                s -= np.floor(s)
                if s > 0.55:
                    continue
                t, u, v = (s * 91.7) % 1.0, (s * 463.1) % 1.0, (s * 1291.3) % 1.0
                size = 0.18 + 0.32 * (s * 7.3 % 1.0) ** 2
                d = sqrt((x - p - t) ** 2 + (y - q - u) ** 2 + (z - r - v) ** 2) / size
                if d < 1.7:
                    bowl = min(1.0, d * d) - 1
                    h += size * (0.55 * max(bowl, -0.72) + 0.24 * np.exp(-((d - 1) / 0.2) ** 2))
    return h / scale


@njit(**FAST)
def moon_height(x, y, z):
    h = 0.05 * fbm(x * 3, y * 3, z * 3, 9, 0.52)
    for o, s in enumerate((2.2, 4.1, 7.7, 14.3, 27.0, 52.0, 99.0)):
        h += craters(x, y, z, s, 13.0 * o + 5) * 0.62
    return h


@njit(parallel=True, **FAST)
def moon(size, sun):
    out = np.zeros((size, size, 3))
    for j in prange(size):
        for i in range(size):
            x, y = (i + 0.5) / size * 2.04 - 1.02, 1.02 - (j + 0.5) / size * 2.04
            r2 = min(x * x + y * y, 0.9995)
            if x * x + y * y > 1.03:
                continue
            z, e = sqrt(1 - r2), 0.0016
            h = moon_height(x, y, z)
            g = np.array([(moon_height(x + e, y, z) - h) / e, (moon_height(x, y + e, z) - h) / e, (moon_height(x, y, z + e) - h) / e])
            n = np.array([x - g[0], y - g[1], z - g[2]])
            n /= sqrt((n * n).sum())
            sea = step(0.02, 0.32, fbm(x * 1.5 + 2, y * 1.5, z * 1.5 + 6, 5, 0.5))
            grey = 0.36 * (1 - 0.48 * sea) * (1 + 0.25 * fbm(x * 9, y * 9, z * 9, 6, 0.6))
            lit = max(0.0, (n * sun).sum()) * step(-0.05, 0.10, x * sun[0] + y * sun[1] + z * sun[2]) * 3.6 + 0.010
            for c in range(3):
                out[j, i, c] = grey * lit * (1.0, 0.95, 0.88)[c]
    return out


@njit(parallel=True, **FAST)
def ringed(w, h, sun, tilt, roll):
    color, cover = np.zeros((h, w, 3)), np.zeros((h, w, 3))
    ct, st, cr, sr = cos(tilt), sin(tilt), cos(roll), sin(roll)
    axis = np.array([0.0, ct, st])
    R, AA = 0.42, 3
    for j in prange(h):
        for i in range(w):
            for q in range(AA * AA):
                px, py = ((i + (q % AA + 0.5) / AA) / w * 2 - 1) * w / h, 1 - (j + (q // AA + 0.5) / AA) / h * 2
                px, py = px * cr + py * sr, -px * sr + py * cr
                s = np.array([sun[0] * cr + sun[1] * sr, -sun[0] * sr + sun[1] * cr, sun[2]])
                r2, col, a = px * px + py * py, np.zeros(3), 0.0
                if r2 < R * R:
                    n = np.array([px, py, sqrt(R * R - r2)]) / R
                    lat = (n * axis).sum()
                    e1, e3 = n[0], n[2] * ct - n[1] * st
                    turb = 0.05 * fbm(e1 * 4, lat * 16, e3 * 4, 6, 0.55) + 0.016 * fbm(e1 * 14 + 3, lat * 40, e3 * 14, 5, 0.6)
                    v = lat + turb
                    bands = 0.5 + 0.5 * sin(v * 21 + 2.1 * sin(v * 9 + 1)) * (0.65 + 0.35 * noise(1.5, v * 26, 0.5))
                    ndl = (n * s).sum()
                    # Schatten der Ringe auf der Kugel
                    t = -lat / max(1e-6, (s * axis).sum()) if (s * axis).sum() > 0 else -1.0
                    shade = 1.0
                    if t > 0:
                        hit = n + s * t
                        d = sqrt((hit * hit).sum())
                        shade = 1 - 0.85 * ring(d)
                    lit = max(0.0, ndl) ** 0.9 * shade * 1.25 + 0.004
                    rim = (1 - n[2]) ** 3
                    for c in range(3):
                        col[c] = ((0.72, 0.52, 0.34)[c] * bands + (0.36, 0.23, 0.17)[c] * (1 - bands)) * lit * (1 - 0.55 * rim)
                    a = 1.0
                # Ringebene
                if abs(axis[2]) > 1e-4:
                    z = -(py * axis[1]) / axis[2]
                    d = sqrt(r2 + z * z) / R
                    o = ring(d)
                    front = z > 0 or r2 >= R * R
                    if o > 0 and front:
                        p = np.array([px, py, z]) / R
                        along = (p * s).sum()
                        off = sqrt(max(0.0, (p * p).sum() - along * along))
                        dark = 1.0 if along > 0 else step(0.97, 1.02, off)
                        grain = 0.8 + 0.35 * noise(d * 60, 0.3, 0.7)
                        for c in range(3):
                            col[c] = col[c] * (1 - o) + (0.66, 0.56, 0.45)[c] * grain * (0.72 * dark + 0.01) * o
                        a = a + (1 - a) * o
                color[j, i] += col / (AA * AA)
                cover[j, i] += a / (AA * AA)
    return color, cover


@njit(**FAST)
def ring(d):
    """Deckung der Ringe je nach Abstand zur Mitte (in Halbmessern der Kugel)."""
    if d < 1.28 or d > 2.24:
        return 0.0
    o = 0.25 * step(1.28, 1.40, d) + 0.62 * step(1.50, 1.56, d) - 0.80 * step(1.925, 1.935, d) * step(2.0, 1.99, d)
    return min(1.0, max(0.0, (o * step(2.24, 2.20, d)) * (0.80 + 0.45 * noise(d * 38, 1.5, 2.5) + 0.25 * noise(d * 140, 0.5, 0.5))))


if __name__ == "__main__":
    target = Path(sys.argv[1])
    unit = lambda v: np.array(v) / np.linalg.norm(v)
    save(target / "nebel.webp", nebula(4096, 2048) * 6, 80)
    save(target / "mond.webp", moon(1024, unit([0.62, 0.05, 0.36])), 90)
    color, cover = ringed(1400, 900, unit([-0.70, 0.42, 0.40]), 0.34, 0.36)
    save(target / "ringplanet.webp", np.concatenate([color, cover ** 2 * 1.6], 1), 90)
