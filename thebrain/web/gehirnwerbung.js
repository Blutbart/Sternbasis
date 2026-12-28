// Werbung an den Häusern: Plakat an der freien Seite, Leuchtschrift an der Ecke, Reklame auf dem Dach, Litfaßsäule davor, Bautafeln auf freien Plätzen.
// Hier entsteht nur, was wo hängt und welche Flächen es hat. Gemalt wird in gehirnplakat.js.
import { PARTNERS } from './farben.js';
import { GAP, MM } from './gehirnform.js';
import { NOWHERE, hitHome } from './gehirnstadt.js';
import { add, clamp, cross, dot, hash, length, lerp, sequence, sub, unit } from './raum.js';

/** Aufteilung eines Blatts in Punkten: oben der Schriftzug, darunter das Plakat, unten die Litfaßsäule */
export const SHEET = { wide: 512, high: 1024, strip: 112, board: 656, column: 256 };
export const AD = 13; // Zahlen je Ecke, siehe gehirnshader.js
const FRAME = 0.12; // Rahmen des Plakats mit seinen Lampen, in mm
const CASE = 0, BOARD = 1, STRIP = 2, COLUMN = 3, GLOW = 4; // Arten von Flächen, wie in gehirnshader.js
const LOT_GAP = 0.16, LOT_CLEAR = 0.075; // Abstand der Bautafeln voneinander und zu Häusern
const minus = (v) => v.map((x) => -x);

/** So hoch ist das Plakat auf dem Blatt, damit nichts verzerrt */
export const boardHigh = (ad) => Math.min(SHEET.board, Math.round((SHEET.wide * (ad.h - FRAME)) / (ad.w - FRAME)));

