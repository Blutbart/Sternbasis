// Erzeugt das Gehirn-Modell der App: node werkzeuge/modell.js [zellgröße]
//
// Ergebnis: thebrain/web/modell/gehirn.bin.gz (gepacktes Netz) und gehirn.json (Kopfdaten) für die Oberfläche,
// thebrain/plaetze.json (Plätze der Seiten und ihre Nachbarn) für die Verteilung im Kern.
// Alles ist gerechnet, es steckt kein fremdes Modell darin. Kein Zufall: derselbe Aufruf ergibt dieselbe Datei.
// Gebaut wird die rechte Hälfte (x ≥ 0), die App spiegelt sie. Achsen: x rechts, y oben, z vorn.
'use strict';
const fs = require('fs'),
  path = require('path'),
  zlib = require('zlib');
const { Worker, isMainThread, parentPort, workerData } = require('worker_threads');

const { sqrt, abs, min, max, floor, ceil, round, sin, cos, atan2, pow, PI, imul } = Math;
const clamp = (x, a, b) => max(a, min(b, x));
const len = (x, y, z) => sqrt(x * x + y * y + z * z);

// ---------------------------------------------------------------- Rechenhilfen

const smin = (a, b, k) => {
  const h = max(k - abs(a - b), 0) / k;
  return min(a, b) - h * h * k * 0.25;
}; // weich verbinden
const smax = (a, b, k) => -smin(-a, -b, k);
function ellipsoid(x, y, z, cx, cy, cz, rx, ry, rz) {
  const a = (x - cx) / rx,
    b = (y - cy) / ry,
    c = (z - cz) / rz,
    k0 = len(a, b, c),
    k1 = len(a / rx, b / ry, c / rz);
  return k1 < 1e-9 ? -min(rx, ry, rz) : (k0 * (k0 - 1)) / k1;
}
function kegel(x, y, z, a, b, ra, rb) {
  const bx = b[0] - a[0],
    by = b[1] - a[1],
    bz = b[2] - a[2];
  const t = clamp(((x - a[0]) * bx + (y - a[1]) * by + (z - a[2]) * bz) / (bx * bx + by * by + bz * bz), 0, 1);
  return len(x - a[0] - bx * t, y - a[1] - by * t, z - a[2] - bz * t) - (ra + (rb - ra) * t);
}
// Wertrauschen mit festem Startwert, Werte von -1 bis 1
function streu(i, j, k) {
  let h = imul(i, 374761393) ^ imul(j, 668265263) ^ imul(k, 604931346);
  h = imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}
function rauschen(x, y, z) {
  const i = floor(x),
    j = floor(y),
    k = floor(z),
    f = (t) => t * t * (3 - 2 * t),
    u = f(x - i),
    v = f(y - j),
    w = f(z - k),
    m = (a, b, t) => a + (b - a) * t;
  const e = (dk) =>
    m(
      m(streu(i, j, k + dk), streu(i + 1, j, k + dk), u),
      m(streu(i, j + 1, k + dk), streu(i + 1, j + 1, k + dk), u),
      v,
    );
  return m(e(0), e(1), w) * 2 - 1;
}

// ---------------------------------------------------------------- Grundform (Abstand zur Fläche, innen negativ)

const C24 = cos(0.24),
  S24 = sin(0.24);
function grosshirn(x, y, z) {
  let d = ellipsoid(x, y, z, 0.33, 0.2, -0.16, 0.42, 0.5, 0.7); // Scheitel
  d = smin(d, ellipsoid(x, y, z, 0.29, 0.195, 0.42, 0.375, 0.455, 0.52), 0.24); // Stirn
  d = smin(d, ellipsoid(x, y, z, 0.25, 0.03, -0.66, 0.28, 0.32, 0.31), 0.22); // Hinterkopf
  const Y = y + 0.315,
    ty = -0.315 + C24 * Y - S24 * z,
    tz = S24 * Y + C24 * z;
  d = smin(d, ellipsoid(x, ty, tz, 0.465, -0.315, 0, 0.215, 0.205, 0.5), 0.055); // Schläfe, leicht gekippt
  d = smin(d, ellipsoid(x, y, z, 0.38, -0.13, -0.42, 0.27, 0.24, 0.4), 0.16); // Übergang hinten unten
  d = smax(d, 0.012 - x, 0.085); // Spalt zwischen den Hälften
  const bogen = z * 1.08 + 0.06; // Balken: flacher Bogen, der die Hälften in der Tiefe verbindet
  return smin(d, ellipsoid(x, y + 0.02 + bogen * bogen * 0.5, z, 0, 0, -0.05, 0.16, 0.12, 0.44), 0.05);
}
function kleinhirn(x, y, z) {
  return smin(
    ellipsoid(x, y, z, 0.25, -0.49, -0.55, 0.32, 0.235, 0.3),
    ellipsoid(x, y, z, 0, -0.47, -0.55, 0.14, 0.2, 0.27),
    0.1,
  );
}
function stamm(x, y, z) {
  let d = ellipsoid(x, y, z, 0, -0.43, -0.12, 0.19, 0.17, 0.165); // Brücke
  d = smin(d, kegel(x, y, z, [0, -0.3, -0.16], [0, -0.62, -0.2], 0.14, 0.112), 0.08);
  return smin(d, kegel(x, y, z, [0, -0.62, -0.2], [0, -1.06, -0.34], 0.108, 0.082), 0.06);
}

// ---------------------------------------------------------------- Netz

