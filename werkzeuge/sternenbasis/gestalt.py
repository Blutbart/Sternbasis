"""Baut die Lichtgestalt, die durch die Reise führt. Eigener Entwurf: ein ruhiges Gesicht, erzählende Hände, ein Gewand, das nach unten in Licht zerfließt.

    python gestalt.py ZIELORDNER      (braucht bpy, das ist Blender als Python-Paket)

gestalt.bin.gz   je Punkt 20 Byte: Ort (3 × int16, mal scale), 2 frei, Normale (3 × int8), Auflösung (uint8: 0 fest, 255 fort), vier Knochen (uint8), vier Gewichte (uint8)
gestalt.json     Zahl der Punkte und Dreiecke, scale und die Knochen: Name, Elternteil, Gelenk (m)
Gebaut wird in Metern: y nach oben, das Gesicht schaut nach +z. Arme und Hände hängen an Knochen, bewegt werden sie in gestalt.js.

Die Form ist eine Abstandsfunktion: Körperteile sind Ellipsoide und Kegel, die weich ineinander übergehen. Daraus wird ein Netz, das dort fein ist,
wo es gekrümmt ist, und die Normalen kommen genau aus der Funktion.
"""
import gzip
import json
import sys
from pathlib import Path

import bpy
import numpy as np

HEAD = np.array([0, 1.62, 0.0])
A = np.array
SIDES = (1, -1)
SHOULDER, ELBOW, WRIST = A([0.178, 1.405, -0.012]), A([0.352, 1.175, -0.006]), A([0.510, 0.965, 0.040])  # links; rechts gespiegelt
ARM = (WRIST - ELBOW) / np.linalg.norm(WRIST - ELBOW)
PALM = A([0.0, 0.0, 1.0]) - ARM * ARM[2]
PALM /= np.linalg.norm(PALM)          # dorthin schaut die Handfläche
ACROSS = np.cross(PALM, ARM)          # quer über die Hand, zum Daumen
if ACROSS[0] > 0:
    ACROSS = -ACROSS


def hand(along, across, up):
    return WRIST + ARM * along + ACROSS * across + PALM * up


# Finger: Grundgelenk quer, Länge der drei Glieder, Dicke. Sie sind leicht gekrümmt.
FINGERS = {"zeige": (0.030, (0.043, 0.027, 0.021), 0.0088), "mittel": (0.010, (0.047, 0.030, 0.022), 0.0092), "ring": (-0.010, (0.043, 0.028, 0.021), 0.0086), "klein": (-0.029, (0.034, 0.021, 0.018), 0.0075)}


def finger(name):
    across, parts, thick = FINGERS[name]
    at, bend, chain = hand(0.094 - abs(across - 0.008) * 0.25, across, 0.0), 0.10, []
    spread = (across - 0.002) * 4.6
    for i, part in enumerate(parts):
        bend += (0.10, 0.20, 0.16)[i]
        way = ARM * np.cos(bend) + PALM * np.sin(bend) + ACROSS * spread
        to = at + way / np.linalg.norm(way) * part
        chain.append((at, to, thick * (1 - 0.10 * i), thick * (1 - 0.10 * (i + 1))))
        at = to
    return chain


THUMB = [(hand(0.022, 0.026, 0.006), hand(0.056, 0.052, 0.018), 0.0135, 0.0112), (hand(0.056, 0.052, 0.018), hand(0.088, 0.064, 0.026), 0.0110, 0.0098), (hand(0.088, 0.064, 0.026), hand(0.114, 0.068, 0.034), 0.0098, 0.0080)]


# --- Abstandsfunktion -----------------------------------------------------------------------------------------------------------
def length(v):
    return np.sqrt(np.einsum("...i,...i", v, v))


def egg(p, c, r):
    q = (p - A(c)) / A(r)
    k = length(q)
    return k * (k - 1) / np.maximum(length(q / A(r)), 1e-6)


