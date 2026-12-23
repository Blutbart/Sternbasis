// Das Würfelschiff und der Schild aus zwölf Feldern: Aufbau, Bewegung und Zeichnen. Den Ablauf des Ereignisses bestimmt angriff.js.
// Das Schiff ist ein Raster aus 8 × 8 × 8 Feldern, unregelmäßig in Blöcke geteilt. Jeder Block trägt außen Kacheln aus
// werkzeuge/sternenbasis/wuerfel.py und kann ausfahren und sich drehen. In den Fugen glüht das Innere.
import { CUBE_SHADERS } from './wuerfelshader.js';

export const SIDE = 8;
const INSET = 0.22;      // so weit bleibt die Wand eines Blocks hinter seiner Grenze, davor stehen die Kacheln
const MOST = 60;         // so viele Blöcke fasst das Programm der Grafikkarte
const NEAR_SIZE = 60, FAR_SIZE = 5; // ab diesem Radius in Bildpunkten fein, darunter nur noch die Wand
const WIDE = 768;

const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const plus = (a, b, s = 1) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
const unit = (a) => { const l = Math.hypot(...a) || 1; return a.map((v) => v / l); };
const axis = (c, sign = 1) => [0, 1, 2].map((k) => (k === c ? sign : 0));
const ease = (x) => { const t = Math.min(1, Math.max(0, x)); return t * t * t * (t * (t * 6 - 15) + 10); };

/** Mitten der zwölf Fünfecke eines Dodekaeders, von oben nach unten */
export const PANES = (() => {
  const g = (1 + Math.sqrt(5)) / 2, list = [];
  for (const a of [1, -1]) for (const b of [g, -g]) list.push([0, a, b], [a, b, 0], [b, 0, a]);
  const up = unit([0, 1, g]), aside = unit(cross(up, [1, 0, 0])), ahead = cross(aside, up); // eines der Felder zeigt genau nach oben
  return list.map((p) => { const q = unit(p); return [dot(q, aside), dot(q, up), dot(q, ahead)]; }).sort((p, q) => q[1] - p[1] || Math.atan2(p[0], p[2]) - Math.atan2(q[0], q[2]));
})();

/** Welches Feld liegt in dieser Richtung? */
export const paneAt = (d) => PANES.reduce((best, p, i) => (dot(p, d) > dot(PANES[best], d) ? i : best), 0);

