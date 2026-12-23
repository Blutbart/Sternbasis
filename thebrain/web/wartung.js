// Das Ereignis „Der Wartungstrupp“ erklärt den Wochenlauf: Drohnen erledigen seine fünf Aufgaben (auftraege.py) an der Außenhaut, jede an
// ihrer Stelle. Gibt es Seiten dort, sind es die echten, und die Karten nennen, was gerade wartet.
import { cross, dot, pathAt, plus, smooth, times, unit } from './film.js';
import { createStory } from './schauspiel.js';
import { placed } from './schiffe.js';

const UP = [0, 1, 0], BIG = 2.4; // die Drohnen sind größer als gebaut (8 m), sonst sähe man sie an der Station nicht
export const LONG = 84, HOLD = 69.4;
const STARTS = [9.6, 21.2, 32.4, 43.4, 51.2], ALL = 62.6, HOME = 71.0;
const HOT = [0.65, 0.85, 1.3], COLD = [0.35, 0.75, 1.25], WARM = [1.25, 0.82, 0.38], GREEN = [0.30, 1.05, 0.55], RED = [1.3, 0.30, 0.22];

export const CHAPTERS = [{ at: 0, name: 'Dienstbeginn' }, { at: STARTS[0], name: 'Korrekturen' }, { at: STARTS[1], name: 'Neues' }, { at: STARTS[2], name: 'Alte Seiten' }, { at: STARTS[3], name: 'Verweise' }, { at: STARTS[4], name: 'Ordnung' },
  { at: ALL, name: 'Alle Aufgaben' }, { at: HOME, name: 'Feierabend' }];
const LINES = [
  [0.6, 4.2, 'Einmal in der Woche räumt hier jemand auf.'],
  [4.8, 9.0, 'Du bist es nicht. Bleib ruhig sitzen.'],
  [10.2, 14.4, 'Zuerst kommt dran, was du als falsch gemeldet hast.'],
  [15.0, 20.6, 'Steht derselbe Fehler auf einer zweiten Seite, verschwindet er dort auch.'],
  [21.8, 26.6, 'Dann holen sie das Neue. Jedes Original bekommt seine Quellenseite.'],
  [27.2, 31.8, 'Auch ein unleserliches. Dann steht genau das dabei.'],
  [33.0, 37.6, 'Danach die ältesten Seiten. Stimmt noch alles, gibt es ein frisches Datum.'],
  [38.2, 42.8, 'Stimmt es nicht mehr, wird es richtiggestellt.'],
  [44.0, 50.4, 'Verweise ins Leere werden geflickt. Aber nur, wenn klar ist, wohin sie gehören.'],
  [51.8, 56.6, 'Zwei Seiten behaupten Verschiedenes? Dann entscheiden die Quellen.'],
  [57.2, 62.0, 'Wissen die es auch nicht, landet die Frage bei dir auf der Startseite.'],
  [63.2, HOLD + 1.2, 'Fünf Aufgaben, jede Woche dieselben. Klick eine an.'],
  [71.6, 76.4, 'Was sie geändert haben, steht im Log. Rückgängig machen kannst du es auch.'],
  [77.2, 82.4, 'Und jetzt ist Ruhe. Bis nächste Woche.'],
];

/** Fünf gut sichtbare Stellen: vier oben auf dem Andockring, eine am Kern. points: die echten Seiten, sonst freie Plätze */
export function sitesOf(points, shape) {
  const seats = Array.from({ length: 3368 }, (_, i) => shape.seat(i)), used = new Set();
  return [0.62, 1.13, 1.67, 1.89, 1.40].map((angle, i) => {
    const core = i === 4, wish = core ? [Math.sin(angle) * 0.62, 0.05, Math.cos(angle) * 0.62] : [Math.sin(angle) * 1.12, 0.045, Math.cos(angle) * 1.12];
    const cost = ({ p, n }) => Math.hypot(...plus(p, wish, -1)) + 0.25 * Math.max(0, 0.75 - n[1]);
    const best = (list) => list.reduce((a, b) => (used.has(b) || (a && cost(a) <= cost(b)) ? a : b), null);
    let point = best(points);
    if (!point || cost(point) > 0.22) point = best(seats);
    used.add(point);
    const n = point.n, out = unit([point.p[0], 0, point.p[2]]), x = unit(cross(UP, out)), side = unit(plus(x, n, dot(x, n) * -1)), up = cross(n, side);
    return { point, p: point.p, n, side, up, at: (a, b, h) => plus(plus(plus(point.p, side, a), up, b), n, h) };
  });
}

