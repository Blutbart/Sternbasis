// Die Form des Gehirns: Netz, Plätze, glatte Hülle, Kleinhirn und Stamm. Hier wird nur gerechnet, nichts gezeichnet.
// Die Dateien in gehirn/ enthalten die rechte Hälfte der Großhirnrinde, die linke ist ihr Spiegelbild.
// Einheit 95 mm, x nach rechts, y nach vorn, z nach oben.
import { add, clamp, cross, dot, length, sub, unit } from './raum.js';

export const MM = 1 / 95;
export const GAP = 1.2 * MM; // so weit rückt jede Hälfte von der Mitte ab
export const FLOOR = -0.879;
// Platznummern ohne Platz: Kleinhirn, Stamm. 2047 ist weit weg von jedem
export const BACK = 2046;
export const STEM = 2045;
const TYPES = { int16: Int16Array, int8: Int8Array, uint8: Uint8Array, uint16: Uint16Array, uint32: Uint32Array };
const TILT = 24 * Math.PI / 180, BACK_AT = [0, -47, -47], MIDDLE = [0, -3, -1]; // Kleinhirn: Neigung, Mitte in mm

// --- Laden -----------------------------------------------------------------------------------------------------------
let modelPromise = null;

export function loadBrain() {
  const fetched = async (name) => {
    const response = await fetch(`/static/gehirn/${name}`);
    if (!response.ok) throw new Error(response.status === 404 ? 'Die Form des Gehirns fehlt in dieser Fassung der App.' : `${name}: ${response.status}`);
    return response;
  };
  modelPromise ??= Promise.all([fetched('form.json').then((r) => r.json()), fetched('form.bin.gz').then((r) => r.arrayBuffer())])
    .then(([head, data]) => unpackBrain(head, data)).catch((error) => {
      modelPromise = null;
      throw error;
    });
  return modelPromise;
}

/** Aus den beiden Dateien wird die Form mit allem, was sich aus ihr ergibt. */
export function unpackBrain(head, data) {
  const part = (name) => {
    const [at, count, type] = head.teile[name];
    return new TYPES[type](data, at, count);
  };
  const place = part('platz'), up = part('platz_t'), aside = part('platz_x'), count = head.plaetze;
  /** Ort im Raum aus einer Zeile des Netzes. side: 1 = rechts, -1 = links */
  const spot = (list, i, side) => [side * (list[i * 4] / 32767 + GAP), list[i * 4 + 1] / 32767, list[i * 4 + 2] / 32767];
  const turned = (list, i, side) => unit([side * list[i * 4], list[i * 4 + 1], list[i * 4 + 2]]);
  const seats = Array.from({ length: 2 * count }, (_, s) => {
    const i = s >> 1, side = s & 1 ? -1 : 1, t = turned(up, i, side), x = turned(aside, i, side);
    return { p: spot(place, i, side), t, x: unit(add(x, t, -dot(x, t))) };
  });
  const hull = part('huelle'), out = part('huelle_n'), bark = [1, -1].flatMap((side) => Array.from({ length: hull.length / 4 }, (_, i) => ({ p: spot(hull, i, side), n: turned(out, i, side) })));
  const base = buildBase(bark), model = { head, part, spot, turned, count, seats, base, wide: head.weit ?? count };
  model.hullAt = createHull([bark, ...base.skins].flatMap((own, _, all) => open(own, all.filter((other) => other !== own))));
  model.hit = createHit(model);
  return model;
}

/** Rinde, Kleinhirn und Stamm liegen dicht beieinander. In die Spalten dazwischen kommt keine Kamera, und dort steht auch nichts.
 *  Von own bleibt, was freien Himmel über sich hat, mit so viel Luft (air) zu den anderen. */
function open(own, others, air = 0) {
  const covers = others.map(createHull);
  return own.filter(({ p, n }) => covers.every((at) => [0, 0.02, 0.05, 0.1, 0.16].every((high) => at(add(p, n, high)).h > air)));
}

