// Kurze Szenen im Alltag: Geschieht wirklich etwas, sieht man es draußen an der Station. Der Wochenlauf schickt den Wartungstrupp los, eine
// geänderte Regel wird neu geschmiedet. Jede Szene ist ein Ausschnitt aus dem passenden Ereignis. Sie versperrt nichts, die Station bleibt
// bedienbar. Abschalten lässt sie sich unter Einstellungen, Aussehen.
import { get, h, listed, notify } from './basis.js';
import { plus, smooth, times, unit } from './film.js';
import { createSound } from './ton.js';
import { app, isDevice, look, remember } from './zustand.js';

const TOLD = 9, HEARD = 14; // so viele Sekunden stehen die Zeile und die Geräusche
const SHRINK = 0.6, JUMP = 1.5; // erst legen sie langsam ab, dann springen sie davon
const COUNT = ['', 'Eine', 'Zwei', 'Drei', 'Vier', 'Fünf', 'Sechs', 'Sieben', 'Acht', 'Neun', 'Zehn', 'Elf', 'Zwölf'];

/** Ablauf je Szene. acts: [Dauer in Sekunden, von, bis] im Ereignis, stay: Dieser Teil dauert, solange busy() gilt. small: Bei einem
 *  Schnitt schrumpfen die kleinen Schiffe weg und wachsen neu. leave: Zum Schluss springen die Schiffe davon. come: So kommt der Hafen samt Booten. led: So lange wendet sich die Kamera zu. aim: Wo steht sie? far: Abstand, erst und zuletzt, side: wie weit neben der Sache,
 *  share: Sie schaut auf diesen Anteil des Wegs von der Mitte der Station zur Sache. rest: Blick, wenn nichts Einzelnes im Mittelpunkt steht. */
export const SCENES = {
  wartungstrupp: { says: () => 'Der Wartungstrupp ist unterwegs.', led: 15, aim: { far: [0.42, 0.42], side: 0.50, el: 0.26, share: 1 }, rest: { az: 1.42, el: 0.40, at: [0.92, 0.06, 0.26], far: 1.3 }, load: async () => (await import('./wartung.js')).loadCrew(app.scene, app.stage.shape, null),
    acts: [[6, 3.4, 9.4], [7, 64, 64, 'stay'], [11, 71, 84]], small: true },
  wurmloch: { says: () => 'Da kommt etwas Neues an.', led: 13, aim: { far: [3.5, 1.9], side: 1.20, el: 0.14, share: 0.88 }, load: async () => (await import('./wurmloch.js')).loadArrival(app.scene, app.stage.shape),
    acts: [[10, 10.6, 20.6], [11, 20.6, 44], [15, 44, 68], [9, 68, 84]] },
  beiboot: { says: () => 'Eine Abschrift geht in Sicherheit.', led: 18, aim: { far: [0.34, 0.62], side: 0.62, el: 0.22, share: 1 }, load: async () => (await import('./beiboot.js')).loadBoats(app.scene, app.stage.shape, null),
    acts: [[4, 7.6, 12], [15, 12, 33.4], [1.6, 33.4, 35]], come: true, leave: true },
  fachleute: { says: (list) => `${list.length === 1 ? 'Neuer Skill' : `${COUNT[list.length] ?? list.length} neue Skills`} an Bord: ${listed(list.slice(0, 3).map((s) => s.name))}.`, led: 15.5, aim: { far: [0.95, 0.42], side: 0.62, el: 0.20, share: 1 },
    load: async (list) => (await import('./fachleute.js')).loadExperts(list, app.stage.shape), acts: [[10, 8, 23.4], [7, 23.4, 33.4]], leave: true },
  warpkanal: { says: (list) => `${list.length === 1 ? 'Neue Verbindung' : `${COUNT[list.length] ?? list.length} neue Verbindungen`}: ${listed(list.slice(0, 3).map((s) => s.name))}.`, led: 13, aim: { far: [2.6, 1.3], side: 0.95, el: 0.16, share: 0.8 },
    load: async (list) => (await import('./warpkanal.js')).loadChannels(list, app.stage.shape), acts: [[1.6, 7.9, 9.5], [9, 20.42, 34], [7, 35.8, 47], [2.2, 68.4, 70.6]], leave: true },
  wuerfel: { says: ({ text }) => text, led: 8.5, aim: { far: [7.4, 6.6], side: 0.42, el: 0.12, share: 0.12, tilt: 0.42 }, load: async ({ rules, kinds }) => (await import('./angriff.js')).loadForge(rules, kinds), acts: [[9, 0, 9]] },
};

