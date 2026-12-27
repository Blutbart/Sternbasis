// Das Ereignis „Das Würfelschiff“ erklärt die zwölf Regeln: Ablauf, Kamera, Texte. Gezeichnet wird in wuerfel.js,
// abgespielt in ereignisse.js. Alles hängt nur von der Zeit ab: So lässt sich anhalten, springen und prüfen.
import { cross, filmAt, lineAt, plus, smooth, times, unit } from './film.js';
import { createCube, loadCube, paneAt, PANES } from './wuerfel.js';
import { named } from './zustand.js';

export const RADIUS = 1.72; // Schild
const CUBE = 1.7;           // Kantenlänge des Schiffs, die Station misst quer 2,6
const START = 24.6, STEP = 0.62, GROW = 1.5; // wann das erste Feld entsteht, wie schnell sie sich folgen und wie lange eines braucht
const LEAVE = 73.6;

// Achsen des Schauplatzes: zum Schiff, quer dazu, nach oben
const TO = unit([-0.95, 0.24, 0.2]), ASIDE = unit(cross([0, 1, 0], TO)), UP = cross(TO, ASIDE);
const at = (to, aside, up) => plus(plus(times(TO, to), ASIDE, aside), UP, up);

/** Regel (1 bis 12) → Feld des Schilds. Die vier angegriffenen liegen dem Schiff gegenüber. */
export const PANE_OF = (() => {
  const near = PANES.map((p, i) => [p[0] * TO[0] + p[1] * TO[1] + p[2] * TO[2], i]).sort((a, b) => b[0] - a[0]).map(([, i]) => i), rest = near.slice(4).sort((a, b) => a - b);
  return [...rest, ...near.slice(0, 4)];
})();
export const RULE_OF = PANE_OF.reduce((list, pane, i) => { list[pane] = i + 1; return list; }, []);

/** Überschriften der zwölf Regeln, falls das Brain noch keine hat */
export const TITLES = ['Erst lesen, dann antworten.', 'Neues sofort eintragen.', 'Sammelseiten mitziehen.', 'Zum Schluss nachführen.', 'Alte Seiten prüfen.', 'Ordnung schaffen.',
  'Erledigtes ins Archiv.', 'Startseite kurz halten.', 'Nichts löschen, Originale nie ändern.', 'Keine Zugangsdaten.', 'Jede Aussage mit Quelle.', 'Diese Regeln ändern sich nur mit meinem Ja.'];

const ATTACKS = [{ from: 36, rule: 9 }, { from: 43.5, rule: 10 }, { from: 51, rule: 11 }, { from: 58.5, rule: 12 }].map((a, i) => {
  const c = PANES[PANE_OF[a.rule - 1]], x = unit(cross([0.2, 1, 0.1], c)), y = cross(c, x), n = unit(plus(plus(c, x, [0.10, -0.14, 0.12, -0.08][i]), y, [0.08, 0.05, -0.12, 0.10][i]));
  return { ...a, n, p: times(n, RADIUS) };
});
const CHARGE = 1.7, HIT = 1.86, FIRE = 2.1; // Sekunden: laden, Einschlag, so lange steht der Strahl

/** Ort und Achsen des Schiffs. Es kommt aus der Ferne, nähert sich langsam und verschwindet zum Schluss dorthin. */
function shipAt(t, more = 0) {
  const come = 1 - Math.min(1, Math.max(0, (t - 2.7) / 1.25)), rush = come ** 4, gone = Math.max(0, t - LEAVE) ** 3 * 26;
  const near = 8.6 - 3.9 * smooth(4, 30, t) - 0.25 * Math.sin(t * 0.13);
  const turn = 0.5 + (t + more) * 0.016 + 0.9 * smooth(LEAVE - 3.4, LEAVE - 0.4, t), tilt = 0.30 + 0.05 * Math.sin((t + more) * 0.11), [ct, st, cb, sb] = [Math.cos(turn), Math.sin(turn), Math.cos(tilt), Math.sin(tilt)];
  return { middle: plus(times(TO, near + rush * 60 + gone), UP, -0.12), stretch: 1 + rush * 9 + Math.min(9, gone * 0.8), axes: [[ct, 0, -st], [st * sb, cb, ct * sb], [st * cb, -sb, ct * cb]] };
}

