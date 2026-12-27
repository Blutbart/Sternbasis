// Das Ereignis „Das Wurmloch“ erklärt, was mit Neuem geschieht: Ein Frachter bringt ein Original ins Lager, die KI liest es,
// und das Wissen wandert als Licht zu den Seiten. Gibt es im Brain schon Originale, sind es die echten Wege und Seiten.
import { along, cross, pathAt, plus, smooth, times, unit, within } from './film.js';
import { createStory } from './schauspiel.js';
import { placed } from './schiffe.js';
import { ai, named } from './zustand.js';

const ANGLE = 0.75 * Math.PI; // dorthin zeigt das Tor am Lager (schiffe.py), zwischen zwei unteren Armen hindurch
const OUT = [Math.sin(ANGLE), 0, Math.cos(ANGLE)], UP = [0, 1, 0], ASIDE = cross(UP, OUT);
/** out: weg von der Station, aside: quer dazu, y: Höhe */
const at = (out, aside, y) => [OUT[0] * out + ASIDE[0] * aside, y, OUT[2] * out + ASIDE[2] * aside];
export const GATE = at(3.5, 0.10, -0.52), SIZE = 0.44;
const DOCK = at(0.3735, 0, -0.785);
const COME = unit(plus(at(1.4, 0, -0.80), GATE, -1)); // so kommt er heraus
export const DOCKED = 44, READ = 48.5, HOLD = 66, LONG = 82;
const LEAVE = 68.6, CLOSE = 77.4;

// Bahn der Schiffsmitte
const WAY = [[14.2, plus(GATE, COME, -0.05)], [17, plus(GATE, COME, 0.20)], [21, plus(GATE, COME, 0.52)], [27, plus(GATE, COME, 1.12)], [33, at(1.45, 0.02, -0.775)], [38, at(0.72, 0, -0.785)], [41.5, at(0.45, 0, -0.785)], [DOCKED, DOCK]];
const BACK = [[LEAVE, DOCK], [70.6, at(0.45, 0, -0.785)], [73.5, at(0.95, 0, -0.77)], [76, at(2.2, 0.05, -0.68)], [77.6, plus(GATE, COME, -0.24)]];
const TURN = [[14.2, COME], [24, COME], [31, times(OUT, -1)], [LONG, times(OUT, -1)]];

/** Der Frachter zur Sekunde t. Zurück fährt er rückwärts hinaus, wie er gekommen ist. */
export function shipAt(t) {
  if (t < WAY[0][0] || t > BACK.at(-1)[0]) return null;
  return placed(t < LEAVE ? pathAt(WAY, t) : pathAt(BACK, t), pathAt(TURN, t), 0.05 * Math.sin(t * 0.4) * (1 - smooth(33, 39, t)));
}
const open = (t) => smooth(10.6, 13.6, t) * (1 - smooth(CLOSE, CLOSE + 1.7, t));

export const CHAPTERS = [{ at: 0, name: 'Das Lager' }, { at: 13.4, name: 'Das Wurmloch' }, { at: 20.4, name: 'Der Frachter' }, { at: 34, name: 'Andocken' }, { at: 47.5, name: 'Lesen' }, { at: 61, name: 'Deine Seiten' }, { at: 68, name: 'Abflug' }];
const LINES = [
  [0.6, 4.4, 'Hier unten liegen deine Originale. Verträge, Rechnungen, Fotos.'],
  [4.9, 8.8, 'So, wie sie angekommen sind. Daran ändert niemand ein Komma.'],
  [9.8, 12.8, 'Moment. Da kommt etwas Neues.'],
  [13.6, 17.6, 'Andere nennen das Posteingang. Ich fand ein Wurmloch angemessener.'],
  [20.6, 25.6, 'Du ziehst eine Datei ins Fenster oder schreibst etwas auf. Mehr ist es nicht.'],
  [26.4, 30.6, 'Den Rest der Strecke übernimmt der Frachter.'],
  [34.4, 38.4, 'Einparken. Das macht er auch nicht zum ersten Mal.'],
  [44.2, 47.4, 'Angedockt. Dein Original ist im Lager.'],
  [48.0, 52.6, 'Jetzt liest Claude. Alles, sogar das Kleingedruckte.'],
  [53.2, 58.2, 'Erst entsteht eine Quellenseite. Von dort wandert das Wissen auf die passenden Seiten.'],
  [58.6, 61.4, 'Passt keine, entsteht eine neue.'],
  [62.0, 67.9, 'Jedes Licht ist eine Seite, die aus diesem Original lebt. Klick eine an.'],
  [68.3, 71.6, 'Der Frachter muss weiter. Das Original bleibt.'],
  [72.6, 77.0, 'Fragt jemand, woher du das weißt: Da unten liegt der Beweis.'],
  [78.6, LONG, 'Bring ihm ruhig etwas mit. Es ist noch Platz im Lager.'],
];