const drone = (p, look, more = {}) => ({ model: 'drohne', matrix: placed(p, plus(look, p, -1), more.bank ?? 0, BIG), drive: more.drive ?? 0.35 });
const box = (p, ahead, size = 1.5) => ({ model: 'kiste', matrix: placed(p, ahead, 0, size), drive: 0 });
const sway = (t, seed, k = 0.0012) => [k * Math.sin(t * 1.7 + seed), k * Math.sin(t * 1.3 + 2 * seed), k * Math.cos(t * 1.5 + 3 * seed)];
const arc = (a, b, high, n) => Array.from({ length: 45 }, (_, i) => { const u = i / 44; return plus(plus(a, plus(b, a, -1), u), n, high * Math.sin(Math.PI * u)); });

// --- Die fünf Aufgaben. s: Stelle, u: Sekunden seit Beginn, out: wohin gezeichnet wird ------------------------------------------------
function weld(s, u, out, from, to, p) {
  if (u < from || u > to) return;
  const beat = 0.85, k = Math.floor((u - from) / beat);
  for (const back of [0, 1]) if (k - back >= 0) out.sparks.push({ p, n: s.n, age: u - from - (k - back) * beat + 0.02, force: 0.55, size: 0.075 });
  out.flares.push({ p: plus(p, s.n, 0.002), size: 0.028, force: 0.85 + 0.12 * Math.sin(u * 15) + 0.08 * Math.sin(u * 9.1), color: HOT });
}
const ACTS = [
  (s, u, out) => { // schweißen, dann dasselbe nebenan
    const second = s.at(0.085, 0.012, 0), first = s.at(-0.002, 0.004, 0);
    out.ships.push(drone(plus(pathAt([[0, s.at(-0.06, 0.05, 0.10)], [1.6, s.at(-0.012, 0.002, 0.0245)], [60, s.at(-0.012, 0.002, 0.0245)]], u), sway(u, 1, 0.0005)), s.at(0, 0.002, 0), { bank: 0.15 }));
    out.ships.push(drone(plus(pathAt([[0, s.at(0.10, 0.07, 0.12)], [4.8, s.at(0.05, 0.045, 0.055)], [6.4, s.at(0.096, 0.020, 0.0245)], [60, s.at(0.096, 0.020, 0.0245)]], u), sway(u, 2, 0.0005)), u < 5 ? s.p : second, { bank: -0.2 }));
    weld(s, u, out, 1.7, 4.9, first);
    if (u > 4.7) out.flares.push({ p: plus(s.p, s.n, 0.006), size: 0.026, force: 0.75, color: WARM });
    if (u > 4.6 && u < 6.6) out.trails.push({ points: arc(s.p, second, 0.012, s.n), head: Math.min(1, (u - 4.6) / 1.4), tail: 0.6, wide: 0.0012, force: 1.6 * (1 - smooth(6, 6.6, u)), color: WARM });
    weld(s, u, out, 6.5, 9.6, second);
    if (u > 9.4) out.flares.push({ p: plus(second, s.n, 0.006), size: 0.026, force: 0.75, color: WARM });
  },
  (s, u, out) => { // eine Kiste kommt an, daraus wird eine Seite
    const p = plus(pathAt([[0, s.at(0.30, -0.16, 0.16)], [3.2, s.at(0.07, -0.02, 0.060)], [4.6, s.at(-0.006, 0.004, 0.042)], [6.0, s.at(-0.006, 0.004, 0.040)], [7.4, s.at(0.040, 0.030, 0.062)], [60, s.at(0.040, 0.030, 0.062)]], u), sway(u, 3, 0.0006));
    const down = u > 5.2, ahead = down ? times(s.side, -1) : unit(plus(times(s.side, -1), s.n, -0.35)), hang = plus(plus(p, ahead, 0.0235), s.n, -0.004), rest = s.at(-0.032, 0.004, 0.0085), at = down ? plus(hang, plus(rest, hang, -1), smooth(5.2, 6, u)) : hang;
    out.ships.push(drone(p, down ? plus(p, plus(rest, p, -1)) : plus(p, ahead)), box(down && u > 6 ? rest : at, s.up));
    out.ships.push(drone(plus(s.at(-0.055, 0.035, 0.05), sway(u, 5)), s.p));
    if (u > 6.2) {
      const k = smooth(6.2, 7.6, u);
      out.flares.push({ p: s.at(-0.032, 0.004, 0.022), size: 0.032, force: 0.7 * k * (1 - 0.7 * smooth(8, 10, u)), color: WARM });
      out.trails.push({ points: arc(plus(rest, s.n, 0.012), s.at(0, 0, 0.004), 0.018, s.n), head: Math.min(1, (u - 6.4) / 1.6), tail: 0.7, wide: 0.0013, force: u > 6.4 ? 1.6 * (1 - smooth(8.2, 9, u)) : 0, color: WARM });
      if (u > 8) out.flares.push({ p: s.at(0, 0, 0.006), size: 0.032 + 0.03 * Math.exp(-(u - 8) * 4), force: 0.8, color: WARM });
    }
  },
  (s, u, out) => { // der Prüfstrahl wandert über drei Seiten
    const go = Math.min(1, Math.max(0, (u - 1.2) / 8)), x = -0.085 + 0.17 * smooth(0, 1, go), eye = plus(s.at(x * 0.86, 0.004, 0.052), sway(u, 4, 0.0007)), spots = [[-0.055, 0.008], [0.002, -0.010], [0.058, 0.006]];
    out.ships.push(drone(eye, s.at(x, 0, 0)));
    if (u > 0.8 && u < 9.8) out.fans.push({ p: plus(eye, unit(plus(s.at(x, 0, 0), eye, -1)), 0.0095), from: s.at(x, -0.034, 0.001), to: s.at(x, 0.034, 0.001), force: smooth(0.8, 1.2, u) * (1 - smooth(9.3, 9.8, u)), color: GREEN });
    spots.forEach(([a, b], i) => {
      const since = u - 1.2 - 8 * [0.30, 0.50, 0.71][i], wrong = i === 1;
      if (since > 0) out.flares.push({ p: s.at(a, b, 0.006), size: 0.022 + 0.02 * Math.exp(-since * 3), force: 0.8, color: wrong && since < 3 ? RED : GREEN });
    });
    out.ships.push(drone(plus(pathAt([[0, s.at(0.13, 0.08, 0.09)], [6.4, s.at(0.10, 0.06, 0.07)], [7.6, s.at(0.012, -0.010, 0.0245)], [60, s.at(0.012, -0.010, 0.0245)]], u), sway(u, 6, 0.0006)), s.at(0.002, -0.010, 0)));
    weld(s, u, out, 7.7, 9.4, s.at(0.002, -0.010, 0));
  },
  (s, u, out) => { // ein gerissener Verweis wird wieder verbunden
    const left = s.at(-0.085, 0, 0.003), right = s.at(0.085, 0.006, 0.003), all = arc(left, right, 0.020, s.n), join = smooth(2.4, 4.8, u), gap = 0.19 * (1 - join), whole = u > 4.9;
    const part = (from, to) => Array.from({ length: 45 }, (_, i) => { const v = (from + (to - from) * (i / 44)) * 44, k = Math.min(43, Math.floor(v)), f = v - k; return plus(plus(all[k], plus(all[k + 1], all[k], -1), f), s.n, whole ? 0 : -0.010 * gap * 4 * Math.abs(Math.sin(v * 0.4))); });
    const pale = whole ? 1.0 : 0.55 + 0.35 * Math.sin(u * 23) * Math.sin(u * 7), a = 0.5 - gap, b = 0.5 + gap;
    for (const [from, to] of whole ? [[0, 1]] : [[0, a], [1, b]]) out.trails.push({ points: part(from, to), head: 1, tail: 1.6, wide: 0.0011, force: 1.5 * pale, color: whole ? WARM : RED });
    for (const [v, seed, dir] of [[a, 7, -1], [b, 8, 1]]) { // zwei Drohnen halten die Enden
      const end = part(v, v + 0.001)[0], away = whole ? 0.03 * smooth(6, 8, u) : 0;
      out.ships.push(drone(plus(plus(plus(end, s.side, dir * (0.021 + away)), s.n, 0.008 + away), sway(u, seed, 0.0005)), end));
      if (!whole && u % 1.1 < 0.9) out.sparks.push({ p: end, n: times(s.side, -dir), age: (u % 1.1) + 0.02, force: 0.35, size: 0.04 });
    }
    if (whole) {
      out.flares.push({ p: all[22], size: 0.055, force: 1.1 * Math.exp(-(u - 4.9) * 2.2), color: WARM });
      if (u < 5.6) out.sparks.push({ p: all[22], n: s.n, age: u - 4.9 + 0.02, force: 0.7, size: 0.09 });
      const run = ((u - 5) % 2.2) / 1.6;
      out.trails.push({ points: all, head: Math.min(1, run), tail: 0.22, wide: 0.0018, force: 2.2 * (1 - smooth(1, 1.2, run)), color: [1.4, 1.1, 0.7] });
    }
    for (const p of [left, right]) out.flares.push({ p: plus(p, s.n, 0.004), size: 0.026, force: whole ? 0.8 : 0.35, color: WARM });
  },
  (s, u, out) => { // zwei Meinungen, eine Quelle, und was offen bleibt, steigt zur Startseite auf
    const a = s.at(-0.034, 0, 0.009), b = s.at(0.034, 0, 0.009), settled = smooth(3.6, 4.6, u), ask = u > 6.2;
    out.ships.push(drone(plus(s.at(-0.052, 0.012, 0.030), sway(u, 9)), u < 3.6 ? s.at(0.03, 0.01, 0.028) : a, { bank: 0.12 * Math.sin(u * 5) * (1 - settled) }), drone(plus(s.at(0.052, 0.012, 0.030), sway(u, 10)), u < 3.6 ? s.at(-0.03, 0.01, 0.028) : b, { bank: 0.12 * Math.sin(u * 5 + 1) * (1 - settled) }));
    const judge = plus(pathAt([[0, s.at(0.0, 0.16, 0.12)], [2.6, s.at(0, 0.040, 0.052)], [60, s.at(0, 0.040, 0.052)]], u), sway(u, 11));
    out.ships.push(drone(judge, s.at(0, 0, 0.01)));
    if (u > 2.6 && u < 5.4) for (const p of [a, b]) out.fans.push({ p: plus(judge, unit(plus(p, judge, -1)), 0.0095), from: plus(plus(p, s.n, -0.005), s.side, -0.013), to: plus(plus(p, s.n, -0.005), s.side, 0.013), force: 0.9 * smooth(2.6, 3, u) * (1 - smooth(5, 5.4, u)), color: GREEN });
    out.flares.push({ p: a, size: 0.026, force: 0.8, color: settled > 0.5 ? WARM : RED }, { p: b, size: 0.026, force: 0.8, color: settled > 0.5 ? WARM : [0.3, 0.6, 1.3] });
    if (ask) {
      const top = [0, 0.36, 0], points = Array.from({ length: 45 }, (_, i) => { const v = i / 44; return [s.p[0] * (1 - v) + s.n[0] * 0.05 * Math.sin(Math.PI * v), s.p[1] + (top[1] - s.p[1]) * smooth(0, 1, v) + 0.03, s.p[2] * (1 - v)]; });
      out.trails.push({ points, head: Math.min(1, (u - 6.2) / 2.8), tail: 0.35, wide: 0.0022, force: 2 * (1 - smooth(9, 9.8, u)), color: COLD });
      if (u > 8.8) out.flares.push({ p: [0, 0.42, 0], size: 0.22, force: 0.9 * Math.exp(-(u - 8.8) * 0.8), color: COLD });
    }
  },
];

