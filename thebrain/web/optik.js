// Die Optik der Bühne: Schlagschatten des Hauptlichts, Schatten in Winkeln und Fugen, Tiefenschärfe wie bei einer Kamera.
// Dazu die Ruhe im Bild: Jedes Bild ist um einen Bruchteil eines Bildpunkts versetzt und fließt mit den Bildern davor zusammen.
// So stehen feine Kanten still, und die Szene darf gröber gezeichnet werden als das fertige Bild.
// raum.js zeichnet erst die Szene, hier wird daraus das fertige Bild.
import { FULL_VERTEX, HEAD } from './shader.js';

export const SHADOW = { size: 4096, reach: 1.42, middle: [0, -0.04, 0] }; // Kantenlänge der Schattenkarte und wie viel sie abdeckt
const CALM = 0.22; // so viel der Unschärfe bekommt das Weltall ab
const FAR = 30; // wie in raum.js

/** Schlagschatten: 1 = im Licht. Gemessen an acht Stellen, die in jedem Bild andere sind, damit der Rand weich ausläuft. */
export const SHADE = `
uniform highp sampler2DShadow uShadow;
uniform mat4 uShadowView;
uniform vec3 uShadowSoft;                // Weite des weichen Rands in der Karte, Versatz gegen Schatten auf sich selbst, Drehung des Musters
float shadowed(vec3 p, vec3 n) {
  vec3 s = (uShadowView * vec4(p + n * uShadowSoft.y, 1.)).xyz * .5 + .5;
  if (any(greaterThan(abs(s - .5), vec3(.499)))) return 1.;
  float turn = 6.2832 * fract(uShadowSoft.z + 52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))), sum = 0.;
  for (int i = 0; i < 8; i++) {
    float a = turn + float(i) * 2.39996, r = sqrt((float(i) + .5) / 8.);
    sum += texture(uShadow, vec3(s.xy + vec2(cos(a), sin(a)) * r * uShadowSoft.x, s.z));
  }
  return sum / 8.;
}`;

const EYE = `
uniform vec2 uTan;                       // halber Öffnungswinkel quer und hoch
uniform float uNear;
float depthOf(float d) { return uNear * ${FAR}. / (${FAR}. - d * (${FAR}. - uNear)); }`;

