// Neues Brain anlegen oder einen vorhandenen Ordner einbinden. Angelegt wird erst, wenn die Vorschau bestätigt ist.
import { $, basename, button, copy, diffView, h, icon, notify, post, shell, show, tellShell } from './basis.js';
import { dot } from './bereich.js';
import { openBrain } from './app.js';
import { areaColor } from './farben.js';
import { ai, app, draft, loadInfo } from './zustand.js';

const KINDS = [['privat', 'Privat'], ['dienstlich', 'Dienstlich'], ['allgemein', 'Beides oder etwas anderes']];

/** Ein Ordner auf dem Mac: in der App über den Auswahldialog, im Browser als Pfad zum Eintippen. */
function folderField(label, value, changed) {
  const field = h('input.eingabe', { type: 'text', value, placeholder: '/Users/…', spellcheck: 'false', 'aria-label': label, oninput: () => changed(field.value.trim()) });
  const onPick = (e) => {
    field.value = e.detail;
    changed(e.detail);
  };
  addEventListener('ordner', onPick);
  const node = h('div.feld', h('span', label), h('div.reihe', field, shell && button('Auswählen', () => tellShell('pickFolder', { start: field.value }), { kind: 'still' })));
  return { node, leave: () => removeEventListener('ordner', onPick) };
}