/** measure(text): Maß des Schriftzugs { px, wide, high } in Punkten auf dem Blatt */
export function createAds(model, scene, { homes }, measure) {
  const plans = new Map(), columns = [];
  let grid = null, lots = null;
  const dice = (home, k) => {
    const z = sequence(home.seed + k * 7919);
    z();
    return z();
  };
  /** Blickt von der Stelle o in Richtung n: wie viele mm sind frei? */
  const free = (home, o, n) => (hitHome(homes, o, n, 0.14, (other) => other !== home && other.point.kind !== 'raw')?.t ?? 0.14) / MM;

  /** Die nächste Ecke des Netzes, die nach t zeigt, höchstens 2,4 mm von p entfernt. Dort steht eine Säule gerade. */
  function level(p, t) {
    const cell = 2.4 * MM, list = model.part('grob_p'), out = model.part('grob_n'), key = (x, y, z) => `${Math.floor(x / cell)},${Math.floor(y / cell)},${Math.floor(z / cell)}`;
    if (!grid) {
      grid = new Map();
      for (let i = 0; i < list.length / 4; i++) {
        const k = key(list[i * 4] / 32767, list[i * 4 + 1] / 32767, list[i * 4 + 2] / 32767);
        if (grid.has(k)) grid.get(k).push(i);
        else grid.set(k, [i]);
      }
    }
    const side = p[0] < 0 ? -1 : 1, [x, y, z] = [side * p[0] - GAP, p[1], p[2]];
    let best = null, most = 0.6;
    for (let n = 0; n < 27; n++) {
      for (const i of grid.get(key(x + ((n % 3) - 1) * cell, y + ((Math.floor(n / 3) % 3) - 1) * cell, z + (Math.floor(n / 9) - 1) * cell)) ?? []) {
        const at = model.spot(list, i, side), far = length(sub(at, p)) / MM;
        if (far > 2.4) continue;
        const up = model.turned(out, i, side), worth = dot(up, t) + 0.25 * dot(sub(at, p), t) / MM - 0.05 * far;
        if (worth > most) [most, best] = [worth, { p: at, n: up }];
      }
    }
    return best;
  }

  /** Was an einem Haus hängt. ads: { kind, o Mitte, u rechts, v oben, n nach vorn, w und h halbe Größe, d halbe Dicke, both beidseitig } in mm */
  function planOf(home) {
    if (!plans.has(home)) plans.set(home, home.lot ? planLot(home) : planHome(home));
    return plans.get(home);
  }

  function planHome(home) {
    const { p, t, x, steps, point } = home, y = cross(t, x), wide = home.wide / MM, deep = home.deep / MM, high = home.high / MM;
    const sides = [[x, deep, wide], [minus(x), deep, wide], [y, wide, deep], [minus(y), wide, deep]].map(([n, across, back]) => {
      const q = cross(t, n);
      let open = 14;
      for (const z of [0.3, 0.62]) for (const e of [-0.3, 0, 0.3]) open = Math.min(open, free(home, add(add(add(p, t, home.high * z), n, back * 0.5 * MM), q, e * across * MM), n));
      return { n, q, across, back, open };
    }).sort((a, b) => b.open - a.open);
    const [front] = sides, { n, q, across } = front, [, , share] = steps[0], first = share * high, face = front.back / 2, strip = measure(point.title), ratio = strip.wide / strip.high;
    const at = (z, out, aside = 0) => add(add(add(p, t, z * MM), n, out * MM), q, aside * MM);
    const w = across * 0.84, h = Math.min(w * 1.28, first * 0.62), middle = Math.max(h / 2 + 0.1, Math.min(first * 0.6, first - 0.4 - h / 2)), ads = [{ kind: BOARD, o: at(middle, face + 0.09), u: q, v: t, n, w: w / 2, h: h / 2, d: 0.05 }], stops = [middle * MM];
    if (!home.sign || high > 7 || dice(home, 2) < 0.62) { // Leuchtschrift, hochkant an der Ecke
      const b = clamp(Math.min(0.62 * first, 4.2) / ratio, Math.min(0.24, (0.86 * first) / ratio), 0.95), long = b * ratio, side = dice(home, 3) < 0.5 ? -1 : 1, z = Math.max(long / 2 + 0.15, Math.min(first - 0.3 - long / 2, first * 0.56));
      ads.push({ kind: STRIP, o: at(z, face + 0.12 + b / 2, side * (across / 2 - 0.05)), u: minus(t), v: cross(t, q), n: q, w: long / 2, h: b / 2, d: 0.045, both: true, blade: true });
    }
    if (home.sign) {
      const top = steps.at(-1)[0], b = clamp(Math.min(across * top * 1.45, 2.9) / ratio, 0.22, 0.85), z = high + 0.4 + b / 2; // über allem, was auf dem Dach steht
      ads.push({ kind: STRIP, o: at(z, front.back * top * 0.28), u: q, v: t, n, w: (b * ratio) / 2, h: b / 2, d: 0.04, both: true, posts: { foot: at(high, front.back * top * 0.28 - 0.07), high: 0.4 + b * 0.8, apart: 0.36 * b * ratio } });
      stops.push(z * MM);
    }
    const targets = point.kind === 'page' ? linked(point) : [], column = targets.length > 2 ? place(home, front) : null;
    if (column) columns.push(column);
    return { front, ads, stops, strip, column, targets: column ? targets.slice(0, 4) : [] };
  }

  /** Verlinkte Seiten, die nächste zuerst: { home, far in mm } */
  function linked(point) {
    const own = homes[point.gid], seen = new Set([point]), out = [];
    for (const { point: other } of scene.near[point.gid] ?? []) {
      if (seen.has(other) || (other.kind !== 'page' && other.kind !== 'source')) continue;
      seen.add(other);
      out.push({ home: homes[other.gid], far: length(sub(homes[other.gid].p, own.p)) / MM });
    }
    return out.sort((a, b) => a.far - b.far);
  }

  /** Ebener Platz für eine Litfaßsäule vor dem Haus, auf dem sie niemandem im Weg steht. Findet sich keiner, gibt es keine. */
  function place(home, { n, q, across, back }) {
    const { p, t } = home, round = homes.filter((other) => other && other.point.kind !== 'raw' && length(sub(other.p, p)) < 0.16);
    let best = null, most = 0;
    for (const angle of [0, 0.45, -0.45, 0.9, -0.9, 1.4, -1.4]) {
      for (const far of [1.15, 1.5]) {
        const d = add(n.map((v) => v * Math.cos(angle)), q, Math.sin(angle)), found = level(add(p, d, (Math.max(back, across) / 2 + far) * MM), t);
        if (!found) continue;
        const fall = Math.abs(dot(sub(found.p, p), t)) / MM, upright = dot(found.n, t), worth = upright - Math.abs(angle) * 0.12 - fall * 0.1;
        if (upright < 0.8 || fall > 1.4 || worth <= most) continue;
        const beside = (other) => {
          const v = sub(found.p, other.p);
          return length(add(v, other.t, -dot(v, other.t))) < Math.max(other.wide, other.deep) / 2 + 0.62 * MM;
        };
        if (round.some(beside) || columns.some((other) => length(sub(other.p, found.p)) < 0.03)) continue;
        [most, best] = [worth, { p: found.p, t: unit(add(found.n, t)) }];
      }
    }
    return best;
  }

  /** Bautafeln auf freien Plätzen. Wer dort heranzoomt, steht nicht im Leeren. */
  function allLots() {
    if (lots) return lots;
    lots = [];
    const { seats, count, wide } = model, taken = homes.filter((home) => home?.point.kind === 'page'), pages = new Set(taken.map((home) => home.point.seat)).size, all = 2 * wide;
    const shared = (a, b) => (b ? shared(b, a % b) : a);
    let stride = Math.round(all * 0.382);
    while (shared(stride, all) > 1) stride++; // teilerfremd: So kommt jeder Platz genau einmal dran, gut gemischt
    const apart = (a, b, far) => Math.abs(a[0] - b[0]) < far && Math.abs(a[1] - b[1]) < far && length(sub(a, b)) < far;
    for (let k = 0; k < all; k++) {
      const s = (k * stride) % all, { p, t, x } = seats[s];
      if (p[2] < -0.42 || (p[0] / 0.495) ** 2 + ((p[1] + 0.463) / 0.36) ** 2 + ((p[2] + 0.484) / 0.32) ** 2 < 2) continue; // unten und am Kleinhirn sieht sie niemand
      if (lots.some((lot) => apart(lot.p, p, LOT_GAP)) || taken.some((home) => apart(home.p, p, LOT_CLEAR))) continue;
      const y = cross(t, x), out = unit(p), n = Math.abs(dot(x, out)) < Math.abs(dot(y, out)) ? x : y, region = scene.region.charCodeAt(s) - 65, seed = hash(`Bauplatz ${s}`);
      lots.push({ lot: true, number: s + 1, free: 2 * count - pages, p, t, x, seed, region: region >= 0 && region < scene.areas.length ? region : NOWHERE, stand: 1, front: n,
        second: (PARTNERS[scene.areas[region]?.color] ?? PARTNERS[0])[seed % 3],
        point: { kind: 'lot', title: `Bauplatz ${s + 1}`, gid: -1, degree: 0 }, wide: 2.4 * MM, deep: 0.3 * MM, high: 2.3 * MM });
    }
    return lots;
  }

  function planLot(lot) {
    const { p, t, front: n } = lot, q = cross(t, n);
    return { front: { n, q, across: 2.6, back: 0.3 }, stops: [1.62 * MM], column: null, targets: [], strip: { px: 0, wide: 1, high: 1 },
      ads: [{ kind: BOARD, o: add(p, t, 1.62 * MM), u: q, v: t, n, w: 1.3, h: 0.86, d: 0.05, both: true, legs: true }] };
  }

  return {
    planOf,
    get lots() { return allLots(); },
    /** Die Schauseite für die Kamera (gehirnblick.js) */
    frontOf(home) {
      const { front, stops } = planOf(home);
      return { n: front.n, wide: front.across * MM, stops };
    },
    /** Alle Flächen eines Hauses: { vertices: AD Zahlen je Ecke, indices } */
    shapeOf: (home) => shape(home, planOf(home)),
  };
}

