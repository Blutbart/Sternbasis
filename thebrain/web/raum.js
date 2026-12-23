// Die Raumstation: Seiten und Verbindungen auf ihr verteilen und zeichnen. WebGL2 ohne Fremdbibliothek.
// Welchen Platz eine Seite hat und welcher Abschnitt zu welchem Bereich gehört, legt der Kern fest (layout.py). Wo dieser
// Platz auf der Station liegt, steht in stationsbau.js. Himmel, Außenhaut und Schiffe zeichnet station.js.
import { PALETTES } from './farben.js';
import { createOptics } from './optik.js';
import { SHADERS } from './shader.js';
import { createStation, loadBuilding, loadStation } from './station.js';
import { PAGES, regionOf, stationRegions, stationShape, unpackStation } from './stationsbau.js';

export const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
export const lerp = (a, b, t) => a + (b - a) * t;
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const add = (a, b, s = 1) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
export const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const length = (a) => Math.hypot(a[0], a[1], a[2]);
export const unit = (a) => {
  const l = length(a) || 1;
  return [a[0] / l, a[1] / l, a[2] / l];
};
export const mix = (a, b, t) => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];

const REGIONS = 20, STORE = 18, NEUTRAL = 19; // Bereiche, Lager der Quellen, ohne Bereich
const COLORS = 24, CORE = 20, SOURCE = 21, RAW = 22; // Farben der Punkte: Bereiche, dann die drei anderen Arten
const TEXTURE_WIDTH = 64;

/** „#d9973f“ → lineares Licht */
function linear(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const x = v / 255;
    return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
  });
}

