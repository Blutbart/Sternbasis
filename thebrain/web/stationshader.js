// Programme für die Ansicht „Sternenbasis“ (GLSL). Gerechnet wird mit linearem Licht wie in shader.js.
import { CORTEX_INPUT, HEAD, OCT } from './shader.js';

// Bilder tragen die Wurzel der Helligkeit (siehe werkzeuge/sternenbasis/planet.py)
const DECODE = `
vec3 decode(vec3 c) { return c * c * 1.6; }`;

// --- Außenhaut -------------------------------------------------------------------------------------------------------
// Die Platten liegen auf drei Ebenen (von der Seite, von oben, von vorn). Jede Stelle nimmt die Ebene, der sie sich
// zuwendet. Wo zwei Ebenen zusammenstoßen, läuft eine Rippe über die Hülle.
const PLATES = `
uniform sampler2D uForm, uStuff, uLamps;
uniform float uPixel;                    // Größe eines Bildpunkts im Abstand 1
struct Plate { vec3 normal, stuff, lamps; float shade, rib; };
Plate plates(vec3 p, vec3 n, float scale, float far) {
  vec3 w = abs(n);
  vec2 ux = vec2(p.z, -p.y) * scale + .37, uy = vec2(p.x, p.z) * scale + .11, uz = vec2(p.x, -p.y) * scale;
  vec2 gx = dFdx(ux), hx = dFdy(ux), gy = dFdx(uy), hy = dFdy(uy), gz = dFdx(uz), hz = dFdy(uz), uv, g, h;
  vec3 T, B;
  float best = max(w.x, max(w.y, w.z)), second = w.x + w.y + w.z - best - min(w.x, min(w.y, w.z)), gap = best - second;
  if (best == w.y) { uv = uy; g = gy; h = hy; T = vec3(1., 0., 0.); B = vec3(0., 0., -1.); }
  else if (best == w.x) { uv = ux; g = gx; h = hx; T = vec3(0., 0., 1.); B = vec3(0., 1., 0.); }
  else { uv = uz; g = gz; h = hz; T = vec3(1., 0., 0.); B = vec3(0., 1., 0.); }
  g *= .75; h *= .75;
  vec3 form = textureGrad(uForm, uv, g, h).xyz;
  Plate o;
  o.stuff = textureGrad(uStuff, uv, g, h).xyz;
  o.lamps = textureGrad(uLamps, uv, g, h).xyz;
  float wide = max(.0011 / (uPixel * far), .6), d = gap / max(fwidth(gap), 1e-5);
  o.rib = 1. - smoothstep(wide, wide + 1.2, d);
  vec2 s = (form.xy * 2. - 1.) * (1. - o.rib);
  s *= 1.25 * smoothstep(.5, .85, best); // schräge Stellen strecken das Muster, dort wird es flacher
  o.normal = normalize(n + (T - n * dot(T, n)) * s.x + (B - n * dot(B, n)) * s.y);
  o.shade = mix(form.z, .8, o.rib);
  o.lamps *= 1. - o.rib;
  return o;
}`;

