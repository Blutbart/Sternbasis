// Regeln: Findet die KI sie in jeder Sitzung, passen sie zusammen, was steht darin. Geschrieben wird nur auf Klick.
import { $, button, diffView, get, h, icon, listed, notify, plural, post, redraw, show } from './basis.js';
import { rich } from './bereich.js';
import { ai, app, draft, inBrain, inVault } from './zustand.js';

const NUMBERS = ['', 'Eine', 'Zwei', 'Drei', 'Vier', 'Fünf', 'Sechs', 'Sieben'];
const PAGES = { start: 'Startseite', index: 'Index', log: 'Log' };

/** Je Prüfung: Überschrift und Erklärung, erst wenn alles stimmt, dann wenn nicht. */
const CHECKS = {
  wegweiser: (ok) => (ok ? ['Der oberste Ordner verweist auf dieses Brain', 'Auch Sitzungen, die dort starten, kennen die Regeln.']
    : ['Im obersten Ordner fehlt der Wegweiser', `Startet eine Sitzung dort, weiß ${ai()} nichts von diesem Brain. Ein kurzer Absatz in der obersten CLAUDE.md genügt.`]),
  regeln: () => ['Dieses Brain hat noch keine Regeln', `Ohne sie pflegt ${ai()} es nicht. Angelegt werden eine AGENTS.md mit zwölf Regeln und eine CLAUDE.md, die darauf verweist.`],
  claude: () => [ // Das gilt nur für Claude: ChatGPT bekommt die Regeln von der App, und Codex liest die AGENTS.md selbst
    'Claude findet die Regeln nicht von selbst', 'Beim Start liest Claude nur die CLAUDE.md. Darin fehlt die Zeile „@AGENTS.md“.'],
  widerspruch: (ok, { items }, view) => (ok ? ['Die Regeln widersprechen sich nicht', `${plural(view.rules.length, 'Regel', 'Regeln')}, und keine hebt eine andere auf.`]
    : [items.length === 1 ? 'Zwei Regeln widersprechen sich' : `Die Regeln widersprechen sich an ${items.length} Stellen`, `${ai()} sucht sich dann eine aus.`]),
  themen: (ok, { items }) => (ok ? ['Alles Nötige ist geregelt', 'Lesen, eintragen, nachführen, jede Woche prüfen, nichts löschen.']
    : [items.length === 1 ? 'Eine Regel fehlt' : `${NUMBERS[items.length] ?? items.length} Regeln fehlen`, `Dazu steht noch nichts da: ${listed(items.map((item) => `„${item.title.replace(/\.$/, '')}“`))}.`]),
  kern: (ok, { items }) => (ok ? ['Startseite, Index und Log sind da', `Daran findet sich ${ai()} in jeder Sitzung zurecht.`]
    : [`Es ${items.length === 1 ? 'fehlt' : 'fehlen'} ${listed(items.map((item) => PAGES[item] ?? item))}`, `Daran findet sich ${ai()} in jeder Sitzung zurecht.`]),
  laenge: (ok, { lines, limit }) => (ok ? ['Die Regeln sind kurz genug', `${plural(lines, 'Zeile', 'Zeilen')}. Ab etwa ${limit} hält sich ${ai()} nicht mehr zuverlässig daran.`]
    : ['Die Regeldatei ist zu lang', `${plural(lines, 'Zeile', 'Zeilen')}. Ab etwa ${limit} hält sich ${ai()} nicht mehr zuverlässig daran. Kürze, was nicht in jeder Sitzung gebraucht wird.`]),
};

