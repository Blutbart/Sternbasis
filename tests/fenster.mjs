// Ein Fenster ohne Browser: gerade so viel davon, dass die ganze Oberfläche in Node läuft und sich bedienen lässt.
// Sie spricht mit einem echten Kern (siehe test_oberflaeche.py). Aussehen und 3D prüft das nicht: Ohne WebGL zeigt die App die Liste.
import { readFileSync } from 'node:fs';

const EMPTY = new Set(['BR', 'HR', 'IMG', 'INPUT', 'LINK', 'META']);
const LINKED = { id: 'id', type: 'type', name: 'name', title: 'title', target: 'target', src: 'src', alt: 'alt', placeholder: 'placeholder' };

class Event {
  constructor(type, more = {}) {
    Object.assign(this, { type, bubbles: true, defaultPrevented: false }, more);
  }

  preventDefault() {
    this.defaultPrevented = true;
  }

  stopPropagation() {
    this.stopped = true;
  }
}

class Target {
  listeners = [];

  addEventListener(type, run, options) {
    this.listeners.push({ type, run, once: Boolean(options?.once) });
  }

  removeEventListener(type, run) {
    this.listeners = this.listeners.filter((l) => l.type !== type || l.run !== run);
  }

  dispatchEvent(event) {
    event.target ??= this;
    for (let at = this; at && !event.stopped; at = event.bubbles ? at.parentNode ?? (at === window ? null : window) : null) {
      event.currentTarget = at;
      for (const l of [...at.listeners]) {
        if (l.type !== event.type) continue;
        if (l.once) at.removeEventListener(l.type, l.run);
        l.run.call(at, event);
      }
    }
    return !event.defaultPrevented;
  }
}

class Node extends Target {
  static ELEMENT_NODE = 1;
  static TEXT_NODE = 3;
  parentNode = null;
  childNodes = [];

