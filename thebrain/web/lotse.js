// Der Lotse: ein kleiner schwebender Würfel, der durch die Reise führt. Hier steht, wie sich seine 38 Stücke bewegen. Gebaut werden sie von
// werkzeuge/sternenbasis/lotse.py, gezeichnet wie die Schiffe (schiffe.js). Er ist 1 breit, x zeigt zu seiner Linken, y nach oben, z nach vorn.
import { cross, plus, smooth, times, unit, within } from './film.js';

export const AMBER = [1.25, 0.70, 0.26];
const EYE = 0.235, SHUTTER = 0.452, HEART = -0.13; // z der Mitte des Auges, der Lamellen und des Kerns
const TWIST = 0.85, TAKES = 1.0; // so viele Sekunden dreht sich eine Lage, so lange dauert ein Wechsel der Stimmung

/** Stimmungen. open: wie weit er sich öffnet (0 geschlossen), iris: Blende (0 zu, 1 weit offen), glow: Leuchten */
export const MOODS = {
  ruhig: { open: 0.035, iris: 0.62, glow: 0.62 },
  wach: { open: 0.13, iris: 0.86, glow: 0.85 },
  staunt: { open: 0.30, iris: 1, glow: 1 },
  weit: { open: 0.72, iris: 0.92, glow: 1.15 },
  denkt: { open: 0.07, iris: 0.36, glow: 0.45 },
  prüft: { open: 0, iris: 0.26, glow: 0.55 },
};

// --- Stücke ---------------------------------------------------------------------------------------------------------------------------
// Drehungen als drei Spalten
const AXES = [[1, 0, 0], [0, 1, 0], [0, 0, 1]], SIGNS = [1, -1];
const turn = (m, v) => plus(plus(times(m[0], v[0]), m[1], v[1]), m[2], v[2]);
const both = (m, n) => n.map((v) => turn(m, v));
export const spin = (axis, a) => { const c = Math.cos(a), s = Math.sin(a); return AXES.map((e) => plus(plus(times(e, c), cross(axis, e), s), axis, (axis[0] * e[0] + axis[1] * e[1] + axis[2] * e[2]) * (1 - c))); };

/** Wo jedes Stück sitzt. at: Ort seiner Mitte, r: seine Drehung, side: auf welchen Außenseiten es liegt (daran erkennt man seine Lage), far: wie weit es beim Öffnen hinausfährt */
export const PLACES = [
  ...SIGNS.flatMap((x) => SIGNS.flatMap((y) => SIGNS.map((z) => ({ model: 'lotse_ecke', side: [x, y, z], at: times([x, y, z], 0.415), far: 0.62, r: x * y * z > 0 ? [[x, 0, 0], [0, y, 0], [0, 0, z]] : [[0, y, 0], [x, 0, 0], [0, 0, z]] })))),
  ...AXES.flatMap((axis, i) => SIGNS.flatMap((a) => SIGNS.map((b) => {
    const up = times(AXES[(i + 1) % 3], a), out = times(AXES[(i + 2) % 3], b);
    return { model: 'lotse_kante', side: plus(up, out), at: times(plus(up, out), 0.422), far: 0.44, r: [times(axis, a * b), up, out] };
  }))),
  ...AXES.flatMap((axis, i) => SIGNS.map((s) => ({ model: i === 2 && s === 1 ? 'lotse_vorn' : 'lotse_seite', side: times(axis, s), at: times(axis, 0.5 * s), far: 0.50, r: [times(AXES[(i + 1) % 3], s), AXES[(i + 2) % 3], times(axis, s)] }))),
];

/** Eine Matrix aus Lage m, Ort p, Drehung r und Größen je Achse */
function lay(m, p, r, size = [1, 1, 1]) {
  const out = new Float32Array(16), at = within(m, p);
  for (let c = 0; c < 3; c++) for (let row = 0; row < 3; row++) out[c * 4 + row] = (m[row] * r[c][0] + m[4 + row] * r[c][1] + m[8 + row] * r[c][2]) * size[c];
  out.set([...at, 1], 12);
  return out;
}

/** Drehung der Lagen: twists [[Sekunde, Achse 0 bis 2, Seite 1 oder -1, Richtung], …]. Danach sieht der Würfel aus wie vorher, darum beginnt jede bei null. */
export function twistAt(twists, t, side) {
  const now = twists.find(([from, axis, s]) => t > from && t < from + TWIST && Math.round(side[axis]) === s);
  return now ? spin(AXES[now[1]], now[3] * (Math.PI / 2) * smooth(0, TWIST, t - now[0])) : null;
}