/** Zustand des ganzen Schauspiels zur Sekunde t. more: Zeit, die beim Umsehen weiterlief. holes: Regeln, die fehlen, dort ist der Schild offen */
export function stateAt(t, more = 0, holes = []) {
  const { middle, stretch, axes } = shipAt(t, more);
  const own = axes.map((a) => times(plus(a, TO, (a[0] * TO[0] + a[1] * TO[1] + a[2] * TO[2]) * (stretch - 1)), CUBE / 8)); // in Flugrichtung gestreckt
  const show = t < 2.7 || t > LEAVE + 1.1 ? 0 : 1, down = smooth(LEAVE + 1.4, LEAVE + 3.4, t);
  const panes = new Float32Array(12), glow = new Float32Array(12), hits = new Float32Array(16).fill(-1);
  for (let rule = 1; rule <= 12; rule++) panes[PANE_OF[rule - 1]] = Math.min(1, Math.max(0, (t - START - (rule - 1) * STEP) / GROW)) * (1 - down) * (holes.includes(rule) ? 0 : 1);
  const fire = [], flares = [], sparks = [];
  ATTACKS.forEach(({ from, rule, n, p: spot }, i) => {
    const age = t - from, open = holes.includes(rule);
    if (age >= HIT && !open) hits.set([...n, age - HIT], i * 4);
    if (age < 0 || age > 7.5) return;
    if (!open) glow[PANE_OF[rule - 1]] = smooth(HIT, HIT + 0.3, age) * (1 - smooth(6.6, 7.5, age));
    if (age < CHARGE + FIRE + 0.5) fire.push({ i, n, spot, open, charge: smooth(0.2, CHARGE, age), force: smooth(CHARGE, CHARGE + 0.05, age) * (1 - smooth(CHARGE + FIRE - 0.3, CHARGE + FIRE, age)), head: Math.min(1, Math.max(0, (age - CHARGE) / (HIT - CHARGE))) });
    if (open) return;
    if (age > HIT && age < HIT + 2.6) sparks.push({ p: spot, n, age: age - HIT, force: 1 });
    if (age > HIT + 0.75 && age < HIT + 3.4) sparks.push({ p: spot, n, age: age - HIT - 0.75, force: 0.8 });
  });
  const flash = Math.max(Math.exp(-Math.abs(t - 2.85) * 5), Math.exp(-Math.abs(t - LEAVE - 0.75) * 5));
  if (flash > 0.02) flares.push({ p: times(TO, t < 10 ? 9.4 : 12), size: 2.6, force: 1.5 * flash, color: [1, 0.62, 0.35], streak: 1 });
  return {
    show, time: t + more, size: (CUBE / 2) * Math.sqrt(3) * Math.min(stretch, 3), radius: RADIUS, panes, glow, hits, fire, flares, sparks, beams: [],
    matrix: new Float32Array([...own[0], 0, ...own[1], 0, ...own[2], 0, ...middle, 1]), middle,
    work: smooth(9, 13, t) * (1 - smooth(LEAVE - 4, LEAVE - 2, t)), open: 0.10 * smooth(33, 36, t) * (1 - smooth(66, 69, t)),
    heat: 0.55 + 0.45 * smooth(10, 16, t) + 0.5 * Math.max(0, ...fire.map((f) => f.charge * (1 - smooth(CHARGE + 1, CHARGE + FIRE, t - ATTACKS[f.i].from)))),
  };
}