// Winkel und Fugen: Wie viel der näheren Umgebung ragt über die Stelle hinaus? Halbe Auflösung.
const CORNER_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uDepth;
uniform float uReach, uTurn;
uniform vec2 uShift;
${EYE}
vec3 place(vec2 at) {
  float z = depthOf(texture(uDepth, at).r);
  return vec3((at * 2. - 1. - uShift) * uTan * z, z);
}
void main() {
  vec3 p = place(vAt);
  if (p.z > 12.) { color = vec4(1., 1., 0., 1.); return; }
  vec2 px = 1. / vec2(textureSize(uDepth, 0));
  vec3 l = p - place(vAt - vec2(px.x, 0.)), r = place(vAt + vec2(px.x, 0.)) - p, d = p - place(vAt - vec2(0., px.y)), u = place(vAt + vec2(0., px.y)) - p;
  vec3 n = normalize(cross(abs(u.z) < abs(d.z) ? u : d, abs(r.z) < abs(l.z) ? r : l));
  if (n.z > 0.) n = -n;
  float turn = 6.2832 * fract(uTurn + 52.9829189 * fract(dot(floor(gl_FragCoord.xy), vec2(.06711056, .00583715)))), sum = 0.;
  vec2 wide = uReach / p.z / uTan * .5;
  wide *= min(1., .06 / max(wide.x, wide.y));
  for (int i = 0; i < 10; i++) {
    float a = turn + float(i) * 2.39996, s = (float(i) + .6) / 10.;
    vec3 v = place(vAt + vec2(cos(a), sin(a)) * s * wide) - p;
    float q = dot(v, v), f = max(0., 1. - q / (uReach * uReach));
    sum += f * max(0., dot(v, n) - .0012 * p.z) / (sqrt(q) + .0008);
  }
  color = vec4(clamp(1. - sum / 10. * 2.1, 0., 1.), min(p.z / 30., 1.), 0., 1.);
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

// Scharf ist nicht nur eine Entfernung, sondern ein Bereich darum: Eine ganze Kugel oder ein Schiff von vorn bis hinten bleibt klar,
// erst davor und dahinter verschwimmt das Bild. Ergebnis: Abstand zu diesem Bereich, davor unter 0
export const DEPTH_OF_FIELD = `
float unsharp(float z, float focus) { return z - clamp(z, focus * .68, focus * 1.34); }`;

// Zusammenfließen: Wo stand jede Stelle im Bild davor? Von dort kommt die Vorgeschichte, aber nur in den Farben, die es ringsum gerade gibt.
// Sonst zögen bewegte Dinge Schlieren. Alpha trägt die Weite des Zerstreuungskreises (0,5 = scharf, darunter vor der Schärfe).
const MERGE_FRAGMENT = `${HEAD}
${DEPTH_OF_FIELD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage, uDepth, uCorners, uPast;
uniform vec3 uEye, uRight, uUp, uBack;
uniform vec2 uShift, uJitter, uFine;     // Lage der Bildmitte, Versatz dieses Bilds, wie viel feiner das fertige Bild ist als die Szene
uniform mat4 uBefore, uBody, uBodyBefore; // Blick im Bild davor. Ein bewegter Körper: Raum → Würfel von -1 bis 1, zurück in den Raum davor
uniform float uFresh, uCorner, uFocus, uBlur, uMost, uShell; // uShell: Halbmesser des Schilds. Dann geht es um das Licht davor, und Alpha ist seine Deckung
${EYE}
vec3 tame(vec3 c) { return c / (1. + max(c.r, max(c.g, c.b))); }         // Glanzlichter zählen nicht hundertfach
vec3 wild(vec3 c) { return c / max(1. - max(c.r, max(c.g, c.b)), .004); }
vec4 past(vec2 at) {                     // weiche Kurve durch 16 Bildpunkte: So bleibt das Bild auch nach vielen Schritten scharf
  vec2 size = vec2(textureSize(uPast, 0)), p = at * size, mid = floor(p - .5) + .5, f = p - mid;
  vec2 w0 = f * (-.5 + f * (1. - .5 * f)), w1 = 1. + f * f * (-2.5 + 1.5 * f), w2 = f * (.5 + f * (2. - 1.5 * f)), w3 = f * f * (-.5 + .5 * f), w = w1 + w2;
  vec2 a = (mid - 1.) / size, b = (mid + w2 / w) / size, c = (mid + 2.) / size;
  vec4 sum = texture(uPast, b) * w.x * w.y + texture(uPast, vec2(b.x, a.y)) * w.x * w0.y + texture(uPast, vec2(b.x, c.y)) * w.x * w3.y
    + texture(uPast, vec2(a.x, b.y)) * w0.x * w.y + texture(uPast, vec2(c.x, b.y)) * w3.x * w.y;
  return max(sum / (w.x * w.y + w.x * (w0.y + w3.y) + w.y * (w0.x + w3.x)), 0.);
}
void main() {
  ivec2 size = textureSize(uImage, 0);
  vec2 at = (vAt + uJitter) * vec2(size);
  ivec2 mid = ivec2(floor(at));
  vec4 sum = vec4(0.), low = vec4(9.), high = vec4(-9.), mean = vec4(0.), square = vec4(0.);
  float total = 0., near = 1.;
  for (int y = -1; y < 2; y++) for (int x = -1; x < 2; x++) {
    ivec2 t = clamp(mid + ivec2(x, y), ivec2(0), size - 1);
    vec4 c = texelFetch(uImage, t, 0);
    float d = texelFetch(uDepth, t, 0).r;
    // Deckung der Szene: 0 = feste Oberfläche, 1 = Licht, Himmel oder ein Punkt darüber. Nur Oberflächen dunkeln nach
    if (uCorner > 0.) c.rgb *= mix(1., texture(uCorners, (vec2(t) + .5) / vec2(size)).r, uCorner * (1. - clamp(c.a, 0., 1.)));
    float z = depthOf(d);
    c = vec4(tame(min(c.rgb, vec3(60.))), uShell > 0. ? c.a : .5 + .5 * clamp(uBlur * unsharp(z, uFocus) / z / uMost, -1., 1.) * (d > .999999 ? ${CALM} : 1.)); // das Weltall bleibt fast scharf, sonst wird aus Sternen und Nebel ein grauer Schleier
    vec2 way = (vec2(t) + .5 - at) * uFine;
    float w = exp(-2.29 * dot(way, way));
    sum += c * w; total += w; near = min(near, d);
    low = min(low, c); high = max(high, c); mean += c / 9.; square += c * c / 9.;
  }
  vec4 now = total > 1e-4 ? sum / total : mean;
  now = clamp(now, low, high);
  vec3 way = uRight * (vAt.x * 2. - 1. - uShift.x) * uTan.x + uUp * (vAt.y * 2. - 1. - uShift.y) * uTan.y - uBack;
  if (uShell > 0.) {                     // wo der Blick auf den Schild trifft, von innen auf seine Innenseite
    float a = dot(way, way), b = dot(uEye, way), q = b * b - a * (dot(uEye, uEye) - uShell * uShell);
    float hit = q < 0. ? -b / a : (dot(uEye, uEye) > uShell * uShell ? -b - sqrt(q) : -b + sqrt(q)) / a;
    if (hit > 0.) way *= hit;
    near = hit > 0. ? 0. : 1.;
  }
  vec4 place = near > .999999 ? vec4(way, 0.) : vec4(uEye + way * (uShell > 0. ? 1. : depthOf(near)), 1.), own = uBody * place;
  if (uShell <= 0. && place.w > .5 && all(lessThan(abs(own.xyz), vec3(1.))) && uBody[3][3] > .5) place = uBodyBefore * vec4(own.xyz, 1.);
  vec4 was = uBefore * place;
  vec2 from = was.xy / was.w * .5 + .5;
  if (uFresh > .99 || was.w <= 0. || any(greaterThan(abs(from - .5), vec2(.5)))) { color = vec4(wild(now.rgb), now.a); return; }
  vec4 old = past(from);
  old.rgb = tame(old.rgb);
  vec4 wide = sqrt(max(square - mean * mean, 0.)) * 1.5 + .002, a = max(low, mean - wide), b = min(high, mean + wide);
  vec3 middle = .5 * (a.rgb + b.rgb), half_ = .5 * (b.rgb - a.rgb) + 1e-4, off = old.rgb - middle, out_ = abs(off / half_);
  old.rgb = middle + off / max(1., max(out_.r, max(out_.g, out_.b)));
  old.a = clamp(old.a, low.a, high.a);
  vec4 c = mix(old, now, clamp(uFresh * min(1., total), .015, 1.));
  color = vec4(wild(c.rgb), c.a);
}`;

// Tiefenschärfe, erster Schritt: halbe Auflösung, dazu je Stelle die Weite ihres Zerstreuungskreises (vor der Schärfe unter 0)
const BLUR_HEAD = `
uniform float uMost;                     // größter Zerstreuungskreis (Bildpunkte der halben Auflösung)
float circle(float a) { return (a * 2. - 1.) * uMost; }`;
// Wie viel an dieser Stelle Weltall ist, 0 bis 1. Den Versatz des Bilds rechnet es heraus, sonst zitterten die Ränder.
const SPACE = `
uniform sampler2D uDepth;
uniform vec2 uJitter;
float space(vec2 at) {
  vec2 size = vec2(textureSize(uDepth, 0)), p = (at + uJitter) * size - .5, f = fract(p);
  ivec2 i = ivec2(floor(p)), most = ivec2(size) - 1;
  vec4 far = vec4(texelFetch(uDepth, clamp(i, ivec2(0), most), 0).r, texelFetch(uDepth, clamp(i + ivec2(1, 0), ivec2(0), most), 0).r,
    texelFetch(uDepth, clamp(i + ivec2(0, 1), ivec2(0), most), 0).r, texelFetch(uDepth, clamp(i + 1, ivec2(0), most), 0).r);
  far = step(.999999, far);
  return mix(mix(far.x, far.y, f.x), mix(far.z, far.w, f.x), f.y);
}`;
const HALF_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage;
${BLUR_HEAD}
void main() {
  vec2 px = 1. / vec2(textureSize(uImage, 0));
  vec3 sum = vec3(0.);
  float all = 0., size[4], most = 0.;
  vec4 near[4];
  for (int i = 0; i < 4; i++) {
    near[i] = texture(uImage, vAt + (vec2(i & 1, i >> 1) - .5) * px);
    size[i] = circle(near[i].a);
    if (abs(size[i]) > abs(most)) most = size[i];
  }
  for (int i = 0; i < 4; i++) {            // am Rand zählt nur, was unscharf ist: Scharfes nimmt das fertige Bild ohnehin aus der vollen Auflösung
    vec3 c = min(near[i].rgb, vec3(9.));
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
${SPACE}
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
  float sky = space(vAt), reach = size / ${CALM}, wide = .5;
  if (sky < .01 || size < .05) return;
  vec4 edge = vec4(0.);                  // das Weltall ist scharf, aber der weiche Rand von allem anderen liegt davor
  for (int i = 0; i < 32; i++) {
    float a = float(i) * 2.39996 + 1., at = reach * sqrt((float(i) + .5) / 32.);
    vec4 s = texture(uImage, vAt + vec2(cos(a), sin(a)) * px * at);
    float c = abs(s.a), m = smoothstep(at - .7, at + .7, c) * smoothstep(size * 1.2, size * 1.8, c);
    edge += vec4(s.rgb, 1.) * m; wide = max(wide, c * step(.01, m));
  }
  float rim = clamp(edge.a / 32. * 1.9 * reach * reach / (wide * wide), 0., 1.) * sky;
  // Schon fertig gemischt: Das fertige Bild nimmt hier alles aus der Unschärfe, auch wo der Rand fast ausgelaufen ist. Sonst franst er aus
  if (rim > color.a) color = vec4(mix(color.rgb, edge.rgb / edge.a, rim), smoothstep(0., .12, rim) * .45);
}`;

// Dritter Schritt: die Lücken zwischen den Messpunkten glätten
const FILL_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage;
void main() {
  vec2 a = .5 / vec2(textureSize(uImage, 0)), b = a * 3.; // neun weich gewichtete Punkte, darum ein dünner Kranz: ein heller Punkt wird rund statt eckig
  color = .16 * (texture(uImage, vAt + a) + texture(uImage, vAt - a) + texture(uImage, vAt + vec2(a.x, -a.y)) + texture(uImage, vAt + vec2(-a.x, a.y)))
    + .09 * (texture(uImage, vAt + vec2(b.x, a.y)) + texture(uImage, vAt + vec2(-a.x, b.y)) + texture(uImage, vAt - vec2(b.x, a.y)) + texture(uImage, vAt + vec2(a.x, -b.y)));
}`;

const PICTURE_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage, uSoft, uVeil; // uVeil: Licht eines Ereignisses, liegt über der Unschärfe
uniform float uFade, uBlur, uClear;     // uClear: tiefe Schatten und kräftige Farben für die Ereignisse, 0 bis 1
uniform vec3 uFadeColor;
${BLUR_HEAD}
${SPACE}
vec3 soften(vec3 c) {                    // sehr helle Stellen weich begrenzen, ohne den Farbton zu ändern
  float peak = max(c.r, max(c.g, c.b));
  if (peak < .62) return c;
  float top = 1. - .1444 / (peak - .24);
  return mix(c * top / peak, vec3(top), 1. - 1. / (.12 * (peak - top) + 1.));
}
void main() {
  vec4 own = texture(uImage, vAt);
  vec3 c = own.rgb;
  float hide = 0.;
  if (uBlur > .01) {
    vec4 soft = texture(uSoft, vAt);
    float size = abs(circle(own.a)) * 2.;
    c = mix(c, soft.rgb, max(smoothstep(.7, 2.2, size), smoothstep(.0, .42, soft.a)));
    hide = smoothstep(.5, .9, soft.a) * (1. - space(vAt));  // was unscharf davor steht, verdeckt es. Der weiche Rand vor dem Weltall bleibt unter .5
  }
  vec4 veil = texture(uVeil, vAt) * (1. - hide);
  c = c * (1. - clamp(veil.a, 0., 1.)) + veil.rgb;
  float bright = dot(c, vec3(.2126, .7152, .0722)), deep = bright * bright / (bright * bright + .0045 * bright + 1e-7) * mix(.62, 1., smoothstep(.05, .75, bright));
  c = max(mix(c, mix(vec3(bright), c, 1.14) * deep, uClear), 0.);
  c = mix(uFadeColor, clamp(soften(c), 0., 1.), uFade);
  c = mix(c * 12.92, 1.055 * pow(max(c, vec3(1e-5)), vec3(1. / 2.4)) - .055, step(vec3(.0031308), c));
  float noise = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))); // gegen Streifen im Verlauf
  color = vec4(c + (noise - .5) / 170., 1.);
}`;

const PROGRAMS = { corner: CORNER_FRAGMENT, smooth: SMOOTH_FRAGMENT, merge: MERGE_FRAGMENT, half: HALF_FRAGMENT, bokeh: BOKEH_FRAGMENT, fill: FILL_FRAGMENT, picture: PICTURE_FRAGMENT };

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
  let step = 0;

  let halves = null, width = 0, height = 0, coarse = [0, 0], turn = 0;
  let pasts = null, veils = null, fresh = 0, calm = 0, veiled = 0, before = null; // die letzten beiden fertigen Szenen, Zahl der Bilder seit dem letzten Schnitt, Blick im Bild davor
  function plane(kind, width, height) {
    const texture = gl.createTexture(), frame = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texStorage2D(gl.TEXTURE_2D, 1, kind, width, height);
    sampling(gl.LINEAR);
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
    return { texture, frame };
  }
  const drop = (planes) => { for (const { texture, frame } of Object.values(planes ?? {})) { gl.deleteTexture(texture); gl.deleteFramebuffer(frame); } };
  /** w, h: Größe der Szene, wide und high: Größe des fertigen Bilds. Ändert sich nur die Szene, bleibt die Vorgeschichte erhalten. */
  function resize(w, h, wide, high) {
    if (coarse[0] !== w || coarse[1] !== h) {
      drop(halves);
      const half = [Math.max(1, w >> 1), Math.max(1, h >> 1)];
      halves = { corners: plane(gl.RGBA8, ...half), still: plane(gl.RGBA8, ...half) };
      coarse = [w, h];
    }
    if (pasts && pasts.wide === wide && pasts.high === high) return;
    drop(pasts?.planes);
    drop(pasts?.soft);
    drop(veils);
    veils = null;
    width = Math.max(1, wide >> 1);
    height = Math.max(1, high >> 1);
    pasts = { wide, high, planes: [plane(format, wide, high), plane(format, wide, high)], soft: { half: plane(format, width, height), soft: plane(format, width, height) } };
    fresh = 0;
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
      if (typeof value === 'number') gl.uniform1f(at[uniform], value);
      else if (value.length === 16) gl.uniformMatrix4fv(at[uniform], false, value);
      else gl[`uniform${value.length}fv`](at[uniform], value);
    }
    gl.bindVertexArray(empty);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.activeTexture(gl.TEXTURE0);
  }

  return {
    resize,
    /** Dreht die Muster von Schatten und Winkeln in jedem Bild weiter, das Zusammenfließen macht daraus einen glatten Verlauf */
    get turn() { return turn; },
    /** Versatz des nächsten Bilds in Bildpunkten der Szene. Die Folge deckt den Bildpunkt gleichmäßig ab, bei grober Szene feiner. */
    jitter() {
      const spread = (i, base) => { let f = 1, r = 0; for (; i > 0; i = Math.floor(i / base)) { f /= base; r += f * (i % base); } return r; };
      const count = Math.min(48, Math.round(8 * Math.max(1, pasts ? pasts.wide / coarse[0] : 1) ** 2)), i = (step++ % count) + 1;
      turn = (step * 0.61803) % 1;
      return [spread(i, 2) - 0.5, spread(i, 3) - 0.5];
    },
    /** Schnitt: Das nächste Bild fängt ohne Vorgeschichte an */
    cut() { fresh = 0; },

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
      return { map, view, soft: [0.0016 / reach, 0.0009 * (4096 / across) * (reach / SHADOW.reach)] }; // dazu kommt je Bild turn
    },

    /** Die zweite Schattenkarte wieder freigeben */
    forget() {
      if (!extra) return;
      gl.deleteTexture(extra.map);
      gl.deleteFramebuffer(extra.frame);
      extra = null;
      drop(veils);
      veils = null;
    },

    /** Fertiges Bild. from: Textur der Szene und ihre Tiefe. sight: der Blick (raum.js) mit steady (ohne Versatz) und jitter. body: bewegter Körper mit into und out.
     *  focus: Entfernung, in der es scharf ist, blur: Blende, 0 = alles scharf, clear: siehe uClear */
    finish(from, sight, { body, focus, blur, corner, fade, fadeColor, clear: contrast = 0 }) {
      const tan = [sight.tan * sight.aspect, sight.tan], most = Math.max(2, height / 44), open = blur * height;
      if (corner > 0) {
        gl.viewport(0, 0, Math.max(1, coarse[0] >> 1), Math.max(1, coarse[1] >> 1));
        pass('corner', halves.corners.frame, { uDepth: from.depth }, { uTan: tan, uShift: sight.shift, uNear: sight.nearest, uReach: 0.045, uTurn: turn });
        pass('smooth', halves.still.frame, { uImage: halves.corners.texture }, {});
      }
      // Springt die Kamera, passt die Vorgeschichte nicht mehr
      if (before && (Math.hypot(...sight.eye.map((v, i) => v - before.eye[i])) > 0.12 * Math.max(1, before.far) || dot(sight.back, before.back) < 0.985)) fresh = 0;
      calm = before && before.view.every((v, i) => Math.abs(v - sight.steady[i]) < 1e-5) ? calm + 1 : 0; // steht die Kamera, zählt jedes Bild weniger, und es wird immer feiner
      fresh++;
      const [old, next] = pasts.planes, still = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], common = {
        uTan: tan, uNear: sight.nearest, uEye: sight.eye, uRight: sight.right, uUp: sight.up, uBack: sight.back, uShift: sight.steadyShift, uJitter: sight.jitter.map((v, i) => v / coarse[i]),
        uFine: [pasts.wide / coarse[0], pasts.high / coarse[1]], uBefore: before?.view ?? sight.steady, uBody: body && before?.body ? body.into : still, uBodyBefore: before?.body ?? still,
        uFocus: focus, uBlur: open, uMost: most };
      gl.viewport(0, 0, pasts.wide, pasts.high);
      pass('merge', next.frame, { uImage: from.image, uDepth: from.depth, uCorners: halves.still.texture, uPast: old.texture }, { ...common, uFresh: Math.max(1 / fresh, 1 / (10 + calm), 0.035), uCorner: corner, uShell: 0 });
      pasts.planes.reverse();
      if (from.veil) {
        veiled = veils && fresh > 1 ? veiled + 1 : 1;
        veils ??= [plane(format, pasts.wide, pasts.high), plane(format, pasts.wide, pasts.high)];
        pass('merge', veils[1].frame, { uImage: from.veil, uDepth: from.depth, uCorners: halves.still.texture, uPast: veils[0].texture }, { ...common, uFresh: Math.max(1 / veiled, 0.16), uCorner: 0, uShell: from.shell });
        veils.reverse();
      }
      before = { view: sight.steady, eye: sight.eye, back: sight.back, far: Math.hypot(...sight.eye), body: body?.out };
      const { half, soft } = pasts.soft;
      if (open > 0.01) {
        gl.viewport(0, 0, width, height);
        pass('half', half.frame, { uImage: next.texture }, { uMost: most });
        pass('bokeh', soft.frame, { uImage: half.texture, uDepth: from.depth }, { uMost: most, uJitter: common.uJitter, uStep: Math.max(0.8, most ** 2 / 240) });
        pass('fill', half.frame, { uImage: soft.texture }, {});
      }
      gl.viewport(0, 0, pasts.wide, pasts.high);
      pass('picture', null, { uImage: next.texture, uSoft: half.texture, uVeil: from.veil ? veils[0].texture : clear, uDepth: from.depth }, { uBlur: open, uMost: most, uJitter: common.uJitter, uFade: fade, uFadeColor: [...fadeColor], uClear: contrast });
    },
  };
}