// Licht auf lackiertem Metall: Hauptlicht von links oben, die Sonne am Horizont, der Widerschein des Planeten
const METAL = `
uniform vec3 uEye, uKey, uKeyColor, uSky, uGround, uSun, uSunColor, uPlanet;
uniform float uDay, uEdge;                // uEdge: Kosinus des Winkels zwischen Planetenmitte und Horizont
float spread(float nh, float a2) { float d = nh * nh * (a2 - 1.) + 1.; return a2 / (3.14159 * d * d); }
vec3 metal(vec3 base, float rough, vec3 N, vec3 V, float open, float lit, float dim) {
  float ndv = clamp(dot(N, V), .02, 1.), k = rough * rough * .5, a2 = max(pow(rough, 4.), .002);
  vec3 light = base * mix(uSky, uGround, smoothstep(-.35, .95, dot(N, uPlanet))) * open;
  vec3 f0 = mix(vec3(.05), base, .30);
  for (int i = 0; i < 2; i++) {
    vec3 L = i == 0 ? uKey : uSun, c = i == 0 ? uKeyColor * lit * dim : uSunColor * smoothstep(.15, .75, open);
    float nl = max(dot(N, L), 0.);
    vec3 H = normalize(L + V);
    vec3 f = f0 + (1. - f0) * pow(1. - max(dot(L, H), 0.), 5.);
    float g = .25 / ((nl * (1. - k) + k) * (ndv * (1. - k) + k));
    light += c * nl * (base * .82 + f * min(spread(max(dot(N, H), 0.), a2) * g * 3.14159, 4.5));
  }
  // Spiegelung der Umgebung: dunkler Himmel, heller Planet, dazwischen der leuchtende Saum
  vec3 R = reflect(-V, N);
  float q = dot(R, uPlanet), edge = uEdge, side = .5 + .5 * dot(normalize(R - uPlanet * q + 1e-4), normalize(uSun - uPlanet * dot(uSun, uPlanet)));
  vec3 around = mix(uSky * .8, uGround * 1.2, smoothstep(edge - .10 - rough * .3, edge + .06 + rough * .2, q))
    + uSunColor * .10 * pow(side, 6.) * exp(-abs(q - edge) * mix(26., 7., rough));
  light += around * (f0 + (1. - f0) * pow(1. - ndv, 5.) * (1. - rough * .6)) * open * open * 1.6;
  return light;
}`;

const HULL_VERTEX = `${HEAD}
${CORTEX_INPUT}
uniform float uLit[20];
uniform vec3 uKey;
out vec3 vNormal, vWorld;
out vec3 vSurface;
out vec4 vRegion;
out float vLit;
${OCT}
void main() {
  bool back = aRegion.x == 18u;
  vec3 p = aPosition * uScale, n = oct(aNormal), sky = oct(aSurface.zw * 2. - 1. + vec2(1e-4));
  float smooth_ = 1. - uFold;
  vec3 outward = normalize(p - (back ? vec3(.12, -.47, -.50) : vec3(.30, .08, -.02)));
  p += outward * (1. - aSurface.x) * (back ? .012 : .075) * smooth_;
  n = normalize(mix(n, outward, smooth_ * .9));
  p.x *= uSide; n.x *= uSide; sky.x *= uSide;
  vNormal = n;
  vWorld = p;
  float share = float(aRegion.z) / 255.;
  vRegion = mix(uRegions[aRegion.x], uRegions[aRegion.y], share);
  vLit = mix(uLit[aRegion.x], uLit[aRegion.y], share);
  float open = mix(1., aSurface.y, uFold * .98 + .02);
  float cone = acos(clamp(sqrt(1. - min(open, .999)), 0., 1.)), angle = acos(clamp(dot(sky, uKey), -1., 1.));
  vSurface = vec3(aSurface.x, open, 1. - smoothstep(cone - .34, cone + .30, angle));
  gl_Position = uView * vec4(p, 1.);
}`;

