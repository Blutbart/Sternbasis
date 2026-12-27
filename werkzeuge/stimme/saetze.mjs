// Sammelt jeden Satz, den der Lotse sagen kann: alle Teile der Reise, alle Ereignisse, und dort jede Fassung, die von deinem Brain und deiner KI abhängt.
// Aufruf: node werkzeuge/stimme/saetze.mjs [Ordner der Oberfläche]   Ausgabe: JSON, je Satz { id, text, platz (Sekunden im Bild), ort },
// dazu sprich, wenn die Stimme etwas anders geschrieben braucht, damit sie es richtig ausspricht. Fassungen mit Zahlen und die mit ChatGPT stehen am Ende.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { gunzipSync } from 'node:zlib';

globalThis.window ??= globalThis;
globalThis.addEventListener ??= () => {};
const source = resolve(dirname(fileURLToPath(import.meta.url)), '../../thebrain/web'), web = resolve(process.argv[2] ?? source), shapes = process.argv[3] ?? `${web}/sternenbasis`;
const load = (name) => import(pathToFileURL(`${web}/${name}`)), read = (name) => readFileSync(`${shapes}/${name}`);

const { stationShape, unpackStation } = await load('stationsbau.js'), { PARTS } = await load('reise.js'), { loadArrival } = await load('wurmloch.js'), { fitRules, TITLES } = await load('angriff.js');
const { loadCrew } = await load('wartung.js'), { loadBoats } = await load('beiboot.js'), { loadChannels } = await load('warpkanal.js'), { loadExperts } = await load('fachleute.js'), { app } = await load('zustand.js');
const shape = stationShape(unpackStation(JSON.parse(read('station.json')), new Uint8Array(gunzipSync(read('station.bin.gz'))).buffer), () => () => 0.5);
const upTo = (n) => Array.from({ length: n + 1 }, (_, i) => i), many = (n, one) => Array.from({ length: n }, (_, i) => one(i)), found = new Map();
const add = (ort, lines) => lines.forEach(([from, to, text, aloud = text]) => {
  const old = found.get(aloud);
  if (!old || to - from < old.platz) found.set(aloud, { id: createHash('sha256').update(aloud).digest('hex').slice(0, 10), text: aloud, platz: +(to - from).toFixed(2), ort: old?.ort ?? ort });
});

for (const name of ['Claude', 'ChatGPT']) {
  app.info = { ki: { name } };
  collect();
}

function collect() {
  for (const [name, part] of Object.entries(PARTS)) add(name, part.lines);

  // Wurmloch: noch leer, ein Original mit Quellenseite, eines mit einer einzigen Seite, eines mit mehreren
  const point = (kind, id, spot) => ({ kind, id, title: id, ...spot, look: shape.look(spot.p, spot.n) }), link = (a, b) => ({ a, b, path: shape.route({ a, b }, a.p, b.p, () => 0.5) });
  const pages = [7, 900, 2101].map((n) => point('page', `s${n}`, shape.seat(n))), quelle = point('source', 'q', shape.source(3)), raw = point('raw', 'a.pdf', shape.original('a.pdf', 1));
  for (const scene of [{ links: [link(raw, quelle), ...pages.map((p) => link(p, quelle))], inner: 3 }, null, { links: [link(raw, pages[0])], inner: 0 }, { links: pages.map((p) => link(raw, p)), inner: 0 }]) add('wurmloch', loadArrival(scene, shape).lines);

  // Würfelschiff: jede Zahl fehlender und eigener Regeln, und Regeln, in denen anderes steht
  const rules = (there, text = 'Archiv, Original, ungeprüft') => TITLES.map((title, i) => ({ nr: i + 1, title, text, there: there(i + 1) })), all = () => true, extra = (n) => many(n, (i) => ({ nr: 13 + i, title: 'Eigene', text: '' }));
  for (const n of upTo(13)) add('wuerfel', fitRules(rules(all), extra(n)).lines);
  for (const n of upTo(12)) for (const last of [false, true]) add('wuerfel', fitRules(rules((nr) => (last ? nr <= 12 - n : nr > n)), extra(1)).lines);
  add('wuerfel', fitRules(rules(all, 'Anderes')).lines);

  for (const an of [true, false]) add('wartungstrupp', loadCrew(null, shape, { plan: { an }, corrections: 0, findings: {}, questions: [] }).lines);
  const named = (n) => many(n, (i) => ({ name: `n${i}`, origin: '', desc: '' }));
  for (const list of [null, ...upTo(13).map(named)]) add('warpkanal', loadChannels(list, shape).lines);
  for (const list of [null, ...upTo(13).map(named)]) add('fachleute', loadExperts(list, shape).lines);
  const stock = (n, keep = 10) => ({ keep, backups: many(n, (i) => ({ id: `b${i}`, created: '2030-01-06T20:05:00', reason: 'von Hand', count: 1 })) });
  for (const ort of ['mac', 'nas']) {
    app.info = { ...app.info, ort };
    for (const list of [null, ...upTo(11).map((n) => stock(n)), stock(3, 5)]) add('beiboot', loadBoats(null, shape, list).lines);
  }
}

const SPELLED = [['MCP', 'M-C-P'], ['PDFs', 'P-D-Effs'], ['letzten 10', 'letzten zehn'], ['„ungeprüft“', 'ungeprüft']], NUMBER = '(eine|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf)';
const counted = new RegExp(`durch ${NUMBER} |von zwölf Feldern|^Du hast ${NUMBER} (Skills|Verbindungen)|Sicherungen liegen hier`), list = [...found.values()].map((line) => {
  const sprich = SPELLED.reduce((text, [from, to]) => text.replaceAll(from, to), line.text);
  return sprich === line.text ? line : { ...line, sprich };
});
const last = (line) => (line.text.includes('ChatGPT') ? 2 : counted.test(line.text) ? 1 : 0);
process.stdout.write(`${JSON.stringify(list.sort((a, b) => last(a) - last(b)), null, 1)}\n`);