// Fläche f = 0 in Vierecke zerlegen (Surface Nets). Blöcke weit weg von der Fläche werden übersprungen;
// „grob“ liefert dafür den Abstand zur Fläche in Blockmitte, wenn f selbst dafür zu teuer oder zu steil ist.
function netz(f, lo, hi, h, grob = f) {
  const nx = ceil((hi[0] - lo[0]) / h) + 1,
    ny = ceil((hi[1] - lo[1]) / h) + 1,
    nz = ceil((hi[2] - lo[2]) / h) + 1;
  const F = new Float32Array(nx * ny * nz),
    id = (i, j, k) => i + nx * (j + ny * k),
    B = 8,
    reich = B * h * 0.87 * 1.7;
  for (let k0 = 0; k0 < nz; k0 += B)
    for (let j0 = 0; j0 < ny; j0 += B)
      for (let i0 = 0; i0 < nx; i0 += B) {
        const m = grob(lo[0] + (i0 + B / 2) * h, lo[1] + (j0 + B / 2) * h, lo[2] + (k0 + B / 2) * h),
          fern = abs(m) > reich;
        for (let k = k0; k < min(nz, k0 + B); k++)
          for (let j = j0; j < min(ny, j0 + B); j++)
            for (let i = i0; i < min(nx, i0 + B); i++)
              F[id(i, j, k)] = fern ? m : f(lo[0] + i * h, lo[1] + j * h, lo[2] + k * h);
      }
  const V = new Int32Array(nx * ny * nz).fill(-1),
    P = [],
    Q = [],
    c = new Float64Array(8);
  const E = [
    [0, 1],
    [2, 3],
    [4, 5],
    [6, 7],
    [0, 2],
    [1, 3],
    [4, 6],
    [5, 7],
    [0, 4],
    [1, 5],
    [2, 6],
    [3, 7],
  ];
  for (let k = 0; k < nz - 1; k++)
    for (let j = 0; j < ny - 1; j++)
      for (let i = 0; i < nx - 1; i++) {
        let neg = 0;
        const o = id(i, j, k);
        for (let q = 0; q < 8; q++) {
          c[q] = F[o + (q & 1) + ((q >> 1) & 1) * nx + (q >> 2) * nx * ny];
          if (c[q] < 0) neg++;
        }
        if (!neg || neg === 8) continue;
        let sx = 0,
          sy = 0,
          sz = 0,
          n = 0;
        for (const [a, b] of E) {
          if (c[a] < 0 === c[b] < 0) continue;
          const t = c[a] / (c[a] - c[b]);
          sx += (a & 1) + ((b & 1) - (a & 1)) * t;
          sy += ((a >> 1) & 1) + (((b >> 1) & 1) - ((a >> 1) & 1)) * t;
          sz += (a >> 2) + ((b >> 2) - (a >> 2)) * t;
          n++;
        }
        V[o] = P.length / 3;
        P.push(lo[0] + (i + sx / n) * h, lo[1] + (j + sy / n) * h, lo[2] + (k + sz / n) * h);
      }
  const nimm = (vorn, a, b, d, e) => {
    if (a >= 0 && b >= 0 && d >= 0 && e >= 0) vorn ? Q.push(a, b, d, e) : Q.push(e, d, b, a);
  };
  for (let k = 1; k < nz - 1; k++)
    for (let j = 1; j < ny - 1; j++)
      for (let i = 1; i < nx - 1; i++) {
        const o = id(i, j, k),
          a = F[o] < 0,
          X = 1,
          Y = nx,
          Z = nx * ny;
        if (a !== F[o + X] < 0) nimm(a, V[o - Y - Z], V[o - Z], V[o], V[o - Y]);
        if (a !== F[o + Y] < 0) nimm(a, V[o - X - Z], V[o - X], V[o], V[o - Z]);
        if (a !== F[o + Z] < 0) nimm(a, V[o - X - Y], V[o - Y], V[o], V[o - X]);
      }
  return { P: Float32Array.from(P), Q: Int32Array.from(Q) };
}

// Nachbarn je Punkt, als flache Liste
function nachbarn(m, diagonal) {
  const n = m.P.length / 3,
    Q = m.Q,
    max16 = 16,
    N = new Int32Array(n * max16),
    z = new Uint8Array(n);
  const paar = (a, b) => {
    for (let e = a * max16; e < a * max16 + z[a]; e++) if (N[e] === b) return;
    N[a * max16 + z[a]++] = b;
  };
  for (let q = 0; q < Q.length; q += 4) {
    for (let e = 0; e < 4; e++) {
      const a = Q[q + e],
        b = Q[q + ((e + 1) % 4)];
      paar(a, b);
      paar(b, a);
    }
    if (diagonal)
      for (let e = 0; e < 2; e++) {
        paar(Q[q + e], Q[q + e + 2]);
        paar(Q[q + e + 2], Q[q + e]);
      }
  }
  const off = new Int32Array(n + 1);
  for (let i = 0; i < n; i++) off[i + 1] = off[i] + z[i];
  const nb = new Int32Array(off[n]);
  for (let i = 0; i < n; i++) nb.set(N.subarray(i * max16, i * max16 + z[i]), off[i]);
  return { n, off, nb };
}
function schieben(P, g, a) {
  const O = new Float32Array(P.length);
  for (let i = 0; i < g.n; i++) {
    let x = 0,
      y = 0,
      z = 0;
    const s = g.off[i],
      e1 = g.off[i + 1],
      k = max(1, e1 - s);
    for (let e = s; e < e1; e++) {
      const j = g.nb[e] * 3;
      x += P[j];
      y += P[j + 1];
      z += P[j + 2];
    }
    const q = i * 3;
    O[q] = P[q] + a * (x / k - P[q]);
    O[q + 1] = P[q + 1] + a * (y / k - P[q + 1]);
    O[q + 2] = P[q + 2] + a * (z / k - P[q + 2]);
  }
  return O;
}
const glaetten = (P, g, runden) => {
  for (let s = 0; s < runden; s++) P = schieben(schieben(P, g, 0.5), g, -0.53);
  return P;
}; // ohne zu schrumpfen
function normalen(P, Q) {
  const N = new Float32Array(P.length);
  for (let q = 0; q < Q.length; q += 4)
    for (let s = 0; s < 2; s++) {
      const a = Q[q] * 3,
        b = Q[q + 1 + s] * 3,
        c = Q[q + 2 + s] * 3;
      const ux = P[b] - P[a],
        uy = P[b + 1] - P[a + 1],
        uz = P[b + 2] - P[a + 2],
        vx = P[c] - P[a],
        vy = P[c + 1] - P[a + 1],
        vz = P[c + 2] - P[a + 2];
      const x = uy * vz - uz * vy,
        y = uz * vx - ux * vz,
        z = ux * vy - uy * vx;
      for (const i of [a, b, c]) {
        N[i] += x;
        N[i + 1] += y;
        N[i + 2] += z;
      }
    }
  return einheit(N);
}
function einheit(N) {
  for (let i = 0; i < N.length; i += 3) {
    const l = len(N[i], N[i + 1], N[i + 2]) || 1;
    N[i] /= l;
    N[i + 1] /= l;
    N[i + 2] /= l;
  }
  return N;
}
const normalenGlaetten = (N, g, runden) => {
  for (let s = 0; s < runden; s++) N = einheit(schieben(N, g, 0.75));
  return N;
};
function verteilen(u, g, runden, a) {
  let A = Float32Array.from(u),
    B = new Float32Array(u.length);
  for (let s = 0; s < runden; s++) {
    for (let i = 0; i < g.n; i++) {
      let x = 0;
      const o = g.off[i],
        e1 = g.off[i + 1];
      for (let e = o; e < e1; e++) x += A[g.nb[e]];
      B[i] = e1 > o ? A[i] + a * (x / (e1 - o) - A[i]) : A[i]; // Randpunkte ohne Nachbarn behalten ihren Wert
    }
    [A, B] = [B, A];
  }
  return A;
}

