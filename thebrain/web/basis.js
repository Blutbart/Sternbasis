// Kleine Helfer für alle Teile der Oberfläche: Elemente bauen, mit dem Kern reden, Meldungen, Datum. Kein Fremdcode.

const SVG = 'http://www.w3.org/2000/svg';

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
export const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
export const basename = (path) => path.slice(path.lastIndexOf('/') + 1);
export const shell = window.webkit?.messageHandlers?.thebrain ?? null; // die Mac-App, im Browser null
export const tellShell = (cmd, more = {}) => shell?.postMessage({ cmd, ...more });

// --- Elemente ------------------------------------------------------------------------------------------------------
function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child !== null && child !== undefined && child !== false && child !== '') node.append(child);
  }
  return node;
}

/** h('button.knopf', { onclick, title }, 'Text', …). Texte kommen nie als HTML in die Seite.
 *  Besonders: color setzt die Farbe eines Punkts (--c), value/checked/disabled sind Eigenschaften, on… sind Ereignisse. */
export function h(name, props, ...children) {
  if (props instanceof Node || Array.isArray(props) || typeof props !== 'object') {
    children.unshift(props);
    props = null;
  }
  const [tag, ...classes] = name.split('.');
  const node = document.createElement(tag || 'div');
  if (classes.length) node.className = classes.join(' ');
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key === 'color') node.style.setProperty('--c', value);
    else if (key === 'value' || key === 'checked' || key === 'disabled') node[key] = value;
    else node.setAttribute(key, value === true ? '' : value);
  }
  return append(node, children);
}

export const show = (target, ...children) => {
  target.replaceChildren();
  return append(target, children);
};

// --- Neu zeichnen, ohne zu stören ---------------------------------------------------------------------------------------
const labelOf = (node) => node.getAttribute('aria-label') ?? (node.textContent || node.type);
const isEntry = (node) => node.matches('select, textarea') || (node.matches('input') && !['checkbox', 'radio', 'range'].includes(node.type));

/** Zeichnet einen Bereich neu. Stand die Tastatur auf einem Knopf, Verweis oder Schalter darin, steht sie danach auf demselben. */
export function redraw(root, draw) {
  const held = document.activeElement;
  draw();
  if (!held || held.isConnected) return;
  $$('a, button, input, select', root).find((node) => node.tagName === held.tagName && labelOf(node) === labelOf(held))?.focus({ preventScroll: true });
}

let pressed = false; // eine Taste der Maus oder ein Finger liegt gerade auf
addEventListener('pointerdown', () => { pressed = true; }, true);
for (const end of ['pointerup', 'pointercancel']) addEventListener(end, () => { pressed = false; }, true);

/** Zeichnet für Neues aus dem Hintergrund: sofort, wenn niemand tippt, sonst erst nach dem Verlassen des Felds.
 *  Ein Klick, der das Feld verlässt, trifft seinen Knopf noch, bevor neu gezeichnet wird. */
export function gently(root, draw) {
  let waiting = false;
  function now() {
    if (waiting) return;
    const field = document.activeElement, typing = field && root.contains(field) && isEntry(field);
    if (!typing && !pressed) return void redraw(root, draw);
    waiting = true;
    const later = () => setTimeout(() => {
      if (pressed) return void later();
      waiting = false;
      if (root.isConnected) now();
    }, 150);
    if (typing) field.addEventListener('blur', later, { once: true });
    else later();
  }
  return now;
}

