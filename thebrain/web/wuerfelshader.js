// Programme für das Würfelschiff, seine Waffen und den Schild (GLSL). Licht und Schatten rechnen wie auf der Station.
import { HEAD, OCT } from './shader.js';
import { METAL } from './stationshader.js';

const NOISE = `
float hash(vec3 p) { p = fract(p * vec3(.1031, .1030, .0973)); p += dot(p, p.yzx + 33.33); return fract((p.x + p.y) * p.z); }
float noise(vec3 p) {
  vec3 i = floor(p), f = p - i; f = f * f * (3. - 2. * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1, 0, 0)), f.x), mix(hash(i + vec3(0, 1, 0)), hash(i + vec3(1, 1, 0)), f.x), f.y),
    mix(mix(hash(i + vec3(0, 0, 1)), hash(i + vec3(1, 0, 1)), f.x), mix(hash(i + vec3(0, 1, 1)), hash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}
float cloud(vec3 p) { return .5 * noise(p) + .27 * noise(p * 2.1 + 7.) + .15 * noise(p * 4.3 + 3.) + .08 * noise(p * 8.7); }`;

// --- Schiff ----------------------------------------------------------------------------------------------------------------
// Ort, Achsen und Maß jeder Kachel stehen in einer Textur, die Lage der Blöcke in uPlace (Ort, Drehung)
const TILE = `
layout(location = 0) in vec3 aPosition;
layout(location = 3) in uint aTile;
uniform sampler2D uTable;
uniform mat4 uView, uModel;
uniform vec4 uPlace[120], uHalf[60];
uniform float uSize;
vec3 turn(vec4 q, vec3 v) { return v + 2. * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
struct Tile { vec3 p, x, n, z; vec2 wide; int block; };
Tile tile() {
  int k = int(aTile) * 3;
  vec4 a = texelFetch(uTable, ivec2(k % 768, k / 768), 0), b = texelFetch(uTable, ivec2((k + 1) % 768, k / 768), 0), c = texelFetch(uTable, ivec2((k + 2) % 768, k / 768), 0);
  return Tile(a.xyz, b.xyz, c.xyz, cross(b.xyz, c.xyz), vec2(b.w, c.w), int(a.w + .5));
}
vec3 within(Tile t, vec3 v) { return t.p + t.x * v.x * t.wide.x + t.n * v.y + t.z * v.z * t.wide.y; }`;

const CUBE_VERTEX = `${HEAD}
${TILE}
layout(location = 1) in vec2 aNormal;
layout(location = 2) in vec2 aStuff;
out vec3 vWorld, vNormal, vOwn, vRest, vEdge, vX, vY;
out vec4 vInfo;                          // Schatten in der Kachel, Stoff, zwei Zufallszahlen
${OCT}
void main() {
  Tile t = tile();
  vec3 v = aPosition * uSize, n = oct(aNormal), q = within(t, v);
  vec4 place = uPlace[t.block * 2], way = uPlace[t.block * 2 + 1];
  mat3 m = mat3(uModel);
  float s = 1. / length(m[0]);
  vWorld = (uModel * vec4(place.xyz + turn(way, q), 1.)).xyz;
  vNormal = m * turn(way, t.x * n.x / t.wide.x + t.n * n.y + t.z * n.z / t.wide.y) * s;
  vX = m * turn(way, t.x) * s;
  vY = m * turn(way, t.n) * s;
  vOwn = v;
  vRest = q;
  vEdge = uHalf[t.block].xyz + .12 - abs(q);
  float chance = fract(float(aTile) * .61803);
  vInfo = vec4(aStuff.x, aStuff.y * 255., chance, fract(chance * 57.31));
  gl_Position = uView * vec4(vWorld, 1.);
}`;