// ---------------------------------------------------------------- Raumraster für schnelle Nachbarsuche

function raster(P, n, r) {
  const M = new Map(),
    key = (x, y, z) => (floor(x / r) + 512) * 1048576 + (floor(y / r) + 512) * 1024 + floor(z / r) + 512;
  for (let i = 0; i < n; i++) {
    const k = key(P[i * 3], P[i * 3 + 1], P[i * 3 + 2]);
    const L = M.get(k);
    if (L) L.push(i);
    else M.set(k, [i]);
  }
  return (x, y, z, tun) => {
    for (let a = -1; a < 2; a++)
      for (let b = -1; b < 2; b++)
        for (let c = -1; c < 2; c++) {
          const L = M.get(key(x + a * r, y + b * r, z + c * r));
          if (L) for (const i of L) tun(i);
        }
  };
}

// ---------------------------------------------------------------- Hauptfurchen (nach dem Vorbild des echten Gehirns)

function gefaelle(f, x, y, z) {
  const e = 0.002,
    a = f(x + e, y, z) - f(x - e, y, z),
    b = f(x, y + e, z) - f(x, y - e, z),
    c = f(x, y, z + e) - f(x, y, z - e),
    l = len(a, b, c) || 1;
  return [a / l, b / l, c / l];
}
const seite = (y, z) => {
  let x = 0.95;
  for (let i = 0; i < 60; i++) {
    const d = grosshirn(x, y, z);
    if (d < 0.0005 || x < 0.02) break;
    x -= max(d * 0.6, 0.0008);
  }
  return [x, y, z];
};
const oben = (x, z) => {
  let y = 0.95;
  for (let i = 0; i < 80; i++) {
    const d = grosshirn(x, y, z);
    if (d < 0.0005) break;
    y -= max(d * 0.6, 0.0008);
  }
  return [x, y, z];
};
const FURCHEN = [
  // Name, Tiefe, halbe Breite, Verlauf: von der Seite (y, z) oder von oben (x, z)
  [
    'Seitenfurche',
    1.9,
    0.015,
    [
      seite(-0.235, 0.47),
      seite(-0.175, 0.32),
      seite(-0.105, 0.1),
      seite(-0.035, -0.12),
      seite(0.045, -0.31),
      seite(0.13, -0.41),
    ],
  ],
  [
    'Zentralfurche',
    1.35,
    0.01,
    [oben(0.05, -0.17), oben(0.2, -0.1), seite(0.5, -0.02), seite(0.33, 0.07), seite(0.15, 0.13), seite(0.0, 0.17)],
  ],
  [
    'Vor der Zentralfurche',
    1.15,
    0.01,
    [oben(0.2, 0.1), seite(0.47, 0.17), seite(0.3, 0.25), seite(0.12, 0.3), seite(-0.04, 0.34)],
  ],
  [
    'Hinter der Zentralfurche',
    1.15,
    0.01,
    [oben(0.16, -0.3), seite(0.5, -0.19), seite(0.33, -0.11), seite(0.17, -0.05), seite(0.06, -0.02)],
  ],
  ['Obere Stirnfurche', 1.1, 0.01, [oben(0.22, 0.16), oben(0.235, 0.36), oben(0.225, 0.56), oben(0.19, 0.74)]],
  ['Untere Stirnfurche', 1.1, 0.01, [seite(0.24, 0.3), seite(0.21, 0.48), seite(0.13, 0.66), seite(0.05, 0.79)]],
  ['Mittlere Stirnfurche', 1.0, 0.01, [seite(0.4, 0.34), seite(0.375, 0.5), seite(0.3, 0.68), seite(0.19, 0.83)]],
  ['Augenhöhlenfurche', 1.0, 0.01, [seite(0.1, 0.4), seite(0.055, 0.56), seite(-0.01, 0.72)]],
  ['Innere Stirnfurche', 1.0, 0.01, [oben(0.115, 0.05), oben(0.12, 0.3), oben(0.12, 0.52), oben(0.1, 0.7)]],
  [
    'Obere Schläfenfurche',
    1.2,
    0.01,
    [
      seite(-0.375, 0.33),
      seite(-0.315, 0.13),
      seite(-0.23, -0.1),
      seite(-0.135, -0.31),
      seite(-0.02, -0.5),
      seite(0.09, -0.58),
    ],
  ],
  [
    'Untere Schläfenfurche',
    1.0,
    0.01,
    [seite(-0.47, 0.2), seite(-0.425, -0.02), seite(-0.35, -0.24), seite(-0.27, -0.45), seite(-0.19, -0.62)],
  ],
  ['Scheitelfurche', 1.15, 0.01, [seite(0.42, -0.2), oben(0.36, -0.36), oben(0.3, -0.54), oben(0.24, -0.72)]],
  ['Hinterhauptfurche', 1.0, 0.01, [seite(0.03, -0.66), seite(0.0, -0.8), seite(-0.03, -0.9)]],
];
function hauptfurchen(P, n, zelle) {
  const tief = new Float32Array(n),
    nah = raster(P, n, 0.03);
  for (const [, t, breit, L] of FURCHEN)
    for (let s = 0; s + 1 < L.length; s++) {
      const a = L[s],
        b = L[s + 1],
        k = ceil(len(b[0] - a[0], b[1] - a[1], b[2] - a[2]) / (zelle * 0.8));
      for (let q = 0; q <= k; q++) {
        const w = 0.018,
          f = q / k;
        let [x, y, z] = [0, 1, 2].map((c) => a[c] + (b[c] - a[c]) * f);
        [x, y, z] = [
          x + w * rauschen(x * 6 + 3, y * 6, z * 6),
          y + w * rauschen(x * 6, y * 6 + 9, z * 6),
          z + w * rauschen(x * 6, y * 6, z * 6 + 5),
        ];
        for (let i = 0; i < 4; i++) {
          const d = grosshirn(x, y, z),
            g = gefaelle(grosshirn, x, y, z);
          x -= g[0] * d;
          y -= g[1] * d;
          z -= g[2] * d;
        }
        nah(x, y, z, (i) => {
          if (t > tief[i] && len(P[i * 3] - x, P[i * 3 + 1] - y, P[i * 3 + 2] - z) < breit) tief[i] = t;
        });
      }
    }
  return tief;
}

// ---------------------------------------------------------------- Windungen