def cone(p, a, b, ra, rb):
    a, b = A(a), A(b)
    t = np.clip((p - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)
    return length(p - a - t[:, None] * (b - a)) - (ra + (rb - ra) * t)


def join(d, e, k):
    h = np.maximum(k - np.abs(d - e), 0) / k
    return np.minimum(d, e) - h * h * h * k / 6


def cut(d, e, k):
    return -join(-d, e, k)


def line(x, wide):
    """Weiche Rille oder Kante um x = 0"""
    return np.exp(-(x / wide) ** 2)


def ramp(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def mirrored(p):
    return p * A([-1, 1, 1])


def only(where, work, p, *more):
    """Rechnet ein Körperteil nur dort, wo es sein kann. Anderswo ist es weit weg."""
    out = np.full(len(p), 0.3)
    if where.any():
        out[where] = np.minimum(work(p[where], *more), 0.3)
    return out


def head_of(p):
    q, m = p - HEAD, None
    q = q * 1.0
    m = np.abs(q[:, 0])
    s = np.column_stack([m, q[:, 1], q[:, 2]])  # das Gesicht ist gespiegelt gleich
    d = egg(s, (0, 0.036, -0.014), (0.073, 0.090, 0.094))
    d = join(d, egg(s, (0, -0.034, 0.016), (0.052, 0.078, 0.066)), 0.045)
    d = join(d, egg(s, (0, -0.099, 0.054), (0.018, 0.013, 0.017)), 0.030)          # Kinn
    d = join(d, cone(s, (0.047, -0.052, -0.002), (0.016, -0.096, 0.046), 0.011, 0.009), 0.028)  # Kiefer
    d = join(d, egg(s, (0.042, -0.018, 0.049), (0.017, 0.010, 0.019)), 0.030)      # Wangenknochen
    d = join(d, cone(s, (0.008, 0.020, 0.0745), (0.043, 0.026, 0.058), 0.0070, 0.0050), 0.018)  # Brauen
    d = cut(d, egg(s, (0.0315, 0.002, 0.0905), (0.0180, 0.0115, 0.0150)), 0.020)   # Augenhöhlen
    d = join(d, egg(s, (0.0315, 0.0005, 0.0600), (0.0165, 0.0125, 0.0155)), 0.005)  # geschlossene Lider
    lid = 0.0030 * ((s[:, 0] - 0.0315) / 0.016) ** 2                                # sie sind leicht nach unten gebogen
    eye = ramp(0.0185, 0.0130, np.abs(s[:, 0] - 0.0315)) * (s[:, 2] > 0.045)
    d += eye * (0.0026 * line(q[:, 1] + 0.0055 - lid, 0.0015) - 0.0010 * line(q[:, 1] + 0.0030 - lid, 0.0022) + 0.0017 * line(q[:, 1] - 0.0090 + lid * 1.6, 0.0018))  # Lidspalt, Lidrand, Lidfalte
    d = join(d, cone(s, (0, 0.016, 0.0790), (0, -0.0265, 0.0975), 0.0046, 0.0070), 0.014)        # Nase
    d = join(d, egg(s, (0.0088, -0.0295, 0.0860), (0.0058, 0.0050, 0.0080)), 0.006)
    d = cut(d, egg(s, (0.0052, -0.0355, 0.0920), (0.0030, 0.0026, 0.0045)), 0.003)
    d = join(d, egg(s, (0, -0.0605, 0.0700), (0.0290, 0.0160, 0.0140)), 0.018)       # Mundpartie
    bow = 0.0016 * np.cos(np.clip(s[:, 0] / 0.0075, 0, 1) * np.pi)
    d = join(d, egg(np.column_stack([s[:, 0], q[:, 1] + bow, q[:, 2]]), (0, -0.0562, 0.0790), (0.0225, 0.0050, 0.0085)), 0.0045)  # Lippen
    d = join(d, egg(s, (0, -0.0665, 0.0785), (0.0185, 0.0058, 0.0088)), 0.0045)
    d += 0.0036 * line(q[:, 1] + 0.0612 - 0.0032 * (s[:, 0] / 0.024) ** 2, 0.0017) * ramp(0.0265, 0.0200, s[:, 0]) * (s[:, 2] > 0.045)
    d = cut(d, cone(s, (0, -0.0405, 0.0935), (0, -0.0475, 0.0915), 0.0012, 0.0018), 0.006)
    # Ohren
    d = join(d, egg(s, (0.0725, 0.000, -0.014), (0.0070, 0.0240, 0.0150)), 0.008)
    d = cut(d, egg(s, (0.0800, 0.003, -0.011), (0.0050, 0.0150, 0.0085)), 0.006)
    return d


def hair_of(p):
    """Zurückgestrichen, die Enden heben sich ab wie Flammen im Wind"""
    q = p - HEAD
    s = np.column_stack([np.abs(q[:, 0]), q[:, 1], q[:, 2]])
    cap = egg(s, (0, 0.040, -0.020), (0.0805, 0.0955, 0.0985))
    front = (s @ A([0.0, 0.62, -0.78])) - 0.0155 + 0.30 * s[:, 0] * (s[:, 0] < 0.09)   # Haaransatz
    around = np.arctan2(q[:, 0], q[:, 1] - 0.02)
    cap = np.maximum(cap + 0.0016 * np.sin(around * 38 + 9 * q[:, 2]), -front * 0.8)
    d = cap
    rng = np.random.default_rng(5)
    for i in range(34):
        a = (i / 33 - 0.5) * 3.9
        root = HEAD + A([np.sin(a) * 0.066, 0.036 + np.cos(a) * 0.074, -0.056 - 0.030 * rng.random()])
        long, wave, size = 0.20 + 0.26 * rng.random() * (0.55 + 0.45 * np.cos(a)), 6.28 * rng.random() * 0.25 + a * 0.6, 0.0125 + 0.006 * rng.random()
        t = np.linspace(0, 1, 10)
        close = 1 + 0.55 * np.sin(t * 1.9) - 0.75 * t * t                             # erst vom Kopf weg, dann zusammen, wie ein Schweif
        points = np.stack([(root[0]) * close + 0.016 * t * np.sin(7 * t + wave), root[1] + (root[1] - HEAD[1]) * (close - 1) * 0.55 + 0.030 * t * np.sin(5.5 * t + wave) - 0.07 * t * t, root[2] - long * t], -1)
        for k in range(9):
            d = join(d, cone(p, points[k], points[k + 1], size * (1 - k / 9) ** 0.7 + 0.0014, size * (1 - (k + 1) / 9) ** 0.7 + 0.0014), 0.007)
    return d


def torso_of(p):
    s = np.column_stack([np.abs(p[:, 0]), p[:, 1], p[:, 2]])
    d = egg(s, (0, 1.275, -0.008), (0.150, 0.185, 0.098))
    d = join(d, egg(s, (0.066, 1.315, 0.052), (0.070, 0.055, 0.036)), 0.05)
    d = join(d, cone(s, (0.03, 1.455, -0.025), SHOULDER, 0.045, 0.054), 0.05)
    d = join(d, egg(s, (0, 1.06, -0.004), (0.118, 0.150, 0.080)), 0.08)
    d = join(d, cone(s, (0, 1.42, -0.018), (0, 1.575, -0.006), 0.050, 0.047), 0.04)
    d = join(d, cone(s, (0.012, 1.437, 0.052), (0.052, 1.545, 0.004), 0.0070, 0.0080), 0.018)  # Halsmuskeln
    d = join(d, cone(s, (0.018, 1.437, 0.056), (0.150, 1.452, 0.008), 0.0070, 0.0065), 0.018)  # Schlüsselbein
    return d


def robe_of(p, torso):
    """Überwurf mit Kragen, Gürtel und langem Rock"""
    x, y, z = p.T
    around = np.arctan2(x, z)
    # Oberteil: der Körper, etwas aufgetragen, vorn offen
    pleat = 0.0022 * np.sin(np.abs(x) * 150 - y * 30) * ramp(0.02, 0.06, np.abs(x)) * ramp(1.46, 1.36, y)
    top = torso - 0.0125 - pleat
    neckline = np.maximum(np.abs(x) - 0.030 - (y - 1.215) * 0.30, -z)
    top = np.maximum(top, -neckline * 0.9)
    top = np.maximum(top, (y - 1.505 - 0.12 * ramp(0.02, -0.07, z)) * 0.8)
    edge = np.abs(x) - 0.036 - (y - 1.215) * 0.30                                    # Wulst an der Kante des Ausschnitts
    top = join(top, np.maximum(np.hypot(edge * 0.95, torso - 0.0150) - 0.0078, np.maximum(-z + 0.01, np.maximum(1.150 - y, y - 1.475))), 0.006)
    # stehender Kragen im Nacken
    ring = np.hypot(x * 0.95, z + 0.010) - (0.072 + 0.32 * (y - 1.47))
    collar = np.maximum(np.maximum(np.abs(ring) - 0.0045, np.abs(y - 1.505) - 0.060 + 0.035 * ramp(-0.03, 0.06, z)), z - 0.030)
    top = join(top, collar * 0.85, 0.012)
    # Gürtel
    waist = np.hypot(x / 1.34, z + 0.004)
    belt = np.maximum(np.abs(waist - 0.100 - 0.006 * np.cos((y - 1.10) * 40)) - 0.011, np.abs(y - 1.10) - 0.034)
    knot = egg(p, (0, 1.10, 0.112), (0.027, 0.030, 0.012))
    # Rock: weite Falten, nach unten weiter, der Saum weht zurück
    down = np.clip(1.10 - y, 0, 2)
    back = -0.34 * ramp(0.35, 1.9, down) * down
    sway = 0.06 * ramp(0.4, 1.6, down) * np.sin(down * 2.6)
    rho, phi = np.hypot((x - sway) / 1.22, z - back + 0.004), np.arctan2((x - sway) / 1.22, z - back + 0.004)
    swing = phi + 0.45 * down
    fold = np.abs(np.sin(swing * 5.5)) ** 0.75 * 0.6 + 0.28 * np.sin(swing * 17 + 2.2 * down) * ramp(0.1, 0.6, down) + 0.12 * np.sin(swing * 31 - 3 * down)
    wide = 0.093 + 0.175 * down ** 0.82 - 0.060 * down ** 2 * ramp(0.6, 1.5, down)
    deep = 0.010 + 0.060 * ramp(0.0, 0.9, down)
    skirt = np.maximum((rho - wide - deep * (fold - 0.45)) * 0.62, y - 1.095)
    d = join(join(top, skirt, 0.014), belt, 0.006)
    return join(d, knot, 0.008), down


def arm_of(p):
    """Linker Arm mit Hand und weitem Ärmel. Rechts wird der Raum gespiegelt."""
    d = join(cone(p, SHOULDER, ELBOW, 0.043, 0.034), cone(p, ELBOW, WRIST, 0.034, 0.0215), 0.02)
    # Hand
    palm = join(cone(p, hand(0.004, 0, 0), hand(0.030, 0.004, 0), 0.0205, 0.024), cone(p, hand(0.034, 0.014, 0), hand(0.084, 0.026, 0), 0.0165, 0.0115), 0.012)
    palm = join(palm, cone(p, hand(0.034, -0.010, 0), hand(0.080, -0.024, 0), 0.0165, 0.0105), 0.014)
    palm = join(palm, cone(p, hand(0.080, 0.024, 0), hand(0.080, -0.022, 0), 0.0115, 0.0105), 0.012)
    palm = join(palm, cone(p, hand(0.020, 0.020, 0.008), hand(0.046, 0.034, 0.012), 0.014, 0.012), 0.012)
    palm = join(palm, cone(p, hand(0.030, 0.002, -0.002), hand(0.080, 0.001, -0.001), 0.0150, 0.0110), 0.010)
    palm = cut(palm, egg(p, hand(0.056, 0.000, 0.032), (0.024, 0.018, 0.021)), 0.014)
    d = join(d, palm, 0.014)
    for name in FINGERS:
        one = None
        for a, b, ra, rb in finger(name):
            part = cone(p, a, b, ra, rb)
            one = part if one is None else join(one, part, 0.003)
        d = join(d, one, 0.0045)
    for a, b, ra, rb in THUMB:
        d = join(d, cone(p, a, b, ra, rb), 0.006)
    # Ärmel: oben eng, zum Handgelenk hin weit, unten hängt er durch
    span = WRIST - SHOULDER
    t = np.clip((p - SHOULDER) @ span / (span @ span), 0, 1.4)
    mid = SHOULDER + t[:, None] * span + (ELBOW - (SHOULDER + WRIST) / 2) * (np.clip(4 * t * (1 - t), 0, 1))[:, None]
    along = span / np.linalg.norm(span)
    low = A([0, -1.0, 0]) - along * -along[1]
    low /= np.linalg.norm(low)
    side = np.cross(along, low)
    q = p - mid
    u, v = q @ low, q @ side
    turn = np.arctan2(v, u)
    fall = ramp(0.35, 1.0, t)
    wide = 0.053 + 0.010 * ramp(0.1, 0.5, t) + 0.030 * fall
    pleats = 0.0045 * np.sin(turn * 7 + 5 * t) * ramp(0.15, 0.7, t) + 0.0040 * np.sin(t * 46 + 2.2 * np.sin(turn)) * np.exp(-((t - 0.5) / 0.16) ** 2)
    hang = 0.110 * fall * np.clip(np.cos(turn), 0, 1) ** 2.2
    outer = (np.where(t > 0, np.hypot(u, v), length(q)) - wide - pleats - hang) * 0.72
    end = t - 0.965 + 0.05 * np.clip(np.cos(turn), 0, 1)
    sleeve = np.maximum(outer, end * np.linalg.norm(span) * 0.8)
    inner = np.maximum(outer + 0.0085, (0.50 - t) * np.linalg.norm(span))
    sleeve = np.maximum(sleeve, -inner)
    hem = np.hypot(outer / 0.72 + 0.0055, end * np.linalg.norm(span) * 0.95) - 0.0092  # Saum
    sleeve = join(sleeve, hem, 0.005)
    return d, sleeve


def shape(p, more=False):
    """Abstand zur Oberfläche. more: auch, welcher Teil es ist."""
    torso = torso_of(p)
    robe, down = robe_of(p, torso)
    x, y, z = p.T
    skin = join(torso, only((y > 1.42) & (np.abs(x) < 0.16) & (np.abs(z) < 0.18), head_of, p), 0.022)
    skin = np.where(p[:, 1] < 1.0, robe, skin)
    d = np.minimum(robe, skin)
    d = np.minimum(d, only((y > 1.25) & (np.abs(x) < 0.32) & (z < 0.14), hair_of, p))
    arms = []
    for side in SIDES:
        q = p if side > 0 else mirrored(p)
        arm, sleeve = np.full(len(p), 0.3), np.full(len(p), 0.3)
        there = (q[:, 0] > 0.02) & (y > 0.62) & (y < 1.60)
        if there.any():
            arm[there], sleeve[there] = arm_of(q[there])
        arms.append(np.minimum(arm, sleeve))
        d = np.minimum(join(d, sleeve, 0.030 * (1 - ramp(0.20, 0.32, q[:, 0])) + 1e-4), arm)
    if more:
        return d, arms, np.minimum(robe, skin), down
    return d


# --- Netz -----------------------------------------------------------------------------------------------------------------------
LOW, HIGH = A([-0.72, -0.92, -0.86]), A([0.72, 1.98, 0.40])


def sampled(step):
    """Abstände auf einem Gitter, genau nur in der Nähe der Oberfläche"""
    many = 6
    size = np.ceil((HIGH - LOW) / (step * many)).astype(int)
    coarse = [LOW[i] + (np.arange(size[i]) + 0.5) * step * many for i in range(3)]
    centre = np.stack(np.meshgrid(*coarse, indexing="ij"), -1).reshape(-1, 3)
    d = shape(centre)
    field = np.repeat(np.repeat(np.repeat(np.sign(d).reshape(size), many, 0), many, 1), many, 2).astype(np.float32)
    near = np.flatnonzero(np.abs(d) < step * many * 1.6)
    offsets = np.stack(np.meshgrid(*[np.arange(many)] * 3, indexing="ij"), -1).reshape(-1, 3)
    for part in np.array_split(near, max(1, len(near) // 1500)):
        cell = np.stack(np.unravel_index(part, size), -1)
        at = (cell[:, None] * many + offsets[None]).reshape(-1, 3)
        field[tuple(at.T)] = shape(LOW + (at + 0.5) * step)
    return field


def netted(field, step):
    """Netz aus dem Gitter (ein Punkt je Zelle, in der die Oberfläche liegt)"""
    inside = field < 0
    n = A(field.shape)
    corners = [(i, j, k) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    cut_at = lambda c: tuple(slice(o, n[a] - 1 + o) for a, o in enumerate(c))
    count = sum(inside[cut_at(c)].astype(np.int8) for c in corners)
    cells = np.flatnonzero((count > 0) & (count < 8))
    at = np.stack(np.unravel_index(cells, n - 1), -1)
    number = np.full(np.prod(n - 1), -1, np.int64)
    number[cells] = np.arange(len(cells))
    total, weight = np.zeros((len(cells), 3)), np.zeros(len(cells))
    value = {c: field[tuple((at + c).T)] for c in corners}
    for c in corners:
        for a in range(3):
            if c[a]:
                continue
            e = tuple(1 if i == a else c[i] for i in range(3))
            f, g = value[c], value[e]
            hit = (f < 0) != (g < 0)
            t = np.where(hit, f / np.where(hit, f - g, 1), 0)
            point = A(c, ) + t[:, None] * np.eye(3)[a]
            total += point * hit[:, None]
            weight += hit
    points = LOW + (at + total / weight[:, None] + 0.5) * step
    quads = []
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3
        first, second = inside[tuple(slice(0, -1) if i == a else slice(1, -1) for i in range(3))], inside[tuple(slice(1, None) if i == a else slice(1, -1) for i in range(3))]
        for flip, hits in ((False, first & ~second), (True, ~first & second)):
            e = np.stack(np.nonzero(hits), -1)
            e[:, b] += 1
            e[:, c] += 1
            ring = []
            for u, v in ((-1, -1), (0, -1), (0, 0), (-1, 0)):
                q = e.copy()
                q[:, b] += u
                q[:, c] += v
                ring.append(number[np.ravel_multi_index(tuple(q.T), n - 1)])
            quad = np.stack(ring if not flip else ring[::-1], -1)
            quads.append(quad)
    return points, np.concatenate(quads)


def slope(p, e=0.0008):
    corners = A([[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]], float)
    g = sum(c * shape(p + c * e)[:, None] for c in corners)
    return g / np.maximum(length(g)[:, None], 1e-9)


def by_parts(work, p, size=60000):
    return np.concatenate([work(p[i:i + size]) for i in range(0, len(p), size)])


def settled(p, rounds=3):
    """Punkte genau auf die Oberfläche ziehen"""
    for _ in range(rounds):
        def move(q):
            return q - slope(q) * np.clip(shape(q), -0.004, 0.004)[:, None] * 0.9
        p = by_parts(move, p)
    return p


def lighter(points, quads, faces):
    """Weniger Dreiecke, wo die Fläche ruhig ist (Blender)"""
    mesh = bpy.data.meshes.new("gestalt")
    mesh.vertices.add(len(points))
    mesh.vertices.foreach_set("co", points.astype(np.float32).ravel())
    mesh.loops.add(quads.size)
    mesh.loops.foreach_set("vertex_index", quads.astype(np.int32).ravel())
    mesh.polygons.add(len(quads))
    mesh.polygons.foreach_set("loop_start", np.arange(0, quads.size, 4, dtype=np.int32))
    mesh.update(calc_edges=True)
    thing = bpy.data.objects.new("gestalt", mesh)
    bpy.context.scene.collection.objects.link(thing)
    # Gesicht und Hände bleiben feiner
    group = thing.vertex_groups.new(name="fein")
    face = (points[:, 1] > 1.48) & (points[:, 2] > 0.02) & (np.abs(points[:, 0]) < 0.08)
    hands = np.minimum(length(points - hand(0.07, 0, 0)), length(mirrored(points) - hand(0.07, 0, 0))) < 0.12
    group.add(np.flatnonzero(~(face | hands)).tolist(), 1.0, "REPLACE")
    group.add(np.flatnonzero(face | hands).tolist(), 0.12, "REPLACE")
    change = thing.modifiers.new("weniger", "DECIMATE")
    change.ratio = faces / (2 * len(quads))
    change.vertex_group = "fein"
    change.vertex_group_factor = 1.0
    change.use_collapse_triangulate = True
    done = thing.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    done.calc_loop_triangles()
    p, t = np.empty(len(done.vertices) * 3, np.float32), np.empty(len(done.loop_triangles) * 3, np.int32)
    done.vertices.foreach_get("co", p)
    done.loop_triangles.foreach_get("vertices", t)
    return p.reshape(-1, 3).astype(float), t.reshape(-1, 3)


# --- Knochen ----------------------------------------------------------------------------------------------------------------------
BONES = [("leib", -1, (0, 1.10, 0)), ("brust", 0, (0, 1.16, 0)), ("hals", 1, (0, 1.47, -0.012)), ("kopf", 2, (0, 1.555, -0.004))]
for side in "lr":
    m = A([1, 1, 1]) if side == "l" else A([-1, 1, 1])
    first = len(BONES)
    BONES += [("arm-" + side, 1, SHOULDER * m), ("unterarm-" + side, first, ELBOW * m), ("hand-" + side, first + 1, WRIST * m), ("zeige-" + side, first + 2, finger("zeige")[0][0] * m),
              ("finger-" + side, first + 2, hand(0.094, -0.008, 0) * m), ("spitzen-" + side, first + 4, finger("mittel")[1][0] * m), ("spitze-" + side, first + 3, finger("zeige")[1][0] * m), ("daumen-" + side, first + 2, THUMB[0][0] * m)]


def weights(p):
    """Wie stark jeder Knochen an einem Punkt zieht"""
    d, arms, body, _ = shape(p, True)
    w = np.zeros((len(p), len(BONES)))
    y = p[:, 1]
    chest, neck, head = ramp(1.10, 1.24, y), ramp(1.45, 1.52, y), ramp(1.535, 1.585, y)
    head = np.maximum(head, ramp(-0.10, -0.14, p[:, 2]) * ramp(1.44, 1.50, y))  # die Haare gehen mit dem Kopf
    trunk = np.stack([1 - chest, chest * (1 - neck), neck * (1 - head), head], -1)
    trunk /= trunk.sum(1, keepdims=True)
    share = np.ones(len(p))
    for i, side in enumerate(SIDES):
        q = p if side > 0 else mirrored(p)
        first = 4 + 8 * i
        near = ramp(0.150, 0.215, q[:, 0] + 0.25 * (1.405 - q[:, 1]) * (q[:, 1] > 1.2)) * (arms[i] < 0.012) * (arms[i] < body + 0.012)
        near = np.where((q[:, 0] > 0.24) & (arms[i] < body), 1.0, near)
        upper, fore = ELBOW - SHOULDER, WRIST - ELBOW
        bend = ramp(-0.05, 0.05, (q - ELBOW) @ (upper / np.linalg.norm(upper) + ARM) / 2)
        wrist = ramp(-0.022, 0.016, (q - WRIST) @ ARM)
        cloth = arm_of(q)
        wrist *= cloth[0] < cloth[1]                                             # der Ärmel bleibt am Unterarm
        chains = [min_of([cone(q, *part) for part in finger(name)]) for name in FINGERS] + [min_of([cone(q, *part) for part in THUMB])]
        nearest = np.argmin(np.stack(chains), 0)
        u = (q - WRIST) @ ARM
        rows = np.zeros((len(p), 8))
        rows[:, 0], rows[:, 1], rows[:, 2] = 1 - bend, bend * (1 - wrist), bend * wrist
        for f, name in enumerate(FINGERS):
            chain = finger(name)
            knuckle = ramp(-0.010, 0.010, (q - chain[0][0]) @ ARM) * (nearest == f)
            tip = ramp(-0.006, 0.006, (q - chain[1][0]) @ (chain[1][1] - chain[1][0]) / np.linalg.norm(chain[1][1] - chain[1][0])) * knuckle
            a, b = (3, 6) if f == 0 else (4, 5)
            rows[:, a] += rows[:, 2] * (knuckle - tip)
            rows[:, b] += rows[:, 2] * tip
        thumb = (nearest == 4) * ramp(0.010, 0.040, (q - THUMB[0][0]) @ (THUMB[1][1] - THUMB[0][0]) / np.linalg.norm(THUMB[1][1] - THUMB[0][0]))
        rows[:, 7] = rows[:, 2] * thumb
        rows[:, 2] = np.maximum(rows[:, 2] - rows[:, 3:].sum(1), 0)
        w[:, first:first + 8] = rows * near[:, None]
        share -= near
    w[:, :4] = trunk * np.maximum(share, 0)[:, None]
    return w / w.sum(1, keepdims=True)


def min_of(list_):
    return np.min(np.stack(list_), 0)


def fading(p):
    """0 fest, 1 fort: Rock und Haarspitzen lösen sich auf"""
    skirt = ramp(0.62, -0.80, p[:, 1])
    hair = ramp(-0.115, -0.33, p[:, 2]) * (p[:, 1] > 1.40)
    return np.clip(np.maximum(skirt, hair), 0, 1)


def main(target, step=0.0042, faces=112000):
    points, quads = netted(sampled(step), step)
    print("Netz", len(points), len(quads), flush=True)
    points, triangles = lighter(points, quads, faces)
    points = settled(points)
    normals = by_parts(slope, points)
    w = by_parts(weights, points)
    order = np.argsort(-w, 1)[:, :4]
    top = np.take_along_axis(w, order, 1)
    top = np.round(top / top.sum(1, keepdims=True) * 255).astype(int)
    top[:, 0] += 255 - top.sum(1)
    scale = float(np.abs(points).max())
    row = np.zeros(len(points), np.dtype([("at", "<i2", 3), ("leer", "<i2"), ("n", "i1", 3), ("fort", "u1"), ("bone", "u1", 4), ("weight", "u1", 4)]))
    row["at"], row["n"] = np.round(points / scale * 32767), np.round(normals * 127)
    row["fort"], row["bone"], row["weight"] = np.round(fading(points) * 255), order, top
    # Dreiecke nach Nähe ordnen, dann packt gzip besser
    triangles = triangles[np.lexsort((points[triangles[:, 0], 0].round(2), points[triangles[:, 0], 1].round(2)))]
    seen = np.unique(triangles.ravel(), return_index=True)
    rank = np.full(len(points), -1)
    ordered = seen[0][np.argsort(seen[1])]
    rank[ordered] = np.arange(len(ordered))
    row, triangles = row[ordered], rank[triangles]
    assert len(row) < 65536, len(row)
    target = Path(target)
    data = row.tobytes() + triangles.astype("<u2").tobytes()
    (target / "gestalt.bin.gz").write_bytes(gzip.compress(data, 9, mtime=0))
    head = {"points": len(row), "indices": int(triangles.size), "stride": row.itemsize, "scale": round(scale, 6), "bones": [[n, up, [round(float(c), 4) for c in at]] for n, up, at in BONES]}
    (target / "gestalt.json").write_text(json.dumps(head, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(len(row), "Punkte", len(triangles), "Dreiecke", len(gzip.compress(data, 9)) // 1024, "KB")


if __name__ == "__main__":
    main(sys.argv[1])
