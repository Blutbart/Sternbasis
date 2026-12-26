// Das Ereignis „Das Beiboot“ erklärt die Sicherungen: Vor jeder Änderung bringt ein Boot eine Abschrift in den Hafen. Geht etwas schief, holt
// man es zurück. Im Hafen liegen die echten Stände, ohne welche ein paar Beispiele.
import { moment, plural, upperFirst } from './basis.js';
import { cross, pathAt, plus, smooth, times, unit, within } from './film.js';
import { createStory } from './schauspiel.js';
import { berth, placed } from './schiffe.js';
import { wording } from './zustand.js';

const UP = [0, 1, 0], NOSE = 5.9, ARM = 12.2, PLACES = 10; // Bug des Beiboots und Ende eines Andockarms in m, Arme am Hafen
export const LONG = 85, HOLD = 68.4;
const OFF = 12.0, THERE = 33.4, WRONG = 35.6, BACK = 45.2, HOME = 54.4, HEALED = 57.0, ALL = 57.4, END = 70.2;
const COLD = [0.35, 0.75, 1.25], WARM = [1.25, 0.82, 0.38], RED = [1.3, 0.26, 0.18];

export const CHAPTERS = [{ at: 0, name: 'Abschrift' }, { at: 11.6, name: 'Ablegen' }, { at: 24.4, name: 'Im Hafen' }, { at: 35.0, name: 'Etwas geht schief' }, { at: 45.0, name: 'Zurück' }, { at: ALL, name: 'Deine Sicherungen' }, { at: END, name: 'Feierabend' }];
const NUMBERS = ['', '', 'zwei', 'drei', 'vier', 'fünf', 'sechs', 'sieben', 'acht', 'neun', 'zehn'];
const EXAMPLES = [['Heute, 9:12 Uhr', 'Vor einer Korrektur.'], ['Sonntag, 20:00 Uhr', 'Vor dem Wochenlauf.'], ['Freitag, 17:40 Uhr', 'Vor dem Einarbeiten neuer Originale.'], ['Letzten Sonntag, 20:00 Uhr', 'Vor dem Wochenlauf.']];

/** Richtung zwischen zwei Richtungen: Das Boot dreht sich um die Hochachse, auch wenn es ganz kehrtmacht. */
function steer(a, b, k) {
  const from = Math.atan2(a[0], a[2]), turn = ((Math.atan2(b[0], b[2]) - from + 3 * Math.PI) % (2 * Math.PI)) - Math.PI, high = Math.asin(a[1]) + (Math.asin(b[1]) - Math.asin(a[1])) * k, yaw = from + turn * k;
  return [Math.sin(yaw) * Math.cos(high), Math.sin(high), Math.cos(yaw) * Math.cos(high)];
}
/** Fahrt von einem Liegeplatz zum anderen. from, to: { matrix, nose: wohin der Bug dort zeigt }, way: Stützpunkte, turn: wann es sich abwendet und wieder zudreht */
function voyage({ from, to, way, turn: [a, b, c, d] }) {
  return (t) => {
    if (t <= way[0][0]) return from.matrix;
    if (t >= way.at(-1)[0]) return to.matrix;
    const p = pathAt(way, t), go = unit(plus(pathAt(way, t + 0.3), pathAt(way, t - 0.1), -1)), ahead = t < c ? steer(from.nose, go, smooth(a, b, t)) : steer(go, to.nose, smooth(c, d, t));
    return placed(p, ahead, 0.22 * Math.sin(t * 0.9) * smooth(a, b, t) * (1 - smooth(c, d, t)));
  };
}

