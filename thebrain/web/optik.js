// Die Optik der Bühne: Schlagschatten des Hauptlichts, Schatten in Winkeln und Fugen, Tiefenschärfe wie bei einer Kamera.
// raum.js zeichnet erst die Szene, hier wird daraus das fertige Bild.
import { FULL_VERTEX, HEAD } from './shader.js';

export const SHADOW = { size: 4096, reach: 1.42, middle: [0, -0.04, 0] }; // Kantenlänge der Schattenkarte und wie viel sie abdeckt
const NEAR = 0.05, FAR = 30; // wie in raum.js

/** Schlagschatten: 1 = im Licht. Gemessen an zwölf Stellen, damit der Rand weich ausläuft. */
export const SHADE = `
uniform highp sampler2DShadow uShadow;
uniform mat4 uShadowView;
uniform vec2 uShadowSoft;                // Weite des weichen Rands in der Karte, Versatz gegen Schatten auf sich selbst
float shadowed(vec3 p, vec3 n) {
  vec3 s = (uShadowView * vec4(p + n * uShadowSoft.y, 1.)).xyz * .5 + .5;
  if (any(greaterThan(abs(s - .5), vec3(.499)))) return 1.;
  float turn = 6.2832 * fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))), sum = 0.;
  for (int i = 0; i < 12; i++) {
    float a = turn + float(i) * 2.39996, r = sqrt((float(i) + .5) / 12.);
    sum += texture(uShadow, vec3(s.xy + vec2(cos(a), sin(a)) * r * uShadowSoft.x, s.z));
  }
  return sum / 12.;
}`;

const EYE = `
uniform vec2 uTan;                       // halber Öffnungswinkel quer und hoch
float depthOf(float d) { return ${(2 * NEAR * FAR).toFixed(4)} / (${(FAR + NEAR).toFixed(2)} - (d * 2. - 1.) * ${(FAR - NEAR).toFixed(2)}); }`;

// Winkel und Fugen: Wie viel der näheren Umgebung ragt über die Stelle hinaus? Halbe Auflösung.
const CORNER_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uDepth;
uniform float uReach;
${EYE}
vec3 place(vec2 at) {
  float z = depthOf(texture(uDepth, at).r);
  return vec3((at * 2. - 1.) * uTan * z, z);
}
void main() {
  vec3 p = place(vAt);
  if (p.z > 12.) { color = vec4(1., 1., 0., 1.); return; }
  vec2 px = 1. / vec2(textureSize(uDepth, 0));
  vec3 l = p - place(vAt - vec2(px.x, 0.)), r = place(vAt + vec2(px.x, 0.)) - p, d = p - place(vAt - vec2(0., px.y)), u = place(vAt + vec2(0., px.y)) - p;
  vec3 n = normalize(cross(abs(u.z) < abs(d.z) ? u : d, abs(r.z) < abs(l.z) ? r : l));
  if (n.z > 0.) n = -n;
  float turn = 6.2832 * fract(52.9829189 * fract(dot(floor(gl_FragCoord.xy), vec2(.06711056, .00583715)))), sum = 0.;
  vec2 wide = uReach / p.z / uTan * .5;
  wide *= min(1., .06 / max(wide.x, wide.y));
  for (int i = 0; i < 14; i++) {
    float a = turn + float(i) * 2.39996, s = (float(i) + .6) / 14.;
    vec3 v = place(vAt + vec2(cos(a), sin(a)) * s * wide) - p;
    float q = dot(v, v), f = max(0., 1. - q / (uReach * uReach));
    sum += f * max(0., dot(v, n) - .0012 * p.z) / (sqrt(q) + .0008);
  }
  color = vec4(clamp(1. - sum / 14. * 2.1, 0., 1.), min(p.z / 30., 1.), 0., 1.);
}`;

const SMOOTH_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage;
void main() {
  vec2 px = 1. / vec2(textureSize(uImage, 0)), own = texture(uImage, vAt).rg;
  float sum = 0., all = 0.;
  for (int x = -2; x < 2; x++) for (int y = -2; y < 2; y++) {
    vec2 s = texture(uImage, vAt + (vec2(x, y) + .5) * px).rg;
    float w = exp(-abs(s.g - own.g) * 9000. * (1. - own.g) / (own.g * 30. + .2)) + 1e-4;
    sum += s.r * w; all += w;
  }
  color = vec4(sum / all, own.g, 0., 1.);
}`;

