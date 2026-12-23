"""Baut die Schiffe und den Dockring der Sternenbasis. Eigene Entwürfe, keine Vorlage aus Film oder Serie.

    python modelle.py ZIELORDNER [Vorschaubild]        (braucht bpy, das ist Blender als Python-Paket)

modelle.bin.gz   Punkte (Ort 3 × int16, Normale 2 × int8, Schatten uint8, Stoff uint8, 1 Byte frei), danach Dreiecke (uint16)
modelle.json     je Modell: Beginn und Zahl der Punkte und Dreiecke, Maßstab
Stoffe: 0 Hülle, 1 Antrieb blau, 2 Kollektor rot, 3 Lichtleiste, 4 dunkles Metall, 5 Sensor vorn, 6 Impulsantrieb, 7 Positionslicht
Schiffe: z vorn, y oben, Länge etwa 1. Dockring: im Maß des Gehirns.
"""
import gzip
import json
import sys
from math import cos, pi, radians, sin
from pathlib import Path

import bpy  # zuerst: erst danach gibt es bmesh und mathutils
import bmesh
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

parts = []  # Teile des Modells, an dem gerade gebaut wird: (Ecken, Flächen, Stoff je Fläche, Kante in Grad)


def part(verts, faces, kind=0, matrix=None, angle=32):
    if matrix is not None:
        verts = [matrix @ Vector(v) for v in verts]
    kinds = kind if isinstance(kind, list) else [kind] * len(faces)
    parts.append(([tuple(v) for v in verts], [tuple(f) for f in faces], kinds, angle))


def both(build):
    """Dasselbe Teil links und rechts."""
    for side in (1, -1):
        start = len(parts)
        build()
        if side < 0:
            for i in range(start, len(parts)):
                v, f, k, a = parts[i]
                parts[i] = ([(-x, y, z) for x, y, z in v], [tuple(reversed(q)) for q in f], k, a)


def rings(sections, kind=0, close=(True, True), angle=32, matrix=None, loop=False):
    """Haut über eine Folge von Ringen mit gleich vielen Punkten. kind: Zahl oder Funktion (Abschnitt, Punkt) → Stoff."""
    n, verts, faces, kinds = len(sections[0]), [p for s in sections for p in s], [], []
    of = kind if callable(kind) else lambda s, k: kind
    for s in range(len(sections) - (0 if loop else 1)):
        t = (s + 1) % len(sections)
        for k in range(n):
            faces.append((s * n + k, s * n + (k + 1) % n, t * n + (k + 1) % n, t * n + k))
            kinds.append(of(s, k))
    if not loop:
        for end, there in ((0, close[0]), (len(sections) - 1, close[1])):
            if there:
                loop_ = [end * n + k for k in range(n)]
                faces.append(tuple(reversed(loop_)) if end == 0 else tuple(loop_))
                kinds.append(of(min(end, len(sections) - 2), 0))
    part(verts, faces, kinds, matrix, angle)


def oval(z, rx, ry, x=0.0, y=0.0, n=32, power=2.0):
    out = []
    for k in range(n):
        a = -2 * pi * k / n
        c, s = cos(a), sin(a)
        out.append((x + rx * np.sign(c) * abs(c) ** (2 / power), y + ry * np.sign(s) * abs(s) ** (2 / power), z))
    return out


def box(center, size, kind=0, bevel=0.0, matrix=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    if bevel:
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=2, affect="EDGES", profile=0.5)
    m = Matrix.Translation(center) @ (matrix or Matrix())
    bm.verts.ensure_lookup_table()
    part([v.co for v in bm.verts], [[v.index for v in f.verts] for f in bm.faces], kind, m)
    bm.free()


def tube(a, b, r, kind=0, n=8, r2=None):
    a, b = Vector(a), Vector(b)
    d = (b - a).normalized()
    u = d.orthogonal().normalized()
    v = d.cross(u)
    ring = lambda c, q: [tuple(c + (u * cos(2 * pi * k / n) + v * sin(2 * pi * k / n)) * q) for k in range(n)]
    rings([ring(a, r), ring(b, r if r2 is None else r2)], kind, angle=60)


def ball(center, r, kind=0, n=10, squash=1.0):
    rows = [[(center[0] + r * sin(t) * cos(a), center[1] - r * cos(t) * squash, center[2] + r * sin(t) * sin(a)) for a in np.linspace(0, 2 * pi, n * 2, endpoint=False)]
            for t in np.linspace(0.02, pi - 0.02, n)]
    rings(rows, kind, angle=180)