/** Glatte Hülle über Kuppen, Kleinhirn und Stamm: setzt einen Punkt darauf. n: Richtung nach außen, h: Höhe über der Hülle */
function createHull(skin) {
  const count = skin.length, at = new Float64Array(count * 6), weight = new Float64Array(count);
  skin.forEach(({ p, n }, i) => at.set([...p, ...n], i * 6));
  return (p) => {
    let nx = 0, ny = 0, nz = 0, all = 0;
    for (let i = 0; i < count; i++) {
      const k = i * 6, d = (at[k] - p[0]) ** 2 + (at[k + 1] - p[1]) ** 2 + (at[k + 2] - p[2]) ** 2, w = weight[i] = 1 / (d + 0.006) ** 3;
      nx += at[k + 3] * w;
      ny += at[k + 4] * w;
      nz += at[k + 5] * w;
      all += w;
    }
    const n = unit([nx, ny, nz]);
    let h = 0;
    for (let i = 0; i < count; i++) h += weight[i] * ((at[i * 6] - p[0]) * n[0] + (at[i * 6 + 1] - p[1]) * n[1] + (at[i * 6 + 2] - p[2]) * n[2]);
    return { p: add(p, n, h / all), n, h: -h / all };
  };
}

// --- Strahl auf die Form ------------------------------------------------------------------------------------------------
/** Wo ein Strahl zuerst auftrifft. Es genügt das grobe Netz. seat: nächster Platz der getroffenen Stelle, -1 = keiner */
function createHit(model) {
  let rough = null, indices = null, seatOf = null;
  return (o, r) => {
    if (!rough) {
      const list = model.part('grob_p');
      rough = new Float32Array((list.length / 4) * 3);
      seatOf = new Int16Array(list.length / 4);
      for (let i = 0; i < seatOf.length; i++) {
        for (let k = 0; k < 3; k++) rough[i * 3 + k] = list[i * 4 + k] / 32767;
        seatOf[i] = list[i * 4 + 3];
      }
      indices = model.part('grob_i');
    }
    let best = { t: Infinity, seat: -1, back: false };
    for (const side of [1, -1]) {
      const found = nearest(rough, indices, [side * o[0] - GAP, o[1], o[2]], [side * r[0], r[1], r[2]], best.t);
      if (!found) continue;
      const seat = seatOf[indices[found.at]];
      best = { t: found.t, seat: seat < model.count ? 2 * seat + (side < 0 ? 1 : 0) : -1, back: false };
    }
    const { positions, indices: rings, kinds } = model.base, found = nearest(positions, rings, o, r, best.t);
    if (found) best = { t: found.t, seat: -1, back: kinds[rings[found.at]] === BACK };
    return best.t < Infinity ? { ...best, p: add(o, r, best.t) } : null;
  };
}

/** Das nächste getroffene Dreieck (Möller und Trumbore), null: keines näher als far */
function nearest(p, index, [ox, oy, oz], [rx, ry, rz], far) {
  let best = far, at = -1;
  for (let k = 0; k < index.length; k += 3) {
    const a = index[k] * 3, b = index[k + 1] * 3, c = index[k + 2] * 3, ax = p[a], ay = p[a + 1], az = p[a + 2];
    const e1x = p[b] - ax, e1y = p[b + 1] - ay, e1z = p[b + 2] - az, e2x = p[c] - ax, e2y = p[c + 1] - ay, e2z = p[c + 2] - az;
    const hx = ry * e2z - rz * e2y, hy = rz * e2x - rx * e2z, hz = rx * e2y - ry * e2x, d = e1x * hx + e1y * hy + e1z * hz;
    if (d < 1e-12 && d > -1e-12) continue;
    const f = 1 / d, sx = ox - ax, sy = oy - ay, sz = oz - az, u = f * (sx * hx + sy * hy + sz * hz);
    if (u < 0 || u > 1) continue;
    const qx = sy * e1z - sz * e1y, qy = sz * e1x - sx * e1z, qz = sx * e1y - sy * e1x, v = f * (rx * qx + ry * qy + rz * qz);
    if (v < 0 || u + v > 1) continue;
    const t = f * (e2x * qx + e2y * qy + e2z * qz);
    if (t > 1e-4 && t < best) {
      best = t;
      at = k;
    }
  }
  return at < 0 ? null : { t: best, at };
}

