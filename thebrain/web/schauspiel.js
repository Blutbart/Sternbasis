// Macht aus der Beschreibung eines Ereignisses das, was ereignisse.js abspielt und raum.js zeichnet.
import { createEffects } from './effekte.js';
import { boxOf, dot, filmAt, lineAt, plus } from './film.js';

const NOTHING = { ships: [], beams: null, sparks: null, flares: null, trails: null, tubes: null, fans: null, sheets: null, gate: null, hero: null, frame: null, lamp: null, lampColor: null, guide: 0 };
const REACH = 0.045; // so weit neben einer Sache zählt ein Klick noch (je Einheit Entfernung)

/** Beschreibung:
 *  long, hold, chapters, lines, shots, light: wie im Würfelschiff (angriff.js); place(shot, v, t) rechnet Orte einer Einstellung in den Raum um.
 *  lines: [von, bis, Text, was die Stimme stattdessen sagt], das letzte nur, wo es für den Text keine Aufnahme geben kann (stimme.js).
 *  things: was sich anklicken lässt: { at: Ort oder (t) => Ort, card: { kind, title, text, href }, show: [von, bis] mit Namen im Bild, click: [von, bis] }.
 *  pages(t): wie deutlich die Lichter der Seiten sind (0 bis 1).
 *  state(t, more, chosen, loud): was gerade zu sehen ist: ships [{ model, matrix, drive, … }], beams, sparks, flares, trails, tubes, fans, sheets, gate (effekte.js),
 *  loud: wie laut die Stimme gerade ist (0 bis 1), null ohne Stimme,
 *  guide: wie sehr der Lotse da ist (ton.js),
 *  hero: das Schiff, um das es geht ({ matrix, wide in m }), frame: { middle, reach } für feinere Schatten, lamp und lampColor. */
export function createStory({ long, hold, chapters, lines, shots, light, place, pages = () => 1, things = [], state: describe }) {
  const state = { time: 0, ...NOTHING }, spotOf = ({ at }, t) => (typeof at === 'function' ? at(t) : at), within = (span, t) => Boolean(span) && t >= span[0] && t < span[1];
  let effects = null, chosen = 0, now = 0, loud = null;
  const marks = (t) => things.flatMap((thing, i) => (within(thing.click, t) ? [i + 1] : []));

  const guest = {
    choose() {},
    get ships() { return state.ships; },
    halo: 0.001, // nichts liegt auf einer Kugel um die Station, das Licht davor schwebt etwa in ihrer Entfernung
    get body() { return state.hero && boxOf(state.hero.matrix, state.hero.wide); },
    get frame() { return state.frame; },
    solid: (v, _light, look) => effects.solid(v, look.day),
    over: (v, day, front) => { if (front) effects.over(v, day); },
    lamp: () => (state.lamp ? { lamp: state.lamp, lampColor: state.lampColor } : {}),
    release: () => effects.release(),
  };

  return {
    long, hold, chapters, lines, light, marks,
    line: (t) => lineAt(lines, t),
    now: () => state,
    camera: (t, calm, room) => ({ ...filmAt(shots, t, { calm, room, place: place && ((shot, v) => place(shot, v, t)) }), pages: pages(t) }),
    attack: (t) => things.findIndex((thing) => within(thing.show, t)) + 1,
    cards: (id) => [things[id - 1].card],
    spot: (id) => spotOf(things[id - 1], now),
    pick(eye, way, t) {
      let best = 0, least = REACH;
      for (const id of marks(t)) {
        const to = plus(spotOf(things[id - 1], t), eye, -1), far = dot(to, way), off = Math.hypot(...plus(to, way, -far)) / Math.max(far, 1e-6);
        if (far > 0 && off < least) [best, least] = [id, off];
      }
      return best;
    },
    make(tools) {
      effects = createEffects(tools, state);
      return guest;
    },
    choose(id) {
      chosen = id;
    },
    hear(level) {
      loud = level;
    },
    set(t, more) {
      now = t;
      Object.assign(state, NOTHING, describe(t, more, chosen, loud), { time: t + more });
      state.ships = state.ships.map((ship) => ({ ...ship, at: () => ship.matrix }));
    },
  };
}
