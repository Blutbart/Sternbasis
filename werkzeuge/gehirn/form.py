"""Macht aus der gemischten Hirnform (form.npz) die beiden Dateien, die die App lädt:

    gehirn/form.json     Maßstab, Teile (Anfang, Zahl, Typ), Längen der Linien
    gehirn/form.bin.gz   alle Zahlen hintereinander

Nur die rechte Hälfte steht darin, die linke ist ihr Spiegelbild. Einheit 95 mm, x zur Seite, y nach vorn, z nach oben.
Aufruf: python form.py form.npz thebrain/plaetze.json thebrain/web/gehirn
"""
import gzip, json, sys, time
from pathlib import Path
import numpy as np, bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from scipy.optimize import linear_sum_assignment
from scipy.sparse import coo_matrix, diags
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

S, MITTE = 95.0, np.array([0, -3, -1.0])
WEIT = 620                     # so viele Plätze liegen weit auseinander, die übrigen füllen die Lücken
NIEMAND = 2047                 # kein Platz in der Nähe
start = time.time()
quelle, plaetze, ziel = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
d = np.load(quelle, allow_pickle=True)
v, f, tief, quer, n = d['v'], d['f'], d['depth'], d['quer'], d['n']
rng = np.random.default_rng(3)
sagen = lambda *a: print(*a, round(time.time() - start, 1), flush=True)


def normal(v, f):
    g, q = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), np.zeros_like(v)
    for k in range(3):
        np.add.at(q, f[:, k], g)
    return q / (np.linalg.norm(q, axis=1, keepdims=True) + 1e-12)


def nachbarn(f, n):
    e = np.r_[f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]
    W = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (n, n)).tocsr()
    W = ((W + W.T) > 0).astype(float)
    return diags(1 / np.maximum(np.asarray(W.sum(1)).ravel(), 1)) @ W