// --- Kleinhirn und Stamm ----------------------------------------------------------------------------------------------------
const PROFILE = [[0, -1, 0], [0.9, -1, 0.1], [0.965, -0.8, 0.6], [0.99, -0.4, 0.35], [1, 0, 0.25], [0.99, 0.4, 0.35], [0.965, 0.8, 0.6], [0.9, 1, 0.1], [0, 1, 0]]; // Querschnitt einer Scheibe: Breite, Höhe, Licht
const LAMELLAE = 15, RINGS = 17, WIDE = 47, DEEP = 30, TALL = 24.5;
const cos = Math.cos(TILT), sin = Math.sin(TILT);
const tilted = ([x, y, z]) => [x, y * cos - z * sin, y * sin + z * cos];
const small = (p) => p.map((v, i) => (v - MIDDLE[i]) * MM);
/** Rand des Kleinhirns in seiner eigenen Lage: hinten in der Mitte leicht eingezogen */
const rim = (angle, share) => {
  const x = WIDE * share * Math.cos(angle), y = DEEP * share * Math.sin(angle);
  return [x, y < 0 ? y * (1 - 0.16 * Math.exp(-((x / 7) ** 2))) : y];
};
const share = (z) => Math.sqrt(Math.max(0, 1 - (z / TALL) ** 2));
const inPlace = (p) => small(tilted(p).map((v, i) => v + BACK_AT[i]));
/** Der Stamm in mm: Höhe → Halbmesser und Mitte */
const stemAt = (z) => ({ r: 11.5 + 4 * Math.exp(-(((z + 48) / 11) ** 2)) + (z < -66 ? 9 * ((-66 - z) / 18) ** 2 : 0), y: z > -66 ? -20 - 0.12 * (-30 - z) : -24.3 });

/** Kleinhirn als Paket aus Scheiben, Stamm als Säule aus Ringen, dazu ihre Lichtlinien, Plätze und Punkte für die Hülle. bark: Punkte der Rinde darüber */
function buildBase(bark) {
  const positions = [], normals = [], looks = [], kinds = [], indices = [], lines = [], back = [], stem = [];
  const disc = ({ sx, sy, z, dz, steps, edge, cy = 0, tilt, kind, light }) => {
    const first = positions.length / 3, row = steps + 1;
    for (const [w, h, glow] of PROFILE) {
      for (let i = 0; i <= steps; i++) {
        const a = (i / steps) * 2 * Math.PI, c = Math.cos(a), s = Math.sin(a), n = unit([(c / sx) * 20, (s / sy) * 20, h * (Math.abs(h) > 0.9 ? 3.2 : 0.9)]);
        let x = Math.sign(c) * Math.abs(c) ** (2 / edge) * sx * w, y = Math.sign(s) * Math.abs(s) ** (2 / edge) * sy * w;
        if (tilt && y < 0) y *= 1 - 0.16 * Math.exp(-((x / 7) ** 2));
        positions.push(...(tilt ? inPlace([x, y, z + h * dz]) : small([x, y + cy, z + h * dz])));
        normals.push(...(tilt ? tilted(n) : n));
        looks.push(0.06, w > 0.85 ? 0.3 : 0.06, light * glow, 0);
        kinds.push(kind);
      }
    }
    for (let j = 0; j < PROFILE.length - 1; j++) {
      for (let i = 0; i < steps; i++) {
        const a = first + j * row + i;
        indices.push(a, a + 1, a + row + 1, a, a + row + 1, a + row);
      }
    }
  };
  for (let k = 0; k < LAMELLAE; k++) {
    const z = -21 + 3 * k, r = share(z), f = k % 5 ? 1 : 0.97;
    disc({ sx: WIDE * r * f, sy: DEEP * r, z, dz: 1.05, steps: 88, edge: 2.2, tilt: true, kind: BACK, light: k % 3 ? 1 : 0.15 });
    if (k < LAMELLAE - 1 && k % 3 === 1) {
      const wide = share(z + 1.5) * 0.955;
      lines.push({ points: Array.from({ length: 121 }, (_, i) => inPlace([...rim((i / 120) * 2 * Math.PI, wide), z + 1.5])), width: 0.42 * MM, kind: BACK });
    }
    if (k % 2) continue;
    for (let i = 0; i < 18; i++) {
      const a = ((i + 0.5) / 18) * 2 * Math.PI, n = unit([Math.cos(a) / WIDE, Math.sin(a) / DEEP, z / TALL / TALL]);
      back.push({ p: inPlace([...rim(a, r), z]), n: tilted(n) });
    }
  }
  for (let k = 0; k < RINGS; k++) {
    const z = -30 - 3.3 * k;
    if (z <= -84) break;
    const { r, y } = stemAt(z), wide = r * (k % 2 ? 1 : 0.9);
    disc({ sx: wide, sy: wide, z, dz: 1.35, steps: 56, edge: 2, cy: y, tilt: false, kind: STEM, light: 0.9 });
    if (k % 2 === 0) {
      lines.push({ points: Array.from({ length: 81 }, (_, i) => small([r * 0.95 * Math.cos((i / 80) * 2 * Math.PI), r * 0.95 * Math.sin((i / 80) * 2 * Math.PI) + y, z - 1.65])), width: 0.34 * MM, kind: STEM });
    }
    if (z < -52) for (let i = 0; i < 8; i++) {
      const a = (i / 8) * 2 * Math.PI, n = [Math.cos(a), Math.sin(a), 0];
      stem.push({ p: small([r * n[0], r * n[1] + y, z]), n });
    }
  }
  return { positions: new Float32Array(positions), normals: new Float32Array(normals), looks: new Float32Array(looks), kinds: new Float32Array(kinds), indices: new Uint16Array(indices), lines, skins: [back, stem], shelves: shelves(bark) };
}

