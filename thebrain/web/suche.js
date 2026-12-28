// Suche: Treffer als Liste, auf der Station leuchten die Seiten auf. Darunter lässt sich dieselbe Eingabe als Frage stellen.
import { $$, ago, get, h, notify, plural, show } from './basis.js';
import { dot, pageRow } from './bereich.js';
import { randomPage } from './app.js';
import { areaColor } from './farben.js';
import { ai, app, foundHref, go, inBrain, originalHref, pages, remembered } from './zustand.js';

const KINDS = { core: 'Kern', source: 'Quelle', archive: 'Archiv', original: 'Original', file: 'Original', pdf: 'PDF', image: 'Bild', other: 'Außerhalb' };

export async function openSearch(room, { query, alive }) {
  const field = h('input.suchfeld', { type: 'text', placeholder: 'Wonach suchst du?', autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', enterkeyhint: 'search', 'aria-label': 'Suchen', value: query.get('q') ?? '' });
  const count = h('p.leise', { role: 'status' }), list = h('div.ergebnisse');
  let timer = 0, newest = 0;

  const known = (id) => app.scene.byId.get(id) ?? app.scene.archive.find((page) => page.id === id);
  const section = (title, rows) => rows.length > 0 && [h('h2', title), h('ul.liste', rows)];

  function empty() {
    const named = (list) => remembered(list).map(known).filter(Boolean).slice(0, 8);
    const fresh = [...pages()].sort((a, b) => b.updated - a.updated).slice(0, 6);
    count.textContent = 'Passende Seiten leuchten auf der Station auf.';
    show(list, section('Gemerkt', named('favorites').map((p) => pageRow(p))), section('Zuletzt gelesen', named('recent').map((p) => pageRow(p))),
      section('Zuletzt gepflegt', fresh.map((p) => pageRow(p, ago(p.updated)))),
      fresh.length > 0 && h('ul.liste.befehle', h('li', h('button', { type: 'button', onclick: randomPage }, 'Zufällige Seite öffnen'))));
    app.stage.look('points', { points: null });
  }

  function hit(found) {
    const point = found.id ? app.scene.byId.get(found.id) : null, area = point?.kind === 'page' ? app.scene.areas[point.area] : null;
    const where = area ? [dot(areaColor(area.color)), area.name] : `${KINDS[found.kind] ?? ''}${found.page ? `, Seite ${found.page}` : ''}`;
    const snippet = h('p');
    snippet.innerHTML = found.snippet; // vom Kern maskiert, nur die Treffer sind markiert
    const words = found.wort ?? (found.snippet.includes('<mark>') ? field.value.trim() : ''); // die Seite zeigt gleich die Stelle
    return h('li', h('a.treffer', { href: found.path ? originalHref(found.path) : foundHref(found.id, words), 'data-note': found.id || null }, h('b', found.title), h('span', where), found.snippet && snippet));
  }

  async function search() {
    const words = field.value.trim(), turn = ++newest;
    history.replaceState(history.state, '', words ? `#/suche?q=${encodeURIComponent(words)}` : '#/suche');
    if (!words) return empty();
    let found;
    try {
      found = await get(inBrain('search', { q: words }));
    } catch (error) {
      return alive() && notify(error.message);
    }
    if (!alive() || turn !== newest) return null;
    count.textContent = !found.length ? 'Nichts gefunden.'
      : found[0].nah ? 'Keine Seite enthält alle Wörter. Das kommt am nächsten:' : plural(found.length, 'Treffer', 'Treffer');
    show(list, h('ul.liste', found.map(hit)),
      h('ul.liste.befehle', h('li', h('a', { href: `#/fragen?q=${encodeURIComponent(words)}` }, `${ai('ask')} fragen: `, h('q', words)))));
    app.stage.look('points', { points: found.map((f) => app.scene.byId.get(f.id)).filter(Boolean) });
    return null;
  }

  field.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(search, 120);
  });
  field.addEventListener('keydown', async (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      $$('a, button', list)[0]?.focus();
    } else if (e.key === 'Enter' && !e.isComposing && field.value.trim()) {
      clearTimeout(timer);
      await search();
      const first = $$('a', list)[0];
      if (first && alive()) go(first.getAttribute('href'));
    }
  });
  list.addEventListener('keydown', (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const rows = $$('a, button', list), next = rows.indexOf(document.activeElement) + step;
    (next < 0 ? field : rows[Math.min(next, rows.length - 1)]).focus();
  });

  show(room, field, count, list);
  field.focus({ preventScroll: true });
  await search(); // erst mit den Treffern lässt sich dorthin blättern, wo man war
  return { changed: search, leave: () => clearTimeout(timer) };
}
