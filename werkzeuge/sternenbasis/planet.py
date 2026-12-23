"""Rechnet den Planeten der Sternenbasis, wie man ihn aus dem Orbit sieht.

    python planet.py ZIELORDNER [Kantenlänge]       (braucht numpy, numba, pillow)

planet-<szene>.webp  Blick auf den Planeten: Mitte des Bilds = Planetenmitte, Rand = Horizont, gleiche Winkelschritte.
rand-<szene>.webp    Lufthülle über dem Horizont: quer der Winkel rund um den Planeten, hoch der Abstand zum Horizont.

Land, Wolken, Lichter und Luft sind gerechnet (Rauschen und Streuung des Sonnenlichts), nichts ist ein Foto.
Helligkeit steht als Wurzel im Bild: Licht = (Wert / 255)² · HELL.
"""
import sys
from math import asin, cos, exp, pi, sin, sqrt
from pathlib import Path

import numpy as np
from numba import njit, prange
from PIL import Image

HELL = 1.6
HALF = 42 * pi / 180          # halber Winkel, unter dem der Planet erscheint
FAR = 1 / sin(HALF)           # Abstand zur Mitte, der Planet hat Halbmesser 1
SCENES = {                    # Sonne: Winkel zur Planetenmitte, Richtung rund um sie herum; dazu Belichtung
    "nacht": dict(sun=62, turn=-62, light=9.0),
}
AIR, RAYLEIGH_H, MIE_H = 0.022, 0.0034, 0.0011  # Höhe der Lufthülle, Abnahme nach oben
RAYLEIGH = np.array([5.8, 13.5, 33.1]) * 6.371 * 0.40  # dickere, dafür dünnere Luft: Der Saum ist so breiter als bei der Erde
MIE = 1.7 * 6.371
table = np.random.default_rng(42).permutation(256).astype(np.int64)
P = np.concatenate([table, table])
FAST = dict(fastmath=True, cache=True)


@njit(inline="always", **FAST)
def grad(h, x, y, z):
    h &= 15
    u = x if h < 8 else y
    v = y if h < 4 else (x if h == 12 or h == 14 else z)
    return (u if h & 1 == 0 else -u) + (v if h & 2 == 0 else -v)


@njit(**FAST)
def noise(x, y, z):
    fx, fy, fz = np.floor(x), np.floor(y), np.floor(z)
    i, j, k = int(fx) & 255, int(fy) & 255, int(fz) & 255
    x, y, z = x - fx, y - fy, z - fz
    u, v, w = x * x * x * (x * (x * 6 - 15) + 10), y * y * y * (y * (y * 6 - 15) + 10), z * z * z * (z * (z * 6 - 15) + 10)
    a = P[i] + j
    aa, ab = P[a] + k, P[a + 1] + k
    b = P[i + 1] + j
    ba, bb = P[b] + k, P[b + 1] + k
    x00 = grad(P[aa], x, y, z) * (1 - u) + grad(P[ba], x - 1, y, z) * u
    x10 = grad(P[ab], x, y - 1, z) * (1 - u) + grad(P[bb], x - 1, y - 1, z) * u
    x01 = grad(P[aa + 1], x, y, z - 1) * (1 - u) + grad(P[ba + 1], x - 1, y, z - 1) * u
    x11 = grad(P[ab + 1], x, y - 1, z - 1) * (1 - u) + grad(P[bb + 1], x - 1, y - 1, z - 1) * u
    return (x00 * (1 - v) + x10 * v) * (1 - w) + (x01 * (1 - v) + x11 * v) * w


@njit(**FAST)
def fbm(x, y, z, octaves, gain):
    s, a = 0.0, 1.0
    for o in range(octaves):
        s += a * noise(x + 17.3 * o, y - 9.1 * o, z + 4.7 * o)
        a *= gain
        x, y, z = x * 2.03, y * 2.03, z * 2.03
    return s


@njit(**FAST)
def ridge(x, y, z, octaves):
    s, a, last = 0.0, 0.5, 1.0
    for o in range(octaves):
        n = 1 - abs(noise(x + 31.7 * o, y + 5.3 * o, z - 11.9 * o))
        n *= n
        s += a * n * last
        last = n
        a *= 0.5
        x, y, z = x * 2.07, y * 2.07, z * 2.07
    return s