/** Zahlenfolge, die immer gleich ausfällt: Jede Faser liegt bei jedem Start am selben Ort. */
function sequence(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function hash(text) {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return h >>> 0;
}

// --- Modell --------------------------------------------------------------------------------------------------------
let modelPromise = null;

export function loadModel() {
  modelPromise ??= loadBuilding().then(({ head, data }) => unpackStation(head, data)).catch((error) => {
    modelPromise = null;
    throw error;
  });
  return modelPromise;
}

const shapeOf = (model) => (model.shape ??= stationShape(model, (text) => sequence(hash(text))));

// --- Seiten auf ihre Plätze legen --------------------------------------------------------------------------------------
/** Ansicht aus dem Kern → alles mit Ort. Punkte tragen gid (Nummer), kind (page, core, source, raw), p und n. */
export function arrange(model, view) {
  const areas = view.areas.map((a, index) => ({ ...a, index, pages: [], anchors: [] })), points = [];
  const put = (row, kind, more) => {
    const [id, title, , seat, born, updated, degree] = row;
    const point = { gid: points.length, kind, id, title, born, updated, degree, seat, area: -1, ...more };
    points.push(point);
    return point;
  };
  for (const row of view.pages) {
    const size = 0.0062 + 0.0022 * Math.min(Math.sqrt(row[6]), 4.2);
    areas[row[2]].pages.push(put(row, 'page', { area: row[2], color: row[2], size }));
  }
  const core = view.core.map((row) => put(row, 'core', { color: CORE, size: 0.016 }));
  const sources = view.sources.map((row) => put(row, 'source', { color: SOURCE, size: 0.0085 }));
  const written = points.length;
  const originals = view.originals.map((path) => put([path, path.slice(path.lastIndexOf('/') + 1), 0, 0, 0, 0, 0], 'raw', { color: RAW }));

  const links = [];
  const connect = (a, b) => {
    if (a.kind === 'core' || (a.kind === 'source' && b.kind === 'page')) [a, b] = [b, a];
    links.push({ a, b, pale: a.kind === 'core' || b.kind === 'core', born: Math.max(a.born, b.born) });
  };
  for (let i = 0; i < view.links.length; i += 2) connect(points[view.links[i]], points[view.links[i + 1]]);
  const inner = links.length;
  for (const [page, original] of view.roots) {
    const a = originals[original], b = points[page];
    if (a && b) links.push({ a, b, pale: true, born: b.born });
  }
  for (const link of links.slice(inner)) link.a.born = link.a.born ? Math.min(link.a.born, link.born) : link.born;
  // Eine Seite mit Hunderten Verweisen (Index, Übersicht) soll nicht alles überstrahlen: Ihre Fasern sind entsprechend zarter
  const ends = new Map();
  for (const { a, b } of links) for (const end of [a, b]) ends.set(end, (ends.get(end) ?? 0) + 1);
  for (const link of links) {
    link.share = link.pale || link.b.kind === 'source' ? 0.3 : Math.min(1, CROWD / Math.max(ends.get(link.a), ends.get(link.b)));
  }
  return settle(shapeOf(model), { region: view.region.padEnd(PAGES, '-'), areas, points, core, sources, originals, links, inner, written });
}

/** Verteilt den Inhalt: jeder Punkt bekommt Ort und Richtung, jeder Bereich seine Mitte. */
function settle(shape, scene) {
  for (const area of scene.areas) area.anchors = shape.anchors(scene.region, area.index);
  const shared = new Map(), at = (point, p, n) => Object.assign(point, { p, n, look: shape.look(p, n) });
  for (const point of scene.points) {
    if (point.kind !== 'page') continue;
    const s = shape.seat(point.seat), k = shared.get(point.seat) ?? 0;
    shared.set(point.seat, k + 1);
    let p = add(s.p, s.n, 0.008);
    if (k) { // teilen sich mehrere Seiten einen Platz, liegen sie im Kreis darum
      const right = unit(cross(s.n, [0.1, 1, 0.2])), up = cross(right, s.n), angle = k * 2.39996, r = 0.016 * Math.sqrt(k);
      p = add(add(p, right, Math.cos(angle) * r), up, Math.sin(angle) * r);
    }
    at(point, p, s.n);
  }
  scene.core.forEach((point, i) => { const { p, n } = shape.core(i); at(point, p, n); });
  for (const point of scene.sources) {
    const s = shape.source(point.seat);
    at(point, add(s.p, s.n, 0.01), s.n);
  }
  for (const point of scene.originals) Object.assign(point, shape.original(point.id, scene.originals.length));
  return scene;
}

// --- Fasern ------------------------------------------------------------------------------------------------------------
const CROWD = 14;  // so viele Fasern an einer Seite behalten ihre volle Kraft

/** Punkt auf einer weichen Kurve durch die Stützpunkte (kubischer B-Spline). */
function curve(points, t) {
  const last = points.length - 1, spans = last - 2, u = t * spans, i = Math.min(Math.floor(u), spans - 1), f = u - i;
  const weights = [(1 - f) ** 3, 3 * f ** 3 - 6 * f * f + 4, -3 * f ** 3 + 3 * f * f + 3 * f + 1, f ** 3];
  const out = [0, 0, 0];
  for (let k = 0; k < 4; k++) {
    const p = points[clamp(i + k, 0, last)], w = weights[k] / 6;
    for (let c = 0; c < 3; c++) out[c] += p[c] * w;
  }
  return out;
}

/** Leitungen auf ihren Wegen durch die Station (shape.route), jede aus mehreren Fäden. Die zu den Originalen stehen am Ende (ab rootsFrom). */
function buildFibres({ links, inner }, { route, steps }) {
  const R = sequence(11), spread = () => (R() + R() + R() - 1.5) * 0.82;
  const near = (p, s) => p.map((v) => v + spread() * s);
  const strands = clamp(Math.round(3400 / Math.max(links.length, 1)), 1, 6), values = [];
  let rootsFrom = -1;
  links.forEach((link, number) => {
    const { a, b } = link;
    if (number === inner) rootsFrom = values.length / 8;
    for (let s = 0; s < (link.pale ? 2 : strands); s++) {
      const loose = s ? 0.006 : 0, from = near(a.p, loose), to = near(b.p, loose);
      const path = [from, from, ...route(link, from, to, R), to, to];
      const seed = R() + Math.round(-4 * Math.log2(link.share)), points = []; // vor dem Komma, wie zart die Faser ist
      for (let k = 0; k <= steps; k++) {
        const p = curve(path, k / steps);
        values.push(p[0], p[1], p[2], k / steps, number, a.color, b.color, seed);
        points.push(p);
      }
      if (!s) link.path = points;
    }
  });
  const count = values.length / 8;
  return { data: new Float32Array(values), count, rootsFrom: rootsFrom < 0 ? count : rootsFrom };
}

// --- Rechnen mit Matrizen ------------------------------------------------------------------------------------------------
function multiply(a, b) {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) {
    for (let r = 0; r < 4; r++) {
      let sum = 0;
      for (let k = 0; k < 4; k++) sum += a[k * 4 + r] * b[c * 4 + k];
      out[c * 4 + r] = sum;
    }
  }
  return out;
}

function perspective(angle, aspect, near, far, shiftX, shiftY) {
  const t = 1 / Math.tan(angle / 2), d = near - far;
  return [t / aspect, 0, 0, 0, 0, t, 0, 0, -shiftX, -shiftY, (far + near) / d, -1, 0, 0, (2 * far * near) / d, 0];
}

function lookAt(eye, target) {
  const z = unit(sub(eye, target)), x = unit(cross([0, 1, 0], z)), y = cross(z, x);
  return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1];
}