// --- Kamera -------------------------------------------------------------------------------------------------------------------
// Je Einstellung Stützpunkte: Sekunde, Ort der Kamera, wohin sie schaut, Entfernung der Schärfe, Blende, Öffnungswinkel.
// Dazwischen läuft alles auf weichen Kurven. near: gemessen vom Schiff statt von der Station, own: in den Achsen des Schiffs,
// 1 ist dort die Außenseite. So bleibt der Abstand zur Wand gleich, auch wenn es sich dreht. whole: Schiff und Schild sollen beide
// zu sehen sein, auf schmalen Bildschirmen geht die Kamera dafür zurück.
const spot = (i) => ATTACKS[i].p;
/** Neben Treffer i, mit Blick zum Schiff: out über dem Schild, back hinter dem Treffer, side quer dazu */
const facing = (i, out, back, side) => {
  const { n, p } = ATTACKS[i], way = plus(at(4.7, 0, -0.12), p, -1), flat = unit(plus(way, n, -(way[0] * n[0] + way[1] * n[1] + way[2] * n[2])));
  return plus(plus(plus(p, n, out), flat, -back), cross(n, flat), side);
};
export const SHOTS = [
  { keys: [ // der Turm im Vordergrund, dann zieht die Schärfe in die Ferne
    [0, [0.56, 0.40, 0.20], [-0.5, 0.45, 0.17], 0.47, 0.022, 0.64], [2.7, [0.55, 0.43, 0.195], [-0.5, 0.50, 0.18], 0.47, 0.022, 0.62],
    [4.4, [0.54, 0.45, 0.19], [-0.5, 0.54, 0.19], 6.0, 0.020, 0.58], [7, [0.52, 0.48, 0.18], [-0.5, 0.58, 0.20], 7.8, 0.018, 0.50]] },
  { near: true, keys: [ // von vorn, langsam näher
    [7, at(-5.4, 2.0, -1.0), at(0, 0.1, 0), 4.9, 0.010, 0.46], [12, at(-3.7, 2.2, -0.9), at(0, 0.05, 0), 3.3, 0.012, 0.48]] },
  { own: true, keys: [ // dicht an der Außenseite entlang
    [12, [-1.25, -0.30, 1.50], [-0.25, 0.10, 1.00], 1.0, 0.016, 0.66], [15, [-0.75, 0.05, 1.44], [0.30, 0.20, 0.98], 0.98, 0.018, 0.64], [18.5, [-0.05, 0.42, 1.46], [0.95, 0.10, 0.92], 0.98, 0.018, 0.62]] },
  { near: true, keys: [ // über die Kante, die Station dahinter
    [18.5, at(1.5, 1.25, 1.15), at(-0.9, 0.1, 0.35), 1.6, 0.014, 0.62], [21.3, at(1.55, 0.95, 1.42), at(-1.6, 0, 0.45), 2.2, 0.014, 0.58], [24, at(1.65, 0.7, 1.62), at(-2.4, -0.1, 0.75), 6.6, 0.012, 0.50]] },
  { whole: true, keys: [ // der Schild entsteht
    [24, at(-4.4, 3.2, 1.1), at(0.5, 0, 0.05), 5.0, 0.005, 0.62], [30, at(-2.0, 6.0, 1.7), at(1.0, 0, 0.05), 6.0, 0.004, 0.62], [36, at(0.8, 7.0, 1.7), at(1.75, 0, 0.1), 6.8, 0.003, 0.64]] },
  { whole: true, keys: [ // erster Angriff von der Seite, dann hinein bis zum Treffer
    [36, at(2.4, 5.8, 0.5), at(2.05, 0, 0.1), 5.6, 0.005, 0.70], [37.6, at(2.4, 5.2, 0.5), at(2.0, 0, 0.1), 5.0, 0.006, 0.68], [40, at(2.35, 3.2, 0.62), at(1.45, 0, 0.12), 2.9, 0.010, 0.66], [43.5, at(2.3, 2.8, 0.78), at(1.2, 0, 0.12), 2.6, 0.012, 0.64]] },
  { keys: [ // zweiter: aus dem Inneren der Station nach draußen
    [43.5, at(0.10, 1.05, -0.40), at(1.8, 0.15, -0.55), 4.4, 0.010, 0.88], [45.2, at(0.14, 1.03, -0.42), at(1.8, 0.15, -0.66), 2.6, 0.012, 0.90], [51, at(0.30, 0.98, -0.48), at(1.8, 0.18, -0.74), 1.5, 0.012, 0.90]] },
  { keys: [ // dritter: über die Schulter des Schiffs
    [51, at(6.4, 1.7, 1.0), at(2.0, 0.55, 0.2), 1.9, 0.012, 0.62], [53, at(6.2, 1.85, 1.0), at(1.6, 0.6, 0.2), 4.6, 0.010, 0.58], [58.5, at(5.8, 2.2, 1.0), at(1.2, 0.7, 0.2), 4.4, 0.009, 0.50]] },
  { keys: [ // vierter: dicht am Schild, der Strahl kommt auf uns zu
    [58.5, facing(3, 0.42, 1.05, 0.30), facing(3, 0.42, -1.4, -0.10), 3.6, 0.012, 0.80], [60.3, facing(3, 0.36, 0.98, 0.26), facing(3, 0.30, -1.2, -0.08), 1.2, 0.014, 0.78], [66, facing(3, 0.40, 0.86, 0.10), facing(3, 0.16, -1.0, -0.02), 1.0, 0.012, 0.76]] },
  { whole: true, keys: [ // Schild von vorn, zum Umsehen
    [66, at(-3.4, 4.8, 1.5), at(0, 0, 0), 4.4, 0.003, 0.58], [68, at(-3.6, 4.7, 1.5), at(0, 0, 0), 4.4, 0.003, 0.58], [70, at(-3.8, 4.6, 1.5), at(0, 0, 0), 4.4, 0.003, 0.58]] },
  { whole: true, keys: [ // das Schiff zieht ab
    [70, at(-2.1, 1.5, 0.75), at(2, 0.05, 0.15), 6.6, 0.010, 0.62], [74, at(-2.3, 1.7, 0.80), at(2, 0.05, 0.12), 7.2, 0.010, 0.58], [77, at(-3.0, 2.6, 1.0), at(0.2, 0, 0.05), 4.2, 0.006, 0.56], [81, at(-3.5, 3.4, 1.25), at(0, 0, 0), 4.6, 0.003, 0.54]] },
];
export const LONG = 81, HOLD = 68;

