// Pflege: letzter Lauf, Zeitplan, Fragen an dich, das Log und was auffällt. Dazu die Seite eines einzelnen Laufs.
import { $, ago, basename, bytes, button, dayOf, gently, get, h, lasting, listed, longDate, moment, notify, plural, post, api, redraw, show, upperFirst } from './basis.js';
import { colorOf, dot, rich } from './bereich.js';
import { aiMissing } from './frage.js';
import { ai, app, draft, go, inBrain, inVault, nameOf, offer, pageHref, remember, remembered, runHref, wording } from './zustand.js';

const DAYS = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag'];
const idOf = (path) => path.replace(/\.md$/i, '');
const titleOf = (id) => app.scene.byId.get(id)?.title ?? app.scene.archive.find((p) => p.id === id)?.title ?? basename(id);
const pageLink = (id, title = titleOf(id)) => h('a', { href: pageHref(id), 'data-note': id }, title);
const pointsOf = (ids) => ids.map((id) => app.scene.byId.get(id)).filter(Boolean);
const COUNTED = ['keine', 'eine', 'zwei', 'drei', 'vier', 'fünf', 'sechs', 'sieben', 'acht', 'neun', 'zehn', 'elf', 'zwölf'];
const counted = (n, one, many) => `${COUNTED[n] ?? n} ${n === 1 ? one : many}`;

/** Ein Satz zu einem beendeten Lauf */
function outcome(run) {
  const result = run.meta.ergebnis;
  if (run.meta.rueckgaengig) return 'Zurückgenommen';
  if (run.status === 'cancelled') return 'Abgebrochen';
  if (run.status === 'cut') return 'Unterbrochen, weil die App beendet wurde';
  if (run.meta.pruefen) return 'Noch nicht geprüft';
  if (!result) return run.status === 'done' ? 'Fertig' : 'Nicht fertig geworden';
  const parts = [], fresh = result.seiten.filter((s) => s.neu).length, changed = result.seiten.length - fresh;
  if (changed) parts.push(counted(changed, 'Seite gepflegt', 'Seiten gepflegt'));
  if (fresh) parts.push(counted(fresh, 'neue Seite', 'neue Seiten'));
  if (result.verschoben.length) parts.push(counted(result.verschoben.length, 'verschoben', 'verschoben'));
  if (result.fragen.length) parts.push(counted(result.fragen.length, 'neue Frage', 'neue Fragen'));
  return upperFirst(parts.join(', ') || (run.status === 'done' ? 'Es war nichts zu tun' : 'Nicht fertig geworden'));
}

/** Das Kontingent war leer, die andere KI macht weiter. Erst der Klick gibt ihr die Seiten. */
const takeOver = (run) => button(`Mit ${nameOf(run.hilfe)} weitermachen`, async () => go(runHref((await post(`/api/runs/${run.id}/takeover`)).id)));

