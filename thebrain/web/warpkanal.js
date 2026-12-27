// Das Ereignis „Der Warp-Kanal“ erklärt MCP-Server: Jeder ist eine Leitung zu einem anderen Dienst, durch die die KI fragt und Antworten
// bekommt. Gezeigt werden die eigenen Verbindungen, ohne welche ein paar Beispiele.
import { cross, pathAt, plus, smooth, times, unit, within } from './film.js';
import { createStory } from './schauspiel.js';
import { berth, placed } from './schiffe.js';
import { ai, named } from './zustand.js';

const UP = [0, 1, 0], NOSE = 15.8, SIZE = 0.15, REACH = 12; // Bug des Eilboten in m (die Spitze steckt im Tor), Halbmesser und Länge eines Kanals
export const LONG = 82, HOLD = 66, MOST = 6;
const ARRIVE = 21.2, DOCKED = 34, ASK = 37.2, ANSWER = 43.4, FAN = 50.2, STEP = 1.1, CLOSE = 68.6;

// Freie Andockstellen am Ring, Neigung und Farbe ihres Kanals
const GATES = [[2, 0.05, [0.22, 0.52, 1.30]], [8, 0.16, [0.62, 0.36, 1.30]], [5, -0.10, [0.22, 0.95, 0.80]], [10, 0.02, [1.25, 0.62, 0.22]], [0, 0.18, [1.20, 0.34, 0.52]], [6, 0.14, [0.30, 0.80, 1.20]]];

function laneOf([number, tilt, color], i) {
  const dock = berth(number, NOSE), p = [dock[12], dock[13], dock[14]], out = unit([p[0], 0, p[2]]), axis = unit(plus(out, UP, tilt)), mouth = plus(plus(out, out, 1.25), UP, 0.10 + 1.1 * tilt);
  const on = (z) => plus(mouth, axis, z), start = i ? FAN + STEP * i + 1.5 : ARRIVE; // on: so weit draußen im Kanal; start: wann der Bote an der Mündung ist
  const far = Math.hypot(...plus(mouth, p, -1)), glide = (u) => plus(plus(p, plus(mouth, p, -1), u), UP, -0.05 * Math.sin(Math.PI * u) * u); // vom Tor (0) zur Mündung (1)
  const way = [[start - 0.5, on(4.5)], [start, on(0)], [start + 0.9, glide(1 - 0.30 / far)], [start + 2.8, glide(1 - 0.52 / far)], ...(i ? [[start + 5, glide(0.12)], [start + 6.6, p]] : [[28.2, glide(0.22)], [31.5, glide(0.05)], [DOCKED, p]])];
  return { number, color, p, out, axis, mouth, on, start, way, dock, side: cross(UP, out), seed: i * 2.3 };
}

/** Lage des Boten zur Sekunde t, ohne die Streckung beim Austritt. Zwischen 9,6 und 20,3 fliegt der erste im Kanal. */
function flight(lane, t) {
  if (t < lane.start - 0.5) return null;
  const turn = smooth(lane.start + 0.6, lane.start + 4, t), ahead = unit(plus(times(lane.axis, -(1 - turn)), lane.out, -turn));
  return placed(pathAt(lane.way, t), ahead, 0.5 * (1 - turn) * Math.sin(t * 0.7));
}
const inner = (lane, t) => placed(plus(lane.on(9.6 - (t - 9.6) * 0.62 - 1.1 * smooth(18.6, 20.4, t)), lane.side, 0.012 * Math.sin(t * 1.1)), times(lane.axis, -1), 0.35 * Math.sin(t * 0.55));
export const inside = (t) => t >= 9.6 && t < 20.4;

function shipAt(lane, t, first) {
  if (first && inside(t)) return inner(lane, t);
  const matrix = flight(lane, t);
  if (!matrix) return null;
  const long = 1 + 11 * (1 - smooth(-0.15, 0.55, t - lane.start)); // er kommt gestreckt heraus und zieht sich zusammen
  for (const k of [8, 9, 10]) {
    matrix[k + 4] -= matrix[k] * NOSE * (long - 1); // der Bug bleibt, wo er ist
    matrix[k] *= long;
  }
  return matrix;
}