/** scene: Inhalt der Station oder null, shape: ihre Form, stock: { keep, backups } oder null, wenn es sich gerade nicht feststellen lässt */
export function loadBoats(scene, shape, stock) {
  const own = stock?.backups ?? [], keep = stock?.keep ?? 10;
  const cards = own.length ? own.slice(0, PLACES).map((b) => ({ kind: 'Sicherung', title: upperFirst(moment(b.created)), text: `${plural(b.count, 'Datei', 'Dateien')}. ${upperFirst(b.reason)}`.trim(), link: `#/einstellungen/sicherungen/${b.id}` }))
    : EXAMPLES.map(([title, text]) => ({ kind: 'Beispiel', title, text }));
  const said = !own.length ? (stock ? 'Noch liegt hier nichts von dir. Vor der ersten Änderung ändert sich das.' : 'So sieht das mit vier Sicherungen aus.') : own.length === 1 ? 'Eine Sicherung liegt schon hier.'
    : own.length > PLACES ? `${own.length} Sicherungen hast du. Die zehn neuesten siehst du hier.` : `${upperFirst(NUMBERS[own.length])} Sicherungen liegen hier.`;
  const lines = [
    [0.6, 4.6, 'Bevor hier jemand aufräumt, wird erst einmal abgeschrieben.'],
    [5.2, 11.0, 'Vor jedem Lauf alle Textdateien. Vor einer kleinen Änderung die Seite, um die es geht.'],
    [12.4, 16.6, 'Die Abschrift kommt in ein Beiboot. Und das legt ab.'],
    [17.4, 23.4, 'Sicher ist sicher. Ich weiß zwar, dass alles gut geht. Aber mich fragt ja keiner.'],
    [25.0, 30.4, `Im Hafen liegen die letzten ${keep} Stände. Kommt ein neuer, fährt der älteste.`, keep === 10 ? undefined : 'Im Hafen liegen die letzten Stände. Kommt ein neuer, fährt der älteste.'],
    [31.0, 34.4, 'Winken ist erlaubt.'],
    [36.0, 39.6, 'Und dann geht eben doch etwas schief.'],
    [40.2, 44.4, 'Ich sage nicht, wer es war. Ich weiß es nur.'],
    [45.6, 49.8, 'Kein Drama. Du holst ein Boot zurück.'],
    [50.4, 56.8, 'Eine Seite oder alles. Vorher zeigt dir die App, was sich geändert hat.'],
    [58.0, 62.6, said, own.length > PLACES ? 'Du hast mehr Sicherungen, als der Hafen Plätze hat. Die zehn neuesten siehst du hier.' : undefined],
    [63.2, HOLD + 1.2, 'Klick ein Boot an, dann siehst du, von wann es ist.'],
    [71.0, 76.0, 'PDFs und Bilder fahren nicht mit. Die ändert hier ohnehin niemand.'],
    [76.8, 83.4, `Und eine Sicherung ${wording('deines Macs', 'deiner NAS')} ersetzt das nicht. Der Hafen liegt nämlich auf derselben Platte.`],
  ];

  // Wo alles liegt
  const dock = berth(2, NOSE), p = [dock[12], dock[13], dock[14]], out = unit([p[0], 0, p[2]]), side = cross(UP, out), local = (r, aside, y) => plus(plus(times(out, r), side, aside), UP, y);
  const middle = local(2.42, 0.62, 0.12), front = unit(plus(local(1.3, 0, 0.12), middle, -1)), harbour = placed(middle, front), there = (q) => within(harbour, q), way = (v) => unit(plus(there(v), middle, -1));
  const spots = Array.from({ length: PLACES }, (_, i) => { // Arm i, siehe harbour() in schiffe.py
    const a = (i / PLACES) * 2 * Math.PI, y = i % 2 ? 6.5 : -6.5, nose = way([-Math.sin(a), 0, -Math.cos(a)]);
    return { nose, matrix: placed(there([Math.sin(a) * (ARM + NOSE), y, Math.cos(a) * (ARM + NOSE)]), nose) };
  });
  const gate = { matrix: dock, nose: times(out, -1) }, place0 = [...spots[0].matrix].slice(12, 15), before = there([0, -6.5, 34]);
  const leave = voyage({ from: gate, to: spots[0], turn: [14.0, 17.6, 29.4, 32.0], way: [[OFF, p], [14.2, local(1.33, 0, 0.002)], [17.6, local(1.50, 0.06, 0.05)], [24.4, plus(times(plus(local(1.6, 0.1, 0.07), before), 0.5), UP, 0.03)], [30.2, before], [THERE, place0]] });
  const home = voyage({ from: spots[0], to: gate, turn: [45.8, 49.0, 50.6, 53.0], way: [[BACK, place0], [46.4, there([0, -6.5, 24])], [48.2, there([5, -2, 52])], [51.6, local(1.46, 0.03, 0.03)], [HOME, p]] });
  const oldest = voyage({ from: spots[0], to: { matrix: placed(there([-260, -60, 160]), way([-0.9, -0.2, 0.3])), nose: way([-0.9, -0.2, 0.3]) }, turn: [27.0, 29.2, 38, 39], way: [[25.6, place0], [27.2, there([0, -6.5, 25])], [29.6, there([-10, -9, 44])], [40, there([-260, -60, 160])]] });
  const boat = (t) => (t < WRONG ? leave(t) : t < ALL ? home(t) : spots[0].matrix);

  // Die Seiten, um die es geht: die nächsten am Tor
  const seats = Array.from({ length: 3368 }, (_, i) => shape.seat(i)), near = local(1.12, 0, 0.05), off = (s) => Math.hypot(...plus(s.p, near, -1)) + (s.n[1] < 0.1 ? 0.4 : 0), all = (scene?.points ?? []).filter((q) => q.kind === 'page');
  const nearest = (list) => [...list].sort((a, b) => off(a) - off(b)), pages = [...nearest(all).filter((s) => off(s) < 0.5), ...nearest(seats).filter((_, i) => i % 9 === 0)].slice(0, 9);
  const cable = (s) => Array.from({ length: 45 }, (_, i) => { const u = i / 44, high = Math.sin(Math.PI * u); return plus(plus(plus(s.p, plus(p, s.p, -1), u), s.n, 0.05 * high * (1 - u)), out, 0.05 * high * u); }), cables = pages.map(cable);

  const shots = [
    { whole: 0.3, keys: [ // am Tor, das Boot nimmt die Abschrift auf
      [0, local(1.40, -0.11, 0.055), local(1.255, 0, 0), null, 0.012, 0.56], [5, local(1.36, -0.10, 0.045), local(1.25, 0, 0.002), null, 0.014, 0.54]] },
    { whole: 0.4, keys: [
      [5, local(1.72, 0.34, 0.30), local(1.19, 0.01, 0.01), null, 0.006, 0.42], [11.6, local(1.62, 0.18, 0.24), local(1.21, 0, 0.01), null, 0.007, 0.42]] },
    { whole: 0.3, keys: [ // es legt ab
      [11.6, local(1.33, 0.16, 0.03), local(1.262, 0, 0), null, 0.012, 0.56], [14.2, local(1.35, 0.13, 0.045), local(1.325, 0, 0.002), null, 0.010, 0.50], [15.9, local(1.36, 0.115, 0.115), local(1.40, 0.026, 0.020), null, 0.010, 0.44], [17.4, local(1.41, 0.17, 0.10), local(1.49, 0.055, 0.047), null, 0.010, 0.48]] },
    { boat: true, keys: [ // hinterher (in m, gemessen am Boot)
      [17.4, [9, 5, -19], [0, 0, 8], null, 0.0030, 0.72], [21, [-6, 4, -17], [0, 0, 12], null, 0.0026, 0.72], [24.4, [-10, 3, 5], [0, 0, 1], null, 0.0032, 0.66]] },
    { harbour: true, whole: 0.7, keys: [ // im Hafen (in m, gemessen am Hafen)
      [24.4, [-34, 10, 52], [0, -1, 6], null, 0.0022, 0.66], [29.4, [-26, 3, 46], [0, -4, 18], null, 0.0026, 0.62], [35.0, [-17, 0, 33], [0, -6, 17], null, 0.0034, 0.60]] },
    { whole: 0.4, keys: [ // währenddessen an der Station
      [35.0, local(1.50, -0.34, 0.30), local(1.12, -0.02, 0.04), null, 0.008, 0.58], [40, local(1.44, -0.20, 0.25), local(1.12, -0.01, 0.04), null, 0.009, 0.58], [45.0, local(1.42, -0.08, 0.24), local(1.12, 0, 0.04), null, 0.009, 0.58]] },
    { boat: true, keys: [ // es kommt zurück, der Hafen bleibt hinter ihm
      [45.0, [-8, 3, -20], [0, 0, 3], null, 0.0030, 0.66], [47.4, [-11, 4, 8], [0, 0, 0], null, 0.0034, 0.64], [50.4, [-6, 2.5, 18], [0, 0, 0], null, 0.0030, 0.64]] },
    { whole: 0.4, keys: [ // und macht fest
      [50.4, local(1.40, 0.24, 0.10), local(1.42, 0.03, 0.03), null, 0.010, 0.58], [54.2, local(1.46, 0.21, 0.15), local(1.25, 0, 0.01), null, 0.009, 0.46], [ALL, local(1.54, 0.16, 0.26), local(1.19, 0, 0.02), null, 0.007, 0.46]] },
    { harbour: true, whole: 0.7, keys: [
      [ALL, [44, 16, 66], [0, -1, 0], null, 0.0020, 0.62], [END, [16, 20, 76], [0, -2, 0], null, 0.0018, 0.62]] },
    { harbour: true, whole: 0.3, keys: [ // zuletzt der Blick zurück zur Station
      [END, [26, 8, -46], [0, 0, 10], 0.19, 0.0022, 0.70], [LONG, [44, 26, -108], [0, 0, 60], 0.50, 0.0020, 0.66]] },
  ];

  const things = cards.map((card, i) => ({ at: [...spots[i].matrix].slice(12, 15), click: [ALL, END + 0.4], show: i ? undefined : [59.0, 62.6], card }));

  function state(t, more, chosen) {
    const out_ = { ships: [{ model: 'hafen', matrix: harbour, drive: 0 }], flares: [], trails: [], sparks: [] }, at = boat(t), here = [...at].slice(12, 15);
    const running = (a, b) => smooth(a, a + 1.4, t) * (1 - smooth(b - 3, b - 0.4, t)), drive = 0.06 + 0.8 * Math.max(running(15.4, THERE), running(46.4, HOME));
    out_.ships.push({ model: 'beiboot', matrix: at, drive });
    if (t > 24 && t < 40) out_.ships.push({ model: 'beiboot', matrix: oldest(t), drive: 0.06 + 0.8 * smooth(28, 30, t) });
    cards.forEach((_, i) => i && out_.ships.push({ model: 'beiboot', matrix: spots[i].matrix, drive: 0 }));
    for (const [when, matrix] of [[OFF, dock], [25.6, spots[0].matrix], [THERE, spots[0].matrix], [BACK, spots[0].matrix], [HOME, dock]]) { // die Klammern lösen sich und greifen
      const age = t - when, bow = within(matrix, [0, 0, NOSE]), nose = unit(plus(bow, within(matrix, [0, 0, 0]), -1));
      for (const s of [-1, 1]) if (age > 0 && age < 1.2) out_.sparks.push({ p: plus(bow, UP, 0.008 * s), n: times(nose, -1), age: age * 1.3, force: 0.07, size: 0.18 });
    }
    // Abschrift hinaus, beim zweiten Mal dasselbe Licht zurück
    pages.forEach((page, i) => {
      for (const [from, points, color] of [[1.0 + 0.5 * i, cables[i], COLD], [6.0 + 0.45 * i, cables[i], COLD], [HOME + 0.1 + 0.16 * i, cables[i].toReversed(), WARM]]) {
        const u = (t - from) / 1.7;
        if (u > 0 && u < 1.2) out_.trails.push({ points, head: Math.min(1, u), tail: 0.32, wide: 0.0018, force: 1.7 * (1 - smooth(1, 1.2, u)), color });
      }
      const bad = smooth(WRONG + 0.45 * i, WRONG + 0.5 + 0.45 * i, t) * (1 - smooth(HOME + 1.5 + 0.16 * i, HOME + 1.9 + 0.16 * i, t)), well = Math.exp(-((t - HOME - 1.9 - 0.16 * i) ** 2) * 3);
      const beat = 0.8 + 0.2 * Math.sin(t * 5 + i * 1.7), copied = t < 12 ? 0.6 * Math.max(Math.exp(-((t - 1.0 - 0.5 * i) ** 2) * 4), Math.exp(-((t - 6.0 - 0.45 * i) ** 2) * 4)) : 0;
      if (bad > 0.01 && t < HEALED + 2) out_.flares.push({ p: plus(page.p, page.n, 0.008), size: 0.036, force: 0.8 * bad * beat, color: RED });
      if (well > 0.01) out_.flares.push({ p: plus(page.p, page.n, 0.008), size: 0.042, force: 0.8 * well, color: WARM });
      if (copied > 0.01) out_.flares.push({ p: plus(page.p, page.n, 0.006), size: 0.035, force: copied, color: COLD });
      const since = t - WRONG - 0.45 * i;
      if (i % 3 === 0 && since > 0 && since < 1.4) out_.sparks.push({ p: page.p, n: page.n, age: since + 0.02, force: 0.5, size: 0.09 });
    });
    if (t >= ALL && t < END) cards.forEach((_, i) => out_.flares.push({ p: plus([...spots[i].matrix].slice(12, 15), UP, 0.0135), size: 0.014, force: chosen === i + 1 ? 1 : 0.35, color: WARM }));
    if ((t > 11.6 && t < 24.4) || (t > 45 && t < 54.5)) out_.hero = { matrix: at, wide: 8 };
    out_.frame = t > 24.4 && t < 35 || t >= ALL ? { middle, reach: 0.17 } : { middle: t < 11.6 || (t >= 35 && t < 45) ? local(1.18, 0, 0.02) : here, reach: 0.12 };
    out_.time = t + more;
    return out_;
  }
  const place = (shot, v, t) => (shot.boat ? within(boat(Math.min(Math.max(t, shot.keys[0][0]), shot.keys.at(-1)[0])), v) : shot.harbour ? there(v) : v);
  return createStory({ long: LONG, hold: HOLD, chapters: CHAPTERS, lines, shots, light: Math.atan2(out[0], out[2]) + 0.8, things, state, place });
}