const HULL_FRAGMENT = `${HEAD}
in vec3 vNormal, vWorld;
in vec3 vSurface;
in vec4 vRegion;
in float vLit;
out vec4 color;
uniform vec3 uCrown, uDeep, uLine;
uniform float uGlass, uTime, uSleep, uFold, uTint;
uniform bool uBack, uStem;
${PLATES}
${METAL}
void main() {
  vec3 N = normalize(vNormal), V = uEye - vWorld;
  float far = length(V);
  V /= far;
  if (uBack) N = -N;
  vec3 surface = clamp(vSurface, 0., 1.);
  float height = mix(1., surface.x, uFold), open = mix(pow(surface.y, 1.15), 1., uGlass * .75);
  float strong = clamp(vRegion.a - 1., 0., 1.), weak = clamp(1. - vRegion.a, 0., 1.), groove = 1. - smoothstep(.25, .95, height);
  float solid = 1. - uGlass;
  vec3 region = uStem ? vec3(.55, .60, .66) : vRegion.rgb;
  float ndv = clamp(dot(N, V), 0., 1.);

  vec3 light = vec3(0.);
  if (solid > .004 && !uBack) {
    Plate o = plates(vWorld, N, 2., far);
    vec3 base = mix(uCrown, uDeep, groove * .8) * (.42 + 1.16 * o.stuff.r);
    float gray = dot(base, vec3(.3, .6, .1));
    base = mix(base, region * gray * 2.2, uTint * (1. - weak) * (uStem ? 0. : 1. + .8 * strong));
    base = mix(base, region * mix(.62, .85, strong), o.stuff.b * .8 * (1. - .7 * weak));
    base *= mix(1., .55, o.rib) * mix(1., .55, weak);
    float window = o.lamps.r, chance = o.lamps.g / max(max(window, .35), .5);
    float on = 1. - smoothstep(vLit - .03, vLit + .03, o.lamps.g);
    float rough = clamp(o.stuff.g + .05, .12, .9);
    light = metal(base, rough, o.normal, V, open * o.shade, surface.z, 1. - .55 * uSleep);
    // Fenster: Räume mit warmem oder kühlem Licht. Je mehr Wissen im Bereich, desto mehr sind besetzt.
    vec3 room = mix(vec3(1., .70, .38), vec3(.70, .86, 1.), step(.62, fract(o.lamps.g * 7.13))) * (.55 + 1.1 * fract(o.lamps.g * 13.7));
    light += room * window * on * mix(1.9, .10, uDay) * mix(1., .45, weak);
    // Leisten am Fuß der Platten und das Licht unten in den Schluchten tragen die Farbe des Bereichs
    light += region * o.lamps.b * (uStem ? .5 : 1.) * mix(1.7, .55, uDay) * (1. + 1.4 * strong) * (1. - .85 * weak);
    light += region * groove * groove * (1. - surface.y) * mix(.17, .03, uDay) * (1. + 1.5 * strong) * (1. - .8 * weak) * uFold;
  }

  // Schnittbild: Decks als feine Linien, dazu der Umriss
  if (uGlass > .004) {
    float rows = vWorld.y * 32., wide = fwidth(rows), line = 1. - smoothstep(.0, 1.3 * wide, abs(fract(rows) - .5) - .012);
    line *= 1. - smoothstep(.25, .6, wide);
    vec3 ink = mix(uLine, region, uStem ? .1 : .55) * (1. - .65 * weak) * (1. + .5 * strong);
    float rim = pow(1. - ndv, 2.4);
    float alpha = clamp(.05 + .62 * rim + .12 * groove * (1. - weak), 0., 1.);
    vec3 body = ink * (.10 + .55 * rim) * mix(1., .9, uDay) + ink * line * mix(.42, .25, uDay) * (.35 + .65 * rim);
    if (uBack) { alpha = .02 + .16 * pow(1. - ndv, 2.); body = ink * (.03 + .16 * rim + line * .05); }
    alpha = max(alpha, line * mix(.12, .30, uDay) * (uBack ? .4 : 1.));
    if (uStem) alpha *= smoothstep(-1.12, -.95, vWorld.y);
    if (uDay > .5) body = ink * alpha * .55;
    float whole = mix(1., alpha, uGlass);
    if (uBack) { whole = alpha * uGlass; body *= uGlass; }
    light = uBack ? body : mix(light, body, smoothstep(0., 1., uGlass));
    color = vec4(light, whole);
  } else color = vec4(light, 1.);

  // Claude arbeitet: Ein Sensorstrahl wandert von vorn nach hinten durch die Station
  float at = vWorld.z - (1.25 - 2.5 * fract(uTime * .11));
  float scan = exp(-abs(at) * 150.) + .16 * step(0., at) * exp(-at * 9.);
  color.rgb += uLine * scan * uSleep * mix(1.1, .5, uDay) * (uBack ? .3 : 1.);
}`;

