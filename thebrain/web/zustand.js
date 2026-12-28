// Gemeinsamer Zustand der Oberfläche: welches Brain offen ist, was darin steht und was sich die App merkt.
import { api, get } from './basis.js';
import { arrange, loadModel } from './raum.js';

export const app = {
  info: null, // Antwort von /api/app
  vault: null, // offener Ordner (aus info.vaults)
  brain: null, // offenes Brain (aus vault.brains)
  scene: null, // sein Inhalt mit Orten (siehe arrange)
  stage: null, // Station oder Liste
  runs: [], // Läufe, die gerade arbeiten
  waiting: [], // Neues, das noch auf das Einarbeiten wartet
  sending: 0, // so viele Dateien werden gerade abgelegt
};

export const isDevice = () => Boolean(app.info?.device); // iPhone oder iPad: ansehen und fragen, nichts ändern
export const wording = (mac, nas) => (app.info?.ort === 'nas' ? nas : mac); // der Satz, der dort stimmt, wo der Kern läuft
/** Wer im Brain liest und schreibt, mit 'ask' wer die Fragen beantwortet. Mit beiden Abos können das zwei verschiedene sein. */
export const who = (use) => (use === 'ask' ? app.info?.ki?.fragen : app.info?.ki);
export const ai = (use) => who(use)?.name ?? 'Claude';
const NAMES = { claude: 'Claude', chatgpt: 'ChatGPT' };
export const nameOf = (id) => NAMES[id] ?? 'Claude'; // Läufe von vor 1.4.0 nennen keine KI, damals gab es nur Claude
export const FIRMS = { claude: 'Anthropic', chatgpt: 'OpenAI' };
/** Das Kontingent der einen KI ist leer. Bevor die andere einspringt, steht da, wer die Seiten dann bekommt. */
export const offer = (id) => `${nameOf(id)} kann einspringen. Was ${nameOf(id)} dafür liest, geht dann auch an ${FIRMS[id]}.`;
/** Kennungen der eingerichteten KIs: eine oder beide */
export const workers = () => (app.info.ki.beide ? Object.keys(NAMES) : [app.info.ki.id]);
/** Skills und MCP-Server von allen, die hier arbeiten */
export const loadTools = async (vault = app.vault) => (await Promise.all(workers().map((id) => get(`/api/skills?v=${encodeURIComponent(vault.id)}&ki=${id}`)))).flat();
/** Wer gerade arbeitet. Nach dem Umstellen bringt die bisherige KI ihren Lauf noch zu Ende. */
export const busyAi = () => {
  const run = app.runs.find(({ kind }) => kind !== 'frage') ?? app.runs[0];
  return run ? nameOf(run.ki) : ai();
};
export const named = (text, use) => text.replaceAll('Claude', ai(use)); // für feste Texte, die schon vor der Antwort des Kerns dastehen
export const isBrain = () => app.brain?.kind === 'brain'; // sonst „Ganzer Ordner“
export const look = () => app.info.state.appearance;

// --- Adressen im Kern -------------------------------------------------------------------------------------------------
const withQuery = (path, params) => {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined)).toString();
  return query ? `${path}?${query}` : path;
};
export const vaultUrl = (id) => `/api/v/${encodeURIComponent(id)}`;
export const inVault = (rest, params = {}) => withQuery(`${vaultUrl(app.vault.id)}/${rest}`, params);
export const inBrain = (rest, params = {}) => inVault(rest, { b: app.brain.id, ...params });
export const fileUrl = (path) => inVault(`file/${path.split('/').map(encodeURIComponent).join('/')}`);

// --- Adressen in der App ------------------------------------------------------------------------------------------------
const encoded = (path) => path.split('/').map(encodeURIComponent).join('/');
export const pageHref = (id) => `#/seite/${encoded(id)}`;
export const foundHref = (id, words) => pageHref(id) + (words ? `?f=${encodeURIComponent(words)}` : ''); // mit markierten Wörtern
export const originalHref = (path) => `#/original/${encoded(path)}`;
export const areaHref = (key) => `#/bereich/${encoded(key)}`;
export const runHref = (id) => `#/lauf/${id}`;
export const questionHref = (id) => `#/frage/${id}`;

