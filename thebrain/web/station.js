// Die Raumstation im Orbit: Himmel, Schiffe und die Werte für die Außenhaut. Wo Seiten und Verbindungen auf ihr liegen,
// steht in stationsbau.js, den Ablauf je Bild bestimmt raum.js.
// Die Bilder und Modelle dazu erzeugen die Programme in werkzeuge/sternenbasis.
import { createParts, hiddenBy, unpackParts } from './bauteile.js';
import { STATION_SHADERS } from './stationshader.js';

const PATH = '/static/sternenbasis/';
const HOME = 1.34; // Blickrichtung der Startansicht (siehe buehne.js): Danach richtet sich, was dort am Himmel steht
const DEGREE = Math.PI / 180;
const STARS = 9000;
const DARK = [0, 0, 0, 0]; // kein Lichtblitz

const LOOKS = {
  dark: {
    scene: 'nacht', day: 0,
    key: [1.27, 1.34, 1.46], sky: [0.085, 0.10, 0.135], ground: [0.16, 0.25, 0.38], sun: [2.7, 2.15, 1.55],
    crown: [0.42, 0.445, 0.48], craft: [0.42, 0.445, 0.48], deep: [0.22, 0.24, 0.275], line: [0.30, 0.72, 1.0], tint: 0.11,
    planet: { half: 42, left: 20, up: -50, sunTurn: 75, sun: 62, bakedTurn: -62, high: 0.03, gain: 0.85 },
    nebula: 0.105, shade: [0.50, 0.45, 0.80, 0.21], shadeColor: [0.004, 0.006, 0.010], stars: true, body: [1, 1],
  },
  light: { // über den Wolken
    scene: 'tag', day: 1,
    key: [1.62, 1.57, 1.47], sky: [0.34, 0.42, 0.55], ground: [0.40, 0.42, 0.45], sun: [0.9, 0.83, 0.70],
    crown: [0.50, 0.515, 0.535], craft: [0.36, 0.375, 0.395], deep: [0.30, 0.32, 0.35], line: [0.05, 0.30, 0.55], tint: 0.08,
    planet: { half: 97, left: 0, up: -89.99, sunTurn: -64, sun: 123, bakedTurn: 118, high: 83 * DEGREE, gain: 1 },
    nebula: 0, shade: [0.42, 0.20, 0.34, 0.20], shadeColor: [0.86, 0.90, 0.93], stars: false, body: [0.42, 0.22],
  },
};

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const plus = (a, b, s = 1) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
const times = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a) => times(a, 1 / (Math.hypot(...a) || 1));

/** Richtung am Himmel: Grad links von der Startansicht und Grad über der Waagerechten */
function heading(left, up) {
  const a = left * DEGREE, e = up * DEGREE, ahead = [-Math.sin(HOME), 0, -Math.cos(HOME)], aside = [-Math.cos(HOME), 0, Math.sin(HOME)];
  return plus(times(plus(times(ahead, Math.cos(a)), aside, Math.sin(a)), Math.cos(e)), [0, Math.sin(e), 0]);
}

/** Lage des Planeten: Richtung zur Mitte, die zwei Achsen seines Bilds und die Sonne dazu */
function orbit({ left, up, sunTurn, sun, bakedTurn }) {
  const at = heading(left, up), top = unit(plus([0, 1, 0], at, -at[1])), right = cross(at, top), t = sunTurn * DEGREE, w = bakedTurn * DEGREE;
  const e = plus(times(top, Math.cos(t)), right, Math.sin(t)), f = plus(times(right, Math.cos(t)), top, -Math.sin(t));
  return { at, x: plus(times(e, Math.cos(w)), f, -Math.sin(w)), y: plus(times(e, Math.sin(w)), f, Math.cos(w)),
    sun: plus(times(at, Math.cos(sun * DEGREE)), e, Math.sin(sun * DEGREE)) };
}

/** Lage eines Schiffs als Matrix: Ort, Richtung des Bugs, Neigung zur Seite, Größe */
function placed(at, ahead, size, bank = 0) {
  const z = unit(ahead), x0 = unit(cross([0, 1, 0], z)), y0 = cross(z, x0), c = Math.cos(bank), s = Math.sin(bank);
  const x = plus(times(x0, c), y0, s), y = plus(times(y0, c), x0, -s);
  return new Float32Array([...times(x, size), 0, ...times(y, size), 0, ...times(z, size), 0, ...at, 1]);
}