// --- Dockring und Schiffe --------------------------------------------------------------------------------------------
const CRAFT_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPosition;
layout(location = 1) in vec2 aNormal;
layout(location = 2) in vec2 aStuff;     // Schatten aus der Umgebung, Stoff
uniform mat4 uView, uModel;
uniform float uSize;                     // Maß der Zahlen im Modell
out vec3 vNormal, vWorld, vOwn, vOwnNormal;
out float vOpen;
out float vStuff;
${OCT}
void main() {
  vec3 p = aPosition * uSize, n = oct(aNormal);
  vec4 world = uModel * vec4(p, 1.);
  vOwn = p;
  vOwnNormal = n;
  vWorld = world.xyz;
  vNormal = normalize(mat3(uModel) * n);
  vOpen = aStuff.x;
  vStuff = aStuff.y * 255.;
  gl_Position = uView * world;
}`;

const CRAFT_FRAGMENT = `${HEAD}
in vec3 vNormal, vWorld, vOwn, vOwnNormal;
in float vOpen;
in float vStuff;                          // je Dreieck überall gleich
out vec4 color;
uniform mat4 uModel;
uniform vec3 uCrown;
uniform float uScale, uTime, uBlink, uLit;     // uScale: Kacheln je Maß des Modells
${PLATES}
${METAL}
void main() {
  int stuff = int(vStuff + .5);
  vec3 V = uEye - vWorld;
  float far = length(V);
  V /= far;
  vec3 own = normalize(vOwnNormal);
  Plate o = plates(vOwn, own, uScale, far);
  o.normal = normalize(mix(normalize(vNormal), normalize(mat3(uModel) * o.normal), stuff == 0 ? 1. : .25));
  if (dot(o.normal, V) < 0.) o.normal = normalize(o.normal - 1.02 * V * dot(o.normal, V));
  float open = vOpen * mix(1., o.shade, .8), night = 1. - uDay;
  vec3 base = uCrown * (.55 + .95 * o.stuff.r), glow = vec3(0.);
  float rough = o.stuff.g;
  if (stuff == 4) { base = vec3(.075, .08, .09) * (.6 + .8 * o.stuff.r); rough = .5; }
  if (stuff == 1) { glow = vec3(.10, .42, 1.) * (1.5 + .9 * pow(1. - abs(dot(o.normal, V)), 2.)); base = vec3(.02, .05, .1); }
  if (stuff == 2) { float f = pow(max(dot(o.normal, V), 0.), 1.5); glow = mix(vec3(.55, .05, .015), vec3(1.6, .62, .26), f) * (.9 + .1 * sin(uTime * 3.)); base = vec3(.08, .01, .005); }
  if (stuff == 3) { float run = o.lamps.r; glow = vec3(1., .80, .54) * (.20 + 1.1 * step(.35, fract(vOwn.x * 41. + vOwn.z * 57.))) * .9; base = vec3(.15); }
  if (stuff == 5) { float f = pow(max(dot(o.normal, V), 0.), 2.); glow = mix(vec3(.05, .24, .75), vec3(.55, .85, 1.3), f) * 1.2; base = vec3(.02, .03, .05); }
  if (stuff == 6) { glow = vec3(1.5, .40, .13); base = vec3(.05); }
  if (stuff == 7) glow = vec3(1.7, 1.75, 1.9) * uBlink;
  vec3 light = metal(base, clamp(rough, .14, .9), o.normal, V, open, mix(.45, 1., smoothstep(.2, .8, vOpen)), 1.);
  if (stuff == 0) {
    vec3 room = mix(vec3(1., .72, .42), vec3(.72, .87, 1.), step(.6, fract(o.lamps.g * 7.13)));
    light += room * o.lamps.r * (1. - smoothstep(uLit - .03, uLit + .03, o.lamps.g)) * mix(.10, 1.7, night);
  }
  color = vec4(light + glow * mix(.75, 1., night), 1.);
}`;

// --- Himmel ------------------------------------------------------------------------------------------------------------
const SKY_VERTEX = `${HEAD}
out vec2 vAt;
void main() {
  vec2 p = vec2(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1.);
  vAt = p;
  gl_Position = vec4(p, 1., 1.);
}`;

const SKY_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uNebula, uSurface, uLimb;
uniform vec3 uRight, uUp, uBack, uPlanet, uPlanetX, uPlanetY, uSun, uShadeColor;
uniform vec2 uTan, uShift;
uniform float uHalf, uHigh, uNebulaGain, uPlanetGain, uDay;
uniform vec4 uShade;                     // Abdunklung hinter Text: links und rechts, oben, unten, Breite
${DECODE}
void main() {
  vec3 d = normalize(uRight * (vAt.x - uShift.x) * uTan.x + uUp * (vAt.y - uShift.y) * uTan.y - uBack);
  // ferner Nebel
  vec2 around = vec2(atan(d.z, d.x) / 6.28318, .5 - asin(clamp(d.y, -1., 1.)) / 3.14159);
  vec2 g = dFdx(around), h = dFdy(around);
  g.x -= floor(g.x + .5); h.x -= floor(h.x + .5); // kein Sprung an der Naht
  vec3 light = decode(textureGrad(uNebula, around, g, h).rgb) * uNebulaGain;
  // Sonne: kleine Scheibe, enger Schein
  float s = acos(clamp(dot(d, uSun), -1., 1.));
  light += vec3(1., .93, .82) * (6. * (1. - smoothstep(.0115, .0125, s)) + .16 * exp(-s * 34.) + .035 * exp(-s * 9.));
  // Planet
  vec3 q = vec3(dot(d, uPlanetX), dot(d, uPlanetY), dot(d, uPlanet));
  float angle = acos(clamp(q.z, -1., 1.)), side = max(length(q.xy), 1e-5), pixel = fwidth(angle);
  vec2 way = q.xy / side;
  if (angle < uHalf + uHigh) {
    vec2 at = .5 + .5 * vec2(way.x, -way.y) * min(angle / uHalf, .9994);
    vec3 ground = decode(texture(uSurface, at).rgb) * uPlanetGain;
    float turn = atan(way.y, way.x) / 6.28318, up = pow(clamp((angle - uHalf) / uHigh, 0., 1.), .625);
    vec2 k = vec2(turn, clamp(up, .008, .992));
    vec3 air = decode(textureLod(uLimb, k, 0.).rgb) * uPlanetGain;
    float on = smoothstep(-pixel, pixel, uHalf - angle);
    light = mix(light * (1. - max(.8 * exp(-up * 7.), uDay)) + air * max(1. - smoothstep(.85, 1., up), uDay), ground, on);
  }
  // hinter Text etwas ruhiger
  vec2 v = vAt * .5 + .5;
  float calm = uShade.x * (1. - smoothstep(0., uShade.w, min(v.x, 1. - v.x)));
  calm = max(calm, max(uShade.y * smoothstep(.86, 1., v.y), uShade.z * (1. - smoothstep(0., .20, v.y))));
  float grain = fract(52.9829 * fract(dot(gl_FragCoord.xy, vec2(.06711, .00584)))) - .5; // gegen Streifen im Verlauf
  color = vec4(mix(light, uShadeColor, calm) * (1. + .02 * grain), 1.);
}`;