# --- Schiffe ----------------------------------------------------------------------------------------------------------
def plate(outline, profile, kind, center, n=96):
    """Flacher Rumpf: outline(Winkel) gibt den Umriss, profile die Höhe über der Mitte je Abstand (0 bis 1)."""
    rows = []
    for share, high in profile:
        rows.append([(center[0] + outline(a) * share * sin(a), center[1] + high, center[2] + outline(a) * share * cos(a))
                     for a in np.linspace(0, 2 * pi, n, endpoint=False)])
    rings(rows, kind, angle=24)


def cruiser():
    """Langstreckenschiff: tropfenförmiger Rumpf mit offenem Bug, tiefer Maschinenteil, zwei schlanke Gondeln."""
    def outline(a):
        a = (a + pi) % (2 * pi) - pi
        body = 0.235 + 0.085 * cos(a) ** 2 * (1 if cos(a) > 0 else 0.35)
        return body - 0.105 * np.exp(-(a / 0.16) ** 2) - 0.05 * np.exp(-((abs(a) - pi) / 0.34) ** 2)

    top = [(1.0, 0.004), (0.992, 0.0105), (0.97, 0.0125), (0.80, 0.022), (0.785, 0.0285), (0.62, 0.034), (0.605, 0.040), (0.40, 0.0475), (0.385, 0.053), (0.26, 0.057),
           (0.245, 0.066), (0.13, 0.069), (0.12, 0.076), (0.075, 0.084), (0.03, 0.088), (0.004, 0.0885)]
    low = [(1.0, 0.004), (0.992, -0.0025), (0.97, -0.0045), (0.74, -0.013), (0.725, -0.020), (0.45, -0.029), (0.435, -0.035), (0.20, -0.042), (0.19, -0.050), (0.09, -0.058), (0.004, -0.061)]
    light = lambda s, k: 3 if s == 0 else (3 if s == 4 else 0)
    plate(outline, top, lambda s, k: 3 if s == 0 else 0, (0, 0.055, 0.21))
    start = len(parts)
    plate(outline, low, light, (0, 0.055, 0.21))
    v, f, k, a = parts[start]
    parts[start] = (v, [tuple(reversed(q)) for q in f], k, a)
    both(lambda: box((0.095, 0.064, -0.005), (0.07, 0.014, 0.018), 6, 0.003))  # Impulsantrieb am Heck des Rumpfs
    # Maschinenteil mit Sensor vorn und offenem Hangar hinten
    belly = [(0.235, 0.012, 0.012, -0.052), (0.225, 0.038, 0.036, -0.054), (0.20, 0.054, 0.050, -0.056), (0.10, 0.066, 0.058, -0.056), (-0.05, 0.068, 0.058, -0.050),
             (-0.20, 0.060, 0.048, -0.038), (-0.34, 0.046, 0.032, -0.022), (-0.42, 0.034, 0.019, -0.010), (-0.43, 0.028, 0.014, -0.009)]
    rings([oval(z, rx, ry, 0, y, 40, 2.3) for z, rx, ry, y in belly], lambda s, k: 5 if s == 0 else 4 if s == len(belly) - 2 else 0, angle=30)
    rings([oval(0.236, 0.013, 0.013, 0, -0.052, 24), oval(0.262, 0.003, 0.003, 0, -0.052, 24)], 4)
    # Hals
    rings([[(x * w, y, z) for x, z in ((1, 0), (0.7, 0.10 * l), (0, 0.13 * l), (-0.7, 0.10 * l), (-1, 0), (-0.7, -0.14 * l), (0, -0.17 * l), (0.7, -0.14 * l))][::-1]
           for y, w, l in ((-0.03, 0.050, 1.25), (0.0, 0.034, 1.0), (0.03, 0.036, 1.05), (0.05, 0.055, 1.3))], angle=50)

    def drive():
        pylon = []
        for t in np.linspace(0, 1, 9):
            x, y, z, l = 0.045 + 0.225 * t, -0.045 + 0.175 * t ** 0.8, -0.21 - 0.13 * t ** 1.5, 0.085 - 0.022 * t
            pylon.append([(x + dy * 0.5, y + dy, z + dz * l) for dz, dy in ((1, 0), (0.6, 0.0075), (-0.6, 0.0075), (-1, 0), (-0.6, -0.0075), (0.6, -0.0075))])
        rings(pylon, angle=40)
        shape = [(0.055, 0.004, 0.004), (0.050, 0.020, 0.017), (0.036, 0.030, 0.025), (0.012, 0.035, 0.029), (0.004, 0.0385, 0.032), (-0.08, 0.040, 0.034), (-0.30, 0.036, 0.030),
                 (-0.48, 0.027, 0.022), (-0.56, 0.018, 0.012), (-0.575, 0.012, 0.007)]
        def stuff(s, k):
            if s < 3:
                return 2
            if s >= 8:
                return 4
            return 1 if 5 <= s <= 6 and k in (11, 12, 13, 14, 15, 16, 17, 18, 19, 20) and abs(k - 15.5) < 2.2 else 0
        rings([oval(z, rx, ry, 0.285, 0.140, 32, 2.2) for z, rx, ry in shape], stuff, angle=30, matrix=Matrix.Translation((0, 0, -0.13)))
        rings([oval(z, r, r * 0.7, 0.285, 0.173, 12) for z, r in ((-0.17, 0.002), (-0.19, 0.011), (-0.40, 0.009), (-0.45, 0.002))], 4, angle=50)
        ball((0.236, 0.062, 0.24), 0.0035, 7, 5)
    both(drive)
    ball((0, 0.146, 0.21), 0.003, 7, 5)