@njit(inline="always", **FAST)
def step(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


@njit(**FAST)
def land(x, y, z, octaves):
    """Höhe über dem Meer, etwa -0,5 bis 0,8."""
    wx, wy, wz = fbm(x * 2.1 + 3, y * 2.1, z * 2.1, 4, 0.5), fbm(x * 2.1, y * 2.1 + 7, z * 2.1, 4, 0.5), fbm(x * 2.1, y * 2.1, z * 2.1 + 5, 4, 0.5)
    base = fbm(x * 1.7 + wx * 0.5 + 1.3, y * 1.7 + wy * 0.5, z * 1.7 + wz * 0.5 + 8.2, octaves, 0.53) + 0.03
    hills = ridge(x * 7 + wx, y * 7 + wy, z * 7 + wz, octaves - 2)
    return base + step(0.02, 0.3, base) * (hills - 0.35) * 0.55


@njit(**FAST)
def swirl(x, y, z, cx, cy, cz, size, force):
    """Dreht einen Ort um eine Achse: ein Wirbel im Wetter."""
    d = x * cx + y * cy + z * cz
    r2 = max(0.0, 2 - 2 * d) / (size * size)
    a = force * exp(-r2 * 1.6)
    c, s = cos(a), sin(a)
    kx, ky, kz = cy * z - cz * y, cz * x - cx * z, cx * y - cy * x
    return x * c + kx * s + cx * d * (1 - c), y * c + ky * s + cy * d * (1 - c), z * c + kz * s + cz * d * (1 - c)


@njit(**FAST)
def clouds(x, y, z, storms, octaves):
    """Dichte der Wolken, 0 bis etwa 1."""
    for i in range(storms.shape[0]):
        x, y, z = swirl(x, y, z, storms[i, 0], storms[i, 1], storms[i, 2], storms[i, 3], storms[i, 4])
    # Strömung: mehrfach verschieben, von groß nach klein. So ziehen sich die Wolken zu Bändern und Fäden.
    f, a = 1.6, 0.20
    for _ in range(4):
        x, y, z = (x + a * noise(y * f + 5.1, z * f, x * f), y + a * 0.6 * noise(z * f, x * f + 9.4, y * f), z + a * noise(x * f, y * f, z * f + 2.7))
        f, a = f * 2.1, a * 0.46
    wide = fbm(x * 2.6 + 4, y * 4.4, z * 2.6 + 1, 5, 0.58)
    fine = fbm(x * 13 + 2, y * 19, z * 13, octaves, 0.64)
    puff = 1 - abs(fbm(x * 46, y * 46 + 3, z * 46, max(1, octaves - 3), 0.60)) * 1.6
    cover = step(-0.10, 0.75, wide)
    return min(1.0, max(0.0, (cover * 0.95 + fine * 0.62 * (0.30 + cover) + (puff - 0.60) * 0.46 * (0.18 + cover) - 0.30) * 1.45))


@njit(**FAST)
def depth(r, mu, H, steps=24):
    """Luft auf dem Weg nach draußen (optische Tiefe). Trifft der Weg den Planeten, kommt kein Licht."""
    b = r * mu
    if mu < 0 and r * r * (1 - mu * mu) < 1:
        return 1e3
    end = -b + sqrt(max(0.0, b * b - r * r + (1 + AIR) ** 2))
    total = 0.0
    for i in range(steps):
        t = end * ((i + 0.5) / steps) ** 2
        w = end * (((i + 1) / steps) ** 2 - (i / steps) ** 2)
        total += w * exp(-(sqrt(r * r + t * t + 2 * b * t) - 1) / H)
    return total


@njit(parallel=True, **FAST)
def tables(rows, cols):
    out = np.empty((rows, cols, 2))
    for i in prange(rows):
        for j in range(cols):
            r, mu = 1 + AIR * i / (rows - 1) + 1e-6, -0.25 + 1.25 * j / (cols - 1)
            out[i, j, 0], out[i, j, 1] = depth(r, mu, RAYLEIGH_H), depth(r, mu, MIE_H)
    return out


@njit(inline="always", **FAST)
def look_up(T, r, mu, k):
    a, b = (r - 1) / AIR * (T.shape[0] - 1), (mu + 0.25) / 1.25 * (T.shape[1] - 1)
    a, b = min(max(a, 0.0), T.shape[0] - 1.001), min(max(b, 0.0), T.shape[1] - 1.001)
    i, j = int(a), int(b)
    u, v = a - i, b - j
    return (T[i, j, k] * (1 - v) + T[i, j + 1, k] * v) * (1 - u) + (T[i + 1, j, k] * (1 - v) + T[i + 1, j + 1, k] * v) * u


@njit(**FAST)
def air(o, d, start, end, sun, T, steps):
    """Streulicht auf dem Weg und was dahinter noch durchkommt."""
    out = np.zeros(6)
    r_, m_ = 0.0, 0.0
    cs = d[0] * sun[0] + d[1] * sun[1] + d[2] * sun[2]
    phase = 0.0597 * (1 + cs * cs)
    g = 0.76
    glare = 0.1194 * (1 - g * g) * (1 + cs * cs) / ((2 + g * g) * (1 + g * g - 2 * g * cs) ** 1.5)
    h = (end - start) / steps
    for i in range(steps):
        t = start + (i + 0.5) * h
        x, y, z = o[0] + d[0] * t, o[1] + d[1] * t, o[2] + d[2] * t
        r = sqrt(x * x + y * y + z * z)
        dr, dm = exp(-(r - 1) / RAYLEIGH_H) * h, exp(-(r - 1) / MIE_H) * h
        r_, m_ = r_ + dr * 0.5, m_ + dm * 0.5
        mu = (x * sun[0] + y * sun[1] + z * sun[2]) / r
        if mu > -0.25:
            a, b = look_up(T, r, mu, 0), look_up(T, r, mu, 1)
            for c in range(3):
                e = exp(-RAYLEIGH[c] * (r_ + a) - MIE * 1.1 * (m_ + b))
                out[c] += e * (RAYLEIGH[c] * phase * dr + MIE * glare * dm)
        r_, m_ = r_ + dr * 0.5, m_ + dm * 0.5
    for c in range(3):
        out[3 + c] = exp(-RAYLEIGH[c] * r_ - MIE * 1.1 * m_)
    return out


@njit(**FAST)
def surface(n, view, sun, storms, T, light):
    """Farbe des Bodens samt Wolken, noch ohne die Luft davor."""
    x, y, z = n
    h = land(x, y, z, 11)
    e = 0.0011
    # Gefälle für das Licht auf den Bergen
    ax, az = (-z, x) if abs(y) < 0.98 else (1.0, 0.0)
    l = sqrt(ax * ax + az * az)
    ax, az = ax / l, az / l
    bx, by, bz = y * az, z * ax - x * az, -y * ax
    dry = h > 0.0
    nx, ny, nz = x, y, z
    if dry:
        ga = (land(x + ax * e, y, z + az * e, 11) - h) / e * 0.02
        gb = (land(x + bx * e, y + by * e, z + bz * e, 11) - h) / e * 0.02
        nx, ny, nz = x - ax * ga - bx * gb, y - by * gb, z - az * ga - bz * gb
        l = sqrt(nx * nx + ny * ny + nz * nz)
        nx, ny, nz = nx / l, ny / l, nz / l
    mu = x * sun[0] + y * sun[1] + z * sun[2]
    beam = np.zeros(3)
    if mu > -0.03:
        a, b = look_up(T, 1.0, max(mu, 0.002), 0), look_up(T, 1.0, max(mu, 0.002), 1)
        for c in range(3):
            beam[c] = exp(-RAYLEIGH[c] * a - MIE * 1.1 * b) * light * step(-0.03, 0.03, mu)
    sky = light * 0.055 * step(-0.12, 0.35, mu)
    # Bewuchs, Wüste, Fels, Schnee
    lat = abs(y + 0.08 * noise(x * 3, y * 3, z * 3))
    wet = fbm(x * 3.2 + 9, y * 3.2, z * 3.2, 5, 0.55) + 0.12 - 0.5 * step(0.10, 0.28, lat) * step(0.55, 0.36, lat)
    grain = fbm(x * 60, y * 60, z * 60, 5, 0.6)
    col = np.zeros(3)
    if dry:
        g = step(-0.12, 0.2, wet + grain * 0.10)
        rock = step(0.30, 0.55, h + grain * 0.05)
        snow = step(0.50, 0.68, h + 0.6 * step(0.6, 0.95, lat) + grain * 0.05)
        for c in range(3):
            v = (0.33, 0.235, 0.135)[c] * (1 - g) + (0.045, 0.075, 0.028)[c] * g
            v = v * (1 - rock) + (0.21, 0.175, 0.145)[c] * rock
            v = v * (1 + 0.45 * grain) * (1 - 0.35 * step(0.0, 0.02, 0.02 - h) * 0)
            col[c] = v * (1 - snow) + (0.78, 0.81, 0.86)[c] * snow
    else:
        shelf = step(-0.055, 0.0, h + grain * 0.006)
        ice = step(0.86, 0.95, lat + grain * 0.03)
        for c in range(3):
            col[c] = (0.004, 0.014, 0.034)[c] * (1 - shelf) + (0.016, 0.085, 0.094)[c] * shelf
            col[c] = col[c] * (1 - ice) + 0.75 * ice
    dens = clouds(x, y, z, storms, 8)
    # Schatten der Wolken auf dem Boden und der Wolken aufeinander
    off = 0.0045 / max(mu, 0.16)
    tx, ty, tz = sun[0] - x * mu, sun[1] - y * mu, sun[2] - z * mu
    sx, sy, sz = x + tx * off, y + ty * off, z + tz * off
    l = 1 / sqrt(sx * sx + sy * sy + sz * sz)
    shadow = clouds(sx * l, sy * l, sz * l, storms, 6)
    self_ = 0.0
    if dens > 0.01:
        for q in range(1, 5):
            o = 0.0016 * q * q * 0.5 / max(mu, 0.22)
            sx, sy, sz = x + tx * o, y + ty * o, z + tz * o
            l = 1 / sqrt(sx * sx + sy * sy + sz * sz)
            self_ += max(0.0, clouds(sx * l, sy * l, sz * l, storms, 7) - dens * 0.9) * (0.9 / q)
    ndl = max(0.0, nx * sun[0] + ny * sun[1] + nz * sun[2])
    # Spiegelung der Sonne im Meer
    glint = 0.0
    if not dry:
        hx, hy, hz = sun[0] - view[0], sun[1] - view[1], sun[2] - view[2]
        l = sqrt(hx * hx + hy * hy + hz * hz)
        q = max(0.0, (x * hx + y * hy + z * hz) / l)
        glint = (q ** 140 * 1.1 + q ** 18 * 0.05) * (1 + 0.7 * noise(x * 90, y * 90, z * 90))
    # Lichter der Städte: Ballungen an Küsten und in Ebenen, dazwischen feine Straßen
    town = 0.0
    if dry and h < 0.42 and lat < 0.85:
        crowd = step(0.02, 0.42, fbm(x * 6 + 3, y * 6, z * 6 + 1, 5, 0.6) + 0.55 * step(0.10, 0.0, h) + 0.10)
        centre = max(0.0, noise(x * 58, y * 58, z * 58) * 1.6 + 0.02) ** 2.6
        spots = max(0.0, noise(x * 330 + 7, y * 330, z * 330) + 0.16) ** 2
        spark = min(3.2, (max(0.0, noise(x * 610, y * 610 + 1, z * 610)) * 2.3) ** 3.2)  # einzelne Lichtpunkte
        road = max(0.0, 1 - abs(noise(x * 34 + 4, y * 34, z * 34)) * 34) + 0.6 * max(0.0, 1 - abs(noise(x * 75, y * 75, z * 75 + 2)) * 28)
        town = crowd * (centre * (0.10 + 0.8 * spots) * (0.5 + 2.6 * spark) * 2.6 + crowd * (spots * 0.9 * spark + road * (0.05 + 0.45 * spark)))
    night = step(0.05, -0.10, mu)
    thick = 1 - exp(-dens * 3.4)
    out = np.zeros(3)
    for c in range(3):
        ground = col[c] * (ndl * beam[c] * (1 - 0.72 * shadow) + sky * (0.55, 0.8, 1.25)[c]) + glint * beam[c] * (1 - shadow)
        ground += town * night * (1.0, 0.60, 0.26)[c] * 0.85
        white = 0.88 * ((max(0.0, mu) * 0.82 + 0.10 * step(-0.06, 0.1, mu)) * beam[c] * exp(-self_ * 2.6) + sky * (0.75, 0.9, 1.15)[c])
        white += (0.016, 0.023, 0.036)[c] * night * (0.35 + 0.65 * dens) * exp(-self_ * 0.8) + town * night * (0.5, 0.29, 0.13)[c] * 0.5 * (1 - thick)
        ground += (col[c] * 0.030 + 0.0012) * (0.7, 1.0, 1.7)[c] * night * (0.6 + 1.6 * max(0.0, nx * 0.3 + ny * 0.7 - nz * 0.65))
        out[c] = ground * (1 - thick) + white * thick
    return out


@njit(parallel=True, **FAST)
def disc(size, sun, storms, T, light, spin):
    out = np.zeros((size, size, 3))
    o = np.array([0.0, 0.0, -FAR])
    for j in prange(size):
        for i in range(size):
            u, v = (i + 0.5) / size * 2 - 1, 1 - (j + 0.5) / size * 2
            r = sqrt(u * u + v * v)
            if r > 1.004:
                continue
            a = min(r, 0.99985) * HALF
            s = sin(a) / max(r, 1e-9)
            d = np.array([u * s, v * s, cos(a)])
            b = o[2] * d[2]
            t = -b - sqrt(max(0.0, b * b - (FAR * FAR - 1)))
            n = np.array([d[0] * t, d[1] * t, o[2] + d[2] * t])
            m = np.array([spin[0, 0] * n[0] + spin[0, 1] * n[1] + spin[0, 2] * n[2], spin[1, 0] * n[0] + spin[1, 1] * n[1] + spin[1, 2] * n[2],
                          spin[2, 0] * n[0] + spin[2, 1] * n[1] + spin[2, 2] * n[2]])
            ms = np.array([spin[0, 0] * sun[0] + spin[0, 1] * sun[1] + spin[0, 2] * sun[2], spin[1, 0] * sun[0] + spin[1, 1] * sun[1] + spin[1, 2] * sun[2],
                           spin[2, 0] * sun[0] + spin[2, 1] * sun[1] + spin[2, 2] * sun[2]])
            md = np.array([spin[0, 0] * d[0] + spin[0, 1] * d[1] + spin[0, 2] * d[2], spin[1, 0] * d[0] + spin[1, 1] * d[1] + spin[1, 2] * d[2],
                           spin[2, 0] * d[0] + spin[2, 1] * d[1] + spin[2, 2] * d[2]])
            c = surface(m, md, ms, storms, T, light)
            R = 1 + AIR
            start = -b - sqrt(max(0.0, b * b - (FAR * FAR - R * R)))
            fog = air(o, d, start, t, sun, T, 14)
            for k in range(3):
                out[j, i, k] = c[k] * fog[3 + k] + fog[k] * light * 1.15
    return out


@njit(parallel=True, **FAST)
def limb(cols, rows, high, sun, T, light):
    """Lufthülle über dem Horizont. Zeile 0 liegt genau am Horizont."""
    out = np.zeros((rows, cols, 3))
    o = np.array([0.0, 0.0, -FAR])
    for i in prange(cols):
        w = (i + 0.5) / cols * 2 * pi
        for j in range(rows):
            a = HALF + high * ((j + 0.25) / rows) ** 1.6
            d = np.array([cos(w) * sin(a), sin(w) * sin(a), cos(a)])
            b, R = o[2] * d[2], 1 + AIR
            q = b * b - (FAR * FAR - R * R)
            if q <= 0:
                continue
            fog = air(o, d, -b - sqrt(q), -b + sqrt(q), sun, T, 40)
            for k in range(3):
                out[j, i, k] = fog[k] * light * 1.15
    return out


def turned(a, b, c):
    ca, sa, cb, sb, cc, sc = cos(a), sin(a), cos(b), sin(b), cos(c), sin(c)
    return np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]]) @ np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]]) @ np.array([[cc, -sc, 0], [sc, cc, 0], [0, 0, 1]])