// Sterne: jeder ein kleines Viereck. Beim Flug von Seite zu Seite ziehen sie sich zu Strichen (uWarp).
const STAR_VERTEX = `${HEAD}
layout(location = 0) in vec4 aStar;      // Richtung, Helligkeit
layout(location = 1) in vec2 aTone;      // Farbe, Zufallszahl
uniform mat4 uView;
uniform vec2 uPixels;
uniform vec3 uAhead;
uniform float uWarp, uSize, uTime;
out vec2 vAt;
out vec3 vColor;
out float vLong;
void main() {
  float end = float(gl_VertexID & 1) * 2. - 1., side = float(gl_VertexID >> 1) * 2. - 1.;
  vec4 a = uView * vec4(aStar.xyz, 0.), b = uView * vec4(normalize(aStar.xyz - uAhead * uWarp * (.10 + .16 * aTone.y)), 0.);
  if (a.w < .05 || b.w < .05) { gl_Position = vec4(2., 2., 2., 1.); return; }
  vec2 p = a.xy / a.w * uPixels, q = b.xy / b.w * uPixels, d = q - p;
  float l = length(d);
  d = l > .01 ? d / l : vec2(1., 0.);
  float r = uSize * (.62 + .75 * sqrt(aStar.w)), reach = r + 1.;
  vec2 at = (end < 0. ? p : q) + d * end * reach + vec2(-d.y, d.x) * side * reach;
  vAt = vec2(end < 0. ? -reach : l + reach, side * reach) / r;
  vLong = l / r;
  vec3 tone = mix(vec3(1., .72, .50), vec3(1.), smoothstep(0., .5, aTone.x));
  tone = mix(tone, vec3(.62, .77, 1.), smoothstep(.5, 1., aTone.x));
  vColor = tone * aStar.w * (1. + .12 * sin(uTime * (1. + 2. * aTone.y) + aTone.y * 40.)) / (1. + .28 * vLong);
  gl_Position = vec4(at / uPixels, 1., 1.);
}`;