/** Sekunde im Ereignis nach s Sekunden Szene. waited: So lange hat ein Teil mit stay schon länger gedauert. cut: Sekunden bis zum nächsten Schnitt oder seit dem letzten. */
export function clockOf({ acts }, s, busy = false, waited = 0) {
  let start = 0;
  for (const [i, [long, from, to, stay]] of acts.entries()) {
    const end = start + long + (stay ? waited : 0), waiting = Boolean(stay && busy && s >= end), cut = Math.min(i && acts[i - 1][2] !== from ? s - start : 9, acts[i + 1]?.[1] !== to && !(stay && busy) ? end - s : 9);
    if (s < end || waiting) return { t: from + ((to - from) * Math.min(s - start, long)) / long, more: stay ? s - start : 0, waiting, cut };
    start = end;
  }
  return null;
}

const moved = (ship, matrix) => ({ ...ship, matrix, at: () => matrix });
/** Ein Schiff entlang d verschieben und dabei strecken */
function shoved(m, d, way, stretch) {
  const out = [...m];
  for (const c of [0, 4, 8]) {
    const along = (m[c] * d[0] + m[c + 1] * d[1] + m[c + 2] * d[2]) * (stretch - 1);
    for (let i = 0; i < 3; i++) out[c + i] += d[i] * along;
  }
  for (let i = 0; i < 3; i++) out[12 + i] += d[i] * way;
  return out;
}
/** Weg und Streckung beim Davonspringen, age Sekunden nach dem Ablegen */
export function jumpAt(age) {
  if (age <= 0) return { way: 0, stretch: 1, flash: 0 };
  const rush = Math.max(0, age - 0.9);
  return { way: 0.05 * age * age + 60 * rush ** 4, stretch: 1 + Math.min(9, 40 * rush ** 3), flash: Math.exp(-((age - 1.25) ** 2) * 60) };
}
const outward = (m) => unit([m[12], 0.12 * Math.hypot(m[12], m[14]), m[14]]);

/** Richtet den Zustand eines Ereignisses für den Alltag her: Was dort durch einen Schnitt verschwindet, kommt und geht hier sichtbar. s: Sekunde der Szene, cut: siehe clockOf */
export function dress(scene, state, s, long, cut = 9) {
  if (!state.ships?.length) return state;
  const small = scene.small ? smooth(0, SHRINK, cut) : 1, flares = [...(state.flares ?? [])];
  const gone = scene.leave ? s - (long - JUMP) : 0, together = scene.come && outward(state.ships[0].matrix);
  state.ships = state.ships.map((ship) => {
    const m = ship.matrix, comes = scene.come && Math.hypot(m[12], m[14]) > 1.9 ? 1.25 - s : 0, age = Math.max(gone, comes);
    if (age <= 0 && small === 1) return ship;
    const d = together || outward(m), { way, stretch, flash } = jumpAt(age);
    if (flash > 0.02) flares.push({ p: plus([m[12], m[13], m[14]], d, 0.15), size: 0.5, force: 0.5 * flash, color: [0.6, 0.85, 1.25], streak: 0.8 });
    return moved(ship, small === 1 ? shoved(m, d, way, stretch) : m.map((v, i) => (i < 12 ? v * Math.max(small, 0.001) : v)));
  });
  state.flares = flares;
  if (gone > 0) {
    const rest = 1 - smooth(0, 0.8, gone);
    state.sheets = (state.sheets ?? []).map((sheet) => ({ ...sheet, force: sheet.force * rest }));
  }
  return state;
}

