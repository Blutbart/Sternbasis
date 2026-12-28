// Eine Seite lesen: Text, Quellen, Verweise und Korrekturen. Dazu die Ansicht eines Originals.
import { $, $$, ApiError, ago, api, basename, button, busy, copy, diffView, get, h, icon, longDate, notify, plural, post, redraw, show } from './basis.js';
import { colorOf, dot, paintLinks, workOn } from './bereich.js';
import { openMenu } from './app.js';
import { openFind, patterns } from './finden.js';
import { ai, app, areaHref, draft, fileUrl, go, inVault, isDevice, nameOf, offer, originalHref, pageHref, remember, remembered, toggle } from './zustand.js';

const IMAGES = /\.(png|jpe?g|gif|webp|avif|heic)$/i;
const HOMES = { core: ['#/', 'Kern des Brains', 'var(--kern)'], source: ['#/quellen', 'Quellen', 'var(--quelle)'], archive: ['#/archiv', 'Archiv', 'var(--b-rest)'],
  original: ['#/originale', 'Originale', 'var(--original)'] };

export async function openPage(room, { rest: id, query, alive }) {
  let note = await get(inVault('note', { id }));
  if (!alive()) return null;
  const kept = draft(`seite/${id}`);
  let form = kept.form?.text?.trim() ? kept.form : null; // Eingabe einer Korrektur: { quote, line, line_end, text, fp: Stand der Seite dabei }
  let proposal = null; // Vorschlag der KI oder { job }, solange er entsteht
  let properties = false;
  const point = () => app.scene.byId.get(id) ?? app.scene.byPath.get(`${id}.md`) ?? null;
  const reading = h('div.lesen'), below = h('div');

  // --- Kopf -------------------------------------------------------------------------------------------------------------
  function head() {
    const page = point(), area = page?.kind === 'page' ? app.scene.areas[page.area] : null;
    const [href, label, color] = area ? [areaHref(area.key), area.name, colorOf(page)] : HOMES[note.kind] ?? ['#/', 'Außerhalb dieses Brains', 'var(--b-rest)'];
    const facts = [page?.born && page.born !== page.updated && `Angelegt am ${longDate(page.born)}`, page?.updated && `gepflegt ${ago(page.updated)}`, `${plural(note.minutes, 'Minute', 'Minuten')} Lesezeit`].filter(Boolean).join(', ');
    return [h('a.weg', { href }, dot(color), label),
      h('div.titel', h('h1', note.title), !isDevice() && starButton(), h('button.rund', { type: 'button', 'aria-label': 'Mehr zu dieser Seite', title: 'Mehr zu dieser Seite', onclick: (e) => openMenu(e.currentTarget, menuItems()) }, icon('more'))),
      h('p.leise', facts.charAt(0).toUpperCase() + facts.slice(1), '.'),
      note.cached && h('p.hinweis', 'Der Ordner ist gerade nicht verbunden. Du liest den Stand vom letzten Einlesen.'),
      note.warnings.length > 0 && h('p.hinweis', note.warnings.join(' ')),
      properties && h('dl.felder', note.properties.map(([key, value]) => [h('dt', key), h('dd', value)]))];
  }

  function starButton() {
    const on = remembered('favorites').includes(id), text = on ? 'Nicht mehr merken' : 'Merken';
    return h('button.rund.stern', { type: 'button', 'aria-pressed': String(on), 'aria-label': text, title: text, onclick: async (e) => {
      const button = e.currentTarget;
      await busy(button, async () => {
        notify((await toggle('favorites', id)) ? 'Gemerkt. Du findest die Seite in der Suche.' : 'Nicht mehr gemerkt.');
      });
      draw();
    } }, icon('star'));
  }

  function menuItems() {
    const marked = remembered('trash_marks').includes(id), mac = !isDevice(), own = note.kind === 'page' || note.kind === 'archive' || note.kind === 'other';
    return [
      mac && ['Kurzverweis kopieren', () => copy(note.wikilink, `${note.wikilink} ist kopiert.`)],
      ['Eigenschaften', () => {
        properties = !properties;
        draw();
      }, { on: properties }],
      mac && null,
      mac && ['Im Finder zeigen', () => post(inVault('reveal'), { id })],
      mac && ['In eigenem Programm öffnen', () => post(inVault('open'), { id })],
      mac && own && null,
      mac && own && ['Zum Löschen vormerken', async () => {
        notify((await toggle('trash_marks', id)) ? 'Vorgemerkt. Gelöscht wird erst, wenn du es unter Pflege bestätigst.' : 'Nicht mehr vorgemerkt.');
      }, { on: marked }],
    ];
  }

  // --- Quellen und Verweise -------------------------------------------------------------------------------------------------
  function sources() {
    const told = $$('h2, h3, h4', reading).some((x) => x.textContent.trim() === 'Quellen' && x.nextElementSibling); // stehen schon im Text
    if (told || !note.sources.length) return null;
    const one = (s) => {
      if (s.kind === 'note') return h('a', { href: pageHref(s.id), 'data-note': s.id }, dot('var(--quelle)'), s.text);
      if (s.kind === 'file') return h('a', { href: originalHref(s.path) }, dot('var(--original)'), basename(s.path));
      return h('span', { title: s.kind === 'missing' ? 'Diese Datei gibt es nicht (mehr).' : null, class: s.kind === 'missing' ? 'fehlt' : null }, s.kind === 'text' ? s.text : basename(s.text));
    };
    return [h('h2', 'Quellen'), h('div.faden', note.sources.map(one))];
  }

  /** Verbundene Seiten, die nicht ohnehin im Text stehen */
  function connected() {
    const seen = new Set([id, ...$$('[data-note]', reading).map((a) => a.dataset.note), ...note.sources.map((s) => s.id)]);
    const list = [...note.links, ...note.backlinks].filter((x) => !seen.has(x.id) && seen.add(x.id) && app.scene.byId.get(x.id)?.kind !== 'core');
    if (!list.length) return null;
    const color = (x) => (app.scene.byId.has(x.id) ? colorOf(app.scene.byId.get(x.id)) : 'var(--b-rest)');
    return [h('h2', 'Verbunden mit'), h('div.faden', list.map((x) => h('a', { href: pageHref(x.id), 'data-note': x.id }, dot(color(x)), x.title)))];
  }

  // --- Korrekturen ------------------------------------------------------------------------------------------------------------
  const take = (corrections) => {
    note = { ...note, corrections };
  };

  function corrections() {
    if (isDevice() || note.cached || note.kind === 'original') return null;
    const open = note.corrections.comments.filter((c) => c.status === 'offen');
    if (proposal) return proposalView();
    return h('section.korrektur', (open.length > 0 || form) && h('h2', open.length ? 'Offene Korrekturen' : 'Korrektur melden'),
      open.map((c) => h('div.eintrag', c.quote && h('blockquote', c.quote), h('p', c.text), h('div.reihe',
        button('Jetzt zeigen', () => propose([c.id]), { kind: 'still' }),
        button('Verwerfen', async () => {
          take(await api('PATCH', inVault(`corrections/${c.id}`), { id, fp: note.corrections.fp, status: 'verworfen' }));
          draw();
        }, { kind: 'text' })))),
      form ? formView() : h('div.reihe', button('Korrektur melden', () => report(null), { kind: 'still' })));
  }

  function setForm(next) {
    form = kept.form = next;
    draw();
  }

  function report(selection) {
    setForm({ ...selection, fp: note.fp });
    const field = $('textarea', below);
    field.scrollIntoView({ block: 'center' });
    field.focus();
  }

  function formView() {
    const field = h('textarea', { rows: '3', placeholder: form.quote ? 'Was stimmt daran nicht?' : 'Was stimmt nicht, oder was fehlt?', 'aria-label': 'Korrektur', oninput: (e) => { form.text = e.target.value; }, value: form.text ?? '' });
    const add = async () => {
      if (!field.value.trim()) throw new Error('Schreib kurz auf, was anders sein soll.');
      const known = new Set(note.corrections.comments.map((c) => c.id));
      const place = form.fp === note.fp ? { line: form.line, line_end: form.line_end } : {}; // nach einer Änderung stimmen die Zeilen nicht mehr
      const res = await post(inVault('corrections'), { id, text: field.value.trim(), quote: form.quote ?? '', ...place, fp: note.corrections.fp });
      take(res);
      form = kept.form = null;
      return res.comments.find((c) => !known.has(c.id)).id;
    };
    return h('div.eintrag', form.quote && h('blockquote', form.quote), field,
      h('p.leise', `„Jetzt zeigen“: ${ai()} schlägt die Änderung vor, du siehst Vorher und Nachher. „Für den Wochenlauf merken“: ${ai()} erledigt es beim nächsten Lauf.`),
      h('div.reihe', button('Jetzt zeigen', async () => propose([await add()])),
        button('Für den Wochenlauf merken', async () => {
          await add();
          draw();
          notify(`Gemerkt. ${ai()} kümmert sich beim nächsten Lauf darum.`);
        }, { kind: 'still' }),
        button('Abbrechen', () => setForm(null), { kind: 'text' })));
  }

  /** helper: Kennung der KI, die diesmal einspringt. */
  async function propose(kids, helper) {
    const job = `job-${Math.random().toString(36).slice(2)}`, name = helper ? nameOf(helper) : ai();
    proposal = { job, name };
    draw();
    try {
      proposal = { ...(await post(inVault('corrections/propose'), { id, kids, job, helper })), kids, name };
    } catch (error) {
      proposal = error.hilfe ? { problem: error.message, hilfe: error.hilfe, kids } : null;
      if (alive() && !proposal) notify(error.message);
    }
    if (!alive()) return;
    draw();
    // Der gedrückte Knopf ist weg. Die Tastatur steht dann über dem Angebot und nicht darauf: Zugestimmt wird mit Absicht.
    if (proposal?.hilfe && document.activeElement === document.body) $('.korrektur h2', below).focus({ preventScroll: true });
  }

  function proposalView() {
    const back = () => {
      proposal = null;
      draw();
    };
    const { name, hilfe } = proposal;
    if (hilfe) {
      return h('section.korrektur', h('h2', { tabindex: '-1' }, 'Noch kein Vorschlag'), h('p.hinweis', { role: 'alert' }, proposal.problem), h('p', offer(hilfe)),
        h('div.reihe', button(`${nameOf(hilfe)} fragen`, () => propose(proposal.kids, hilfe)), button('Zurück', back, { kind: 'still' })));
    }
    if (proposal.job) {
      return h('section.korrektur', h('h2', `${name} schreibt einen Vorschlag`), h('p.leise.arbeitet', 'Das dauert meist unter einer Minute. An der Seite ändert sich noch nichts.'),
        h('div.reihe', button('Abbrechen', () => post(`/api/jobs/${proposal.job}/stop`), { kind: 'still' })));
    }
    const missed = proposal.nicht_umgesetzt.map((x) => h('p.hinweis', x.grund));
    if (!proposal.id) {
      return h('section.korrektur', h('h2', `${name} würde nichts ändern`), h('p', proposal.hinweis || 'Auf der Seite steht es schon so.'), missed, h('div.reihe', button('Zurück', back, { kind: 'still' })));
    }
    return h('section.korrektur', h('h2', `Vorschlag von ${name}`), proposal.hinweis && h('p', proposal.hinweis), diffView(proposal.diff), missed,
      h('div.reihe', button('Übernehmen', async () => {
        const undo = inVault('undo'), done = await post(inVault('corrections/accept'), { id: proposal.id });
        proposal = null;
        await changed();
        notify(done.hint || 'Übernommen.', ['Rückgängig', async () => {
          const { geblieben } = await post(undo, { backup: done.backup, files: { [done.path]: done.fp }, corrections: { [done.path]: done.done } });
          if (alive()) await changed();
          notify(geblieben.length ? geblieben[0].grund : 'Die Seite ist wieder wie vorher.');
        }]);
      }), button('Nicht übernehmen', back, { kind: 'still' })));
  }

  // --- Text ------------------------------------------------------------------------------------------------------------------------
  function drawText() {
    reading.innerHTML = note.html; // kommt fertig und geprüft aus dem Kern (render.py)
    const first = reading.firstElementChild;
    if (first?.tagName === 'H1' && first.textContent.trim() === note.title.trim()) first.remove();
    paintLinks(reading);
  }

  reading.addEventListener('click', (e) => {
    const picture = e.target.closest('img');
    if (picture) return showPicture(picture.src, picture.alt);
    const file = e.target.closest('a[href^="/api/v/"]');
    if (!file || isDevice()) return null;
    e.preventDefault();
    return go(originalHref(decodeURIComponent(new URL(file.href).pathname.split('/file/')[1])));
  });

  /** Markierter Text: ein kleiner Knopf daneben meldet eine Korrektur genau zu dieser Stelle. */
  const bubble = h('button.blase', { type: 'button', hidden: true, onpointerdown: (e) => e.preventDefault(), onclick: () => {
    const range = getSelection().getRangeAt(0), line = (node) => Number((node.nodeType === 1 ? node : node.parentElement).closest('[data-l]')?.dataset.l) || undefined;
    const quote = getSelection().toString().trim().slice(0, 1000), from = line(range.startContainer), to = line(range.endContainer);
    getSelection().removeAllRanges();
    report({ quote, line: from, line_end: to });
  } }, 'Korrektur melden');
  const onSelect = () => {
    const selection = getSelection(), some = !isDevice() && !note.cached && !selection.isCollapsed && reading.contains(selection.anchorNode) && reading.contains(selection.focusNode);
    bubble.hidden = !some || !selection.toString().trim();
    if (bubble.hidden) return;
    const r = selection.getRangeAt(0).getBoundingClientRect(), home = room.getBoundingClientRect();
    bubble.style.top = `${r.bottom - home.top + 8}px`;
    bubble.style.left = `${Math.max(0, r.left - home.left)}px`;
  };
  document.addEventListener('selectionchange', onSelect);

  const top = h('div');
  function draw() {
    show(top, head());
    show(below, sources(), connected(), corrections());
  }

  async function changed() {
    try {
      const next = await get(inVault('note', { id }));
      if (!alive()) return;
      const same = next.fp === note.fp && next.html === note.html;
      note = next;
      if (!same) drawText();
      if (!form && !proposal) redraw(room, draw);
      lookAt();
    } catch (error) {
      if (!alive()) return;
      if (error instanceof ApiError && error.status === 404) show(room, h('h1', note.title), h('p', error.message), h('div.reihe', h('a.knopf.still', { href: '#/suche' }, 'Suchen')));
      else notify(error.message);
    }
  }

  function lookAt() {
    const page = point();
    app.stage.look(page ? 'page' : 'home', page);
  }

  show(room, top, reading, below, bubble);
  drawText();
  draw();
  lookAt();
  const anchor = query.get('a'), words = query.get('f');
  if (anchor) requestAnimationFrame(() => document.getElementById(`h-${anchor}`)?.scrollIntoView());
  if (words?.trim()) openFind(words, { jump: !patterns(words)[0].test(note.title) });
  remember({ recent: { [app.vault.id]: [id, ...remembered('recent').filter((x) => x !== id)].slice(0, 20) } }).catch(() => {});
  return { changed, leave() {
    document.removeEventListener('selectionchange', onSelect);
    if (proposal?.job) post(`/api/jobs/${proposal.job}/stop`).catch(() => {});
  } };
}

