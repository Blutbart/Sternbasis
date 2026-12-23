// Das 3D-Gehirn: Modell laden, Seiten und Verbindungen darauf verteilen, zeichnen. WebGL2 ohne Fremdbibliothek.
// Wo eine Seite sitzt und welcher Bereich wie viel Rinde bekommt, legt der Kern fest (layout.py).
import { PALETTES } from './farben.js';
import { SHADERS } from './shader.js';
import { createStation, loadStation } from './station.js';
import { stationRegions, stationShape, unpackStation } from './stationsbau.js';

export const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
export const lerp = (a, b, t) => a + (b - a) * t;
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const add = (a, b, s = 1) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
export const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const length = (a) => Math.hypot(a[0], a[1], a[2]);
export const unit = (a) => {
  const l = length(a) || 1;
  return [a[0] / l, a[1] / l, a[2] / l];
};
export const mix = (a, b, t) => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];

const REGIONS = 20, BACK = 18, NEUTRAL = 19; // Bereiche in der Rinde, Kleinhirn, ohne Bereich
const COLORS = 24, CORE = 20, SOURCE = 21, RAW = 22; // Farben der Punkte: Bereiche, dann die drei anderen Arten
const TEXTURE_WIDTH = 64;
const CORE_PLACES = [[0, -0.03, 0.02], [0.075, -0.075, -0.05], [-0.075, -0.075, -0.05], [0, -0.13, -0.02]];

/** „#d9973f“ → lineares Licht */
function linear(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const x = v / 255;
    return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
  });
}