/** Wohin die Kamera sieht: auf die Mitte dessen, was geschieht, mit der Station im Rücken */
function viewOf(scene, state, s) {
  const { far: [a, b], side, el, share, tilt = 0 } = scene.aim, p = state.spot ?? state.hero?.matrix.slice(12, 15) ?? state.gate?.p ?? state.frame?.middle;
  if (!p) return scene.rest ? { ...scene.rest, spot: scene.rest.at } : undefined; // undefined: Die Kamera wartet, wo sie ist
  return { az: Math.atan2(p[0], p[2]) + side, el: el + tilt * Math.asin(p[1] / Math.hypot(...p)), at: times([...p], share), far: a + (b - a) * smooth(0, scene.led, s), spot: [...p] };
}

// --- Abspielen ---------------------------------------------------------------------------------------------------------------------
let playing = null, next = null, turns = 0;

export const daily = () => look().scenes && Boolean(app.stage?.visit) && !document.hidden;

/** Spielt eine Szene, sobald Platz ist. what: worum es geht (siehe SCENES), busy: Sie dauert, solange das gilt. quiet: schon länger im Gange, ohne Hinweis. */
export async function play(id, { what = null, busy = () => false, quiet = false } = {}) {
  if (!daily()) return false;
  if (playing && !playing.waits) {
    if (!quiet) next = [id, { what, busy, quiet }]; // die jüngste gilt
    return false;
  }
  const turn = ++turns, { stage } = app, scene = SCENES[id];
  let story;
  try {
    story = await scene.load(what);
  } catch {
    return false; // die Szene ist nur Beiwerk: Ohne sie fehlt nichts
  }
  if (turn !== turns || !daily() || app.stage !== stage) return false;
  endScene();
  return begin(id, scene, story, { what, busy, quiet, stage });
}

function begin(id, scene, story, { what, busy, quiet, stage }) {
  const long = scene.acts.reduce((sum, [d]) => sum + d, 0), skipped = quiet ? scene.acts.findIndex((act) => act[3]) : 0;
  let s = scene.acts.slice(0, Math.max(0, skipped)).reduce((sum, [d]) => sum + d, 0), waited = 0, sound = !quiet && look().sound ? createSound() : null, seen = 0;
  const line = quiet ? null : h('div', { id: 'szene', role: 'status' }, h('span', scene.says(what)), h('a', { href: `#/ereignis/${id}` }, 'Ansehen'));
  const me = {
    id, waits: false,
    make: (tools) => story.make(tools),
    /** Eine Runde weiter. null: Die Szene ist vorbei. view: wohin die Kamera sehen möchte, solange niemand sie führt */
    step(dt) {
      s += dt;
      seen += dt;
      const on = busy(), now = clockOf(scene, s, on, waited);
      if (!now || !daily()) return null;
      if (now.waiting) waited = now.more - scene.acts.find((act) => act[3])[0] + SHRINK;
      me.waits = now.more > 0;
      story.set(now.t, now.more);
      const state = dress(scene, story.now(), s, long + waited, now.cut);
      if (seen > TOLD) line?.classList.remove('da');
      if (seen > HEARD) hush();
      return { view: !quiet && seen < scene.led ? viewOf(scene, state, s) : null, still: false };
    },
    drawn(eye) { sound?.follow(story.now(), eye, false); },
    ended() {
      hush();
      line?.remove();
      if (playing === me) playing = null;
      if (!next) return;
      const [then, options] = next;
      next = null;
      play(then, options);
    },
  };
  const hush = () => { sound?.end(); sound = null; };
  if (!stage.visit(me)) {
    hush();
    return false;
  }
  playing = me;
  if (line) {
    document.body.append(line);
    line.getBoundingClientRect(); // erst hinstellen, dann einblenden
    line.classList.add('da');
  }
  return true;
}

export function endScene() {
  if (playing) app.stage.visit?.(null);
}

// --- Auslöser ------------------------------------------------------------------------------------------------------------------------
const seenRuns = new Set();
let running = [];

/** Läufe im offenen Brain (aus dem Takt). known: Diese liefen schon beim Start der App */
export function followRuns(runs, known = false) {
  running = runs.map((run) => run.id);
  for (const run of runs) {
    const fresh = !seenRuns.has(run.id) && !known;
    seenRuns.add(run.id);
    if (fresh && run.kind === 'eingang') play('wurmloch');
    if (run.kind === 'pflege' && !playing) play('wartungstrupp', { busy: () => running.includes(run.id), quiet: !fresh });
  }
}