/** Kamera zur Sekunde t, siehe film.js */
export function cameraAt(t, calm = false, room = 1) {
  const { middle, axes } = shipAt(Math.max(t, 4.2)), shake = [0, 0, 0];
  if (!calm) for (const { from } of ATTACKS) {
    const age = t - from - HIT;
    if (age > 0 && age < 2) [71, 83, 67].forEach((f, i) => { shake[i] = Math.sin(age * f + i) * 0.012 * Math.exp(-age * 3.2); });
  }
  const place = (shot, v) => (shot.own ? axes.reduce((sum, a, i) => plus(sum, a, (v[i] * CUBE) / 2), middle) : shot.near ? plus(v, middle) : v);
  return filmAt(SHOTS, t, { calm, room, place, shake });
}

// --- Texte -----------------------------------------------------------------------------------------------------------------------
export const CHAPTERS = [
  { at: 0, name: 'Besuch' }, { at: 12, name: 'Das Schiff' }, { at: 24, name: 'Zwölf Felder' }, { at: 36, name: 'Erster Angriff' }, { at: 43.5, name: 'Zweiter Angriff' },
  { at: 51, name: 'Dritter Angriff' }, { at: 58.5, name: 'Vierter Angriff' }, { at: 66, name: 'Deine Regeln' }, { at: 70, name: 'Abzug' },
];
export const LINES = [ // von, bis, Text
  [0.6, 3.0, 'Ruhiger Abend. Fast zu ruhig.'],
  [3.8, 7.7, 'Ah. Da ist er ja. Ich habe ihn schon vor Milliarden Jahren kommen sehen.'],
  [8.0, 11.6, 'Er kommt nicht zum Kaffee.'],
  [12.4, 17.8, 'Er will aufräumen. Auf seine Art: Seiten löschen, Originale überschreiben, alles gleich machen.'],
  [18.8, 23.6, 'Schnell ist er, das muss man ihm lassen. Nachfragen gehört nicht zu seinen Stärken.'],
  [24.4, 29.6, 'Dafür hast du Regeln. Zwölf Stück. Jede ist ein Feld in deinem Schild.'], // an die eigenen Regeln angepasst in fitRules
  [30.2, 35.6, 'Claude liest sie zu Beginn jeder Sitzung. Fehlt eine, fehlt ein Feld.'],
  [36.2, 38.0, 'Er will alte Seiten löschen.'], [38.6, 43.2, 'Abgeprallt. Überholtes wandert ins Archiv, gelöscht wird nichts.'],
  [43.5, 45.7, 'Jetzt möchte er dein Passwort notieren.'], [46.0, 50.7, 'Netter Versuch. Aufgeschrieben wird nur, in welchem Original es steht.'],
  [51.2, 53.0, 'Er behauptet einfach etwas.'], [53.6, 58.2, 'Ohne Quelle kommt hier nichts durch. Höchstens mit dem Vermerk „ungeprüft“.'],
  [58.5, 60.7, 'Und nun will er deine Regeln ändern.'], [61.0, 65.7, 'Das darf nur einer. Du.'],
  [66.2, 69.8, 'Sieh dich um. Klick ein Feld an, dann zeigt es dir seine Regel.'],
  [70.3, 73.4, 'Er sieht es ein. Für heute.'],
  [75.6, 81, 'Der Schild geht schlafen, die Regeln bleiben. Lesen und ändern kannst du sie jederzeit.'],
];