/** Alle Stücke in ihrer Lage. matrix: wo der Würfel ist (siehe placed), body: seine eigene Drehung, gaze: [zur Seite, nach oben] wohin das Auge schaut, here: 0 fort bis 1 beisammen */
export function piecesAt({ matrix, body, open, iris, glow, gaze, here, twists, t, s }) {
  const cube = lay(matrix, [0, 0, 0], body), late = (i) => smooth(0, 1, here * 1.7 - 0.7 * ((i * 0.381966) % 1)), ships = [];
  const add = (model, p, r, i, light = glow, size = [1, 1, 1]) => {
    const u = late(i);
    if (u < 0.004) return;
    if (u >= 1) return void ships.push({ model, matrix: lay(cube, p, r, size), glow: light });
    const way = plus(times(unit(plus(p, [0.01, 0.02, 0.03])), 2.6 * (1 - u) ** 1.5), [0, 0.9 * (1 - u) ** 2, 0]), whirl = spin(unit([Math.sin(i * 2.1), 1, Math.cos(i * 1.3)]), 2.4 * (1 - u)); // er setzt sich aus der Ferne zusammen
    ships.push({ model, matrix: lay(cube, turn(whirl, plus(p, way)), both(whirl, r), times(size, u)), glow: light });
  };
  PLACES.forEach(({ model, side, at, far, r }, i) => {
    const wave = open * (1 + 0.16 * Math.sin(s * 1.3 + i * 1.9)), p = plus(at, at, wave * far), whirl = twistAt(twists, t, side);
    if (whirl) add(model, turn(whirl, p), both(whirl, r), i);
    else add(model, p, r, i);
  });
  const ahead = 0.5 * open * 0.5, front = PLACES.length - 2;
  for (let k = 0; k < 8; k++) { // Lamellen: Sie fahren auseinander und verschwinden hinter der Vorderseite
    const r = spin([0, 0, 1], (k * Math.PI) / 4), gap = 0.004 + 0.196 * iris;
    add('lotse_lamelle', plus(times(r[1], gap), [0, 0, 1], SHUTTER + ahead), r, front, 0, [1, 1 - 0.55 * iris, 1]);
  }
  add('lotse_auge', [0, 0, EYE + ahead * 0.8], both(spin([0, 1, 0], gaze[0]), spin([1, 0, 0], -gaze[1])), front, glow * (0.35 + 0.75 * iris));
  add('lotse_kern', [0, 0, HEART], spin([0, 1, 0], s * 0.5), 5, glow);
  add('lotse_reif', [0, 0, HEART], both(spin([0, 0, 1], s * 0.6), spin([1, 0, 0], 1.1)), 6, glow);
  add('lotse_reif', [0, 0, HEART], both(spin([0, 1, 0], -s * 0.8), spin([1, 0, 0], 0.2)), 7, glow, [1.22, 1.22, 1.22]);
  return { ships, cube };
}

// --- Verhalten --------------------------------------------------------------------------------------------------------------------------
/** Zwischen zwei Einträgen [Sekunde, Werte] wird in takes Sekunden gewechselt */
const between = (keys, t, takes) => { const i = Math.max(0, keys.findLastIndex(([at]) => t >= at)), u = i ? smooth(0, takes, t - keys[i][0]) : 1; return keys[i][1].map((v, k) => (i ? keys[i - 1][1][k] : v) * (1 - u) + v * u); };
const hash = (n) => { const x = Math.sin(n * 127.1) * 43758.5453; return x - Math.floor(x); };
/** Ab und zu blinzelt er. 1: Das Auge ist offen */
export function blink(s, seed = 0) {
  const n = Math.floor(s / 3.4), at = 0.5 + 2.2 * hash(n + seed), d = s - n * 3.4 - at;
  return 1 - smooth(-0.10, 0, d) * (1 - smooth(0.05, 0.22, d));
}
/** Ohne Stimme flackert sein Licht beim Reden im Takt gedachter Silben (0 bis 1) */
export const syllables = (s) => 0.5 + 0.5 * Math.sin(s * 17 + 2.2 * Math.sin(s * 5.3)) * Math.sin(s * 6.1 + 1.3);

/** Der Lotse zur Sekunde t. moods: [[Sekunde, Name], …], looks: [[Sekunde, [drehen, nicken, neigen]], …], twists siehe twistAt, says: wie laut er gerade redet, 0 bis 1.
 *  Liefert Schiffe und Lichter für den Zustand eines Ereignisses (schauspiel.js). */
export function pilotAt({ matrix, moods, looks, twists = [], here = 1, says = 0, seed = 0, t, s }) {
  const [open, iris, glow] = between(moods.map(([at, name]) => [at, [MOODS[name].open, MOODS[name].iris, MOODS[name].glow]]), t, TAKES);
  const slow = between(looks, t, 1.5), quick = between(looks, t, 0.55); // erst schaut das Auge, dann folgt der Würfel
  const yaw = slow[0] + 0.05 * Math.sin(s * 0.7 + seed), nod = slow[1] + 0.035 * Math.sin(s * 1.1 + seed), lean = slow[2] + 0.03 * Math.sin(s * 0.5);
  const body = both(spin([0, 1, 0], yaw), both(spin([1, 0, 0], nod), spin([0, 0, 1], lean))), k = Math.hypot(matrix[0], matrix[1], matrix[2]);
  const gaze = [0.8 * (quick[0] - slow[0]) + 0.05 * Math.sin(s * 0.43 + seed * 3), -0.8 * (quick[1] - slow[1]) + 0.04 * Math.sin(s * 0.61)].map((v) => Math.min(0.5, Math.max(-0.5, v)));
  const bright = glow * (0.86 + 0.34 * says), lid = iris * blink(s, seed), { ships, cube } = piecesAt({ matrix, body, open: open + 0.018 * says, iris: lid, glow: bright, gaze, here, twists, t, s });
  const heart = within(cube, [0, 0, HEART]), lens = within(cube, [0.17 * gaze[0], 0.17 * gaze[1], 0.47]), there = smooth(0.55, 1, here);
  return {
    ships,
    flares: [{ p: lens, size: 0.42 * k, force: 0.16 * bright * lid * there, color: AMBER, near: 0.10 * k }, { p: heart, size: (0.7 + 1.1 * open) * k, force: (0.04 + 0.42 * smooth(0.05, 0.6, open)) * bright * smooth(0.1, 0.6, here), color: AMBER }],
    lamp: [...heart, 0.0035 * bright * here * (0.4 + smooth(0.02, 0.5, open))], lampColor: [1, 0.55, 0.22], guide: here, lens,
  };
}
