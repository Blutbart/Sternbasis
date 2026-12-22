// In der offenen Seite suchen (⌘F). Die Treffer sind nur in der Anzeige markiert, an der Datei ändert sich nichts.
import { $, $$, button, h, notify, plural } from './basis.js';

const TEXTS = '#tafel .lesen'; // Seite, Antwort oder ein Kapitel der Hilfe
let hits = [], at = -1; // je Treffer seine Markierungen, mehrere, wenn er über einen Verweis reicht

/** Wonach gesucht wird: erst der ganze Ausdruck, sonst jedes Wort für sich. */
export function patterns(words) {
  const parts = words.trim().split(/\s+/).filter(Boolean).map((word) => word.replace(/[\^$\\.*+?()[\]{}|/]/g, '\\$&'));
  if (!parts.length) return [];
  return [new RegExp(parts.join('\\s+'), 'giu'), ...(parts.length > 1 ? [new RegExp(parts.join('|'), 'giu')] : [])];
}

function clear() {
  for (const mark of hits.flat()) {
    const { parentNode } = mark;
    if (!parentNode) continue;
    mark.replaceWith(...mark.childNodes);
    parentNode.normalize();
  }
  hits = [];
  at = -1;
}

function markAll(pattern) {
  for (const text of $$(TEXTS)) {
    const walker = document.createTreeWalker(text, NodeFilter.SHOW_TEXT), nodes = [];
    let all = '';
    while (walker.nextNode()) {
      nodes.push({ node: walker.currentNode, start: all.length });
      all += walker.currentNode.data;
    }
    const found = [...all.matchAll(pattern)].reverse().map(({ index, 0: { length } }) => { // von hinten, damit die Stellen davor stimmen
      while (nodes.at(-1).start >= index + length) nodes.pop();
      const marks = [];
      for (let i = nodes.length - 1; i >= 0 && nodes[i].start + nodes[i].node.length > index; i--) {
        const { node, start } = nodes[i], hit = node.splitText(Math.max(0, index - start)), mark = h('mark.fund');
        hit.splitText(Math.min(hit.length, index + length - Math.max(start, index)));
        hit.replaceWith(mark);
        mark.append(hit);
        marks.unshift(mark);
      }
      return marks;
    });
    hits.push(...found.reverse());
  }
}

/** Öffnet das Suchfeld über dem Text, auf Wunsch gleich mit einem Suchwort. jump: gleich zur ersten Stelle blättern. */
export function openFind(words = '', { jump = true } = {}) {
  const home = $('#tafel .oben');
  if (!home || !$(TEXTS)) return notify('Öffne zuerst eine Seite. Dann kannst du darin suchen.');
  $('.finden', home)?.remove();
  const count = h('span', { role: 'status' });
  const field = h('input', { type: 'text', placeholder: 'In der Seite suchen', 'aria-label': 'In der Seite suchen', autocomplete: 'off', spellcheck: 'false', value: words });

  function step(by) {
    if (hits.some(([mark]) => !mark.isConnected)) return search(); // der Text wurde neu geladen
    if (!hits.length) return null;
    const turn = (on) => hits[at]?.forEach((mark) => mark.classList.toggle('hier', on));
    turn(false);
    at = at < 0 && by < 0 ? hits.length - 1 : (at + by + hits.length) % hits.length;
    turn(true);
    hits[at][0].scrollIntoView({ block: 'center' });
    count.textContent = `${at + 1} von ${hits.length}`;
    return null;
  }

  function search() {
    mark();
    return step(1);
  }

  function mark() {
    clear();
    for (const pattern of patterns(field.value)) {
      markAll(pattern);
      if (hits.length) break;
    }
    count.textContent = !field.value.trim() ? '' : hits.length ? plural(hits.length, 'Stelle', 'Stellen') : 'Nicht gefunden';
  }

  function close() {
    clear();
    bar.remove();
    $('#tafel').focus({ preventScroll: true });
  }

  const bar = h('div.finden', { role: 'search' }, field, count, button('Zurück', () => step(-1), { kind: 'text' }), button('Weiter', () => step(1), { kind: 'text' }), button('Fertig', close, { kind: 'text' }));
  field.addEventListener('input', search);
  bar.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      e.preventDefault(); // schließt nur die Suche, nicht die Seite
      close();
    } else if (e.key === 'Enter' && e.target === field && !e.isComposing) {
      e.preventDefault();
      step(e.shiftKey ? -1 : 1);
    }
  });
  home.prepend(bar);
  if (!words) field.focus({ preventScroll: true });
  else if (jump) search();
  else mark();
  return null;
}