const berth = (number, out, size) => { // festgemacht an einer der zwölf Andockstellen am Ring, Bug zum Tor
  const a = (number * 30 + 7.5) * DEGREE, way = [Math.sin(a), 0, Math.cos(a)];
  return placed(times(way, 1.10 + 0.125 + out), times(way, -1), size);
};
/** Runde um die Station. Zeit in Sekunden, start in Runden. */
const round = ({ radius, high, tilt = 0, turn = 0, seconds, start, size, center = [0, 0, 0] }) => {
  const at = (t) => {
    const a = (t / seconds + start) * Math.PI * 2;
    return plus(center, [Math.sin(a) * radius, high + tilt * Math.sin(a + turn), Math.cos(a) * radius]);
  };
  return (time) => placed(at(time), plus(at(time + 0.05 * Math.abs(seconds)), at(time), -1), size, seconds > 0 ? 0.16 : -0.16);
};
const FLEET = [ // Modell, Lage zur Zeit t, Kacheln der Außenhaut je Maß, Anteil heller Fenster
  { model: 'kreuzer', at: round({ radius: 1.62, high: 0.66, tilt: 0.12, turn: 1.6, seconds: 300, start: 0.49, size: 0.46 }), tiles: 1.1, lit: 0.72 },
  { model: 'kreuzer', at: ((m) => () => m)(berth(4, 0.125, 0.30)), tiles: 0.9, lit: 0.6 },
  { model: 'frachter', at: ((m) => () => m)(berth(9, 0.135, 0.27)), tiles: 0.8, lit: 0.5 },
  { model: 'frachter', at: round({ radius: 2.7, high: 0.72, tilt: 0.22, turn: 1, seconds: -420, start: 0.92, size: 0.26 }), tiles: 0.8, lit: 0.5 },
  { model: 'faehre', at: round({ radius: 0.86, high: 0.17, tilt: 0.03, seconds: 58, start: 0.20, size: 0.040 }), tiles: 0.35, lit: 0.8 },
  { model: 'faehre', at: round({ radius: 1.42, high: 0.16, tilt: 0.24, turn: 2.2, seconds: 74, start: 0.05, size: 0.042 }), tiles: 0.35, lit: 0.8 },
  { model: 'faehre', at: round({ radius: 0.48, high: 0.42, tilt: 0.12, turn: 0.7, seconds: -52, start: 0.42, size: 0.038 }), tiles: 0.35, lit: 0.8 },
  { model: 'faehre', at: round({ radius: 0.80, high: -0.26, tilt: 0.06, turn: 4, seconds: -66, start: 0.30, size: 0.040 }), tiles: 0.35, lit: 0.8 },
];

// --- Laden ---------------------------------------------------------------------------------------------------------------
const loaded = new Map();
const once = (name, load) => {
  if (!loaded.has(name)) loaded.set(name, load().catch((error) => { loaded.delete(name); throw error; }));
  return loaded.get(name);
};
async function fetched(name) {
  const response = await fetch(PATH + name);
  if (!response.ok) throw new Error(`${name}: ${response.status}`);
  return response;
}
// iPhone und iPad haben wenig Speicher für Bilder: Dort reicht für Planet und Nebel die halbe Größe.
const HALF = { 'planet-nacht': [2048, 2048], 'planet-tag': [2048, 2048], nebel: [2048, 1024] };
const image = (name) => once(name, async () => {
  const half = matchMedia('(pointer: coarse)').matches && HALF[name], size = half ? { resizeWidth: half[0], resizeHeight: half[1], resizeQuality: 'high' } : {};
  return createImageBitmap(await (await fetched(`${name}.webp`)).blob(), { premultiplyAlpha: 'none', colorSpaceConversion: 'none', ...size });
});
const models = () => once('modelle', async () => {
  const [head, data] = await Promise.all([fetched('modelle.json').then((r) => r.json()), fetched('modelle.bin.gz').then((r) => r.arrayBuffer())]);
  return { head, data };
});
export const loadBuilding = () => once('station', async () => {
  const [head, data] = await Promise.all([fetched('station.json').then((r) => r.json()), fetched('station.bin.gz').then((r) => r.arrayBuffer())]);
  return { head, data };
});

/** Die feinen Teile auf der Hülle */
const fittings = (scale) => once('bauteile', async () => {
  const [head, data] = await Promise.all([fetched('bauteile.json').then((r) => r.json()), fetched('bauteile.bin.gz').then((r) => r.arrayBuffer())]);
  return { head, data, parts: unpackParts(head, data, scale) };
});