def freighter():
    """Frachter: langes Rückgrat, Container in Reihen, Brücke vorn, Triebwerksblock hinten."""
    box((0, 0, -0.02), (0.035, 0.03, 0.78), 0, 0.006)
    rings([oval(z, rx, ry, 0, 0.012, 28, 3.0) for z, rx, ry in ((0.50, 0.020, 0.012), (0.485, 0.044, 0.024), (0.44, 0.060, 0.034), (0.36, 0.062, 0.038), (0.345, 0.040, 0.026))],
          lambda s, k: 3 if s == 1 else 0, angle=30)
    box((0, 0.055, 0.395), (0.045, 0.022, 0.05), 0, 0.006)
    for z in (0.24, 0.10, -0.04, -0.18):
        box((0, 0, z + 0.07), (0.17, 0.05, 0.010), 4, 0.002)
        for x in (-0.057, 0.057):
            for y in (0.038, -0.038):
                box((x, y, z), (0.066, 0.058, 0.118), 0, 0.007)
    rings([oval(z, rx, ry, 0, 0, 28, 3.2) for z, rx, ry in ((-0.27, 0.05, 0.035), (-0.29, 0.085, 0.055), (-0.42, 0.090, 0.058), (-0.46, 0.075, 0.045))], angle=30)
    both(lambda: rings([oval(z, r, r, 0.045, 0, 20) for z, r in ((-0.44, 0.030), (-0.485, 0.032), (-0.486, 0.026), (-0.47, 0.022))], lambda s, k: 6 if s == 2 else 4, angle=30))

    def drive():
        box((0.12, 0, -0.36), (0.10, 0.012, 0.07), 0, 0.003)
        rings([oval(z, r, r * 0.8, 0.175, 0, 24, 2.4) for z, r in ((-0.20, 0.006), (-0.21, 0.020), (-0.24, 0.026), (-0.25, 0.029), (-0.46, 0.026), (-0.50, 0.014))],
              lambda s, k: 2 if s < 2 else 1 if s == 3 and k in (14, 15, 16, 17, 6, 5, 18) else 0, angle=30)
        ball((0.09, 0.07, 0.24), 0.004, 7, 5)
    both(drive)


def shuttle():
    """Fähre: keilförmige Kabine, zwei kurze Gondeln."""
    prof = [(0.50, 0.10, 0.035, -0.03), (0.40, 0.17, 0.075, 0.0), (0.20, 0.20, 0.125, 0.035), (-0.05, 0.205, 0.135, 0.04), (-0.38, 0.19, 0.12, 0.035), (-0.42, 0.16, 0.09, 0.03)]
    rings([oval(z, rx, ry, 0, y, 24, 4.0) for z, rx, ry, y in prof], lambda s, k: 3 if s == 1 and 14 <= k <= 21 else 4 if s == 4 else 0, angle=30)

    def drive():
        box((0.215, -0.06, -0.06), (0.08, 0.025, 0.30), 0, 0.006)
        rings([oval(z, r, r * 0.85, 0.275, -0.075, 20, 2.4) for z, r in ((0.34, 0.012), (0.325, 0.036), (0.27, 0.048), (0.25, 0.052), (-0.42, 0.045), (-0.48, 0.025))],
              lambda s, k: 2 if s < 2 else 1 if s == 3 and k in (9, 10, 11) else 6 if s == 4 else 0, angle=30)
    both(drive)