/** Zahlenfolge, die immer gleich ausfällt: Jede Faser liegt bei jedem Start am selben Ort. */
function sequence(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function hash(text) {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return h >>> 0;
}

// --- Modell --------------------------------------------------------------------------------------------------------
let modelPromise = null;

export function loadModel() {
  modelPromise ??= Promise.all([
    fetch('/static/modell/gehirn.json').then((r) => r.json()),
    fetch('/static/modell/gehirn.bin.gz').then((r) => r.arrayBuffer()),
  ]).then(([head, data]) => unpack(head, new Uint8Array(data)));
  return modelPromise;
}

/** Gepacktes Modell (Unterschiede zum Vorgänger, Bytes nach Stellenwert sortiert) → Zahlenfelder. */
function unpack(head, raw) {
  const { nV, nI, slotsC, slotsB, scale } = head;
  let at = 0;
  const signed = (v) => (v >>> 1) ^ -(v & 1);
  const words = (count, bytes) => {
    const out = bytes === 2 ? new Uint16Array(count) : new Uint32Array(count);
    for (let k = 0; k < bytes; k++) for (let i = 0; i < count; i++) out[i] |= raw[at + k * count + i] << (8 * k);
    at += count * bytes;
    return out;
  };
  const position = new Int16Array(nV * 4), normal = new Int16Array(nV * 2), surface = new Uint8Array(nV * 4);
  const running = (target, width, offset, factor) => {
    const steps = words(nV, 2);
    for (let i = 0, last = 0; i < nV; i++) {
      last += signed(steps[i]);
      target[i * width + offset] = last * factor;
    }
  };
  for (let c = 0; c < 3; c++) running(position, 4, c, 4);
  for (let c = 0; c < 2; c++) running(normal, 2, c, 16);
  for (const [offset, shift] of [[2, 128], [3, 128], [0, 0], [1, 0]]) {
    for (let i = 0, last = 0; i < nV; i++) {
      last = (last + raw[at + i]) & 255;
      surface[i * 4 + offset] = (last + shift) & 255;
    }
    at += nV;
  }
  const slot = words(nV, 2), steps = words(nI, 4), index = new Uint32Array(nI);
  for (let i = 0, last = 0; i < nI; i++) {
    last += signed(steps[i]);
    index[i] = last;
  }
  const count = slotsC + slotsB, places = Int16Array.from(words(count * 6, 2)), slots = [];
  for (let i = 0; i < count; i++) {
    const v = (k) => places[i * 6 + k] / 32767;
    slots.push({ p: [v(0) * scale, v(1) * scale, v(2) * scale], n: [v(3), v(4), v(5)] });
  }
  return { head, position, normal, surface, slot, index, slots, near: null };
}

/** Nachbarn jedes Punkts der Rinde: near.list von near.start[i] bis near.start[i + 1]. */
function neighbours(model) {
  if (model.near) return model.near;
  const { index } = model, n = model.head.nV, end = model.head.ranges[0][1];
  const start = new Uint32Array(n + 1);
  for (let i = 0; i < end; i++) start[index[i] + 1] += 2;
  for (let i = 0; i < n; i++) start[i + 1] += start[i];
  const list = new Uint32Array(start[n]), fill = start.slice();
  for (let i = 0; i < end; i += 3) {
    const a = index[i], b = index[i + 1], c = index[i + 2];
    list[fill[a]++] = b;
    list[fill[a]++] = c;
    list[fill[b]++] = a;
    list[fill[b]++] = c;
    list[fill[c]++] = a;
    list[fill[c]++] = b;
  }
  model.near = { start, list };
  return model.near;
}

/** Je Punkt der Rinde: eigener Bereich, nächster fremder Bereich, dessen Anteil. So laufen die Grenzen weich aus. */
function softRegions(model, region, half) {
  const RINGS = 5, n = model.head.nV, { slot } = model, { start, list } = neighbours(model);
  const out = new Uint8Array(n * 4), ring = new Uint8Array(n).fill(255);
  for (let i = 0; i < n; i++) {
    const s = slot[i];
    let r = s === 65534 ? BACK : NEUTRAL;
    if (s < 60000) {
      const letter = region.charCodeAt(2 * s + half) - 65;
      r = letter >= 0 && letter < BACK ? letter : NEUTRAL;
    }
    out[i * 4] = r;
    out[i * 4 + 1] = r;
  }
  let front = [];
  for (let i = 0; i < n; i++) {
    for (let e = start[i]; e < start[i + 1]; e++) {
      if (out[list[e] * 4] !== out[i * 4]) {
        out[i * 4 + 1] = out[list[e] * 4];
        ring[i] = 0;
        front.push(i);
        break;
      }
    }
  }
  const touched = [...front];
  for (let r = 1; r < RINGS; r++) {
    const next = [];
    for (const i of front) {
      for (let e = start[i]; e < start[i + 1]; e++) {
        const j = list[e];
        if (ring[j] === 255 && out[j * 4] === out[i * 4]) {
          ring[j] = r;
          out[j * 4 + 1] = out[i * 4 + 1];
          next.push(j);
        }
      }
    }
    for (const i of next) touched.push(i);
    front = next;
  }
  let share = new Float32Array(n);
  for (const i of touched) share[i] = 0.46 * (1 - ring[i] / RINGS) ** 1.3;
  for (let pass = 0; pass < 2; pass++) {
    const smooth = share.slice();
    for (const i of touched) {
      let sum = share[i] * 2, count = 2;
      for (let e = start[i]; e < start[i + 1]; e++, count++) {
        const j = list[e];
        sum += out[j * 4] === out[i * 4] ? share[j] : 1 - share[j];
      }
      smooth[i] = Math.min(0.5, sum / count);
    }
    share = smooth;
  }
  for (const i of touched) out[i * 4 + 2] = share[i] * 255;
  return out;
}

// --- Seiten auf ihre Plätze legen --------------------------------------------------------------------------------------
/** Ansicht aus dem Kern → alles mit Ort. Punkte tragen gid (Nummer), kind (page, core, source, raw), p und n. */
export function arrange(model, view) {
  const areas = view.areas.map((a, index) => ({ ...a, index, pages: [], anchors: [] })), points = [];
  const put = (row, kind, more) => {
    const [id, title, , seat, born, updated, degree] = row;
    const point = { gid: points.length, kind, id, title, born, updated, degree, seat, area: -1, ...more };
    points.push(point);
    return point;
  };
  for (const row of view.pages) {
    const size = 0.0062 + 0.0022 * Math.min(Math.sqrt(row[6]), 4.2);
    areas[row[2]].pages.push(put(row, 'page', { area: row[2], color: row[2], size }));
  }
  const core = view.core.map((row) => put(row, 'core', { color: CORE, size: 0.016 }));
  const sources = view.sources.map((row) => put(row, 'source', { color: SOURCE, size: 0.0085 }));
  const written = points.length;
  const originals = view.originals.map((path) => put([path, path.slice(path.lastIndexOf('/') + 1), 0, 0, 0, 0, 0], 'raw', { color: RAW }));

  const links = [];
  const connect = (a, b) => {
    if (a.kind === 'core' || (a.kind === 'source' && b.kind === 'page')) [a, b] = [b, a];
    links.push({ a, b, pale: a.kind === 'core' || b.kind === 'core', born: Math.max(a.born, b.born) });
  };
  for (let i = 0; i < view.links.length; i += 2) connect(points[view.links[i]], points[view.links[i + 1]]);
  const inner = links.length;
  for (const [page, original] of view.roots) {
    const a = originals[original], b = points[page];
    if (a && b) links.push({ a, b, pale: true, born: b.born });
  }
  for (const link of links.slice(inner)) link.a.born = link.a.born ? Math.min(link.a.born, link.born) : link.born;
  // Eine Seite mit Hunderten Verweisen (Index, Übersicht) soll nicht alles überstrahlen: Ihre Fasern sind entsprechend zarter
  const ends = new Map();
  for (const { a, b } of links) for (const end of [a, b]) ends.set(end, (ends.get(end) ?? 0) + 1);
  for (const link of links) {
    link.share = link.pale || link.b.kind === 'source' ? 0.3 : Math.min(1, CROWD / Math.max(ends.get(link.a), ends.get(link.b)));
  }
  return settleOn(brainShape(model), { region: view.region.padEnd(2 * model.head.slotsC, '-'), areas, points, core, sources, originals, links, inner, written });
}

/** Legt den Inhalt auf eine Form (Gehirn oder Station): jeder Punkt bekommt Ort und Richtung, jeder Bereich seine Mitte. */
function settleOn(shape, scene) {
  for (const area of scene.areas) area.anchors = shape.anchors(scene.region, area.index);
  const shared = new Map(), at = (point, p, n) => Object.assign(point, { p, n, look: shape.look?.(p, n) ?? n });
  for (const point of scene.points) {
    if (point.kind !== 'page') continue;
    const s = shape.seat(point.seat), k = shared.get(point.seat) ?? 0;
    shared.set(point.seat, k + 1);
    let p = add(s.p, s.n, 0.008);
    if (k) { // teilen sich mehrere Seiten einen Platz, liegen sie im Kreis darum
      const right = unit(cross(s.n, [0.1, 1, 0.2])), up = cross(right, s.n), angle = k * 2.39996, r = 0.016 * Math.sqrt(k);
      p = add(add(p, right, Math.cos(angle) * r), up, Math.sin(angle) * r);
    }
    at(point, p, s.n);
  }
  scene.core.forEach((point, i) => { const { p, n } = shape.core(i); at(point, p, n); });
  for (const point of scene.sources) {
    const s = shape.source(point.seat);
    at(point, add(s.p, s.n, 0.01), s.n);
  }
  for (const point of scene.originals) Object.assign(point, shape.original(point.id, scene.originals.length));
  return scene;
}

/** Die Gehirnform: wo was sitzt, wie die Fasern laufen und wie die Kamera steht. Gegenstück: stationShape in stationsbau.js */
function brainShape(model) {
  const { slotsC } = model.head;
  const seat = (number, base = 0) => {
    const s = model.slots[base + (number >> 1)], side = number % 2 ? -1 : 1;
    return { side, p: [s.p[0] * side, s.p[1], s.p[2]], n: [s.n[0] * side, s.n[1], s.n[2]] };
  };
  return {
    name: 'gehirn', seat, route, steps: 30, bare: -0.95,
    source: (number) => seat(number, slotsC),
    core: (i) => ({ p: CORE_PLACES[i % 4], n: [0, 1, 0] }),
    original: rootPlace,
    anchors: (region, index) => anchorsOf(region, index, seat, slotsC),
    sources: [1, -1].map((side) => ({ p: [side * 0.4, -0.47, -0.6], n: [side * 0.6, -0.1, -0.8] })),
    originals: [{ p: [0, -1.05, -0.33], n: null }],
    views: { home: { az: 1.12, el: 0.2, at: [0, -0.1, -0.02], zoom: 1 }, rules: { az: 0.62, el: 0.16, at: [0, -0.08, 0], zoom: 1 },
      care: { az: 1.9, el: 0.24, at: [0, -0.1, 0], zoom: 1 }, new: { az: 0.95, el: 0.3, at: [0, -0.06, 0], zoom: 1 } },
    wide: 2.28, tall: 1, // Platz, den die Form braucht: Breite, dazu die Höhe im Vergleich zum Gehirn
  };
}

/** Mitte eines Bereichs, je Gehirnhälfte eine: dort sitzt der Name, dorthin fährt die Kamera, dort bündeln sich die Fasern. */
function anchorsOf(region, index, seat, slotsC) {
  const letter = String.fromCharCode(65 + index), out = [];
  for (const half of [0, 1]) {
    const own = [];
    for (let s = half; s < 2 * slotsC; s += 2) if (region[s] === letter) own.push(seat(s));
    if (!own.length) continue;
    const center = own.reduce((t, s) => add(t, s.p), [0, 0, 0]).map((v) => v / own.length);
    const n = unit(own.reduce((t, s) => add(t, s.n), [0, 0, 0])), outside = add(center, n, 0.12);
    const best = own.reduce((a, b) => (length(sub(b.p, outside)) < length(sub(a.p, outside)) ? b : a));
    const white = mix(center, [best.side * 0.27, 0.1, center[2] * 0.72], 0.62);
    out.push({ p: best.p, n, white, side: best.side, seats: own.length });
  }
  return out.sort((a, b) => b.seats - a.seats);
}

/** Originale sitzen unten, wo der Hirnstamm in seine Fasern ausläuft. Der Ort folgt aus dem Dateinamen. */
function rootPlace(path, count) {
  const R = sequence(hash(path)), t = R(), angle = R() * Math.PI * 2, r = (0.012 + 0.05 * Math.sqrt(R())) * (1 + t * 1.3);
  const p = [Math.cos(angle) * r, -0.94 - t * 0.27, -0.295 - t * 0.09 + Math.sin(angle) * r];
  return { p, n: [0, -1, 0], size: count > 400 ? 0.0042 : 0.0055 };
}

const whiteOf = (areas, point) => {
  const list = point.kind === 'page' ? areas[point.area].anchors : [];
  return (list.find((a) => a.side > 0 === point.p[0] > 0) ?? list[0])?.white ?? [Math.sign(point.p[0]) * 0.2, 0.05, -0.05];
};

// --- Fasern ------------------------------------------------------------------------------------------------------------
const CROWD = 14;  // so viele Fasern an einer Seite behalten ihre volle Kraft

/** Punkt auf einer weichen Kurve durch die Stützpunkte (kubischer B-Spline). */
function curve(points, t) {
  const last = points.length - 1, spans = last - 2, u = t * spans, i = Math.min(Math.floor(u), spans - 1), f = u - i;
  const weights = [(1 - f) ** 3, 3 * f ** 3 - 6 * f * f + 4, -3 * f ** 3 + 3 * f * f + 3 * f + 1, f ** 3];
  const out = [0, 0, 0];
  for (let k = 0; k < 4; k++) {
    const p = points[clamp(i + k, 0, last)], w = weights[k] / 6;
    for (let c = 0; c < 3; c++) out[c] += p[c] * w;
  }
  return out;
}

/** Wege wie im echten Gehirn: kurze Bögen im Bereich, Bündel zwischen Bereichen, der Balken zwischen den Hälften, ein
 *  Strahlenkranz zum Kern, Bahnen aus dem Stamm. Fasern der Originale stehen am Ende (ab rootsFrom). */
function buildFibres({ links, areas, inner }, { route: way, steps }) {
  const R = sequence(11), spread = () => (R() + R() + R() - 1.5) * 0.82;
  const near = (p, s) => [p[0] + spread() * s, p[1] + spread() * s, p[2] + spread() * s];
  const strands = clamp(Math.round(3400 / Math.max(links.length, 1)), 1, 6), values = [];
  let rootsFrom = -1;
  links.forEach((link, number) => {
    const { a, b } = link;
    if (number === inner) rootsFrom = values.length / 8;
    for (let s = 0; s < (link.pale ? 2 : strands); s++) {
      const loose = s ? 0.006 : 0, from = near(a.p, loose), to = near(b.p, loose);
      const path = [from, from, ...way(link, areas, from, to, near, R), to, to];
      const seed = R() + Math.round(-4 * Math.log2(link.share)), points = []; // vor dem Komma, wie zart die Faser ist
      for (let k = 0; k <= steps; k++) {
        const p = curve(path, k / steps);
        values.push(p[0], p[1], p[2], k / steps, number, a.color, b.color, seed);
        points.push(p);
      }
      if (!s) link.path = points;
    }
  });
  const count = values.length / 8;
  return { data: new Float32Array(values), count, rootsFrom: rootsFrom < 0 ? count : rootsFrom };
}

function route({ a, b }, areas, from, to, near, R) {
  const side = Math.sign(a.p[0]) || 1, wa = whiteOf(areas, a), wb = whiteOf(areas, b);
  const down = add(from, a.n, -0.1 - 0.03 * R()), up = add(to, b.n, -0.1 - 0.03 * R());
  if (a.kind === 'raw') {
    const stem = [from, near([a.p[0] * 0.72, a.p[1] * 0.45 - 0.5, -0.275], 0.006), near([a.p[0] * 0.35, -0.8, -0.24], 0.006), near([a.p[0] * 0.3, -0.66, -0.21], 0.008)];
    if (b.kind === 'source') {
      return [...stem, near([a.p[0] * 0.8 + b.p[0] * 0.12, -0.52, -0.22], 0.012), near([b.p[0] * 0.5, -0.47, -0.36], 0.012),
        near(mix(b.p, [b.p[0] * 0.6, -0.47, -0.42], 0.4), 0.012), add(to, b.n, -0.02)];
    }
    const right = Math.sign(b.p[0]) || 1;
    if (b.kind === 'core') return [...stem, near([0, -0.4, -0.12], 0.012), to];
    return [...stem, near([right * 0.05, -0.4, -0.13], 0.012), near([right * 0.17, -0.08, b.p[2] * 0.2 - 0.04], 0.016), near(wb, 0.03), up];
  }
  if (b.kind === 'core') {
    if (a.kind === 'core') return [near(mix(from, to, 0.35), 0.01), near(mix(from, to, 0.65), 0.01)];
    return [down, near(mix(down, wa, 0.5), 0.02), near([side * 0.2 + a.p[0] * 0.18, 0.05 + a.p[1] * 0.25, a.p[2] * 0.34], 0.012),
      near([side * 0.11, -0.03, a.p[2] * 0.1], 0.01), b.p];
  }
  if (b.kind === 'source') {
    if (a.kind === 'source') return [down, near(mix(down, up, 0.5), 0.012), up];
    return [down, near(mix(down, wa, 0.6), 0.02), near([side * 0.17, 0, a.p[2] * 0.25 - 0.05], 0.014), near([side * 0.09, -0.24, -0.14], 0.012),
      near([b.p[0] * 0.45, -0.42, -0.27], 0.012), near(mix(b.p, [b.p[0] * 0.5, -0.47, -0.45], 0.5), 0.014), add(to, b.n, -0.02)];
  }
  if (a.area === b.area && a.p[0] > 0 === b.p[0] > 0) {
    const depth = 0.07 + 0.3 * length(sub(a.p, b.p)), middle = add(mix(from, to, 0.5), unit(add(a.n, b.n)), -depth * 1.5);
    return [add(from, a.n, -depth * 0.7), add(from, a.n, -depth * 1.25), near(middle, 0.016), add(to, b.n, -depth * 1.25), add(to, b.n, -depth * 0.7)];
  }
  if (a.p[0] > 0 === b.p[0] > 0) {
    const middle = mix(wa, wb, 0.5);
    middle[0] *= 0.85;
    return [down, near(mix(down, wa, 0.62), 0.022), near(wa, 0.03), near(middle, 0.028), near(wb, 0.03), near(mix(up, wb, 0.62), 0.022), up];
  }
  const z = clamp((wa[2] + wb[2]) * 0.42, -0.34, 0.34), arch = 0.17 - 0.35 * z * z;
  return [down, near(mix(down, wa, 0.6), 0.022), near(wa, 0.028), near([side * 0.15, arch + 0.02, z], 0.018), near([0, arch, z], 0.012),
    near([-side * 0.15, arch + 0.02, z], 0.018), near(wb, 0.028), near(mix(up, wb, 0.6), 0.022), up];
}

// --- Rechnen mit Matrizen ------------------------------------------------------------------------------------------------
function multiply(a, b) {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) {
    for (let r = 0; r < 4; r++) {
      let sum = 0;
      for (let k = 0; k < 4; k++) sum += a[k * 4 + r] * b[c * 4 + k];
      out[c * 4 + r] = sum;
    }
  }
  return out;
}