// --- Aufbau ---------------------------------------------------------------------------------------------------------------
/** Raster in Blöcke teilen und mit Kacheln belegen. R: Zufallsfolge, sizes: Kantenlänge je Kachel (wuerfel.json) */
export function buildCube(R, sizes) {
  const blocks = [], tiles = [];
  const split = (from, size) => {
    const long = Math.max(...size), c = size.indexOf(long);
    if (long <= 2 || (long === 3 && R() < 0.7) || (long === 4 && size.filter((v) => v === 4).length < 2 && R() < 0.4)) return blocks.push({ from, size });
    const cut = long === 3 ? 1 + Math.round(R()) : 2 + Math.floor(R() * (long - 3)), rest = [...size], next = [...from], first = [...size];
    first[c] = cut;
    rest[c] -= cut;
    next[c] += cut;
    split(from, first);
    return split(next, rest);
  };
  split([0, 0, 0], [SIDE, SIDE, SIDE]);
  const outer = blocks.filter(({ from, size }) => from.some((v, c) => v === 0 || v + size[c] === SIDE));
  outer.forEach((block, number) => {
    const { from, size } = block, half = size.map((v) => v / 2 - INSET), center = from.map((v, c) => v + size[c] / 2 - SIDE / 2);
    const faces = [0, 1, 2].flatMap((c) => [1, -1].map((sign) => ({ c, sign, outside: sign > 0 ? from[c] + size[c] === SIDE : from[c] === 0 })));
    const ways = faces.filter((f) => f.outside), way = ways[Math.floor(R() * ways.length)], [a, b] = [0, 1, 2].filter((c) => c !== way.c);
    Object.assign(block, { number, half, center, way: axis(way.c, way.sign), square: size[a] === size[b], phase: R(), pace: R(), rest: ways.length === 1 ? [0, 0, 0.12, -0.18, 0.3, 0.46][Math.floor(R() * 6)] : [0, 0, 0.1, 0.22][Math.floor(R() * 4)] });
    const put = (shape, p, x, n, sx = 1, sz = 1, side = false) => {
      const reach = shape === 'boden' ? Math.hypot(sx, sz) / 2 : (sizes[shape] ?? 1) * 0.76;
      tiles.push({ shape, block: number, p, x, n, sx, sz, side, reach, deep: SIDE / 2 - Math.max(...p.map((v, c) => Math.abs(v + center[c]))) });
    };
    for (const { c, sign, outside } of faces) {
      const n = axis(c, sign), u = axis((c + 1) % 3), v = cross(u, n), wide = size[(c + 1) % 3], high = size[(c + 2) % 3];
      const real = [2 * half[(c + 1) % 3], 2 * half[(c + 2) % 3]], fit = [real[0] / wide, real[1] / high], base = n.map((k) => k * half[c]);
      put('boden', base, u, n, real[0], real[1], !outside);
      const taken = new Set(), names = Object.keys(sizes).filter((name) => !['kante', 'ecke', 'boden'].includes(name));
      const place = (name, i, k, span) => {
        for (let y = 0; y < span; y++) for (let x = 0; x < span; x++) taken.add(`${i + x},${k + y}`);
        const at = plus(plus(base, u, (i + span / 2 - wide / 2) * fit[0]), v, (k + span / 2 - high / 2) * fit[1]);
        const quarter = Math.floor(R() * 4), turned = quarter % 2, way2 = [u, v, u.map((q) => -q), v.map((q) => -q)][quarter];
        put(name, at, way2, n, fit[turned], fit[1 - turned], !outside);
      };
      const big = names.filter((name) => sizes[name] === 2), little = names.filter((name) => sizes[name] === 1);
      for (let k = 0; k + 2 <= high; k++) for (let i = 0; i + 2 <= wide; i++) {
        const free = [0, 1].every((y) => [0, 1].every((x) => !taken.has(`${i + x},${k + y}`)));
        if (free && R() < (outside ? 0.42 : 0.25)) place(big[Math.floor(R() * big.length)], i, k, 2);
      }
      for (let k = 0; k < high; k++) for (let i = 0; i < wide; i++) if (!taken.has(`${i},${k}`)) place(little[Math.floor(R() * little.length)], i, k, 1);
    }
    // Kanten und Ecken: Träger, die die Seiten fassen
    const at = (c, sign) => axis(c, sign * (half[c] + 0.015)), out = (c, sign) => faces.find((f) => f.c === c && f.sign === sign).outside;
    for (let c = 0; c < 3; c++) for (const s of [1, -1]) for (const t of [1, -1]) {
      const [i, k] = [(c + 1) % 3, (c + 2) % 3], n = axis(i, s), side = axis(k, t), x = cross(n, side), long = 2 * half[c], count = size[c], hidden = !out(i, s) && !out(k, t);
      for (let m = 0; m < count; m++) put('kante', plus(plus(at(i, s), at(k, t)), axis(c), ((m + 0.5) / count - 0.5) * long), x, n, long / count, 1, hidden);
    }
    for (const x of [1, -1]) for (const y of [1, -1]) for (const z of [1, -1]) put('ecke', [at(0, x), at(1, y), at(2, z)].reduce((p, q) => plus(p, q)), [1, 0, 0], [0, 1, 0], 1, 1, !out(0, x) && !out(1, y) && !out(2, z));
  });
  tiles.sort((p, q) => (p.shape < q.shape ? -1 : p.shape > q.shape ? 1 : 0));
  return { blocks: outer, tiles };
}