export const CHAPTERS = [{ at: 0, name: 'Funkstille' }, { at: 9.6, name: 'Im Kanal' }, { at: 20.4, name: 'Ankunft' }, { at: 35.6, name: 'Frage und Antwort' }, { at: 49.6, name: 'Deine Verbindungen' }, { at: 67.4, name: 'Feierabend' }];
const LINES = [
  [0.6, 4.2, 'Hier an Bord kennt Claude jede Seite.'],
  [4.7, 9.0, 'Was da draußen liegt, kennt Claude nicht. Kalender, Mails, andere Programme.'],
  [10.2, 14.0, 'Festhalten. So sieht ein MCP-Server von innen aus.'],
  [14.5, 19.8, 'Der Name klingt nach Formular. Es ist eine Leitung zu einem anderen Dienst.'],
  [22.2, 26.4, 'Am anderen Ende wohnt der Dienst. Hier kommt sein Bote an.'],
  [28.0, 33.4, 'Jeder Dienst hat sein eigenes Tor. Vordrängeln gibt es nicht.'],
  [36.2, 41.2, 'Du fragst Claude, wann der nächste Termin ist. Claude fragt dort nach.'],
  [43.2, 48.8, 'Die Antwort kommt zurück. Auf eine Seite schreibt Claude sie, wenn du das willst.'],
  [50.2, 56.4, ''],
  [57.4, HOLD + 1.2, 'Klick einen Boten an, dann siehst du, was er für dich tut.'],
  [68.0, 73.4, 'Für die Pflege deiner Seiten braucht es keinen davon. Da bleiben alle Kanäle zu.'],
  [74.4, 79.6, 'Und ich dachte schon, ich müsste allein hier sitzen. Ach nein. Du bist ja da.'],
];

const PURPOSES = [ // was hinter bekannten Namen steckt
  [/kalender|calendar|fantastical|caldav/, 'Kennt deine Termine.'], [/gmail|mail|outlook|imap/, 'Liest deine E-Mails, wenn du danach fragst.'], [/git(hub|lab|ea)|\bgit\b/, 'Kennt Code und Aufgaben aus deinen Projekten.'],
  [/home.?assistant|\bha(os)?\b|smart.?home/, 'Weiß, was in deinem Haus an ist, und kann es schalten.'], [/paperless/, 'Findet eingescannte Unterlagen.'], [/drive|dropbox|onedrive|nextcloud|filesystem|files|dateien/, 'Kommt an Dateien, die nicht in deinem Brain liegen.'],
  [/slack|teams|discord|telegram|signal/, 'Kennt deine Nachrichten.'], [/notion|obsidian|confluence/, 'Schlägt in deinen anderen Notizen nach.'], [/chrome|browser|playwright|puppeteer/, 'Bedient einen Browser.'],
  [/postgres|mysql|sqlite|datenbank|database|supabase/, 'Fragt eine Datenbank.'], [/todo|reminder|erinner|things|asana|trello|jira|linear/, 'Kennt deine Aufgaben.'], [/figma|canva|blender/, 'Arbeitet mit Entwürfen und Modellen.'],
  [/fetch|search|suche|brave|tavily|exa\b/, 'Sucht und liest im Netz.'], [/memory|gedächtnis/, 'Merkt sich etwas zwischen zwei Gesprächen.'], [/ssh|docker|terminal|shell/, 'Führt Befehle auf einem Rechner aus.'],
];
export const purposeOf = (name) => PURPOSES.find(([sign]) => sign.test(name.toLowerCase()))?.[1] ?? `Was er kann, sagt er ${ai()} selbst, sobald ein Gespräch beginnt.`;
const EXAMPLES = ['Kalender', 'E-Mail', 'Dateien', 'Smart Home'].map((name) => ({ name, example: true }));
const NUMBERS = ['', 'eine', 'zwei', 'drei', 'vier', 'fünf', 'sechs', 'sieben', 'acht', 'neun', 'zehn', 'elf', 'zwölf'];

