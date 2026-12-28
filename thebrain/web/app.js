// Einstieg: Kopf, Orte, Tafel, Menüs und der Takt, in dem die Oberfläche beim Kern nachfragt.
import { $, $$, ApiError, button, dayOf, get, h, icon, longDate, moment, notify, plural, post, redraw, shell, show, tellShell, today } from './basis.js';
import { endScene, followRules, followRuns, followTools } from './alltag.js';
import { openArea, openShelf } from './bereich.js';
import { createStage } from './buehne.js';
import { acceptDrops, openInbox } from './eingang.js';
import { openSettings } from './einstellungen.js';
import { playEvent } from './ereignisse.js';
import { applyColors } from './farben.js';
import { openFind } from './finden.js';
import { openQuestion, openQuestions } from './frage.js';
import { pairing, welcome } from './geraet.js';
import { openHelp } from './hilfe.js';
import { createList } from './liste.js';
import { openNew } from './neu.js';
import { openCare, openRun } from './pflege.js';
import { openRules } from './regeln.js';
import { openOriginal, openPage } from './seite.js';
import { openSearch } from './suche.js';
import { peek } from './vorblick.js';
import { greet } from './willkommen.js';
import { liftOff } from './wechsel.js';
import { timeTravel } from './zeit.js';
import { app, areaHref, choose, go, inBrain, isBrain, isDevice, loadInfo, loadScene, look, nameOf, originalHref, pageHref, pages, remember, route, runHref } from './zustand.js';

/** Alle Orte. width: Breite der Tafel, nav: Eintrag oben, mac: nur am Mac, brain: nur in einem Brain. */
const PLACES = {
  station: { nav: 'station' },
  alle: { open: openArea, width: 440 },
  bereich: { open: openArea, width: 440 },
  quellen: { open: openShelf, width: 440 },
  originale: { open: openShelf, width: 440 },
  archiv: { open: openShelf, width: 440 },
  seite: { open: openPage, width: 580, wide: true },
  original: { open: openOriginal, width: 480 },
  suche: { open: openSearch, width: 480 },
  fragen: { open: openQuestions, width: 560, nav: 'fragen' },
  frage: { open: openQuestion, width: 600, nav: 'fragen', wide: true },
  regeln: { open: openRules, width: 620, nav: 'regeln', mac: true, brain: true },
  pflege: { open: openCare, width: 600, nav: 'pflege', mac: true, brain: true },
  lauf: { open: openRun, width: 600, nav: 'pflege', mac: true },
  eingang: { open: openInbox, width: 520, mac: true, brain: true },
  neu: { open: openNew, width: 540, mac: true },
  einstellungen: { open: openSettings, width: 660, mac: true },
  hilfe: { open: openHelp, width: 700, wide: true },
  ereignis: { play: playEvent },
};

const panel = $('#tafel'), body = document.body;
const small = route().query.has('klein'); // kleines Fenster der Mac-App: nur „Neues hineingeben“
let current = null, turns = 0;
const scrolled = new Map(); // wie weit eine Liste gelesen war, wenn man zu ihr zurückkommt

// --- Aussehen ----------------------------------------------------------------------------------------------------------------
const darkness = matchMedia('(prefers-color-scheme: dark)');

function applyLook() {
  const { theme: wanted, reading, names, motion, glass } = look();
  const theme = wanted === 'system' ? (darkness.matches ? 'dark' : 'light') : wanted;
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.reading = reading;
  applyColors(theme);
  body.classList.toggle('ruhig', !motion);
  if (!small) tellShell('setAppearance', { theme: wanted }); // die Titelleiste passt sich an
  $('#namenknopf').setAttribute('aria-pressed', String(names));
  const { stage } = app;
  if (!stage) return;
  stage.setTheme(theme)?.catch(() => {
    notify(`Die Bilder der Station ließen sich nicht laden.${stage.ready ? '' : ' Dein Brain steht jetzt als Liste da.'}`);
    if (!stage.ready && app.stage === stage) setView('liste', false);
  });
  stage.setMotion(motion);
  if (!motion || !look().scenes) endScene();
  stage.setNames(names);
  if (route().name === 'station') stage.setGlass(glass / 100);
}

export async function changeLook(changes) {
  await remember({ appearance: changes });
  applyLook();
}

