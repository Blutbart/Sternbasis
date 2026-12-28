"""Mischt die rechte Hirnoberfläche von zwei Menschen zu einer, die es so nicht gibt.

    python mischen.py ORDNER_A ORDNER_B misch.npz

In jedem Ordner liegen `rh.pial` und `rh.sphere.reg` aus dem Datensatz (derivatives/freesurfer/…/surf). Über die Kugel gehört
zu jeder Stelle von A eine von B. B wird auf A ausgerichtet, dann zählen 60 Teile A und 40 Teile B.
Welche beiden Personen es waren, steht mit Absicht nirgends.
"""
import struct
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree


def surface(path):
    """Ecken und Dreiecke einer FreeSurfer-Fläche"""
    raw = Path(path).read_bytes()
    assert raw[:3] == b"\xff\xff\xfe", "keine FreeSurfer-Fläche"
    at = raw.index(b"\n\n") + 2
    corners, faces = struct.unpack(">ii", raw[at:at + 8])
    v = np.frombuffer(raw, ">f4", corners * 3, at + 8).reshape(-1, 3).astype(float)
    f = np.frombuffer(raw, ">i4", faces * 3, at + 8 + corners * 12).reshape(-1, 3).astype(np.int64)
    return v, f


def load(folder):
    v, f = surface(Path(folder) / "rh.pial")
    ball, _ = surface(Path(folder) / "rh.sphere.reg")
    return v, f, ball / np.linalg.norm(ball, axis=1, keepdims=True)


def blend(a, b, share=.6):
    v, f, ball = load(a)
    other, _, other_ball = load(b)
    d, i = cKDTree(other_ball).query(ball, 3)
    w = 1 / (d + 1e-4)
    w /= w.sum(1, keepdims=True)
    q = (other[i] * w[..., None]).sum(1)
    A = np.c_[q, np.ones(len(q))]
    q = A @ np.linalg.lstsq(A, v, rcond=None)[0]      # gleiche Lage, Größe und Neigung
    return share * v + (1 - share) * q, f


if __name__ == "__main__":
    v, f = blend(sys.argv[1], sys.argv[2])
    np.savez(sys.argv[3], v=v, f=f)
    print(len(v), "Ecken")
