"""Werkzeug für Formen: Teile zusammensetzen, Kanten und Schatten rechnen, packen. schiffe.py, bauteile.py und wuerfel.py bauen damit.

Braucht bpy, das ist Blender als Python-Paket.

*.bin.gz         Punkte (Ort 3 × int16, Normale 2 × int8, Schatten uint8, Stoff uint8, 1 Byte frei), danach Dreiecke (uint16)
*.json           je Modell: Beginn und Zahl der Punkte und Dreiecke, Maßstab
Stoffe: 0 Hülle, 1 Antrieb blau, 2 Kollektor rot, 3 Lichtleiste, 4 dunkles Metall, 5 Sensor vorn, 6 Impulsantrieb, 7 Positionslicht
"""
import gzip
import json
from math import cos, pi, radians, sin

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


# --- Ausgabe --------------------------------------------------------------------------------------------------------------------
def finish(name, scale, reach, ground=False, inward=0.0):
    """Teile verbinden, harte Kanten trennen, Schatten aus der Umgebung rechnen. ground: Das Teil steht auf einer Fläche.
    inward: Schatten nicht genau in der Ecke messen, sondern um diesen Anteil zur Flächenmitte hin (dort steckt oft ein anderes Teil)."""
    corner_p, corner_n, corner_k, corner_s, tris, count = [], [], [], [], [], 0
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
                    corner_s.append(Vector(verts[v]).lerp(p.center, inward))
                    count += 1
                ids.append(known[key])
            for i in range(1, len(ids) - 1):
                tris.append((ids[0], ids[i], ids[i + 1]))
            whole_f.append([base + v for v in p.vertices])
        bpy.data.meshes.remove(mesh)
    if ground:
        whole_f.append([len(whole_v) + i for i in range(4)])
        whole_v += [(-1, 0, -1), (-1, 0, 1), (1, 0, 1), (1, 0, -1)]
    tree = BVHTree.FromPolygons(whole_v, whole_f, all_triangles=False)
    rays = []
    for i in range(48):
        y, a = 1 - (i + 0.5) / 48, i * 2.39996
        rays.append(Vector((cos(a) * (1 - y * y) ** 0.5, sin(a) * (1 - y * y) ** 0.5, y)))
    shade = []
    for p, n in zip(corner_s, corner_n):
        turn, free, all_ = n.to_track_quat("Z", "Y").to_matrix(), 0.0, 0.0
        start = p + n * reach * 0.012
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


def pieces(m):
    """Große Modelle in Stücke von höchstens 65536 Punkten, damit die Dreiecke mit zwei Byte je Ecke auskommen"""
    t, first, start = m["t"], 0, 0
    while start < len(t):
        low, high = np.minimum.accumulate(t[start:].min(1)[::-1])[::-1], np.maximum.accumulate(t[start:].max(1))
        first = int(low[0])
        count = int(np.searchsorted(high, first + 65536)) if high[-1] >= first + 65536 else len(high)
        yield first, start, t[start:start + count] - first
        start += count


def packed(models):
    """Modelle hintereinander: Verzeichnis, Punkte, Dreiecke. stuecke: ab welcher Ecke welcher Punkt der erste ist"""
    head, points, indices, at_p, at_t = {}, [], [], 0, 0
    for m in models:
        row = np.zeros(len(m["p"]), dtype=[("p", "<i2", 3), ("n", "i1", 2), ("s", "u1"), ("k", "u1"), ("x", "<u2")])
        row["p"], row["n"], row["s"], row["k"] = np.round(m["p"] / m["scale"] * 32767), oct8(m["n"]), np.round(m["s"] * 255), m["k"]
        points.append(row.tobytes())
        parts = list(pieces(m))
        indices += [t.astype("<u2").tobytes() for _, _, t in parts]
        head[m["name"]] = dict(scale=m["scale"], first=at_p, points=len(m["p"]), start=at_t, count=m["t"].size, **m.get("info", {}))
        if len(parts) > 1:
            head[m["name"]]["stuecke"] = [[at_t + start * 3, at_p + first] for first, start, _ in parts]
        at_p, at_t = at_p + len(m["p"]), at_t + m["t"].size
    return dict(points=at_p, indices=at_t, modelle=head), b"".join(points), b"".join(indices)


def write(target, models, name):
    head, points, indices = packed(models)
    (target / f"{name}.bin.gz").write_bytes(gzip.compress(points + indices, 9, mtime=0))
    (target / f"{name}.json").write_text(json.dumps(head), encoding="utf-8")