/** Wie weit ein Block gerade ausgefahren und wie weit er gedreht ist. work: Unruhe (0 bis 1), open: auseinandergezogen (0 bis 1) */
export function poseOf(block, time, work, open) {
  const long = 7 + 9 * block.pace, t = time / long + block.phase * 7, beat = Math.floor(t), f = ease((t - beat) * long / 2.2);
  const at = (k) => { const h = Math.sin((k + 1) * 12.9898 + block.phase * 78.233) * 43758.5453; return h - Math.floor(h); };
  const out = (k) => block.rest + work * (at(k) < 0.45 ? 0 : 0.75 * at(k + 0.5) - 0.12);
  const slide = out(beat - 1) + (out(beat) - out(beat - 1)) * f;
  let turn = 0, lift = 0;
  if (block.square && work > 0 && at(beat + 0.25) < 0.4) { // erst heraus, dann eine Vierteldrehung, dann wieder hinein
    const g = (t - beat) * long, q = ease((g - 1.4) / 1.8);
    lift = 1.5 * work * (ease(g / 1.4) - ease((g - 3.2) / 1.4));
    turn = q * Math.PI / 2;
  }
  const away = unit(block.center), p = plus(plus(block.center, block.way, slide + lift), away, open * (1.4 + 1.5 * block.phase));
  const s = Math.sin(turn / 2);
  return { p, q: [block.way[0] * s, block.way[1] * s, block.way[2] * s, Math.cos(turn / 2)], out: slide + lift + open * 2 };
}

const turned = (q, v) => { // Vektor mit einem Quaternion drehen
  const u = [q[0], q[1], q[2]], c = cross(u, v), d = cross(u, plus(c, v, q[3]));
  return plus(v, d, 2);
};

// --- Laden --------------------------------------------------------------------------------------------------------------------
let files = null;
export const loadCube = () => (files ??= (async () => {
  const load = async (name) => { const r = await fetch(`/static/sternenbasis/${name}`); if (!r.ok) throw new Error(`${name}: ${r.status}`); return r; };
  const [head, data] = await Promise.all([load('wuerfel.json').then((r) => r.json()), load('wuerfel.bin.gz').then((r) => r.arrayBuffer())]);
  return { head, data };
})().catch((error) => { files = null; throw error; }));