// Muster der Windungen auf einem gröberen Netz: Aktivierung und Hemmung schaukeln sich zu gleichmäßigen Bändern auf.
function faltung(zelle, welle) {
  const m = netz(grosshirn, [-0.06, -0.72, -1.12], [0.9, 0.86, 1.06], zelle),
    g = nachbarn(m, true);
  m.P = glaetten(schieben(schieben(m.P, g, 0.5), g, 0.5), g, 8);
  const tief = hauptfurchen(m.P, g.n, zelle),
    s = welle / 2.33,
    weit = round((s * s) / (zelle * zelle * 0.75));
  let u = new Float32Array(g.n);
  const neigung = new Float32Array(g.n);
  for (let i = 0; i < g.n; i++) {
    const x = m.P[i * 3],
      y = m.P[i * 3 + 1],
      z = m.P[i * 3 + 2];
    u[i] = 0.55 * rauschen(x * 19, y * 19, z * 19) + 0.35 * rauschen(x * 9 + 7, y * 9, z * 9);
    neigung[i] = 0.06 * rauschen(x * 4, y * 4 + 5, z * 4);
  }
  for (let r = 0; r < 44; r++) {
    for (let i = 0; i < g.n; i++) if (tief[i]) u[i] = -1.6;
    const nahA = verteilen(u, g, 3, 0.7),
      weitA = verteilen(nahA, g, weit, 1);
    for (let i = 0; i < g.n; i++) u[i] = Math.tanh(6.5 * (nahA[i] - weitA[i]) + neigung[i]);
  }
  return { P: m.P, Q: m.Q, n: g.n, g, u: verteilen(u, g, 3, 0.7), tief: verteilen(tief, g, 6, 0.8) };
}
// Kleine einzelne Furchen (seite -1) laufen in die nächste Furche weiter, kleine Inseln (seite 1) wachsen an die nächste
// Windung an. So gibt es weder Löcher noch Knöpfe, sondern verzweigte Furchen wie im echten Gehirn.
function verbinden({ g, u }, kante, mindest, seite) {
  const innen = (i) => u[i] > kante === seite > 0;
  let zahl = 0;
  for (let runde = 0; runde < 4; runde++) {
    const wem = new Int32Array(g.n).fill(-1),
      flecken = [];
    for (let i = 0; i < g.n; i++) {
      if (wem[i] >= 0 || !innen(i)) continue;
      const L = [i];
      wem[i] = flecken.length;
      for (let q = 0; q < L.length; q++)
        for (let e = g.off[L[q]]; e < g.off[L[q] + 1]; e++) {
          const j = g.nb[e];
          if (wem[j] < 0 && innen(j)) {
            wem[j] = flecken.length;
            L.push(j);
          }
        }
      flecken.push(L);
    }
    const kleine = flecken.map((L, nr) => ({ L, nr })).filter(({ L }) => L.length < mindest);
    if (!kleine.length) break;
    for (const { L, nr } of kleine) {
      const von = new Map(L.map((i) => [i, -1])),
        reihe = L.slice();
      let ziel = -1;
      for (let q = 0; q < reihe.length && ziel < 0; q++)
        for (let e = g.off[reihe[q]]; e < g.off[reihe[q] + 1]; e++) {
          const j = g.nb[e];
          if (von.has(j)) continue;
          von.set(j, reihe[q]);
          if (wem[j] >= 0 && wem[j] !== nr) {
            ziel = j;
            break;
          }
          reihe.push(j);
        }
      for (let i = ziel; i >= 0; i = von.get(i)) {
        const breit = [i, ...g.nb.subarray(g.off[i], g.off[i + 1])];
        for (const j of breit) u[j] = seite > 0 ? max(u[j], kante + 0.35) : min(u[j], kante - 0.35);
      }
      zahl++;
    }
  }
  return zahl;
}
// Grenzlinie u = grenze als Linienstücke in den Dreiecken, dazu eine Suche: genauer Abstand eines Punkts zur Linie
function grenzlinie(P, Q, u, grenze, weit) {
  const S = [],
    schnitt = (a, b) => {
      const t = (grenze - u[a]) / (u[b] - u[a]);
      for (let c = 0; c < 3; c++) S.push(P[a * 3 + c] + (P[b * 3 + c] - P[a * 3 + c]) * t);
    };
  for (let q = 0; q < Q.length; q += 4)
    for (let s = 0; s < 2; s++) {
      const t = [Q[q], Q[q + 1 + s], Q[q + 2 + s]],
        o = S.length;
      for (let k = 0; k < 3; k++) {
        const a = t[k],
          b = t[(k + 1) % 3];
        if (u[a] > grenze !== u[b] > grenze) schnitt(a, b);
      }
      if (S.length - o !== 6) S.length = o;
    }
  const n = S.length / 6,
    R = weit / 2,
    M = new Map(),
    key = (i, j, k) => (i + 512) * 1048576 + (j + 512) * 1024 + k + 512;
  for (let i = 0; i < n; i++) {
    const o = i * 6,
      k = key(
        floor((S[o] + S[o + 3]) / 2 / R),
        floor((S[o + 1] + S[o + 4]) / 2 / R),
        floor((S[o + 2] + S[o + 5]) / 2 / R),
      );
    const L = M.get(k);
    if (L) L.push(o);
    else M.set(k, [o]);
  }
  const ringe = [];
  for (let a = -2; a < 3; a++)
    for (let b = -2; b < 3; b++)
      for (let c = -2; c < 3; c++)
        ringe.push([a, b, c, sqrt(max(0, abs(a) - 1) ** 2 + max(0, abs(b) - 1) ** 2 + max(0, abs(c) - 1) ** 2) * R]);
  ringe.sort((x, y) => x[3] - y[3] || abs(x[0]) + abs(x[1]) + abs(x[2]) - abs(y[0]) - abs(y[1]) - abs(y[2]));
  return (x, y, z) => {
    const i = floor(x / R),
      j = floor(y / R),
      k = floor(z / R);
    let best = weit * weit;
    for (const [a, b, c, ab] of ringe) {
      if (ab * ab > best) break;
      const L = M.get(key(i + a, j + b, k + c));
      if (!L) continue;
      for (const o of L) {
        const bx = S[o + 3] - S[o],
          by = S[o + 4] - S[o + 1],
          bz = S[o + 5] - S[o + 2],
          px = x - S[o],
          py = y - S[o + 1],
          pz = z - S[o + 2],
          l2 = bx * bx + by * by + bz * bz,
          t = l2 < 1e-14 ? 0 : clamp((px * bx + py * by + pz * bz) / l2, 0, 1);
        const dx = px - bx * t,
          dy = py - by * t,
          dz = pz - bz * t,
          d = dx * dx + dy * dy + dz * dz;
        if (d < best) best = d;
      }
    }
    return sqrt(best);
  };
}
// Halbe Breite der Furche an jeder Stelle: der größte Abstand zum Rand in der Nähe (dort liegt die Mitte der Furche)
function halbeBreite({ P, g, u }, kante, abstand) {
  let W = new Float32Array(g.n);
  for (let i = 0; i < g.n; i++) if (u[i] <= kante) W[i] = abstand(P[i * 3], P[i * 3 + 1], P[i * 3 + 2]);
  for (let r = 0; r < 6; r++) {
    const V = W.slice();
    for (let i = 0; i < g.n; i++)
      for (let e = g.off[i]; e < g.off[i + 1]; e++) {
        const j = g.nb[e],
          weg = len(P[i * 3] - P[j * 3], P[i * 3 + 1] - P[j * 3 + 1], P[i * 3 + 2] - P[j * 3 + 2]);
        V[i] = max(V[i], W[j] - 0.12 * weg);
      }
    W = V;
  }
  return verteilen(W, g, 3, 0.6);
}
// Werte zwischen den Netzpunkten: gewichtetes Mittel der Nachbarn im Umkreis r
function ablesen(P, n, r, felder) {
  const nah = raster(P, n, r),
    s = new Float64Array(felder.length);
  return (x, y, z) => {
    let sw = 1e-9;
    s.fill(0);
    nah(x, y, z, (j) => {
      const d = len(P[j * 3] - x, P[j * 3 + 1] - y, P[j * 3 + 2] - z) / r;
      if (d >= 1) return;
      const w = (1 - d) * (1 - d) * (1 + 2 * d);
      sw += w;
      for (let k = 0; k < s.length; k++) s[k] += w * felder[k][j];
    });
    for (let k = 0; k < s.length; k++) s[k] /= sw;
    return s;
  };
}