const COUNT = ['Keines', 'Eines', 'Zwei', 'Drei', 'Vier', 'Fünf', 'Sechs', 'Sieben', 'Acht', 'Neun', 'Zehn', 'Elf', 'Zwölf'];
const OWN = 11; // Bei diesem Angriff zeigt sich eine Regel, die es nur in diesem Brain gibt

/** Passt Schild und Texte an die Regeln des Brains an. fields: zwölf Grundregeln { title, there, nr, text }, extra: weitere eigene Regeln { nr, title, text }.
 *  Liefert holes (fehlende Regeln), lines und je Feld die Karten, die dort stehen. */
export function fitRules(fields, extra = []) {
  const holes = fields.flatMap((f, i) => (f.there ? [] : [i + 1])), cards = fields.map((f) => [f.there ? { nr: f.nr, title: f.title, text: f.text } : { nr: '', title: 'Hier fehlt eine Regel', text: `„${f.title}“ Unter „Regeln“ kannst du sie ergänzen.` }]);
  const order = [OWN, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12].filter((rule) => !holes.includes(rule)), special = extra.length && order[0] === OWN;
  if (order.length) extra.forEach((card, i) => cards[order[i % order.length] - 1].push(card));
  const says = (rule, word) => (fields[rule - 1].text ?? '').toLowerCase().includes(word), change = (from, ...line) => lines[lines.findIndex((l) => l[0] === from)].splice(2, 2, ...line);
  const lines = LINES.map(([from, to, text]) => [from, to, named(text)]), own = fields.some((f) => f.text);
  if (holes.length) {
    change(24.4, holes.length === 12 ? 'Dafür gäbe es Regeln. Du hast noch keine. Mutig.' : `Dafür hast du Regeln. ${COUNT[12 - holes.length]} von zwölf Feldern ${holes.length === 11 ? 'steht' : 'stehen'}, der Rest ist Zuversicht.`);
    change(66.2, 'Sieh dich um. Klick ein Feld an. Oder ein Loch.');
  } else if (extra.length) change(24.4, `Dafür hast du Regeln. Zwölf Felder, verstärkt durch ${extra.length === 1 ? 'eine eigene' : `${COUNT[extra.length]?.toLowerCase() ?? extra.length} eigene`}.`, COUNT[extra.length] ? undefined : 'Dafür hast du Regeln. Zwölf Felder, verstärkt durch viele eigene.');
  if (own && !says(9, 'archiv')) change(38.6, 'Abgeprallt. Gelöscht wird hier nichts.');
  if (own && !says(10, 'original')) change(46.0, 'Netter Versuch. So etwas wird hier nicht aufgeschrieben.');
  if (own && !says(11, 'ungeprüft')) change(53.6, 'Ohne Quelle kommt hier nichts durch.');
  if (special) {
    change(51.2, 'Und jetzt eine, die nur du hast.');
    change(53.6, 'Damit hat er nicht gerechnet. Ich schon.');
  }
  for (const [rule, from] of [[9, 38.6], [10, 46.0], [11, 53.6], [12, 61.0]]) if (holes.includes(rule)) change(from, 'Glatt durch. Hier fehlt dir eine Regel.');
  return { holes, lines, cards, first: (rule) => cards[rule - 1][special && rule === OWN ? 1 : 0] };
}