export function route() {
  const [path, query = ''] = location.hash.replace(/^#\/?/, '').split('?');
  const [name, ...rest] = path.split('/').map((part) => {
    try {
      return decodeURIComponent(part);
    } catch {
      return part;
    }
  });
  return { name: name || 'station', rest: rest.join('/'), query: new URLSearchParams(query) };
}

export function go(href) {
  if (location.hash === href || (href === '#/' && !location.hash)) window.dispatchEvent(new HashChangeEvent('hashchange'));
  else location.hash = href;
}

// --- Merken --------------------------------------------------------------------------------------------------------------
/** Merkt sich Änderungen (siehe state.py). Auf dem iPhone gilt das nur, solange die Seite offen ist. */
export async function remember(changes) {
  const { state } = app.info;
  for (const [key, value] of Object.entries(changes)) {
    state[key] = typeof value === 'object' ? { ...state[key], ...value } : value;
  }
  if (!isDevice()) await api('PUT', '/api/state', changes);
}

/** Listen je Ordner: recent, favorites, trash_marks, care_hidden */
export const remembered = (list) => app.info.state[list][app.vault.id] ?? [];

export function toggle(list, item) {
  const now = remembered(list), next = now.includes(item) ? now.filter((x) => x !== item) : [item, ...now];
  return remember({ [list]: { [app.vault.id]: next } }).then(() => next.includes(item));
}

// --- Angefangenes ----------------------------------------------------------------------------------------------------------
const started = new Map();

/** Was in einem Brain an einem Ort getippt und noch nicht abgeschickt ist. Es bleibt stehen, wenn man zwischendurch etwas nachsieht. */
export function draft(place) {
  const key = `${app.vault?.id}/${app.brain?.id}/${place}`;
  if (!started.has(key)) started.set(key, {});
  return started.get(key);
}

/** Steht irgendwo noch etwas Angefangenes? Es ginge verloren, wenn sich die Seite neu lädt. */
const unsent = () => app.sending > 0 || typing() || [...started.values()].some(({ text, title, form, answers }) =>
  [text, title, form?.text, form?.name, form?.purpose, ...form?.areas ?? [], ...answers?.values() ?? []].some((typed) => typed?.trim()));

/** Steht der Fokus in einem Feld, in dem etwas steht? In den Einstellungen wird erst beim Verlassen gespeichert. */
function typing() {
  const field = document.activeElement;
  return Boolean(field?.matches('textarea, input') && !['checkbox', 'radio', 'range'].includes(field.type) && field.value.trim());
}

// --- Laden -----------------------------------------------------------------------------------------------------------------
let version; // des Kerns, von dem diese Seite stammt

export async function loadInfo() {
  const old = app.info;
  app.info = await get('/api/app');
  app.info.ki ??= { id: 'claude', name: 'Claude', programm: 'Claude Code', da: Boolean(app.info.claude) }; // auf der NAS läuft noch 1.3.0
  app.info.ki.fragen ??= { ...app.info.ki }; // auf der NAS läuft noch 1.4.0
  if (app.info.version !== (version ??= app.info.version) && !unsent()) await new Promise(() => location.reload()); // dazu gehören andere Seiten
  if (old && isDevice()) app.info.state = old.state;
  choose(app.vault?.id ?? app.info.state.active_vault, app.brain?.id ?? app.info.state.active_brain);
}

/** Setzt Ordner und Brain. Gibt es sie nicht (mehr), gilt das erste vorhandene. */
export function choose(vaultId, brainId) {
  const { vaults } = app.info;
  app.vault = vaults.find((v) => v.id === vaultId) ?? vaults.find((v) => v.brains.some((b) => b.kind === 'brain')) ?? vaults[0] ?? null;
  const brains = app.vault?.brains ?? [];
  app.brain = brains.find((b) => b.id === brainId) ?? [...brains].sort((a, b) => (b.kind === 'brain') - (a.kind === 'brain') || b.pages - a.pages)[0] ?? null;
}

const EMPTY = { gen: '', region: '', areas: [], pages: [], core: [], sources: [], archive: [], originals: [], original_count: 0, links: [], roots: [], loose: [] };

let loads = 0;

/** Lädt den Inhalt des offenen Brains. Ohne Ordner oder vor dem ersten Einlesen bleibt die Station leer.
 *  false: Inzwischen wurde ein anderes Brain gewählt, dann zählt dessen Antwort. */
export async function loadScene() {
  const turn = ++loads, ready = app.vault?.indexed && app.brain;
  const [model, view] = await Promise.all([loadModel(), ready ? get(inBrain('brain')) : EMPTY]);
  if (turn !== loads) return false;
  const scene = arrange(model, view);
  scene.gen = view.gen;
  scene.place = ready ? `${app.vault.id}/${app.brain.id}` : '';
  scene.archive = view.archive.map(([id, title]) => ({ id, title }));
  scene.originalCount = view.original_count;
  scene.loose = new Set(view.loose.map((number) => view.originals[number])); // noch auf keiner Seite genannt
  scene.byId = new Map(scene.points.slice(0, scene.written).map((point) => [point.id, point]));
  scene.byPath = new Map(scene.originals.map((point) => [point.id, point]));
  scene.near = scene.points.map(() => []);
  scene.links.forEach(({ a, b }, number) => {
    scene.near[a.gid].push({ number, point: b });
    scene.near[b.gid].push({ number, point: a });
  });
  app.scene = scene;
  return true;
}

export const pages = () => app.scene.points.filter((p) => p.kind === 'page');

/** Seite zu einem Verweis wie „heizung“ oder „wiki/haus/heizung“, sonst null. */
export function findPage(target) {
  const wanted = `/${target.trim().replace(/\.md$/i, '').replace(/^\/+/, '')}`.toLowerCase();
  for (const point of app.scene.byId.values()) if (`/${point.id}`.toLowerCase().endsWith(wanted)) return point;
  return app.scene.archive.find((page) => `/${page.id}`.toLowerCase().endsWith(wanted)) ?? null;
}
