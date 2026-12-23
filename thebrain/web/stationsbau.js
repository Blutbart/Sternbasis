// Der Bau der Raumstation: wo Seiten, Quellen, Kernseiten und Originale auf ihr sitzen und welchen Weg die Verbindungen
// durch Ringe, Brücken und Kern nehmen. Welche Nummer eine Seite hat, bestimmt der Kern (layout.py). Das Modell erzeugt
// werkzeuge/sternenbasis/station.py.
import { DECKS } from './schiffe.js';

const STORE = 65534; // Lager der Quellen unten im Kern. Darüber: ohne Bereich
export const PAGES = 3368; // Plätze für Seiten, gerade Nummern auf der einen Hälfte, ungerade auf der anderen
const DOCKING = 1.10, LIVING = 0.60; // Radien der beiden Ringe
const ARMS = [ // Mittellinie der Arme (Abstand, Höhe): gerade Nummern nach oben, ungerade nach unten
  [[1.105, 0.02], [1.185, 0.16], [1.205, 0.34], [1.150, 0.52], [1.035, 0.67], [0.880, 0.780]],
  [[1.105, -0.02], [1.180, -0.14], [1.185, -0.29], [1.115, -0.44], [0.990, -0.56], [0.845, -0.640]],
];
const CORE = [[0, 0.075, 0], [0.075, 0.015, 0.045], [-0.075, 0.015, 0.045], [0, -0.04, -0.085]];

const SIXTH = Math.PI / 3, TURN = Math.PI * 2;

const polar = (r, y, a) => [r * Math.sin(a), y, r * Math.cos(a)];
const angleOf = (p) => Math.atan2(p[0], p[2]);
const around = (a) => a - Math.round(a / TURN) * TURN; // auf −180° bis 180° bringen
const distance = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
const unit = (a) => {
  const l = Math.hypot(...a) || 1;
  return a.map((v) => v / l);
};

/** Gepacktes Modell (Spalten, Unterschiede zum Vorgänger, Bytes nach Stellenwert) → Zahlenfelder für die Grafikkarte und die Plätze */
export function unpackStation({ points, indices, places, scale }, data) {
  const raw = new Uint8Array(data), whole = new ArrayBuffer(points * 16), words = new Uint16Array(whole), bytes = new Uint8Array(whole);
  let at = 0;
  const column = (count, size, put) => {
    for (let i = 0, last = 0; i < count; i++) {
      let step = 0;
      for (let k = 0; k < size; k++) step |= raw[at + k * count + i] << (8 * k);
      last = (last + step) | 0;
      put(i, last);
    }
    at += count * size;
  };
  for (let c = 0; c < 4; c++) column(points, 2, (i, v) => { words[i * 8 + c] = v; }); // Ort und Platz
  for (let c = 8; c < 14; c++) column(points, 1, (i, v) => { bytes[i * 16 + c] = v; }); // Normale, freie Richtung, Schatten, Stoff
  const index = new Uint32Array(indices), rows = new Int16Array(places * 6), slot = new Uint16Array(points);
  column(indices, 4, (i, v) => { index[i] = v; });
  column(places * 6, 2, (i, v) => { rows[i] = v; });
  for (let i = 0; i < points; i++) slot[i] = words[i * 8 + 3];
  const seats = Array.from({ length: places }, (_, i) => {
    const v = (k) => rows[k * places + i] / 32767;
    return { p: [v(0) * scale, v(1) * scale, v(2) * scale], n: [v(3), v(4), v(5)] };
  });
  return { vertices: bytes, index, slot, seats, scale };
}

/** Bereich zu einem Platz (Nummern wie in raum.js: store für das Lager, neutral ohne Bereich) */
export function regionOf(slot, region, { store, neutral }) {
  const letter = slot < PAGES ? region.charCodeAt(slot) - 65 : -1;
  return slot === STORE ? store : letter >= 0 && letter < store ? letter : neutral;
}
/** Bereich je Punkt des Netzes */
export const stationRegions = (slots, region, numbers) => Uint8Array.from(slots, (slot) => regionOf(slot, region, numbers));

/** Wohin die Kamera schaut, um einen Platz zu sehen: schräg von außen und oben, auch wenn er nach innen oder unten zeigt */
const viewOf = (p, n) => {
  const out = unit([p[0], 0, p[2]]);
  return unit([n[0] * 0.35 + out[0] * 0.8, 0.42 + n[1] * 0.25 + (p[1] < -0.2 ? -0.5 : 0), n[2] * 0.35 + out[2] * 0.8]);
};

// --- Wege durch die Station ------------------------------------------------------------------------------------------------
const armLine = (i, from) => { // vom Platz am Arm hinunter zum Andockring
  const line = ARMS[i % 2];
  let best = 0;
  line.forEach(([r, y], k) => { if (Math.hypot(r - from[0], y - from[1]) < Math.hypot(line[best][0] - from[0], line[best][1] - from[1])) best = k; });
  return line.slice(0, best + 1).reverse().map(([r, y]) => polar(r - 0.004, y, i * SIXTH));
};