const turnLight = () => changeLook({ theme: document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark' });
const turnNames = () => changeLook({ names: !look().names });

// --- Orte -----------------------------------------------------------------------------------------------------------------------
async function enter() {
  const { name, rest, query } = route(), place = placeOf(name), turn = ++turns, back = wentBack();
  current?.leave?.();
  current = null;
  closeMenu();
  timeTravel.end();
  for (const a of $$('#orte a')) {
    if (a.dataset.ort === (place.nav ?? 'station')) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  }
  body.classList.toggle('offen', Boolean(place.open));
  greetNew();
  if (place.play && heading === 'gehirn') { // Ereignisse spielen an der Station, danach geht es zurück
    lent = true; // schon jetzt: Wer den Ort verlässt, während die Station noch lädt, will auch ins Gehirn zurück
    await setView('station', false);
    if (turn !== turns) return;
    lent &&= app.stage === stages.station;
  } else if (!place.play && lent) {
    lent = false;
    setView('gehirn', false);
  }
  if (!place.open) {
    app.stage.look('home');
    showStatus();
    if (!place.play) return;
    const alive = () => turn === turns;
    try {
      const playing = await place.play(rest, { alive });
      if (!alive()) playing?.leave();
      else if (playing) current = playing;
      else go('#/');
    } catch (error) {
      notify(error.message);
      if (alive()) go('#/');
    }
    return;
  }
  const room = h('div.ort', { 'data-ort': name });
  document.documentElement.style.setProperty('--breit', `${place.width}px`);
  if (!place.wide) body.classList.remove('weit');
  body.classList.remove('hoch');
  show(panel, h('div.oben', place.wide && wideButton(), h('a.rund', { href: '#/', 'aria-label': 'Schließen', title: 'Schließen' }, icon('close'))), room);
  panel.scrollTop = 0;
  app.stage.panelMoved();
  const alive = () => turn === turns;
  try {
    const result = await place.open(room, { rest, query, name, alive });
    if (!alive()) return result?.leave?.();
    current = result ?? {};
  } catch (error) {
    if (!alive()) return;
    show(room, h('h1', 'Das ging nicht'), h('p.leise', error.message));
  }
  if (back) panel.scrollTop = scrolled.get(location.hash) ?? 0;
  else if (!room.contains(document.activeElement)) panel.focus({ preventScroll: true });
}

/** Noch kein Ordner eingebunden, und die Station ist zu sehen */
const greetNew = () => greet(route().name === 'station' && firstDay());
const firstDay = () => !app.info.vaults.length && !isDevice() && !small && app.stage === stages.station;

function placeOf(name) {
  const place = PLACES[name] ?? PLACES.station;
  if (place.mac && isDevice()) return PLACES.station;
  if (place.brain && !isBrain()) return { ...place, open: chooseBrain };
  return place;
}

/** War diese Adresse schon einmal offen, ging es im Verlauf zurück oder vor. */
function wentBack() {
  const known = Boolean(history.state?.known);
  history.replaceState({ known: true }, '');
  return known;
}

panel.addEventListener('scroll', () => {
  if (panel.firstChild) scrolled.set(location.hash, panel.scrollTop);
  if (panel.scrollTop > 40) body.classList.add('hoch'); // auf dem iPhone: Wer liest, bekommt mehr Platz
}, { passive: true });

function wideButton() {
  return h('button.rund', { type: 'button', 'aria-label': 'Breiter lesen', title: 'Breiter lesen', onclick: () => {
    body.classList.toggle('weit');
    body.classList.toggle('hoch');
    app.stage.panelMoved();
  } }, icon('wide'));
}

/** Regeln, Pflege und Neues gehören immer zu einem Brain, nicht zum ganzen Ordner. */
function chooseBrain(room) {
  const brains = app.vault?.brains.filter((b) => b.kind === 'brain') ?? [];
  show(room, h('h1', 'Welches Brain?'),
    h('p', brains.length ? 'Regeln, Pflege und Neues gehören immer zu einem Brain. Du siehst gerade den ganzen Ordner.'
      : 'Dieser Ordner hat noch kein Brain mit eigenen Regeln. Lege eines an, deine Dateien bleiben dabei, wie sie sind.'),
    h('ul.liste', brains.map((b) => h('li', h('button', { type: 'button', onclick: () => openBrain(app.vault.id, b.id) }, h('b', b.name), h('span', plural(b.pages, 'Seite', 'Seiten')))))),
    h('div.reihe', h('a.knopf', { class: brains.length ? 'knopf still' : 'knopf', href: '#/neu' }, 'Neues Brain anlegen')));
  app.stage.look('home');
}

export async function openBrain(vaultId, brainId, href = location.hash || '#/') {
  choose(vaultId, brainId);
  remember({ active_vault: vaultId, active_brain: brainId }).catch((error) => notify(error.message));
  if (!(await loadScene())) return;
  showContent();
  go(href);
}

function showContent() {
  show($('#wahl'), app.brain ? [h('span', app.brain.kind === 'brain' ? app.brain.name : app.vault.name), icon('down')] : null);
  app.stage.setContent(app.scene);
  show($('#leisten'), app.scene.areas.map((a) => h('a', { href: areaHref(a.key) }, h('span.punkt', { color: a.color < 0 ? 'var(--b-rest)' : `var(--b${a.color})` }), a.name)));
  $('#zeitknopf').hidden = pages().length < 2;
  news = null;
  showStatus();
  loadNews();
}

// --- Klick auf die Station -----------------------------------------------------------------------------------------------------------
function openFromStage(hit) {
  if (hit?.point) go(hit.point.kind === 'raw' ? originalHref(hit.point.id) : pageHref(hit.point.id));
  else if (hit) go(hit.href ?? areaHref(app.scene.areas[hit.area].key));
  else if (body.classList.contains('offen') && innerWidth > 820) go('#/');
}

/** In der Tafel über einem Verweis: Die Station zeigt, wo die Seite sitzt, und im Text erscheint ein Vorblick. */
panel.addEventListener('pointerover', (e) => {
  const link = e.target.closest('[data-note]'), id = link?.dataset.note;
  app.stage?.pointTo(id ? app.scene.byId.get(id) ?? null : null);
  peek(e.pointerType === 'mouse' && link?.matches('.lesen a, .faden a') ? link : null);
});
panel.addEventListener('pointerleave', () => {
  app.stage?.pointTo(null);
  peek(null);
});
panel.addEventListener('scroll', () => peek(null), { capture: true, passive: true });

// --- Lage unten links ----------------------------------------------------------------------------------------------------------------
let news = null; // offene Fragen und Stellen in den Regeln, die einen Blick brauchen

async function loadNews() {
  if (isDevice() || !isBrain() || !app.vault.indexed) return;
  const turn = app.scene;
  try {
    const [care, rules] = await Promise.all([get(inBrain('care')), get(inBrain('rules'))]);
    if (turn !== app.scene) return;
    news = { questions: care.questions.length, next: care.plan.an ? care.plan.naechster : '', rules: rules.checks.filter((c) => !c.ok).length };
    showStatus();
    followRules(rules);
  } catch {
    news = null; // Ordner nicht erreichbar: Das steht schon in der Lage
  }
}

const ofBrain = (entry) => entry.vault === app.vault?.id && entry.brain === app.brain?.id;
const NUMBERS = ['Keine', 'Eine', 'Zwei', 'Drei', 'Vier', 'Fünf', 'Sechs', 'Sieben', 'Acht', 'Neun', 'Zehn', 'Elf', 'Zwölf'];
const counted = (n, one, many) => `${NUMBERS[n] ?? n} ${n === 1 ? one : many}`;

/** Schreibt die Lage nur neu hin, wenn sie sich geändert hat. Sonst liest die Bedienungshilfe sie dauernd vor, und ein Klick geht ins Leere. */
function tell(...parts) {
  const box = $('#lage'), next = h('div', null, ...parts);
  if (next.innerHTML !== box.innerHTML) redraw(box, () => box.replaceChildren(...next.childNodes));
}

function showStatus() {
  const { vault } = app, a = (href, ...text) => h('a', { href }, ...text);
  if (!vault) return tell(isDevice() ? 'Hier ist noch nichts zu sehen. Wähl am Mac unter Einstellungen, iPhone und iPad aus, welche Brains dieses Gerät zeigt.' : null);
  if (vault.running) return tell(vault.total ? `${vault.name} wird eingelesen, ${vault.done} von ${plural(vault.total, 'Seite', 'Seiten')}.` : `${vault.name} wird eingelesen.`);
  const run = app.runs.find(ofBrain) ?? app.runs[0], parts = [];
  if (app.info.notstand !== undefined) parts.push(`${app.info.nas_grund || 'Die NAS ist gerade nicht erreichbar.'} Du siehst den Stand dieses Macs${app.info.notstand && ` von ${moment(app.info.notstand)}`}. Ändern geht erst wieder, wenn sie ${app.info.nas_grund ? 'diesen Mac kennt' : 'da ist'}.`);
  else if (!vault.reachable) parts.push('Der Ordner ist gerade nicht verbunden. Du siehst den Stand vom letzten Einlesen.');
  if (run) parts.push([a(run.kind === 'frage' ? `#/frage/${run.id}` : runHref(run.id), run.checking ? 'Der Lauf wird geprüft' : run.title), run.step ? `: ${run.step}` : '.']);
  else if (app.scene.written) {
    const fresh = pages().filter((p) => p.updated >= today()).length, week = pages().filter((p) => p.updated > today() - 7).length;
    if (fresh) parts.push([a('#/alle', counted(fresh, 'Seite', 'Seiten')), ` ${fresh === 1 ? 'wurde' : 'wurden'} heute gepflegt.`]);
    else if (week) parts.push([a('#/alle', counted(week, 'Seite', 'Seiten')), ` ${week === 1 ? 'wurde' : 'wurden'} in den letzten sieben Tagen gepflegt.`]);
  } else if (vault.indexed) parts.push(['Hier liegt noch keine Seite. ', !isDevice() && a('#/eingang', 'Gib etwas hinein'), !isDevice() && '.']);
  if (news?.questions) parts.push([a('#/pflege', counted(news.questions, 'Frage', 'Fragen')), ` ${news.questions === 1 ? 'wartet' : 'warten'} auf dich.`]);
  if (news?.rules) parts.push([a('#/regeln', counted(news.rules, 'Stelle', 'Stellen')), ` in den Regeln ${news.rules === 1 ? 'braucht' : 'brauchen'} deinen Blick.`]);
  if (!run && news && !news.questions && !news.rules && news.next) parts.push(`Nächste Pflege: ${moment(news.next)}.`);
  return tell(parts.map((part, i) => [i > 0 && ' ', part]));
}

// --- Takt: Was hat sich im Kern getan? ---------------------------------------------------------------------------------------------------
let timer = 0, misses = 0, pulsing = false, first = true;

async function pulse() {
  clearTimeout(timer);
  if (pulsing) return;
  pulsing = true;
  try {
    await take(await get('/api/pulse'));
    misses = 0;
  } catch (error) {
    if (error.status === 401) return location.reload();
    if (!(error instanceof ApiError)) throw error;
    if (++misses === 3) tell(error.message);
  } finally {
    pulsing = false;
    const busy = app.runs.length || app.vault?.running;
    timer = setTimeout(pulse, document.hidden ? 30000 : busy ? 1000 : 3000);
  }
}

async function take(answer) {
  const before = app.runs.map((run) => run.id);
  Object.assign(app, { runs: answer.runs, waiting: answer.waiting });
  const unknown = Object.keys(answer.vaults).length !== app.info.vaults.length || app.info.vaults.some((v) => !answer.vaults[v.id]);
  for (const vault of app.info.vaults) Object.assign(vault, answer.vaults[vault.id]);
  const other = !app.vault?.running && (app.vault?.gen ?? '') !== app.scene.gen;
  const moved = answer.notstand !== (app.info.notstand !== undefined); // die NAS ist weg oder wieder da
  // Woanders wurde die KI umgestellt, oder ihr Programm ist fertig geladen oder nicht mehr da. Einem iPhone sagt der Kern das zweite nicht.
  const { ki } = app.info, turned = [[ki, answer.ki, answer.da], [ki.fragen, answer.fragen, answer.fragen_da]].some(([known, id = known.id, da = known.da]) => id !== known.id || da !== known.da) || (answer.beide ?? ki.beide) !== ki.beide;
  if (unknown || other || moved || turned) await reload();
  if (moved) notify(answer.notstand ? 'Mit der NAS geht gerade nichts. Lesen und suchen geht weiter.' : 'Die NAS ist wieder da.');
  const mine = app.runs.filter(ofBrain), points = mine.flatMap((run) => run.changed).map((id) => app.scene.byId.get(id)).filter(Boolean);
  app.stage.setWork(mine.some((run) => !run.checking), points);
  followRuns(mine.filter((run) => !run.checking), first);
  first = false;
  const ended = before.filter((id) => !app.runs.some((run) => run.id === id));
  if (ended.length) loadNews();
  if (shell && !small) for (const id of ended) tellDone(id);
  if (body.classList.contains('offen')) current?.pulse?.();
  else showStatus();
}

/** Liegt das Fenster gerade nicht vorne, meldet die Mac-App, dass die KI fertig ist. */
async function tellDone(id) {
  try {
    const run = await get(`/api/runs/${id}`), result = run.meta?.ergebnis;
    const status = { done: result ? result.zusammenfassung : 'Fertig', cancelled: 'Abgebrochen' }[run.status]
      ?? (run.hilfe ? `Das Kontingent von ${nameOf(run.ki)} ist aufgebraucht. ${nameOf(run.hilfe)} kann einspringen.` : 'Nicht fertig geworden');
    tellShell('runDone', { title: run.title, status: status.slice(0, 180), ki: run.ki, notify: app.info.settings.notify });
  } catch {
    // Der Lauf ist schon aus der Liste gefallen: Dann gibt es nichts zu melden.
  }
}

/** Der Ordner wurde neu eingelesen oder ein Brain ist dazugekommen. */
export async function reload() {
  await loadInfo();
  if (!(await loadScene())) return;
  showContent();
  if (current?.changed) await current.changed();
  else if (!body.classList.contains('offen')) app.stage.look('home');
}

// --- Menüs -------------------------------------------------------------------------------------------------------------------------------------
const menu = $('#menue');
let opener = null;

/** items: [Beschriftung, Adresse oder Funktion, { below, on }], null = Trennlinie */
export function openMenu(anchor, items) {
  if (opener === anchor) return closeMenu();
  closeMenu();
  opener = anchor;
  anchor.setAttribute('aria-expanded', 'true');
  show(menu, items.filter((item) => item !== false).map((item) => {
    if (!item) return h('hr');
    const [label, target, { below, on } = {}] = item, inner = [on !== undefined && h('span.haken', on && icon('check')), h('span', label, below && h('small', below))];
    const props = { role: on === undefined ? 'menuitem' : 'menuitemcheckbox', 'aria-checked': on === undefined ? null : String(on) };
    if (typeof target === 'string') return h('a', { ...props, href: target, onclick: closeMenu }, inner);
    return h('button', { ...props, type: 'button', onclick: () => {
      closeMenu();
      Promise.resolve(target()).catch((error) => notify(error.message));
    } }, inner);
  }));
  menu.hidden = false;
  const r = anchor.getBoundingClientRect(), left = Math.max(12, Math.min(r.left, innerWidth - menu.offsetWidth - 12));
  menu.style.left = `${left}px`;
  menu.style.top = `${Math.min(r.bottom + 8, Math.max(12, innerHeight - menu.offsetHeight - 12))}px`;
  menu.querySelector('a, button')?.focus({ preventScroll: true });
}

function closeMenu() {
  if (!opener) return;
  menu.hidden = true;
  opener.removeAttribute('aria-expanded');
  if (menu.contains(document.activeElement)) opener.focus({ preventScroll: true });
  opener = null;
}

menu.addEventListener('keydown', (e) => {
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (!step) return;
  e.preventDefault();
  const list = $$('a, button', menu), at = list.indexOf(document.activeElement);
  list[(at + step + list.length) % list.length].focus();
});
document.addEventListener('pointerdown', (e) => {
  if (opener && !menu.contains(e.target) && !opener.contains(e.target)) closeMenu();
});

function brainItems() {
  const items = [];
  for (const vault of app.info.vaults) {
    const several = vault.brains.length > 1;
    for (const brain of vault.brains) {
      const whole = brain.kind !== 'brain', below = !vault.reachable ? 'gerade nicht verbunden' : `${plural(brain.pages, 'Seite', 'Seiten')}${app.info.vaults.length > 1 ? ` in ${vault.name}` : ''}`;
      items.push([whole ? (several ? `Alles in ${vault.name}` : vault.name) : brain.name, () => openBrain(vault.id, brain.id, '#/'),
        { below, on: vault === app.vault && brain === app.brain }]);
    }
  }
  if (!isDevice()) items.push(items.length ? null : false, ['Neues Brain', '#/neu'], ['Ordner einbinden', '#/neu/ordner']);
  return items;
}

function moreItems() {
  const gone = (button) => !$(button).offsetParent, list = app.stage === stages.liste, brain = app.stage === stages.gehirn; // was oben keinen Platz hat, steht hier
  return [
    ...(gone('#wahl') ? [...brainItems(), null] : []),
    ...(gone('#licht') ? [['Namen anzeigen', turnNames, { on: look().names }],
      [document.documentElement.dataset.theme === 'dark' ? 'Helle Ansicht' : 'Dunkle Ansicht', turnLight], null] : []),
    ['Station', () => setView('station'), { on: !list && !brain }],
    ['Gehirn', () => setView('gehirn'), { on: brain }],
    ['Liste', () => setView('liste'), { on: list }],
    null,
    !list && ['Die große Reise', '#/ereignis/reise', { below: 'Ein kleiner Würfel zeigt dir alles' }],
    !list && null,
    ['Alle Seiten', '#/alle'],
    app.scene.archive.length > 0 && ['Archiv', '#/archiv'],
    ['Zufällige Seite', randomPage],
    !isDevice() && app.vault && ['Neu einlesen', readAgain],
    null,
    !isDevice() && ['Einstellungen', '#/einstellungen'],
    ['Hilfe', '#/hilfe'],
  ];
}

export function randomPage() {
  const list = pages();
  if (!list.length) throw new Error('Hier liegt noch keine Seite.');
  go(pageHref(list[Math.floor(Math.random() * list.length)].id));
}

async function readAgain() {
  await post(`/api/v/${encodeURIComponent(app.vault.id)}/index`);
  notify('Der Ordner wird neu eingelesen.');
  pulse();
}

// --- Station, Gehirn oder Liste ----------------------------------------------------------------------------------------------------------------------------
const stages = { station: null, gehirn: null, liste: null }, builds = {};
let switches = 0, heading = '', lent = false; // heading: wohin der letzte Wechsel führt. lent: Für ein Ereignis steht gerade die Station da, gewählt ist das Gehirn
let started = false, wish = ''; // Das Menü der Mac-App antwortet früher als die Oberfläche: Eine Wahl von dort wartet, bis alles steht
let flying = null, shown = ['home']; // Lichter, die gerade unterwegs sind. Was zuletzt zu sehen sein sollte, siehe look() der Bühnen

/** Merkt sich, was die Bühne zeigt, damit die andere Welt nach dem Wechsel dasselbe zeigt. */
async function build(view) {
  const stage = await create(view);
  if (!stage) return stage;
  const { look: own } = stage;
  stage.look = (...what) => {
    shown = what;
    own(...what);
  };
  return stage;
}

async function create(view) {
  if (view === 'liste') return createList();
  const options = { open: openFromStage, lost: (slow) => {
    if (app.stage !== stages[view]) return;
    notify(slow ? 'Die Grafikkarte kommt nicht nach. Dein Brain steht jetzt als Liste da. Zurück geht es oben rechts im Menü.'
      : 'Die Grafikkarte antwortet nicht. Dein Brain steht jetzt als Liste da.');
    setView('liste', false);
  } };
  if (view === 'station') return createStage(options);
  const { createBrainStage } = await import('./gehirnbuehne.js');
  return createBrainStage(options);
}

/** Holt eine Bühne. Beim ersten Mal wird sie gebaut, danach geweckt. Liefert { stage } oder { why } */
async function raise(view) {
  try {
    stages[view] ??= await (builds[view] ??= build(view));
  } catch (error) {
    tellShell('jsError', { message: `3D: ${error.message}` });
    if (view === 'gehirn') return { why: `Das Gehirn lässt sich nicht zeigen. ${error.message}` };
  } finally {
    delete builds[view];
  }
  const stage = stages[view];
  if (!stage) return { why: 'Dieses Gerät kann das 3D-Bild nicht zeigen.' };
  const awake = !stage.rouse || (await stage.rouse());
  return awake && !stage.lost ? { stage } : { why: 'Die Grafikkarte antwortet noch nicht.' };
}

/** save: Das ist die neue Wahl. Sonst gilt es nur für jetzt, etwa beim Start oder für ein Ereignis. */
export async function setView(view, save = true) {
  if (save && !started) return void (wish = view);
  heading = view;
  if (save && view !== 'station' && PLACES[route().name]?.play) go('#/'); // Ereignisse gibt es nur an der Station
  const turn = ++switches, before = app.stage, calm = !look().motion || matchMedia('(prefers-reduced-motion: reduce)').matches, coarse = matchMedia('(pointer: coarse)').matches;
  if (save) lent = false;
  endScene();
  const flight = before?.lights && !before.lost && app.scene && stages[view] !== before && view !== 'liste' ? liftOff(before, { calm }) : null;
  if (flight && coarse) before.sleep(400); // auf iPhone und iPad ist nur für eine Welt Speicher da
  const { stage, why } = await raise(view);
  if (turn !== switches) {
    if (stage && stage !== app.stage && view !== heading) stage.sleep?.(coarse ? 0 : 60000); // überholt: Diese Welt sieht niemand
    return flight?.end();
  }
  if (!stage) {
    heading = Object.keys(stages).find((name) => stages[name] && stages[name] === before) ?? '';
    flight?.end();
    if (save || view === 'gehirn') notify(before ? why : `${why} Du siehst dein Brain als ${view === 'gehirn' ? 'Station' : 'Liste'}.`);
    if (!before) return setView(view === 'gehirn' ? 'station' : 'liste', false);
    if (before.rouse && !(await before.rouse())) return setView('liste', false);
    return void before.wake?.();
  }
  if (before && before !== stage) {
    timeTravel.end(); // die andere Welt fängt mit heute an
    flying?.end();
  }
  flying = flight ?? flying;
  app.stage = stage;
  body.classList.toggle('alsliste', view === 'liste');
  body.classList.toggle('imgehirn', view === 'gehirn');
  nameView(view);
  if (before !== stage) before?.sleep?.(coarse ? 0 : 60000);
  if (save) remember({ view }).catch((error) => notify(error.message));
  if (!app.scene) return;
  applyLook();
  greetNew();
  stage.setContent(app.scene);
  const [name, what] = shown;
  stage.look(name, app.scene.byId.get(what?.id) ?? what);
  await current?.changed?.();
  await flight?.land(stage);
}

/** Knopf, Regler und erster Ort heißen nach der Welt, die gerade zu sehen ist. */
function nameView(view) {
  const brain = view === 'gehirn', other = brain ? 'Zur Station wechseln' : 'Zum Gehirn wechseln', button = $('#weltknopf');
  show(button, icon(brain ? 'station' : 'brain'));
  button.title = other;
  button.setAttribute('aria-label', other);
  $('#orte a').textContent = brain ? 'Gehirn' : 'Station';
  [$('#reglerlinks').textContent, $('#reglerrechts').textContent] = brain ? ['Gehirn', 'Straße'] : ['Hülle', 'Leitungen'];
  $('#glas').setAttribute('aria-label', brain ? 'Vom ganzen Gehirn bis auf die Straße heranfahren' : 'Von der Hülle zu den Leitungen überblenden');
}

const turnWorld = () => setView(app.stage === stages.gehirn ? 'station' : 'gehirn');

// --- Tasten und Kopfzeile -----------------------------------------------------------------------------------------------------------------------------------
document.addEventListener('keydown', (e) => {
  if (!app.stage) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    go('#/suche');
  } else if (e.key === 'Escape' && !e.defaultPrevented && !$('dialog[open]')) {
    if (small) tellShell('closeCapture'); // die Notiz bleibt stehen
    else if (opener) closeMenu();
    else if (timeTravel.running) timeTravel.end();
    else if (body.classList.contains('offen')) go(oneUp());
  }
});

function oneUp() {
  const { name, rest } = route(), point = name === 'seite' && app.scene.byId.get(rest);
  if (point?.kind === 'page') return areaHref(app.scene.areas[point.area].key);
  if (name === 'hilfe' && rest) return '#/hilfe';
  return { frage: '#/fragen', lauf: '#/pflege' }[name] ?? '#/';
}

function wireHeader() {
  for (const [id, name] of [['#suchen', 'search'], ['#neues', 'plus'], ['#namenknopf', 'eye'], ['#licht', 'light'], ['#mehr', 'menu'], ['#zeitknopf', 'clock']]) $(id).prepend(icon(name));
  $('#wahl').addEventListener('click', (e) => openMenu(e.currentTarget, brainItems()));
  $('#mehr').addEventListener('click', (e) => openMenu(e.currentTarget, moreItems()));
  $('#namenknopf').addEventListener('click', turnNames);
  $('#licht').addEventListener('click', turnLight);
  $('#zeitknopf').addEventListener('click', timeTravel.start); // nur ohne offene Tafel zu sehen
  $('#weltknopf').addEventListener('click', turnWorld);
  $('#orte a').addEventListener('click', () => route().name === 'station' && app.stage.overview?.()); // schon da: zurück zum ganzen Gehirn
  $('#glas').addEventListener('input', (e) => (app.stage.slide ?? app.stage.setGlass)(e.target.value / 100)); // im Gehirn fährt der Regler die Kamera heran
  $('#glas').addEventListener('change', (e) => app.stage.slide || remember({ appearance: { glass: Number(e.target.value) } }).catch((error) => notify(error.message)));
  darkness.addEventListener('change', applyLook);
}

// --- Mac-App -----------------------------------------------------------------------------------------------------------------------------------------------------
/** Diese Namen ruft mac/Sources/main.swift auf. */
window.TheBrain = {
  windowFocused: () => app.scene && (pulse(), followTools()), // kommt auch, bevor alles geladen ist
  notice: (text) => notify(text),
  go: (hash) => go(hash),
  reindex: () => readAgain().catch((error) => notify(error.message)),
  randomPage: () => {
    try {
      randomPage();
    } catch (error) {
      notify(error.message);
    }
  },
  setView: (view) => setView(view),
  toggleNames: () => turnNames().catch((error) => notify(error.message)),
  findInPage: () => openFind(),
  focusCapture: () => {
    if (route().name !== 'eingang') go('#/eingang?klein');
    $('textarea')?.focus();
    reload().then(applyLook).catch((error) => notify(error.message)); // das kleine Fenster war vielleicht lange zu
  },
  folderPicked: (path) => window.dispatchEvent(new CustomEvent('ordner', { detail: path })),
  folderDropped: (path) => go(`#/neu/ordner?pfad=${encodeURIComponent(path)}`),
};

/** Auf der NAS gilt der Schlüssel für Claude ein Jahr. Fehlt er oder läuft er bald ab, steht das beim Start da. */
function keyReminder(key) {
  if (!key || (key.da && !key.bald)) return;
  notify(key.da ? `Der Schlüssel für Claude läuft etwa am ${longDate(dayOf(key.bis))} ab. Wie du ihn erneuerst, steht unter „Einstellungen“, „KI“.`
    : 'Der Schlüssel für Claude fehlt auf der NAS. Wie du ihn einträgst, steht unter „Einstellungen“, „KI“.');
}

// --- Start --------------------------------------------------------------------------------------------------------------------------------------------------------
async function start() {
  document.documentElement.dataset.theme = darkness.matches ? 'dark' : 'light'; // bis die eigene Wahl bekannt ist
  body.classList.toggle('klein', small);
  body.classList.toggle('imfenster', Boolean(shell));
  try {
    await loadInfo();
  } catch (error) {
    if (error.status === 401) return pairing(panel, 'Dieses Gerät ist noch nicht gekoppelt.');
    throw error;
  }
  applyLook();
  body.classList.toggle('geraet', isDevice());
  if (isDevice()) await welcome(panel);
  wireHeader();
  acceptDrops();
  if (small) {
    app.stage = createList();
    await loadScene();
  } else {
    const { view } = app.info.state;
    await setView(isDevice() && view === 'gehirn' ? 'station' : view, false); // iPhone und iPad beginnen mit der Station
    await loadScene();
    showContent();
    applyLook();
  }
  addEventListener('hashchange', enter);
  if (!app.info.vaults.length && !isDevice() && !firstDay() && route().name === 'station') history.replaceState(null, '', '#/neu');
  await enter();
  body.classList.remove('laedt');
  if (app.info.error) notify(app.info.error);
  else keyReminder(app.info.schluessel);
  tellShell('uiReady');
  started = true;
  if (wish) setView(wish);
  timer = setTimeout(pulse, 1000);
  if (!small) setTimeout(followTools, 5000); // erst soll die Station dastehen
}

start().catch((error) => {
  body.classList.remove('laedt');
  body.classList.add('offen');
  show(panel, h('div.ort', h('h1', 'Sternbasis konnte nicht starten'), h('p', error.message), h('div.reihe', button('Noch einmal versuchen', () => location.reload()))));
  tellShell('uiReady');
});
