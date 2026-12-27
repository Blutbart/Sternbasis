// Das Ereignis „Die Fachleute“ erklärt Skills: Jeder ist eine Anleitung für eine Sache. Die KI liest zuerst nur, was vorne draufsteht, und die
// ganze Anleitung erst, wenn sie zur Aufgabe passt. Gezeigt werden die eigenen Skills, ohne welche ein paar Beispiele.
import { cross, filmAt, pathAt, plus, smooth, times, unit, within } from './film.js';
import { createStory } from './schauspiel.js';
import { berth, placed } from './schiffe.js';
import { ai } from './zustand.js';

const UP = [0, 1, 0], NOSE = 11, GATES = [2, 1, 3, 0, 5, 6, 8, 10]; // Bug des Fachschiffs in m, freie Andockstellen am Ring
export const LONG = 83, HOLD = 66.4, MOST = GATES.length;
const DOCKED = 23.4, UNROLL = 25.0, TASK = 35.2, PASS = 38.2, FOUND = 45.0, FAN = 51.0, QUIET = 69;
const COLD = [0.35, 0.75, 1.25], WARM = [1.25, 0.82, 0.38];
const TINTS = [[0.40, 0.27, 0.10], [0.03, 0.22, 0.23], [0.34, 0.095, 0.035], [0.035, 0.16, 0.34], [0.06, 0.20, 0.10], [0.30, 0.05, 0.10], [0.16, 0.09, 0.30], [0.50, 0.36, 0.05]]; // Lack je Schiff

function laneOf(number, i, hero) {
  const dock = berth(number, NOSE), p = [dock[12], dock[13], dock[14]], out = unit([p[0], 0, p[2]]), side = cross(UP, out), local = (r, aside, y) => plus(plus(times(out, r), side, aside), UP, y);
  if (!hero) return { dock, p, out, side, local, seed: i * 3.7, way: [[-2, local(3.9, 1.7, 0.62)], [5, local(2.75, 0.80, 0.36)], [10.2, local(2.10, 0.34, 0.20)], [15.5, local(1.60, 0.05, 0.05)], [19, local(1.40, 0, 0.008)], [DOCKED, p]] };
  if (i < 3) { // die ersten drei kommen zusammen und trennen sich vor der Station
    const s = i === 1 ? -1 : 1, off = (t) => plus(plus(pathAt(hero.way, t - 0.5), hero.side, 0.12 * s), UP, i === 1 ? 0.045 : -0.035);
    return { dock, p, out, side, local, seed: i * 3.7, way: [[-2, off(-2)], [5, off(5)], [10.2, off(10.2)], [16, local(1.75, -0.12 * s, 0.10)], [20.5, local(1.42, 0, 0.01)], [DOCKED + 1.8, p]] };
  }
  const at = FAN + 0.7 * (i - 3); // die übrigen legen an, wenn die Kamera weit draußen ist
  return { dock, p, out, side, local, seed: i * 3.7, way: [[at - 2.5, local(3.4, 1.0, 0.75)], [at + 1, local(2.1, 0.2, 0.22)], [at + 3, local(1.45, 0, 0.01)], [at + 4.4, p]] };
}
/** Lage zur Sekunde t: der Bug in Fahrtrichtung, zum Schluss zum Tor */
function flight({ way, dock, out, seed }, t) {
  const end = way.at(-1)[0];
  if (t < way[0][0]) return null;
  if (t >= end) return dock;
  const p = pathAt(way, t), go = unit(plus(pathAt(way, t + 0.25), p, -1)), turn = smooth(end - 6, end - 2.2, t), ahead = unit(plus(times(go, 1 - turn), out, -turn));
  return placed(plus(p, UP, 0.0015 * Math.sin(t * 1.3 + seed) * (1 - turn)), ahead, (1 - turn) * (0.10 + 0.08 * Math.sin(t * 0.8 + seed)));
}