// --- Bühne -----------------------------------------------------------------------------------------------------------------
/** Zeichnet die Station auf eine Leinwand. null, wenn der Rechner kein WebGL2 kann. */
export function createSpace(canvas, model, { still = false } = {}) {
  const gl = canvas.getContext('webgl2', { antialias: false, alpha: false, powerPreference: 'high-performance', preserveDrawingBuffer: still });
  if (!gl || gl.isContextLost()) return null;

  // Kamera und Regler. Alles läuft gedämpft auf sein Ziel zu.
  const cam = { az: 1.12, el: 0.24, dist: 5.2, tx: 0, ty: -0.06, tz: -0.02, sx: 0, sy: 0, glass: 0, sleep: 0, fold: 1, flow: 0.1, fade: 1, pages: 1, crowd: 1, focus: 5.2, blur: 0, field: 0.5 };
  // focus: Entfernung, in der das Bild scharf ist, blur: wie stark es davor und dahinter verschwimmt (0 = überall scharf), field: Öffnungswinkel
  const goal = { ...cam }, speed = Object.fromEntries(Object.keys(cam).map((k) => [k, 0]));
  const FIELD = cam.field;
  const coarse = matchMedia('(pointer: coarse)').matches ? 1.7 : 1; // iPhone und iPad: feine Teile erst aus der Nähe
  let gpu = null, scene = null, theme = 'dark', time = 0, stiffness = 3.4, view = null, eye = [0, 0, 5];
  let width = 0, height = 0, target = null; // Größe der Szene. Die Leinwand kann feiner sein, siehe optik.js
  let hover = -1, focus = -1, travel = [-1, 0, 1], travelSpeed = 0, preview = null;
  const regionState = new Float32Array(REGIONS).fill(1), regionFill = new Float32Array(REGIONS).fill(1), fillGoal = new Float32Array(REGIONS).fill(1);
  const colors = new Float32Array(COLORS * 4), regions = new Float32Array(REGIONS * 4);
  let linkState = null, pointState = null;
  const shape = shapeOf(model);
  let optics = null, station = null, dressed = null, sight = null, warp = 0, guest = null, beside = false, lightFrom = null, casts = null, nearest = 0.05; // die Station auf der Grafikkarte, geladen für hell oder dunkel, der Blick in Zahlen, ein Ereignis (siehe ereignisse.js), seine Lichtrichtung, die Schattenkarten, ab dieser Entfernung wird gezeichnet

  // --- Grafikkarte vorbereiten
  function program([vertex, fragment]) {
    const p = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(shader));
      gl.attachShader(p, shader);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(p));
    const at = {}, count = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
    for (let i = 0; i < count; i++) {
      const { name } = gl.getActiveUniform(p, i);
      at[name.replace('[0]', '')] = gl.getUniformLocation(p, name);
    }
    return { p, at };
  }

  function buffer(kind, data) {
    const b = gl.createBuffer();
    gl.bindBuffer(kind, b);
    gl.bufferData(kind, data, gl.STATIC_DRAW);
    return b;
  }

  function prepare() {
    const float = gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float');
    gpu = { format: float ? gl.RGBA16F : gl.RGBA8, regions: null };
    for (const [name, source] of Object.entries(SHADERS)) gpu[name + 'Program'] = program(source);
    target = null;
    width = height = 0;
    optics = createOptics({ gl, program, sampling }, { format: gpu.format, small: coarse > 1 });
  }

  /** Zustand je Verbindung oder Punkt als kleine Textur: Hervorhebung, Wellenring, sichtbar. */
  function stateTexture(count) {
    const rows = Math.max(1, Math.ceil(count / TEXTURE_WIDTH)), data = new Uint8Array(TEXTURE_WIDTH * rows * 4), texture = gl.createTexture();
    return {
      texture, count, changed: true,
      mark: new Float32Array(count).fill(0.5), markGoal: new Float32Array(count).fill(0.5),
      shown: new Float32Array(count).fill(1), shownGoal: new Float32Array(count).fill(1),
      ring: new Uint8Array(count),
      step(dt) {
        const quick = 1 - Math.exp(-dt * 7);
        let moving = false;
        for (const [now, want] of [[this.mark, this.markGoal], [this.shown, this.shownGoal]]) {
          for (let i = 0; i < count; i++) {
            const d = want[i] - now[i];
            if (!d) continue;
            now[i] = Math.abs(d) > 0.004 ? now[i] + d * quick : want[i];
            moving = true;
          }
        }
        if (moving || this.changed) this.upload();
        return moving;
      },
      upload() {
        for (let i = 0; i < count; i++) {
          data[i * 4] = this.mark[i] * 255;
          data[i * 4 + 1] = this.ring[i];
          data[i * 4 + 2] = this.shown[i] * 255;
        }
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, TEXTURE_WIDTH, rows, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
        sampling(gl.NEAREST);
        this.changed = false;
      },
    };
  }

  function sampling(filter) {
    for (const key of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, key, filter);
    for (const key of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, key, gl.CLAMP_TO_EDGE);
  }

  /** Bereich je Punkt des Netzes */
  const regionBuffer = (region) => buffer(gl.ARRAY_BUFFER, stationRegions(model.slot, region, { store: STORE, neutral: NEUTRAL }));

  /** Bauteile: Farbe nach Bereich, und wo eine Seite liegt, macht das Teil Platz */
  function layParts() {
    if (!station || !scene) return;
    const region = preview?.region ?? scene.region, spots = preview ? [] : scene.points.filter((p) => p.kind === 'page' || p.kind === 'source').map((p) => p.p);
    station.lay((slot) => regionOf(slot, region, { store: STORE, neutral: NEUTRAL }), spots);
  }

  /** Punkte und Fasern als wiederholte Vierecke. offset: ab dem wievielten Eintrag. */
  function instances(vao, data, fields) {
    gl.bindVertexArray(vao);
    const b = buffer(gl.ARRAY_BUFFER, data);
    gpu.rows.push(b);
    for (const [at] of fields) {
      gl.enableVertexAttribArray(at);
      gl.vertexAttribDivisor(at, 1);
    }
    gl.bindVertexArray(null);
    return (from, count) => {
      if (count <= 0) return;
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, b);
      for (const [at, offset] of fields) gl.vertexAttribPointer(at, 4, gl.FLOAT, false, 32, from * 32 + offset);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, count);
    };
  }

  /** Neuen Inhalt zeigen (Ergebnis von arrange). */
  function show(next) {
    release();
    scene = next;
    lay();
    linkState = stateTexture(scene.links.length);
    pointState = stateTexture(scene.points.length);
    travel = [-1, 0, 1];
    hover = focus = -1;
    palette(theme);
  }

  /** Den Inhalt an die Grafikkarte geben */
  function lay() {
    if (gpu.regionsOf !== scene.region) {
      gl.deleteBuffer(gpu.regions);
      gpu.regions = regionBuffer(scene.region);
      gpu.regionsOf = scene.region;
    }
    for (const vao of [gpu.fibreArray, gpu.pointArray]) if (vao) gl.deleteVertexArray(vao);
    for (const b of gpu.rows ?? []) gl.deleteBuffer(b);
    gpu.rows = [];
    const fibres = buildFibres(scene, shape);
    gpu.fibreArray = gl.createVertexArray();
    gpu.pointArray = gl.createVertexArray();
    gpu.drawFibres = instances(gpu.fibreArray, fibres.data, [[0, 0], [1, 16], [2, 32]]);
    gpu.fibreCount = fibres.count;
    gpu.rootsFrom = fibres.rootsFrom;
    const rows = new Float32Array(scene.points.length * 8), KINDS = { page: 0, core: 1, source: 2, raw: 3 };
    scene.points.forEach((p, i) => rows.set([...p.p, p.size, p.color, i, (i * 0.61803) % 1, KINDS[p.kind]], i * 8));
    gpu.drawPoints = instances(gpu.pointArray, rows, [[0, 0], [1, 16]]);
    layParts();
  }

  function release() {
    if (!scene) return;
    for (const state of [linkState, pointState]) gl.deleteTexture(state.texture);
  }

  /** Vorschau für ein neues Brain: nur die Bereiche, noch ohne Seiten. null beendet sie. */
  function showPreview(view) {
    if (preview) gl.deleteBuffer(preview.buffer);
    preview = view && { areas: view.areas, region: view.region, buffer: regionBuffer(view.region) };
    layParts();
    palette(theme);
  }

  function palette(name) {
    theme = name;
    const c = PALETTES[theme], areas = preview?.areas ?? scene?.areas ?? [];
    const kinds = { [CORE]: c.core, [SOURCE]: c.source, [RAW]: c.raw };
    for (let i = 0; i < COLORS; i++) {
      const color = i < areas.length && areas[i].color >= 0 ? c.areas[areas[i].color] : kinds[i] ?? c.neutral;
      colors.set([...linear(color), 1], i * 4);
    }
    gpu.light = Object.fromEntries(['core', 'source', 'raw', 'neutral'].map((k) => [k, linear(c[k])]));
  }

  // --- Größe der Leinwand in Bildpunkten. share: So fein wird die Szene gezeichnet (1 = wie die Leinwand)
  function resize(wide, high, share = 1) {
    const w = Math.max(2, Math.round(wide * share)), h = Math.max(2, Math.round(high * share));
    if (w === width && h === height && canvas.width === wide && canvas.height === high && target) return;
    if (canvas.width !== wide) canvas.width = wide;
    if (canvas.height !== high) canvas.height = high;
    if (w === width && h === height && target) return void optics.resize(w, h, wide, high);
    width = w;
    height = h;
    if (target) {
      gl.deleteFramebuffer(target.draw);
      gl.deleteFramebuffer(target.read);
      gl.deleteRenderbuffer(target.color);
      gl.deleteRenderbuffer(target.depth);
      gl.deleteTexture(target.image);
      gl.deleteTexture(target.deep);
      if (target.veil) {
        gl.deleteTexture(target.veil.image);
        gl.deleteTexture(target.veil.own);
        gl.deleteFramebuffer(target.veil.draw);
      }
    }
    target = framebuffers(gpu.format) ?? framebuffers((gpu.format = gl.RGBA8));
    optics.resize(w, h, wide, high);
  }

  /** Bild mit Kantenglättung und Tiefe, dazu die Textur fürs fertige Bild. null, wenn die Karte das Format nicht kann. */
  function framebuffers(format) {
    const steps = gl.getInternalformatParameter(gl.RENDERBUFFER, format, gl.SAMPLES) ?? [];
    const samples = [...steps].filter((n) => n <= 4).sort((a, b) => b - a)[0] ?? 0;
    const out = { draw: gl.createFramebuffer(), read: gl.createFramebuffer(), color: gl.createRenderbuffer(), depth: gl.createRenderbuffer(), image: gl.createTexture(), deep: gl.createTexture() };
    gl.bindFramebuffer(gl.FRAMEBUFFER, out.draw);
    for (const [b, kind, place] of [[out.color, format, gl.COLOR_ATTACHMENT0], [out.depth, gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]]) {
      gl.bindRenderbuffer(gl.RENDERBUFFER, b);
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, kind, width, height);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, b);
    }
    const drawable = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    gl.bindTexture(gl.TEXTURE_2D, out.image);
    gl.texStorage2D(gl.TEXTURE_2D, 1, format, width, height);
    sampling(gl.NEAREST);
    gl.bindFramebuffer(gl.FRAMEBUFFER, out.read);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, out.image, 0);
    gl.bindTexture(gl.TEXTURE_2D, out.deep);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, width, height);
    sampling(gl.NEAREST);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, out.deep, 0);
    const readable = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    return (drawable && readable) || format === gl.RGBA8 ? out : null;
  }

  /** Zweites Bild für das Licht eines Ereignisses vor der Szene. Es liegt über der Tiefenschärfe und bringt seine Unschärfe selbst mit. */
  function veil() {
    if (target.veil) return target.veil;
    const image = gl.createTexture(), draw = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, image);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gpu.format, width, height);
    sampling(gl.NEAREST);
    gl.bindFramebuffer(gl.FRAMEBUFFER, draw);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, image, 0);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, target.deep, 0);
    return (target.veil = { image, draw, own: null });
  }

  /** Eigene Tiefe für das zweite Bild. Was dort sich selbst verdeckt, darf die Schärfe der Szene dahinter nicht ändern. */
  function ownDepth({ draw, own }) {
    if (!own) {
      own = target.veil.own = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, own);
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, width, height);
      sampling(gl.NEAREST);
      gl.bindFramebuffer(gl.FRAMEBUFFER, draw);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, own, 0);
    }
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, target.read);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, draw);
    gl.blitFramebuffer(0, 0, width, height, 0, 0, width, height, gl.DEPTH_BUFFER_BIT, gl.NEAREST);
  }

  // --- Bewegung
  /** Rechnet dt Sekunden weiter. true, solange sich noch etwas auf sein Ziel zubewegt. */
  function step(dt) {
    time += dt;
    let moving = false;
    for (const k in cam) {
      const rate = k === 'fold' ? stiffness * 0.34 : k === 'glass' || k === 'sleep' || k === 'fade' ? stiffness * 1.1 : stiffness;
      const x = cam[k] - goal[k], e = Math.exp(-rate * dt), t = (speed[k] + rate * x) * dt;
      speed[k] = (speed[k] - rate * t) * e;
      cam[k] = goal[k] + (x + t) * e;
      if (Math.abs(cam[k] - goal[k]) < 2e-4 && Math.abs(speed[k]) < 2e-3) {
        cam[k] = goal[k];
        speed[k] = 0;
      } else moving = true;
    }
    if (travel[0] >= 0) {
      moving = true;
      travel[1] += dt * travelSpeed;
      if (travel[1] > 1.6) travel = [-1, 0, 1];
    }
    if (linkState?.step(dt)) moving = true;
    if (pointState?.step(dt)) moving = true;
    const rate = 1 - Math.exp(-dt * 6);
    for (let i = 0; i < REGIONS; i++) {
      const rest = focus >= 0 ? 0.35 : 1, wanted = i >= STORE ? rest : focus >= 0 ? (i === focus ? 1.85 : 0.15) : i === hover ? 1.6 : 1;
      for (const [list, value] of [[regionState, wanted], [regionFill, fillGoal[i]]]) {
        const d = value - list[i];
        if (!d) continue;
        list[i] = Math.abs(d) > 0.004 ? list[i] + d * rate : value;
        moving = true;
      }
    }
    return moving;
  }

  /** Sofort am Ziel, ohne Bewegung. */
  function arrive() {
    for (const k in cam) {
      cam[k] = goal[k];
      speed[k] = 0;
    }
    for (let i = 0; i < 60; i++) step(0.1);
  }

  // --- Zeichnen
  const eyeOf = (c) => {
    const ring = Math.cos(c.el) * c.dist;
    return [c.tx + Math.sin(c.az) * ring, c.ty + Math.sin(c.el) * c.dist, c.tz + Math.cos(c.az) * ring];
  };

  function use(name) {
    const { p, at } = gpu[name + 'Program'];
    gl.useProgram(p);
    return at;
  }

  function look() {
    eye = eyeOf(cam);
    const turned = lookAt(eye, [cam.tx, cam.ty, cam.tz]), tan = Math.tan(cam.field / 2);
    view = multiply(perspective(cam.field, width / height, nearest, 30, cam.sx, cam.sy), turned);
    // Gezeichnet wird mit einem winzigen Versatz, der in jedem Bild ein anderer ist (optik.js). Beschriftung und Maus rechnen ohne ihn.
    const jitter = optics.jitter(), shift = [cam.sx + (2 * jitter[0]) / width, cam.sy + (2 * jitter[1]) / height];
    // Das Hauptlicht kommt immer von links oben, egal wohin man die Station dreht
    const s = Math.sin(lightFrom ?? cam.az), k = Math.cos(lightFrom ?? cam.az), axis = (r) => [turned[r], turned[4 + r], turned[8 + r]];
    sight = { eye, view: multiply(perspective(cam.field, width / height, nearest, 30, ...shift), turned), shift, steady: view, steadyShift: [cam.sx, cam.sy], jitter, turn: optics.turn,
      width, height, fine: canvas.height, time, tan, nearest, aspect: width / height, pixel: (2 * tan) / height,
      right: axis(0), up: axis(1), back: axis(2), key: unit([-0.8 * k + 0.3 * s, 0.86, 0.8 * s + 0.3 * k]) };
  }

  /** Im Schnittbild ziehen sich die Bauteile in die Hülle zurück */
  const away = () => clamp(cam.glass * 3, 0, 1);

  /** Der Teil der Regler, der die Form ändert. Die Schattenkarte braucht ihn auch. */
  function setCast(at) {
    const fold = lerp(1, cam.fold, 1 - cam.pages); // die Ringe fahren nur ohne Seiten heran, die Punkte kämen nicht mit
    gl.uniform1f(at.uFold, fold);
    gl.uniform1f(at.uScale, model.scale);
  }

  function setHull() {
    const at = station.hull(sight, windowsLit());
    for (let i = 0; i < REGIONS; i++) {
      const color = i === STORE ? gpu.light.source : i === NEUTRAL ? gpu.light.neutral : colors.subarray(i * 4, i * 4 + 3);
      regions.set([...mix(gpu.light.neutral, color, regionFill[i]), 1 + (regionState[i] - 1) * regionFill[i]], i * 4);
    }
    gl.uniform4fv(at.uRegions, regions);
    setCast(at);
    for (const [name, value] of [['uGlass', cam.glass], ['uSleep', cam.sleep], ['uTime', time]]) gl.uniform1f(at[name], value);
    return at;
  }

  /** Anteil heller Fenster je Bereich. In der Zeitreise gehen sie mit dem Wissen an. */
  const windowsLit = () => regionFill.map((fill, i) => (0.10 + 0.62 * fill) * Math.min(1.25, 0.45 + 0.55 * regionState[i]));

  const drawHull = (at, back = false) => station.draw(at, preview?.buffer ?? gpu.regions, back);

  function setFibres() {
    const at = use('fibre');
    gl.uniformMatrix4fv(at.uView, false, sight.view);
    gl.uniform2f(at.uPixels, width / 2, height / 2);
    gl.uniform4fv(at.uColors, colors);
    gl.uniform3fv(at.uTravel, travel);
    for (const [name, value] of [['uWidth', Math.max(0.55 * height / canvas.height, height / 1500)], ['uDistance', cam.dist], ['uTime', time],
      ['uLight', theme === 'light' ? 1 : 0], ['uFlow', cam.flow], ['uCrowd', cam.crowd]]) gl.uniform1f(at[name], value);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, linkState.texture);
    gl.uniform1i(at.uState, 0);
    return at;
  }

  function fibres(at, roots, gain) {
    if (gain < 0.004) return;
    gl.uniform1f(at.uGain, gain);
    if (roots) gpu.drawFibres(gpu.rootsFrom, gpu.fibreCount - gpu.rootsFrom - 1);
    else gpu.drawFibres(0, Math.min(gpu.rootsFrom, gpu.fibreCount - 1));
  }

  function points(alpha) {
    const at = use('point');
    gl.uniformMatrix4fv(at.uView, false, sight.view);
    gl.uniform2f(at.uPixels, width / 2, height / 2);
    gl.uniform3fv(at.uEye, eye);
    gl.uniform4fv(at.uColors, colors);
    for (const [name, value] of [['uZoom', height / 2 / Math.tan(cam.field / 2)], ['uTime', time], ['uAlpha', alpha],
      ['uMinimum', Math.max(1.2 * height / canvas.height, height / 760)], ['uLight', theme === 'light' ? 1 : 0]]) gl.uniform1f(at[name], value);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, pointState.texture);
    gl.uniform1i(at.uState, 0);
    gpu.drawPoints(0, scene.points.length);
  }

  /** Schattenkarten. Licht und Schiffe wandern langsam, darum reicht jedes zweite Bild, außer es hat sich viel geändert. Liefert die des Ereignisses. */
  function cast() {
    const everything = (from) => station.cast(from, sight, setCast, away(), guest?.ships), form = [cam.fold, cam.pages, away(), ...sight.key], frame = guest?.frame;
    if (casts && casts.age && Boolean(frame) === Boolean(casts.own) && form.every((v, i) => Math.abs(v - casts.form[i]) < 0.004)) casts.age = 0;
    else {
      const own = frame && optics.shadows(sight.key, (from) => (guest.cast ? guest.cast(from) : everything(from)), { ...frame, second: true });
      casts = { own, form, age: 1, main: optics.shadows(sight.key, everything) };
    }
    sight.shadow = casts.main;
    return casts.own;
  }

  function render() {
    if (!scene || !target || gl.isContextLost()) return;
    look();
    if (!station) return; // die Bilder sind noch unterwegs
    for (const off of [gl.CULL_FACE, gl.DEPTH_TEST, gl.BLEND]) gl.disable(off);
    Object.assign(sight, { bare: Boolean(guest) && !beside }, guest?.lamp?.());
    station.choose(sight, coarse);
    guest?.choose(sight, coarse);
    const own = cast();
    gl.bindFramebuffer(gl.FRAMEBUFFER, target.draw);
    gl.viewport(0, 0, width, height);
    gl.depthMask(true);
    gl.clearDepth(1);
    gl.clear(gl.DEPTH_BUFFER_BIT);
    for (const off of [gl.CULL_FACE, gl.DEPTH_TEST, gl.BLEND]) gl.disable(off);
    gl.depthFunc(gl.LEQUAL);
    const glass = cam.glass > 0.004;
    if (glass) surroundings();
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    if (glass) drawGlass();
    else drawSolid(own);
    gl.depthMask(true);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    present();
  }

  /** own: Schattenkarte eines Ereignisses, seine Schiffe sind darin feiner */
  function surroundings(own) {
    station.fleet(sight);
    if (guest?.ships) station.fleet(own ? { ...sight, shadow: own } : sight, guest.ships);
    station.sky(sight, warp, cam.glass);
    station.jets(sight, guest?.ships);
  }

  /** Undurchsichtig: die Außenhaut, dann der Himmel nur dort, wo noch nichts steht, zuletzt die Punkte. */
  function drawSolid(own) {
    gl.enable(gl.DEPTH_TEST);
    drawHull(setHull());
    station.fittings(sight, windowsLit(), regions, lerp(1, cam.fold, 1 - cam.pages), away());
    guest?.solid(own ? { ...sight, shadow: own } : sight, station.light, station.look);
    surroundings(own);
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.BLEND);
    gl.depthMask(false);
    fibres(setFibres(), true, 1.6 * cam.pages);
    if (cam.pages > 0.01) points(cam.pages);
    guest?.over(sight, station.look.day, false);
  }

  /** Durchsichtig: Rückseite, alle Fasern, dann die Vorderseite nur einmal je Bildpunkt (erst Tiefe, dann Farbe). */
  function drawGlass() {
    gl.enable(gl.BLEND);
    gl.enable(gl.DEPTH_TEST); // Schiffe bleiben fest und verdecken, was dahinter liegt
    gl.depthMask(false);
    guest?.solid(sight, station.light, station.look);
    gl.enable(gl.BLEND);
    gl.depthMask(false);
    drawHull(setHull(), true);
    const lines = setFibres();
    fibres(lines, false, cam.glass * cam.pages);
    fibres(lines, true, 1.6 * cam.pages);
    gl.depthMask(true);
    gl.colorMask(false, false, false, false);
    const at = setHull();
    drawHull(at);
    gl.colorMask(true, true, true, true);
    gl.depthMask(false);
    drawHull(at);
    if (cam.pages > 0.01) {
      points(cam.pages);
      gl.depthFunc(gl.GREATER);
      points(cam.glass * 0.8 * cam.pages);
      gl.depthFunc(gl.LEQUAL);
    }
  }

  function present() {
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, target.draw);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, target.read);
    gl.blitFramebuffer(0, 0, width, height, 0, 0, width, height, gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT, gl.NEAREST);
    if (guest) {
      const front = veil();
      if (guest.deep || front.own) ownDepth(front);
      gl.bindFramebuffer(gl.FRAMEBUFFER, front.draw);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      guest.over({ ...sight, focus: cam.focus, blur: cam.blur * height, most: Math.max(4, height / 22) }, station.look.day, true);
      for (const off of [gl.DEPTH_TEST, gl.BLEND]) gl.disable(off); // sonst fällt das fertige Bild durch die Tiefenprüfung
    }
    optics.finish({ image: target.image, veil: guest && target.veil.image, shell: guest?.halo, depth: target.deep }, sight, { body: guest?.body,
      focus: cam.focus, blur: cam.blur, corner: 1 - cam.glass, fade: cam.fade, fadeColor: station.background });
  }

  // --- Bilder laden
  /** Holt, was die Station in hell oder dunkel braucht. false: Inzwischen gilt die andere Fassung. */
  async function dress(name) {
    const files = await loadStation(name, model.scale);
    if (theme !== name || gl.isContextLost()) return false;
    station ??= createStation({ gl, program, buffer, random: sequence }, files, model);
    casts = null;
    station.add(files);
    station.setTheme(name);
    layParts();
    dressed = name;
    return true;
  }

  // --- Umrechnen und Treffen
  /** Ort im Raum → Anteil der Leinwand (0 bis 1) und Abstand. */
  function project(p) {
    const at = (r) => view[r] * p[0] + view[4 + r] * p[1] + view[8 + r] * p[2] + view[12 + r], w = at(3);
    return { x: (at(0) / w) * 0.5 + 0.5, y: 0.5 - (at(1) / w) * 0.5, w };
  }

  /** Vom Auge durch eine Stelle der Leinwand (Anteile 0 bis 1): Ort und Richtung */
  function ray(x, y) {
    const { right, up, back, tan, aspect } = sight, a = (x * 2 - 1 - cam.sx) * tan * aspect, b = (1 - y * 2 - cam.sy) * tan;
    return [eye, unit(add(add(add([0, 0, 0], right, a), up, b), back, -1))];
  }

  /** Wie weit eine Stelle der Oberfläche zum Betrachter zeigt (1 = genau, unter 0 = abgewandt). */
  const facing = (p, n) => dot(unit(sub(eye, p)), n);
  /** Dasselbe, aber unter 0, wenn ein Ring oder der Kern davor steht */
  const seen = (p, n) => {
    const f = facing(p, n);
    return f > 0 && shape.covered(p, n, eye) ? -0.2 : f;
  };

  function visible(point) {
    if (pointState.shownGoal[point.gid] < 0.5 || pointState.markGoal[point.gid] < 0.2) return false;
    if (cam.glass > 0.5) return seen(point.p, point.n) > 0.05 || pointState.markGoal[point.gid] > 0.7 || point.kind !== 'page';
    return point.kind === 'raw' || point.kind !== 'core' && seen(point.p, point.n) > 0.05;
  }

  /** Punkt oder Bereich unter dem Zeiger. x, y: Anteile der Leinwand, w, h: ihre Größe in CSS-Pixeln. */
  function pick(x, y, w, h, reach) {
    let best = null, distance = reach;
    for (const point of scene.points) {
      const q = project(point.p), d = Math.hypot((q.x - x) * w, (q.y - y) * h);
      if (d < distance && visible(point)) {
        distance = d;
        best = point;
      }
    }
    return best;
  }

  function pickArea(x, y, w, h) {
    let best = -1, distance = 26;
    for (let s = 0; s < PAGES; s++) {
      const { p, n } = shape.seat(s), q = project(p), d = Math.hypot((q.x - x) * w, (q.y - y) * h);
      if (d < distance && seen(p, n) >= 0.12) {
        distance = d;
        best = s;
      }
    }
    const area = best < 0 ? -1 : scene.region.charCodeAt(best) - 65;
    return area >= 0 && area < scene.areas.length ? area : -1;
  }

  // --- Hervorheben
  /** Hebt Punkte hervor (Nummer → 0 bis 1), die übrigen bekommen rest. Verbindungen leuchten, wenn beide Enden es tun. */
  function mark(points = null, rest = 0.12, links = null) {
    pointState.markGoal.fill(points ? rest : 0.5);
    if (points) for (const [gid, value] of points) pointState.markGoal[gid] = value;
    const linkRest = points || links ? Math.min(rest, 0.3) * 0.5 : 0.5;
    scene.links.forEach((link, i) => {
      const both = points?.has(link.a.gid) && points.has(link.b.gid);
      linkState.markGoal[i] = links?.has(i) ? 1 : both && !links ? Math.min(points.get(link.a.gid), points.get(link.b.gid)) : linkRest;
    });
    goal.crowd = Math.min(1, (24 / Math.max(links?.size ?? 0, 1)) ** 0.8);
  }

  function rings(gids) {
    pointState.ring.fill(0);
    for (const gid of gids) pointState.ring[gid] = 255;
    pointState.changed = true;
  }

  /** Zeitreise: zeigt nur, was es an diesem Tag schon gab. null = alles. Liefert die Zahl der Seiten je Bereich. */
  function setDay(day = null) {
    const there = (born) => (day === null || born <= day ? 1 : 0), counts = new Array(scene.areas.length).fill(0);
    for (const point of scene.points) {
      const shown = there(point.born);
      pointState.shownGoal[point.gid] = shown;
      if (point.kind === 'page') counts[point.area] += shown;
    }
    scene.links.forEach((link, i) => { linkState.shownGoal[i] = there(link.born); });
    scene.areas.forEach((area, i) => { fillGoal[i] = day === null || !area.count ? 1 : Math.sqrt(counts[i] / area.pages.length || 0); });
    return counts;
  }

  prepare();
  return {
    gl, cam, goal, field: FIELD, show, showPreview, palette, resize, step, settle: arrive, render, look, project, ray, facing: seen, visible, pick, pickArea, mark, rings, setDay, dress, shape, eyeOf,
    get dressed() { return dressed; },
    set warp(value) { warp = value; },
    /** Etwas, das für eine Weile mit im Bild ist, zum Beispiel das Würfelschiff. make bekommt die Helfer der Grafikkarte. null: wieder fort.
     *  among: Es kommt nur dazu, Namen und Tafel bleiben stehen */
    invite(make, among = false) {
      guest?.release();
      if (!make) optics.forget();
      beside = among;
      guest = make && make({ gl, program, buffer, random: sequence });
      return guest;
    },
    /** Was näher an der Kamera steht, wird nicht gezeichnet. Kleiner heißt: feinere Nahaufnahmen, dafür weniger Tiefe in der Ferne */
    set nearest(value) { nearest = value; },
    /** Fester Winkel fürs Hauptlicht während einer Kamerafahrt, null: Es wandert mit dem Blick */
    set lightFrom(value) { lightFrom = value; },
    get scene() { return scene; },
    get lost() { return gl.isContextLost(); },
    get preview() { return preview; },
    get theme() { return theme; },
    set stiffness(value) { stiffness = value; },
    set hover(area) { hover = area; },
    set focus(area) { focus = area; },
    get travelling() { return travel[0] >= 0; },
    /** Ein Licht läuft in seconds Sekunden an einer Verbindung entlang. */
    travel(link, forward, seconds) {
      travel = [link, 0, forward ? 1 : -1];
      travelSpeed = 1 / seconds;
    },
    /** Nach einem Verlust der Grafikkarte: alles neu anlegen. */
    restore() {
      const old = scene;
      scene = null;
      preview = station = dressed = guest = casts = null;
      prepare();
      if (old) show(old);
      return dress(theme);
    },
  };
}
