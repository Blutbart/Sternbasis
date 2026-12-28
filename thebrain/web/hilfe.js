// Hilfe: Übersicht mit Suche, dazu jedes Kapitel als eigene Seite. Der Text steht nur einmal, in hilfe.html.
import { $, $$, h, show } from './basis.js';
import { openFind } from './finden.js';
import { ai, app, go, isDevice, named } from './zustand.js';

let book = null; // { ai: wer im Brain arbeitet und wer Fragen beantwortet, chapters: [{ name, title, line, text, section }], end }

async function load() {
  const response = await fetch('/static/hilfe.html').catch(() => null);
  const article = response?.ok && $('article.manual', new DOMParser().parseFromString(await response.text(), 'text/html'));
  if (!article) throw new Error('Die Hilfe konnte nicht geladen werden.');
  name(article);
  const chapters = $$('.m-toc li', article).map((entry) => {
    const link = $('a', entry), id = link.getAttribute('href').slice(1), section = $(`#${id}`, article);
    const text = $$('h3, p, li, dt, dd, th, td, summary', section).map((part) => part.textContent.replace(/\s+/g, ' ').trim()).join(' ');
    return { name: id.slice(2), title: link.textContent, line: $('span', entry).textContent, text, section };
  });
  return { ai: both(), chapters, end: $('.m-fuss', article).textContent.trim() };
}

const both = () => `${ai()} ${ai('ask')}`;

/** Im Text steht „Claude“, gelesen wird der Name der gewählten KI. Was nur für eine der beiden gilt, trägt data-fest oder nennt beide.
 *  In data-fragen geht es um Fragen an das Brain, dafür kann eine andere KI eingestellt sein. */
function name(part, use) {
  for (const inside of part.childNodes) {
    if (inside.nodeType === Node.TEXT_NODE) {
      if (!inside.data.includes('ChatGPT')) inside.data = named(inside.data, use);
    } else if (inside.nodeType === Node.ELEMENT_NODE && !inside.matches('[data-fest]')) name(inside, inside.matches('[data-fragen]') ? 'ask' : use);
  }
}

/** Kapitel, in denen alle Wörter vorkommen. extract: [davor, Fundstelle, danach], bei einem Treffer im Titel null. */
export function found(chapters, words) {
  const parts = words.toLowerCase().split(/\s+/).filter(Boolean), phrase = parts.join(' ');
  const hits = chapters.filter((c) => parts.every((part) => `${c.title} ${c.line} ${c.text}`.toLowerCase().includes(part))).map((chapter) => {
    const text = chapter.text.toLowerCase(), word = chapter.title.toLowerCase().includes(phrase) ? null : [phrase, ...parts].find((part) => text.includes(part));
    return { chapter, extract: word ? cut(chapter.text, text.indexOf(word), word.length) : null };
  });
  return [...hits.filter((hit) => !hit.extract), ...hits.filter((hit) => hit.extract)];
}

function cut(text, at, length) {
  const end = at + length;
  return [at > 60 ? `… ${text.slice(text.indexOf(' ', at - 60) + 1, at)}` : text.slice(0, at), text.slice(at, end),
    text.length - end > 90 ? `${text.slice(end, text.lastIndexOf(' ', end + 90))} …` : text.slice(end)];
}

/** #/hilfe zeigt die Übersicht, #/hilfe/<Name> das Kapitel mit diesem Namen oder dieser Zwischenüberschrift. */
export async function openHelp(room, { rest, query, alive }) {
  if (book?.ai !== both()) book = await load();
  if (!alive()) return null;
  app.stage.look('home');
  const heading = rest && `#${CSS.escape(`m-${rest}`)}`, at = heading ? book.chapters.findIndex(({ section }) => section.matches(heading) || $(heading, section)) : -1;
  if (at < 0) overview(room, query.get('q') ?? '');
  else chapter(room, book.chapters[at], book.chapters[at + 1], $(heading, book.chapters[at].section) && heading, query.get('f'));
  return {};
}

function overview(room, start) {
  const field = h('input.eingabe', { type: 'text', value: start, placeholder: 'In der Hilfe suchen', 'aria-label': 'In der Hilfe suchen', autocomplete: 'off', spellcheck: 'false' });
  const list = h('ul.liste'), nothing = h('p.leise', { role: 'status' });

  function draw() {
    const words = field.value.trim(), wanted = encodeURIComponent(words), hits = found(book.chapters, words);
    history.replaceState(history.state, '', words ? `#/hilfe?q=${wanted}` : '#/hilfe');
    nothing.textContent = hits.length ? '' : 'Dazu steht nichts in der Hilfe.';
    show(list, hits.map(({ chapter: { name, title, line }, extract }) => h('li', h('a.treffer', { href: `#/hilfe/${name}${extract ? `?f=${wanted}` : ''}` }, h('b', title),
      h('p', extract ? [extract[0], h('mark', extract[1]), extract[2]] : line)))));
  }

  field.addEventListener('input', draw);
  field.addEventListener('keydown', (e) => {
    const first = $('a', list);
    if (!first || e.isComposing) return;
    if (e.key === 'Enter' && field.value.trim()) go(first.getAttribute('href'));
    else if (e.key === 'ArrowDown') {
      e.preventDefault();
      first.focus();
    }
  });
  show(room, h('h1', 'Hilfe'), field, nothing, list, h('p.leise.fuss', book.end));
  draw();
}

function chapter(room, { title, section }, next, heading, words) {
  const text = h('div.lesen', [...document.importNode(section, true).children].slice(1)); // ohne den Titel
  for (const old of $$('h3', text)) old.replaceWith(h('h2', { id: old.id || null }, ...old.childNodes)); // hier steht der Titel des Kapitels eine Stufe höher
  for (const link of $$('a[href^="#m-"]', text)) link.setAttribute('href', `#/hilfe/${link.getAttribute('href').slice(3)}`);
  if (!isDevice()) for (const place of $$('[data-ort]', text)) place.replaceWith(h('a', { href: place.dataset.ort }, ...place.childNodes));
  show(room, h('a.weg', { href: '#/hilfe' }, 'Alle Kapitel'), h('h1', title), text, next && h('div.reihe.ende', h('a.knopf.still', { href: `#/hilfe/${next.name}` }, `Weiter: ${next.title}`)));
  if (words?.trim()) openFind(words);
  else if (heading) requestAnimationFrame(() => $(heading, text).scrollIntoView({ block: 'start' }));
}