function showPicture(src, alt) {
  const dialog = h('dialog.bild', { onclick: () => dialog.close(), onclose: () => dialog.remove() }, h('img', { src, alt }));
  document.body.append(dialog);
  dialog.showModal();
}

// --- Original -----------------------------------------------------------------------------------------------------------------------------
/** #/original/<Pfad>. Der Text eines Markdown-Originals steht auf der Seite „seite“. */
export function openOriginal(room, { rest: path }) {
  const name = basename(path), url = fileUrl(path);

  function draw() {
    const { scene } = app, point = scene.byPath.get(path), used = point ? scene.near[point.gid].map((x) => x.point) : [];
    show(room, h('a.weg', { href: '#/originale' }, dot('var(--original)'), 'Originale'), h('h1', name), h('p.leise', path),
      IMAGES.test(name) && h('img.vorschau', { src: url, alt: name, onclick: () => showPicture(url, name) }),
      h('div.reihe', /\.(md|markdown)$/i.test(name) && h('a.knopf', { href: pageHref(path.replace(/\.[^.]+$/, '')) }, 'Lesen'),
        isDevice() ? h('a.knopf', { href: url, target: '_blank' }, 'Öffnen') : [button('Öffnen', () => post(inVault('open'), { path })), button('Im Finder zeigen', () => post(inVault('reveal'), { path }), { kind: 'still' })]),
      used.length > 0 && [h('h2', 'Belegt diese Seiten'), h('div.faden', used.map((p) => h('a', { href: pageHref(p.id), 'data-note': p.id }, dot(colorOf(p)), p.title)))],
      scene.loose.has(path) && h('div.hinweis', h('p', 'Dieses Original steht noch auf keiner Seite.'), !isDevice() && button('Jetzt einarbeiten', workOn)));
    app.stage.look(point ? 'page' : 'home', point);
  }

  draw();
  return { changed: draw };
}