export async function openRules(room, { alive }) {
  let view = await get(inBrain('rules'));
  if (!alive()) return null;
  let proposal = null; // { at: Prüfung, Zeile der Regel, „neu“ oder „alle“, id, files }
  const kept = draft('regeln'); // { at: Zeile der offenen Regel, „neu“ oder null, old: wie sie war, text: wie sie werden soll }
  if (kept.text === kept.old) kept.at = null;
  else if (typeof kept.at === 'number') kept.at = view.rules.find((rule) => rule.text === kept.old)?.line ?? 'neu'; // inzwischen verrutscht oder weg

  async function refresh() {
    view = await get(inBrain('rules'));
    if (alive()) redraw(room, draw);
  }

  // --- Vorher und Nachher ---------------------------------------------------------------------------------------------
  async function propose(at, wish) {
    const answer = await post(inVault('rules/preview'), { brain: app.brain.id, ...wish });
    if (!alive()) return;
    if (!answer.files.length) throw new Error('Daran würde sich nichts ändern.');
    proposal = { at, ...answer };
    draw();
    $('.vorschlag', room)?.scrollIntoView({ block: 'nearest' });
  }

  function proposalView(at) {
    if (proposal?.at !== at) return null;
    return h('div.vorschlag', proposal.files.map((file) => [h('p.datei', file.path, file.new && ' (neu)'), diffView(file.diff)]),
      h('div.reihe', button('Übernehmen', accept), button('Nicht übernehmen', () => {
        proposal = null;
        draw();
      }, { kind: 'still' })));
  }

  async function accept() {
    const undo = inVault('undo'), done = await post(inVault('rules/write'), { id: proposal.id });
    proposal = null;
    Object.assign(kept, { at: null, text: '', old: '' });
    await refresh();
    notify('Übernommen.', ['Rückgängig', async () => {
      const { geblieben } = await post(undo, { backup: done.backup, files: Object.fromEntries(done.files.map((f) => [f.path, f.fp])) });
      if (alive()) await refresh();
      notify(geblieben.length ? geblieben[0].grund : 'Die Regeln sind wieder wie vorher.');
    }]);
  }

  // --- Prüfungen --------------------------------------------------------------------------------------------------------
  function checkRow(check) {
    const [title, text] = CHECKS[check.id](check.ok, check, view);
    return h(check.ok ? 'li' : 'li.offen', icon(check.ok ? 'check' : 'open'), h('div', h('b', title), h('p.leise', text),
      check.id === 'widerspruch' && check.items.map((item) => [h('blockquote', rich(item.a.text)), h('blockquote', rich(item.b.text)),
        h('p.leise', item.why, !item.fix && ' Ändere unten eine der beiden.')]),
      check.fix && proposal?.at !== check.id && h('div.reihe', button('Änderung zeigen', () => propose(check.id, { fix: [check.id] }), { kind: 'still' })),
      proposalView(check.id)));
  }

  // --- Regeln -------------------------------------------------------------------------------------------------------------
  function ruleRow(rule) {
    if (kept.at === rule.line) return h('li.auf', h('span', rule.nr), ruleForm(rule));
    return h('li', h('span', rule.nr), h('button', { type: 'button', title: 'Diese Regel ändern', onclick: () => edit(rule.line, rule.text) }, rich(rule.text.replace(/\n\s*/g, ' '))));
  }

  function edit(at, text = '') {
    Object.assign(kept, { at, text, old: text });
    proposal = null;
    draw();
    $('.regeln textarea', room)?.focus();
  }

  function ruleForm(rule) {
    const at = rule?.line ?? 'neu';
    if (proposal?.at === at) return proposalView(at);
    return h('div', h('textarea', { rows: '5', value: kept.text, 'aria-label': rule ? `Regel ${rule.nr}` : 'Neue Regel', oninput: (e) => { kept.text = e.target.value; },
      placeholder: 'Zum Beispiel: Rechnungen bekommen immer Betrag, Datum und Fälligkeit.' }), h('div.reihe',
      button('Vorher und Nachher zeigen', () => {
        if (!kept.text.trim()) throw new Error('Schreib zuerst den Text der Regel.');
        return propose(at, { change: rule ? { line: rule.line, old: rule.old, new: kept.text } : { add: kept.text } });
      }),
      rule && button('Regel entfernen', () => propose(at, { change: { line: rule.line, old: rule.old, new: '' } }), { kind: 'still' }),
      button('Abbrechen', () => edit(null), { kind: 'text' })));
  }

  function draw() {
    const open = view.checks.filter((check) => !check.ok), fixable = open.filter((check) => check.fix), groups = [];
    for (const rule of view.rules) {
      if (groups.at(-1)?.name !== rule.group) groups.push({ name: rule.group, rules: [] });
      groups.at(-1).rules.push(rule);
    }
    show(room, h('h1', 'Regeln'),
      h('p', open.length ? `Damit dein Brain sich in jeder Sitzung selbst pflegt, muss ${ai()} die Regeln beim Start finden und verstehen. ${open.length === 1 ? 'Eine Stelle braucht' : `${NUMBERS[open.length] ?? open.length} Stellen brauchen`} noch deinen Blick.`
        : `${ai()} findet die Regeln in jeder Sitzung, und sie passen zusammen. Mehr ist nicht nötig.`),
      fixable.length > 1 && (proposal?.at === 'alle' ? proposalView('alle')
        : h('div.reihe', button('Alle Änderungen zeigen', () => propose('alle', { fix: fixable.map((check) => check.id) })))),
      h('ul.pruef', view.checks.map(checkRow)),
      groups.map((group) => [h('h2', group.name || 'Regeln'), h('ol.regeln', group.rules.map(ruleRow))]),
      view.file && [h('h2', 'Etwas Eigenes ergänzen'),
        kept.at === 'neu' ? h('div.regeln', ruleForm(null)) : h('div.reihe', button('Neue Regel', () => edit('neu'), { kind: 'still' })),
        h('p.leise.fuss', 'Alles steht in ', h('code', view.file), '. Du kannst die Datei auch selbst bearbeiten, die App liest sie dann neu ein.'),
        h('div.reihe', button('Datei öffnen', () => post(inVault('open'), { path: view.file }), { kind: 'still' }), button('Im Finder zeigen', () => post(inVault('reveal'), { path: view.file }), { kind: 'still' }))]);
  }

  draw();
  app.stage.look('rules');
  return { async changed() {
    app.stage.look('rules');
    if (proposal || (kept.at ?? null) !== null) return;
    await refresh();
  } };
}