# --- Dockring um den Stamm -----------------------------------------------------------------------------------------------
AXIS = lambda y: -0.2 - 0.318 * (-0.62 - y)  # Mitte des Stamms in dieser Höhe


def dock():
    y0, r0 = -0.885, 0.335
    c = (0, y0, AXIS(y0))
    n = 192
    # Ring mit Gehwegen, Querschnitt als Vieleck
    shape = [(0.030, 0.006), (0.024, 0.014), (0.006, 0.019), (-0.018, 0.019), (-0.026, 0.011), (-0.026, -0.011), (-0.018, -0.017), (0.012, -0.017), (0.030, -0.006)]
    rings([[(c[0] + (r0 + dr) * sin(a), c[1] + dy, c[2] + (r0 + dr) * cos(a)) for dr, dy in shape] for a in np.linspace(0, 2 * pi, n, endpoint=False)],
          lambda s, k: 3 if k == 8 and s % 12 not in (0, 1, 11) else 0, angle=25, loop=True)
    inner = [(0.008, 0.007), (-0.008, 0.007), (-0.008, -0.007), (0.008, -0.007)]
    rings([[(c[0] + (0.205 + dr) * sin(a), c[1] + 0.012 + dy, c[2] + (0.205 + dr) * cos(a)) for dr, dy in inner] for a in np.linspace(0, 2 * pi, 128, endpoint=False)],
          lambda s, k: 4, angle=25, loop=True)
    for i in range(8):  # Module rund um den Ring
        a = 2 * pi * (i + 0.5) / 8
        turn = Matrix.Rotation(a, 4, "Y")
        at = lambda r, y: (c[0] + r * sin(a), c[1] + y, c[2] + r * cos(a))
        box(at(r0 - 0.002, 0.0), (0.085, 0.052, 0.074), 0, 0.007, turn)
        box(at(r0 - 0.002, 0.031), (0.050, 0.014, 0.046), 0, 0.004, turn)
        box(at(r0 + 0.040, 0.0), (0.040, 0.026, 0.020), 4, 0.004, turn)
        box(at(r0 + 0.0515, 0.0), (0.030, 0.016, 0.004), 3, 0.001, turn)
        ball(at(r0 - 0.002, 0.041), 0.0034, 7, 5)
        tube(at(r0 - 0.03, -0.026), at(r0 - 0.03, -0.075), 0.0016, 4, 6, 0.0008)
    for i in range(4):  # Arme zum Turm, als Fachwerk
        a = 2 * pi * i / 4 + pi / 4 * 0
        out, up, side = Vector((sin(a), 0, cos(a))), Vector((0, 1, 0)), Vector((cos(a), 0, -sin(a)))
        o = Vector(c)
        corner = lambda t, u, s: o + out * (0.085 + (r0 - 0.11) * t) + up * (u * (0.030 - 0.016 * t) + 0.004) + side * (s * (0.024 - 0.008 * t))
        for u, s in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            tube(corner(0, u, s), corner(1, u, s), 0.0034, 0, 6)
        steps = 7
        for k in range(steps):
            p, q = k / steps, (k + 1) / steps
            for u0, s0, u1, s1 in ((1, 1, 1, -1), (-1, 1, -1, -1), (1, 1, -1, 1), (1, -1, -1, -1)):
                tube(corner(p, u0, s0), corner(q, u1, s1), 0.0017, 4, 5)
                tube(corner(q, u0, s0), corner(q, u1, s1), 0.0017, 4, 5)
        tube(corner(0.0, 0, 0), corner(1.0, 0, 0), 0.009, 0, 10)
    # Kragen um den Turm
    axis = Vector((0, 0.953, 0.303))
    side, front = Vector((1, 0, 0)), Vector((1, 0, 0)).cross(axis)
    def collar(y, r):
        m = Vector((0, y, AXIS(y)))
        return [tuple(m + side * r * cos(t) + front * r * sin(t)) for t in np.linspace(0, 2 * pi, 64, endpoint=False)]
    for y, r, high in ((-0.80, 0.112, 0.020), (-0.885, 0.112, 0.040), (-0.965, 0.106, 0.016), (-1.03, 0.108, 0.030)):
        rings([collar(y - high, r - 0.006), collar(y - high * 0.8, r), collar(y + high * 0.8, r), collar(y + high, r - 0.006)][::-1], 0, (False, False), 25)
        rings([collar(y - 0.002, r + 0.0012), collar(y + 0.002, r + 0.0012)][::-1], 3, (False, False), 25)
    # Käfig für die Originale: Streben, die nach unten auseinanderlaufen, und zwei Reifen
    low, wide = -1.235, 0.175
    top_, base = Vector((0, -1.05, AXIS(-1.05))), Vector((0, low, -0.375))
    for i in range(12):
        t = 2 * pi * i / 12
        a, b = top_ + side * 0.098 * cos(t) + front * 0.098 * sin(t), base + Vector((cos(t) * wide, 0, sin(t) * wide))
        m = a.lerp(b, 0.5) + Vector((cos(t), 0, sin(t))) * 0.02
        tube(a, m, 0.0024, 0, 6)
        tube(m, b, 0.0024, 0, 6)
    for y, r, z, thick in ((low, wide, -0.375, 0.0052), (-1.142, 0.157, -0.360, 0.0034)):
        rings([[(sin(a) * (r + thick * cos(t)), y + thick * sin(t), z + cos(a) * (r + thick * cos(t))) for t in np.linspace(0, 2 * pi, 10, endpoint=False)]
               for a in np.linspace(0, 2 * pi, 96, endpoint=False)], lambda s, k: 3 if thick > 0.005 and k in (0, 9) and s % 8 in (3, 4) else 0, angle=60, loop=True)


