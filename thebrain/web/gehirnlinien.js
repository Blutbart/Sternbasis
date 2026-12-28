// Alle Lichtlinien im Gehirn als Zahlen für die Grafikkarte: Leitungen in den Furchen, Wände aus Licht, Bögen, Lichtsäulen, Spuren auf dem Boden.
// Die Farbe steht als code dabei: die Nummer des nächsten Platzes, oder unter 0 direkt der Bereich (-1 - Nummer), siehe gehirnshader.js.
import { FLOOR, MM } from './gehirnform.js';
import { NOWHERE } from './gehirnstadt.js';
import { add, hash, length, mix, sequence, sub, unit } from './raum.js';

const STEPS = 256; // Zufallszahlen in Stufen, damit sie in der Grafikkarte genau ankommen
const ARCS = 20;   // mehr Bögen sehen aus wie Kratzer
export const direct = (region) => -1 - region;
const value = (v, i) => (typeof v === 'function' ? v(i) : v);

/** Zwischenpunkte einfügen, damit eine Linie auch aus der Nähe rund ist */
export function rounded(points) {
  const at = (i) => points[Math.max(0, Math.min(points.length - 1, i))];
  return points.flatMap((p, i) => (i < points.length - 1 ? [p, p.map((_, k) => (9 * (at(i)[k] + at(i + 1)[k]) - at(i - 1)[k] - at(i + 2)[k]) / 16)] : [p]));
}

/** Linienzüge { points, width, gain, dice, code } → je Punkt Ort, halbe Breite, Kraft, Länge bis hier, Zufallszahl, Farbe. gain und code dürfen
 *  Funktionen der Punktnummer sein. Vor und nach jedem Zug steht ein leerer Punkt mit Kraft -1. */
export function bands(ways) {
  const out = [];
  for (const { points, width, gain = 1, dice = 0, code } of ways) {
    let long = 0;
    out.push(...points[0], 0, -1, 0, 0, 0);
    points.forEach((p, i) => {
      if (i) long += length(sub(p, points[i - 1]));
      out.push(...p, value(width, i), value(gain, i), long, Math.floor(dice * STEPS) / STEPS, value(code, i));
    });
    out.push(...points.at(-1), 0, -1, 0, 0, 0);
  }
  return new Float32Array(out);
}

/** Züge { points, ups, dice, code } → Wände: je Punkt Ort, Länge bis hier, Richtung nach außen, Farbe + Zufallszahl */
export function walls(ways) {
  const out = [];
  for (const { points, ups, dice, code } of ways) {
    let long = 0;
    points.forEach((p, i) => {
      if (i) long += length(sub(p, points[i - 1]));
      out.push(...p, long, ...value(ups, i), value(code, i) + Math.floor(dice * STEPS) / STEPS);
    });
    out.push(...points.at(-1), -1, 0, 0, 1, 0);
  }
  return new Float32Array(out);
}

/** Die Leitungen einer Hälfte aus der Formdatei, name: haupt oder neben. Der Abstand zur Mitte kommt erst beim Zeichnen dazu. */
export function wires(model, name, width, gain) {
  const list = model.part(name), out = name === 'haupt' ? model.part('haupt_n') : null, z = sequence(7);
  let first = 0;
  return model.head.linien[name].map((long) => {
    const index = Array.from({ length: long }, (_, i) => first + i), codes = index.map((i) => list[i * 4 + 3]), ups = out && index.map((i) => unit([out[i * 4], out[i * 4 + 1], out[i * 4 + 2]]));
    first += long;
    return { points: rounded(index.map((i) => [list[i * 4] / 32767, list[i * 4 + 1] / 32767, list[i * 4 + 2] / 32767])), width, gain, dice: z(), code: (i) => codes[i >> 1],
      ups: ups && ((i) => (i % 2 ? unit(mix(ups[i >> 1], ups[(i >> 1) + 1], 0.5)) : ups[i >> 1])) };
  });
}