const CUBE_FRAGMENT = `${HEAD}
in vec3 vWorld, vNormal, vOwn, vRest, vEdge, vX, vY;
in vec4 vInfo;
out vec4 color;
uniform vec3 uCrown;
uniform float uTime, uHeat, uOpen, uShow;
uniform mat4 uModel;
uniform sampler2D uForm, uStuff;
${METAL}
${NOISE}
const vec3 EMBER = vec3(1., .27, .045);
void main() {
  int stuff = int(vInfo.y + .5);
  vec3 V = normalize(uEye - vWorld), N = normalize(vNormal), Z = cross(vX, vY);
  // feine Gebrauchsspuren aus der Außenhaut, je nach Fläche von oben oder von der Seite
  vec3 own = vec3(dot(N, vX), dot(N, vY), dot(N, Z)), w = abs(own);
  vec2 uv = (w.y > max(w.x, w.z) ? vOwn.xz : w.x > w.z ? vOwn.zy : vOwn.xy) * .62 + vInfo.z * vec2(3.1, 5.7);
  vec3 worn = texture(uStuff, uv).rgb;
  vec2 dent = (texture(uForm, uv).xy * 2. - 1.) * .42;
  N = normalize(N + vX * dent.x * (1. - w.x) + (w.y > .7 ? Z : vY) * dent.y);
  if (dot(N, V) < .02) N = normalize(N + V * (.02 - dot(N, V)));
  float grime = cloud(vRest * 1.7 + vInfo.z * 3.), tone = (.55 + .85 * worn.r) * mix(.62, 1.15, grime);
  vec3 base = vec3(.118, .116, .122) * tone * mix(.8, 1.2, vInfo.w), glow = vec3(0.);
  float rough = clamp(worn.g + .10, .24, .85);
  if (stuff == 4) { base = vec3(.030, .031, .036) * tone; rough = .5; }
  else if (stuff == 10) { base = vec3(.27, .265, .265) * tone; rough = .30; }
  else if (stuff == 9) { base = vec3(.21, .125, .070) * tone; rough = .38; }

  // Glut: In den Fugen wird es nach innen heller, an den Rändern strahlt sie auf die Kacheln ab
  vec3 center = (inverse(uModel) * vec4(vWorld, 1.)).xyz;
  float deep = 4.05 - max(abs(center.x), max(abs(center.y), abs(center.z))), beat = .75 + .25 * sin(uTime * 1.3 + vInfo.z * 6.);
  float veins = cloud(center * 1.1 + vec3(0., uTime * .10, uTime * .05)), heat = uHeat * (.5 + 1.0 * veins);
  vec3 e = max(vEdge, 0.);
  float rim = min(max(e.x, e.y), min(max(e.y, e.z), max(e.x, e.z)));                       // Abstand zur nächsten Kante des Blocks
  float inside = smoothstep(.30, 1.7, deep), near = exp(-rim * 6.) * smoothstep(.75, .1, deep) * smoothstep(-.6, .1, deep);
  vec3 fire = EMBER * heat * (inside * 1.25 + near * .10);
  glow += fire * mix(.35, 1., vInfo.x) * (base * 4. + .10 * inside);
  if (stuff == 3) {
    float on = step(vInfo.w, .30 + .25 * uHeat);
    float grain = cloud(vOwn * 9. + vInfo.z * 40. + vec3(0., uTime * .12, 0.));
    glow += mix(EMBER * .04, mix(EMBER, vec3(1., .50, .15), smoothstep(.45, .75, grain)) * (.12 + 2.4 * grain * grain) * beat * uHeat * (.25 + .75 * vInfo.x * vInfo.x), on);
    base = vec3(.03);
  } else if (stuff == 7) { glow += vec3(1.9, .30, .08) * (.1 + 1.6 * step(.86, fract(uTime * .4 + vInfo.w * 7.))); base = vec3(.05); }
  float lit = shadowed(vWorld, normalize(vNormal)), open = vInfo.x * mix(1., .30, inside * (1. - uOpen));
  vec3 light = metal(base, rough, N, V, open, lit, 1.) + lamp(vWorld, N, base);
  color = vec4((light + glow) * uShow, clamp(max(glow.r, glow.g) * 1.4, 0., 1.));
}`;

const CAST_VERTEX = `${HEAD}
${TILE}
void main() {
  Tile t = tile();
  vec4 place = uPlace[t.block * 2], way = uPlace[t.block * 2 + 1];
  gl_Position = uView * uModel * vec4(place.xyz + turn(way, within(t, aPosition * uSize)) + 0. * uHalf[0].xyz, 1.);
}`;
const CAST_FRAGMENT = `${HEAD}
void main() {}`;