  get parentElement() { return this.parentNode instanceof Element ? this.parentNode : null; }
  get firstChild() { return this.childNodes[0] ?? null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] ?? null; }
  get children() { return this.childNodes.filter((n) => n instanceof Element); }
  get firstElementChild() { return this.children[0] ?? null; }
  get nextElementSibling() {
    const all = this.parentNode?.children ?? [];
    return all[all.indexOf(this) + 1] ?? null;
  }
  get isConnected() { return document.contains(this); }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(''); }
  set textContent(text) { this.replaceChildren(String(text)); }

  contains(node) {
    for (let at = node; at; at = at.parentNode) if (at === this) return true;
    return false;
  }

  put(at, nodes) {
    const fresh = nodes.map((n) => (n instanceof Node ? n : new Text(String(n))));
    fresh.forEach((n) => n.remove());
    this.childNodes.splice(at, 0, ...fresh);
    fresh.forEach((n) => { n.parentNode = this; });
  }

  appendChild(node) {
    this.append(node);
    return node;
  }

  append(...nodes) { this.put(this.childNodes.length, nodes); }
  prepend(...nodes) { this.put(0, nodes); }
  replaceChildren(...nodes) {
    [...this.childNodes].forEach((n) => n.remove());
    this.append(...nodes);
  }
  replaceWith(...nodes) {
    const { parentNode } = this, at = parentNode.childNodes.indexOf(this);
    this.remove();
    parentNode.put(at, nodes);
  }
  remove() {
    if (!this.parentNode) return;
    if (this.contains(document.activeElement)) document.activeElement = document.body; // wie im Browser: Der Fokus ist weg, ohne „blur“
    this.parentNode.childNodes = this.parentNode.childNodes.filter((n) => n !== this);
    this.parentNode = null;
  }

  querySelectorAll(selector) {
    return this.children.flatMap((n) => [...(n.matches(selector) ? [n] : []), ...n.querySelectorAll(selector)]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
}

class Text extends Node {
  nodeType = 3;
  constructor(text) {
    super();
    this.data = text;
  }
  get textContent() { return this.data; }
}

function fits(node, simple) {
  const parts = simple.match(/\[[^\]]+\]|[.#]?[\w-]+/g) ?? [];
  return parts.every((part) => {
    if (part[0] === '.') return node.classList.contains(part.slice(1));
    if (part[0] === '#') return node.id === part.slice(1);
    if (part[0] !== '[') return node.tagName === part.toUpperCase();
    const [, name, how, value] = part.match(/^\[([\w-]+)(?:(\^?=)"?([^"\]]*)"?)?\]$/), is = node.getAttribute(name);
    return is !== null && (!how || (how === '=' ? is === value : is.startsWith(value)));
  });
}

class Element extends Node {
  nodeType = 1;
  attributes = new Map();
  style = { setProperty(name, value) { this[name] = value; } };
  scrollTop = 0;
  scrollHeight = 0;
  offsetWidth = 0;
  offsetHeight = 0;

  constructor(tag) {
    super();
    this.tagName = tag.toUpperCase();
    this.dataset = new Proxy({}, {
      get: (_, key) => this.getAttribute(`data-${key}`) ?? undefined,
      set: (_, key, value) => this.setAttribute(`data-${key}`, value) || true,
    });
  }

  getAttribute(name) { return this.attributes.get(name) ?? null; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  removeAttribute(name) { this.attributes.delete(name); }
  hasAttribute(name) { return this.attributes.has(name); }

  get className() { return this.getAttribute('class') ?? ''; }
  set className(text) { this.setAttribute('class', text); }
  get classList() {
    const all = () => this.className.split(/\s+/).filter(Boolean), put = (list) => { this.className = [...new Set(list)].join(' '); };
    return {
      contains: (name) => all().includes(name),
      add: (...names) => put([...all(), ...names]),
      remove: (...names) => put(all().filter((x) => !names.includes(x))),
      toggle: (name, on = !all().includes(name)) => put(on ? [...all(), name] : all().filter((x) => x !== name)),
    };
  }

  // „hidden“, „disabled“ und „open“ stehen als Merkmal am Element
  get hidden() { return this.hasAttribute('hidden'); }
  set hidden(on) { this.flag('hidden', on); }
  get disabled() { return this.hasAttribute('disabled'); }
  set disabled(on) { this.flag('disabled', on); }
  get open() { return this.hasAttribute('open'); }
  set open(on) { this.flag('open', on); }
  flag(name, on) { if (on) this.setAttribute(name, ''); else this.removeAttribute(name); }

  get value() { return this.typed ?? (this.tagName === 'SELECT' ? this.querySelector('[selected]')?.value : this.getAttribute('value')) ?? ''; }
  set value(text) { this.typed = String(text); }
  get checked() { return this.on ?? this.hasAttribute('checked'); }
  set checked(on) { this.on = Boolean(on); }
  get href() { return this.hasAttribute('href') ? new URL(this.getAttribute('href'), location.href).href : ''; }
  get offsetParent() { return this.closest('[hidden]') ? null : document.body; }

  matches(selector) {
    return selector.split(',').some((one) => {
      const steps = one.trim().split(/\s+/);
      if (!fits(this, steps.pop())) return false;
      let at = this.parentElement;
      while (steps.length) {
        while (at && !fits(at, steps.at(-1))) at = at.parentElement;
        if (!at) return false;
        steps.pop();
        at = at.parentElement;
      }
      return true;
    });
  }
  closest(selector) {
    for (let at = this; at; at = at.parentElement) if (at.matches(selector)) return at;
    return null;
  }

  get innerHTML() {
    const inside = (n) => (n instanceof Text ? n.data : `<${n.tagName}${[...n.attributes].map(([k, v]) => ` ${k}="${v}"`).join('')}>${n.childNodes.map(inside).join('')}`);
    return this.childNodes.map(inside).join('');
  }
  set innerHTML(text) {
    this.replaceChildren();
    parse(text, this);
  }

  getBoundingClientRect() { return { left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0 }; }
  scrollIntoView() {}
  setPointerCapture() {}
  getContext(kind) { return kind === '2d' ? pen() : this.card ?? null; }
  showModal() { this.open = true; }
  close() {
    this.open = false;
    this.dispatchEvent(new Event('close', { bubbles: false }));
  }

  focus() {
    if (document.activeElement === this || this.disabled) return;
    const relatedTarget = document.activeElement;
    relatedTarget.blur?.();
    document.activeElement = this;
    this.dispatchEvent(new Event('focus', { bubbles: false }));
    this.dispatchEvent(new Event('focusin', { relatedTarget }));
  }
  blur() {
    if (document.activeElement !== this) return;
    document.activeElement = document.body;
    this.dispatchEvent(new Event('blur', { bubbles: false }));
    this.dispatchEvent(new Event('focusout'));
  }

  click(more = {}) {
    if (this.disabled) return;
    const box = this.tagName === 'INPUT' && ['checkbox', 'radio'].includes(this.getAttribute('type'));
    if (box) this.checked = this.getAttribute('type') === 'radio' || !this.checked;
    if (!this.dispatchEvent(new Event('click', more))) return;
    if (box) this.dispatchEvent(new Event('change'));
    const link = this.closest('a[href]')?.getAttribute('href');
    if (link?.startsWith('#')) location.hash = link;
    if (this.tagName === 'BUTTON' && this.getAttribute('type') === 'submit') this.closest('form')?.requestSubmit();
  }
  requestSubmit() { this.dispatchEvent(new Event('submit')); }
}

const plain = (text) => text.replace(/&(lt|gt|quot|amp|#39|nbsp);/g, (_, name) => ({ lt: '<', gt: '>', quot: '"', amp: '&', '#39': "'", nbsp: '\u00a0' })[name]);

/** Liest HTML, wie es die App und ihr Kern schreiben: ordentlich geschachtelt. */
function parse(text, root) {
  let at = root;
  for (const [, tag, rest, words] of text.replace(/<!.*?>/gs, '').matchAll(/<(\/?[a-zA-Z][\w-]*)((?:"[^"]*"|[^>"])*)>|([^<]+)/g)) {
    if (words !== undefined) at.append(plain(words));
    else if (tag[0] === '/') at = at.parentNode;
    else {
      const node = document.createElement(tag);
      for (const [, name, value] of rest.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) node.setAttribute(name, plain(value ?? ''));
      at.append(node);
      if (!EMPTY.has(node.tagName) && !rest.endsWith('/')) at = node;
    }
  }
}

for (const [property, name] of Object.entries(LINKED)) {
  Object.defineProperty(Element.prototype, property, { get() { return this.getAttribute(name) ?? ''; }, set(value) { this.setAttribute(name, value); } });
}

// --- Fenster, Verlauf, Uhr ---------------------------------------------------------------------------------------------
const window = globalThis;
Object.assign(window, { window, Node, Element, Event, CustomEvent: Event, HashChangeEvent: Event, innerWidth: 1300, innerHeight: 800, devicePixelRatio: 1 });
window.listeners = [];
for (const name of ['addEventListener', 'removeEventListener', 'dispatchEvent']) window[name] = (...args) => Target.prototype[name].apply(window, args);

const document = new Node();
Object.assign(document, {
  hidden: false,
  createElement: (tag) => new Element(tag),
  importNode(node) { // immer mit allem, was darin ist
    if (node instanceof Text) return new Text(node.data);
    const copy = new Element(node.tagName.toLowerCase());
    for (const [name, value] of node.attributes) copy.setAttribute(name, value);
    copy.append(...node.childNodes.map((inside) => document.importNode(inside)));
    return copy;
  },
  createElementNS: (_, tag) => new Element(tag),
  getElementById: (id) => document.querySelector(`#${id}`),
});
window.document = document;

let entries = [{ hash: '', state: null }], at = 0;
const moved = () => setTimeout(() => dispatchEvent(new Event('hashchange')));
const setHash = (text) => (text === '#' ? '' : text);
window.location = {
  href: 'http://app.test/',
  reload() { throw new Error('Die Seite wollte neu laden.'); },
  get hash() { return entries[at].hash; },
  set hash(text) {
    const hash = setHash(text.startsWith('#') ? text : `#${text}`);
    if (hash === entries[at].hash) return;
    entries = [...entries.slice(0, ++at), { hash, state: null }];
    moved();
  },
};
window.history = {
  get state() { return entries[at].state; },
  replaceState(state, _, url) { entries[at] = { hash: url === undefined ? entries[at].hash : setHash(url), state }; },
  back() {
    at--;
    moved();
  },
};
window.DOMParser = class {
  parseFromString(html) {
    const page = new Node();
    parse(html, page);
    return page;
  }
};
window.CSS = { escape: (name) => name, supports: () => false };
let coarse = false; // mit dem Finger bedient
window.matchMedia = (words) => Object.assign(new Target(), { matches: coarse && words.includes('coarse') });
window.getComputedStyle = () => ({ getPropertyValue: () => '#000' });
window.requestAnimationFrame = (run) => setTimeout(() => run(performance.now()));
window.cancelAnimationFrame = clearTimeout;
window.getSelection = () => ({ isCollapsed: true, toString: () => '', removeAllRanges() {} });

// --- Der Kern --------------------------------------------------------------------------------------------------------------
let open = 0;
const gates = [];
/** Hält Anfragen auf, die zu „Methode Pfad“ passen, bis release() gerufen wird. */
export function hold(pattern) {
  const gate = { pattern, seen: 0 };
  gate.done = new Promise((resolve) => { gate.release = resolve; });
  gates.push(gate);
  return gate;
}

/** Die Form des Gehirns liegt nicht im Kern, sondern hier: eine ausgedachte (gehirnform.py), oder sie fehlt. */
function shape(name) {
  try {
    return new Response(readFileSync(new URL(`./gehirn/${name}`, import.meta.url)));
  } catch {
    return new Response(null, { status: 404 });
  }
}

function connect(port, cookie, device) {
  const real = window.fetch;
  window.asked = [];
  window.fetch = async (path, { method = 'GET', headers = {}, body, signal } = {}) => {
    const waits = path.includes('wait='); // lange Abfragen zählen nicht als offene Arbeit
    asked.push(`${method} ${path}`);
    if (!waits) open++;
    try {
      for (const gate of gates.filter((g) => g.pattern.test(`${method} ${path}`))) {
        gate.seen++;
        if (!waits) open--;
        await gate.done;
        if (!waits) open++;
      }
      if (path.startsWith('/static/gehirn/')) return shape(path.slice(15));
      const response = await real(`http://127.0.0.1:${port}${path}`, { method, body, signal, headers: { ...headers, Cookie: cookie } });
      const { status, headers: fields } = response;
      if (device && path === '/api/app') return Response.json({ ...await response.json(), device: 'iPhone' }, { status });
      return new Response(status === 204 ? null : await response.arrayBuffer(), { status, headers: fields });
    } finally {
      if (!waits) open--;
    }
  };
}

// --- Bedienen -----------------------------------------------------------------------------------------------------------------
const sleep = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });
export const $ = (selector) => document.querySelector(selector);
export const $$ = (selector) => document.querySelectorAll(selector);
export const text = (selector) => $(selector)?.textContent ?? null;

export async function until(what, name = what) {
  for (let i = 0; i < 1500; i++) {
    if (await what()) return;
    await sleep(10);
  }
  throw new Error(`Kam nicht: ${name}\n${document.body.textContent.slice(0, 1500)}`);
}

/** Wartet, bis keine Anfrage mehr offen ist und nichts mehr nachkommt. */
export async function quiet() {
  for (let calm = 0, i = 0; calm < 5; i++) {
    if (i > 1500) throw new Error('Es kehrt keine Ruhe ein.');
    await sleep(6);
    calm = open ? 0 : calm + 1;
  }
}

export async function goTo(hash) {
  location.hash = hash;
  await quiet();
}

export function type(selector, words) {
  const field = typeof selector === 'string' ? $(selector) : selector;
  if (!field) throw new Error(`Kein Feld ${selector}`);
  field.focus();
  field.value = words;
  field.dispatchEvent(new Event('input'));
  return field;
}

/** Klick mit der Maus wie im Browser: Erst drücken, dabei verlässt der Fokus sein Feld, dann loslassen. Ist der Knopf dazwischen ersetzt, geht der Klick verloren. */
export function press(words, root = document) {
  const node = [...root.querySelectorAll('button'), ...root.querySelectorAll('a')].find((b) => b.textContent.trim() === words || b.getAttribute('aria-label') === words);
  if (!node) throw new Error(`Kein Knopf „${words}“:\n${document.body.textContent.slice(0, 1500)}`);
  node.dispatchEvent(new Event('pointerdown'));
  if (node.tagName === 'BUTTON') node.focus();
  else document.activeElement.blur?.();
  node.dispatchEvent(new Event('pointerup'));
  if (node.isConnected) node.click();
}

export function key(name, more = {}) {
  document.activeElement.dispatchEvent(new Event('keydown', { key: name, ...more }));
}

/** Fragt den Kern sofort, was sich getan hat, statt auf den nächsten Takt zu warten. */
export async function beat() {
  await quiet();
  TheBrain.windowFocused();
  await quiet();
}

/** Ein Stift, der nichts malt. Buchstaben sind halb so breit wie hoch. */
function pen() {
  const known = { font: '10px', measureText(words) { return { width: words.length * 0.5 * Number(/(\d+)px/.exec(this.font)[1]) }; }, createLinearGradient: () => ({ addColorStop() {} }) };
  return new Proxy(known, { get: (_, name) => known[name] ?? (() => null) });
}

/** Eine Grafikkarte, die nichts zeichnet und nur die Bilder zählt. Sie lässt sich schlafen legen und wecken wie eine echte. */
function countingCard(canvas) {
  const card = { pictures: 0, gone: false, naps: 0 };
  const turn = (gone, type) => () => setTimeout(() => {
    card.gone = gone;
    card.naps += gone ? 1 : 0;
    canvas.dispatchEvent(new Event(type));
  });
  const nap = { loseContext: turn(true, 'webglcontextlost'), restoreContext: turn(false, 'webglcontextrestored') };
  const known = { isContextLost: () => card.gone, getShaderParameter: () => !card.gone, getProgramParameter: (_, name) => (name === 'ACTIVE_UNIFORMS' ? 0 : !card.gone), getExtension: (name) => (name === 'WEBGL_lose_context' ? nap : null),
    checkFramebufferStatus: () => 'FRAMEBUFFER_COMPLETE', getUniformLocation: (_, name) => name, getAttribLocation: () => 0, clear: () => { card.pictures++; },
    renderbufferStorageMultisample: (_, samples, format, width) => { card.scene = width; } };
  card.gl = new Proxy(card, { get: (_, name) => known[name] ?? card[name] ?? (/^[A-Z0-9_]+$/.test(name) ? name : /^create/.test(name) ? () => ({}) : () => null) });
  return card.gl;
}

/** Startet die App. shell: Nachrichten an die Mac-App landen dort, sonst läuft sie wie im Browser. */
export async function start({ port, cookie, hash = '', shell = null, before = () => {}, stage = false, device = false, touch = false }) {
  coarse = touch;
  const html = readFileSync(new URL('./index.html', import.meta.url), 'utf8');
  document.replaceChildren(new Element('html'));
  document.documentElement = document.firstChild;
  document.activeElement = null;
  parse(html.replace(/^.*?<html[^>]*>|<\/html>.*$/gs, ''), document.documentElement);
  document.body = $('body');
  document.activeElement = document.body;
  if (stage) for (const canvas of [$('#buehne'), $('#gehirn')]) canvas.card = countingCard(canvas);
  window.createImageBitmap = async () => ({}); // die Bilder der Station, ohne sie zu entpacken
  if (shell) window.webkit = { messageHandlers: { thebrain: { postMessage: (message) => shell.push(message) } } };
  entries[0].hash = hash;
  connect(port, cookie, device);
  process.on('unhandledRejection', (error) => { throw error; });
  await import('./app.js');
  before();
  await until(() => !document.body.classList.contains('laedt'), 'Die App ist gestartet');
  if (document.body.textContent.includes('konnte nicht starten')) throw new Error(document.body.textContent);
  await quiet();
}