const known = new Map(); // je Brain: wie die Regeln zuletzt lauteten

/** Was sich an den Regeln geändert hat: [{ field: 0 bis 11, kind: 'neu', 'anders' oder 'weg' }]. before, after: Antworten von /rules */
export function changedRules(before, after) {
  const textOf = ({ rules, shield }, i) => { const f = shield.fields[i]; return !f.there ? null : f.rule === null ? '' : rules[f.rule].text; };
  const fields = after.shield.fields.flatMap((_, field) => {
    const a = textOf(before, field), b = textOf(after, field);
    return a === b ? [] : [{ field, kind: a === null ? 'neu' : b === null ? 'weg' : 'anders' }];
  });
  const own = ({ rules, shield }) => shield.extra.map((i) => rules[i].text), [old, now] = [own(before), own(after)];
  const fresh = now.filter((text) => !old.includes(text)), lost = old.filter((text) => !now.includes(text)), hosts = after.shield.fields.flatMap((f, i) => (f.there ? [i] : []));
  if ((fresh.length || lost.length) && hosts.length) { // eigene Regeln verstärken ein vorhandenes Feld
    const field = hosts.includes(10) ? 10 : hosts[0];
    if (!fields.some((f) => f.field === field)) fields.push({ field, kind: 'anders', own: fresh.length > lost.length ? 'neu' : fresh.length < lost.length ? 'weg' : 'anders' });
  }
  return fields;
}

export function tellRules(changes, titles) {
  const word = { neu: 'ist dazugekommen', anders: 'ist neu geschmiedet', weg: 'fehlt jetzt' };
  if (changes.length > 1) return `${COUNT[changes.length]} Felder im Schild haben sich geändert.`;
  const [{ field, kind, own }] = changes;
  return own ? `Eine eigene Regel ${word[own]}.` : `„${titles[field].replace(/[.!]$/, '')}“ ${word[kind]}.`;
}

/** Vergleicht die Regeln mit dem letzten Mal. Der erste Blick auf ein Brain merkt sie nur. */
export function followRules(answer) {
  const key = `${app.vault.id}/${app.brain.id}`, before = known.get(key);
  if (!answer.file || !answer.shield) return known.delete(key);
  known.set(key, answer);
  if (!before) return null;
  const kinds = changedRules(before, answer), titles = answer.shield.fields.map((f) => f.title);
  return kinds.length ? play('wuerfel', { what: { rules: answer.shield.fields.map((f) => f.there), kinds, text: tellRules(kinds, titles) } }) : null;
}

let asked = -Infinity;
/** Sind neue Skills oder MCP-Server dazugekommen, seit die App zuletzt nachgesehen hat? Höchstens alle fünf Minuten. */
export async function followTools(now = performance.now()) {
  if (isDevice() || !app.vault || now - asked < 300000) return;
  asked = now;
  const { vault } = app, { id } = app.info.ki, seen = id === 'claude' ? 'gesehen' : `gesehen:${id}`; // jede KI hat ihre eigenen
  let list;
  try {
    list = await get(`/api/skills?v=${encodeURIComponent(vault.id)}&ki=${id}`);
  } catch {
    return;
  }
  const nameOf = (s) => `${s.kind}:${s.name}`, before = app.info.state.tools?.[vault.id], names = [seen, ...new Set(list.map(nameOf))]; // auch ohne Skills steht etwas da: Dann fällt der erste auf
  if (before && names.length === before.length && names.every((n) => before.includes(n))) return;
  remember({ tools: { [vault.id]: names } }).catch((error) => notify(error.message));
  if (!before?.includes(seen) || app.vault !== vault) return;
  for (const [kind, scene] of [['skill', 'fachleute'], ['mcp', 'warpkanal']]) {
    const fresh = [...new Map(list.filter((s) => s.kind === kind && !before.includes(nameOf(s))).map((s) => [s.name, s])).values()];
    if (fresh.length) await play(scene, { what: fresh });
  }
}