// --- Zeichnen ------------------------------------------------------------------------------------------------------------------
/** tools: gl, program, buffer, random aus raum.js. state: Regler des Ereignisses, siehe angriff.js */
export function createCube({ gl, program, buffer, random }, { head, data }, state) {
  const programs = Object.fromEntries(Object.entries(CUBE_SHADERS).map(([name, source]) => [name, program(source)]));
  const { blocks, tiles } = buildCube(random(2371), head.felder), count = tiles.length;
  if (blocks.length > MOST) throw new Error('zu viele Blöcke');
  const kept = [], keep = (thing) => { kept.push(thing); return thing; };

  const rows = Math.ceil((count * 3) / WIDE), numbers = new Float32Array(WIDE * rows * 4), table = gl.createTexture();
  tiles.forEach(({ p, block, x, n, sx, sz }, i) => numbers.set([...p, block, ...x, sx, ...n, sz], i * 12));
  gl.bindTexture(gl.TEXTURE_2D, table);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, WIDE, rows, 0, gl.RGBA, gl.FLOAT, numbers);
  for (const kind of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, kind, gl.NEAREST);

  const vao = gl.createVertexArray(), ball = gl.createVertexArray(), empty = gl.createVertexArray();
  gl.bindVertexArray(vao);
  keep(buffer(gl.ARRAY_BUFFER, new Uint8Array(data, 0, head.points * 12)));
  for (const [at, size, type, offset] of [[0, 3, gl.SHORT, 0], [1, 2, gl.BYTE, 6], [2, 2, gl.UNSIGNED_BYTE, 8]]) {
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, size, type, true, 12, offset);
  }
  const short = new Uint16Array(data, head.points * 12, head.indices), wide = new Uint32Array(head.indices);
  for (const m of Object.values(head.modelle)) for (let i = m.start; i < m.start + m.count; i++) wide[i] = short[i] + m.first;
  keep(buffer(gl.ELEMENT_ARRAY_BUFFER, wide));
  const list = new Uint32Array(count * 2), shown = keep(gl.createBuffer());
  gl.bindBuffer(gl.ARRAY_BUFFER, shown);
  gl.bufferData(gl.ARRAY_BUFFER, list.byteLength, gl.DYNAMIC_DRAW);
  gl.enableVertexAttribArray(3);
  gl.vertexAttribDivisor(3, 1);

  // Kugel für Schild und Glutkern
  const ACROSS = 128, DOWN = 80, points = [], corners = [];
  for (let j = 0; j <= DOWN; j++) for (let i = 0; i <= ACROSS; i++) {
    const a = (i / ACROSS) * 2 * Math.PI, b = (j / DOWN) * Math.PI;
    points.push(Math.sin(b) * Math.sin(a), Math.cos(b), Math.sin(b) * Math.cos(a));
    if (i < ACROSS && j < DOWN) { const k = j * (ACROSS + 1) + i, l = k + ACROSS + 1; corners.push(k, l, k + 1, k + 1, l, l + 1); }
  }
  gl.bindVertexArray(ball);
  keep(buffer(gl.ARRAY_BUFFER, new Float32Array(points)));
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
  keep(buffer(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(corners)));
  gl.bindVertexArray(null);

  const shapes = [];
  tiles.forEach(({ shape }, i) => {
    if (shapes.at(-1)?.name === shape) shapes.at(-1).count++;
    else shapes.push({ name: shape, first: i, count: 1, near: head.modelle[shape], far: head.modelle[`${shape}-grob`] });
  });
  const place = new Float32Array(MOST * 8), halves = new Float32Array(MOST * 4), panes = new Float32Array(36);
  blocks.forEach(({ half }, i) => halves.set(half, i * 4));
  PANES.forEach((p, i) => panes.set(p, i * 3));
  let poses = blocks.map((b) => poseOf(b, 0, 0, 0)), runs = [];

  function use(name) {
    gl.useProgram(programs[name].p);
    return programs[name].at;
  }
  /** Punkt des Schiffs (in Feldern) → Raum */
  const world = (p) => { const m = state.matrix; return [0, 1, 2].map((r) => m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r]); };
  const spot = (tile, high = 0) => { const pose = poses[tile.block]; return world(plus(pose.p, turned(pose.q, plus(tile.p, tile.n, high)))); };
  const guns = tiles.filter((t) => t.shape === 'turbine' && !t.side); // aus den großen Turbinen kommen die Strahlen

  function choose({ eye, view: m, fine: height, tan }, coarse) {
    const zoom = height / 2 / tan, scale = Math.hypot(state.matrix[0], state.matrix[1], state.matrix[2]);
    let at = 0;
    runs = [];
    for (const shape of shapes) {
      const start = at, far = [];
      for (let i = shape.first; i < shape.first + shape.count; i++) {
        const t = tiles[i], pose = poses[t.block];
        if (t.side && t.deep - pose.out > 1.3 && state.open < 0.02) continue; // tief in der Fuge sieht es niemand
        const [x, y, z] = spot(t), r = t.reach * scale, w = m[3] * x + m[7] * y + m[11] * z + m[15];
        if (w < -r) continue;
        const size = (r * zoom) / Math.max(w, 0.03), n = turned(pose.q, t.n), d = [eye[0] - x, eye[1] - y, eye[2] - z], own = state.matrix;
        const facing = [0, 1, 2].reduce((sum, c) => sum + d[c] * (own[c] * n[0] + own[4 + c] * n[1] + own[8 + c] * n[2]), 0) / scale;
        if (shape.name !== 'kante' && shape.name !== 'ecke' && facing < -0.22 * scale) continue;
        const cx = m[0] * x + m[4] * y + m[8] * z + m[12], cy = m[1] * x + m[5] * y + m[9] * z + m[13], reach = w + r * 4.2;
        if (cx > reach || cx < -reach || cy > reach || cy < -reach) continue;
        if (size > NEAR_SIZE * coarse) list[at++] = i;
        else if (size > FAR_SIZE || shape.name === 'boden') far.push(i);
      }
      if (at > start) runs.push({ mesh: shape.near, first: start, count: at - start });
      const next = at;
      for (const i of far) list[at++] = i;
      if (at > next) runs.push({ mesh: shape.far, first: next, count: at - next });
      if (at > start) runs.push({ mesh: shape.far, first: start, count: at - start, shadow: true });
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, shown);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, list.subarray(0, at));
  }

  function draw(at, shadow) {
    gl.activeTexture(gl.TEXTURE0 + 6);
    gl.bindTexture(gl.TEXTURE_2D, table);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(at.uTable, 6);
    gl.uniform4fv(at.uPlace, place);
    gl.uniform4fv(at.uHalf, halves);
    gl.uniformMatrix4fv(at.uModel, false, state.matrix);
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, shown);
    for (const run of runs) {
      if (Boolean(run.shadow) !== shadow) continue;
      gl.vertexAttribIPointer(3, 1, gl.UNSIGNED_INT, 4, run.first * 4);
      gl.uniform1f(at.uSize, run.mesh.scale);
      gl.drawElementsInstanced(gl.TRIANGLES, run.mesh.count, gl.UNSIGNED_INT, run.mesh.start * 4, run.count);
    }
    gl.bindVertexArray(null);
  }

  const sphere = () => {
    gl.bindVertexArray(ball);
    gl.drawElements(gl.TRIANGLES, corners.length, gl.UNSIGNED_SHORT, 0);
    gl.bindVertexArray(null);
  };
  const seen = () => state.show > 0.001;
  const inside = (eye) => Math.hypot(...eye) < state.radius;

  return {
    state, world,
    get shown() { return runs.reduce((sum, run) => sum + (run.shadow ? 0 : run.count * run.mesh.count / 3), 0); },
    /** Mündung, die am besten auf ein Ziel zeigt. number: die beste, die zweitbeste … */
    gun(target, number = 0) {
      const middle = world([0, 0, 0]), way = unit(plus(target, middle, -1));
      const order = guns.map((t) => ({ t, s: dot(unit(plus(spot(t, 1), spot(t), -1)), way) })).sort((a, b) => b.s - a.s);
      return spot(order[number % Math.min(order.length, 4)].t, 0.2);
    },
    /** Blöcke bewegen und auswählen, was zu sehen ist */
    choose(v, coarse) {
      if (!seen()) return;
      poses = blocks.map((b) => poseOf(b, state.time, state.work, state.open));
      poses.forEach(({ p, q }, i) => { place.set(p, i * 8); place.set(q, i * 8 + 4); });
      choose(v, coarse);
    },
    /** Halbmesser des Schilds */
    get halo() { return state.radius || 1; },
    /** Raum → Würfel von -1 bis 1 um das Schiff und zurück: Damit findet jede Stelle ihren Ort im Bild davor (optik.js) */
    get body() {
      if (!seen()) return null;
      const m = state.matrix, wide = 4.3 * (1 + 0.6 * state.open), q = (m[0] ** 2 + m[1] ** 2 + m[2] ** 2) * wide, into = new Float32Array(16), out = new Float32Array(m);
      for (let i = 0; i < 3; i++) for (let k = 0; k < 3; k++) { into[k * 4 + i] = m[i * 4 + k] / q; out[i * 4 + k] = m[i * 4 + k] * wide; }
      for (let i = 0; i < 3; i++) into[12 + i] = -[0, 1, 2].reduce((sum, k) => sum + into[k * 4 + i] * m[12 + k], 0);
      into[15] = 1;
      return { into, out };
    },
    /** Schattenkarte des Schiffs: Mitte und Reichweite im Raum */
    get frame() { return seen() ? { middle: world([0, 0, 0]), reach: state.size * (0.98 + 0.5 * state.open) } : null; },
    cast(from) {
      const at = use('castCube');
      gl.uniformMatrix4fv(at.uView, false, from);
      draw(at, true);
    },

    /** Das Schiff selbst. light: setzt Licht und Blick wie bei der Station */
    solid(v, light, look) {
      if (!seen()) return;
      let at = use('cube');
      light(at, v);
      gl.uniform3fv(at.uCrown, look.crown);
      for (const [name, value] of [['uTime', state.time], ['uHeat', state.heat], ['uOpen', state.open], ['uShow', state.show]]) gl.uniform1f(at[name], value);
      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(true);
      draw(at, false);
      at = use('ember');
      gl.uniformMatrix4fv(at.uView, false, v.view);
      gl.uniformMatrix4fv(at.uModel, false, state.matrix);
      for (const [name, value] of [['uTime', state.time], ['uHeat', state.heat * state.show]]) gl.uniform1f(at[name], value);
      gl.uniform3fv(at.uEye, v.eye);
      gl.enable(gl.CULL_FACE);
      gl.cullFace(gl.BACK);
      sphere();
      gl.disable(gl.CULL_FACE);
    },

    /** Was leuchtet und durchscheint. front false: die hintere Hälfte des Schilds, sie gehört zur Szene. front true: alles davor. */
    over(v, day, front) {
      gl.enable(gl.DEPTH_TEST);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      if (state.panes.some((p) => p > 0.001)) {
        const at = use('shield');
        gl.uniformMatrix4fv(at.uView, false, v.view);
        gl.uniform3fv(at.uEye, v.eye);
        gl.uniform3fv(at.uCenters, panes);
        gl.uniform1fv(at.uPanes, state.panes);
        gl.uniform1fv(at.uGlow, state.glow);
        gl.uniform4fv(at.uHits, state.hits);
        for (const [name, value] of [['uTime', state.time], ['uRadius', state.radius], ['uDay', day], ['uPixel', v.pixel], ['uFront', front ? 1 : 0]]) gl.uniform1f(at[name], value);
        gl.enable(gl.CULL_FACE);
        gl.uniform3f(at.uLens, v.focus ?? 1, v.blur ?? 0, v.most ?? 0);
        gl.cullFace(front === inside(v.eye) ? gl.FRONT : gl.BACK);
        sphere();
        gl.disable(gl.CULL_FACE);
      }
      if (!front) return;
      gl.bindVertexArray(empty);
      const common = (at) => {
        gl.uniformMatrix4fv(at.uView, false, v.view);
        gl.uniform3fv(at.uEye, v.eye);
        gl.uniform1f(at.uTime, state.time);
        gl.uniform1f(at.uDay, day);
        gl.uniform3f(at.uLens, v.focus, v.blur, v.most);
        gl.uniform1f(at.uPixel, v.pixel);
      };
      if (state.beams.length) {
        const at = use('beam');
        common(at);
        for (const beam of state.beams) {
          gl.uniform3fv(at.uFrom, beam.from);
          gl.uniform3fv(at.uTo, beam.to);
          gl.uniform3f(at.uForce, beam.force, beam.head, beam.wide);
          gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        }
      }
      if (state.sparks.length) {
        const at = use('spark');
        common(at);
        for (const { p, n, age, force } of state.sparks) {
          gl.uniform3fv(at.uAt, p);
          gl.uniform3fv(at.uNormal, n);
          gl.uniform2f(at.uAge, age, force);
          gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, 220);
        }
      }
      if (state.flares.length) {
        const at = use('flare');
        common(at);
        gl.uniform3fv(at.uRight, v.right);
        gl.uniform3fv(at.uUp, v.up);
        for (const { p, size, force, color, streak = 0, near = 0 } of state.flares) {
          gl.uniform3fv(at.uAt, plus(p, unit(plus(v.eye, p, -1)), near));
          gl.uniform3fv(at.uColor, color);
          gl.uniform3f(at.uForce, size, force, streak);
          gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        }
      }
      gl.bindVertexArray(null);
      gl.disable(gl.BLEND);
      gl.depthMask(true);
    },

    /** Alles wieder freigeben */
    release() {
      for (const b of kept) gl.deleteBuffer(b);
      for (const a of [vao, ball, empty]) gl.deleteVertexArray(a);
      for (const { p } of Object.values(programs)) gl.deleteProgram(p);
      gl.deleteTexture(table);
    },
  };
}