/** Lichtbögen zwischen verlinkten Häusern verschiedener Viertel, höchstens einer je Paar. Sie halten Abstand zur Form. */
export function arcs(model, scene, homes) {
  const drawn = new Set(), out = [], pairs = scene.links.slice(0, scene.inner).filter(({ a, b }) => a.kind === 'page' && b.kind === 'page' && a.area !== b.area)
    .map((link) => ({ link, order: hash(`${link.a.id} ${link.b.id}`) })).sort((x, y) => x.order - y.order);
  for (const { link: { a, b, born }, order } of pairs) {
    const key = `${Math.min(a.area, b.area)} ${Math.max(a.area, b.area)}`, from = homes[a.gid], to = homes[b.gid];
    if (drawn.has(key) || from.p[2] + to.p[2] < 0.35) continue; // unten herum wären sie im Weg
    drawn.add(key);
    const high = 0.1 + 0.3 * length(sub(from.p, to.p)), start = add(from.p, from.t, from.high), end = add(to.p, to.t, to.high), one = add(start, from.t, high * 1.5), two = add(end, to.t, high * 1.5);
    const points = Array.from({ length: 57 }, (_, i) => {
      const t = i / 56, u = 1 - t, p = [0, 1, 2].map((k) => u ** 3 * start[k] + 3 * u * u * t * one[k] + 3 * u * t * t * two[k] + t ** 3 * end[k]), bow = Math.max(0, Math.sin(Math.PI * t));
      if (!i || i === 56) return p;
      const { n, h } = model.hullAt(p), least = 0.04 + high * 0.9 * bow;
      return h < least ? add(p, n, (least - h) * Math.min(1, bow * 2.2)) : p;
    });
    for (let round = 0; round < 3; round++) for (let i = 1; i < 56; i++) points[i] = points[i].map((v, k) => v / 2 + (points[i - 1][k] + points[i + 1][k]) / 4);
    out.push({ points, width: 0.2 * MM, dice: (order % 997) / 997, code: (i) => direct(i < 28 ? a.area : b.area), born });
    if (out.length === ARCS) break;
  }
  return out;
}

/** Eine Lichtsäule je Bereich, auf dem höchsten Haus */
export function beams(scene, homes) {
  return scene.areas.filter((area) => area.pages.length).map((area) => {
    const top = area.pages.map((page) => homes[page.gid]).reduce((a, b) => (b.high > a.high ? b : a)), foot = add(top.p, top.t, top.high);
    return { points: Array.from({ length: 25 }, (_, i) => add(foot, top.t, (0.62 * i) / 24)), width: 0.34 * MM, gain: (i) => (1 - i / 24) ** 1.6, dice: (top.seed % 997) / 997, code: direct(area.index) };
  });
}

const GRID = 0.24; // Abstand der Linien auf dem Boden
const LOOPS = [
  [[-7, -6], [-3, -6], [-3, -9], [4, -9], [4, -5], [8, -5], [8, 3], [5, 3], [5, 7], [-2, 7], [-2, 5], [-7, 5]],
  [[-4, -4], [2, -4], [2, -7], [6, -7], [6, 4], [3, 4], [3, 8], [-5, 8], [-5, 2], [-4, 2]],
  [[3, -3], [9, -3], [9, -8], [12, -8], [12, 6], [7, 6], [7, 2], [3, 2]],
  [[-10, -3], [-4, -3], [-4, 3], [-6, 3], [-6, 9], [-12, 9], [-12, 1], [-10, 1]],
  [[-3, 3], [4, 3], [4, 6], [9, 6], [9, 11], [-1, 11], [-1, 8], [-3, 8]],
  [[-8, -10], [1, -10], [1, -5], [-2, -5], [-2, -3], [-8, -3]],
];
/** Lichter, die auf dem Boden im rechten Winkel ihre Runden drehen. Sie tragen die Farben der Bereiche. */
export function loops(scene) {
  const colors = scene.areas.filter((area) => area.pages.length).map((area) => area.index);
  return LOOPS.map((corners, k) => {
    const points = corners.flatMap(([x, y], i) => {
      const [toX, toY] = corners[(i + 1) % corners.length], steps = Math.max(Math.abs(toX - x), Math.abs(toY - y));
      return Array.from({ length: steps }, (_, j) => [(x + ((toX - x) * j) / steps) * GRID, (y + ((toY - y) * j) / steps) * GRID, FLOOR + 0.001]);
    });
    return { points: [...points, points[0]], ups: [0, 0, 1], dice: 0.5, code: direct(colors.length ? colors[(k * 5) % colors.length] : NOWHERE), long: points.length * GRID };
  });
}

/** Wege durch die Straßen (createStreets().ways) als leuchtende Bänder. Jeder trägt die Farbe des Hauses, zu dem er führt. */
export const lanes = (ways) => ways.map(({ points, region }, i) => ({ points: rounded(points), width: 0.34 * MM, dice: (i * 0.37) % 1, code: direct(region) }));