# --- Ausgabe --------------------------------------------------------------------------------------------------------------------
def finish(name, scale, reach):
    """Teile verbinden, harte Kanten trennen, Schatten aus der Umgebung rechnen."""
    corner_p, corner_n, corner_k, tris, count = [], [], [], [], 0
    whole_v, whole_f = [], []
    for verts, faces, kinds, angle in parts:
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        limit = cos(radians(angle))
        around = [[] for _ in verts]
        for p in mesh.polygons:
            for v in p.vertices:
                around[v].append(p.index)
        normals, areas = [p.normal.copy() for p in mesh.polygons], [p.area for p in mesh.polygons]
        base = len(whole_v)
        whole_v += verts
        known = {}
        for p in mesh.polygons:
            ids = []
            for v in p.vertices:
                n = Vector((0, 0, 0))
                for q in around[v]:
                    if normals[q].dot(normals[p.index]) >= limit:
                        n += normals[q] * areas[q]
                n = n.normalized() if n.length > 1e-12 else normals[p.index]
                key = (v, kinds[p.index], tuple(round(c, 2) for c in n))
                if key not in known:
                    known[key] = count
                    corner_p.append(verts[v])
                    corner_n.append(n)
                    corner_k.append(kinds[p.index])
                    count += 1
                ids.append(known[key])
            for i in range(1, len(ids) - 1):
                tris.append((ids[0], ids[i], ids[i + 1]))
            whole_f.append([base + v for v in p.vertices])
        bpy.data.meshes.remove(mesh)
    tree = BVHTree.FromPolygons(whole_v, whole_f, all_triangles=False)
    rays = []
    for i in range(48):
        y, a = 1 - (i + 0.5) / 48, i * 2.39996
        rays.append(Vector((cos(a) * (1 - y * y) ** 0.5, sin(a) * (1 - y * y) ** 0.5, y)))
    shade = []
    for p, n in zip(corner_p, corner_n):
        turn, free, all_ = n.to_track_quat("Z", "Y").to_matrix(), 0.0, 0.0
        start = Vector(p) + n * reach * 0.012
        for ray in rays:
            hit = tree.ray_cast(start, turn @ ray, reach)
            free += ray.z * (1 if hit[0] is None else min(1, hit[3] / reach) ** 0.7)
            all_ += ray.z
        shade.append(free / all_)
    parts.clear()
    print(name, count, "Punkte", len(tris), "Dreiecke")
    return dict(name=name, scale=scale, p=np.array(corner_p), n=np.array(corner_n), k=np.array(corner_k), s=np.array(shade), t=np.array(tris))


def oct8(n):
    n = n / np.abs(n).sum(1, keepdims=True)
    xy = n[:, :2].copy()
    under = n[:, 2] < 0
    xy[under] = (1 - np.abs(n[under][:, [1, 0]])) * np.where(n[under][:, :2] >= 0, 1, -1)
    return np.round(np.clip(xy, -1, 1) * 127).astype(np.int8)