// Tiefenschärfe, erster Schritt: halbe Auflösung, dazu je Stelle die Weite ihres Zerstreuungskreises (vor der Schärfe unter 0)
const BLUR_HEAD = `
uniform float uFocus, uBlur, uMost;      // Schärfe in dieser Entfernung, Blende, größter Kreis (Bildpunkte der halben Auflösung)
float circle(float z) { return clamp(uBlur * (z - uFocus) / z, -uMost, uMost); }`;
const HALF_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage, uDepth;
${EYE}
${BLUR_HEAD}
void main() {
  vec2 px = 1. / vec2(textureSize(uImage, 0));
  vec3 sum = vec3(0.);
  float all = 0., size[4], most = 0.;
  for (int i = 0; i < 4; i++) {
    size[i] = circle(depthOf(texture(uDepth, vAt + (vec2(i & 1, i >> 1) - .5) * px).r));
    if (abs(size[i]) > abs(most)) most = size[i];
  }
  for (int i = 0; i < 4; i++) {            // am Rand zählt nur, was unscharf ist: Scharfes nimmt das fertige Bild ohnehin aus der vollen Auflösung
    vec3 c = min(texture(uImage, vAt + (vec2(i & 1, i >> 1) - .5) * px).rgb, vec3(9.));
    float w = (.002 + step(abs(size[i] - most), .6)) / (1. + max(c.r, max(c.g, c.b)));
    sum += c * w; all += w;
  }
  color = vec4(sum / all, most);
}`;

// Zweiter Schritt: Licht aus der Umgebung einsammeln. Helle Fenster werden zu Scheibchen, wie bei einem lichtstarken Objektiv.
const BOKEH_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage;
uniform float uMost, uStep;
void main() {
  vec4 own = texture(uImage, vAt);
  vec2 px = 1. / vec2(textureSize(uImage, 0));
  float size = abs(own.a), all = 1., front = 0., count = 1.;
  vec3 sum = own.rgb;
  float r = uStep;
  for (float a = 0.; r < uMost; a += 2.39996) {
    vec4 s = texture(uImage, vAt + vec2(cos(a), sin(a)) * px * r);
    float c = abs(s.a);
    if (s.a > own.a) c = min(c, size * 2.); // was dahinter liegt, läuft nicht über Scharfes davor
    float m = smoothstep(r - .7, r + .7, c);
    sum += mix(sum / all, s.rgb, m);
    all += 1.;
    if (s.a < -.6) front += m;
    count += 1.;
    r += uStep / r;
  }
  color = vec4(sum / all, clamp(front / count * 2.6, 0., 1.));
}`;