// Das Innere: eine Kugel aus Glut mit dunkler, reißender Kruste
const EMBER_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPosition;
uniform mat4 uView, uModel;
out vec3 vAt, vWorld;
void main() {
  vAt = aPosition;
  vec4 p = uModel * vec4(aPosition * 2.5, 1.);
  vWorld = p.xyz;
  gl_Position = uView * p;
}`;
const EMBER_FRAGMENT = `${HEAD}
in vec3 vAt, vWorld;
out vec4 color;
uniform vec3 uEye;
uniform float uTime, uHeat;
${NOISE}
void main() {
  vec3 p = normalize(vAt) * 2.6, flow = vec3(uTime * .05, uTime * .08, -uTime * .04);
  p += .5 * vec3(cloud(p * 1.3 + flow), cloud(p * 1.3 - flow + 9.), cloud(p * 1.3 + flow.zxy + 4.));
  float crust = cloud(p * 2.2 + flow), crack = 1. - smoothstep(.0, .11, abs(crust - .5)), hot = pow(crack, 2.) + .22 * smoothstep(.55, .75, crust);
  vec3 c = mix(vec3(.10, .012, .002), vec3(2.6, .70, .12), hot) + vec3(1.6, 1.2, .6) * pow(crack, 9.);
  color = vec4(c * uHeat, 1.);
}`;

// Die Kamera sieht unscharf, was nicht in ihrer Schärfe liegt. Licht vor der Szene rechnet das selbst: Breite des Zerstreuungskreises im Raum
const LENS = `
uniform vec3 uLens;                      // Entfernung der Schärfe, Blende in Bildpunkten, größter Kreis
uniform float uPixel;
float spread(float z) { return min(uLens.y * abs(z - uLens.x) / z, uLens.z) * uPixel * z; }`;

// --- Schild -----------------------------------------------------------------------------------------------------------------
const SHIELD_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPosition;
uniform mat4 uView;
uniform float uRadius;
out vec3 vAt, vWorld;
void main() {
  vAt = aPosition;
  vWorld = aPosition * uRadius;
  gl_Position = uView * vec4(vWorld, 1.);
}`;
const SHIELD_FRAGMENT = `${HEAD}
in vec3 vAt, vWorld;
out vec4 color;
uniform vec3 uEye, uCenters[12];
uniform vec4 uHits[4];                   // Richtung des Treffers, Sekunden seither
uniform float uPanes[12], uGlow[12], uTime, uRadius, uDay, uFront;
${LENS}
${NOISE}
// Linie der halben Breite w im Abstand d, auf r verwischt. Je breiter sie zerläuft, desto blasser wird sie
float line(float d, float w, float r) { return (1. - smoothstep(max(w - r, 0.), w + r, abs(d))) * min(1., 2. * w / (w + r)); }
vec2 cell(vec2 p) {                      // Abstand zum Rand der Wabe und eine Zufallszahl je Wabe
  const vec2 s = vec2(1., 1.7320508);
  vec4 c = floor(vec4(p, p - vec2(.5, 1.)) / s.xyxy) + .5, h = vec4(p - c.xy * s, p - (c.zw + .5) * s);
  vec4 r = dot(h.xy, h.xy) < dot(h.zw, h.zw) ? vec4(h.xy, c.xy) : vec4(h.zw, c.zw + 9.);
  r.xy = abs(r.xy);
  return vec2(.5 - max(r.x, dot(r.xy, s * .5)), hash(vec3(r.zw, 3.)));
}
void main() {
  vec3 d = normalize(vAt), V = normalize(uEye - vWorld);
  float first = -1., second = -1.;
  int pane = 0;
  for (int i = 0; i < 12; i++) {
    float m = dot(d, uCenters[i]);
    if (m > first) { second = first; first = m; pane = i; } else second = max(second, m);
  }
  vec3 c = uCenters[pane], x = normalize(cross(abs(c.y) > .9 ? vec3(0., 0., 1.) : vec3(0., 1., 0.), c)), y = cross(c, x);
  vec2 p = vec2(dot(d, x), dot(d, y)) / first;
  float there = uPanes[pane], edge = (first - second) / 1.0515, far = length(uEye - vWorld), pixel = far * uPixel / uRadius, ndv = abs(dot(d, V));
  vec2 comb = cell(p * 15.), fine = cell(p * 75. + 3.);
  float soft = (pixel * .7 + spread(far) / uRadius) / max(ndv, .16), wide = soft * 15.;
  // Das Feld baut sich von der Mitte her auf, Wabe für Wabe
  float grown = there * 1.35 - length(p) / .76 * 1.0 - comb.y * .30, on = smoothstep(0., .06, grown), fresh = on * exp(-max(grown, 0.) * 9.) * step(there, .999);
  if (on < .01) discard;
  float border = line(edge - .0085, .0021, soft), inner = line(edge - .021, .0006, soft), outside = smoothstep(.0065 - soft, .0065 + soft, edge);
  float net = line(comb.x, .012, wide), mesh = line(fine.x, .035, soft * 75.) * (1. - smoothstep(.12, .5, soft * 75.));
  float shimmer = cloud(d * 5. + vec3(0., uTime * .22, uTime * .1)), pulse = .5 + .5 * sin(uTime * .9 + comb.y * 6.283);
  float rim = pow(1. - ndv, 3.);
  // Treffer: Wellen laufen über die Kugel, die Waben am Einschlag glühen auf
  float wave = 0., burn = 0.;
  for (int i = 0; i < 4; i++) {
    if (uHits[i].w < 0. || uHits[i].w > 6.) continue;
    float a = acos(clamp(dot(d, uHits[i].xyz), -1., 1.)), t = uHits[i].w, fade = exp(-t * 1.1);
    for (int k = 0; k < 3; k++) {
      float r = (t - float(k) * .16) * .62;
      wave += step(0., r) * exp(-pow((a - r) / (.018 + .035 * r), 2.)) * fade * (1. - .28 * float(k)) * smoothstep(1.9, .7, a);
    }
    burn += exp(-a * a * 42.) * exp(-t * 1.6) * (1.4 + sin(t * 40.) * .25) + exp(-a * a * 9.) * fade * .45;
  }
  float glow = uGlow[pane];
  vec3 calm = mix(vec3(.10, .52, 1.), vec3(.02, .22, .58), uDay), bright = mix(vec3(.55, .88, 1.2), vec3(.05, .36, .78), uDay), hot = vec3(1.6, 1.05, .62);
  float lines = border * 1.05 + inner * .40 + outside * net * (.07 + .20 * pulse * shimmer + .40 * glow + 1.1 * wave + 1.4 * burn) + outside * mesh * (.03 + .10 * glow + .7 * burn + .30 * wave);
  float fill = .004 + .075 * rim + .016 * shimmer + .050 * glow * (.7 + .6 * comb.y) + .20 * wave * (.5 + comb.y) + .55 * burn;
  float power = (lines + fill * outside) * on + fresh * .75;
  power *= mix(.34, 1., uFront);
  vec3 light = mix(calm, bright, clamp(lines * 1.1 + fresh, 0., 1.)) * power;
  light = mix(light, hot * power, clamp(burn * .75, 0., .85));
  if (uDay > .5) { float a = clamp(power * 1.5, 0., .88); color = vec4(light / max(power, 1e-3) * a * (1. + burn), a); return; }
  color = vec4(light * 1.25, clamp(power * .45, 0., .8));
}`;