/** Regel, die gerade angegriffen wird, oder 0 */
export const attackAt = (t) => ATTACKS.find(({ from }) => t > from + HIT + 0.15 && t < from + 7.2)?.rule ?? 0;

/** Mitte eines Felds im Raum, dort steht sein Schild */
export const paneSpot = (rule) => { const hit = ATTACKS.find((a) => a.rule === rule); return hit ? hit.p : times(PANES[PANE_OF[rule - 1]], RADIUS); };

/** Regel unter dem Zeiger: Der Sehstrahl trifft die Kugel des Schilds. 0 = daneben */
export function ruleAt(eye, way, t) { // ein Loch zählt mit: Auch dort gibt es etwas zu lesen
  const b = eye[0] * way[0] + eye[1] * way[1] + eye[2] * way[2], c = eye[0] ** 2 + eye[1] ** 2 + eye[2] ** 2 - RADIUS ** 2, d = b * b - c;
  if (d < 0) return 0;
  const far = c > 0 ? -b - Math.sqrt(d) : -b + Math.sqrt(d);
  if (far <= 0) return 0;
  const pane = paneAt(plus(eye, way, far));
  return stateAt(t).panes[pane] > 0.9 ? RULE_OF[pane] : 0;
}

/** Lädt das Schiff und liefert, was ereignisse.js zum Abspielen braucht. rules: { fields, extra } wie bei fitRules */
export async function loadAttack(rules) {
  const files = await loadCube(), { holes, lines, cards, first } = fitRules(rules?.fields ?? TITLES.map((title, i) => ({ nr: i + 1, title, text: '', there: true })), rules?.extra);
  let cube = null, chosen = 0;
  return {
    long: LONG, hold: HOLD, chapters: CHAPTERS, lines, light: Math.atan2(ASIDE[0], ASIDE[2]) + 0.35,
    camera: cameraAt, line: (t) => lineAt(lines, t), attack: attackAt, cards: (rule, open) => (open ? cards[rule - 1] : [first(rule)]).map((card) => ({ ...card, kind: card.nr && `Regel ${card.nr}` })), spot: paneSpot, pick: ruleAt,
    make(tools) {
      cube = createCube(tools, files, stateAt(0, 0, holes));
      cube.lamp = () => cube.state.light;
      return cube;
    },
    now: () => ({ ...cube.state, ships: [{ matrix: [300 / 230, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, ...cube.state.middle ?? shipAt(4.2).middle, 1], drive: 0.8 }] }),
    choose(rule) {
      chosen = rule;
    },
    set(t, more) {
      const { state } = cube;
      Object.assign(state, stateAt(t, more, holes), { light: { lamp: [0, 0, 0, 0], lampColor: [0, 0, 0] } });
      if (chosen) state.glow[PANE_OF[chosen - 1]] = 1;
      for (const { i, n, spot: p, charge, force, head, open } of state.fire) {
        const from = cube.gun(p, i % 2 && i < 3 ? 1 : 0), flicker = 0.9 + 0.1 * Math.sin((t + more) * 61);
        if (force < 0.5 && head === 0) state.flares.push({ p: from, size: 0.42 * charge, force: 1.5 * charge * flicker, color: [1, 0.36, 0.08], streak: 0.5 * charge, near: 0.05 });
        if (force > 0) {
          state.beams.push({ from, to: open ? plus(p, unit(plus(p, from, -1)), 3 * head) : p, force: force * flicker, head, wide: 0.017 });
          state.flares.push({ p: from, size: 0.34, force: force * flicker, color: [1, 0.36, 0.08], near: 0.05 });
          if (head === 1 && !open) state.flares.push({ p: plus(p, n, 0.02), size: 0.62, force: 1.2 * force * flicker, color: [1, 0.55, 0.22], streak: 0.7 });
        }
        const age = t - ATTACKS[i].from - HIT;
        if (age > 0 && !open) state.light = { lamp: [...plus(p, n, -0.22), (0.10 * force + 0.16 * Math.exp(-age * 2.5)) * flicker], lampColor: [1, 0.55, 0.28] };
        else state.light = { lamp: [...plus(from, unit(plus(p, from, -1)), 0.12), 0.035 * charge], lampColor: [1, 0.36, 0.08] };
      }
    },
  };
}