// ---------------------------------------------------------------- Licht: Wie viel Himmel sieht jeder Punkt, und in welche Richtung?

// Tiefenbilder aus vielen Richtungen; ein Punkt ist aus einer Richtung sichtbar, wenn nichts vor ihm liegt.
function sichtArbeit({ P, N, n, T, nT, von, bis, alle, px }) {
  const summe = new Float32Array(n * 5),
    Z = new Float32Array(px * px),
    U = new Float32Array(P.length / 3),
    V = new Float32Array(P.length / 3),
    W = new Float32Array(P.length / 3),
    M = px / 2.6;
  for (let r = von; r < bis; r++) {
    const wy = 1 - (2 * (r + 0.5)) / alle,
      wr = sqrt(1 - wy * wy),
      wa = r * 2.399963229728653,
      wx = cos(wa) * wr,
      wz = sin(wa) * wr; // gleichmäßig auf der Kugel
    let ax = abs(wy) < 0.9 ? wz : 0,
      ay = abs(wy) < 0.9 ? 0 : -wz,
      az = abs(wy) < 0.9 ? -wx : wy;
    const al = len(ax, ay, az);
    ax /= al;
    ay /= al;
    az /= al;
    const bx = wy * az - wz * ay,
      by = wz * ax - wx * az,
      bz = wx * ay - wy * ax;
    for (let i = 0; i < U.length; i++) {
      const x = P[i * 3],
        y = P[i * 3 + 1] + 0.12,
        z = P[i * 3 + 2];
      U[i] = (x * ax + y * ay + z * az + 1.3) * M;
      V[i] = (x * bx + y * by + z * bz + 1.3) * M;
      W[i] = x * wx + y * wy + z * wz;
    }
    Z.fill(-9);
    for (let t = 0; t < nT; t += 3) {
      const a = T[t],
        b = T[t + 1],
        c = T[t + 2],
        u0 = U[a],
        v0 = V[a],
        u1 = U[b] - u0,
        v1 = V[b] - v0,
        u2 = U[c] - u0,
        v2 = V[c] - v0,
        det = u1 * v2 - u2 * v1;
      if (abs(det) < 1e-9) continue;
      const x0 = max(0, ceil(u0 + min(0, u1, u2) - 0.5)),
        x1 = min(px - 1, floor(u0 + max(0, u1, u2) - 0.5)),
        y0 = max(0, ceil(v0 + min(0, v1, v2) - 0.5)),
        y1 = min(px - 1, floor(v0 + max(0, v1, v2) - 0.5));
      const w0 = W[a],
        w1 = W[b] - w0,
        w2 = W[c] - w0,
        iv = 1 / det;
      for (let y = y0; y <= y1; y++)
        for (let x = x0; x <= x1; x++) {
          const du = x + 0.5 - u0,
            dv = y + 0.5 - v0,
            s = (du * v2 - dv * u2) * iv,
            q = (dv * u1 - du * v1) * iv;
          if (s < 0 || q < 0 || s + q > 1) continue;
          const d = w0 + s * w1 + q * w2,
            o = y * px + x;
          if (d > Z[o]) Z[o] = d;
        }
    }
    for (let i = 0; i < n; i++) {
      const nx = N[i * 3],
        ny = N[i * 3 + 1],
        nz = N[i * 3 + 2],
        c = nx * wx + ny * wy + nz * wz;
      if (c <= 0) continue;
      const o = i * 5;
      summe[o] += c;
      const e = 0.0035,
        u = U[i] + (nx * ax + ny * ay + nz * az) * e * M,
        v = V[i] + (nx * bx + ny * by + nz * bz) * e * M,
        d = W[i] + c * e,
        xi = floor(u),
        yi = floor(v);
      if (xi >= 0 && yi >= 0 && xi < px && yi < px && d < Z[yi * px + xi] - 0.0012) continue;
      summe[o + 1] += c;
      summe[o + 2] += c * wx;
      summe[o + 3] += c * wy;
      summe[o + 4] += c * wz;
    }
  }
  return summe;
}
async function sicht(teile, alle) {
  // rechte Hälfte zuerst (deren Werte brauchen wir), danach die gespiegelte als Schattenwerfer
  const n = teile.reduce((s, t) => s + t.P.length / 3, 0),
    nQ = teile.reduce((s, t) => s + t.Q.length / 4, 0);
  const P = new Float32Array(new SharedArrayBuffer(n * 24)),
    N = new Float32Array(new SharedArrayBuffer(n * 12)),
    T = new Uint32Array(new SharedArrayBuffer(nQ * 48));
  let o = 0,
    t = 0;
  for (const m of teile) {
    P.set(m.P, o * 3);
    N.set(m.N, o * 3);
    for (let q = 0; q < m.Q.length; q += 4)
      for (const e of [0, 1, 2, 0, 2, 3]) {
        T[t] = m.Q[q + e] + o;
        T[nQ * 6 + t] = T[t] + n;
        t++;
      }
    o += m.P.length / 3;
  }
  for (let i = 0; i < n; i++) {
    P[(n + i) * 3] = -P[i * 3];
    P[(n + i) * 3 + 1] = P[i * 3 + 1];
    P[(n + i) * 3 + 2] = P[i * 3 + 2];
  }
  const k = 4,
    S = await Promise.all(
      Array.from(
        { length: k },
        (_, w) =>
          new Promise((ja, nein) => {
            const a = new Worker(__filename, {
              workerData: {
                P,
                N,
                n,
                T,
                nT: T.length,
                von: floor((alle * w) / k),
                bis: floor((alle * (w + 1)) / k),
                alle,
                px: 1536,
              },
            });
            a.once('message', ja);
            a.once('error', nein);
          }),
      ),
    );
  const hell = new Float32Array(n),
    dir = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    const s = [0, 1, 2, 3, 4].map((c) => S.reduce((x, y) => x + y[i * 5 + c], 0));
    hell[i] = s[0] ? s[1] / s[0] : 0;
    const l = len(s[2], s[3], s[4]);
    for (let c = 0; c < 3; c++) dir[i * 3 + c] = l > 1e-6 ? s[2 + c] / l : N[i * 3 + c];
  }
  o = 0;
  for (const m of teile) {
    const e = o + m.P.length / 3;
    m.hell = hell.slice(o, e);
    m.dir = dir.slice(o * 3, e * 3);
    o = e;
  }
}

