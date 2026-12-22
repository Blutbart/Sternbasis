// Neues hineingeben: Dateien ablegen oder etwas aufschreiben. Das Original landet unverändert in raw/, Claude arbeitet es ein.
import { $, api, basename, button, bytes, h, icon, notify, plural, post, shell, show, tellShell } from './basis.js';
import { claudeMissing } from './frage.js';
import { app, choose, go, inBrain, inVault, isBrain, isDevice, originalHref, remember, route, runHref } from './zustand.js';

const LARGEST = 100 * 1024 * 1024; // dieselbe Grenze wie im Kern (eingang.py)
const STATES = { liegt: 'liegt in raw', bekannt: 'lag schon in raw', kommt: 'wird abgelegt' };

let items = []; // was in dieser Sitzung dazukam: { name, state, path, brain }, bleibt beim Wechsel der Orte stehen
let draw = null; // zeichnet den offenen Ort neu

const here = () => items.filter((item) => item.brain === `${app.vault.id}/${app.brain.id}`);

/** Legt Dateien eine nach der anderen ab. */
async function add(files) {
  const brain = `${app.vault.id}/${app.brain.id}`;
  const fresh = [...files].map((file) => ({ file, name: file.name, brain, state: 'kommt', path: '' }));
  items = [...fresh, ...items];
  draw?.();
  for (const item of fresh) {
    try {
      if (item.file.size > LARGEST) throw new Error(`Größer als ${bytes(LARGEST)}. Leg die Datei selbst in raw.`);
      const { path, known } = await api('PUT', inBrain('inbox', { name: item.name }), item.file);
      Object.assign(item, { path, state: known ? 'bekannt' : 'liegt' });
    } catch (error) {
      Object.assign(item, { state: 'fehler', error: error.message });
    }
    delete item.file;
    draw?.();
  }
}

/** Dateien darf man überall im Fenster fallen lassen. */
export function acceptDrops() {
  const wanted = (e) => !isDevice() && [...(e.dataTransfer?.types ?? [])].includes('Files');
  let depth = 0;
  const mark = (on) => {
    document.body.dataset.ablage = isBrain() ? `Loslassen legt es in „${app.brain.name}“ ab` : 'Wähle zuerst oben ein Brain';
    document.body.classList.toggle('ablegen', on);
  };
  addEventListener('dragenter', (e) => {
    if (wanted(e)) mark(++depth > 0);
  });
  addEventListener('dragleave', (e) => {
    if (wanted(e)) mark(--depth > 0);
  });
  addEventListener('dragover', (e) => {
    if (wanted(e)) e.preventDefault();
  });
  addEventListener('drop', (e) => {
    depth = 0;
    mark(false);
    if (!wanted(e)) return;
    e.preventDefault();
    const entries = [...e.dataTransfer.items].map((item) => item.webkitGetAsEntry?.()), files = [...e.dataTransfer.files].filter((_, i) => !entries[i]?.isDirectory);
    if (entries.some((entry) => entry?.isDirectory)) notify('Ganze Ordner bindest du oben beim Namen des Brains unter „Ordner einbinden“ ein.');
    if (!files.length) return;
    if (!isBrain()) return notify('Wähle zuerst oben ein Brain. Dann weiß Claude, wohin das Neue gehört.');
    if (route().name !== 'eingang') go('#/eingang');
    add(files);
  });
}

export function openInbox(room, { alive }) {
  const small = document.body.classList.contains('klein');
  const picker = h('input', { type: 'file', multiple: true, hidden: true, onchange: () => {
    add(picker.files);
    picker.value = '';
  } });
  const title = h('input.eingabe', { type: 'text', placeholder: 'Überschrift (darf leer bleiben)', 'aria-label': 'Überschrift' });
  const text = h('textarea', { rows: small ? '4' : '6', placeholder: 'Etwas aufschreiben oder hineinkopieren', 'aria-label': 'Text' });
  const target = h('div'), list = h('div'), actions = h('div.reihe');

  function choice() {
    const brains = app.info.vaults.flatMap((vault) => vault.brains.filter((b) => b.kind === 'brain').map((brain) => ({ vault, brain })));
    if (!small || brains.length < 2) return h('p.leise', 'Es kommt in ', h('b', app.brain.name), '. Das Original bleibt unverändert in raw, Claude schreibt daraus die passenden Seiten.');
    return h('label.felder', 'Es kommt in ', h('select', { onchange: (e) => {
      const { vault, brain } = brains[e.target.value];
      choose(vault.id, brain.id);
      remember({ active_vault: vault.id, active_brain: brain.id }).catch((error) => notify(error.message));
      drawList();
    } }, brains.map(({ vault, brain }, i) => h('option', { value: String(i), selected: vault === app.vault && brain === app.brain }, brain.name))));
  }

  async function keepText() {
    if (!text.value.trim()) return;
    const { path } = await post(inVault('inbox/note'), { brain: app.brain.id, title: title.value.trim(), text: text.value });
    items = [{ name: basename(path), brain: `${app.vault.id}/${app.brain.id}`, state: 'liegt', path }, ...items];
    text.value = title.value = '';
    drawList();
  }

  async function work() {
    await keepText();
    const paths = here().filter((item) => item.path && !item.done).map((item) => item.path);
    if (!paths.length) throw new Error('Leg zuerst etwas hinein.');
    const { run, wartet } = await post(inVault('inbox/work'), { brain: app.brain.id, paths });
    items.forEach((item) => { if (paths.includes(item.path)) item.done = true; });
    notify(wartet ? 'Claude arbeitet gerade. Das Neue kommt gleich danach dran.' : 'Claude arbeitet es ein.');
    if (small) return void setTimeout(() => tellShell('closeCapture'), 900);
    if (run) go(runHref(run.id));
    else drawList();
  }

  async function onlyKeep() {
    if (!text.value.trim() && !here().length) throw new Error('Leg zuerst etwas hinein.');
    await keepText();
    notify('Liegt in raw. Claude arbeitet es beim nächsten Lauf ein.');
    if (small) setTimeout(() => tellShell('closeCapture'), 900);
  }

  function drawList() {
    if (!alive()) return;
    const rows = here(), waiting = app.scene?.loose.size ?? 0;
    show(list, rows.length > 0 && h('ul.liste', rows.map((item) => h('li', h(item.path ? 'a.zeile' : 'div.zeile', { href: item.path ? originalHref(item.path) : null }, h('b', item.name),
      h(item.state === 'fehler' ? 'span.fehlt' : 'span', item.done ? 'wird eingearbeitet' : item.error ?? STATES[item.state]))))));
    show(actions, button('Einarbeiten', work), button('Nur ablegen', onlyKeep, { kind: 'still' }),
      !small && !rows.length && waiting > 0 && h('a.leise', { href: '#/originale' }, `${plural(waiting, 'Original wartet', 'Originale warten')} noch`));
  }

  const drawTarget = () => show(target, choice());
  show(room, h('h1', 'Neues hineingeben'), !small && claudeMissing(), target,
    h('button.ablage', { type: 'button', onclick: () => picker.click() }, icon('plus'), h('span', h('b', small ? 'Dateien ablegen' : 'Dateien hier ablegen'), h('small', 'oder klicken und auswählen'))), picker,
    title, text, list, actions);
  draw = drawList;
  drawTarget();
  drawList();
  app.stage.look('home');
  if (shell) text.focus({ preventScroll: true });
  text.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) $('.knopf', actions).click();
  });
  return { changed() {
    drawTarget(); // vielleicht ist ein Brain dazugekommen
    drawList();
  }, leave: () => { draw = null; } };
}