/** Alles, was eine Fassung (hell oder dunkel) braucht, aus dem Netz holen. */
export async function loadStation(theme, scale) {
  const { scene } = LOOKS[theme], names = ['huelle-form', 'huelle-stoff', 'huelle-licht', 'nebel', 'mond', 'ringplanet', `planet-${scene}`, `rand-${scene}`];
  const [geometry, small, ...images] = await Promise.all([models(), fittings(scale), ...names.map(image)]);
  return { geometry, small, images: Object.fromEntries(names.map((name, i) => [name, images[i]])) };
}

// --- Zeichnen ------------------------------------------------------------------------------------------------------------
/** tools: Helfer aus raum.js (gl, program, buffer, random). files: Ergebnis von loadStation. model: die Station (stationsbau.js) */
export function createStation({ gl, program, buffer, random }, files, model) {
  const programs = {}, textures = {}, empty = gl.createVertexArray();
  for (const [name, source] of Object.entries(STATION_SHADERS)) programs[name] = program(source);
  const sharp = gl.getExtension('EXT_texture_filter_anisotropic');

  function texture(name, picture) {
    if (textures[name]) return;
    textures[name] = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, textures[name]);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, picture);
    gl.generateMipmap(gl.TEXTURE_2D);
    const tiled = name.startsWith('huelle'), wrap = tiled || name === 'nebel' || name.startsWith('rand') ? gl.REPEAT : gl.CLAMP_TO_EDGE;
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, tiled ? gl.REPEAT : gl.CLAMP_TO_EDGE);
    if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, tiled ? 4 : 2);
  }
  const add = ({ images }) => { for (const [name, picture] of Object.entries(images)) texture(name, picture); };
  add(files);

  const { head, data } = files.geometry, crafts = gl.createVertexArray();
  gl.bindVertexArray(crafts);
  buffer(gl.ARRAY_BUFFER, new Uint8Array(data, 0, head.points * 12));
  for (const [at, size, type, offset] of [[0, 3, gl.SHORT, 0], [1, 2, gl.BYTE, 6], [2, 2, gl.UNSIGNED_BYTE, 8]]) {
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, size, type, true, 12, offset);
  }
  const indices = new Uint16Array(data, head.points * 12, head.indices), wide = new Uint32Array(head.indices);
  for (const m of Object.values(head.modelle)) for (let i = m.start; i < m.start + m.count; i++) wide[i] = indices[i] + m.first;
  buffer(gl.ELEMENT_ARRAY_BUFFER, wide);
  gl.bindVertexArray(null);

  const hull = gl.createVertexArray();
  gl.bindVertexArray(hull);
  buffer(gl.ARRAY_BUFFER, model.vertices);
  for (const [at, size, type, offset] of [[0, 3, gl.SHORT, 0], [1, 4, gl.BYTE, 8], [2, 2, gl.UNSIGNED_BYTE, 12]]) {
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, size, type, true, 16, offset);
  }
  buffer(gl.ELEMENT_ARRAY_BUFFER, model.index);
  gl.bindVertexArray(null);

  const { parts } = files.small, small = createParts({ gl, buffer }, files.small.head, files.small.data, parts);

  const skies = {}, stars = {};
  const MOON = { at: heading(-14.5, 1.2), size: 1.35, gain: 0.8, round: true, name: 'mond', shape: 1 };
  const GIANT = { at: heading(172, 6), size: 5.2, gain: 1, round: false, name: 'ringplanet', shape: 1400 / 900 };

  /** Sterne, die der Planet nicht verdeckt: viele schwache, wenige helle, dichter im Band des Nebels */
  function starsOf(name, sky, { half }) {
    if (stars[name]) return stars[name];
    const R = random(1966), rows = [];
    while (rows.length < STARS * 6) {
      const y = R() * 2 - 1, a = R() * Math.PI * 2, r = Math.sqrt(1 - y * y), d = [r * Math.cos(a), y, r * Math.sin(a)];
      const band = 0.42 * d[0] + 0.8 * d[1] - 0.43 * d[2], light = Math.min(1.8, 0.085 * R() ** -0.62), tone = R(), more = R();
      if (R() > 0.45 + 0.55 * Math.exp(-((band / 0.24) ** 2)) || dot(d, sky.at) > Math.cos((half + 0.2) * DEGREE)) continue;
      if ([MOON, GIANT].some((b) => dot(d, b.at) > Math.cos(b.size * 1.02 * DEGREE))) continue;
      rows.push(...d, light, tone, more);
    }
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    buffer(gl.ARRAY_BUFFER, new Float32Array(rows));
    for (const [at, size, offset] of [[0, 4, 0], [1, 2, 16]]) {
      gl.enableVertexAttribArray(at);
      gl.vertexAttribPointer(at, size, gl.FLOAT, false, 24, offset);
      gl.vertexAttribDivisor(at, 1);
    }
    gl.bindVertexArray(null);
    stars[name] = vao;
    return vao;
  }

  let look = LOOKS.dark, sky = null;
  function setTheme(theme) {
    look = LOOKS[theme];
    skies[theme] ??= orbit(look.planet);
    sky = skies[theme];
  }
  setTheme('dark');

  function use(name) {
    gl.useProgram(programs[name].p);
    return programs[name].at;
  }
  function bind(at, pairs) {
    pairs.forEach(([uniform, name], i) => {
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, textures[name]);
      gl.uniform1i(at[uniform], i);
    });
    gl.activeTexture(gl.TEXTURE0);
  }
  const numbers = (at, list) => { for (const [name, value] of Object.entries(list)) gl.uniform1f(at[name], value); };
  const vectors = (at, list) => { for (const [name, value] of Object.entries(list)) gl.uniform3fv(at[name], value); };
  const PLATES = [['uForm', 'huelle-form'], ['uStuff', 'huelle-stoff'], ['uLamps', 'huelle-licht']];

  /** Licht für Hülle und Schiffe. v: Blick (eye, key, view, pixel, time) */
  function light(at, v) {
    const facing = Math.max(0, dot(v.back, sky.sun)) ** 1.5; // mit der Sonne im Rücken nicht überbelichten
    vectors(at, { uEye: v.eye, uKey: v.key, uKeyColor: times(look.key, 1 - 0.72 * facing), uSky: look.sky, uGround: look.ground, uSun: sky.sun,
      uSunColor: times(look.sun, 1 - 0.68 * facing), uPlanet: sky.at });
    numbers(at, { uDay: look.day, uPixel: v.pixel, uEdge: Math.cos(look.planet.half * DEGREE) });
    bind(at, PLATES);
    gl.activeTexture(gl.TEXTURE0 + 7);
    gl.bindTexture(gl.TEXTURE_2D, v.shadow.map);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(at.uShadow, 7);
    gl.uniformMatrix4fv(at.uShadowView, false, v.shadow.view);
    gl.uniform3f(at.uShadowSoft, ...v.shadow.soft, v.turn);
    gl.uniform4fv(at.uLamp, v.lamp ?? DARK);
    gl.uniform3fv(at.uLampColor, v.lampColor ?? DARK.slice(1));
    gl.uniformMatrix4fv(at.uView, false, v.view);
  }

  return {
    add, setTheme, light,
    get look() { return look; },
    get background() { return look.shadeColor; },
    get line() { return look.line; },

    /** Außenhaut einrichten. Der Aufrufer setzt danach Bereiche und Regler und zeichnet das Netz. */
    hull(v, lit) {
      const at = use('hull');
      light(at, v);
      vectors(at, { uCrown: look.crown, uDeep: look.deep, uLine: look.line });
      numbers(at, { uTint: look.tint });
      gl.uniform1fv(at.uLit, lit);
      return at;
    },

    /** Die Station selbst. regions: Bereich je Punkt, back: nur die Rückseiten (für den Blick hinein) */
    draw(at, regions, back) {
      gl.uniform1i(at.uBack, back ? 1 : 0);
      gl.bindVertexArray(hull);
      gl.bindBuffer(gl.ARRAY_BUFFER, regions);
      gl.enableVertexAttribArray(3);
      gl.vertexAttribIPointer(3, 1, gl.UNSIGNED_BYTE, 1, 0);
      gl.enable(gl.CULL_FACE);
      gl.cullFace(back ? gl.FRONT : gl.BACK);
      gl.drawElements(gl.TRIANGLES, model.index.length, gl.UNSIGNED_INT, 0);
      gl.disable(gl.CULL_FACE);
    },

    /** Alles, was Schatten wirft, aus Sicht des Lichts. shape: setzt die Regler, die die Form ändern */
    cast(from, v, shape, away) {
      let at = use('castHull');
      gl.uniformMatrix4fv(at.uView, false, from);
      shape(at);
      gl.bindVertexArray(hull);
      gl.drawElements(gl.TRIANGLES, model.index.length, gl.UNSIGNED_INT, 0);
      if (away < 0.99) {
        at = use('castPart');
        gl.uniformMatrix4fv(at.uView, false, from);
        shape(at);
        gl.uniform1f(at.uAway, away);
        small.draw(at, true);
      }
      at = use('castCraft');
      gl.uniformMatrix4fv(at.uView, false, from);
      gl.bindVertexArray(crafts);
      for (const craft of FLEET) {
        const m = head.modelle[craft.model];
        gl.uniformMatrix4fv(at.uModel, false, craft.at(v.time));
        gl.uniform1f(at.uSize, m.scale);
        gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_INT, m.start * 4);
      }
    },

    /** Bauteile neu einteilen. regionOf: Platz der Station → Bereich, spots: Orte, an denen eine Seite liegt */
    lay(regionOf, spots) {
      small.lay(Uint8Array.from(parts, (part) => regionOf(part.slot)), hiddenBy(parts, spots));
    },
    choose: (v, coarse) => small.choose(v, coarse),

    /** Die feinen Teile auf der Hülle, away: 0 bis 1, wie weit sie eingezogen sind */
    fittings(v, lit, regions, fold, away) {
      const at = use('part');
      light(at, v);
      gl.uniform3fv(at.uCrown, look.crown);
      numbers(at, { uTint: look.tint, uTime: v.time, uFold: fold, uAway: away });
      gl.uniform4fv(at.uRegions, regions);
      gl.uniform1fv(at.uLit, lit);
      gl.enable(gl.DEPTH_TEST);
      small.draw(at);
    },

    /** Himmel samt Planet, Sternen, Mond und Ringplanet, nur wo noch nichts anderes steht. warp: 0 bis 1 während eines Flugs. Hinter Fasern (glass) wird es ruhiger. */
    sky(v, warp, glass) {
      let at = use('sky');
      gl.enable(gl.DEPTH_TEST);
      gl.depthMask(false);
      const { planet } = look;
      bind(at, [['uNebula', 'nebel'], ['uSurface', `planet-${look.scene}`], ['uLimb', `rand-${look.scene}`]]);
      vectors(at, { uRight: v.right, uUp: v.up, uBack: v.back, uPlanet: sky.at, uPlanetX: sky.x, uPlanetY: sky.y, uSun: sky.sun, uShadeColor: look.shadeColor });
      gl.uniform2f(at.uTan, v.tan * v.aspect, v.tan);
      gl.uniform2f(at.uShift, v.shift[0], v.shift[1]);
      numbers(at, { uHalf: planet.half * DEGREE, uHigh: planet.high, uPlanetGain: planet.gain * (1 - (look.day ? 0 : 0.6) * glass), uNebulaGain: look.nebula * (1 - 0.4 * glass), uDay: look.day });
      gl.uniform4fv(at.uShade, v.bare ? [0, 0, 0, 0] : look.shade); // läuft ein Ereignis, steht am Rand keine Schrift
      gl.bindVertexArray(empty);
      gl.drawArrays(gl.TRIANGLES, 0, 3);

      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      if (look.stars) {
        at = use('star');
        gl.uniformMatrix4fv(at.uView, false, v.view);
        gl.uniform2f(at.uPixels, v.width / 2, v.height / 2);
        gl.uniform3fv(at.uAhead, times(v.back, -1));
        numbers(at, { uWarp: warp, uSize: Math.max(0.9 * v.height / v.fine, v.height / 1150), uTime: v.time });
        gl.bindVertexArray(starsOf(look.scene, sky, planet));
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, STARS);
      }

      gl.bindVertexArray(empty);
      at = use('body');
      gl.uniformMatrix4fv(at.uView, false, v.view);
      for (const body of [MOON, GIANT]) {
        const right = unit(cross(body.at, [0, 1, 0])), up = cross(right, body.at), size = Math.tan(body.size * DEGREE);
        bind(at, [['uImage', body.name]]);
        vectors(at, { uAt: body.at, uX: times(right, size * body.shape), uY: times(up, size) });
        gl.uniform1i(at.uRound, body.round ? 1 : 0);
        numbers(at, { uGain: body.gain * look.body[0], uSolid: look.body[1] });
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      }
      gl.disable(gl.BLEND);
      gl.disable(gl.DEPTH_TEST);
      gl.depthMask(true);
    },

    /** Schiffe, mit Tiefe */
    fleet(v) {
      const at = use('craft');
      light(at, v);
      gl.uniform3fv(at.uCrown, look.craft);
      gl.enable(gl.DEPTH_TEST);
      gl.bindVertexArray(crafts);
      FLEET.forEach((craft, i) => {
        const m = head.modelle[craft.model], beat = (v.time * 0.8 + i * 0.37) % 1;
        gl.uniformMatrix4fv(at.uModel, false, craft.at(v.time));
        numbers(at, { uSize: m.scale, uScale: craft.tiles, uTime: v.time, uLit: craft.lit, uBlink: beat < 0.12 ? 1.6 : 0.25 });
        gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_INT, m.start * 4);
      });
      gl.disable(gl.DEPTH_TEST);
    },
  };
}