// --- #/pflege -----------------------------------------------------------------------------------------------------------
export async function openCare(room, { alive }) {
  let care = await get(inBrain('care'));
  if (!alive()) return null;
  const answered = new Set(), unfolded = new Set(), drafts = draft('pflege').answers ??= new Map(); // drafts: angefangene Antworten je Frage
  let corrections = null, removal = null, active = running();

  function running() {
    return app.runs.find((run) => run.vault === app.vault.id && run.brain === app.brain.id && run.kind !== 'frage') ?? null;
  }

  const update = gently(room, draw);

  async function refresh(paint = draw) {
    care = await get(inBrain('care'));
    if (corrections) corrections = await get(inBrain('corrections'));
    if (alive()) paint();
  }

  // --- Lauf und Zeitplan ---------------------------------------------------------------------------------------------------
  function runCard() {
    if (active) {
      return h('section.lauf', h('strong', active.checking ? 'Der Lauf wird geprüft' : active.title), h('p.leise.arbeitet', active.step || `${nameOf(active.ki)} liest sich ein.`),
        h('div.reihe', h('a.knopf', { href: runHref(active.id) }, 'Zusehen')));
    }
    const { run } = care, start = button('Jetzt aufräumen', begin, { kind: run ? 'still' : '' });
    if (!run) {
      return h('section.lauf', h('strong', 'Noch kein Lauf'), h('p.leise', `${ai()} prüft die ältesten Seiten gegen ihre Quellen, richtet Verweise, legt Erledigtes ins Archiv und schreibt offene Fragen auf die Startseite. Vorher sichert die App alles.`),
        h('div.reihe', start));
    }
    const check = run.meta.ergebnis?.pruefung;
    return h('section.lauf', h('strong', outcome(run), '.'), h('p.leise', upperFirst(moment(run.ended || run.started)), '.'),
      (run.error || run.meta.hinweis) && h('p.hinweis', run.error || run.meta.hinweis), check && !check.ok && !run.meta.rueckgaengig && h('p.hinweis', 'Bei der Prüfung ist etwas aufgefallen.'),
      run.hilfe && h('p.leise', offer(run.hilfe)),
      h('div.reihe', run.hilfe && takeOver(run), h(run.hilfe ? 'a.knopf.still' : 'a.knopf', { href: runHref(run.id) }, 'Ergebnis ansehen'), start));
  }

  /** Neues und Antworten, die am Kontingent gescheitert sind und auf niemanden mehr warten. */
  function leftView() {
    const list = active ? [] : care.offers ?? [];
    const about = ({ kind, meta }) => (kind === 'antwort' ? `„${meta.antwort}“ auf die Frage „${meta.frage}“` : kind === 'eingang' ? listed(meta.dateien.map(basename)) : '');
    return list.length > 0 && [h('h2', 'Liegen geblieben'), h('p.leise', `Das Kontingent war aufgebraucht. ${offer(list[0].hilfe)}`), list.map((run) => h('div.eintrag', h('p', h('b', run.title), `, ${moment(run.started)}`), about(run) && h('p.leise', about(run)),
      h('div.reihe', takeOver(run), h('a.knopf.still', { href: runHref(run.id) }, 'Ergebnis ansehen'))))];
  }

  async function begin() {
    go(runHref((await post(inVault('care/start'), { brain: app.brain.id })).id));
  }

  async function plan(changes, paint = () => redraw(room, draw)) {
    try {
      care.plan = await api('PUT', inVault('care/plan'), { brain: app.brain.id, ...changes });
    } catch (error) {
      notify(error.message);
    }
    if (alive()) paint();
  }

  function planView() {
    const { an, tag, zeit, naechster, warten, fehler } = care.plan;
    return h('section.plan', h('label.schalter', h('input', { type: 'checkbox', checked: an, onchange: (e) => plan({ an: e.target.checked }) }), h('span', 'Jede Woche von selbst aufräumen')),
      an && h('div.felder',
        h('label', 'am ', h('select', { value: String(tag), onchange: (e) => plan({ tag: Number(e.target.value) }) }, DAYS.map((day, i) => h('option', { value: String(i), selected: i === tag }, day)))),
        h('label', 'um ', h('input', { type: 'time', value: zeit, onblur: ({ target: { value } }) => value && value !== zeit && plan({ zeit: value }, update) }), ' Uhr')), // beim Tippen ist jede Zwischenstufe eine Uhrzeit
      h('p.leise', an ? [`Nächster Lauf: ${moment(naechster)}. `, wording('War der Mac aus oder der Ordner nicht verbunden, holt die App ihn nach.', 'Er läuft auf der NAS, dein Mac darf dabei aus sein.')]
        : 'Läuft die Wochenpflege dieses Brains schon anderswo, lass den Schalter aus. Was dabei herauskommt, siehst du trotzdem hier.'),
      an && app.info.ruht && h('p.hinweis', 'Die NAS startet gerade nichts von allein, weil ein Mac wieder selbst arbeitet. Ändern kannst du das unter ', h('a', { href: '#/einstellungen/nas' }, 'Einstellungen, NAS'), '.'),
      an && (fehler || warten) && h('p.hinweis', fehler || warten));
  }

  // --- Fragen an dich -----------------------------------------------------------------------------------------------------------
  function questionRow({ frage, antworten }) {
    const field = h('input.eingabe', { type: 'text', placeholder: 'Deine Antwort', 'aria-label': 'Deine Antwort', value: drafts.get(frage) ?? '', oninput: () => drafts.set(frage, field.value) });
    const answer = async (antwort) => {
      if (!antwort.trim()) throw new Error('Schreib zuerst deine Antwort.');
      const run = await post(inVault('care/answer'), { brain: app.brain.id, frage, antwort: antwort.trim() });
      answered.add(frage);
      drafts.delete(frage);
      draw();
      notify(`${ai()} trägt deine Antwort ein.`, ['Zusehen', () => go(runHref(run.id))]);
    };
    const send = button('Antworten', () => answer(field.value), { kind: 'still' });
    const own = h('form.reihe.eigene', { hidden: antworten.length > 0 && !drafts.get(frage), onsubmit: (e) => {
      e.preventDefault();
      send.click();
    } }, field, send);
    return h('div.frage', h('p', rich(frage)),
      antworten.length > 0 && h('div.reihe', antworten.map((text) => button(upperFirst(text), () => answer(text), { kind: 'still' })),
        button('Andere Antwort', () => {
          own.hidden = false;
          field.focus();
        }, { kind: 'text' })), own);
  }

  // --- Was auffällt ----------------------------------------------------------------------------------------------------------------
  const FOUND = {
    broken: (i) => [pageLink(i.id, i.title), ` nennt „${i.target}“`],
    missing_pages: (i) => [`„${i.target}“, genannt auf `, i.notes.slice(0, 4).map((n, k) => [k > 0 && ', ', pageLink(n.id, n.title)]), i.notes.length > 4 && ` und ${i.notes.length - 4} weiteren`],
    conflicts: (i) => [pageLink(i.id, i.title), `: ${i.heading}`],
    duplicates: (i) => [`„${i.title}“: `, i.notes.map((n, k) => [k > 0 && ', ', pageLink(n.id, n.id.split('/').slice(-2).join('/'))])],
    sources: (i) => [pageLink(i.id, i.title), `: ${i.source}`],
    ambiguous: (i) => [pageLink(i.id, i.title), ` verweist auf „${i.target}“`],
    stale: (i) => [pageLink(i.id, i.title), `, ${ago(dayOf(i.date))}`],
  };

  const hide = (list) => remember({ care_hidden: { [app.vault.id]: list } }).then(() => refresh());

  function foundRow([kind, { label, count, items, hidden }]) {
    const more = unfolded.has(kind) ? items : items.slice(0, 8);
    const open = h('details', { open: unfolded.has(`${kind}+`), ontoggle: (e) => unfolded[e.target.open ? 'add' : 'delete'](`${kind}+`) },
      h('summary', label, h('span', String(count))),
      h('ul.funde', more.map((item) => h('li', h('span', (FOUND[kind] ?? ((i) => pageLink(i.id, i.title)))(item)),
        button('Ausblenden', () => hide([...remembered('care_hidden'), item.hide]), { kind: 'text' })))),
      h('div.reihe', items.length > more.length && button(`Alle ${items.length} zeigen`, () => {
        unfolded.add(kind);
        draw();
      }, { kind: 'text' }),
      hidden > 0 && button(`${plural(hidden, 'ausgeblendeten Fund', 'ausgeblendete Funde')} wieder zeigen`, () => hide(remembered('care_hidden').filter((key) => !key.startsWith(`${kind}|`))), { kind: 'text' })));
    return open;
  }

  // --- Offene Korrekturen -------------------------------------------------------------------------------------------------------------
  function correctionsView() {
    if (!care.corrections) return null;
    return [h('h2', 'Offene Korrekturen'), h('p.leise', `${upperFirst(counted(care.corrections, 'Korrektur wartet', 'Korrekturen warten'))} auf den nächsten Lauf.`),
      corrections ? h('ul.funde', corrections.groups.flatMap((g) => g.comments.map((c) => h('li', h('span', g.id ? pageLink(g.id, g.title) : `${g.title} (die Seite gibt es nicht mehr)`, `: ${c.text}`),
        !g.id && button('Verwerfen', async () => {
          await post(inVault('corrections/dismiss'), { path: g.note });
          await refresh();
        }, { kind: 'text' })))))
        : h('div.reihe', button('Ansehen', async () => {
          corrections = await get(inBrain('corrections'));
          draw();
        }, { kind: 'still' }))];
  }

  // --- Vorgemerkt zum Löschen ------------------------------------------------------------------------------------------------------------
  function trashView() {
    const marked = remembered('trash_marks');
    if (!marked.length) return null;
    if (removal) return removalView();
    return [h('h2', 'Vorgemerkt zum Löschen'), h('ul.funde', marked.map((id) => h('li', h('span', pageLink(id)), button('Behalten', async () => {
      await remember({ trash_marks: { [app.vault.id]: marked.filter((x) => x !== id) } });
      draw();
    }, { kind: 'text' })))),
    h('div.reihe', button('Löschen vorbereiten', async () => {
      removal = await post(inVault('trash/preview'), { ids: marked });
      draw();
    }, { kind: 'still' }))];
  }

  function removalView() {
    const { notes, attachments, missing, available, total_size: size } = removal, free = notes.filter((n) => !n.protected);
    const linked = notes.filter((n) => n.incoming_outside > 0);
    const files = h('input', { type: 'checkbox' });
    return [h('h2', 'In den Papierkorb legen?'), h('ul.funde', notes.map((n) => h('li', h('span', n.title, n.protected ? ' bleibt, die Seite ist geschützt' : `, ${n.path}`)))),
      linked.length > 0 && h('p.hinweis', `Auf ${listed(linked.map((n) => `„${n.title}“`))} verweisen noch andere Seiten. Diese Verweise gehen danach ins Leere.`),
      missing.length > 0 && h('p.leise', `Nicht mehr da: ${missing.join(', ')}.`),
      attachments.length > 0 && h('label.schalter', files, h('span', `${plural(attachments.length, 'Anhang', 'Anhänge')} mitnehmen, die sonst niemand nutzt`)),
      !available && h('p.hinweis', wording('Den Papierkorb gibt es nur in der Mac-App.', 'Auf der NAS ist kein Papierkorb eingerichtet.')),
      h('p.leise', `${bytes(size)}. Vorher legt die App eine Sicherung an.`),
      h('div.reihe', available && free.length > 0 && button('In den Papierkorb', () => remove(free, files.checked), { kind: 'warnt' }), button('Abbrechen', () => {
        removal = null;
        draw();
      }, { kind: 'still' }))];
  }

  async function remove(notes, attachments) {
    const expected = Object.fromEntries([...notes, ...(attachments ? removal.attachments : [])].map((x) => [x.path, x.fp]));
    const vault = app.vault.id, undo = inVault('trash/undo'); // gilt auch noch, wenn inzwischen ein anderer Ordner offen ist
    const mark = (change) => remember({ trash_marks: { [vault]: change(app.info.state.trash_marks[vault] ?? []) } });
    const trouble = (rows) => rows.length > 0 && `${rows[0].path}: ${rows[0].message}${rows.length > 1 ? ` Dazu ${counted(rows.length - 1, 'weitere Datei', 'weitere Dateien')}.` : ''}`;
    const done = await post(inVault('trash/remove'), { ids: notes.map((n) => n.id), attachments, expected });
    const gone = done.results.filter((r) => r.status === 'deleted');
    removal = null;
    await mark((list) => list.filter((id) => !gone.some((r) => r.id === id)));
    if (alive()) draw();
    const words = [gone.length > 0 && `${upperFirst(counted(gone.length, 'Datei liegt', 'Dateien liegen'))} ${wording('im Papierkorb', 'im Papierkorb auf der NAS')}.`, trouble(done.results.filter((r) => r.status !== 'deleted')), done.warning];
    notify(words.filter(Boolean).join(' '), done.undo && ['Rückgängig', async () => {
      const { results } = await post(undo, { token: done.undo }), back = results.filter((r) => r.status === 'restored').map((r) => r.path);
      const again = gone.filter((r) => r.id && back.includes(r.path)).map((r) => r.id);
      await mark((list) => [...again, ...list.filter((id) => !again.includes(id))]);
      if (alive()) draw();
      notify(trouble(results.filter((r) => r.status !== 'restored')) || 'Alles ist wieder da.');
    }]);
  }

  function draw() {
    const questions = care.questions.filter((q) => !answered.has(q.frage)), found = Object.entries(care.findings);
    show(room, h('h1', 'Pflege'), h('p', `In jeder Sitzung trägt ${ai()} Neues selbst ein. Einmal pro Woche räumt es gründlich auf.`), aiMissing(),
      !care.reachable && h('p.hinweis', 'Der Ordner ist gerade nicht verbunden. Läufe starten erst, wenn er wieder da ist.'),
      runCard(), planView(), leftView(),
      questions.length > 0 && [h('h2', 'Fragen an dich'), questions.map(questionRow)],
      correctionsView(), trashView(),
      care.log.length > 0 && [h('h2', 'Zuletzt gepflegt'), h('ul.log', care.log.map((entry) => h('li', h('time', { datetime: entry.tag, title: longDate(dayOf(entry.tag)) }, ago(dayOf(entry.tag))), h('div', h('b', rich(entry.titel)), entry.text && h('p', rich(entry.text))))))],
      found.length > 0 && [h('h2', 'Was auffällt'), h('p.leise', 'Darum kümmert sich der Wochenlauf. Du kannst auch selbst nachsehen oder etwas ausblenden, das so sein soll.'), h('div.auffaellig', found.map(foundRow))]);
  }

  const lookAt = () => app.stage.look('care');
  draw();
  lookAt();
  return { async changed() {
    await refresh(update);
    lookAt();
  }, async pulse() {
    const now = running(), ended = active && !now, moved = active?.id !== now?.id || active?.step !== now?.step || active?.checking !== now?.checking;
    active = now;
    if (ended) await refresh(update);
    else if (moved) update();
  } };
}