// --- Strahl, Funken, Lichtblitz ----------------------------------------------------------------------------------------------
const BEAM_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uEye, uFrom, uTo, uForce;   // uForce: Stärke, wie weit der Strahl schon ist, Breite
out vec3 vAt;
out float vWide;                         // so viel breiter macht ihn die Unschärfe
${LENS}
void main() {
  float along = float(gl_VertexID >> 1) * uForce.y, side = float(gl_VertexID & 1) * 2. - 1.;
  vec3 p = mix(uFrom, uTo, along), way = normalize(uTo - uFrom), aside = normalize(cross(way, uEye - p));
  vWide = sqrt(1. + pow(spread(max(length(uEye - p), .05)) / uForce.z * .6, 2.));
  vAt = vec3(side, along * length(uTo - uFrom), length(uTo - uFrom) * uForce.y);
  gl_Position = uView * vec4(p + aside * side * uForce.z * 5. * vWide, 1.);
}`;
const BEAM_FRAGMENT = `${HEAD}
in vec3 vAt;
in float vWide;
out vec4 color;
uniform vec3 uForce;
uniform float uTime, uDay;
${NOISE}
void main() {
  float run = vAt.y * 6. - uTime * 22., wild = cloud(vec3(run, vAt.x * 1.5, uTime * 3.)) - .5, x = vAt.x * 5. + wild * .9 * smoothstep(0., .3, vAt.y) ;
  float core = exp(-x * x * 5.), body = exp(-x * x * .9) * (.55 + .8 * cloud(vec3(run * .6, 3., 1.))), halo = exp(-abs(vAt.x) * 5.) * (1. - abs(vAt.x)) * .22;
  float twist = exp(-pow(vAt.x * 5. - 1.3 * sin(vAt.y * 16. - uTime * 30.), 2.) * 9.) + exp(-pow(vAt.x * 5. + 1.3 * sin(vAt.y * 16. - uTime * 30. + .6), 2.) * 9.);
  float head = 1. + 2.5 * exp(-(vAt.z - vAt.y) * 9.), end = smoothstep(0., .05, vAt.y);
  vec3 c = vec3(1., .30, .05) * (body * 1.5 + halo + twist * .55) + vec3(1.4, 1.1, .75) * core * 2.;
  float power = uForce.x * end * head / pow(vWide, .8);
  power *= smoothstep(1., .82, abs(vAt.x));
  color = vec4(c * power, clamp((core + body * .8 + twist * .3 + halo * uDay) * power, 0., 1.));
}`;

const SPARK_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uEye, uAt, uNormal;
uniform vec2 uAge;                       // Sekunden seit dem Einschlag, Stärke
${LENS}
out vec2 vAt;
out vec3 vColor;
float h(float n) { return fract(sin(n * 12.9898 + 4.1) * 43758.5453); }
void main() {
  float id = float(gl_InstanceID), life = .5 + 1.9 * h(id * 1.3) * h(id * 1.3), t = uAge.x / life, side = float(gl_VertexID & 1) * 2. - 1., end = float(gl_VertexID >> 1);
  if (t >= 1.) { gl_Position = vec4(2., 2., 2., 1.); return; }
  float a = h(id) * 6.2832, up = .12 + .75 * h(id + 7.) * h(id + 3.), speed = .25 + 1.3 * h(id + 11.) * h(id + 13.);
  vec3 x = normalize(cross(uNormal, vec3(.13, .9, .41))), y = cross(uNormal, x), way = normalize((x * cos(a) + y * sin(a)) * (1. - up * up) + uNormal * up);
  float gone = speed * (1. - exp(-uAge.x * 2.2)) / 2.2, tail = speed * exp(-uAge.x * 2.2) * .055 + .004;
  vec3 p = uAt + way * (gone - tail * end) , aside = normalize(cross(way, uEye - p));
  vAt = vec2(side, end);
  float heat = (1. - t) * (1. - t);
  vColor = mix(vec3(1., .25, .04), mix(vec3(1.6, 1., .5), vec3(.6, 1., 1.6), step(.72, h(id + 5.))), heat) * heat * uAge.y * 2.2;
  float thin = .0016 + .0022 * h(id + 2.), blur = spread(max(length(uEye - p), .05)); // unscharf wird aus dem Strich ein breiter, blasser Fleck
  vColor *= thin * 2.2 / (thin * 2.2 + blur);
  p += normalize(way) * (1. - 2. * end) * blur * 1.6;
  gl_Position = uView * vec4(p + aside * side * (thin + blur), 1.);
}`;
const SPARK_FRAGMENT = `${HEAD}
in vec2 vAt;
in vec3 vColor;
out vec4 color;
void main() {
  float a = exp(-vAt.x * vAt.x * 3.) * smoothstep(1., .6, abs(vAt.x)) * smoothstep(0., .22, vAt.y) * smoothstep(1., .3, vAt.y);
  color = vec4(vColor * a, a * clamp(vColor.r, 0., 1.));
}`;