/** Das Original, an dem sich am besten zeigen lässt, wohin sein Wissen geht. first: die Leitung zu seiner Quellenseite, falls es eine gibt,
 *  branches: von dort (sonst vom Original selbst) zu den Seiten, jede { b: Seite, path }. */
export function exampleOf(scene, most = 5) {
  if (!scene) return { original: null, first: null, branches: [] };
  const from = new Map(), pages = new Map(), push = (map, key, value) => map.set(key, [...(map.get(key) ?? []), value]);
  scene.links.forEach((link, i) => {
    if (!link.path) return;
    if (i >= scene.inner) push(from, link.a, { b: link.b, path: link.path });
    else if (link.b.kind === 'source' && link.a.kind === 'page') push(pages, link.b, { b: link.a, path: link.path.toReversed() });
  });
  let best = { original: null, first: null, branches: [] }, value = 0;
  for (const [original, links] of from) {
    const first = links.filter((l) => l.b.kind === 'source').sort((a, b) => (pages.get(b.b)?.length ?? 0) - (pages.get(a.b)?.length ?? 0))[0] ?? null;
    const branches = (pages.get(first?.b) ?? links.filter((l) => l !== first)).slice(0, most), worth = branches.length + (first ? 1.5 : 0);
    if (worth > value) [best, value] = [{ original, first, branches }, worth];
  }
  best.branches.sort((a, b) => a.b.look[1] - b.b.look[1]);
  return best;
}

/** Leitungen für ein leeres Brain: vom Lager zu ein paar freien Plätzen */
const freeLinks = (shape) => [14, 41, 77, 120].map((number) => {
  const { p, n } = shape.seat(number), path = Array.from({ length: 45 }, (_, i) => { const u = i / 44, r = smooth(0.35, 1, u); return [p[0] * r, -0.78 + (p[1] + 0.78) * smooth(0, 0.62, u), p[2] * r]; });
  return { b: { p, n, look: shape.look(p, n) }, path };
});

const COLD = [0.35, 0.75, 1.25], WARM = [1.2, 0.82, 0.42];