// --- Im Alltag: Eine Regel hat sich geändert ------------------------------------------------------------------------------------------------
const HOT = [1, 0.55, 0.22], FORGE = [2.4, 5.2], DOWN = [7.2, 9]; // Sekunden: Das Feld geht auf und schließt sich neu, dann schläft der Schild wieder ein

/** Der Schild zur Sekunde t, ohne Schiff. there: Welche der zwölf Regeln stehen jetzt da? kinds: siehe changedRules in alltag.js */
export function forgeAt(t, there, kinds) {
  const panes = new Float32Array(12), glow = new Float32Array(12), flares = [], sparks = [], down = 1 - smooth(...DOWN, t);
  there.forEach((is, field) => { panes[PANE_OF[field]] = is ? smooth(0.2 + 0.09 * field, 1.5 + 0.09 * field, t) * down : 0; });
  kinds.forEach(({ field, kind }, i) => {
    const pane = PANE_OF[field], n = PANES[pane], from = FORGE[0] + 0.25 * i, to = FORGE[1] + 0.25 * i, p = times(n, RADIUS), side = unit(cross(n, Math.abs(n[1]) > 0.9 ? [1, 0, 0] : [0, 1, 0])), up = cross(side, n);
    const old = kind === 'neu' ? 0 : smooth(0.4, 1.6, t) * (1 - smooth(from - 0.7, from, t)), fresh = kind === 'weg' ? 0 : smooth(from + 0.3, to - 0.4, t);
    panes[pane] = Math.max(old, fresh) * down;
    glow[pane] = (smooth(from - 1.1, from - 0.6, t) * (1 - smooth(to + 0.6, to + 1.8, t))) * (kind === 'weg' ? 1 - smooth(from, from + 0.4, t) : 1);
    if (kind === 'weg' || t < from || t > to + 0.8) return;
    // Der Lichtbogen läuft einmal am Rand des Felds entlang und schweißt es ein
    const turn = ((t - from) / (to - from)) * Math.PI * 2, on = (a) => times(unit(plus(plus(n, side, 0.52 * Math.cos(a)), up, 0.52 * Math.sin(a))), RADIUS);
    if (t < to) flares.push({ p: on(turn), size: 0.16, force: 0.75 + 0.15 * Math.sin(t * 57) + 0.1 * Math.sin(t * 31), color: HOT, streak: 0.4 });
    for (let k = Math.max(0, Math.ceil((t - from - 1.4) / 0.22)); k * 0.22 <= Math.min(t, to) - from; k++) {
      const q = on(((k * 0.22) / (to - from)) * Math.PI * 2);
      sparks.push({ p: q, n: unit(q), age: t - from - k * 0.22 + 0.02, force: 0.55, size: 0.42 });
    }
    const done = Math.exp(-((t - to - 0.1) ** 2) * 9);
    if (done > 0.02) flares.push({ p, size: 0.5, force: 0.55 * done, color: HOT, streak: 0.6 });
  });
  const { field } = kinds[0];
  return { show: 0, time: t, radius: RADIUS, panes, glow, hits: new Float32Array(16).fill(-1), fire: [], beams: [], flares, sparks, spot: times(PANES[PANE_OF[field]], RADIUS) };
}

/** Der Schild für eine kurze Szene. there, kinds: siehe forgeAt */
export async function loadForge(there, kinds) {
  const files = await loadCube();
  let cube = null;
  return {
    make(tools) {
      cube = createCube(tools, files, stateAt(0));
      return cube;
    },
    now: () => cube.state,
    set(t) { Object.assign(cube.state, forgeAt(t, there, kinds)); },
  };
}