const ICONS = {
  check: 'M4.5 12.5l5 5 10-11',
  open: 'M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 7.5v5.5M12 16.4v.1',
  close: 'M6 6l12 12M18 6L6 18',
  search: 'M11 4.5a6.5 6.5 0 1 0 0 13a6.5 6.5 0 1 0 0-13M16 16l4.5 4.5',
  plus: 'M12 5v14M5 12h14',
  menu: 'M4 7h16M4 12h16M4 17h16',
  down: 'M6 9l6 6 6-6',
  clock: 'M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 1 0 0-17M12 7.5V12l3.2 2',
  play: 'M8 5.5v13l10.5-6.5z',
  pause: 'M8.5 5.5v13M15.5 5.5v13',
  wide: 'M9 5H4v5M15 5h5v5M9 19H4v-5M15 19h5v-5',
  more: 'M5.5 12h.01M12 12h.01M18.5 12h.01',
  star: 'M12 4l2.5 5.2 5.7.8-4.1 4 1 5.7-5.1-2.7-5.1 2.7 1-5.7-4.1-4 5.7-.8z',
  eye: 'M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 9.2a2.8 2.8 0 1 0 0 5.6a2.8 2.8 0 1 0 0-5.6',
  light: 'M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 1 0 0-17M12 3.5v17M12 7.5l6.5 2M12 12h8.4M12 16.5l6.5-2',
  sound: 'M4.5 9.5v5h3.5l4.5 4v-13l-4.5 4zM15.5 9a4.2 4.2 0 0 1 0 6M18 6.5a7.8 7.8 0 0 1 0 11',
  mute: 'M4.5 9.5v5h3.5l4.5 4v-13l-4.5 4zM16 9.5l5 5M21 9.5l-5 5',
  voice: 'M4.5 5.5h15v10.5h-8.5l-4 3.5v-3.5h-2.5zM8 9.3h8M8 12.3h5',
  quiet: 'M4.5 5.5h15v10.5h-8.5l-4 3.5v-3.5h-2.5zM9.5 8.5l5 5M14.5 8.5l-5 5',
  skip: 'M6 5.5v13l9-6.5zM18.5 5.5v13',
  brain: 'M12 5.6a3 3 0 0 0-5.4 1.2a3.1 3.1 0 0 0-2 4.6a3.2 3.2 0 0 0 1.2 5a3 3 0 0 0 6.2 1.4zM12 5.6a3 3 0 0 1 5.4 1.2a3.1 3.1 0 0 1 2 4.6a3.2 3.2 0 0 1-1.2 5a3 3 0 0 1-6.2 1.4M7.6 10.2h2M16.4 13.6h-2',
  station: 'M12 8.5a3.5 3.5 0 1 0 0 7a3.5 3.5 0 1 0 0-7M8.5 12H2.5M21.5 12h-6M12 8.5V4M12 20v-4.5M4 8.5v7M20 8.5v7',
  phone: 'M8 3.5h8a1 1 0 0 1 1 1v15a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1M11 17.8h2',
};

export function icon(name) {
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', `i i-${name}`);
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(SVG, 'path');
  path.setAttribute('d', ICONS[name]);
  svg.append(path);
  return svg;
}

export function svgNode(name, attributes = {}) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  return node;
}

/** Knopf, der während seiner Arbeit gesperrt ist und einen Fehler als Meldung zeigt. */
export function button(label, work, { kind = '', ...props } = {}) {
  const node = h(`button.knopf${kind ? '.' + kind : ''}`, { type: 'button', ...props }, label);
  node.addEventListener('click', () => busy(node, work));
  return node;
}

export async function busy(node, work) {
  if (node.disabled) return;
  node.disabled = true;
  try {
    await work();
  } catch (error) {
    notify(error.message);
  } finally {
    node.disabled = false;
  }
}

// --- Kern ----------------------------------------------------------------------------------------------------------
export class ApiError extends Error {
  /** hilfe: Kennung der KI, die einspringen kann, weil das Kontingent der anderen leer ist */
  constructor(message, status, hilfe) {
    super(message);
    Object.assign(this, { status, hilfe });
  }
}

export async function api(method, path, body, { signal } = {}) {
  const options = { method, headers: {}, signal };
  if (method !== 'GET') options.headers['X-TheBrain'] = '1';
  if (body instanceof Blob) {
    options.body = body;
  } else if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError(shell ? 'Der Kern der App antwortet nicht. Bitte Sternbasis neu starten.'
      : 'Keine Antwort. Läuft Sternbasis, und seid ihr im selben Netz?', 0);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(data.error || 'Das hat nicht geklappt.', response.status, data.hilfe);
  return data;
}

export const get = (path, options) => api('GET', path, undefined, options);
export const post = (path, body = {}) => api('POST', path, body);

// --- Meldungen und Rückfragen ----------------------------------------------------------------------------------------
let noteTimer = 0;

/** Kurze Meldung unten. action: [Beschriftung, Funktion], bleibt dann länger stehen. */
export function notify(text, action = null) {
  const box = $('#meldung');
  const hide = () => box.classList.remove('da');
  show(box, h('span', text), action && h('button', { type: 'button', onclick: () => {
    hide();
    Promise.resolve(action[1]()).catch((error) => notify(error.message));
  } }, action[0]));
  box.classList.add('da');
  clearTimeout(noteTimer);
  noteTimer = setTimeout(hide, action ? 20000 : 2600 + text.length * 40);
}