/** Je Ecke: Ort, Richtung, Stelle im Bild, Lage auf der Fläche in mm mit halber Größe, Art */
function shape(home, { front, ads, strip, column }) {
  const vertices = [], indices = [], number = () => vertices.length / AD;
  const corner = (p, n, uv, at, size, kind) => vertices.push(...p, ...n, ...uv, ...at, ...size, kind);
  const face = (o, u, v, n, w, h, uv, kind) => {
    const a = number();
    for (const [x, y] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      corner(add(add(o, u, x * w * MM), v, y * h * MM), n, uv ? [lerp(uv[0], uv[2], (x + 1) / 2), lerp(uv[3], uv[1], (y + 1) / 2)] : [0, 0], [x * w, y * h], [w, h], kind);
    }
    indices.push(a, a + 1, a + 2, a, a + 2, a + 3);
  };
  /** Dünne Stange von o in Richtung a, thin: halbe Dicke */
  const bar = (o, a, long, thin) => {
    const x = unit(cross(Math.abs(dot(a, front.n)) < 0.9 ? front.n : front.q, a)), y = cross(a, x), middle = add(o, a, (long / 2) * MM);
    for (const [side, other] of [[x, y], [y, x]]) for (const e of [-1, 1]) face(add(middle, side, e * thin * MM), other, a, side.map((v) => v * e), thin, long / 2, null, CASE);
  };
  const line = [0, 0, strip.wide / SHEET.wide, strip.high / SHEET.high];
  for (const ad of ads) {
    const { o, u, v, n, w, h, d } = ad;
    let uv = line;
    if (ad.kind === BOARD) { // das Bild liegt innerhalb des Rahmens
      const top = SHEET.strip / SHEET.high, tall = boardHigh(ad) / SHEET.high, a = FRAME / (w - FRAME) / 2, b = (tall * FRAME) / (h - FRAME) / 2;
      uv = [-a, top - b, 1 + a, top + tall + b];
    }
    face(add(o, n, d * MM), u, v, n, w, h, uv, ad.kind);
    const back = add(o, n, -d * MM);
    if (ad.blade) face(back, u, minus(v), minus(n), w, h, uv, ad.kind); // hochkant liest man auf beiden Seiten von oben nach unten
    else face(back, minus(u), v, minus(n), w, h, ad.both ? uv : null, ad.both ? ad.kind : CASE);
    for (const e of [-1, 1]) {
      face(add(o, u, e * w * MM), n.map((x) => -e * x), v, u.map((x) => e * x), d, h, null, CASE);
      face(add(o, v, e * h * MM), u, n.map((x) => -e * x), v.map((x) => e * x), w, d, null, CASE);
    }
    if (ad.legs) for (const e of [-0.78, 0.78]) bar(add(add(home.p, u, e * w * MM), home.t, -0.6 * MM), home.t, 1.38, 0.05);
    else if (ad.posts) for (const e of [-1, 0, 1]) bar(add(ad.posts.foot, u, e * ad.posts.apart * MM), home.t, ad.posts.high, 0.025);
    else if (ad.blade) for (const e of [-0.6, 0.6]) bar(add(add(o, u, e * w * MM), front.n, -(h + 0.14) * MM), front.n, 0.16, 0.02);
    else for (const e of [-0.6, 0.6]) bar(add(add(o, u, e * w * MM), n, -0.12 * MM), n, 0.1, 0.02);
  }
  if (column) {
    const { p, t } = column, x = unit(cross(t, [0.31, 0.52, 0.79])), y = cross(t, x), steps = 36, top = (SHEET.strip + SHEET.board) / SHEET.high;
    const ring = (r0, z0, r1, z1, kind) => {
      const a = number(), high = (z1 - z0) / 2;
      for (let i = 0; i <= steps; i++) {
        const w = (i / steps) * 2 * Math.PI, d = add(x.map((v) => v * Math.cos(w)), y, Math.sin(w)), n = unit(add(d.map((v) => v * (z1 - z0 || 1e-6)), t, r0 - r1));
        corner(add(add(p, d, r0 * MM), t, z0 * MM), n, kind === COLUMN ? [i / steps, 1] : [0, 0], [(i / steps) * 6, -high], [9, high], kind);
        corner(add(add(p, d, r1 * MM), t, z1 * MM), n, kind === COLUMN ? [i / steps, top] : [0, 0], [(i / steps) * 6, high], [9, high], kind);
      }
      for (let i = 0; i < steps; i++) {
        const b = a + 2 * i;
        indices.push(b, b + 2, b + 3, b, b + 3, b + 1);
      }
    };
    ring(0.5, -1.2, 0.5, 0.16, CASE);
    ring(0.5, 0.16, 0.44, 0.2, CASE);
    ring(0.44, 0.2, 0.44, 1.62, COLUMN);
    ring(0.44, 1.62, 0.56, 1.66, GLOW);
    ring(0.56, 1.66, 0.56, 1.76, CASE);
    ring(0.56, 1.76, 0.3, 1.98, CASE);
    ring(0.3, 1.98, 0, 2.06, CASE);
  }
  return { vertices: new Float32Array(vertices), indices: new Uint16Array(indices) };
}