const FLARE_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uAt, uRight, uUp, uForce;   // uForce: Größe, Stärke, Streifen quer durchs Bild
out vec2 vAt;
void main() {
  vAt = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2. - 1.;
  gl_Position = uView * vec4(uAt + (uRight * vAt.x * (1. + 4. * uForce.z) + uUp * vAt.y) * uForce.x, 1.);
}`;
const FLARE_FRAGMENT = `${HEAD}
in vec2 vAt;
out vec4 color;
uniform vec3 uColor, uForce;
void main() {
  vec2 p = vAt * vec2(1. + 4. * uForce.z, 1.);
  float r = length(p), glow = (exp(-r * r * 60.) * 3. + exp(-r * 7.) * .55) * smoothstep(1., .6, r);
  float line = uForce.z * exp(-abs(p.y) * 70.) * exp(-abs(p.x) * 1.1) * smoothstep(1., .5, abs(vAt.x));
  vec3 c = (uColor * (glow + line * .9) + vec3(1.) * exp(-r * r * 160.) * 2.5) * uForce.y;
  color = vec4(c, clamp((glow + line) * uForce.y * .7, 0., 1.));
}`;

export const CUBE_SHADERS = {
  cube: [CUBE_VERTEX, CUBE_FRAGMENT],
  castCube: [CAST_VERTEX, CAST_FRAGMENT],
  ember: [EMBER_VERTEX, EMBER_FRAGMENT],
  shield: [SHIELD_VERTEX, SHIELD_FRAGMENT],
  beam: [BEAM_VERTEX, BEAM_FRAGMENT],
  spark: [SPARK_VERTEX, SPARK_FRAGMENT],
  flare: [FLARE_VERTEX, FLARE_FRAGMENT],
};