/** Vom Platz ins Innere: Punkte bis zum nächsten Gang, dessen Radius (0 = Kern) und der Winkel dort */
function entry(point) {
  const { p } = point, r = Math.hypot(p[0], p[2]), y = p[1], a = angleOf(p);
  if (point.kind === 'raw') return { points: [[p[0] * 0.5, -0.66, p[2] * 0.5], [p[0] * 0.3, -0.56, p[2] * 0.3]], ring: 0, a, y: -0.44 };
  if (point.kind === 'core') return { points: [], ring: 0, a, y };
  if (r < 0.34) return { points: [polar(r * 0.55, y, a)], ring: 0, a, y };
  if (r > 0.80 && Math.abs(y) > 0.075) {
    const i = (Math.round(a / SIXTH) + 6) % 6;
    return { points: armLine(i, [r, y]), ring: DOCKING, a: i * SIXTH };
  }
  if (r > 1.0) return { points: [polar(DOCKING, y * 0.2, a)], ring: DOCKING, a };
  if (r > 0.735) return { points: [polar(r, 0, a)], ring: r > 0.87 ? DOCKING : LIVING, a };
  if (r > 0.47) return { points: [polar(LIVING, y * 0.3 + 0.006, a)], ring: LIVING, a };
  return { points: [polar(r, 0.004, a)], ring: LIVING, a };
}

/** Bogen auf einem Ring, ohne den Anfang */
function arc(r, from, to) {
  const way = around(to - from), steps = Math.max(1, Math.round(Math.abs(way) / 0.2));
  return Array.from({ length: steps }, (_, k) => polar(r, 0.003, from + (way * (k + 1)) / steps));
}
const nearestGate = (a, b, shift) => { // Brücke (shift 0) oder Speiche (shift 0,5), die am besten auf dem Weg von a nach b liegt
  let best = 0, cost = Infinity;
  for (let i = 0; i < 6; i++) {
    const gate = (i + shift) * SIXTH, c = Math.abs(around(gate - a)) * 1.6 + Math.abs(around(b - gate));
    if (c < cost - 1e-6) [best, cost] = [gate, c];
  }
  return best;
};

function inward(from, target) { // vom Gang bis in den Kern
  const out = [];
  let { a } = from;
  if (from.ring === DOCKING) {
    const gate = nearestGate(a, target, 0);
    out.push(...arc(DOCKING, a, gate), polar(0.96, 0, gate), polar(0.80, 0, gate), polar(LIVING, 0.003, gate));
    a = gate;
  }
  const spoke = nearestGate(a, target, 0.5);
  out.push(...arc(LIVING, a, spoke), polar(0.42, 0.004, spoke), polar(0.24, 0.004, spoke));
  return out;
}

function corridor(from, to) {
  if (from.ring === to.ring && from.ring && Math.abs(around(to.a - from.a)) < 1.9) return arc(from.ring, from.a, to.a);
  if (from.ring && to.ring && Math.abs(around(to.a - from.a)) < 1.9) {
    const out = from.ring === DOCKING, [x, y] = out ? [from.a, to.a] : [to.a, from.a], gate = nearestGate(x, y, 0);
    const way = [...arc(DOCKING, x, gate), polar(0.96, 0, gate), polar(0.80, 0, gate), polar(LIVING, 0.003, gate), ...arc(LIVING, gate, y)];
    return out ? way : [polar(LIVING, 0.003, y), ...way.reverse()];
  }
  const shaft = (end, a) => (end.ring ? [polar(0.09, 0, a)] : [polar(0.07, end.y > 0.1 ? 0.08 : end.y < -0.1 ? -0.12 : 0, a), polar(0.05, end.y * 0.8, end.a)]);
  const a = from.ring ? from.a : to.a, b = to.ring ? to.a : from.a;
  return [...(from.ring ? inward(from, b) : []), ...shaft(from, a), ...shaft(to, b).reverse(), ...(to.ring ? inward(to, a).reverse() : [])];
}

/** Stützpunkte gleichmäßig auf den Weg verteilen, damit die Faser überall gleich fein ist */
function even(points) {
  const lengths = points.slice(1).map((p, i) => distance(p, points[i])), total = lengths.reduce((a, b) => a + b, 0), count = Math.max(4, Math.round(total / 0.075)), out = [];
  let i = 0, before = 0;
  for (let k = 0; k <= count; k++) {
    const at = (total * k) / count;
    while (i < lengths.length - 1 && before + lengths[i] < at) before += lengths[i++];
    const t = lengths[i] ? Math.min(1, (at - before) / lengths[i]) : 0;
    out.push(points[i].map((v, c) => v + (points[i + 1][c] - v) * t));
  }
  return out;
}

