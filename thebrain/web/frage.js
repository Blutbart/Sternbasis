// Frag dein Brain: Frage stellen, beim Lesen zusehen, Antwort mit ihren Seiten, Nachfragen und ins Brain übernehmen.
import { $, api, ask, button, busy, gently, get, h, moment, notify, post, redraw, show, upperFirst } from './basis.js';
import { colorOf, dot, paintLinks } from './bereich.js';
import { FIRMS, ai, app, draft, go, inBrain, inVault, isBrain, isDevice, nameOf, offer, pageHref, questionHref, runHref, who, wording } from './zustand.js';

const LONGEST = 2000;

/** Das Feld wächst mit der Frage. Ältere Fassungen von Safari können das nicht von selbst (field-sizing in app.css). */
function grow(field) {
  if (CSS.supports('field-sizing', 'content')) return;
  field.style.height = 'auto';
  field.style.height = `${field.scrollHeight}px`;
}

/** Eingabefeld für eine Frage. Die Eingabetaste schickt sie ab, auf dem iPhone auch der Knopf. kept: Angefangenes, siehe draft()
 *  other: Beschriftung eines zweiten Knopfs. Dann antwortet noch einmal, wer bei der Frage davor eingesprungen ist. */
function questionForm({ kept, previous, label, placeholder, other }) {
  const field = h('textarea.fragefeld', { rows: '2', maxlength: String(LONGEST), placeholder, 'aria-label': placeholder, value: kept.text ?? '', oninput: () => {
    kept.text = field.value;
    grow(field);
  } });
  requestAnimationFrame(() => grow(field)); // steht schon etwas darin, sobald es im Bild ist
  const ask = async (stay) => {
    const question = field.value.trim();
    if (!question) throw new Error('Schreib zuerst deine Frage.');
    const { id } = await post(inVault('questions'), { brain: app.brain.id, question, previous, stay });
    kept.text = '';
    go(questionHref(id));
  };
  const send = h('button.knopf', { type: 'submit' }, label);
  const form = h('form.frageform', { onsubmit: (e) => {
    e.preventDefault();
    busy(send, () => ask());
  } }, field, other ? h('div.reihe', send, button(other, () => ask(true), { kind: 'still' })) : send);
  field.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      form.requestSubmit();
    }
  });
  return form;
}

/** Ohne das Programm der KI geht hier nichts: Dann steht hier, was zu tun ist. use: siehe who() */
export function aiMissing(use) {
  const { da, programm } = who(use);
  if (isDevice() || da) return null;
  return h('div.hinweis', h('p', wording(`${programm} fehlt auf diesem Mac.`, `${programm} fehlt noch auf der NAS.`), ` Sternbasis nutzt es mit deinem ${ai(use)}-Abo zum Lesen und Pflegen.`), h('a.knopf', { href: '#/einstellungen/ki' }, 'Einrichten'));
}

export async function openQuestions(room, { query, alive }) {
  let earlier = await get(inBrain('questions'));
  if (!alive()) return null;
  const kept = draft('fragen');
  if (query.get('q')) kept.text = query.get('q'); // kommt aus der Suche

  function ideas() {
    const biggest = [...app.scene.areas].sort((a, b) => b.pages.length - a.pages.length)[0];
    return ['Was ist zuletzt dazugekommen?', 'Was ist noch offen?', biggest && `Fass mir ${biggest.name} kurz zusammen.`].filter(Boolean);
  }

  const reader = h('p'); // steht für sich: Wer liest, muss auch stimmen, solange jemand tippt
  const name = () => show(reader, `${ai('ask')} liest nur in ${isBrain() ? app.brain.name : app.vault?.name ?? 'deinem Brain'}. Du siehst, welche Seiten es liest, und die Antwort nennt sie.`);

  function draw() {
    const missing = aiMissing('ask');
    name();
    show(room, h('h1', 'Frag dein Brain'), reader, missing ??
      questionForm({ kept, label: 'Fragen', placeholder: 'Was möchtest du wissen?' }),
      !missing && !earlier.length && app.scene.written > 0 && h('div.faden.ideen', ideas().map((text) => h('button', { type: 'button', onclick: () => {
        const field = $('.fragefeld', room);
        field.value = kept.text = text;
        grow(field);
        field.focus();
      } }, text))),
      earlier.length > 0 && [h('h2', 'Frühere Fragen'), h('ul.liste', earlier.map((e) => h('li', h('a.treffer', { href: questionHref(e.id) }, h('b', e.frage), h('span', moment(e.zeit)), e.start && h('p', e.start)))))]);
  }

  draw();
  app.stage.look('points', { points: null, glass: 0.5 });
  $('.fragefeld', room)?.focus({ preventScroll: true });
  const update = gently(room, draw);
  return { async changed() {
    name();
    earlier = await get(inBrain('questions'));
    if (alive()) update();
  } };
}

const REASONS = { cancelled: 'Abgebrochen.', timeout: 'Das hat zu lange gedauert.', cut: 'Die App wurde beendet, bevor die Antwort fertig war.' };