// ---------------------------------------------------------------- Plätze für die Seiten

// Gleichmäßig verteilte Plätze: der Reihe nach, jeder mit Mindestabstand zu allen bisherigen
function plaetze(P, n, erlaubt, abstand) {
  const folge = [];
  for (let i = 0; i < n; i++) if (erlaubt(i)) folge.push(i);
  folge.sort((a, b) => streu(a, 17, 3) - streu(b, 17, 3));
  const M = new Map(),
    aus = [],
    key = (x, y, z) =>
      (floor(x / abstand) + 512) * 1048576 + (floor(y / abstand) + 512) * 1024 + floor(z / abstand) + 512;
  for (const i of folge) {
    const x = P[i * 3],
      y = P[i * 3 + 1],
      z = P[i * 3 + 2];
    let frei = true;
    for (let a = -1; a < 2 && frei; a++)
      for (let b = -1; b < 2 && frei; b++)
        for (let c = -1; c < 2 && frei; c++)
          for (const j of M.get(key(x + a * abstand, y + b * abstand, z + c * abstand)) || [])
            if (len(P[j * 3] - x, P[j * 3 + 1] - y, P[j * 3 + 2] - z) < abstand) {
              frei = false;
              break;
            }
    if (!frei) continue;
    const k = key(x, y, z);
    if (!M.has(k)) M.set(k, []);
    M.get(k).push(i);
    aus.push(i);
  }
  return aus;
}
// Reihenfolge der Plätze: jeder nächste liegt möglichst weit weg von allen davor. So ist jeder Anfang der Liste
// gleichmäßig verteilt, auch innerhalb eines Bereichs, und wenige Seiten sitzen nie auf einem Haufen.
function reihen(P, sitze) {
  const D = new Float64Array(sitze.length).fill(1e9),
    aus = [];
  let k = 0,
    best = -1;
  sitze.forEach((i, q) => {
    if (P[i * 3] > best) {
      best = P[i * 3];
      k = q;
    }
  });
  while (aus.length < sitze.length) {
    const i = sitze[k];
    aus.push(i);
    D[k] = -1;
    let weit = -1,
      naechster = 0;
    sitze.forEach((j, q) => {
      if (D[q] < 0) return;
      D[q] = min(D[q], len(P[i * 3] - P[j * 3], P[i * 3 + 1] - P[j * 3 + 1], P[i * 3 + 2] - P[j * 3 + 2]));
      const w = D[q] * (0.88 + 0.24 * streu(j, 5, 11));
      if (w > weit) {
        weit = w;
        naechster = q;
      }
    });
    k = naechster;
  }
  return aus;
}
// Welcher Platz gehört zu welchem Punkt? Kürzester Weg über das Netz, Furchen zählen als Umweg.
function zustaendig(g, P, hoehe, sitze) {
  const D = new Float32Array(g.n).fill(1e9),
    wem = new Int32Array(g.n).fill(-1),
    stufe = 0.0015,
    B = [],
    ab = (i, d) => {
      const b = floor(d / stufe);
      (B[b] || (B[b] = [])).push(i);
    };
  sitze.forEach((i, k) => {
    D[i] = 0;
    wem[i] = k;
    ab(i, 0);
  });
  for (let b = 0; b < B.length; b++)
    for (let q = 0; B[b] && q < B[b].length; q++) {
      const i = B[b][q];
      if (floor(D[i] / stufe) !== b) continue;
      for (let e = g.off[i]; e < g.off[i + 1]; e++) {
        const j = g.nb[e],
          d =
            D[i] +
            len(P[i * 3] - P[j * 3], P[i * 3 + 1] - P[j * 3 + 1], P[i * 3 + 2] - P[j * 3 + 2]) *
              (1 + 9 * (1 - min(hoehe[i], hoehe[j])));
        if (d < D[j] - 1e-7) {
          D[j] = d;
          wem[j] = wem[i];
          ab(j, d);
        }
      }
    }
  return wem;
}

// ---------------------------------------------------------------- Ablauf