def weniger(ziel):
    """Dasselbe Netz mit weniger Dreiecken"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    me = bpy.data.meshes.new('h')
    me.vertices.add(len(v)); me.vertices.foreach_set('co', v.astype(np.float32).ravel())
    me.loops.add(f.size); me.loops.foreach_set('vertex_index', f.astype(np.int32).ravel())
    me.polygons.add(len(f)); me.polygons.foreach_set('loop_start', np.arange(0, f.size, 3, dtype=np.int32))
    me.update(calc_edges=True)
    o = bpy.data.objects.new('h', me); bpy.context.scene.collection.objects.link(o)
    m = o.modifiers.new('d', 'DECIMATE'); m.ratio = ziel / len(f); m.use_collapse_triangulate = True
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    V, F = np.empty(len(e.vertices) * 3, np.float32), np.empty(len(e.loops), np.int32)
    e.vertices.foreach_get('co', V); e.loops.foreach_get('vertex_index', F)
    return V.reshape(-1, 3).astype(float), F.reshape(-1, 3)


# --- Plätze: gleichmäßig auf den Kuppen, jeder Anfang der Liste ist gut verteilt --------------------------------------------
alt = json.loads(plaetze.read_text())['plaetze']
N = len(alt)
kup = np.where(tief < 1.5)[0]
kt = cKDTree(v[kup])
c = np.where((tief < 1.45) & (v[:, 0] > 3))[0]
c = c[np.argsort(rng.random(len(c)))][:26000]
H = np.array([n[kup[j]].mean(0) for j in kt.query_ball_point(v[c], 13)])
H /= np.linalg.norm(H, axis=1, keepdims=True)
# Unter der Rinde liegt das Kleinhirn. Seine Maße stehen auch in gehirnform.js. Kuppen, die darauf zeigen, bekommen kein Haus: Es steckte sonst darin.
KLEIN, MASS, NEIGUNG = np.array([0, -47, -47.0]), np.array([47, 30, 24.5]) + 2.5, np.radians(24)
kippen = np.array([[1, 0, 0], [0, np.cos(NEIGUNG), np.sin(NEIGUNG)], [0, -np.sin(NEIGUNG), np.cos(NEIGUNG)]])
verdeckt = np.any([((((v[c] + H * hoch - KLEIN) @ kippen.T) / MASS) ** 2).sum(1) < 1 for hoch in range(0, 17, 2)], axis=0)
gut = (H[:, 0] > -.25) & (H[:, 2] > -.86) & ~verdeckt
c, H = c[gut], H[gut]
P0 = v[c]
def weiteste(P, wie_viele, anfang):
    wahl, weg = [anfang], np.linalg.norm(P - P[anfang], axis=1)
    abst = []
    while len(wahl) < wie_viele:
        k = int(np.argmax(weg)); abst.append(weg[k]); wahl.append(k)
        weg = np.minimum(weg, np.linalg.norm(P - P[k], axis=1))
    return np.array(wahl), abst
wahl, abst = weiteste(P0, N, int(np.argmax(P0[:, 0] + .4 * P0[:, 2])))
sagen('Plätze', N, 'aus', len(c), 'Abstand weit %.2f, alle %.2f mm' % (abst[WEIT - 2], abst[-1]))
P, H, C = P0[wahl], H[wahl], c[wahl]
A = np.array([[r[0], r[2], r[1]] for r in alt])     # früher war y oben und z vorn
norm = lambda X: (X - X.min(0)) / (X.max(0) - X.min(0)) * [1, 2.2, 1.6]
An, Pn = norm(A), norm(P)
NACHBAR = [r[4] for r in alt]
paare = np.array([[i, j] for i, r in enumerate(NACHBAR) for j in r])
def zuordnen(soll):
    zu = np.empty(N, int)
    for teil in (np.arange(WEIT), np.arange(WEIT, N)):
        D = ((soll[teil][:, None] - Pn[teil][None]) ** 2).sum(-1)
        r, k = linear_sum_assignment(D)
        zu[teil[r]] = teil[k]
    return zu
mittel = lambda zu: np.linalg.norm(P[zu[paare[:, 0]]] - P[zu[paare[:, 1]]], axis=1)
zu = zuordnen(An)
for _ in range(14):                                 # Nachbarn zueinander ziehen, damit ein Bereich zusammenbleibt
    soll = Pn[zu]
    neu = zuordnen(.35 * soll + .65 * np.array([soll[r].mean(0) for r in NACHBAR]))
    if mittel(neu).mean() >= mittel(zu).mean():
        break
    zu = neu
P, H, C = P[zu], H[zu], C[zu]                       # jetzt in der Reihenfolge des Kerns
weg = np.linalg.norm(norm(P) - An, axis=1)
nahe = [np.linalg.norm(P[i] - P[j]) for i, r in enumerate(alt) for j in r[4]]
print(_, end=' '); sagen('Zuordnung: Nachbarn im Mittel %.1f mm, 95 %% unter %.1f mm' % (np.mean(nahe), np.percentile(nahe, 95)))
T = .25 * n[C] + .75 * H
T /= np.linalg.norm(T, axis=1, keepdims=True)

# --- Leitungen und das Straßennetz ----------------------------------------------------------------------------------------------
baum, platz = cKDTree(v), cKDTree(P)
L34 = list(d['L3.4'])
licht = np.concatenate([q[::2, :3] + q[::2, 3:] * .3 for q in L34])
lt = cKDTree(licht)
aus, kopf = bytearray(), {'version': 1, 'einheit': S, 'plaetze': N, 'weit': WEIT, 'teile': {}, 'linien': {}}
def lege(name, a):
    global aus
    aus += b'\0' * (-len(aus) % 4)
    kopf['teile'][name] = [len(aus), int(a.size), str(a.dtype)]
    aus += a.tobytes()
ort = lambda p: np.round((p - MITTE) / S * 32767).astype(np.int16)
richtung = lambda r: np.c_[np.round(r * 127), np.zeros(len(r))].astype(np.int8)
def kennzahl(p):
    w, i = platz.query(p)
    return np.where(w < 13, i, NIEMAND)
vier = lambda p: np.c_[ort(p), kennzahl(p).astype(np.int16)].ravel()

for schluessel, name, hub in (('L3.4', 'haupt', .18), ('L5.5', 'neben', .15)):
    schritt = 1 if name == 'haupt' else 2
    zuege = [q[::schritt] for q in d[schluessel]]
    p = np.concatenate([q[:, :3] + q[:, 3:] * hub for q in zuege])
    lege(name, vier(p)); kopf['linien'][name] = [len(q) for q in zuege]
    if name != 'haupt':
        continue
    G = np.exp(-.5 * (np.linalg.norm(p[:, None] - P[None], axis=2) / 9.0) ** 2) @ H   # Richtung der Hülle über der Straße
    G /= np.linalg.norm(G, axis=1, keepdims=True) + 1e-9
    lege('haupt_n', richtung(G).ravel())
    # Kreuzungen: Wo zwei Straßenzüge sich nahe kommen, führt eine Brücke hinüber
    zug = np.repeat(np.arange(len(zuege)), [len(q) for q in zuege])
    t = cKDTree(p); bruecken = {}
    for i, js in enumerate(t.query_ball_point(p, 6.0)):
        for j in js:
            if zug[j] <= zug[i]:
                continue
            k = (zug[i], zug[j], i // 25)
            w = np.linalg.norm(p[i] - p[j])
            if k not in bruecken or w < bruecken[k][0]:
                bruecken[k] = (w, i, j)
    paare = np.array([[i, j] for _, i, j in bruecken.values()], np.uint16)
    e = np.c_[np.arange(len(p) - 1), np.arange(1, len(p))][zug[:-1] == zug[1:]]
    while True:                                           # was übrig bleibt, bekommt seine kürzeste Brücke
        ee = np.r_[paare, e]
        K, wo = connected_components(coo_matrix((np.ones(len(ee)), (ee[:, 0], ee[:, 1])), (len(p),) * 2), directed=False)
        if K == 1:
            break
        klein = np.argsort(np.bincount(wo))[0]
        x, y = np.where(wo == klein)[0], np.where(wo != klein)[0]
        w, k = cKDTree(p[y]).query(p[x]); m = int(np.argmin(w))
        sagen('Brücke von %.1f mm' % w[m]); paare = np.r_[paare, [[x[m], y[k[m]]]]].astype(np.uint16)
    lege('bruecken', paare.ravel())
    mitte = p[:, 0] < 7                                   # hier geht es auf die andere Hälfte
    kopf['ueber'] = [int(i) for i in np.where(mitte)[0][::6]]
    sagen(name, len(zuege), 'Züge', len(p), 'Punkte', len(paare), 'Brücken')

# --- Netze ----------------------------------------------------------------------------------------------------------------------------
def packen(V, F):
    m = V[F].mean(1); q = ((m - m.min(0)) / 6).astype(int)
    F = F[np.lexsort((m[:, 0], q[:, 0], q[:, 1], q[:, 2]))]
    u, erste = np.unique(F.ravel(), return_index=True)
    o = np.argsort(erste); neu = np.empty(len(V), int); neu[u[o]] = np.arange(len(u)); V, F = V[u[o]], neu[F]
    N = normal(V, F); _, i = baum.query(V, 3); D = tief[i].mean(1)
    bv = BVHTree.FromPolygons(V.tolist(), F.tolist())
    r = rng.normal(size=(20, 3)); r /= np.linalg.norm(r, axis=1, keepdims=True)
    ao = np.array([sum(bv.ray_cast(Vector(V[k] + N[k] * .25), Vector(x + N[k]).normalized(), 28)[0] is None for x in r) / 20 for k in range(len(V))])
    hell = np.zeros(len(V))
    for k, j in enumerate(lt.query_ball_point(V, 9)):
        if j:
            x = licht[j] - V[k]; w = (x * x).sum(1)
            hell[k] = (np.maximum(0, x @ N[k] / np.sqrt(w + 1e-6) + .15) / (w + 1.2)).sum()
    W = nachbarn(F, len(V)); a, b, e = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    fn = np.cross(b - a, e - a); fl = (fn * fn).sum(1) + 1e-12
    gf = (np.cross(fn, e - b) * D[F[:, 0], None] + np.cross(fn, a - e) * D[F[:, 1], None] + np.cross(fn, b - a) * D[F[:, 2], None]) / fl[:, None]
    w = np.sqrt(fl); g, s = np.zeros((len(V), 3)), np.zeros(len(V))
    for k in range(3):
        np.add.at(g, F[:, k], gf * w[:, None]); np.add.at(s, F[:, k], w)
    g /= s[:, None]
    for _ in range(3):
        g = .5 * g + .5 * (W @ g)
    g -= N * (g * N).sum(1)[:, None]
    return V, F, N, D, .5 * ao + .5 * (W @ ao), .5 * hell + .5 * (W @ hell), g, bv
for name, wie_viele in (('fein', 120000), ('grob', 42000)):
    V, F, Nv, D, ao, hell, g, bv = packen(*weniger(wie_viele))
    lege(name + '_p', vier(V)); lege(name + '_n', richtung(Nv).ravel())
    lege(name + '_m', np.c_[np.clip((D + 2) / 18 * 255, 0, 255), ao * 255, np.clip(np.sqrt(hell) * 92, 0, 255), np.zeros(len(D))].round().astype(np.uint8).ravel())
    L = np.linalg.norm(g, axis=1)
    lege(name + '_q', np.c_[np.round(g / (L[:, None] + 1e-6) * 127), np.clip(L * 42, 0, 127)].astype(np.int8).ravel())
    lege(name + '_i', F.astype(np.uint32 if len(V) > 65535 else np.uint16).ravel())
    if name == 'fein':   # jeder Platz auf die höchste Stelle der Kuppe in der Nähe setzen, so steht das Haus gerade
        fl = cKDTree(V); auf = []; steht = np.array([bv.find_nearest(Vector(p))[0] for p in P])
        for i, (p, t) in enumerate(zip(P, T)):
            j = [k for k in fl.query_ball_point(p, .9) if D[k] < 2.2]
            for k in sorted(j, key=lambda k: -(Nv[k] @ t + .25 * (V[k] - p) @ t)):
                w = np.linalg.norm(steht - V[k], axis=1); w[i] = 9
                if w.min() > 1.95:
                    steht[i] = V[k]
                    break
        auf = steht
        Pf = np.array(auf)
    sagen(name, len(V), 'Ecken', len(F), 'Dreiecke')
q = quer[C]; q = q - T * (q * T).sum(1)[:, None]; q /= np.linalg.norm(q, axis=1, keepdims=True) + 1e-9
w, _ = cKDTree(Pf).query(Pf, 2)
sagen('Häuser stehen mindestens %.2f mm auseinander, 5 %% unter %.2f mm' % (w[:, 1].min(), np.percentile(w[:, 1], 5)))
lege('platz', np.c_[ort(Pf), np.zeros(N, np.int16)].ravel()); lege('platz_t', richtung(T).ravel()); lege('platz_x', richtung(q).ravel())

# --- Glatte Hülle über den Kuppen: daran hält sich die Kamera ----------------------------------------------------------------------------
rest = np.where((tief < 1.45) & (v[:, 0] > 1.5))[0]
rest = rest[np.argsort(rng.random(len(rest)))][:9000]
h, _ = weiteste(v[rest], 520, 0)
h = rest[h]
Hh = np.array([n[kup[j]].mean(0) for j in kt.query_ball_point(v[h], 13)]); Hh /= np.linalg.norm(Hh, axis=1, keepdims=True)
gut = Hh[:, 0] > -.3
lege('huelle', np.c_[ort(v[h][gut]), np.zeros(gut.sum(), np.int16)].ravel()); lege('huelle_n', richtung(Hh[gut]).ravel())
ziel.mkdir(parents=True, exist_ok=True)
(ziel / 'form.json').write_text(json.dumps(kopf, separators=(',', ':')))
(ziel / 'form.bin.gz').write_bytes(gzip.compress(bytes(aus), 9, mtime=0))
sagen('Hülle', int(gut.sum()), 'roh %.2f MB, gepackt %.2f MB' % (len(aus) / 1e6, (ziel / 'form.bin.gz').stat().st_size / 1e6))