export const CHAPTERS = [{ at: 0, name: 'Besuch' }, { at: 16, name: 'Andocken' }, { at: 24.6, name: 'Die Anleitung' }, { at: 34.6, name: 'Eine Aufgabe' }, { at: 50.6, name: 'Deine Fachleute' }, { at: 68.2, name: 'Feierabend' }];
const EXAMPLES = [['Protokoll', 'Macht aus Stichworten ein ordentliches Protokoll.'], ['Rechnung', 'Liest Betrag, Datum und Absender aus einer Rechnung.'], ['Reiseplan', 'Stellt Zeiten, Wege und Buchungen zusammen.'], ['Mein Stil', 'Schreibt so, wie du schreibst.']]
  .map(([name, desc]) => ({ name, desc, example: true }));
const NUMBERS = ['', 'einen', 'zwei', 'drei', 'vier', 'fünf', 'sechs', 'sieben', 'acht', 'neun', 'zehn', 'elf', 'zwölf'];
const short = (text, most = 210) => (text.length <= most ? text : `${text.slice(0, text.lastIndexOf(' ', most)).replace(/[\s.,;:]+$/, '')} …`);

/** skills: eigene aus /api/skills ({ name, origin, desc }). null: lässt sich gerade nicht feststellen */
export function loadExperts(skills, shape) {
  const own = [...new Map((skills ?? []).map((s) => [s.name.toLowerCase(), s])).values()].sort((a, b) => Boolean(b.desc) - Boolean(a.desc)), list = (own.length ? own : EXAMPLES).slice(0, MOST);
  const hero = laneOf(GATES[0], 0), lanes = list.map((_, i) => (i ? laneOf(GATES[i], i, hero) : hero)), match = lanes.length > 2 ? 2 : 0, fit = lanes[match], number = NUMBERS[own.length] ?? own.length;
  const said = !skills ? 'So sieht das mit vier Skills aus. Mehr passen auch.' : !own.length ? 'Noch hast du keinen Skill. Mit vieren sähe das so aus.' : own.length === 1 ? 'Einen Skill hast du. Am Ring ist noch reichlich Platz.'
    : own.length > MOST ? `Du hast ${number} Skills. Acht davon liegen gerade hier.` : `Du hast ${number} Skills. Alle liegen hier am Ring.`;
  const lines = [
    [0.6, 4.6, `${ai()} kann eine Menge. Nur nicht so, wie du es gern hättest.`],
    [5.2, 9.6, `Dafür gibt es Fachleute. Da ${lanes.length > 1 ? `kommen gerade ${NUMBERS[Math.min(3, lanes.length)]}` : 'kommt gerade jemand'}.`],
    [10.8, 15.4, 'Jedes Schiff kann genau eine Sache. Die dafür richtig.'],
    [16.8, 23.0, 'Man nennt sie Skills. Ich weiß natürlich, warum. Die Geschichte ist aber langweilig.'],
    [25.4, 30.0, 'Das haben sie dabei: eine Anleitung, in ganz normaler Sprache.'],
    [30.6, 34.2, 'Manchmal liegt noch Werkzeug daneben.'],
    [35.4, 40.0, `Kommt eine Aufgabe, liest ${ai()} erst nur, was vorne draufsteht.`],
    [40.6, 43.8, match ? 'Passt nicht. Passt auch nicht.' : 'Mal sehen, ob das passt.'],
    [45.0, 50.2, `Das passt. Erst jetzt liest ${ai()} die ganze Anleitung.`],
    [51.4, 56.6, said, NUMBERS[own.length] === undefined ? 'Du hast eine ganze Menge Skills. Acht davon liegen gerade hier.' : undefined],
    [57.4, HOLD + 1.2, 'Klick ein Schiff an, dann siehst du, was es kann.'],
    [69.0, 74.2, `Für die Pflege deiner Seiten braucht ${ai()} keins davon.`],
    [75.0, 81.4, `Fehlt dir etwas? Schreib den Skill mit ${ai()} zusammen. Dann legt hier bald noch jemand an.`],
  ];

  // Weg der Aufgabe: vom Kern hinaus, außen am Ring an den Schiffen vorbei bis zu dem, das passt
  const angle = (lane) => Math.atan2(lane.out[0], lane.out[2]), last = angle(fit), first = last - (match ? 1.75 : 0.9), round = (a, r, y) => [Math.sin(a) * r, y, Math.cos(a) * r];
  const core = shape.core(0).p, inward = Array.from({ length: 45 }, (_, i) => { const u = i / 44, r = Math.hypot(core[0], core[2]); return round(first - 0.5 * (1 - u), r + (1.40 - r) * u, core[1] * (1 - u) + 0.07 + 0.16 * Math.sin(Math.PI * u)); });
  const along = Array.from({ length: 45 }, (_, i) => { const u = i / 44; return round(first + (last - first) * u, 1.40 - 0.10 * smooth(0.85, 1, u), 0.07 + 0.02 * Math.sin(u * 19)); });
  const passes = (lane) => PASS + (FOUND - 0.6 - PASS) * Math.min(1, Math.max(0, (angle(lane) - first) / (last - first)));

  const { local } = hero, shots = [
    { ship: true, keys: [ // sie kommen auf die Kamera zu (in m, gemessen am Schiff)
      [0, [-30, 8, 64], [2, 0, -8], null, 0.0022, 0.62], [5, [-22, 7, 42], [1, 0, -2], null, 0.0026, 0.62], [10.2, [-17, 3, 20], [0, 0, 1], null, 0.0030, 0.62]] },
    { ship: true, keys: [ // und mit ihnen auf die Station zu
      [10.2, [15, 9, -44], [0, 1, 30], 0.20, 0.0016, 0.80], [16, [9, 6, -30], [0, 0, 30], 0.14, 0.0022, 0.80]] },
    { whole: 0.3, keys: [ // am Tor
      [16, local(1.40, 0.46, 0.17), local(1.40, 0, 0.02), null, 0.007, 0.62], [20, local(1.38, 0.31, 0.10), local(1.33, 0, 0.005), null, 0.010, 0.60], [24.6, local(1.38, 0.22, 0.06), local(1.27, 0, 0), null, 0.013, 0.56]] },
    { whole: 0.4, keys: [ // die Anleitung
      [24.6, local(1.62, 0.16, 0.10), local(1.29, 0, 0.055), null, 0.008, 0.56], [30, local(1.55, 0.07, 0.10), local(1.29, 0, 0.085), null, 0.010, 0.52], [34.6, local(1.53, -0.02, 0.11), local(1.29, 0, 0.09), null, 0.010, 0.52]] },
    { whole: 0.5, keys: [ // die Aufgabe sucht
      [34.6, round(first - 0.10, 2.05, 0.50), round(first - 0.10, 0.75, 0.06), null, 0.003, 0.68], [38.2, round(first - 0.05, 2.00, 0.30), round(first + 0.10, 1.28, 0.05), null, 0.005, 0.60], [41.3, round((first + last) / 2 - 0.12, 1.86, 0.22), round((first + last) / 2 + 0.08, 1.29, 0.04), null, 0.007, 0.58], [44.6, round(last - 0.16, 1.84, 0.20), round(last - 0.02, 1.29, 0.04), null, 0.007, 0.56]] },
    { whole: 0.4, keys: [ // und findet
      [44.6, fit.local(1.60, -0.17, 0.09), fit.local(1.29, 0, 0.07), null, 0.009, 0.56], [50.6, fit.local(1.54, 0.02, 0.12), fit.local(1.29, 0, 0.09), null, 0.010, 0.52]] },
    { whole: true, keys: [ // alle
      [50.6, round(1.42, 2.75, 0.85), [0, -0.08, 0], null, 0.0018, 0.66], [58, round(1.12, 2.80, 1.28), [0, -0.17, 0], null, 0.0014, 0.66], [68.2, round(0.92, 2.80, 1.34), [0, -0.18, 0], null, 0.0014, 0.66]] },
    { keys: [
      [68.2, hero.local(1.72, -0.62, 0.20), hero.local(1.22, 0.05, 0.05), null, 0.005, 0.62], [LONG, hero.local(1.95, -0.95, 0.34), hero.local(1.1, 0.0, 0.10), null, 0.004, 0.62]] },
  ];

  const top = (lane, t) => plus((flight(lane, Math.max(t, lane.way[0][0])) ?? lane.dock).slice(12, 15), UP, 0);
  const things = list.map(({ name, origin, desc, example }, i) => ({
    at: (t) => plus(top(lanes[i], t), UP, 0.012), show: i === match && i ? [45.4, 48.6] : i ? undefined : [25.6, 29.4], click: [i < 3 ? FAN : lanes[i].way.at(-1)[0] - 1.4, LONG],
    card: { kind: example ? 'Beispiel' : 'Skill', title: name, text: `${desc ? short(desc) : 'Eine Beschreibung steht nicht dabei.'}${example ? '' : ` Liegt in: ${origin}`}` },
  }));

  function state(t, more, chosen) {
    const out = { ships: [], sheets: [], flares: [], trails: [], sparks: [] }, eye = filmAt(shots, t, { place }).eye;
    lanes.forEach((lane, i) => {
      const matrix = flight(lane, t), end = lane.way.at(-1)[0];
      if (!matrix) return;
      out.ships.push({ model: 'fachschiff', matrix, drive: 0.85 - 0.79 * smooth(end - 7, end, t), paint: TINTS[i % TINTS.length] });
      for (const [edge, age] of [[1, t - end], [-1, t - end - 0.35]]) if (i < 3 && age > 0 && age < 1.2) out.sparks.push({ p: plus(times(lane.out, 1.236), UP, 0.010 * edge), n: lane.out, age: age * 1.4, force: 0.10, size: 0.6 });
      const read = i ? 0 : smooth(UNROLL, UNROLL + 1.6, t) - smooth(34.2, 35.2, t), use = i === match ? smooth(FOUND, FOUND + 1.4, t) - smooth(FAN + 0.4, FAN + 1.6, t) : 0, picked = chosen === i + 1 && t > FAN ? 1 : 0;
      const open = Math.max(read, use, picked), shown = smooth(end + 0.6, end + 1.4, t) * (1 - smooth(QUIET + i * 0.5, QUIET + 0.8 + i * 0.5, t)), typed = read > 0.01 ? smooth(UNROLL + 1, 33.5, t) : use > 0.01 ? smooth(FOUND + 0.8, FOUND + 4.6, t) : 1;
      const glance = t > PASS && t < FAN ? Math.exp(-((t - passes(lane)) ** 2) * 5) : 0, far = Math.hypot(...plus(eye, lane.p, -1)), size = 0.115 * Math.max(1, Math.min(1.7, far / 1.6)); // von weit weg größer, sonst sähe man sie nicht
      if (shown > 0.01) {
        const right = unit(cross(UP, plus(eye, lane.p, -1)));
        out.sheets.push({ p: plus(plus(lane.p, UP, 0.026), lane.out, 0.012), wide: times(right, size * 0.36), tall: [0, size, 0], open, typed: Math.min(typed, open), seed: i + 1, force: shown * (0.62 + 0.7 * glance + 0.35 * open), color: use > 0.1 || picked ? WARM : COLD });
      }
    });
    const pulse = (points, from, long, wide) => {
      const u = (t - from) / long;
      if (u > 0 && u < 1.15) out.trails.push({ points, head: Math.min(1, u), tail: 0.22, wide, force: 2.2 * (1 - smooth(1, 1.15, u)), color: WARM });
    };
    pulse(inward, TASK, PASS - TASK, 0.0045);
    pulse(along, PASS, FOUND - 0.6 - PASS, 0.0032);
    out.flares.push({ p: core, size: 0.10, force: 0.8 * Math.exp(-((t - TASK) ** 2) * 6), color: WARM, near: 0.06 }, { p: plus(fit.p, UP, 0.03), size: 0.07, force: 0.9 * Math.exp(-((t - FOUND + 0.3) ** 2) * 5), color: WARM });
    out.flares = out.flares.filter((flare) => flare.force > 0.01);
    const first_ = flight(hero, t), middle = t < 34.6 ? [...first_].slice(12, 15) : t > 44 && t < FAN ? fit.p : null;
    if (t < 24) out.hero = { matrix: first_, wide: 14 };
    if (middle) out.frame = { middle, reach: 0.14 };
    out.time = t + more;
    return out;
  }
  const place = (shot, v, t) => (shot.ship ? within(flight(hero, Math.min(t, 16)), v) : v);
  return createStory({ long: LONG, hold: HOLD, chapters: CHAPTERS, lines, shots, light: angle(hero) + 0.75, things, state, place });
}