/** scene: Inhalt der Station (raum.js) oder null, shape: ihre Form */
export function loadArrival(scene, shape) {
  const { original, first, branches } = exampleOf(scene), ways = branches.length || first ? branches : freeLinks(shape), name = (point) => point.title || point.id;
  const legs = [...(first ? [{ ...first, start: READ + 0.5, run: 4.4 }] : []), ...ways.map((way, i) => (first ? { ...way, start: 53.8 + 0.5 * i, run: 5 } : { ...way, start: READ + 0.6 + 0.6 * i, run: 8.6 }))];
  const goal = (ways[0] ?? first).b, near = (point, far, side = 0) => plus(plus(point.p, point.look, far), unit(cross(UP, point.look)), side);
  const lines = LINES.map(([from, to, text]) => [from, to, named(text)]), change = (from, text) => { lines.find((l) => l[0] === from)[2] = text; };
  if (!first) change(53.2, 'Was darin steht, wandert auf die passenden Seiten. Zuerst auf die, die es schon gibt.');
  if (!original) {
    change(0.6, 'Hier unten ist Platz für deine Originale. Verträge, Rechnungen, Fotos.');
    change(62.0, 'So sieht das aus, sobald du etwas hineingibst. Noch ist hier alles frei.');
  } else if (legs.length === 1) change(62.0, 'Dieses Licht ist eine Seite, die aus dem Original lebt. Klick sie an.');

  const store = original?.p ?? [0, -0.78, 0], stop = first?.b ?? null, side = stop ? Math.atan2(stop.p[0], stop.p[2]) : ANGLE - 1.1;
  const ring = (angle, r, y) => [Math.sin(angle) * r, y, Math.cos(angle) * r], drift = Math.atan2(Math.sin(side - ANGLE), Math.cos(side - ANGLE));
  const gap = Math.round((side + 0.3) / (Math.PI / 1.5)) * (Math.PI / 1.5); // zwischen den unteren Armen
  const middle = legs.reduce((sum, leg) => plus(sum, leg.b.look), [0, 0, 0]), wide = unit([middle[0] + 1e-3, Math.max(-0.35 * Math.hypot(...middle), Math.min(0.6 * Math.hypot(...middle), middle[1])), middle[2]]);
  const shots = [
    { keys: [ // im Frachtgitter, dann zieht die Schärfe hinaus, wo sich etwas öffnet
      [0, at(-0.30, 0.26, -0.70), [0, -0.78, 0], null, 0.012, 0.62], [5, at(-0.31, 0.24, -0.735), [0, -0.775, 0], null, 0.014, 0.58], [9.2, at(-0.31, 0.215, -0.75), at(0.3, 0.12, -0.75), null, 0.016, 0.50],
      [13.4, at(-0.30, 0.205, -0.755), at(2.4, 0.135, -0.60), null, 0.012, 0.36]] },
    { keys: [ // vor der Kugel, der Bug kommt heraus
      [13.4, plus(plus(GATE, COME, 1.55), ASIDE, 1.05), GATE, null, 0.007, 0.60], [17.4, plus(plus(plus(GATE, COME, 1.30), ASIDE, 0.80), UP, 0.10), plus(GATE, COME, 0.10), null, 0.008, 0.56], [20.4, plus(plus(plus(GATE, COME, 1.22), ASIDE, 0.62), UP, 0.14), plus(GATE, COME, 0.30), null, 0.009, 0.54]] },
    { ship: true, keys: [ // dicht am Schiff entlang (in m, gemessen am Schiff)
      [20.4, [-34, 9, 44], [0, 0, 26], null, 0.012, 0.60], [24, [-30, 6, 8], [0, 0, 2], null, 0.013, 0.62], [27.6, [-27, 11, -34], [0, 0, -14], null, 0.012, 0.64]] },
    { ship: true, keys: [ // hinterher, voraus die Station
      [27.6, [16, 17, -86], [0, 2, 20], 0.22, 0.004, 0.62], [30.6, [10, 19, -82], [0, 4, 80], 0.27, 0.003, 0.58], [34, [4, 20, -78], [0, 6, 120], 1.30, 0.005, 0.54]] },
    { keys: [ // am Gitter, er kommt auf uns zu
      [34, at(0.16, 0.34, -0.70), at(1.0, 0.02, -0.785), null, 0.010, 0.62], [38.5, at(0.10, 0.31, -0.72), at(0.42, 0, -0.785), null, 0.013, 0.64], [44, at(0.11, 0.235, -0.735), at(0.19, 0, -0.785), null, 0.017, 0.62], [47.5, at(0.03, 0.29, -0.72), at(0.14, 0, -0.785), null, 0.016, 0.64]] },
    { keys: [ // das Licht steigt vom Lager in den Kern
      [47.5, ring(ANGLE + 0.25 * drift, 0.50, -0.86), store, null, 0.010, 0.62], [50.6, ring(ANGLE + 0.7 * drift, 0.66, -0.70), [0, -0.50, 0], null, 0.008, 0.64],
      [53.6, stop ? near(stop, 0.40, 0.08) : ring(side, 0.80, -0.40), stop?.p ?? [0, -0.30, 0], null, 0.011, 0.62]] },
    { whole: true, keys: [ // und fächert sich auf
      [53.6, ring(gap - 0.10, 1.75, -0.62), [0, -0.22, 0], null, 0.004, 0.62], [57.2, ring(gap + 0.16, 1.95, -0.66), [0, -0.16, 0], null, 0.004, 0.62]] },
    { keys: [[57.2, near(goal, 0.52, 0.14), goal.p, null, 0.011, 0.62], [61, near(goal, 0.34, 0.06), goal.p, null, 0.015, 0.60]] },
    { whole: true, keys: [ // alle Seiten auf einmal
      [61, plus(times(wide, 2.3), [0, -0.06, 0]), [0, -0.14, 0], null, 0.002, 0.62], [64, plus(times(wide, 2.7), [0, -0.08, 0]), [0, -0.14, 0], null, 0.0015, 0.60], [68, plus(times(wide, 2.8), [0, -0.08, 0]), [0, -0.14, 0], null, 0.0015, 0.60]] },
    { whole: true, keys: [ // er fährt ab, das Tor schließt sich
      [68, at(-0.80, 0.78, -1.02), at(0.8, 0, -0.74), null, 0.006, 0.66], [74, at(-1.05, 0.66, -1.0), at(1.6, 0, -0.64), null, 0.006, 0.56], [78, at(-1.3, 0.62, -0.96), at(2.2, 0, -0.57), null, 0.006, 0.48], [LONG, at(-1.4, 0.63, -0.93), at(1.6, 0, -0.50), null, 0.005, 0.50]] },
  ];

  const done = legs.map((leg) => leg.start + leg.run), things = !original ? [] : legs.map(({ b }, i) => ({
    at: b.p, show: [done[i] + 0.1, Math.min(done[i] + 3.2, done[i + 1] ?? LONG)], click: [done[i], LONG],
    card: { kind: b.kind === 'source' ? 'Quellenseite' : 'Seite', title: name(b), page: b.id,
      text: b === stop ? `Fasst das Original „${name(original)}“ zusammen und verweist darauf.` : `Stützt sich auf ${stop ? `die Quellenseite „${name(stop)}“` : `das Original „${name(original)}“`}. Der Verweis steht auf der Seite.` },
  }));
  if (original) things.push({ at: store, click: [DOCKED, LONG], card: { kind: 'Original', title: name(original), text: `Die Datei selbst bleibt, wie sie ist. ${ai()} liest sie und ändert nichts daran.` } });

  function state(t, more, chosen) {
    const matrix = shipAt(t), wide = open(t), out = { flares: [], trails: [], sparks: [], ships: [] };
    if (wide > 0.002) {
      const bow = matrix && within(matrix, [0, 0, 45]), stern = matrix && within(matrix, [0, 0, -41]), far = (q) => Math.hypot(...plus(q, GATE, -1)) - SIZE;
      const through = matrix && far(bow) > 0 && far(stern) < 0 ? 1 : 0, last = through ? 1 : t < LEAVE ? 1 - smooth(24, 26, t) : 0;
      out.gate = { p: GATE, axis: COME, size: SIZE * (0.04 + 0.96 * wide) * (1 + 0.03 * Math.sin(t * 9) * (1 - wide)), open: wide, cross: [...plus(GATE, COME, SIZE), matrix && far(bow) > -0.02 ? 0.8 * last : 0] };
      const flash = Math.exp(-((t - 11.0) ** 2) * 3.5) + Math.exp(-((t - CLOSE - 1.5) ** 2) * 14);
      out.flares.push({ p: GATE, size: 1.5, force: 0.9 * flash, color: [0.5, 0.95, 1.2], streak: 0.8 });
      out.lamp = [...GATE, 0.07 * wide];
      out.lampColor = [0.45, 0.85, 1.0];
    }
    if (matrix) {
      const drive = t < 24 ? 0.85 : t < LEAVE ? 0.85 - 0.8 * smooth(33, 39, t) : 0.05, parked = t > DOCKED && t < LEAVE;
      out.ships = [{ model: 'frachter', matrix, drive }];
      out.hero = { matrix, wide: 52 };
      out.frame = { middle: [matrix[12], matrix[13], matrix[14]], reach: 0.26 };
      for (const [edge, age] of [[1, t - DOCKED], [1, t - DOCKED - 0.5], [-1, t - LEAVE]]) if (age > 0 && age < 1.6) out.sparks.push({ p: at(0.176, 0.011 * edge, -0.785), n: OUT, age: age * 1.6, force: 0.10 });
      if (parked && !out.lamp) { out.lamp = [...at(0.2, 0.10, -0.70), 0.02]; out.lampColor = [1, 0.75, 0.45]; }
    }
    legs.forEach(({ b, path, start, run }, i) => {
      const age = (t - start) / run, gone = 1 - smooth(LONG - 4, LONG - 1, t);
      if (age <= 0) return;
      if (age < 1.15) out.trails.push({ points: path, head: Math.min(1, along([[0, 0], [0.12, 0.05], [0.85, 0.90], [1, 1]], age, (k) => k[1])), tail: 0.26, wide: 0.0034, force: 1.7 * (1 - smooth(1, 1.15, age)), color: b === stop ? WARM : COLD });
      if (age > 0.97) out.flares.push({ p: plus(b.p, b.n, 0.006), size: 0.09 + 0.10 * Math.exp(-(age - 0.97) * 6) + 0.08 * smooth(60.8, 61.2, t), force: gone * (0.35 + 0.9 * Math.exp(-(age - 0.97) * 7) + (chosen === i + 1 ? 0.5 : 0)), color: [1, 0.78, 0.45] });
    });
    const glow = smooth(READ - 0.8, READ + 0.6, t) * (1 - smooth(READ + 5, READ + 9, t));
    if (glow > 0.01) out.flares.push({ p: store, size: 0.10, force: 0.9 * glow * (0.85 + 0.15 * Math.sin(t * 7)), color: WARM });
    return out;
  }

  return createStory({ long: LONG, hold: HOLD, chapters: CHAPTERS, lines, shots, light: ANGLE + 0.9, things, state, pages: (t) => smooth(47.2, 49, t),
    place: (shot, v, t) => (shot.ship ? within(shipAt(Math.min(Math.max(t, WAY[0][0]), LEAVE)), v) : v) });
}
