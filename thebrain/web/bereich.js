// Listen in der Tafel: ein Bereich, alle Seiten, Quellen, Originale und Archiv.
import { $$, ago, basename, button, h, notify, plural, post, show, today } from './basis.js';
import { areaColor } from './farben.js';
import { ai, app, busyAi, findPage, go, inVault, isBrain, isDevice, originalHref, pageHref, pages, runHref } from './zustand.js';

const ORDERS = [
  ['neu', 'Neueste', (a, b) => b.updated - a.updated],
  ['oft', 'Meist verknüpft', (a, b) => b.degree - a.degree],
  ['abc', 'A bis Z', () => 0],
];
let order = 'neu'; // gilt für alle Listen, bis die App schließt

export const dot = (color) => h('span.punkt', { color });
export const colorOf = (point) => {
  if (point.kind === 'page') return areaColor(app.scene.areas[point.area].color);
  return { core: 'var(--kern)', source: 'var(--quelle)', raw: 'var(--original)' }[point.kind];
};

/** Verweise im Text tragen die Farbe des Bereichs, zu dem sie führen. */
export function paintLinks(root) {
  for (const a of $$('a.wl[data-note]', root)) {
    const point = app.scene.byId.get(a.dataset.note);
    if (point) a.style.setProperty('--c', colorOf(point));
  }
}

/** Eine Zeile Markdown als Elemente: **fett**, `Code` und [[Verweise]]. */
export function rich(text) {
  return text.split(/(\*\*.+?\*\*|`[^`]+`|\[\[[^\]]+\]\])/).map((part) => {
    if (/^\*\*.+\*\*$/.test(part)) return h('b', rich(part.slice(2, -2)));
    if (/^`[^`]+`$/.test(part)) return h('code', part.slice(1, -1));
    if (!part.startsWith('[[')) return part;
    const [target, label] = part.slice(2, -2).split('|'), page = findPage(target.split('#')[0]);
    const name = label ?? page?.title ?? basename(target);
    return page ? h('a', { href: pageHref(page.id), 'data-note': page.id }, name) : name;
  });
}

/** Eine Zeile, die zu einer Seite führt. Zeigt die Maus darauf, zeigt die Station ihren Platz. */
export const pageRow = (page, right) => h('li', h('a.zeile', { href: pageHref(page.id), 'data-note': page.id }, h('b', page.title), right && h('span', right)));

/** #/bereich/<Schlüssel> und #/alle */
export function openArea(room, { name, rest: key }) {
  const find = () => (name === 'alle' ? null : app.scene.areas.find((a) => a.key === key));
  if (name !== 'alle' && !find()) return go('#/');

  function draw() {
    const area = find(), list = [...(area?.pages ?? pages())].sort((a, b) => a.title.localeCompare(b.title, 'de'));
    list.sort(ORDERS.find(([k]) => k === order)[2]);
    const fresh = list.filter((p) => p.updated > today() - 7).length;
    show(room, h('h1', area && dot(areaColor(area.color)), area?.name ?? 'Alle Seiten'),
      h('p.leise', list.length ? `${plural(list.length, 'Seite', 'Seiten')}, ${fresh ? `${fresh} davon in den letzten sieben Tagen gepflegt` : 'in den letzten sieben Tagen unverändert'}.` : 'Noch keine Seiten.'),
      h('div.auswahl', { role: 'group', 'aria-label': 'Reihenfolge' }, ORDERS.map(([k, label]) => h('button', { type: 'button', 'aria-pressed': String(order === k),
        onclick: () => {
          order = k;
          draw();
        } }, label))),
      h('ul.liste', list.map((p) => pageRow(p, order === 'oft' ? plural(p.degree, 'Verweis', 'Verweise') : ago(p.updated)))));
  }

  const point = () => {
    const area = find();
    app.stage.look(area ? 'area' : 'home', area?.index);
  };
  draw();
  point();
  return { changed() {
    if (name !== 'alle' && !find()) return go('#/');
    draw();
    point();
  } };
}

const SHELVES = {
  quellen: { title: 'Quellen', text: `Zu jedem Original schreibt ${ai()} eine kurze Seite: was drinsteht und wo es im Brain verwendet wird.`, empty: `Noch keine Quellen. Sie entstehen, wenn ${ai()} etwas Neues einarbeitet.` },
  originale: { title: 'Originale', text: 'Alles, was du hineingegeben hast. Diese Dateien werden nie verändert.', empty: `Noch keine Originale. Gib etwas hinein, dann arbeitet ${ai()} es ein.` },
  archiv: { title: 'Archiv', text: 'Was erledigt ist, liegt hier. Gelöscht wird nichts.', empty: 'Das Archiv ist leer.' },
};

/** #/quellen, #/originale, #/archiv */
export function openShelf(room, { name }) {
  const shelf = SHELVES[name];
  let shown = 200;

  function rows() {
    const { scene } = app;
    if (name === 'archiv') return scene.archive.map((page) => pageRow(page));
    if (name === 'quellen') return scene.sources.map((page) => pageRow(page, plural(page.degree, 'Verweis', 'Verweise')));
    const list = [...scene.originals].sort((a, b) => scene.loose.has(b.id) - scene.loose.has(a.id) || a.title.localeCompare(b.title, 'de'));
    return list.map(({ id }) => h('li', h('a.zeile', { href: originalHref(id) }, h('b', basename(id)), h('span', scene.loose.has(id) ? 'noch nicht eingearbeitet' : ''))));
  }

  function draw() {
    const all = rows(), { scene } = app, open = name === 'originale' && isBrain() && !isDevice() ? scene.loose.size : 0;
    show(room, h('h1', shelf.title), h('p', all.length ? shelf.text : shelf.empty),
      open > 0 && h('div.hinweis', h('p', open === 1 ? 'Ein Original steht noch auf keiner Seite.' : `${open} Originale stehen noch auf keiner Seite.`), button('Jetzt einarbeiten', workOn)),
      h('ul.liste', all.slice(0, shown)),
      all.length > shown && button(`${plural(all.length - shown, 'weitere', 'weitere')} zeigen`, () => {
        shown += 500;
        draw();
      }, { kind: 'still' }),
      name === 'originale' && scene.originalCount > scene.originals.length && h('p.leise', `Auf der Station siehst du die ersten ${scene.originals.length} von ${plural(scene.originalCount, 'Datei', 'Dateien')}.`));
  }

  draw();
  app.stage.look('points', { points: name === 'quellen' ? app.scene.sources : name === 'originale' ? app.scene.originals.slice(0, 400) : null, glass: 0.7 });
  return { changed: draw };
}

/** Die KI arbeitet Neues ein. Arbeitet sie gerade an etwas anderem, wartet der Auftrag. */
export async function workOn() {
  const { run, wartet } = await post(inVault('inbox/work'), { brain: app.brain.id });
  if (run) go(runHref(run.id));
  else notify(wartet ? `${busyAi()} arbeitet gerade. Das Neue kommt gleich danach dran.` : 'Es ist schon alles eingearbeitet.');
}