// Dritter Schritt: die Lücken zwischen den Messpunkten glätten
const FILL_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage;
void main() {
  vec2 px = 1. / vec2(textureSize(uImage, 0));
  color = .25 * (texture(uImage, vAt + px) + texture(uImage, vAt - px) + texture(uImage, vAt + vec2(px.x, -px.y)) + texture(uImage, vAt + vec2(-px.x, px.y)));
}`;

const PICTURE_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage, uCorners, uSoft, uDepth, uVeil; // uVeil: Licht eines Ereignisses, liegt über der Unschärfe
uniform float uFade, uCorner;            // uCorner: wie kräftig Winkel und Fugen dunkeln
uniform vec3 uFadeColor;
${EYE}
${BLUR_HEAD}
vec3 soften(vec3 c) {                    // sehr helle Stellen weich begrenzen, ohne den Farbton zu ändern
  float peak = max(c.r, max(c.g, c.b));
  if (peak < .62) return c;
  float top = 1. - .1444 / (peak - .24);
  return mix(c * top / peak, vec3(top), 1. - 1. / (.12 * (peak - top) + 1.));
}
void main() {
  vec4 own = texture(uImage, vAt);
  vec3 c = own.rgb;
  // Deckung der Szene: 0 = feste Oberfläche, 1 = Licht, Himmel oder ein Punkt darüber. Nur Oberflächen dunkeln nach
  if (uCorner > 0.) c *= mix(1., texture(uCorners, vAt).r, uCorner * (1. - clamp(own.a, 0., 1.)));
  float hide = 0.;
  if (uBlur > .01) {
    vec4 soft = texture(uSoft, vAt);
    float size = abs(circle(depthOf(texture(uDepth, vAt).r))) * 2.;
    c = mix(c, soft.rgb, max(smoothstep(.7, 2.2, size), smoothstep(.0, .55, soft.a)));
    hide = smoothstep(.1, .9, soft.a);    // was unscharf davor steht, verdeckt es
  }
  vec4 veil = texture(uVeil, vAt) * (1. - hide);
  c = c * (1. - clamp(veil.a, 0., 1.)) + veil.rgb;
  c = mix(uFadeColor, clamp(soften(c), 0., 1.), uFade);
  c = mix(c * 12.92, 1.055 * pow(max(c, vec3(1e-5)), vec3(1. / 2.4)) - .055, step(vec3(.0031308), c));
  float noise = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))); // gegen Streifen im Verlauf
  color = vec4(c + (noise - .5) / 170., 1.);
}`;

const PROGRAMS = { corner: CORNER_FRAGMENT, smooth: SMOOTH_FRAGMENT, half: HALF_FRAGMENT, bokeh: BOKEH_FRAGMENT, fill: FILL_FRAGMENT, picture: PICTURE_FRAGMENT };

const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const unit = (a) => { const l = Math.hypot(...a) || 1; return a.map((v) => v / l); };

/** Matrix der Schattenkarte: Blick aus Richtung des Lichts auf eine Kugel um middle */
export function shadowView(key, middle, reach) {
  const z = key, x = unit(cross([0, 1, 0], z)), y = cross(z, x), s = 1 / reach;
  return new Float32Array([x[0] * s, y[0] * s, -z[0] * s, 0, x[1] * s, y[1] * s, -z[1] * s, 0, x[2] * s, y[2] * s, -z[2] * s, 0,
    -dot(x, middle) * s, -dot(y, middle) * s, dot(z, middle) * s, 1]);
}