def save(path, light, quality=92):
    data = np.sqrt(np.clip(light / HELL, 0, 1)) * 255
    dither = np.random.default_rng(1).random(data.shape) - 0.5
    Image.fromarray(np.clip(data + 0.5 + dither * 0.8, 0, 255).astype(np.uint8)).save(path, quality=quality, method=6)


if __name__ == "__main__":
    target, size, names = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 4096, sys.argv[3:] or list(SCENES)
    T, spin = tables(48, 512), turned(0.55, 2.35, 0.3)
    axis = lambda a, b: [cos(a) * cos(b), sin(a), cos(a) * sin(b)]
    front = spin @ np.array([0, 0, -1.0])
    storms = np.array([[*(front + np.array(p)) / np.linalg.norm(front + np.array(p)), s, f] for p, s, f in
                       [((0.34, 0.16, 0.10), 0.085, 3.4), ((-0.30, -0.34, 0.2), 0.10, -3.2), ((0.05, 0.62, -0.3), 0.13, 2.2), ((-0.55, 0.25, -0.1), 0.12, 2.4), ((0.42, -0.55, 0.3), 0.09, -3.0)]])
    for name in names:
        s = SCENES[name]
        a, w = s["sun"] * pi / 180, s["turn"] * pi / 180
        sun = np.array([sin(a) * cos(w), sin(a) * sin(w), cos(a)])
        save(target / f"planet-{name}.webp", disc(size, sun, storms, T, s["light"], spin))
        save(target / f"rand-{name}.webp", limb(1024, 64, 0.03, sun, T, s["light"]), 95)
