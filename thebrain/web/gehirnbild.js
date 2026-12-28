// Zeichnet das Gehirn: Glas, Leitungen, Stadt, Boden mit Spiegelbild. WebGL2 ohne Fremdbibliothek, die Programme stehen in gehirnshader.js.
// Die Formdatei enthält eine Hälfte, die andere wird mit denselben Zahlen gespiegelt gezeichnet.
import { NEON } from './farben.js';
import { FLOOR, GAP, MM } from './gehirnform.js';
import { smooth } from './gehirnblick.js';
import { arcs, bands, beams, lanes, loops, walls, wires } from './gehirnlinien.js';
import { SHADERS } from './gehirnshader.js';
import { BOX, CORE, NOWHERE, RAW, REGIONS, SOURCES } from './gehirnstadt.js';
import { add, clamp, cross, dot, lerp, linear, unit } from './raum.js';

const ROW = 64; // Breite der kleinen Tabellen auf der Grafikkarte
const WAVE = 11, STEM_AT = [0, -0.22, FLOOR]; // alle so viele Sekunden läuft eine Lichtwelle durch, von hier
const BOTH = [1, -1];

/** Ein Quader: fünf Seiten, der Boden fehlt */
const CUBE = (() => {
  const corners = [], faces = [], indices = [], h = 0.5;
  for (const [n, ...points] of [
    [[0, 0, 1], [-h, -h, 1], [h, -h, 1], [h, h, 1], [-h, h, 1]], [[1, 0, 0], [h, -h, 0], [h, h, 0], [h, h, 1], [h, -h, 1]], [[-1, 0, 0], [-h, h, 0], [-h, -h, 0], [-h, -h, 1], [-h, h, 1]],
    [[0, 1, 0], [h, h, 0], [-h, h, 0], [-h, h, 1], [h, h, 1]], [[0, -1, 0], [-h, -h, 0], [h, -h, 0], [h, -h, 1], [-h, -h, 1]]]) {
    const first = corners.length / 3;
    for (const p of points) {
      corners.push(...p);
      faces.push(...n);
    }
    indices.push(first, first + 1, first + 2, first, first + 2, first + 3);
  }
  return { corners: new Float32Array(corners), faces: new Float32Array(faces), indices: new Uint16Array(indices) };
})();
const LINE = new Float32Array([0, -1, 0, 1, 1, -1, 1, 1]), PANEL = new Float32Array([0, 0, 0, 1, 1, 0, 1, 1]), QUAD = new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]);