/** tools: gl, program, sampling und format aus raum.js. small: Geräte mit wenig Speicher */
export function createOptics({ gl, program, sampling }, { format, small }) {
  const programs = Object.fromEntries(Object.entries(PROGRAMS).map(([name, source]) => [name, program([FULL_VERTEX, source])]));
  const empty = gl.createVertexArray(), size = small ? 2048 : SHADOW.size;

  /** Leere Schattenkarte: Textur nur für die Tiefe und der Rahmen, um hineinzuzeichnen */
  function chart(across) {
    const map = gl.createTexture(), frame = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, map);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, across, across);
    sampling(gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_FUNC, gl.LEQUAL);
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, map, 0);
    gl.drawBuffers([gl.NONE]);
    gl.readBuffer(gl.NONE);
    return { map, frame, across };
  }
  const main = chart(size);
  const clear = gl.createTexture(); // nichts davor
  gl.bindTexture(gl.TEXTURE_2D, clear);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
  sampling(gl.NEAREST);
  let extra = null; // zweite Karte, nur solange ein Ereignis läuft

  let halves = null, width = 0, height = 0;
  function plane(kind) {
    const texture = gl.createTexture(), frame = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texStorage2D(gl.TEXTURE_2D, 1, kind, width, height);
    sampling(gl.LINEAR);
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
    return { texture, frame };
  }
  function resize(w, h) {
    if (halves) for (const { texture, frame } of Object.values(halves)) { gl.deleteTexture(texture); gl.deleteFramebuffer(frame); }
    width = Math.max(1, w >> 1);
    height = Math.max(1, h >> 1);
    halves = { corners: plane(gl.RGBA8), still: plane(gl.RGBA8), half: plane(format), soft: plane(format) };
  }

  function pass(name, to, images, numbers) {
    const { p, at } = programs[name];
    gl.useProgram(p);
    gl.bindFramebuffer(gl.FRAMEBUFFER, to);
    Object.entries(images).forEach(([uniform, texture], i) => {
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.uniform1i(at[uniform], i);
    });
    for (const [uniform, value] of Object.entries(numbers)) {
      if (!at[uniform]) continue;
      if (!Array.isArray(value)) gl.uniform1f(at[uniform], value);
      else gl[`uniform${value.length}fv`](at[uniform], value);
    }
    gl.bindVertexArray(empty);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.activeTexture(gl.TEXTURE0);
  }

  return {
    resize,
    get size() { return width; },
    /** größter Zerstreuungskreis in Bildpunkten der halben Auflösung */
    get most() { return Math.max(2, height / 44); },

    /** Schattenkarte zeichnen: draw(view) malt alles, was Schatten wirft. Liefert die Werte für SHADE. second: in die zweite Karte */
    shadows(key, draw, { middle = SHADOW.middle, reach = SHADOW.reach, second = false } = {}) {
      const view = shadowView(key, middle, reach), { map, frame, across } = second ? (extra ??= chart(size)) : main;
      gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
      gl.viewport(0, 0, across, across);
      gl.enable(gl.DEPTH_TEST);
      gl.depthFunc(gl.LEQUAL);
      gl.depthMask(true);
      gl.clearDepth(1);
      gl.clear(gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.POLYGON_OFFSET_FILL);
      gl.polygonOffset(1.6, 3);
      draw(view);
      gl.disable(gl.POLYGON_OFFSET_FILL);
      return { map, view, soft: [0.0016 / reach, 0.0009 * (4096 / across) * (reach / SHADOW.reach)] };
    },

    /** Die zweite Schattenkarte wieder freigeben */
    forget() {
      if (!extra) return;
      gl.deleteTexture(extra.map);
      gl.deleteFramebuffer(extra.frame);
      extra = null;
    },

    /** Fertiges Bild. from: Textur der Szene und ihre Tiefe. lens: focus (Entfernung) und blur (Blende, 0 = alles scharf) */
    finish(from, { tan, focus, blur, corner, fade, fadeColor }) {
      const lens = { uTan: tan, uFocus: focus, uBlur: blur * height, uMost: this.most };
      gl.viewport(0, 0, width, height);
      if (corner > 0) {
        pass('corner', halves.corners.frame, { uDepth: from.depth }, { uTan: tan, uReach: 0.045 });
        pass('smooth', halves.still.frame, { uImage: halves.corners.texture }, {});
      }
      if (lens.uBlur > 0.01) {
        pass('half', halves.half.frame, { uImage: from.image, uDepth: from.depth }, lens);
        pass('bokeh', halves.soft.frame, { uImage: halves.half.texture }, { uMost: lens.uMost, uStep: Math.max(0.8, lens.uMost ** 2 / 240) });
        pass('fill', halves.half.frame, { uImage: halves.soft.texture }, {});
      }
      gl.viewport(0, 0, from.width, from.height);
      pass('picture', null, { uImage: from.image, uCorners: halves.still.texture, uSoft: halves.half.texture, uDepth: from.depth, uVeil: from.veil || clear },
        { ...lens, uCorner: corner, uFade: fade, uFadeColor: [...fadeColor] });
    },
  };
}