/** 124 Plätze je Hälfte am Rand der Scheiben, hinten und an der Seite, wo sie nicht unter der Rinde liegen. Jeder Anfang der Liste ist gut verteilt. */
function shelves(bark) {
  let free = [];
  for (let k = 1; k < LAMELLAE - 1; k++) {
    const z = -21 + 3 * k, r = share(z), steps = Math.floor((r * 62) / 3.1);
    for (let i = 0; i < steps; i++) {
      const a = -Math.PI / 2 + ((i + 0.6 + (k % 2) * 0.4) / steps) * 1.72, [x, y] = rim(a, r), t = tilted(unit([Math.cos(a) / WIDE, Math.sin(a) / DEEP, z / TALL / TALL * 0.5]));
      if (x > 1.6) free.push({ p: inPlace([x, y, z]), n: t, t });
    }
  }
  free = open(free, [bark], 2 * MM);
  const order = [free.splice(Math.floor(free.length / 2), 1)[0]], gap = free.map((s) => length(sub(s.p, order[0].p)));
  while (order.length < 124 && free.length) {
    const i = gap.indexOf(Math.max(...gap)), [next] = free.splice(i, 1);
    gap.splice(i, 1);
    order.push(next);
    free.forEach((s, j) => { gap[j] = Math.min(gap[j], length(sub(s.p, next.p))); });
  }
  const level = tilted([0, 0, 1]);
  return order.flatMap(({ p, t }) => [1, -1].map((side) => {
    const up = [side * t[0], t[1], t[2]];
    return { p: [side * p[0], p[1], p[2]], t: up, x: unit(cross(level, up)) };
  }));
}

/** Platz einer Regelseite: rund um den Stamm, unten, wo er frei steht */
export function pillar(i, count) {
  const rows = Math.ceil(count / 8), row = i % rows, inRow = Math.ceil((count - row) / rows), a = Math.PI / 2 + ((Math.floor(i / rows) + row * 0.5) / inRow) * 2 * Math.PI;
  const z = -76 + 7 * clamp(row, 0, 2) - 0.1 * row, { r, y } = stemAt(z), t = [Math.cos(a), Math.sin(a), 0];
  return { p: small([r * t[0], r * t[1] + y, z]), t, x: [-t[1], t[0], 0] };
}

const TILE = 0.048; // ein Fünftel der Linien auf dem Boden
let tiles = [];
/** Platz eines Originals: Kacheln auf dem Boden, vom Stamm nach außen */
export function tile(i) {
  for (let reach = 12; tiles.length <= i; reach *= 2) {
    tiles = [];
    for (let x = -reach; x < reach; x++) for (let y = -reach; y < reach; y++) {
      const p = [(x + 0.5) * TILE, (y + 0.5) * TILE, FLOOR], far = Math.hypot(p[0], p[1] + 0.22);
      if (far > 0.3 && far < reach * TILE - 0.22) tiles.push({ p, far });
    }
    tiles.sort((a, b) => a.far - b.far);
  }
  return { p: tiles[i].p, t: [0, 0, 1], x: [1, 0, 0] };
}