/** servers: eigene MCP-Server aus /api/skills ({ name, origin, desc }). null: lässt sich gerade nicht feststellen */
export function loadChannels(servers, shape) {
  const own = [...new Map((servers ?? []).map((s) => [s.name.toLowerCase(), s])).values()], list = (own.length ? own : EXAMPLES).slice(0, MOST), lanes = list.map((_, i) => laneOf(GATES[i], i)), [hero] = lanes;
  const count = NUMBERS[own.length] ?? String(own.length), said = !servers ? 'So sieht das mit vier Diensten aus. Jeder bekommt seinen eigenen Kanal.' : !own.length ? 'Noch hast du keine Verbindung. Mit vier Diensten sähe das so aus.'
    : own.length === 1 ? 'Eine Verbindung hast du. Kommen mehr dazu, bekommt jede ihren eigenen Kanal.' : `Du hast ${count} Verbindungen. ${own.length > MOST ? 'Sechs davon siehst du hier.' : 'Jede bekommt ihren eigenen Kanal.'}`;
  const aloud = NUMBERS[own.length] === undefined ? 'Du hast eine ganze Menge Verbindungen. Sechs davon siehst du hier.' : undefined, lines = LINES.map(([from, to, text]) => (text ? [from, to, named(text)] : [from, to, said, aloud]));

  // Weg der Frage: vom Kern zum Tor und durch den Kanal hinaus
  let seat = shape.seat(0);
  const gate = times(hero.out, 1.17), off = (s) => Math.hypot(...plus(s.p, gate, -1));
  for (let i = 1; i < 3368; i++) { const s = shape.seat(i); if (off(s) < off(seat)) seat = s; }
  const core = { kind: 'core', ...shape.core(0) }, indoors = shape.route({ a: { kind: 'page', ...seat }, b: core }, seat.p, core.p, () => 0.5).toReversed();
  const outdoors = Array.from({ length: 45 }, (_, i) => { const u = i / 44; return u < 0.3 ? plus(hero.p, plus(hero.mouth, hero.p, -1), u / 0.3) : hero.on(((u - 0.3) / 0.7) * 5); });

  const ring = (turn, r, y) => { const c = Math.cos(turn), s = Math.sin(turn); return [(hero.out[0] * c + hero.side[0] * s) * r, y, (hero.out[2] * c + hero.side[2] * s) * r]; };
  const local = (out, aside, y) => plus(plus(times(hero.out, out), hero.side, aside), UP, y);
  const shots = [
    { keys: [ // am Ring, vor uns nur Leere
      [0, local(0.66, -0.52, 0.30), local(1.18, 0.02, 0.0), null, 0.005, 0.62], [5, local(0.70, -0.40, 0.27), local(1.24, 0.02, 0.03), null, 0.004, 0.60], [9.6, local(0.76, -0.27, 0.23), local(1.9, 0.03, 0.12), null, 0.006, 0.54]] },
    { ship: true, keys: [ // im Kanal, dicht hinter ihm (in m, gemessen am Schiff)
      [9.6, [9, 7, -46], [0, 1, 20], 0.17, 0.0022, 0.95], [15.0, [-9, 6, -30], [0, 0, 18], 0.13, 0.0026, 0.90]] },
    { ship: true, keys: [ // vor ihm, der Bug kommt näher
      [15.0, [9, -3, 48], [0, 0, 2], 0.17, 0.0028, 0.74], [18.2, [8, 3, 34], [0, 0, 4], 0.105, 0.0034, 0.72]] },
    { ship: true, keys: [ // die Mündung
      [18.2, [-6, 7, -40], [0, 0, 60], 0.19, 0.0016, 0.85], [20.4, [0, 6, -32], [0, 0, 60], 0.15, 0.0016, 1.02]] },
    { keys: [ // draußen vor der Mündung
      [20.4, local(1.72, 0.92, -0.02), hero.on(0.25), null, 0.004, 0.62], [23.2, local(1.62, 0.66, 0.04), plus(hero.mouth, hero.out, -0.34), null, 0.006, 0.60], [26.8, local(1.52, 0.42, 0.10), plus(hero.mouth, hero.out, -0.70), null, 0.008, 0.60]] },
    { keys: [ // am Tor
      [26.8, local(1.18, 0.30, 0.17), local(1.62, 0, 0.04), null, 0.013, 0.62], [31, local(1.20, 0.25, 0.12), local(1.40, 0, 0.02), null, 0.016, 0.60], [35.6, local(1.26, 0.24, 0.075), local(1.27, 0, 0.0), null, 0.018, 0.58]] },
    { whole: true, keys: [ // die Frage geht hinaus
      [35.6, ring(0.52, 0.95, 0.62), local(0.75, 0, 0.02), null, 0.005, 0.72], [39.2, ring(0.40, 0.76, 0.46), local(1.55, 0, 0.12), null, 0.005, 0.72], [43, ring(0.26, 0.70, 0.40), local(2.5, 0, 0.16), null, 0.004, 0.62]] },
    { whole: true, keys: [ // die Antwort kommt herein
      [43, ring(0.40, 3.35, 0.62), local(1.75, 0, 0.08), null, 0.004, 0.66], [46.2, ring(0.42, 2.7, 0.60), local(0.9, 0, 0.0), null, 0.005, 0.66], [49.6, ring(0.45, 1.75, 0.55), local(0.1, 0, 0.04), null, 0.005, 0.66]] },
    { whole: true, keys: [ // alle Kanäle auf einmal
      [49.6, ring(2.55, 4.0, 1.7), [0, 0, 0], null, 0.0016, 0.66], [58, ring(2.15, 5.0, 3.0), [0, -0.05, 0], null, 0.0012, 0.68], [67.4, ring(1.90, 5.1, 3.2), [0, -0.05, 0], null, 0.0012, 0.68]] },
    { whole: true, keys: [ // es wird still
      [67.4, ring(1.9, 3.3, 0.42), [0, 0.05, 0], null, 0.003, 0.66], [LONG, ring(2.35, 3.0, 0.30), [0, 0.05, 0], null, 0.003, 0.62]] },
  ];

  const lastFor = (i) => CLOSE + 0.9 * (lanes.length - 1 - i), opened = (i, t) => { // jeder geht auf, bleibt offen und schließt wieder
    if (!i) return inside(t) ? 1 : smooth(8.2, 9.6, t) * 0.12 + 0.88 * smooth(19, 20.8, t) - smooth(lastFor(0), lastFor(0) + 1.6, t);
    return smooth(FAN + STEP * i, FAN + STEP * i + 1.6, t) - smooth(lastFor(i), lastFor(i) + 1.6, t);
  };
  const things = list.map(({ name, origin, desc, example }, i) => ({
    at: (t) => plus((shipAt(lanes[i], Math.max(t, lanes[i].start + 1), !i) ?? lanes[i].dock).slice(12, 15), UP, 0), show: i ? [lanes[i].start + 1, lanes[i].start + 3.4] : [23.0, 26.6], click: [i ? lanes[i].start + 1.4 : FAN, LONG],
    card: { kind: example ? 'Beispiel' : 'MCP-Server', title: name, text: `${purposeOf(name)}${example ? '' : ` ${desc === 'stdio' ? 'Läuft auf deinem Mac.' : 'Läuft im Netz.'} Eingetragen in: ${origin}`}` },
  }));

  function state(t, more, chosen) {
    const out = { ships: [], tubes: [], flares: [], trails: [], sparks: [] }, now = t + more;
    lanes.forEach((lane, i) => {
      const open = Math.max(0, opened(i, t)), matrix = shipAt(lane, t, !i), within_ = !i && inside(t);
      if (open > 0.004) {
        out.tubes.push({ p: lane.mouth, axis: lane.axis, size: SIZE, long: REACH, open, inside: within_ ? 1 : 0, seed: lane.seed, color: chosen === i + 1 ? times(lane.color, 1.35) : lane.color });
        const burst = i ? lane.start - 0.1 : ARRIVE - 0.05, flash = Math.exp(-((t - burst) ** 2) * 14) + 0.55 * Math.exp(-((t - (i ? FAN + STEP * i + 0.4 : 8.9)) ** 2) * 5) + 0.6 * Math.exp(-((t - lastFor(i) - 1.3) ** 2) * 10);
        out.flares.push(within_ ? { p: lane.on(REACH * 0.96), size: 1.6, force: 0.5, color: lane.color } : { p: lane.on(0.05), size: 0.55, force: 0.55 * flash, color: lane.color, streak: 0.9 });
      }
      if (matrix) {
        const drive = within_ ? 0.9 : 0.9 - 0.84 * smooth(lane.start + 1, lane.start + (i ? 6 : 11), t);
        out.ships.push({ model: 'eilbote', matrix, drive });
        const run = t - lane.start;
        if (!within_ && run > -0.2 && run < 1.6) { // Spur aus Licht hinter ihm
          const tail = matrix.slice(12, 15), points = Array.from({ length: 45 }, (_, k) => plus(lane.on(2.2 * (1 - k / 44)), plus([...tail], lane.on(0), -1), k / 44));
          out.trails.push({ points, head: 1, tail: 1, wide: 0.011, force: 1.5 * (1 - smooth(0.2, 1.6, run)), color: lane.color });
        }
      }
    });
    const first = shipAt(hero, t, true);
    if (first && t < 50) {
      out.hero = { matrix: inside(t) ? first : flight(hero, t), wide: 22 };
      out.frame = { middle: [...first].slice(12, 15), reach: 0.12 };
      out.lamp = [...(inside(t) ? plus([...first].slice(12, 15), hero.axis, 0.10) : hero.mouth), inside(t) ? 0.012 : 0.05 * Math.max(0, opened(0, t))];
      out.lampColor = times(hero.color, 0.9);
    }
    for (const [edge, age] of [[1, t - DOCKED], [-1, t - DOCKED - 0.4]]) if (age > 0 && age < 1.4) out.sparks.push({ p: plus(times(hero.out, 1.236), UP, 0.012 * edge), n: hero.out, age: age * 1.6, force: 0.08 });
    const pulse = (points, from, long, color, wide = 0.0042) => {
      const u = (t - from) / long;
      if (u > 0 && u < 1.2) out.trails.push({ points, head: Math.min(1, u), tail: 0.30, wide, force: 2 * (1 - smooth(1, 1.2, u)), color });
    };
    const COLD = [0.35, 0.75, 1.25], WARM = [1.25, 0.82, 0.38];
    pulse(indoors, ASK, 2.4, COLD);
    pulse(outdoors, ASK + 2.2, 2.6, COLD, 0.008);
    pulse(outdoors.toReversed(), ANSWER, 2.4, WARM, 0.008);
    pulse(indoors.toReversed(), ANSWER + 2.2, 2.6, WARM);
    for (const [when, p, color] of [[ASK - 0.2, core.p, COLD], [ASK + 2.3, hero.p, COLD], [ANSWER + 2.3, hero.p, WARM], [ANSWER + 4.8, core.p, WARM]]) out.flares.push({ p, size: 0.10, force: 0.8 * Math.exp(-((t - when) ** 2) * 6), color, near: 0.06 });
    out.flares = out.flares.filter((flare) => flare.force > 0.01);
    out.time = now;
    return out;
  }

  return createStory({ long: LONG, hold: HOLD, chapters: CHAPTERS, lines, shots, light: Math.atan2(hero.out[0], hero.out[2]) + 0.8, things, state, pages: (t) => (inside(t) ? 0 : smooth(35, 37, t)),
    place: (shot, v, t) => (shot.ship ? within(inner(hero, Math.min(Math.max(t, 9.6), 20.4)), v) : v) });
}