const STAR_FRAGMENT = `${HEAD}
in vec2 vAt;
in vec3 vColor;
in float vLong;
out vec4 color;
void main() {
  vec2 p = vec2(vAt.x - clamp(vAt.x, 0., vLong), vAt.y);
  color = vec4(vColor * exp(-dot(p, p) * 1.9) * 1.5, 0.);
}`;

// Mond und Ringplanet: vorab gerechnete Bilder an festen Stellen des Himmels
const BODY_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uAt, uX, uY;
out vec2 vAt;
void main() {
  vAt = vec2(gl_VertexID & 1, gl_VertexID >> 1);
  gl_Position = uView * vec4(uAt + uX * (vAt.x * 2. - 1.) + uY * (1. - vAt.y * 2.), 0.);
  gl_Position.z = gl_Position.w; // hinter allem
}`;

const BODY_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform sampler2D uImage;
uniform bool uRound;                     // Mond: Umriss gerechnet, sonst liegt die Deckung rechts im Bild
uniform float uGain, uSolid;             // uSolid: am Taghimmel sind Mond und Ringplanet nur blass zu sehen
${DECODE}
void main() {
  if (uRound) {
    float r = length(vAt * 2. - 1.) * 1.02, p = fwidth(r);
    float a = 1. - smoothstep(1. - 1.5 * p, 1., r);
    color = vec4(decode(texture(uImage, vAt).rgb) * uGain * a, a * uSolid);
    return;
  }
  vec2 half_ = vec2(clamp(vAt.x, .002, .998) * .5, vAt.y);
  color = vec4(decode(texture(uImage, half_).rgb) * uGain, min(1., texture(uImage, half_ + vec2(.5, 0.)).r) * uSolid);
}`;

export const STATION_SHADERS = {
  hull: [HULL_VERTEX, HULL_FRAGMENT],
  craft: [CRAFT_VERTEX, CRAFT_FRAGMENT],
  sky: [SKY_VERTEX, SKY_FRAGMENT],
  star: [STAR_VERTEX, STAR_FRAGMENT],
  body: [BODY_VERTEX, BODY_FRAGMENT],
};