/** Rückfrage im Fenster. Liefert true, wenn bestätigt. */
export function ask(title, text, yes, { danger = false, extra = null } = {}) {
  return new Promise((resolve) => {
    const dialog = h('dialog.rueckfrage');
    const done = (answer) => {
      dialog.close();
      dialog.remove();
      resolve(answer);
    };
    show(dialog, h('h2', title), h('p', text), extra, h('div.reihe',
      h(`button.knopf${danger ? '.warnt' : ''}`, { type: 'button', onclick: () => done(true) }, yes),
      h('button.knopf.still', { type: 'button', autofocus: true, onclick: () => done(false) }, 'Abbrechen')));
    dialog.addEventListener('cancel', (event) => {
      event.preventDefault();
      done(false);
    });
    document.body.append(dialog);
    dialog.showModal();
  });
}

export async function copy(text, message = 'Kopiert.') {
  if (shell) tellShell('copy', { text });
  else if (navigator.clipboard) await navigator.clipboard.writeText(text);
  else throw new Error('Kopieren geht in diesem Fenster nicht.');
  notify(message);
}

// --- Text, Zahl, Datum --------------------------------------------------------------------------------------------------
const DAY = 86400000;
export const today = () => {
  const now = new Date();
  return Math.floor(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / DAY);
};
/** „2026-12-20“ → Tag seit 1970 */
export const dayOf = (iso) => Math.floor(Date.parse(`${iso}T00:00:00Z`) / DAY);
const dateOf = (day) => new Date(day * DAY);
const LONG = new Intl.DateTimeFormat('de-DE', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
const WEEKDAY = new Intl.DateTimeFormat('de-DE', { weekday: 'long', day: 'numeric', month: 'long' });
const CLOCK = new Intl.DateTimeFormat('de-DE', { hour: 'numeric', minute: '2-digit' });

export const plural = (n, one, many) => `${n.toLocaleString('de-DE')} ${n === 1 ? one : many}`;
/** Tag seit 1970 → „3. März 2025“ */
export const longDate = (day) => LONG.format(dateOf(day));
/** Tag seit 1970 → „heute“, „vor 5 Tagen“, „vor 3 Monaten“ */
export function ago(day) {
  const n = today() - day;
  if (n <= 0) return 'heute';
  if (n === 1) return 'gestern';
  if (n < 14) return `vor ${n} Tagen`;
  if (n < 60) return `vor ${Math.round(n / 7)} Wochen`;
  if (n < 365) return `vor ${Math.round(n / 30)} Monaten`;
  return n < 548 ? 'vor einem Jahr' : `vor ${Math.round(n / 365)} Jahren`;
}
/** „2026-12-20T20:00:00“ → „Sonntag, 20. Dezember, 20:00 Uhr“ */
export function moment(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const days = Math.floor(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / DAY) - today();
  const day = { 0: 'heute', '-1': 'gestern', 1: 'morgen' }[days] ?? WEEKDAY.format(d);
  return `${day}, ${CLOCK.format(d)} Uhr`;
}
/** Sekunden → „40 Sekunden“, „12 Minuten“ */
export const lasting = (seconds) => (seconds < 90 ? plural(seconds, 'Sekunde', 'Sekunden') : plural(Math.round(seconds / 60), 'Minute', 'Minuten'));
export const listed = (words) => (words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} und ${words.at(-1)}`);
export const upperFirst = (text) => text.charAt(0).toUpperCase() + text.slice(1);
export function bytes(n) {
  if (n < 1000) return `${n} Byte`;
  const [value, unit] = n < 1e6 ? [n / 1e3, 'KB'] : n < 1e9 ? [n / 1e6, 'MB'] : [n / 1e9, 'GB'];
  return `${value.toLocaleString('de-DE', { maximumFractionDigits: value < 10 ? 1 : 0 })} ${unit}`;
}

// --- Vorher und Nachher ------------------------------------------------------------------------------------------------------
function marked(text, ranges) {
  const out = [];
  let at = 0;
  for (const [from, to] of ranges ?? []) {
    out.push(text.slice(at, from), h('mark', text.slice(from, to)));
    at = to;
  }
  return [...out, text.slice(at)];
}

/** Zeilen [[„ “ | „-“ | „+“ | „@“, Text, geänderte Stellen]] als Gegenüberstellung. */
export function diffView(lines) {
  const words = { '-': 'weg: ', '+': 'neu: ' };
  return h('div.vergleich', { role: 'group', 'aria-label': 'Vorher und nachher' }, lines.map(([op, text, ranges]) => {
    if (op === '@') return h('div.sprung', '…');
    const kind = { '-': 'alt', '+': 'neu' }[op] ?? 'gleich';
    return h(`div.${kind}`, words[op] && h('span.nurvorlesen', words[op]), text ? marked(text, ranges) : ' ');
  }));
}