/** care: Antwort von /care oder null. Daraus kommt, was gerade wartet. */
export function waiting(care) {
  const count = (...kinds) => kinds.reduce((sum, kind) => sum + (care?.findings[kind]?.count ?? 0), 0), say = (n, one, many) => (n ? `Gerade ${n === 1 ? `wartet hier ${one}` : `warten hier ${n} ${many}`}.` : care ? 'Gerade wartet hier nichts.' : '');
  return [say(care?.corrections ?? 0, 'eine Korrektur', 'Korrekturen'), '', say(count('stale'), 'eine alte Seite', 'alte Seiten'),
    say(count('broken', 'missing_pages', 'unlisted', 'sources', 'ambiguous', 'empty', 'thin'), 'eine Auffälligkeit', 'Auffälligkeiten'), say(count('conflicts', 'duplicates') + (care?.questions.length ?? 0), 'ein offener Punkt', 'offene Punkte')];
}
const TASKS = [
  ['Deine Korrekturen', 'Was du auf einer Seite als falsch gemeldet hast, wird umgesetzt, auch auf anderen Seiten mit derselben Aussage.'],
  ['Neue Originale', 'Dateien ohne Seite werden gelesen. Jede bekommt eine Quellenseite, das Wissen kommt auf die passenden Seiten.'],
  ['Alte Seiten', 'Die Seiten, die am längsten nicht aktualisiert wurden, werden mit ihren Quellen verglichen.'],
  ['Auffälligkeiten', 'Verweise ins Leere, fast leere Seiten, fehlende Quellen: Was eindeutig ist, wird gerichtet.'],
  ['Ordnung', 'Widersprüche werden aus den Quellen geklärt, Erledigtes kommt ins Archiv, die Startseite bleibt kurz.'],
];