// --- #/lauf/<Kennung> -------------------------------------------------------------------------------------------------------------------------
export async function openRun(room, { rest: id, alive }) {
  let run = await get(`/api/runs/${id}`);
  if (!alive()) return null;
  const leaving = new AbortController();
  let steps = [...run.steps], next = run.next;
  const inside = (path) => idOf(run.brain && run.brain !== '*' ? `${run.brain}/${path}` : path); // Die KI nennt Pfade ab dem Ordner des Brains

  function pageList(rows) {
    return h('ul.liste', rows.map(({ id: page, text, tag }) => {
      const point = app.scene.byId.get(page);
      return h('li', h('a.treffer', { href: pageHref(page), 'data-note': page }, h('b', titleOf(page)), h('span', point && dot(colorOf(point)), tag), text && h('p', text)));
    }));
  }

  function runningView() {
    const list = steps.filter((s) => s.kind === 'tool' || s.kind === 'text').slice(-6);
    return [h('h1', run.title), h('p.leise.arbeitet', run.checking ? `${nameOf(run.ki)} ist fertig. Die App prüft, ob keine Seite fehlt und die Originale unverändert sind.` : `Läuft seit ${moment(run.started).split(', ').at(-1)}.`),
      h('ol.schritte', list.map((s, i) => h(i === list.length - 1 && !run.checking ? 'li.jetzt' : 'li', s.text.length > 220 ? `${s.text.slice(0, 220)} …` : s.text))),
      run.changed.length > 0 && [h('h2', 'Schon geändert'), h('div.faden', run.changed.map(inside).map((page) => h('a', { href: pageHref(page), 'data-note': page }, dot(app.scene.byId.has(page) ? colorOf(app.scene.byId.get(page)) : 'var(--b-rest)'), titleOf(page))))],
      !run.checking && h('div.reihe', button('Abbrechen', () => post(`/api/runs/${id}/stop`), { kind: 'still' })),
      h('p.leise.fuss', 'Du kannst diese Seite verlassen. Der Lauf geht weiter, solange Sternbasis geöffnet ist.')];
  }

  const CHECKED = {
    fehlt: (list) => `${counted(list.length, 'Seite fehlt', 'Seiten fehlen')} nach dem Lauf: ${list.join(', ')}. „Alles rückgängig“ holt ${list.length === 1 ? 'sie' : 'alle'} zurück.`,
    originale: (list) => `${counted(list.length, 'Original hat', 'Originale haben')} sich während des Laufs geändert: ${list.join(', ')}.`,
    regeln: (list) => `Die Regeln haben sich während des Laufs geändert: ${list.join(', ')}.`,
    gekuerzt: (list) => `Stark gekürzt: ${list.map((s) => `${titleOf(idOf(s.seite))} (${bytes(s.vorher)} auf ${bytes(s.nachher)})`).join(', ')}. Schau kurz nach, ob nichts Wichtiges fehlt.`,
    daneben: (list) => `${counted(list.length, 'andere Datei hat', 'andere Dateien haben')} sich während des Laufs geändert: ${list.join(', ')}. Das nimmt „Alles rückgängig“ nicht zurück.`,
  };

  /** Während des Laufs hat noch jemand gearbeitet: du selbst, ein anderes Programm oder eine andere Sitzung. */
  const byOthers = ({ seite, neu, von }) => ({ id: idOf(seite), text: von && `hieß vorher ${titleOf(idOf(von))}`, tag: von ? 'umbenannt' : neu && 'neu' });

  function resultView() {
    const result = run.meta.ergebnis, back = run.meta.rueckgaengig, failed = run.status !== 'done';
    const facts = `${upperFirst(moment(run.ended || run.started))}${run.duration_s ? `, ${lasting(run.duration_s)}` : ''}.${run.meta.statt ? ` ${nameOf(run.ki)} ist für ${nameOf(run.meta.statt)} eingesprungen.` : ''}`;
    const checks = result ? Object.entries(CHECKED).filter(([key]) => result.pruefung[key]?.length).map(([key, text]) => h('li.offen', upperFirst(text(result.pruefung[key])))) : [];
    return [h('h1', run.title), h('p.leise', facts),
      (failed || run.error) && h('p.hinweis', run.error || `${outcome(run)}.`),
      run.hilfe && [h('p', `${offer(run.hilfe)} ${nameOf(run.hilfe)} fängt von vorn an und findet vor, was schon geändert ist.`), h('div.reihe', takeOver(run))],
      !result && run.meta.hinweis && h('p.hinweis', run.meta.hinweis),
      !result && run.meta.pruefen && !run.meta.hinweis && h('p.hinweis', 'Die App prüft diesen Lauf noch nach. Danach steht hier, was sich geändert hat.'),
      failed && !result && !run.meta.pruefen && run.backup && h('div.reihe', h('a.knopf.still', { href: '#/einstellungen/sicherungen' }, 'Mit der Sicherung vergleichen')),
      result?.zusammenfassung && h('div.lesen', result.zusammenfassung.split(/\n{2,}/).map((part) => h('p', rich(part)))),
      !result && run.result && h('div.lesen', run.result.split(/\n{2,}/).map((part) => h('p', rich(part)))),
      back && h('p.hinweis', `Zurückgenommen, ${moment(back.zeit)}.`, back.geblieben.length > 0 && ` Nicht zurückgesetzt: ${back.geblieben.map((s) => `${titleOf(idOf(s.seite))} (${s.grund})`).join(', ')}.`),
      result && !back && (checks.length ? h('ul.gemeldet', checks) : h('p.leise', 'Geprüft: Keine Seite fehlt, und die Originale sind unverändert.')),
      result?.fragen.length > 0 && [h('h2', 'Neue Fragen an dich'), result.fragen.map((text) => h('p', rich(text))), run.kind !== 'uebernehmen' && h('div.reihe', h('a.knopf.still', { href: '#/pflege' }, 'Beantworten'))],
      result?.seiten.length > 0 && [h('h2', upperFirst(counted(result.seiten.length, 'Seite', 'Seiten'))), pageList(result.seiten.map((s) => ({ id: idOf(s.seite), text: s.was, tag: s.neu && 'neu' })))],
      result?.andere?.length > 0 && [h('h2', 'Nicht von diesem Lauf'), h('p.leise', 'Diese Seiten wurden inzwischen anderswo geändert. „Alles rückgängig“ lässt sie, wie sie sind.'), pageList(result.andere.map(byOthers))],
      result?.verschoben.length > 0 && [h('h2', 'Verschoben'), pageList(result.verschoben.map((s) => ({ id: idOf(s.nach), text: s.warum, tag: s.nach.includes('/archiv/') ? 'ins Archiv' : 'umbenannt' })))],
      result?.nicht_verschoben.length > 0 && [h('h2', 'Nicht verschoben'), h('ul.funde', result.nicht_verschoben.map((s) => h('li', h('span', `${s.von}: ${s.grund}`))))],
      h('div.reihe.ende', result && !back && (result.seiten.length > 0 || result.verschoben.length > 0) && button('Alles rückgängig', undo, { kind: 'still' }),
        failed && run.kind === 'pflege' && button('Noch einmal starten', again, { kind: 'still' }),
        h('a.knopf.text', { href: '#/pflege' }, 'Zur Pflege'))];
  }

  async function again() {
    go(runHref((await post(inVault('care/start'), { brain: app.brain.id })).id));
  }

  async function undo() {
    const { geblieben } = await post(`/api/runs/${id}/undo`);
    run = await get(`/api/runs/${id}`);
    draw();
    notify(geblieben.length ? `Zurückgenommen, bis auf ${counted(geblieben.length, 'Seite', 'Seiten')}.` : 'Alles ist wieder wie vorher.');
  }

  function draw() {
    const busy = run.status === 'running';
    show(room, busy ? runningView() : resultView());
    const pages = busy ? run.read.map(inside) : (run.meta.ergebnis?.seiten ?? []).map((s) => idOf(s.seite));
    app.stage.look('care', pointsOf(pages));
    app.stage.setWork(busy && !run.checking, pointsOf(run.changed.map(inside)));
  }

  async function follow() {
    while (alive() && run.status === 'running') {
      try {
        const answer = await get(`/api/runs/${id}?since=${next}&seen=${run.version}&wait=20`, { signal: leaving.signal });
        if (!alive()) return;
        steps = [...steps, ...answer.steps].slice(-60);
        next = answer.next;
        run = answer;
        redraw(room, draw);
      } catch (error) {
        if (!alive()) return;
        notify(error.message);
        await new Promise((resolve) => { setTimeout(resolve, 3000); });
      }
    }
  }

  draw();
  follow();
  return { async changed() {
    if (run.status !== 'running') run = await get(`/api/runs/${id}`); // vielleicht ist er inzwischen nachgeprüft
    if (alive()) redraw(room, draw);
  }, leave() {
    leaving.abort(); // sonst hält die wartende Abfrage noch lange eine Verbindung besetzt
    app.stage.setWork(false);
  } };
}