function perspective(angle, aspect, near, far, shiftX, shiftY) {
  const t = 1 / Math.tan(angle / 2), d = near - far;
  return [t / aspect, 0, 0, 0, 0, t, 0, 0, -shiftX, -shiftY, (far + near) / d, -1, 0, 0, (2 * far * near) / d, 0];
}

function lookAt(eye, target) {
  const z = unit(sub(eye, target)), x = unit(cross([0, 1, 0], z)), y = cross(z, x);
  return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1];
}

// --- Bühne -----------------------------------------------------------------------------------------------------------------
/** Zeichnet ein Gehirn auf eine Leinwand. null, wenn der Rechner kein WebGL2 kann. */
export function createBrain(canvas, model, { still = false } = {}) {
  const gl = canvas.getContext('webgl2', { antialias: false, alpha: false, powerPreference: 'high-performance', preserveDrawingBuffer: still });
  if (!gl || gl.isContextLost()) return null;

  // Kamera und Regler. Alles läuft gedämpft auf sein Ziel zu.
  const cam = { az: 1.12, el: 0.24, dist: 5.2, tx: 0, ty: -0.06, tz: -0.02, sx: 0, sy: 0, glass: 0, sleep: 0, fold: 1, flow: 0.1, fade: 1, pages: 1, crowd: 1 };
  const goal = { ...cam }, speed = Object.fromEntries(Object.keys(cam).map((k) => [k, 0]));
  const FIELD = 0.5; // Öffnungswinkel
  let gpu = null, scene = null, theme = 'dark', time = 0, stiffness = 3.4, view = null, eye = [0, 0, 5];
  let width = 0, height = 0, target = null;
  let hover = -1, focus = -1, travel = [-1, 0, 1], travelSpeed = 0, preview = null;
  const regionState = new Float32Array(REGIONS).fill(1), regionFill = new Float32Array(REGIONS).fill(1), fillGoal = new Float32Array(REGIONS).fill(1);
  const colors = new Float32Array(COLORS * 4), regions = new Float32Array(REGIONS * 4);
  let linkState = null, pointState = null;
  const onBrain = brainShape(model);
  let shape = onBrain; // worauf der Inhalt gerade liegt
  let skin = 'gehirn', station = null, sight = null, warp = 0; // Ansicht, ihre Teile, der Blick in Zahlen

  // --- Grafikkarte vorbereiten
  function program([vertex, fragment]) {
    const p = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(shader));
      gl.attachShader(p, shader);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(p));
    const at = {}, count = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
    for (let i = 0; i < count; i++) {
      const { name } = gl.getActiveUniform(p, i);
      at[name.replace('[0]', '')] = gl.getUniformLocation(p, name);
    }
    return { p, at };
  }

  function buffer(kind, data) {
    const b = gl.createBuffer();
    gl.bindBuffer(kind, b);
    gl.bufferData(kind, data, gl.STATIC_DRAW);
    return b;
  }

  function prepare() {
    const float = gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float');
    gpu = { format: float ? gl.RGBA16F : gl.RGBA8, empty: gl.createVertexArray(), cortex: gl.createVertexArray(), regions: [null, null] };
    for (const [name, source] of Object.entries(SHADERS)) gpu[name + 'Program'] = program(source);
    gl.bindVertexArray(gpu.cortex);
    const field = (at, data, size, type, stride) => {
      buffer(gl.ARRAY_BUFFER, data);
      gl.enableVertexAttribArray(at);
      gl.vertexAttribPointer(at, size, type, true, stride, 0);
    };
    field(0, model.position, 3, gl.SHORT, 8);
    field(1, model.normal, 2, gl.SHORT, 4);
    field(2, model.surface, 4, gl.UNSIGNED_BYTE, 4);
    buffer(gl.ELEMENT_ARRAY_BUFFER, model.index);
    gl.bindVertexArray(null);
    target = null;
    width = height = 0;
  }

  /** Zustand je Verbindung oder Punkt als kleine Textur: Hervorhebung, Wellenring, sichtbar. */
  function stateTexture(count) {
    const rows = Math.max(1, Math.ceil(count / TEXTURE_WIDTH)), data = new Uint8Array(TEXTURE_WIDTH * rows * 4), texture = gl.createTexture();
    return {
      texture, count, changed: true,
      mark: new Float32Array(count).fill(0.5), markGoal: new Float32Array(count).fill(0.5),
      shown: new Float32Array(count).fill(1), shownGoal: new Float32Array(count).fill(1),
      ring: new Uint8Array(count),
      step(dt) {
        const quick = 1 - Math.exp(-dt * 7);
        let moving = false;
        for (const [now, want] of [[this.mark, this.markGoal], [this.shown, this.shownGoal]]) {
          for (let i = 0; i < count; i++) {
            const d = want[i] - now[i];
            if (!d) continue;
            now[i] = Math.abs(d) > 0.004 ? now[i] + d * quick : want[i];
            moving = true;
          }
        }
        if (moving || this.changed) this.upload();
        return moving;
      },
      upload() {
        for (let i = 0; i < count; i++) {
          data[i * 4] = this.mark[i] * 255;
          data[i * 4 + 1] = this.ring[i];
          data[i * 4 + 2] = this.shown[i] * 255;
        }
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, TEXTURE_WIDTH, rows, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
        sampling(gl.NEAREST);
        this.changed = false;
      },
    };
  }

  function sampling(filter) {
    for (const key of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, key, filter);
    for (const key of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, key, gl.CLAMP_TO_EDGE);
  }

  /** Bereich je Punkt des Netzes, beim Gehirn für jede Hälfte */
  const regionBuffers = (region) => (station
    ? [buffer(gl.ARRAY_BUFFER, stationRegions(gpu.stationModel.slot, region, { store: BACK, neutral: NEUTRAL }))]
    : [0, 1].map((half) => buffer(gl.ARRAY_BUFFER, softRegions(model, region, half))));

  /** Punkte und Fasern als wiederholte Vierecke. offset: ab dem wievielten Eintrag. */
  function instances(vao, data, fields) {
    gl.bindVertexArray(vao);
    const b = buffer(gl.ARRAY_BUFFER, data);
    gpu.rows.push(b);
    for (const [at] of fields) {
      gl.enableVertexAttribArray(at);
      gl.vertexAttribDivisor(at, 1);
    }
    gl.bindVertexArray(null);
    return (from, count) => {
      if (count <= 0) return;
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, b);
      for (const [at, offset] of fields) gl.vertexAttribPointer(at, 4, gl.FLOAT, false, 32, from * 32 + offset);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, count);
    };
  }

  /** Neuen Inhalt zeigen (Ergebnis von arrange). */
  function show(next) {
    release();
    scene = next;
    lay();
    linkState = stateTexture(scene.links.length);
    pointState = stateTexture(scene.points.length);
    travel = [-1, 0, 1];
    hover = focus = -1;
    palette(theme);
  }

  /** Den Inhalt auf die gewählte Form legen und an die Grafikkarte geben. Was gerade hervorgehoben ist, bleibt es. */
  function lay() {
    settleOn(shape, scene);
    if (gpu.regionsOf !== shape.name + scene.region) {
      gpu.regions.forEach((b) => gl.deleteBuffer(b));
      gpu.regions = regionBuffers(scene.region);
      gpu.regionsOf = shape.name + scene.region;
    }
    for (const vao of [gpu.fibreArray, gpu.pointArray]) if (vao) gl.deleteVertexArray(vao);
    for (const b of gpu.rows ?? []) gl.deleteBuffer(b);
    gpu.rows = [];
    const fibres = buildFibres(scene, shape);
    gpu.fibreArray = gl.createVertexArray();
    gpu.pointArray = gl.createVertexArray();
    gpu.drawFibres = instances(gpu.fibreArray, fibres.data, [[0, 0], [1, 16], [2, 32]]);
    gpu.fibreCount = fibres.count;
    gpu.rootsFrom = fibres.rootsFrom;
    const rows = new Float32Array(scene.points.length * 8), KINDS = { page: 0, core: 1, source: 2, raw: 3 };
    scene.points.forEach((p, i) => rows.set([...p.p, p.size, p.color, i, (i * 0.61803) % 1, KINDS[p.kind]], i * 8));
    gpu.drawPoints = instances(gpu.pointArray, rows, [[0, 0], [1, 16]]);
  }

  function release() {
    if (!scene) return;
    for (const state of [linkState, pointState]) gl.deleteTexture(state.texture);
  }

  /** Vorschau für ein neues Brain: nur die Bereiche, noch ohne Seiten. null beendet sie. */
  function showPreview(view) {
    preview?.buffers.forEach((b) => gl.deleteBuffer(b));
    preview = view && { areas: view.areas, region: view.region, buffers: regionBuffers(view.region) };
    palette(theme);
  }

  function palette(name) {
    theme = name;
    const c = PALETTES[theme], areas = preview?.areas ?? scene?.areas ?? [];
    const kinds = { [CORE]: c.core, [SOURCE]: c.source, [RAW]: c.raw };
    for (let i = 0; i < COLORS; i++) {
      const color = i < areas.length && areas[i].color >= 0 ? c.areas[areas[i].color] : kinds[i] ?? c.neutral;
      colors.set([...linear(color), 1], i * 4);
    }
    gpu.light = Object.fromEntries(['core', 'source', 'raw', 'neutral'].map((k) => [k, linear(c[k])]));
    gpu.background = c.background.map(linear);
  }

  // --- Größe der Leinwand in Bildpunkten
  function resize(w, h) {
    if (w === width && h === height && target) return;
    width = canvas.width = w;
    height = canvas.height = h;
    if (target) {
      gl.deleteFramebuffer(target.draw);
      gl.deleteFramebuffer(target.read);
      gl.deleteRenderbuffer(target.color);
      gl.deleteRenderbuffer(target.depth);
      gl.deleteTexture(target.image);
    }
    target = framebuffers(gpu.format) ?? framebuffers((gpu.format = gl.RGBA8));
  }

  /** Bild mit Kantenglättung und Tiefe, dazu die Textur fürs fertige Bild. null, wenn die Karte das Format nicht kann. */
  function framebuffers(format) {
    const steps = gl.getInternalformatParameter(gl.RENDERBUFFER, format, gl.SAMPLES) ?? [];
    const samples = [...steps].filter((n) => n <= 4).sort((a, b) => b - a)[0] ?? 0;
    const out = { draw: gl.createFramebuffer(), read: gl.createFramebuffer(), color: gl.createRenderbuffer(), depth: gl.createRenderbuffer(), image: gl.createTexture() };
    gl.bindFramebuffer(gl.FRAMEBUFFER, out.draw);
    for (const [b, kind, place] of [[out.color, format, gl.COLOR_ATTACHMENT0], [out.depth, gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]]) {
      gl.bindRenderbuffer(gl.RENDERBUFFER, b);
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, kind, width, height);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, b);
    }
    const drawable = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    gl.bindTexture(gl.TEXTURE_2D, out.image);
    gl.texStorage2D(gl.TEXTURE_2D, 1, format, width, height);
    sampling(gl.NEAREST);
    gl.bindFramebuffer(gl.FRAMEBUFFER, out.read);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, out.image, 0);
    const readable = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    return (drawable && readable) || format === gl.RGBA8 ? out : null;
  }

  // --- Bewegung
  /** Rechnet dt Sekunden weiter. true, solange sich noch etwas auf sein Ziel zubewegt. */
  function step(dt) {
    time += dt;
    let moving = false;
    for (const k in cam) {
      const rate = k === 'fold' ? stiffness * 0.34 : k === 'glass' || k === 'sleep' || k === 'fade' ? stiffness * 1.1 : stiffness;
      const x = cam[k] - goal[k], e = Math.exp(-rate * dt), t = (speed[k] + rate * x) * dt;
      speed[k] = (speed[k] - rate * t) * e;
      cam[k] = goal[k] + (x + t) * e;
      if (Math.abs(cam[k] - goal[k]) < 2e-4 && Math.abs(speed[k]) < 2e-3) {
        cam[k] = goal[k];
        speed[k] = 0;
      } else moving = true;
    }
    if (travel[0] >= 0) {
      moving = true;
      travel[1] += dt * travelSpeed;
      if (travel[1] > 1.6) travel = [-1, 0, 1];
    }
    if (linkState?.step(dt)) moving = true;
    if (pointState?.step(dt)) moving = true;
    const rate = 1 - Math.exp(-dt * 6);
    for (let i = 0; i < REGIONS; i++) {
      const rest = focus >= 0 ? 0.35 : 1, wanted = i >= BACK ? rest : focus >= 0 ? (i === focus ? 1.85 : 0.15) : i === hover ? 1.6 : 1;
      for (const [list, value] of [[regionState, wanted], [regionFill, fillGoal[i]]]) {
        const d = value - list[i];
        if (!d) continue;
        list[i] = Math.abs(d) > 0.004 ? list[i] + d * rate : value;
        moving = true;
      }
    }
    return moving;
  }

  /** Sofort am Ziel, ohne Bewegung. */
  function settle() {
    for (const k in cam) {
      cam[k] = goal[k];
      speed[k] = 0;
    }
    for (let i = 0; i < 60; i++) step(0.1);
  }

  // --- Zeichnen
  const eyeOf = (c) => {
    const ring = Math.cos(c.el) * c.dist;
    return [c.tx + Math.sin(c.az) * ring, c.ty + Math.sin(c.el) * c.dist, c.tz + Math.cos(c.az) * ring];
  };

  function full() {
    gl.bindVertexArray(gpu.empty);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  function use(name) {
    const { p, at } = gpu[name + 'Program'];
    gl.useProgram(p);
    return at;
  }

  function look() {
    eye = eyeOf(cam);
    const turned = lookAt(eye, [cam.tx, cam.ty, cam.tz]), tan = Math.tan(FIELD / 2);
    view = multiply(perspective(FIELD, width / height, 0.05, 30, cam.sx, cam.sy), turned);
    // Das Hauptlicht kommt immer von links oben, egal wohin man das Gehirn dreht
    const s = Math.sin(cam.az), k = Math.cos(cam.az), axis = (r) => [turned[r], turned[4 + r], turned[8 + r]];
    sight = { eye, view, width, height, time, tan, aspect: width / height, shift: [cam.sx, cam.sy], pixel: (2 * tan) / height,
      right: axis(0), up: axis(1), back: axis(2), key: unit([-0.8 * k + 0.3 * s, 0.86, 0.8 * s + 0.3 * k]) };
  }

  function setCortex() {
    const c = PALETTES[theme], at = station ? station.hull(sight, windowsLit()) : use('cortex');
    for (let i = 0; i < REGIONS; i++) {
      const color = i === BACK ? gpu.light.source : i === NEUTRAL ? gpu.light.neutral : colors.subarray(i * 4, i * 4 + 3);
      regions.set([...mix(gpu.light.neutral, color, regionFill[i]), 1 + (regionState[i] - 1) * regionFill[i]], i * 4);
    }
    gl.uniform4fv(at.uRegions, regions);
    for (const [name, value] of [['uScale', model.head.scale], ['uFold', cam.fold], ['uGlass', cam.glass], ['uSleep', cam.sleep], ['uTime', time]]) {
      gl.uniform1f(at[name], value);
    }
    if (station) {
      gl.uniform1f(at.uScale, gpu.stationModel.scale);
      gl.uniform1f(at.uFold, lerp(1, cam.fold, 1 - cam.pages)); // nur ohne Seiten, die Punkte fahren nicht mit
      return at;
    }
    gl.uniform3fv(at.uKey, sight.key);
    gl.uniformMatrix4fv(at.uView, false, view);
    gl.uniform3fv(at.uEye, eye);
    for (const [name, value] of [['uKeyColor', c.key], ['uSky', c.sky], ['uGround', c.ground], ['uRim', c.rim], ['uCrown', c.crown], ['uDeep', c.deep]]) {
      gl.uniform3fv(at[name], value);
    }
    gl.uniform4fv(at.uMaterial, c.material);
    gl.uniform1f(at.uLight, theme === 'light' ? 1 : 0);
    gl.uniform1f(at.uTint, c.tint);
    return at;
  }

  /** Sternenbasis: Anteil heller Fenster je Bereich. In der Zeitreise gehen sie mit dem Wissen an. */
  const windowsLit = () => regionFill.map((fill, i) => (0.10 + 0.62 * fill) * Math.min(1.25, 0.45 + 0.55 * regionState[i]));

  /** Beide Hälften. from/to: Teile des Modells (0 = Rinde, 1 = Kleinhirn, 2 = Stamm). */
  function drawCortex(at, from, to, back = false) {
    const buffers = preview?.buffers ?? gpu.regions, { ranges } = model.head;
    if (station) return station.draw(at, buffers[0], back);
    gl.uniform1i(at.uBack, back ? 1 : 0);
    gl.uniform1i(at.uStem, from === 2 ? 1 : 0);
    gl.bindVertexArray(gpu.cortex);
    gl.enable(gl.CULL_FACE);
    for (const half of [0, 1]) {
      gl.uniform1f(at.uSide, half ? -1 : 1);
      gl.bindBuffer(gl.ARRAY_BUFFER, buffers[half]);
      gl.enableVertexAttribArray(3);
      gl.vertexAttribIPointer(3, 4, gl.UNSIGNED_BYTE, 4, 0);
      gl.cullFace((half === 0) !== back ? gl.BACK : gl.FRONT);
      const first = ranges[from][0], count = ranges[to][0] + ranges[to][1] - first;
      gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_INT, first * 4);
    }
    gl.disable(gl.CULL_FACE);
  }

  function setFibres() {
    const at = use('fibre');
    gl.uniformMatrix4fv(at.uView, false, view);
    gl.uniform2f(at.uPixels, width / 2, height / 2);
    gl.uniform4fv(at.uColors, colors);
    gl.uniform3fv(at.uTravel, travel);
    for (const [name, value] of [['uWidth', Math.max(0.55, height / 1500)], ['uDistance', cam.dist], ['uTime', time],
      ['uLight', theme === 'light' ? 1 : 0], ['uFlow', cam.flow], ['uCrowd', cam.crowd]]) gl.uniform1f(at[name], value);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, linkState.texture);
    gl.uniform1i(at.uState, 0);
    return at;
  }

  function fibres(at, roots, gain) {
    if (gain < 0.004) return;
    gl.uniform1f(at.uGain, gain);
    if (roots) gpu.drawFibres(gpu.rootsFrom, gpu.fibreCount - gpu.rootsFrom - 1);
    else gpu.drawFibres(0, Math.min(gpu.rootsFrom, gpu.fibreCount - 1));
  }

  function points(alpha) {
    const at = use('point');
    gl.uniformMatrix4fv(at.uView, false, view);
    gl.uniform2f(at.uPixels, width / 2, height / 2);
    gl.uniform3fv(at.uEye, eye);
    gl.uniform4fv(at.uColors, colors);
    for (const [name, value] of [['uZoom', height / 2 / Math.tan(FIELD / 2)], ['uGlass', cam.glass], ['uTime', time], ['uAlpha', alpha],
      ['uMinimum', Math.max(1.2, height / 760)], ['uLight', theme === 'light' ? 1 : 0], ['uLamp', station ? 1 : 0]]) gl.uniform1f(at[name], value);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, pointState.texture);
    gl.uniform1i(at.uState, 0);
    gpu.drawPoints(0, scene.points.length);
  }

  function render() {
    if (!scene || !target || gl.isContextLost()) return;
    look();
    gl.bindFramebuffer(gl.FRAMEBUFFER, target.draw);
    gl.viewport(0, 0, width, height);
    gl.depthMask(true);
    gl.clearDepth(1);
    gl.clear(gl.DEPTH_BUFFER_BIT);
    for (const off of [gl.CULL_FACE, gl.DEPTH_TEST, gl.BLEND]) gl.disable(off);
    gl.depthFunc(gl.LEQUAL);
    const glass = cam.glass > 0.004;
    if (!station) backdrop();
    else if (glass) surroundings();
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    if (glass) drawGlass();
    else drawSolid();
    gl.depthMask(true);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    present();
  }

  function surroundings() {
    station.fleet(sight);
    station.sky(sight, warp, cam.glass);
  }

  function backdrop() {
    const at = use('background');
    gl.uniform3fv(at.uInner, gpu.background[0]);
    gl.uniform3fv(at.uMiddle, gpu.background[1]);
    gl.uniform3fv(at.uOuter, gpu.background[2]);
    gl.uniform2f(at.uCenter, 0.5 + cam.sx / 2, 0.52 + cam.sy / 2);
    gl.uniform1f(at.uAspect, width / height);
    full();
  }

  /** Undurchsichtig: Rinde und Kleinhirn in einem Durchgang, dann Wurzeln, Stamm und Punkte. */
  function drawSolid() {
    gl.enable(gl.DEPTH_TEST);
    drawCortex(setCortex(), 0, 1);
    if (station) {
      surroundings(); // zuletzt, dann wird nur gerechnet, was man sieht
      gl.enable(gl.DEPTH_TEST);
    }
    gl.enable(gl.BLEND);
    gl.depthMask(false);
    fibres(setFibres(), true, 1.6 * cam.pages);
    if (!station) drawCortex(setCortex(), 2, 2);
    if (cam.pages > 0.01) points(cam.pages);
  }

  /** Gläsern: Rückseite, alle Fasern, dann die Vorderseite nur einmal je Bildpunkt (erst Tiefe, dann Farbe). */
  function drawGlass() {
    gl.enable(gl.BLEND);
    if (station) { // Schiffe bleiben fest und verdecken, was dahinter liegt
      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(false);
    }
    let at = setCortex();
    drawCortex(at, 0, 1, true);
    if (!station) drawCortex(at, 2, 2, true);
    const lines = setFibres();
    fibres(lines, false, cam.glass * cam.pages);
    fibres(lines, true, 1.6 * cam.pages);
    gl.enable(gl.DEPTH_TEST);
    gl.depthMask(true);
    gl.colorMask(false, false, false, false);
    at = setCortex();
    drawCortex(at, 0, 1);
    gl.colorMask(true, true, true, true);
    gl.depthMask(false);
    drawCortex(at, 0, 1);
    if (!station) drawCortex(at, 2, 2);
    if (cam.pages > 0.01) {
      points(cam.pages);
      gl.depthFunc(gl.GREATER);
      points(cam.glass * 0.8 * cam.pages);
    }
  }

  function present() {
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, target.draw);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, target.read);
    gl.blitFramebuffer(0, 0, width, height, 0, 0, width, height, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    const at = use('picture');
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, target.image);
    gl.uniform1i(at.uImage, 0);
    gl.uniform1f(at.uFade, cam.fade);
    gl.uniform3fv(at.uFadeColor, station ? station.background : gpu.background[2]);
    full();
  }

  // --- Ansicht wechseln
  /** 'gehirn' oder 'station'. Was die Station braucht, wird beim ersten Mal geladen. true, wenn sie jetzt zu sehen ist. */
  async function setSkin(name) {
    skin = name;
    if (name === 'station') {
      const now = theme, files = await loadStation(now);
      if (skin !== name || theme !== now || gl.isContextLost()) return false;
      gpu.stationModel ??= unpackStation(files.building.head, files.building.data);
      gpu.station ??= createStation({ gl, program, buffer, random: sequence }, files, gpu.stationModel);
      gpu.station.add(files);
      gpu.station.setTheme(theme);
    }
    station = name === 'station' ? gpu.station : null;
    const next = station ? gpu.stationShape ??= stationShape(gpu.stationModel, (text) => sequence(hash(text))) : onBrain;
    if (next !== shape) {
      shape = next;
      if (scene) lay();
      if (preview) showPreview(preview);
    }
    return true;
  }

  // --- Umrechnen und Treffen
  /** Ort im Raum → Anteil der Leinwand (0 bis 1) und Abstand. */
  function project(p) {
    const at = (r) => view[r] * p[0] + view[4 + r] * p[1] + view[8 + r] * p[2] + view[12 + r], w = at(3);
    return { x: (at(0) / w) * 0.5 + 0.5, y: 0.5 - (at(1) / w) * 0.5, w };
  }

  /** Wie weit eine Stelle der Oberfläche zum Betrachter zeigt (1 = genau, unter 0 = abgewandt). */
  const facing = (p, n) => dot(unit(sub(eye, p)), n);
  /** Dasselbe, aber unter 0, wenn auf der Station ein Ring oder der Kern davor steht */
  const seen = (p, n) => {
    const f = facing(p, n);
    return f > 0 && shape.covered?.(p, n, eye) ? -0.2 : f;
  };

  function visible(point) {
    if (pointState.shownGoal[point.gid] < 0.5 || pointState.markGoal[point.gid] < 0.2) return false;
    if (cam.glass > 0.5) return seen(point.p, point.n) > 0.05 || pointState.markGoal[point.gid] > 0.7 || point.kind !== 'page';
    if (point.kind === 'raw') return point.p[1] < shape.bare;
    return point.kind !== 'core' && seen(point.p, point.n) > 0.05;
  }

  /** Punkt oder Bereich unter dem Zeiger. x, y: Anteile der Leinwand, w, h: ihre Größe in CSS-Pixeln. */
  function pick(x, y, w, h, reach) {
    let best = null, distance = reach;
    for (const point of scene.points) {
      const q = project(point.p), d = Math.hypot((q.x - x) * w, (q.y - y) * h);
      if (d < distance && visible(point)) {
        distance = d;
        best = point;
      }
    }
    return best;
  }

  function pickArea(x, y, w, h) {
    const { slotsC } = model.head;
    let best = -1, distance = 26;
    for (let s = 0; s < 2 * slotsC; s++) {
      const { p, n } = shape.seat(s), q = project(p), d = Math.hypot((q.x - x) * w, (q.y - y) * h);
      if (d < distance && seen(p, n) >= 0.12) {
        distance = d;
        best = s;
      }
    }
    const area = best < 0 ? -1 : scene.region.charCodeAt(best) - 65;
    return area >= 0 && area < scene.areas.length ? area : -1;
  }

  // --- Hervorheben
  /** Hebt Punkte hervor (Nummer → 0 bis 1), die übrigen bekommen rest. Verbindungen leuchten, wenn beide Enden es tun. */
  function mark(points = null, rest = 0.12, links = null) {
    pointState.markGoal.fill(points ? rest : 0.5);
    if (points) for (const [gid, value] of points) pointState.markGoal[gid] = value;
    const linkRest = points || links ? Math.min(rest, 0.3) * 0.5 : 0.5;
    scene.links.forEach((link, i) => {
      const both = points?.has(link.a.gid) && points.has(link.b.gid);
      linkState.markGoal[i] = links?.has(i) ? 1 : both && !links ? Math.min(points.get(link.a.gid), points.get(link.b.gid)) : linkRest;
    });
    goal.crowd = Math.min(1, (24 / Math.max(links?.size ?? 0, 1)) ** 0.8);
  }

  function rings(gids) {
    pointState.ring.fill(0);
    for (const gid of gids) pointState.ring[gid] = 255;
    pointState.changed = true;
  }

  /** Zeitreise: zeigt nur, was es an diesem Tag schon gab. null = alles. Liefert die Zahl der Seiten je Bereich. */
  function setDay(day = null) {
    const there = (born) => (day === null || born <= day ? 1 : 0), counts = new Array(scene.areas.length).fill(0);
    for (const point of scene.points) {
      const shown = there(point.born);
      pointState.shownGoal[point.gid] = shown;
      if (point.kind === 'page') counts[point.area] += shown;
    }
    scene.links.forEach((link, i) => { linkState.shownGoal[i] = there(link.born); });
    scene.areas.forEach((area, i) => { fillGoal[i] = day === null || !area.count ? 1 : Math.sqrt(counts[i] / area.pages.length || 0); });
    return counts;
  }

  prepare();
  return {
    gl, cam, goal, field: FIELD, show, showPreview, palette, resize, step, settle, render, look, project, facing: seen, visible, pick, pickArea, mark, rings, setDay, setSkin,
    get skin() { return skin; },
    get shape() { return shape; },
    set warp(value) { warp = value; },
    get scene() { return scene; },
    get lost() { return gl.isContextLost(); },
    get preview() { return preview; },
    get theme() { return theme; },
    set stiffness(value) { stiffness = value; },
    set hover(area) { hover = area; },
    set focus(area) { focus = area; },
    get travelling() { return travel[0] >= 0; },
    /** Ein Licht läuft in seconds Sekunden an einer Verbindung entlang. */
    travel(link, forward, seconds) {
      travel = [link, 0, forward ? 1 : -1];
      travelSpeed = 1 / seconds;
    },
    /** Nach einem Verlust der Grafikkarte: alles neu anlegen. */
    restore() {
      const old = scene;
      scene = null;
      preview = station = null;
      shape = onBrain;
      prepare();
      if (old) show(old);
      if (skin !== 'gehirn') setSkin(skin).catch(() => {});
    },
  };
}
