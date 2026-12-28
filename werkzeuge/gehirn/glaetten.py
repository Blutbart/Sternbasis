"""Glättet die gemischte Fläche, öffnet die Furchen, misst ihre Tiefe und zieht darin die Straßen.

    python glaetten.py misch.npz form.npz

Straßen sind Linien gleicher Tiefe unter einer Hülle, die sich über alle Kuppen spannt. Alles in Millimetern.
"""
import sys

import numpy as np
from scipy import ndimage as nd, sparse as sp

LEVELS = (2.2, 3.4, 5.5, 8, 11)      # Tiefen der Linien. Die App nimmt 3.4 (Hauptstraßen) und 5.5 (Nebenstraßen)

d = np.load(sys.argv[1])
v, f = d["v"], d["f"]
n = len(v)
e = np.r_[f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]
W = sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (n, n)).tocsr()
W = ((W + W.T) > 0).astype(float)
W = sp.diags(1 / np.asarray(W.sum(1)).ravel()) @ W      # Mittel der Nachbarn


def smooth(x, times, l=.6, m=-.62):
    """Glättet, ohne zu schrumpfen"""
    for _ in range(times):
        x = x + l * (W @ x - x)
        x = x + m * (W @ x - x)
    return x


def normals(v):
    g, q = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), np.zeros_like(v)
    for k in range(3):
        np.add.at(q, f[:, k], g)
    return q / np.linalg.norm(q, axis=1, keepdims=True)


v = smooth(v, 45)
for _ in range(4):                   # etwas nach innen: So gehen die Furchen auf
    v = smooth(v - normals(v) * .34, 8)

# --- Tiefe unter der Hülle ---------------------------------------------------------------------------------------------------
low = v.min(0) - 24
size = np.ceil(v.max(0) + 24 - low).astype(int)
grid = np.zeros(size, bool)
grid[tuple((np.r_[v, v[f].mean(1)] - low).astype(int).T)] = True
wide = nd.label(nd.distance_transform_edt(~grid) >= 14)[0]
D = nd.gaussian_filter(nd.distance_transform_edt(wide != wide[0, 0, 0]) - 14, 2.0)
depth = nd.map_coordinates(D, (v - low).T, order=1)
depth = W @ (W @ depth)
N = normals(v)


def lines(a, shortest=14):
    """Linien, auf denen a null ist, gleichmäßig neu gesetzt: je Punkt Ort und Richtung nach außen"""
    a[np.abs(a) < 1e-6] = 1e-6
    S = a > 0
    m = S[f].sum(1)
    points, beside, P = {}, {}, []

    def point(i, j):
        k = (i, j) if i < j else (j, i)
        if k not in points:
            x = a[k[0]] / (a[k[0]] - a[k[1]])
            points[k] = len(P)
            P.append(np.r_[v[k[0]] * (1 - x) + v[k[1]] * x, N[k[0]] * (1 - x) + N[k[1]] * x])
        return points[k]
    for t in f[(m == 1) | (m == 2)].tolist():
        c = [point(t[q], t[(q + 1) % 3]) for q in range(3) if S[t[q]] != S[t[(q + 1) % 3]]]
        beside.setdefault(c[0], []).append(c[1])
        beside.setdefault(c[1], []).append(c[0])
    seen, out = set(), []
    for start in sorted(beside, key=lambda k: len(beside[k])):
        if start in seen:
            continue
        way = [start]
        seen.add(start)
        while on := [q for q in beside[way[-1]] if q not in seen]:
            way.append(on[0])
            seen.add(on[0])
        closed = len(way) > 3 and way[0] in beside[way[-1]]
        q = np.array([P[k] for k in way + way[:closed]])
        far = np.r_[0, np.cumsum(np.linalg.norm(np.diff(q[:, :3], axis=0), axis=1))]
        if far[-1] < shortest:
            continue
        q = np.stack([np.interp(np.linspace(0, far[-1], max(6, int(far[-1] / .7))), far, q[:, j]) for j in range(6)], 1)
        q = nd.gaussian_filter1d(q, 2.2, axis=0, mode="wrap" if closed else "nearest")
        if closed:
            q = np.r_[q, q[:1]]
        q[:, 3:] /= np.linalg.norm(q[:, 3:], axis=1, keepdims=True)
        out.append(q)
    return out


found = {}
for h in LEVELS:
    found[f"L{h}"] = np.array(lines(depth - h) + [None], dtype=object)[:-1]
    print("Tiefe", h, len(found[f"L{h}"]), "Linien")

# --- Richtung quer zur Straße: Gefälle der Tiefe in der Fläche, geglättet ------------------------------------------------------
a, b = v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]
up = np.cross(a, b)
G = -(np.cross(up, b) * (depth[f[:, 1]] - depth[f[:, 0]])[:, None] + np.cross(a, up) * (depth[f[:, 2]] - depth[f[:, 0]])[:, None])
G /= (up ** 2).sum(1, keepdims=True) + 1e-9
across = np.zeros_like(v)
for k in range(3):
    np.add.at(across, f[:, k], G)
for _ in range(6):
    across = W @ across
across -= (across * N).sum(1, keepdims=True) * N
across /= np.linalg.norm(across, axis=1, keepdims=True) + 1e-9
np.savez(sys.argv[2], v=v, f=f, n=N, depth=depth, quer=across, **found)
print(n, "Ecken")