/** scene: Inhalt der Station oder null, shape: ihre Form, care: siehe waiting */
export function loadCrew(scene, shape, care) {
  const sites = sitesOf((scene?.points ?? []).filter((p) => p.kind === 'page'), shape), [one, two, three, four, five] = sites, notes = waiting(care);
  const lines = LINES.map((l) => [...l]);
  if (care && !care.plan.an) lines.at(-1)[2] = 'Bei dir ist der Wochenlauf noch aus. Einschalten kannst du ihn unter Pflege.';
  const mid = 1.40, round = (a, r, y) => [Math.sin(a) * r, y, Math.cos(a) * r];

  // Anflug: sie kommen unter dem Ring hervor und fliegen in lockerer Reihe an der Kamera vorbei
  const swarm = Array.from({ length: 13 }, (_, i) => ({ late: i * 0.27 + 0.2 * Math.sin(i * 5), off: [0.045 * Math.sin(i * 2.4), 0.030 * Math.cos(i * 3.1), 0], seed: i }));
  const inbound = (u, off) => { const a = 0.20 + 0.155 * u, r = 1.36 - 0.10 * smooth(1, 6, u) + off[0], y = -0.20 + 0.36 * smooth(0, 5.5, u) + off[1]; return round(a, r, y); };
  const outbound = (u, off) => { const a = 1.15 + 0.13 * u, r = 1.24 + 0.03 * u + off[0] * 1.6, y = 0.20 + 0.028 * u + off[1] * 1.6; return round(a, r, y); };

  const close = (s, start, keys, whole = 0.3) => ({ whole, keys: keys.map(([t, eye, target, blur, field]) => [start + t, s.at(...eye), s.at(...target), null, blur, field]) });
  const shots = [
    { keys: [[0, round(1.02, 1.30, 0.155), round(0.50, 1.26, 0.02), null, 0.010, 0.62], [5, round(1.05, 1.31, 0.165), round(0.78, 1.27, 0.09), 0.36, 0.012, 0.60], [9.6, round(1.08, 1.34, 0.18), round(1.50, 1.18, 0.12), 0.34, 0.010, 0.62]] },
    close(one, STARTS[0], [[0, [-0.075, -0.075, 0.070], [0.01, 0.01, 0.010], 0.010, 0.60], [4.6, [-0.050, -0.060, 0.042], [0.002, 0.004, 0.010], 0.013, 0.56], [7, [0.040, -0.075, 0.050], [0.070, 0.010, 0.010], 0.013, 0.58], [11.6, [0.060, -0.080, 0.060], [0.050, 0.010, 0.008], 0.010, 0.60]]),
    close(two, STARTS[1], [[0, [-0.10, -0.075, 0.060], [0.09, -0.02, 0.055], 0.010, 0.64], [5, [-0.065, -0.080, 0.050], [0.012, 0, 0.018], 0.012, 0.58], [11.2, [-0.070, -0.095, 0.060], [-0.015, 0, 0.012], 0.011, 0.58]], 0.6),
    close(three, STARTS[2], [[0, [-0.150, -0.120, 0.085], [-0.070, 0, 0.026], 0.010, 0.58], [2.5, [-0.120, -0.125, 0.080], [-0.060, 0, 0.026], 0.010, 0.58], [5.5, [-0.045, -0.130, 0.076], [0.004, 0, 0.026], 0.010, 0.58], [8, [0.020, -0.120, 0.070], [0.034, 0, 0.022], 0.010, 0.60], [11, [0.045, -0.095, 0.062], [0.014, -0.004, 0.014], 0.012, 0.60]]),
    close(four, STARTS[3], [[0, [0.02, -0.125, 0.050], [0, 0, 0.018], 0.008, 0.62], [4.6, [-0.010, -0.085, 0.040], [0, 0, 0.022], 0.012, 0.60], [7.8, [-0.045, -0.125, 0.062], [0, 0, 0.014], 0.009, 0.64]], 0.8),
    close(five, STARTS[4], [[0, [0.030, -0.165, 0.080], [0, 0.004, 0.028], 0.009, 0.60], [5.4, [-0.028, -0.140, 0.068], [0, 0.006, 0.024], 0.010, 0.60]], 0.8),
    { keys: [[STARTS[4] + 5.4, plus(five.at(0.06, -0.10, 0), [0, 0.13, 0]), five.at(0, 0, 0.02), null, 0.007, 0.62], [STARTS[4] + 8.6, plus(times(five.p, 1.65), [0, 0.42, 0]), [0, 0.24, 0], null, 0.005, 0.66], [ALL, plus(times(five.p, 1.75), [0, 0.46, 0]), [0, 0.28, 0], null, 0.005, 0.66]] },
    { whole: true, keys: [[ALL, round(mid + 0.04, 2.14, 0.88), round(1.27, 0.80, 0), null, 0.0020, 0.64], [HOME, round(mid - 0.20, 2.22, 0.96), round(1.27, 0.78, 0), null, 0.0018, 0.64]] },
    { keys: [[HOME, round(1.30, 1.60, 0.42), round(1.42, 1.28, 0.24), null, 0.0025, 0.64], [77, round(1.32, 2.10, 0.62), round(1.75, 1.35, 0.35), null, 0.003, 0.64], [LONG, round(1.35, 2.9, 0.95), round(1.6, 0.6, 0.12), null, 0.003, 0.64]] },
  ];

  const things = sites.map((s, i) => ({ at: s.at(0, 0, 0.02), show: [STARTS[i] + 1.2, STARTS[i] + 4.6], click: [ALL, HOME],
    card: { kind: `Aufgabe ${i + 1}`, title: TASKS[i][0], text: [TASKS[i][1], notes[i]].filter(Boolean).join(' ') } }));

  function state(t, more, chosen) {
    const out = { ships: [], sparks: [], flares: [], trails: [], fans: [] }, act = STARTS.findLastIndex((s) => t >= s);
    if (t < STARTS[0]) {
      for (const { late, off, seed } of swarm) {
        const u = t - late + 0.6, p = plus(inbound(u, off), sway(t, seed, 0.004)), next = plus(inbound(u + 0.2, off), sway(t + 0.2, seed, 0.004));
        out.ships.push(drone(p, plus(p, plus(next, p, -1), 10), { bank: 0.35 * Math.sin(t + seed), drive: 0.8 }));
      }
      out.frame = { middle: inbound(t - 1.2, [0, 0, 0]), reach: 0.35 };
    } else if (t < ALL) {
      ACTS[act](sites[act], t - STARTS[act] + more, out);
      out.frame = { middle: sites[act].p, reach: 0.16 };
    } else if (t < HOME) {
      sites.forEach((s, i) => ACTS[i](s, 1 + ((t + more - ALL + 1.7 * i) % 8.4), out));
      sites.forEach((s, i) => out.flares.push({ p: s.at(0, 0, 0.02), size: 0.06, force: chosen === i + 1 ? 0.55 : 0.16, color: WARM }));
    } else {
      for (const { late, off, seed } of swarm) {
        const u = t - HOME - late + 2.4, p = plus(outbound(u, off), sway(t, seed, 0.004)), next = plus(outbound(u + 0.2, off), sway(t + 0.2, seed, 0.004));
        out.ships.push(drone(p, plus(p, plus(next, p, -1), 10), { bank: 0.35 * Math.sin(t + seed), drive: 0.8 }));
      }
      out.frame = { middle: outbound(t - HOME, [0, 0, 0]), reach: 0.4 };
    }
    return out;
  }
  return createStory({ long: LONG, hold: HOLD, chapters: CHAPTERS, lines, shots, light: mid - 0.75, things, state });
}