/** Wartet, bis der Ordner neu eingelesen ist und die App das neue Brain kennt. */
async function arrival(vaultId, brainId) {
  for (let tries = 0; tries < 200; tries++) {
    await loadInfo();
    if (app.info.vaults.find((vault) => vault.id === vaultId)?.brains.some((brain) => brain.id === brainId)) return;
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
}

export function openNew(room, context) {
  return context.rest === 'ordner' ? openFolder(room, context) : openBrainForm(room, context);
}

// --- #/neu/ordner -----------------------------------------------------------------------------------------------------
function openFolder(room, { query }) {
  const first = !app.info.vaults.length;
  let path = query.get('pfad') ?? '';
  const name = h('input.eingabe', { type: 'text', placeholder: path ? basename(path) : 'wie der Ordner', 'aria-label': 'Name in der App' });
  const folder = folderField('Ordner', path, (next) => {
    path = next;
    name.placeholder = basename(next) || 'wie der Ordner';
  });
  show(room, h('h1', 'Ordner einbinden'),
    h('p', 'Jeder Ordner mit Markdown-Dateien geht, auch ein Obsidian-Vault oder ein Ordner auf der NAS. Sternbasis liest ihn ein. Geändert wird darin nur etwas, wenn du es auslöst.'),
    folder.node, h('label.feld', h('span', 'Name in der App'), name),
    h('div.reihe', button('Einbinden', async () => {
      if (!path) throw new Error('Wähl zuerst einen Ordner.');
      const { id } = await post('/api/vaults', { path, name: name.value.trim() });
      await loadInfo();
      await openBrain(id, null, '#/');
      notify('Eingebunden. Der Ordner wird jetzt eingelesen.');
    }), h('a.knopf.still', { href: first ? '#/neu' : '#/' }, first ? 'Lieber ein neues Brain' : 'Abbrechen')),
    h('p.leise.fuss', 'Liegt darin schon ein Ordner mit „wiki“ und Regeln, erkennt Sternbasis ihn als eigenes Brain.'));
  app.stage.look('home');
  return { leave: folder.leave };
}

// --- #/neu ---------------------------------------------------------------------------------------------------------------
function openBrainForm(room, { alive }) {
  const vaults = app.info.vaults.filter((vault) => vault.reachable), first = !app.info.vaults.length;
  const kept = draft('neu'), form = kept.form ??= { name: '', purpose: '', kind: 'privat', areas: [], place: vaults.find((v) => v === app.vault)?.id ?? vaults[0]?.id ?? '', path: '', weekly: true };
  if (form.place && !vaults.some((v) => v.id === form.place)) form.place = vaults[0]?.id ?? ''; // ist inzwischen getrennt
  let sketch = { areas: [], region: '' }, plan = null, turn = 0;
  const chips = h('div.faden'), below = h('div');

  // --- Bereiche: Die Station teilt sich beim Tippen auf ----------------------------------------------------------------------
  async function split(fresh = []) {
    const now = ++turn;
    try {
      const next = await post('/api/brains/sketch', { areas: form.areas });
      if (!alive() || now !== turn) return;
      sketch = next;
      form.areas = next.areas.map((area) => area.name);
    } catch (error) {
      if (!alive() || now !== turn) return;
      form.areas = sketch.areas.map((area) => area.name);
      if (!areaField.value) areaField.value = fresh.join(', '); // zum Verbessern
      notify(error.message);
    }
    drawAreas();
    app.stage.preview(sketch.areas, sketch.region);
  }

  function drawAreas() {
    show(chips, sketch.areas.map((area) => h('button', { type: 'button', title: `${area.name} entfernen`, 'aria-label': `${area.name} entfernen`, onclick: () => {
      form.areas = form.areas.filter((name) => name !== area.name);
      plan = null;
      drawPlan();
      split();
    } }, dot(areaColor(area.color)), area.name, icon('close'))));
  }

  const areaField = h('input.eingabe', { type: 'text', placeholder: 'Zum Beispiel Haus, Garten, Finanzen', 'aria-label': 'Bereich hinzufügen', autocomplete: 'off' });
  function takeAreas() {
    const names = areaField.value.split(',').map((name) => name.trim()).filter(Boolean);
    areaField.value = '';
    if (!names.length) return;
    changedForm({ areas: [...new Set([...form.areas, ...names])] }); // baut den Knopf darunter nicht neu, sonst ginge der Klick ins Leere, der das Feld verlässt
    split(names);
  }
  areaField.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || e.isComposing) return;
    e.preventDefault();
    takeAreas();
  });
  areaField.addEventListener('input', () => {
    if (areaField.value.includes(',')) takeAreas();
  });
  areaField.addEventListener('blur', takeAreas);

  // --- Vorschau und Anlegen ---------------------------------------------------------------------------------------------------
  const changedForm = (changes) => {
    Object.assign(form, changes);
    if (plan) {
      plan = null;
      drawPlan();
    }
  };

  async function preview() {
    takeAreas();
    const { name, purpose, kind, areas, place, path } = form;
    if (!name.trim()) throw new Error('Gib dem Brain zuerst einen Namen.');
    if (!place && !path) throw new Error('Wähl zuerst aus, wo es liegen soll.');
    plan = await post('/api/brains/preview', { name, purpose, kind, areas, ...(place ? { vault: place, folder: '' } : { path }) });
    if (!alive()) return;
    drawPlan();
    $('.anlegen', below)?.scrollIntoView({ block: 'nearest' });
  }

  async function create() {
    const made = await post('/api/brains', { id: plan.id, weekly: form.weekly });
    delete kept.form;
    await arrival(made.vault, made.brain);
    await openBrain(made.vault, made.brain, '#/eingang');
    notify(`„${form.name.trim()}“ ist angelegt. Gib jetzt etwas hinein.`);
  }

  function drawPlan() {
    if (!plan) return show(below, h('div.reihe', button('Zeigen, was angelegt wird', preview), first && h('a.knopf.still', { href: '#/neu/ordner' }, 'Vorhandenen Ordner einbinden')));
    if (!plan.id) return show(below, h('p.hinweis', 'Dort ist schon alles da. Binde den Ordner einfach ein.'));
    const { id, programm } = app.info.ki, fresh = plan.files.filter((file) => file.new), changed = plan.files.filter((file) => !file.new);
    return show(below, h('section.anlegen', h('h2', plan.exists ? 'Das kommt in den vorhandenen Ordner dazu' : 'Das wird angelegt'), h('p.datei', plan.folder),
      h('ul.dateien', h('li', 'raw', h('span', 'für deine Originale')), fresh.map((file) => h('li', h('details', h('summary', file.path), diffView(file.diff))))),
      changed.map((file) => [h('p', `Damit ${ai()} die Regeln auch von hier aus findet, kommt ein Absatz in `, h('code', file.path), ':'), diffView(file.diff)]),
      h('details', h('summary', `Startest du ${programm} auch in ganz anderen Ordnern?`), h('p', 'Dann kopier diesen Satz in deine persönliche ', h('code', id === 'chatgpt' ? '~/.codex/AGENTS.md' : '~/.claude/CLAUDE.md'), '. Die App ändert sie nicht selbst.'), h('blockquote', plan.outside),
        h('div.reihe', button('Kopieren', () => copy(plan.outside), { kind: 'still' }))),
      h('div.reihe', button('Anlegen', create), button('Noch etwas ändern', () => {
        plan = null;
        drawPlan();
      }, { kind: 'still' }))));
  }

  // --- Formular ------------------------------------------------------------------------------------------------------------------
  const folder = folderField('Ordner, in dem es liegen soll', form.path, (path) => changedForm({ path }));
  const own = h('div', { hidden: Boolean(form.place) }, folder.node);
  const radio = (group, value, label, on, pick) => h('label', h('input', { type: 'radio', name: group, value, checked: on, onchange: pick }), h('span', label));
  const name = h('input.eingabe', { type: 'text', placeholder: 'Zum Beispiel Zuhause', maxlength: '80', value: form.name, oninput: (e) => changedForm({ name: e.target.value }) });

  show(room, h('h1', first ? 'Dein erstes Brain' : 'Neues Brain'),
    h('p', first ? [`Sternbasis zeigt dir dein Wissen und hält es mit ${ai()} aktuell. Leg es hier an oder `, h('a', { href: '#/neu/ordner' }, 'binde einen Ordner ein'), ', den du schon hast.']
      : `Zwei Ordner genügen: raw für deine Originale und wiki für das Wissen, das ${ai()} daraus aufbaut. Dazu Startseite, Index, Log und Regeln, die in jeder Sitzung gelten.`),
    h('label.feld', h('span', 'Name'), name),
    h('label.feld', h('span', 'Worum geht es?'), h('input.eingabe', { type: 'text', maxlength: '300', placeholder: `Ein Satz, damit ${ai()} weiß, was hierher gehört`, value: form.purpose, oninput: (e) => changedForm({ purpose: e.target.value }) })),
    h('fieldset', h('legend', 'Was kommt hinein?'), KINDS.map(([value, label]) => radio('art', value, label, form.kind === value, () => changedForm({ kind: value })))),
    h('div.feld', h('span', 'Bereiche, mit denen es anfängt'), areaField, h('small', `Weitere legt ${ai()} an, sobald sie gebraucht werden.`)), chips,
    vaults.length > 0 && h('fieldset', h('legend', 'Wo soll es liegen?'), vaults.map((vault) => radio('ort', vault.id, `In ${vault.name}`, form.place === vault.id, () => {
      own.hidden = true;
      changedForm({ place: vault.id });
    })), radio('ort', '', 'An einem anderen Ort', !form.place, () => {
      own.hidden = false;
      changedForm({ place: '' });
    })), own,
    h('label.schalter', h('input', { type: 'checkbox', checked: form.weekly, onchange: (e) => { form.weekly = e.target.checked; } }), h('span', 'Jede Woche von selbst aufräumen', h('small', `Sonntag um 20 Uhr, mit deinem ${ai()}-Abo. Du änderst das später unter Pflege.`))),
    below);
  drawPlan();
  app.stage.look('new');
  split();
  name.focus({ preventScroll: true });
  return { leave: folder.leave, changed() { // neu eingelesen oder in die andere Welt gewechselt
    app.stage.look('new');
    app.stage.preview(sketch.areas, sketch.region);
  } };
}