def write(target, models):
    head, points, indices, at_p, at_t = {}, [], [], 0, 0
    for m in models:
        row = np.zeros(len(m["p"]), dtype=[("p", "<i2", 3), ("n", "i1", 2), ("s", "u1"), ("k", "u1"), ("x", "<u2")])
        row["p"], row["n"], row["s"], row["k"] = np.round(m["p"] / m["scale"] * 32767), oct8(m["n"]), np.round(m["s"] * 255), m["k"]
        points.append(row.tobytes())
        indices.append(m["t"].astype("<u2").tobytes())
        assert len(m["p"]) < 65536
        head[m["name"]] = dict(scale=m["scale"], first=at_p, points=len(m["p"]), start=at_t, count=m["t"].size)
        at_p, at_t = at_p + len(m["p"]), at_t + m["t"].size
    (target / "modelle.bin.gz").write_bytes(gzip.compress(b"".join(points + indices), 9, mtime=0))
    (target / "modelle.json").write_text(json.dumps(dict(points=at_p, indices=at_t, modelle=head)), encoding="utf-8")


def preview(path, models):
    """Schnelles Bild zur Kontrolle, mit Blenders eigener Darstellung."""
    scene = bpy.context.scene
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    tint = {0: (0.62, 0.65, 0.7), 1: (0.1, 0.4, 1), 2: (1, 0.15, 0.05), 3: (1, 0.9, 0.7), 4: (0.12, 0.13, 0.15), 5: (0.2, 0.6, 1), 6: (1, 0.35, 0.1), 7: (1, 1, 1)}
    mats = []
    for k in range(8):
        mat = bpy.data.materials.new(f"m{k}")
        mat.use_nodes = True
        b = mat.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (*tint[k], 1)
        b.inputs["Roughness"].default_value = 0.4
        if k in (1, 2, 3, 5, 6, 7):
            b.inputs["Emission Color"].default_value = (*tint[k], 1)
            b.inputs["Emission Strength"].default_value = 1.5
        mats.append(mat)
    for i, m in enumerate(models):
        mesh = bpy.data.meshes.new(m["name"])
        size = 1 / (1.0 if m["name"] != "dock" else 0.8)
        off = np.array([(i % 2) * 1.05, (i // 2) * -0.75, 0]) + (np.array([0, 1.0, 0.3]) * size if m["name"] == "dock" else 0)
        turn = np.array(Matrix.Rotation(0.5, 3, "X") @ Matrix.Rotation(-0.75, 3, "Y"))
        core = m["p"] * size + (np.array([0, 1.0, 0.3]) * size if m["name"] == "dock" else 0)
        off = np.array([(i % 2) * 1.05, (i // 2) * -0.75, 0])
        mesh.from_pydata((core @ turn.T + off).tolist(), [], m["t"].tolist())
        for mat in mats:
            mesh.materials.append(mat)
        mesh.polygons.foreach_set("material_index", m["k"][m["t"][:, 0]])
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mesh.normals_split_custom_set_from_vertices((m["n"] @ turn.T).tolist())
        scene.collection.objects.link(bpy.data.objects.new(m["name"], mesh))
    cam = bpy.data.objects.new("c", bpy.data.cameras.new("c"))
    cam.data.type, cam.data.ortho_scale, cam.location = "ORTHO", 2.2, (0.52, -0.35, 5)
    sun = bpy.data.objects.new("s", bpy.data.lights.new("s", "SUN"))
    sun.data.energy, sun.rotation_euler = 4, (-0.8, -0.6, 0)
    for o in (cam, sun):
        scene.collection.objects.link(o)
    scene.camera, scene.render.engine, scene.cycles.samples = cam, "CYCLES", 24
    scene.world = bpy.data.worlds.new("w")
    scene.world.color = (0.05, 0.06, 0.08)
    scene.render.resolution_x, scene.render.resolution_y, scene.render.filepath = 1600, 1100, str(path)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    target, models = Path(sys.argv[1]), []
    for name, build, scale, reach in (("kreuzer", cruiser, 0.8, 0.16), ("frachter", freighter, 0.6, 0.14), ("faehre", shuttle, 0.6, 0.25), ("dock", dock, 1.4, 0.12)):
        build()
        models.append(finish(name, scale, reach))
    write(target, models)
    if len(sys.argv) > 2:
        preview(Path(sys.argv[2]).resolve(), models)