const WURZEL = path.join(__dirname, '..', 'thebrain');
async function bauen(ZELLE) {
  const ziel = path.join(WURZEL, 'web', 'modell');
  fs.mkdirSync(ziel, { recursive: true });
  const t0 = Date.now(),
    log = (...a) => console.log(((Date.now() - t0) / 1000).toFixed(1).padStart(5) + ' s ', ...a);
  const WELLE = 0.112; // Abstand der Windungen
  const TIEFE = 0.046; // Tiefe der Furchen
  const SPALT = 0.0038; // halbe Breite des Spalts am Grund einer Furche
  const KUPPE = 0.5; // Anteil der Furchen im Muster
  const FLECK = 220; // kleinere Furchen und Inseln werden mit ihren Nachbarn verbunden

  // 1. Muster der Windungen auf der glatten Grundform
  const muster = faltung(0.0085, WELLE),
    sortiert = Float32Array.from(muster.u).sort(),
    kante = sortiert[floor(KUPPE * muster.n)];
  const zahl = verbinden(muster, kante, FLECK, -1) + verbinden(muster, kante, FLECK, 1);
  muster.u = verteilen(muster.u, muster.g, 2, 0.6);
  log('Faltmuster auf', muster.n, 'Punkten,', zahl, 'kleine Flecken verbunden');
  const abstand = grenzlinie(muster.P, muster.Q, muster.u, kante, 0.05),
    lies = ablesen(muster.P, muster.n, 0.017, [muster.u, muster.tief, halbeBreite(muster, kante, abstand)]);
  // 2. Jede Windung ist ein runder Wulst: oben flach, zum Rand hin fällt sie als Viertelellipse ab. Die Rundung reicht
  // immer bis fast in die Mitte der Furche. So treffen sich zwei Wülste überall in einem schmalen, tiefen Spalt.
  const ort = [0, 0, 0],
    fuss = (x, y, z, d) => {
      const q = gefaelle(grosshirn, x, y, z);
      ort[0] = x - q[0] * d;
      ort[1] = y - q[1] * d;
      ort[2] = z - q[2] * d;
      return ort;
    };
  const wulst = (x, y, z, d) => {
    // Abstand zur gefalteten Fläche; (x, y, z) liegt auf der glatten Form, d ist die Höhe darüber
    const [u, tief, halb] = lies(x, y, z),
      a = abstand(x, y, z),
      innen = clamp((x - 0.03) / 0.06, 0.3, 1),
      h = d - 0.007 * rauschen(x * 5 + 2, y * 5, z * 5);
    if (u > kante) return h - 0.005 * (1 - Math.exp(-((a / 0.022) ** 2))) * innen;
    const T = (TIEFE + 0.03 * clamp(tief, 0, 2)) * innen,
      rund = max(0.012, halb - SPALT),
      v = h + T,
      boden = h + T * 1.08;
    if (v <= 0) return min(a - rund, boden);
    const p = a / rund,
      q = v / T,
      k0 = sqrt(p * p + q * q),
      k1 = sqrt((p / rund) ** 2 + (q / T) ** 2);
    return min((k0 * (k0 - 1)) / k1, boden);
  };
  const UNTEN = -0.135,
    OBEN = 0.02,
    relief = (x, y, z) => {
      const d = grosshirn(x, y, z);
      if (d > OBEN || d < UNTEN) return d > 0 ? d : d - UNTEN - 0.02;
      const f = fuss(x, y, z, d);
      return wulst(f[0], f[1], f[2], d);
    };
  const hirn = netz(relief, [-0.06, -0.72, -1.12], [0.9, 0.86, 1.06], ZELLE, (x, y, z) => {
      const d = grosshirn(x, y, z);
      return d > OBEN ? d - OBEN : d < UNTEN ? d - UNTEN : 0;
    }),
    g = nachbarn(hirn, true),
    n = g.n;
  hirn.P = glaetten(schieben(hirn.P, g, 0.4), g, 3);
  hirn.N = normalenGlaetten(normalen(hirn.P, hirn.Q), g, 2);
  log('Windungen geformt:', n, 'Punkte');
  const N0 = new Float32Array(n * 3),
    D = new Float32Array(n),
    glatt = new Float32Array(n * 3),
    hoehe = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const q = i * 3,
      x = hirn.P[q],
      y = hirn.P[q + 1],
      z = hirn.P[q + 2],
      d = grosshirn(x, y, z),
      f = fuss(x, y, z, d),
      r = gefaelle(grosshirn, x, y, z),
      u = lies(f[0], f[1], f[2])[0];
    for (let c = 0; c < 3; c++) {
      N0[q + c] = r[c];
      glatt[q + c] = f[c];
    }
    D[i] = (u > kante ? -1 : 1) * abstand(f[0], f[1], f[2]);
    hoehe[i] = clamp(1 + (d - 0.004) / 0.075, 0, 1);
  }
  log('Höhen vermessen');

  // Kleinhirn mit feinen Blättern, Stamm glatt
  const klein = netz(kleinhirn, [-0.02, -0.8, -0.92], [0.66, -0.18, -0.16], ZELLE * 0.8),
    gk = nachbarn(klein, true),
    nk = gk.n;
  klein.P = schieben(schieben(klein.P, gk, 0.5), gk, 0.5);
  const Nk = normalenGlaetten(normalen(klein.P, klein.Q), gk, 6),
    hk = new Float32Array(nk);
  for (let i = 0; i < nk; i++) {
    const q = i * 3,
      x = klein.P[q],
      y = klein.P[q + 1],
      z = klein.P[q + 2],
      a = atan2(y + 0.44, -(z + 0.26)) + 0.1 * rauschen(x * 5, y * 5, z * 5) + 0.1 * x;
    const blatt = pow(abs(sin(a * 30)), 0.6),
      lappen = pow(abs(sin(a * 5)), 0.28),
      m = -(1 - blatt) * 0.011 - (1 - lappen) * 0.026;
    for (let c = 0; c < 3; c++) klein.P[q + c] += Nk[q + c] * m;
    hk[i] = min(blatt, 0.25 + 0.75 * lappen);
  }
  klein.N = normalen(klein.P, klein.Q);
  const ast = netz(stamm, [-0.02, -1.16, -0.52], [0.22, -0.14, 0.08], ZELLE * 1.7),
    ga = nachbarn(ast, true);
  ast.P = schieben(schieben(ast.P, ga, 0.5), ga, 0.5);
  ast.N = normalenGlaetten(normalen(ast.P, ast.Q), ga, 3);
  log('Kleinhirn', nk, 'und Stamm', ga.n, 'Punkte');

  await sicht([hirn, klein, ast], 192);
  hirn.hell = verteilen(hirn.hell, g, 3, 0.6);
  hirn.dir = normalenGlaetten(hirn.dir, g, 3);
  log('Licht und Schatten gemessen');

  const sitzC = reihen(
    hirn.P,
    plaetze(
      hirn.P,
      n,
      (i) => {
        const q = i * 3,
          x = hirn.P[q],
          nx = N0[q];
        return (
          D[i] < 0.004 &&
          !(x < 0.055 && nx < 0.3) &&
          nx > -0.25 &&
          N0[q + 1] > -0.62 &&
          kleinhirn(x, hirn.P[q + 1], hirn.P[q + 2]) > 0.05
        );
      },
      0.0275,
    ),
  );
  const sitzB = reihen(
    klein.P,
    plaetze(
      klein.P,
      nk,
      (i) => {
        const q = i * 3,
          p = klein.P;
        return (
          hk[i] > 0.55 &&
          p[q] > 0.02 &&
          Nk[q + 1] < 0.55 &&
          Nk[q + 2] < 0.3 &&
          grosshirn(p[q], p[q + 1], p[q + 2]) > 0.02 &&
          stamm(p[q], p[q + 1], p[q + 2]) > 0.03
        );
      },
      0.045,
    ),
  );
  const wem = zustaendig(g, glatt, hoehe, sitzC);
  log('Plätze', sitzC.length, 'und', sitzB.length);

  // Ausgabe: was über die Mitte ragt, weglassen (das zeichnet die andere Hälfte), Punkte in der Reihenfolge der Nutzung,
  // als Unterschiede in Byte-Ebenen
  const teile = [
    { m: hirn, h: hoehe, wem, fort: (i) => hirn.P[i * 3] < -0.004 },
    { m: klein, h: hk, code: 65534, fort: (i) => klein.P[i * 3] < -0.004 },
    { m: ast, code: 65533, fort: (i) => ast.P[i * 3] < -0.004 },
  ];
  const pos = [],
    nor = [],
    att = [],
    sitz = [],
    idx = [],
    ranges = [];
  for (const t of teile) {
    const { P: p, N, Q, hell, dir } = t.m,
      neu = new Int32Array(p.length / 3).fill(-1),
      start = idx.length;
    const nimm = (i) => {
      if (neu[i] < 0) {
        const q = i * 3;
        neu[i] = pos.length / 3;
        pos.push(max(0, p[q]), p[q + 1], p[q + 2]);
        nor.push(N[q], N[q + 1], N[q + 2], dir[q], dir[q + 1], dir[q + 2]);
        att.push(t.h ? t.h[i] : 1, hell[i]);
        sitz.push(t.code || t.wem[i]);
      }
      return neu[i];
    };
    for (let q = 0; q < Q.length; q += 4) {
      const v = [Q[q], Q[q + 1], Q[q + 2], Q[q + 3]];
      if (v.every(t.fort)) continue;
      const [a, b, c, d] = v.map(nimm);
      idx.push(a, b, c, a, c, d);
    }
    ranges.push([start, idx.length - start]);
  }
  const nV = pos.length / 3,
    S = 1.25,
    zz = (v) => (v << 1) ^ (v >> 31),
    okta = (x, y, z) => {
      const l = abs(x) + abs(y) + abs(z) || 1;
      x /= l;
      y /= l;
      return z < 0 ? [(1 - abs(y)) * (x >= 0 ? 1 : -1), (1 - abs(x)) * (y >= 0 ? 1 : -1)] : [x, y];
    };
  const ebenen = (A) => {
    const b = Buffer.from(A.buffer, A.byteOffset, A.byteLength),
      w = A.BYTES_PER_ELEMENT,
      m = A.length,
      o = Buffer.alloc(b.length);
    for (let i = 0; i < m; i++) for (let k = 0; k < w; k++) o[k * m + i] = b[i * w + k];
    return o;
  };
  const folge = (Art, m, f) => {
    const A = new Art(m);
    let l = 0;
    for (let i = 0; i < m; i++) {
      const v = f(i);
      A[i] = zz(v - l);
      l = v;
    }
    return A;
  };
  const p14 = (v) => round(clamp(v / S, -1, 1) * 8191),
    okN = [],
    okD = [];
  for (let i = 0; i < nV; i++) {
    const q = i * 6;
    okN.push(okta(nor[q], nor[q + 1], nor[q + 2]));
    okD.push(okta(nor[q + 3], nor[q + 4], nor[q + 5]));
  }
  const byte = (f) => {
    const A = Buffer.alloc(nV);
    let l = 0;
    for (let i = 0; i < nV; i++) {
      const v = f(i);
      A[i] = (v - l) & 255;
      l = v;
    }
    return A;
  };
  const orte = [...sitzC.map((i) => [hirn.P, N0, i]), ...sitzB.map((i) => [klein.P, Nk, i])],
    sp = new Int16Array(orte.length * 6);
  orte.forEach(([p, N, i], k) => {
    for (let c = 0; c < 3; c++) {
      sp[k * 6 + c] = round(clamp(p[i * 3 + c] / S, -1, 1) * 32767);
      sp[k * 6 + 3 + c] = round(clamp(N[i * 3 + c], -1, 1) * 32767);
    }
  });
  const kopf = { v: 2, nV, nI: idx.length, scale: S, ranges, slotsC: sitzC.length, slotsB: sitzB.length };
  if (![...pos, ...nor, ...att].every(Number.isFinite)) throw new Error('Das Netz enthält ungültige Zahlen.');
  const roh = Buffer.concat(
    [0, 1, 2]
      .map((c) => ebenen(folge(Uint16Array, nV, (i) => p14(pos[i * 3 + c]))))
      .concat(
        [0, 1].map((c) => ebenen(folge(Uint16Array, nV, (i) => round(okN[i][c] * 2047)))),
        [0, 1].map((c) => byte((i) => round(okD[i][c] * 127))),
        [0, 1].map((c) => byte((i) => round(clamp(att[i * 2 + c], 0, 1) * 255))),
        [ebenen(Uint16Array.from(sitz)), ebenen(folge(Uint32Array, idx.length, (i) => idx[i])), ebenen(sp)],
      ),
  );
  const nah = sitzC.map(() => new Set());
  for (let q = 0; q < hirn.Q.length; q += 4)
    for (let e = 0; e < 4; e++) {
      const a = wem[hirn.Q[q + e]],
        b = wem[hirn.Q[q + ((e + 1) % 4)]];
      if (a !== b && a >= 0 && b >= 0) {
        nah[a].add(b);
        nah[b].add(a);
      }
    }
  const kurz = (v) => +v.toFixed(3),
    platz = {
      version: 1,
      kleinhirn: sitzB.length,
      plaetze: sitzC.map((i, k) => [
        ...[0, 1, 2].map((c) => kurz(hirn.P[i * 3 + c])),
        kurz(N0[i * 3]),
        [...nah[k]].sort((a, b) => a - b),
      ]),
    };
  fs.writeFileSync(path.join(WURZEL, 'plaetze.json'), JSON.stringify(platz).replace(/\]\],/g, ']],\n') + '\n');
  const gz = zlib.gzipSync(roh, { level: 9 });
  fs.writeFileSync(path.join(ziel, 'gehirn.bin.gz'), gz);
  fs.writeFileSync(path.join(ziel, 'gehirn.json'), JSON.stringify(kopf));
  log(
    'Fertig:',
    nV,
    'Punkte,',
    idx.length / 3,
    'Dreiecke, roh',
    (roh.length / 1e6).toFixed(2),
    'MB, gepackt',
    (gz.length / 1e6).toFixed(2),
    'MB',
  );
}

if (isMainThread)
  bauen(+(process.argv[2] || 0.0068)).catch((e) => {
    console.error(e);
    process.exit(1);
  });
else parentPort.postMessage(sichtArbeit(workerData));