function route({ a, b }, from, to, R) {
  const wobble = [R(), R(), R()].map((v, i) => (v + R() - 1) * (i === 1 ? 0.034 : 0.044)); // jede Faser hat ihre Spur im Gang
  const start = entry(a), end = entry(b), way = distance(from, to) < 0.16 && a.kind !== 'raw' && a.kind !== 'core'
    ? [from.map((v, c) => (v + to[c]) / 2 - (a.n[c] + b.n[c]) * 0.022)] // Nachbarn: ein kurzer Bogen unter der Hülle
    : [...start.points, ...corridor(start, end), ...end.points.slice().reverse()];
  const path = even([from, ...way, to]);
  return path.map((p, i) => {
    const s = Math.min(1, i / 2.5, (path.length - 1 - i) / 2.5);
    return p.map((v, c) => v + wobble[c] * s);
  });
}

// --- Was wovor steht -------------------------------------------------------------------------------------------------------------
const CORE_SHAPE = [[-0.65, 0.12], [-0.50, 0.12], [-0.46, 0.20], [-0.17, 0.20], [-0.09, 0.19], [0.11, 0.22], [0.23, 0.19], [0.30, 0.075], [0.36, 0.10], [0.40, 0.14], [0.48, 0.05]];
function inside(x, y, z) {
  const r = Math.hypot(x, z), h = Math.abs(y);
  if ((h < 0.042 && Math.abs(r - DOCKING) < 0.068) || (h < 0.050 && Math.abs(r - LIVING) < 0.105)) return true;
  if (r > 0.24 || y < CORE_SHAPE[0][0] || y > 0.48) return false;
  const i = CORE_SHAPE.findIndex(([at]) => at >= y), [y0, r0] = CORE_SHAPE[Math.max(0, i - 1)], [y1, r1] = CORE_SHAPE[i];
  return r < r0 + (r1 - r0) * (y1 > y0 ? (y - y0) / (y1 - y0) : 0) - 0.008;
}

/** Steht zwischen dieser Stelle und dem Betrachter ein Ring oder der Kern? */
function covered(p, n, eye) {
  const way = unit(eye.map((v, c) => v - p[c])), start = p.map((v, c) => v + n[c] * 0.02);
  for (let t = 0.03; t < 2.5; t += 0.035) {
    if (inside(start[0] + way[0] * t, start[1] + way[1] * t, start[2] + way[2] * t)) return true;
  }
  return false;
}

// --- Bauplan für raum.js ---------------------------------------------------------------------------------------------------------------
/** Alles, was raum.js und buehne.js über die Form wissen müssen */
export function stationShape(model, random) {
  const seat = (number) => ({ ...model.seats[number], side: number % 2 ? -1 : 1 });
  return {
    seat, route, covered, steps: 44,
    source: (number) => seat(PAGES + number),
    core: (i) => ({ p: CORE[i % 4], n: [0, 1, 0] }),
    look: viewOf,
    original(path, count) {
      // auf der Tür eines Behälters. Sind es mehr Dateien als Behälter, teilen sie sich eine Tür
      const R = random(path), pick = (n) => Math.floor(R() * n), high = DECKS.high(pick(DECKS.count), pick(DECKS.levels)), a = (pick(DECKS.places) / DECKS.places) * TURN, M = 1 / 230;
      const n = polar(1, 0, a), aside = (R() - 0.5) * 2.4 * M, up = (R() - 0.5) * 2.2 * M;
      return { p: [n[0] * DECKS.door * M + n[2] * aside, DECKS.middle + high * M + up, n[2] * DECKS.door * M - n[0] * aside], n, size: count > 400 ? 0.0032 : 0.0042 };
    },
    /** Mitte eines Bereichs, je Hälfte eine */
    anchors(region, index) {
      const letter = String.fromCharCode(65 + index), out = [];
      for (const half of [0, 1]) {
        const own = [];
        for (let s = half; s < PAGES; s += 2) if (region[s] === letter) own.push(seat(s));
        if (!own.length) continue;
        const center = own.reduce((t, s) => t.map((v, c) => v + s.p[c] / own.length), [0, 0, 0]), away = unit([center[0], 0, center[2]]);
        const goal = center.map((v, c) => v + away[c] * 0.12 + (c === 1 ? 0.04 : 0)), cost = (s) => distance(s.p, goal) - 0.10 * s.n[1];
        const best = own.reduce((a, b) => (cost(b) < cost(a) ? b : a));
        out.push({ p: best.p, n: viewOf(best.p, best.n), side: best.side, seats: own.length });
      }
      return out.sort((a, b) => b.seats - a.seats);
    },
    sources: [0.6, 2.7, 4.8].map((a) => ({ p: polar(0.204, -0.30, a), n: polar(1, 0, a) })),
    originals: [{ p: [0, -0.80, 0], n: null }],
    views: { home: { az: 1.34, el: 0.36, at: [0, 0.0, 0], zoom: 1 }, rules: { az: 0.62, el: 0.42, at: [0, 0.03, 0], zoom: 1.12 },
      care: { az: 1.9, el: 0.40, at: [0, 0, 0], zoom: 1 }, new: { az: 0.95, el: 0.46, at: [0, 0.0, 0], zoom: 1 } },
    wide: 2.68, tall: 0.98, foot: 84, // foot: so viel Platz bleibt unten für die Zeitleiste frei
  };
}