/** Zeichnet auf eine Leinwand. null, wenn der Rechner kein WebGL2 kann. small: iPhone und iPad, dort genügt das grobe Netz */
export function createPicture(canvas, model, { still = false, small = false } = {}) {
  const gl = canvas.getContext('webgl2', { antialias: true, alpha: false, powerPreference: 'high-performance', preserveDrawingBuffer: still });
  if (!gl || gl.isContextLost()) return null;
  let gpu = null, town = null, scene = null, theme = 'dark', bright = 0, time = 0, region = '';
  let wave = { from: STEM_AT, at: 0 }, fine = !small, routes = null, routeGain = 0;
  const strength = new Float32Array(REGIONS).fill(1), wanted = new Float32Array(REGIONS).fill(1), fill = new Float32Array(REGIONS).fill(1), regions = new Float32Array(REGIONS * 4), neon = new Float32Array(36);
  let colors = [], states = null; // Leuchtfarbe je Bereich; Zustand je Seite. own und rest: siehe mark()

  // --- Grafikkarte ------------------------------------------------------------------------------------------------------------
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
    const at = new Map(), count = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS), one = (l, v) => gl.uniform1f(l, v), whole = (l, v) => gl.uniform1i(l, v);
    const SET = { [gl.FLOAT]: one, [gl.FLOAT_VEC2]: (l, v) => gl.uniform2fv(l, v), [gl.FLOAT_VEC3]: (l, v) => gl.uniform3fv(l, v), [gl.FLOAT_VEC4]: (l, v) => gl.uniform4fv(l, v),
      [gl.FLOAT_MAT3]: (l, v) => gl.uniformMatrix3fv(l, false, v), [gl.FLOAT_MAT4]: (l, v) => gl.uniformMatrix4fv(l, false, v) };
    for (let i = 0; i < count; i++) {
      const { name, type } = gl.getActiveUniform(p, i);
      at.set(name.replace('[0]', ''), [gl.getUniformLocation(p, name), SET[type] ?? whole]);
    }
    /** Programm wählen und Werte setzen. Was es nicht kennt, überspringt es */
    return (values) => {
      gl.useProgram(p);
      for (const key in values) {
        const found = at.get(key);
        if (found) found[1](found[0], values[key]);
      }
    };
  }

  /** parts: [Stelle, Daten, Anzahl, { type, scaled, each, stride, offset }], each: gilt für ein ganzes Stück und nicht für eine Ecke */
  function mesh(parts, indices = null, use = gl.STATIC_DRAW) {
    const vao = gl.createVertexArray(), buffers = new Map();
    gl.bindVertexArray(vao);
    for (const [at, data, count, { type = gl.FLOAT, scaled = false, each = false, stride = 0, offset = 0 } = {}] of parts) {
      if (!buffers.has(data)) {
        buffers.set(data, gl.createBuffer());
        gl.bindBuffer(gl.ARRAY_BUFFER, buffers.get(data));
        gl.bufferData(gl.ARRAY_BUFFER, data, use);
      }
      gl.bindBuffer(gl.ARRAY_BUFFER, buffers.get(data));
      gl.enableVertexAttribArray(at);
      gl.vertexAttribPointer(at, count, type, scaled, stride, offset);
      gl.vertexAttribDivisor(at, each ? 1 : 0);
    }
    if (indices) {
      buffers.set(indices, gl.createBuffer());
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffers.get(indices));
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, use);
    }
    gl.bindVertexArray(null);
    return {
      count: indices?.length ?? 0,
      draw() {
        gl.bindVertexArray(vao);
        gl.drawElements(gl.TRIANGLES, indices.length, gl.UNSIGNED_SHORT, 0);
      },
      many(count) {
        gl.bindVertexArray(vao);
        if (indices) gl.drawElementsInstanced(gl.TRIANGLES, indices.length, gl.UNSIGNED_SHORT, 0, count);
        else gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, count);
      },
      free() {
        for (const b of buffers.values()) gl.deleteBuffer(b);
        gl.deleteVertexArray(vao);
      },
    };
  }

  /** Bänder: Jedes Stück kennt auch den Punkt davor und danach, damit die Ecken schließen */
  function lineMesh(ways) {
    const data = bands(ways), each = (offset) => ({ each: true, stride: 32, offset });
    if (!data.length) return null;
    const m = mesh([[0, LINE, 2], [1, data, 3, each(0)], [2, data, 4, each(32)], [3, data, 4, each(64)], [4, data, 3, each(96)], [5, data, 4, each(48)], [6, data, 4, each(80)]]);
    return { draw: () => m.many(data.length / 8 - 3), free: m.free };
  }

  function wallMesh(ways) {
    const data = walls(ways), each = (offset) => ({ each: true, stride: 32, offset });
    const m = mesh([[0, PANEL, 2], [1, data, 4, each(0)], [2, data, 4, each(32)], [3, data, 4, each(16)], [4, data, 4, each(48)]]);
    return { draw: () => m.many(data.length / 8 - 1), free: m.free };
  }

  /** Kleine Tabelle mit ROW Spalten, wird ohne Übergänge gelesen */
  function table(data, format, inside) {
    const texture = gl.createTexture(), width = format === gl.RED ? 1 : 4, rows = data.length / width / ROW;
    const send = () => {
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texImage2D(gl.TEXTURE_2D, 0, inside, ROW, rows, 0, format, gl.UNSIGNED_BYTE, data);
    };
    send();
    for (const key of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, key, gl.NEAREST);
    for (const key of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, key, gl.CLAMP_TO_EDGE);
    return { texture, data, send, free: () => gl.deleteTexture(texture) };
  }

  /** Netz des Großhirns, name: fein oder grob */
  function glass(name) {
    const part = (end) => model.part(`${name}_${end}`), byte = { type: gl.BYTE, scaled: true };
    return mesh([[0, part('p'), 4, { type: gl.SHORT, scaled: true }], [1, part('n'), 3, { ...byte, stride: 4 }], [2, part('m'), 4, { type: gl.UNSIGNED_BYTE, scaled: true }], [3, part('q'), 4, byte]], part('i'));
  }

  /** Alles, was nicht vom Inhalt abhängt */
  function prepare() {
    gpu = { own: null, mirror: null, lanes: null };
    for (const name in SHADERS) gpu[`${name}Program`] = program(SHADERS[name]);
    const { positions, normals, looks, kinds, indices, lines } = model.base, points = new Float32Array(kinds.length * 4);
    kinds.forEach((kind, i) => points.set([positions[i * 3], positions[i * 3 + 1], positions[i * 3 + 2], kind / 32767], i * 4));
    gpu.base = mesh([[0, points, 4], [1, normals, 3], [2, looks, 4]], indices);
    gpu.coarse = glass('grob');
    gpu.fine = small ? gpu.coarse : glass('fein');
    const main = wires(model, 'haupt', 0.27 * MM, 1);
    gpu.main = lineMesh(main);
    gpu.walls = wallMesh(main);
    gpu.side = lineMesh(wires(model, 'neben', 0.1 * MM, 0.9));
    gpu.rings = lineMesh(lines.map(({ points: list, width, kind }) => ({ points: list, width, code: kind })));
    gpu.ground = mesh([[0, QUAD, 2]]);
    gpu.sharp = gl.getExtension('EXT_texture_filter_anisotropic');
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
  }

  const whole = (count) => ROW * Math.max(1, Math.ceil(count / ROW));

  /** Alles, was zum Inhalt gehört: Häuser, Lichtpunkte, Bögen, Farben je Platz */
  function lay() {
    for (const part of Object.values(gpu.own ?? {})) part?.free?.();
    const own = gpu.own = {}, map = new Uint8Array(whole(model.seats.length)).fill(NOWHERE);
    for (let s = 0; s < model.seats.length; s++) {
      const area = region.charCodeAt(s) - 65;
      if (area >= 0 && area < CORE) map[s] = area;
    }
    own.seats = table(map, gl.RED, gl.R8);
    if (!town) return;
    own.states = table(states.bytes, gl.RGBA, gl.RGBA8);
    states.changed = false;
    const box = (offset) => ({ each: true, stride: BOX * 4, offset }), { boxes } = town, most = Math.max(4, ...scene.points.map((p) => (p.kind === 'page' ? p.degree : 0)));
    if (boxes.length) own.houses = mesh([[0, CUBE.corners, 3], [1, CUBE.faces, 3], [2, boxes, 3, box(0)], [3, boxes, 3, box(12)], [4, boxes, 3, box(24)], [5, boxes, 4, box(36)], [6, boxes, 4, box(52)], [7, boxes, 3, box(68)]], CUBE.indices);
    const spots = new Float32Array(town.homes.filter((home) => home && home.point.kind !== 'raw').flatMap((home) => [...add(home.p, home.t, 1.1 * MM), (0.3 + 0.22 * Math.min(1, (home.point.degree / most) * 1.4)) * MM, (home.seed % 256) / 256, home.point.gid, home.region]));
    own.spots = spots.length ? mesh([[0, QUAD, 2], [1, spots, 4, { each: true, stride: 28 }], [2, spots, 3, { each: true, stride: 28, offset: 16 }]]) : null;
    own.spotCount = spots.length / 7;
    own.arcs = lineMesh(arcs(model, scene, town.homes));
    own.beams = lineMesh(beams(scene, town.homes));
    own.loops = loops(scene).map((way) => ({ ...wallMesh([way]), long: way.long }));
  }

  // --- Farben und Zustand ----------------------------------------------------------------------------------------------------------
  function paint() {
    const palette = NEON[theme], light = (hex) => linear(hex), of = (color) => light(color >= 0 ? palette.areas[color % 12] : palette.neutral);
    palette.areas.forEach((hex, i) => neon.set(light(hex), i * 3));
    colors = Array.from({ length: REGIONS }, (_, i) => (i === CORE ? light(palette.core) : i === RAW ? light(palette.raw) : i === SOURCES ? light(palette.source) : of(areaColors[i] ?? -1)));
  }
  let areaColors = [];

  /** Alle Werte laufen weich auf ihr Ziel zu. true, solange sich einer bewegt */
  function settle(dt, now) {
    const quick = now ? 1 : 1 - Math.exp(-dt * 6);
    let moving = false;
    const near = (value, goal) => {
      const gap = goal - value;
      if (Math.abs(gap) < 0.004) return goal;
      moving = true;
      return value + gap * quick;
    };
    for (let i = 0; i < REGIONS; i++) {
      strength[i] = near(strength[i], wanted[i] * fill[i]);
      regions.set(colors[i], i * 4);
      regions[i * 4 + 3] = strength[i];
    }
    if (!states) return moving;
    const { bytes, own, rest, glow, shown, shownGoal, ring, lit, stand } = states;
    for (let i = 0; i < glow.length; i++) {
      glow[i] = near(glow[i], own?.get(i) ?? strength[town.homes[i]?.region ?? NOWHERE] * rest);
      shown[i] = near(shown[i], shownGoal[i]);
      const at = i * 4, a = Math.round(255 * shown[i] * stand[i]), b = Math.round(clamp(glow[i], 0, 2) * 127.5);
      if (bytes[at] !== a || bytes[at + 1] !== b || bytes[at + 2] !== ring[i] || bytes[at + 3] !== lit[i]) {
        bytes.set([a, b, ring[i], lit[i]], at);
        states.changed = true;
      }
    }
    return moving;
  }

  // --- Zeichnen ----------------------------------------------------------------------------------------------------------------------
  /** Das halb so große Spiegelbild unter dem Boden */
  function mirrorTarget(w, h) {
    const old = gpu.mirror;
    if (old?.w === w && old.h === h) return old;
    if (old) {
      gl.deleteTexture(old.texture);
      gl.deleteRenderbuffer(old.depth);
      gl.deleteFramebuffer(old.frame);
    }
    const texture = gl.createTexture(), depth = gl.createRenderbuffer(), frame = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texStorage2D(gl.TEXTURE_2D, 1 + Math.floor(Math.log2(Math.max(w, h))), gl.RGBA8, w, h);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    for (const key of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, key, gl.CLAMP_TO_EDGE);
    gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, w, h);
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, depth);
    return gpu.mirror = { texture, depth, frame, w, h };
  }

  /** Dreibein der Spiegelwelt: rechts, Blickrichtung (waagerecht), oben. Aus der Nähe gilt die Straße als waagerecht. */
  function around(s) {
    const z = unit([0, 1, 2].map((i) => lerp(i === 2 ? 1 : 0, s.up[i], s.low))), back = s.z.map((v) => -v), y = unit(add(back, z, -dot(back, z))), x = cross(y, z);
    return [x[0], y[0], z[0], x[1], y[1], z[1], x[2], y[2], z[2]];
  }

  function drawForm(all, s, mirrored) {
    const use = mirrored ? gpu.mirrorProgram : gpu.glassProgram, net = mirrored || !fine || (small && s.u < 0.02) ? gpu.coarse : gpu.fine;
    use({ ...all, uMirror: mirrored ? 1 : 0, uPlate: 1 });
    gl.enable(gl.CULL_FACE);
    for (const side of BOTH) {
      gl.frontFace((side > 0) === mirrored ? gl.CW : gl.CCW);
      use({ uHalf: [side, GAP] });
      net.draw();
    }
    gl.disable(gl.CULL_FACE);
    gl.frontFace(mirrored ? gl.CW : gl.CCW); // auch ohne Aussortieren: Der Shader dreht danach die Rückseiten um
    use({ uHalf: [1, 0], uPlate: 0 });
    gpu.base.draw();
    gl.frontFace(gl.CCW);
  }

  function drawLines(all, s, mirrored, least) {
    const near = smooth(0.35, 0.7, s.u), band = gpu.bandProgram, wall = gpu.wallProgram, own = gpu.own, beat = lerp(0.86, 0.62, near), up = mirrored ? 1 : 0;
    const halves = (use, what) => BOTH.forEach((side) => {
      use({ uHalf: [side, GAP] });
      what.draw();
    });
    gl.enable(gl.BLEND);
    gl.depthMask(false);
    band({ ...all, uMirror: up, uZoom: 1 / Math.tan(s.field / 2), uLeast: (mirrored ? 0.8 : 0.64) * least, uGain: 1.15, uAhead: 2e-5, uBeat: [0.95, 0.42, beat, 0.17] });
    halves(band, gpu.main);
    band({ uHalf: [0, 0], uBeat: [0, 0, 0, 0] });
    gpu.rings.draw();
    if (!mirrored && near > 0.02) {
      band({ uGain: 0.75 * near, uBeat: [0.3, 0.22, 0.05, 0.16] });
      halves(band, gpu.side);
    }
    if (!mirrored && s.u > 0.1) {
      wall({ ...all, uMirror: 0, uFixed: 0, uHigh: 2.3 * MM, uGain: 0.95 * smooth(0.1, 0.4, s.u), uBeat: [0.95, 0.42, 0, 0.17] });
      halves(wall, gpu.walls);
    }
    if (own.arcs && arcGain > 0.01) {
      band({ uHalf: [0, 0], uGain: 1.2 * arcGain, uLeast: 0.8 * least, uBeat: [1.9, 0.42, 0.42, 0.34] });
      own.arcs.draw();
    }
    if (own.beams && s.low < 0.74 && arcGain > 0.01) {
      band({ uHalf: [0, 0], uGain: 1.1 * arcGain * (1 - smooth(0.35, 0.75, s.low)), uLeast: 0.58 * least, uBeat: [0.16, 0.3, 0.34, 0.22] });
      own.beams.draw();
    }
    if (gpu.lanes && routeGain > 0.01 && !mirrored) {
      band({ uHalf: [0, 0], uGain: 1.9 * routeGain, uLeast: 1.1 * least, uAhead: 6e-5, uBeat: [0.3, 0.3, 0.5, 0.24] });
      gpu.lanes.draw();
      band({ uAhead: 2e-5 });
    }
    const deep = (1 - smooth(0.3, 0.55, s.low)) * smooth(0.02, 0.3, s.eye[2] - FLOOR); // von unten wäre der Boden im Weg
    if (deep > 0.01 && own.loops) for (const way of own.loops) {
      wall({ ...all, uMirror: up, uFixed: 0.36, uHigh: 0.052, uGain: 1.1 * deep, uBeat: [way.long, 0, 0, 0.62], uHalf: [1, 0] });
      way.draw();
    }
    gl.depthMask(true);
    gl.disable(gl.BLEND);
  }
  let arcGain = 1, arcGoal = 1;

  function bindTables() {
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, gpu.own.seats.texture);
    if (gpu.own.states) {
      gl.activeTexture(gl.TEXTURE2);
      if (states.changed) gpu.own.states.send();
      states.changed = false;
      gl.bindTexture(gl.TEXTURE_2D, gpu.own.states.texture);
    }
    gl.activeTexture(gl.TEXTURE0);
  }

  /** Ein Bild. s: Blick (gehirnblick.js look()), view: seine Matrix, signs: zeichnet die Werbung mit */
  function render(s, view, signs = null) {
    if (gl.isContextLost()) return;
    const w = canvas.width, h = canvas.height, grown = smooth(0.24, 0.6, s.u), ground = s.low < 0.55 && s.eye[2] > FLOOR + 0.02, scale = h / s.h, age = time - wave.at;
    const all = { uView: view, uEye: s.eye, uPixels: [w / 2, h / 2], uAround: around(s), uDay: bright, uTime: time, uRegions: regions, uNeon: neon, uSeats: 1, uStates: 2, uImage: 0,
      uWave: [...wave.from, wave.on && age < 9 ? Math.max(age, 0.001) : 0] };
    bindTables();
    gl.enable(gl.DEPTH_TEST);
    if (ground) {
      const m = mirrorTarget(Math.max(2, w >> 1), Math.max(2, h >> 1));
      gl.bindFramebuffer(gl.FRAMEBUFFER, m.frame);
      gl.viewport(0, 0, m.w, m.h);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      const small = { ...all, uPixels: [m.w / 2, m.h / 2] };
      drawForm(small, s, true);
      drawLines(small, s, true, 1);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.bindTexture(gl.TEXTURE_2D, m.texture);
      gl.generateMipmap(gl.TEXTURE_2D);
    }
    gl.viewport(0, 0, w, h);
    gl.clearColor(0.9 * bright, 0.91 * bright, 0.93 * bright, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    drawForm(all, s, false);
    const { houses, spots, spotCount } = gpu.own;
    if (houses && (grown > 0.001 || scene.originals.length)) {
      gpu.houseProgram({ ...all, uGrown: grown });
      houses.many(town.boxes.length / BOX);
    }
    signs?.(all);
    if (ground) {
      gl.enable(gl.BLEND);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, gpu.mirror.texture);
      gpu.groundProgram({ ...all, uCover: 1 - smooth(0.35, 0.55, s.low) });
      gpu.ground.many(1);
      gl.disable(gl.BLEND);
    }
    drawLines(all, s, false, scale);
    if (spots && grown < 0.999) {
      gl.enable(gl.BLEND);
      gl.depthMask(false);
      gpu.pointProgram({ ...all, uZoom: 1 / Math.tan(s.field / 2), uLeast: 0.76 * scale, uGrown: grown, uAhead: 2e-4 });
      spots.many(spotCount);
      gl.depthMask(true);
      gl.disable(gl.BLEND);
    }
    gl.bindVertexArray(null);
  }

  prepare();
  paint();
  lay();
  return {
    gl, program, mesh,
    get lost() { return gl.isContextLost(); },
    get time() { return time; },
    get colors() { return colors; },
    get neon() { return neon; },
    get strength() { return strength; },
    get bright() { return bright; },
    get theme() { return theme; },
    get adProgram() { return gpu.adProgram; },
    /** Wie hell ein Haus oder eine Bautafel gerade ist */
    shine: (home) => (home.lot ? strength[home.region] : states.glow[home.point.gid] * states.shown[home.point.gid]),
    get sharp() { return gpu.sharp; },
    /** Neuer Inhalt (raum.js arrange) mit seiner Stadt (gehirnstadt.js buildTown) */
    show(next, nextTown) {
      [scene, town, region] = [next, nextTown, next.region];
      areaColors = scene.areas.map((area) => area.color);
      const count = scene.points.length, ones = (n) => new Float32Array(count).fill(n);
      states = { bytes: new Uint8Array(whole(count) * 4), own: null, rest: 1, glow: ones(1), shown: ones(1), shownGoal: ones(1), stand: ones(1), ring: new Uint8Array(count), lit: new Uint8Array(count), changed: true };
      wanted.fill(1);
      fill.fill(1);
      this.lanes(null);
      paint();
      settle(0, true);
      lay();
    },
    /** Aufteilung eines neuen Brains: nur Bereiche, noch keine Häuser */
    preview(areas, nextRegion) {
      region = nextRegion;
      areaColors = areas.map((area) => area.color);
      wanted.fill(1);
      fill.fill(1);
      town = states = null;
      scene = { areas: areas.map((area, index) => ({ ...area, index, pages: [] })), points: [], originals: [], links: [], inner: 0 };
      paint();
      lay();
    },
    setTheme(next) {
      theme = next;
      bright = theme === 'light' ? 1 : 0;
      paint();
    },
    /** Welche Bereiche wie stark leuchten: Funktion der Nummer */
    light(of) {
      for (let i = 0; i < REGIONS; i++) wanted[i] = of(i);
    },
    /** Hebt Seiten hervor. map: Nummer der Seite → Helligkeit von 0 bis 2, null = keine. rest: Anteil der anderen an der Helligkeit ihres Bereichs */
    mark(map, rest = 1) {
      if (states) Object.assign(states, { own: map, rest: map ? rest : 1 });
    },
    /** Diese Seiten ändert die KI gerade */
    rings(gids) {
      if (!states) return;
      states.ring.fill(0);
      for (const gid of gids) states.ring[gid] = 255;
    },
    /** gewählt oder unter dem Zeiger */
    point(gids) {
      if (!states) return;
      states.lit.fill(0);
      for (const gid of gids) states.lit[gid] = 255;
    },
    /** Stand eines Tages: Spätere Häuser fahren ein, Bereiche leuchten, soweit sie gefüllt sind. null = heute */
    setDay(day) {
      if (!states) return;
      for (const point of scene.points) states.shownGoal[point.gid] = day === null || point.kind === 'core' || point.born <= day ? 1 : 0;
      for (const { index, pages } of scene.areas) fill[index] = day === null || !pages.length ? 1 : 0.12 + 0.88 * (pages.filter((page) => page.born <= day).length / pages.length);
      arcGoal = day === null ? 1 : 0;
    },
    /** Wege durch die Straßen, null = keine */
    lanes(ways) {
      routes = ways?.length ? ways : null;
      if (!routes) return;
      gpu.lanes?.free();
      gpu.lanes = lineMesh(lanes(routes));
      routeGain = 0;
    },
    /** Startet eine Lichtwelle an diesem Ort */
    ripple(from = STEM_AT) {
      wave = { from, at: time, on: true };
    },
    /** dt: Zeit seit dem letzten Bild, flow: wie schnell die Lichter laufen (0 = sie stehen). true, solange sich etwas ändert */
    step(dt, flow = 1, now = false) {
      time += dt * flow;
      if (flow > 0.5 && time - wave.at > WAVE) this.ripple();
      if (!flow) wave.on = false;
      if (states) for (const home of town.homes) if (home) states.stand[home.point.gid] = home.stand;
      const quick = now ? 1 : 1 - Math.exp(-dt * 4), goal = routes ? 1 : 0;
      routeGain += (goal - routeGain) * quick;
      arcGain += (arcGoal - arcGain) * quick;
      return settle(dt, now) || Math.abs(goal - routeGain) > 0.01 || Math.abs(arcGoal - arcGain) > 0.01;
    },
    /** false: gröberes Netz, wenn der Rechner nicht mitkommt */
    set fine(value) { fine = value && !small; },
    get fine() { return fine; },
    render,
    /** Nach einem Ausfall der Grafikkarte alles neu anlegen */
    restore() {
      prepare();
      lay();
      if (routes) this.lanes(routes);
      if (states) states.changed = true;
    },
  };
}
