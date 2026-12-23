// Die Liste statt des Gehirns: ein Register wie im Buch. Sie versteht dieselben Aufrufe wie die Bühne (buehne.js).
import { $, h, plural, show } from './basis.js';
import { dot } from './bereich.js';
import { areaColor } from './farben.js';
import { areaHref, pageHref } from './zustand.js';

export function createList() {
  const box = $('#liste');
  let scene = null, rows = new Map(); // Punkt → Zeile

  function row(point) {
    const node = h('a', { href: pageHref(point.id) }, point.title);
    rows.set(point, node);
    return h('li', node);
  }

  const group = (title, href, color, points) => points.length > 0 && h('section', h('h2', h('a', { href }, dot(color), title)), h('ul', points.map(row)));

  function draw() {
    rows = new Map();
    const byTitle = (points) => [...points].sort((a, b) => a.title.localeCompare(b.title, 'de'));
    show(box, h('div.register', scene.core.length > 0 && h('section', h('h2', dot('var(--kern)'), 'Kern'), h('ul', scene.core.map(row))),
      scene.areas.map((area) => group(area.name, areaHref(area.key), areaColor(area.color), byTitle(area.pages))),
      group('Quellen', '#/quellen', 'var(--quelle)', byTitle(scene.sources)),
      (scene.originals.length > 0 || scene.archive.length > 0) && h('section', h('h2', 'Außerdem'), h('ul',
        scene.originals.length > 0 && h('li', h('a', { href: '#/originale' }, plural(scene.originalCount, 'Original', 'Originale'))),
        scene.archive.length > 0 && h('li', h('a', { href: '#/archiv' }, plural(scene.archive.length, 'Seite im Archiv', 'Seiten im Archiv')))))));
  }

  function mark(name, points) {
    const wanted = new Set(points);
    for (const [point, node] of rows) node.classList.toggle(name, wanted.has(point));
  }

  const nothing = () => {};
  return {
    setContent(next) {
      scene = next;
      if (scene) draw();
    },
    look(name, what) {
      const points = name === 'page' ? [what] : name === 'points' ? what.points ?? [] : [];
      mark('stark', points);
      if (name === 'page') rows.get(what)?.scrollIntoView({ block: 'nearest' });
      if (name === 'area') rows.get(scene.areas[what]?.pages[0])?.closest('section').scrollIntoView({ block: 'nearest' });
    },
    setDay(day) {
      for (const [point, node] of rows) node.parentElement.hidden = day !== null && point.born > day;
    },
    pointTo: (point) => mark('gezeigt', point ? [point] : []),
    setWork: (on, points = []) => mark('neu', points),
    preview: nothing, setGlass: nothing, setNames: nothing, setMotion: nothing, setTheme: nothing, setSkin: nothing, panelMoved: nothing,
  };
}