export async function openQuestion(room, { rest: id, alive }) {
  let entry = await get(`/api/questions/${id}`);
  if (!alive()) return null;
  const answer = h('div.lesen'), top = h('div'), bottom = h('div');
  const kept = draft(`frage/${id}`), leaving = new AbortController();
  let html = null;

  const points = (ids) => ids.map((page) => app.scene.byId.get(page)).filter(Boolean);
  const title = (page) => app.scene.byId.get(page)?.title ?? app.scene.archive.find((p) => p.id === page)?.title ?? page.slice(page.lastIndexOf('/') + 1);
  const chip = (page) => h('a', { href: pageHref(page), 'data-note': page }, dot(app.scene.byId.has(page) ? colorOf(app.scene.byId.get(page)) : 'var(--b-rest)'), title(page));

  function draw() {
    const mine = who('ask').id, by = entry.ki || mine; // Fragen von vor 1.4.1 wissen nicht, wer geantwortet hat
    const lent = entry.statt && app.info.ki.beide && by !== mine; // nur eingesprungen: Weiter antwortet wieder, wer sonst antwortet
    const running = entry.status === 'running', failed = !running && entry.status !== 'done';
    const other = entry.read.filter((page) => !entry.cited.includes(page));
    show(top, h('a.weg', { href: '#/fragen' }, 'Alle Fragen'), h('h1.frage', entry.frage),
      running && h('p.leise.arbeitet', entry.step || `${nameOf(by)} liest sich ein.`),
      failed && h('div.hinweis', h('p', entry.error || REASONS[entry.status] || 'Das hat nicht geklappt.'), entry.hilfe
        ? [h('p', offer(entry.hilfe)), h('div.reihe', button(`${nameOf(entry.hilfe)} fragen`, stepIn), button('Noch einmal fragen', again, { kind: 'still' }))]
        : button('Noch einmal fragen', again)));
    if (html !== entry.html) {
      answer.innerHTML = html = entry.html; // fertig und geprüft aus dem Kern (render.py)
      paintLinks(answer);
    }
    show(bottom, running ? [entry.read.length > 0 && h('div.faden.gelesen', entry.read.map(chip)), h('div.reihe', button('Abbrechen', () => post(`/api/questions/${id}/stop`), { kind: 'still' }))] : [
      entry.cited.length > 0 && [h('h2', 'Steht auf'), h('div.faden', entry.cited.map(chip))],
      other.length > 0 && [h('h2', 'Auch gelesen'), h('div.faden', other.map(chip))],
      entry.status === 'done' && [h('h2', 'Weiterfragen'), app.info.ki.beide && h('p.leise', lent ? `${nameOf(by)} ist nur eingesprungen. Fragst du dort weiter, geht auch das an ${FIRMS[by]}.` : `Hier antwortet weiter ${nameOf(by)}.`),
        questionForm({ kept, previous: id, label: lent ? `${nameOf(mine)} fragen` : 'Fragen', placeholder: 'Was möchtest du dazu noch wissen?', other: lent && `${nameOf(by)} fragen` })],
      !isDevice() && h('div.reihe.ende',
        entry.status === 'done' && isBrain() && !entry.uebernommen && button('Ins Brain übernehmen', adopt, { kind: 'still' }),
        entry.uebernommen && h('span.leise', 'Steht im Brain.'),
        button('Löschen', remove, { kind: 'text' })),
      h('p.leise', upperFirst(moment(entry.zeit)), app.info.ki.beide && entry.ki && entry.status === 'done' && `, beantwortet von ${nameOf(entry.ki)}`, '.')]);
    const cited = points(entry.cited), read = points(entry.read);
    app.stage.look('points', running ? { points: read, front: read.at(-1), glass: 0.7 } : { points: cited.length ? cited : read, also: read, glass: 0.6 });
    app.stage.setWork(running, running ? read.slice(-1) : []);
  }

  async function again() {
    const next = await post(inVault('questions'), { brain: app.brain.id, question: entry.frage, previous: entry.nach || undefined });
    go(questionHref(next.id));
  }

  async function stepIn() {
    go(questionHref((await post(`/api/questions/${id}/takeover`)).id));
  }

  async function adopt() {
    const run = await post(`/api/questions/${id}/adopt`);
    notify(`${ai()} trägt die Antwort ein.`);
    go(runHref(run.id));
  }

  async function remove() {
    if (!(await ask('Frage löschen?', 'Frage und Antwort verschwinden aus dieser Liste. An deinen Seiten ändert sich nichts.', 'Löschen'))) return;
    await api('DELETE', `/api/questions/${id}`);
    go('#/fragen');
  }

  async function follow() {
    while (alive() && entry.status === 'running') {
      try {
        entry = await get(`/api/questions/${id}?seen=${entry.version}&wait=20`, { signal: leaving.signal });
      } catch (error) {
        if (!alive()) return;
        notify(error.message);
        await new Promise((resolve) => { setTimeout(resolve, 3000); });
      }
      if (alive()) redraw(room, draw);
    }
  }

  show(room, top, answer, bottom);
  draw();
  follow();
  return { changed: gently(room, draw), leave() {
    leaving.abort(); // sonst hält die wartende Abfrage noch lange eine Verbindung besetzt
    app.stage.setWork(false);
  } };
}
