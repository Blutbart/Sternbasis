// Programme für alles, was in den Ereignissen leuchtet: Strahlen, Funken, Lichtblitze, Leuchtspuren, Wurmloch, Kanal (GLSL).
import { DEPTH_OF_FIELD } from './optik.js';
import { HEAD } from './shader.js';

export const NOISE = `
float hash(vec3 p) { p = fract(p * vec3(.1031, .1030, .0973)); p += dot(p, p.yzx + 33.33); return fract((p.x + p.y) * p.z); }
float noise(vec3 p) {
  vec3 i = floor(p), f = p - i; f = f * f * (3. - 2. * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1, 0, 0)), f.x), mix(hash(i + vec3(0, 1, 0)), hash(i + vec3(1, 1, 0)), f.x), f.y),
    mix(mix(hash(i + vec3(0, 0, 1)), hash(i + vec3(1, 0, 1)), f.x), mix(hash(i + vec3(0, 1, 1)), hash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}
float cloud(vec3 p) { return .5 * noise(p) + .27 * noise(p * 2.1 + 7.) + .15 * noise(p * 4.3 + 3.) + .08 * noise(p * 8.7); }`;

// Die Kamera sieht unscharf, was nicht in ihrer Schärfe liegt. Licht vor der Szene rechnet das selbst: Breite des Zerstreuungskreises im Raum
export const LENS = `${DEPTH_OF_FIELD}
uniform vec3 uLens;                      // Entfernung der Schärfe, Blende in Bildpunkten, größter Kreis
uniform float uPixel;
float spread(float z) { return min(uLens.y * abs(unsharp(z, uLens.x)) / z, uLens.z) * uPixel * z; }`;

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
uniform vec3 uForce, uColor;
uniform float uTime, uDay;
${NOISE}
void main() {
  float run = vAt.y * 6. - uTime * 22., wild = cloud(vec3(run, vAt.x * 1.5, uTime * 3.)) - .5, x = vAt.x * 5. + wild * .9 * smoothstep(0., .3, vAt.y) ;
  float core = exp(-x * x * 5.), body = exp(-x * x * .9) * (.55 + .8 * cloud(vec3(run * .6, 3., 1.))), halo = exp(-abs(vAt.x) * 5.) * (1. - abs(vAt.x)) * .22;
  float twist = exp(-pow(vAt.x * 5. - 1.3 * sin(vAt.y * 16. - uTime * 30.), 2.) * 9.) + exp(-pow(vAt.x * 5. + 1.3 * sin(vAt.y * 16. - uTime * 30. + .6), 2.) * 9.);
  float head = 1. + 2.5 * exp(-(vAt.z - vAt.y) * 9.), end = smoothstep(0., .05, vAt.y);
  vec3 c = uColor * (body * 1.5 + halo + twist * .55) + mix(vec3(1.4), uColor * 1.4, .4) * core * 2.;
  float power = uForce.x * end * head / pow(vWide, .8);
  power *= smoothstep(1., .82, abs(vAt.x));
  color = vec4(c * power, clamp((core + body * .8 + twist * .3 + halo * uDay) * power, 0., 1.));
}`;

const SPARK_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uEye, uAt, uNormal;
uniform vec3 uAge;                       // Sekunden seit dem Einschlag, Stärke, Größe (1: so groß wie am Schild)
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
  gone *= uAge.z; tail *= uAge.z;
  vec3 p = uAt + way * (gone - tail * end), aside = normalize(cross(way, uEye - p));
  vAt = vec2(side, end);
  float heat = (1. - t) * (1. - t);
  vColor = mix(vec3(1., .25, .04), mix(vec3(1.6, 1., .5), vec3(.6, 1., 1.6), step(.72, h(id + 5.))), heat) * heat * uAge.y * 2.2;
  float thin = (.0016 + .0022 * h(id + 2.)) * uAge.z, blur = spread(max(length(uEye - p), .05)); // unscharf wird aus dem Strich ein breiter, blasser Fleck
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

// --- Prüfstrahl: ein Fächer aus Licht von einem Punkt auf eine Linie ---------------------------------------------------------------------
const FAN_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uAt, uFrom, uTo;            // Ursprung und die beiden Enden der Linie
out vec3 vAt;                            // Weg vom Ursprung zur Linie, Ort auf ihr mal Breite, Breite: so bleiben die Strahlen gerade
void main() {
  float side = float(gl_VertexID & 1), along = max(float(gl_VertexID >> 1) / 12., .002);
  vAt = vec3(along, side * along, along);
  gl_Position = uView * vec4(mix(uAt, mix(uFrom, uTo, side), along), 1.);
}`;
const FAN_FRAGMENT = `${HEAD}
in vec3 vAt;
out vec4 color;
uniform vec3 uColor;
uniform float uTime, uDay, uForce;
void main() {
  float side = vAt.y / vAt.z, x = abs(side * 2. - 1.), rays = .5 + .25 * sin(side * 47. + uTime * .9) + .25 * sin(side * 83. - uTime * 1.3);
  float body = smoothstep(1., .80, x) * (.05 + .17 * rays) * mix(1.5, .45, vAt.x), edge = exp(-pow((1. - x) / .05, 2.)) * smoothstep(1., .985, x) * .22;
  float line = (exp(-pow((1. - vAt.x) / .012, 2.)) + .25 * exp(-pow((1. - vAt.x) / .05, 2.))) * smoothstep(1., .86, x);
  float power = (body + edge + line * 1.6) * uForce;
  color = vec4(mix(uColor, vec3(1.3), clamp(line, 0., 1.) * .45) * power, clamp(power * mix(.2, .9, uDay), 0., 1.));
}`;

// --- Tafel: eine Anleitung aus Licht. Geschlossen zeigt sie nur ihren Titel, offen wächst sie nach oben, und die Zeilen schreiben sich ---
const SHEET_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uEye, uAt, uWide, uTall, uOpen; // Mitte der Unterkante, halbe Breite, volle Höhe; wie weit offen, wie viel geschrieben, Zahl für ihr Muster
${LENS}
out vec3 vAt;                            // 0 bis 1 nach rechts, Abstand von oben (1: ganze Tafel), Unschärfe
void main() {
  float x = float(gl_VertexID & 1), y = float(gl_VertexID >> 1), tall = mix(.17, 1., uOpen.x);
  vec3 p = uAt + uWide * (x * 2. - 1.) + uTall * tall * y;
  vAt = vec3(x, tall * (1. - y), spread(max(length(uEye - p), .02)) / length(uTall));
  gl_Position = uView * vec4(p, 1.);
}`;
const SHEET_FRAGMENT = `${HEAD}
in vec3 vAt;
out vec4 color;
uniform vec3 uColor, uOpen;
uniform float uTime, uDay, uForce;
float h(float n) { return fract(sin(n * 127.1 + uOpen.z * 31.7) * 43758.5453); }
float bar(float v, float from, float to, float soft) { return smoothstep(from - soft, from + soft, v) * smoothstep(to + soft, to - soft, v); }
void main() {
  float tall = mix(.17, 1., uOpen.x), x = vAt.x, d = vAt.y, sx = fwidth(x) + vAt.z * 1.4, sy = fwidth(d) + vAt.z, ink = 0.;
  ink += bar(length(vec2((x - .115) * .72, d - .085)), .024, .034, sy * .7) * 1.2 + bar(length(vec2((x - .115) * .72, d - .085)), -1., .012, sy * .7); // Zeichen und Titel
  ink += bar(x, .21, .21 + .30 + .40 * h(1.), sx) * bar(d, .068, .102, sy) * 1.25;
  float line = floor((d - .175) / .058), row = fract((d - .175) / .058) * .058, last = floor((tall - .23) / .058);
  if (d > .175 && line <= last) {
    float gap = step(.86, h(line + 40.)), end = .92 - .45 * h(line + 9.) * step(.55, h(line + 20.)), start = .08 + .06 * step(.62, h(line + 60.)), words = 0., at = start;
    for (int i = 0; i < 9; i++) {        // Wörter als Balken
      float size = .05 + .13 * h(line * 13. + float(i));
      if (at + size > end) break;
      words += bar(x, at, at + size, sx);
      at += size + .026;
    }
    float typed = uOpen.y * 13.5 - line;
    ink += words * bar(row, .016, .036, sy) * (1. - gap) * smoothstep(x - .02, x + .02, typed) * .85;
    ink += bar(x, typed, typed + .03, sx) * bar(row, .008, .044, sy) * step(0., typed) * step(typed, .95) * 1.6; // die Stelle, an der gerade geschrieben wird
  }
  float edge = max(max(bar(x, -1., .008, sx), bar(x, .992, 2., sx)), max(bar(d, -1., .006, sy), bar(d, tall - .006, 2., sy)));
  float corner = step(min(x, 1. - x), .12) * step(min(d, tall - d), .075), veil = .10 + .03 * sin(d * 260. - uTime * 3.);
  float power = (ink + edge * (.28 + .9 * corner) + veil) * uForce;
  float glass = uDay * min(1., uForce * 1.2) * .74; // bei Tag dunkles Glas, sonst wäre die Schrift nicht zu lesen
  color = vec4(mix(uColor, vec3(1.35), clamp(ink, 0., 1.) * .55) * power + uColor * vec3(.10, .12, .15) * glass, clamp(power * mix(.35, .6, uDay) + veil * uForce * 1.6 + glass, 0., .97));
}`;

// --- Leuchtspur: ein Licht, das an einer Leitung entlangläuft und einen Schweif hinter sich herzieht -------------------------------------
export const TRAIL_POINTS = 45; // so viele Stützpunkte hat jede Leitung (raum.js)
const TRAIL_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uEye, uPath[${TRAIL_POINTS}];
uniform vec4 uRun;                       // Kopf und Länge des Schweifs (0 bis 1 auf dem Weg), Breite, Stärke
${LENS}
out vec2 vAt;
out float vThin;
vec3 on(float u) {                       // Punkt der Leitung
  float k = clamp(u, 0., 1.) * ${TRAIL_POINTS - 1}.;
  int i = min(int(k), ${TRAIL_POINTS - 2});
  return mix(uPath[i], uPath[i + 1], k - float(i));
}
void main() {
  float s = float(gl_VertexID >> 1) / 40., side = float(gl_VertexID & 1) * 2. - 1.;  // s: 0 hinten, 1 am Kopf
  float u = uRun.x - uRun.y * (1. - s);
  vec3 p = on(u), way = on(u + .012) - on(u - .012), aside = cross(way, uEye - p);
  aside /= max(length(aside), 1e-6);
  float far = max(length(uEye - p), .02), least = max(uRun.z, uPixel * far * 1.1), wide = least + spread(far);
  vThin = uRun.z / wide;
  vAt = vec2(side, s);
  gl_Position = uView * vec4(p + aside * side * wide * 3., 1.);
}`;
const TRAIL_FRAGMENT = `${HEAD}
in vec2 vAt;
in float vThin;
out vec4 color;
uniform vec4 uRun;
uniform vec3 uColor;
uniform float uTime, uDay;
void main() {
  float x = vAt.x * 3., s = vAt.y, tail = s * s * s, core = exp(-x * x * 2.2), halo = exp(-abs(x) * 1.7) * (1. - abs(vAt.x)) * .30;
  float pearls = .75 + .25 * sin(s * 90. - uTime * 9.);
  float power = (core * pearls + halo) * tail * uRun.w * vThin * smoothstep(1., .985, s);
  color = vec4(mix(uColor, vec3(1.5), core * tail * .6) * power * 2.2, clamp(power * mix(.5, .9, uDay), 0., 1.));
}`;

// --- Wurmloch -------------------------------------------------------------------------------------------------------------------------------
// Kein Loch in einer Wand, sondern eine Kugel: Von jeder Seite sieht man hinein, und dahinter liegt ein anderer Himmel, zum Rand hin
// immer stärker verzerrt. Darum kreist ein Strudel aus Gas.
const GATE_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPosition;
uniform mat4 uView;
uniform vec3 uAt;
uniform float uSize;
out vec3 vWorld;
void main() {
  vWorld = uAt + aPosition * uSize;
  gl_Position = uView * vec4(vWorld, 1.);
}`;
const GATE_FRAGMENT = `${HEAD}
in vec3 vWorld;
out vec4 color;
uniform vec3 uEye, uAt, uAxis;           // uAxis: dorthin kommen die Schiffe heraus
uniform vec4 uCross;                     // wo gerade ein Schiff durch die Haut tritt, Stärke der Wellen
uniform float uSize, uOpen, uTime, uDay;
${NOISE}
vec3 beyond(vec3 d, float fine) {        // der andere Himmel: eine Galaxie von der Kante, Staubbänder, viele Sterne
  vec3 k = normalize(-uAxis + vec3(.10, .16, -.05)), g = normalize(cross(k, vec3(.42, .86, .28)));
  float turn = acos(clamp(dot(d, k), -1., 1.)), high = dot(d, g), wide = .10 + .16 * exp(-turn * 2.4);
  vec3 q = d * 3.2 + vec3(uTime * .006, 0., 0.);
  float mist = cloud(q + 1.6 * cloud(q * .7 + 5.)), dust = cloud(d * 9. + 11.), band = exp(-high * high / (wide * wide));
  // Fasern und Staubfäden bis hinab zum Bildpunkt; was kleiner wäre, bleibt weg, sonst flimmert es
  float grain = smoothstep(.022, .006, fine), hair = noise(d * 46. + 3. * mist), silk = noise(d * 19. + 2.5 * dust + 40.);
  mist = clamp(mist + ((silk - .5) * .16 + (hair - .5) * .12 * grain), 0., 1.);
  dust += (silk - .5) * .12 + (hair - .5) * .16 * grain;
  float vein = pow(1. - abs(2. * noise(d * 11. + 2.2 * mist + 60.) - 1.), 9.) * (.35 + .65 * hair);
  float lane = smoothstep(.43, .60, dust + .35 * exp(-high * high / (.0016 + .02 * turn * turn)) - .05);
  vec3 light = vec3(.004, .010, .022) + vec3(.02, .16, .22) * pow(mist, 3.) * 1.5;
  light += mix(vec3(.10, .34, .46), vec3(1., .66, .36), exp(-turn * 2.2)) * band * (.25 + .9 * mist) * (1. - .82 * lane) * 1.25;
  light += (vec3(1.5, 1.1, .70) * exp(-turn * turn * 70.) + vec3(.62, .33, .15) * exp(-turn * 5.) * (.5 + .9 * mist)) * (1. - .80 * lane * band);
  light += vec3(.75, .12, .22) * pow(cloud(d * 5. + 31.), 5.) * band * (3.6 + 2.8 * hair);
  light += vec3(.10, .42, .52) * vein * mist * (.30 + .5 * band);
  for (int i = 0; i < 3; i++) {          // Sterne, zum Rand hin gehen sie ineinander über
    float size = i == 0 ? 34. : i == 1 ? 78. : 150.;
    vec3 p = d * size, c = floor(p);
    float h = hash(c + float(i) * 17.), there = step(.90 - .10 * band, h), r = length(fract(p) - .5 - .3 * (vec3(hash(c + 1.), hash(c + 2.), hash(c + 3.)) - .5));
    float soft = max(.030, fine * size * .55);
    light += mix(vec3(.6, .8, 1.3), vec3(1.4, 1., .7), hash(c + 5.)) * there * exp(-r * r / (soft * soft)) * min(1., .0060 / (soft * soft)) * (.5 + 5. * pow(hash(c + 9.), 5.));
  }
  return light;
}
void main() {
  vec3 D = normalize(vWorld - uEye), N = normalize(vWorld - uAt);
  float c = clamp(-dot(N, D), 0., 1.), b = sqrt(max(1. - c * c, 0.));  // b: 0 in der Mitte, 1 am Rand
  vec3 aside = normalize(N + D * c + 1e-5);
  float hit = uCross.w > 0. ? length(vWorld - uCross.xyz) / uSize : 9., ripple = 0.;
  for (int i = 0; i < 4; i++) { float r = fract(uTime * .42 + float(i) * .25); ripple += sin(1.) * exp(-pow((hit - .10 - r * .95) / (.02 + .05 * r), 2.)) * (1. - r) * (1. - r); }
  ripple *= uCross.w;
  float bend = 1.15 * b + .50 * b * b * b / (1.035 - b) + ripple * .22;
  vec3 d = D * cos(bend) - aside * sin(bend);
  vec3 light = beyond(d, .7 * fwidth(bend) + .7 * length(fwidth(D))) * mix(1., .72, b * b);
  // Haut: Strudel am Rand, dünne helle Kante, Wellen, wo ein Schiff durchtritt
  vec3 x = normalize(cross(uAxis, vec3(.1, 1., .2))), y = cross(uAxis, x);
  float a = atan(dot(aside, y), dot(aside, x)), run = 2.6 * b * b - uTime * .22;
  float flame = cloud(vec3(cos(a + run) * 2.6, sin(a + run) * 2.6, b * 5. - uTime * .35)), strand = pow(clamp(1. - abs(flame - .5) * 7., 0., 1.), 2.);
  float rim = smoothstep(.72, 1., b), edge = exp(-pow((b - .990) / .012, 2.));
  float thread = pow(clamp(1. - abs(cloud(vec3(cos(a + run * 1.4) * 7., sin(a + run * 1.4) * 7., b * 9. - uTime * .5)) - .5) * 9., 0., 1.), 2.);
  light *= 1. - .55 * rim;
  light += (vec3(.03, .24, .38) * smoothstep(.30, .75, flame) + vec3(.40, .80, 1.) * strand * .55 + vec3(.55, .85, 1.) * thread * .35) * rim * rim;
  light += vec3(.60, .95, 1.10) * edge * smoothstep(.25, .75, flame) * .8;
  light += mix(vec3(.10, .55, .75), vec3(1.1, 1.25, 1.35), clamp(ripple, 0., 1.)) * ripple * .62 + vec3(.9, 1.1, 1.25) * uCross.w * exp(-hit * hit * 60.) * .8;
  light = mix((vec3(.16, .52, .66) * (.35 + 1.3 * flame) + vec3(.9, 1.2, 1.3) * (strand * (.3 + .7 * b) + .8 * exp(-b * b * 9.))) * (1. - .45 * rim) + light * .3, light, smoothstep(.10, .85, uOpen));
  color = vec4(light * mix(1., 1.25, uDay), 1.);
}`;

// Gas um das Wurmloch: ein Strudel, durch den der Sehstrahl in Schritten läuft. Erst die Hälfte hinter der Kugel, dann die davor.
const MIST_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uEye, uAt, uRight, uUp;
uniform float uSize, uFront;
out vec3 vWorld;
void main() {
  vec2 q = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2. - 1.;
  vec3 to = uAt - uEye;
  float far = length(to), here = uFront > .5 ? max(far - 1.5 * uSize, far * .3) : far;
  vWorld = uEye + to / far * here + (uRight * q.x + uUp * q.y) * uSize * 3.1 * (uFront > .5 ? 1. : 1.12);
  gl_Position = uView * vec4(vWorld, 1.);
}`;
const MIST_FRAGMENT = `${HEAD}
in vec3 vWorld;
out vec4 color;
uniform vec3 uEye, uAt, uAxis;
uniform float uSize, uFront, uOpen, uTime, uDay, uTurn;
${NOISE}
void main() {
  vec3 o = (uEye - uAt) / uSize, d = normalize(vWorld - uEye);
  float mid = -dot(o, d), b2 = dot(o, o) - mid * mid, reach = sqrt(max(7.3 - b2, 0.));
  if (reach <= 0.) discard;
  float from = mid, to = mid + reach;
  if (uFront > .5) { from = max(mid - reach, .05); to = b2 < 1. ? mid - sqrt(1. - b2) : mid; }
  else if (b2 < 1.) discard;
  if (to <= from) discard;
  vec3 axis = normalize(uAxis + vec3(.22, .42, -.16)), x = normalize(cross(axis, vec3(.3, 1., .1))), y = cross(axis, x);
  // Das Gas liegt in einer flachen Scheibe. Nur in ihr werden Stellen genommen, so stehen sie dicht, und die Schlieren bleiben scharf
  float slope = dot(d, axis), above = dot(o, axis), steep = max(abs(slope), 1e-4), middle = -above * sign(slope) / steep;
  from = max(from, middle - .48 / steep); to = min(to, middle + .48 / steep);
  if (to <= from) discard;
  const int STEPS = 15;
  float pace = (to - from) / float(STEPS), start = fract(uTurn + 52.9829189 * fract(dot(floor(gl_FragCoord.xy), vec2(.06711056, .00583715))));
  vec3 sum = vec3(0.);
  float clear = 1.;
  for (int i = 0; i < STEPS; i++) {
    vec3 p = o + d * (from + (float(i) + start) * pace);
    float h = dot(p, axis), px = dot(p, x), py = dot(p, y), r = length(vec2(px, py)), thick = .055 + .11 * max(r - 1., 0.);
    float disc = exp(-h * h / (thick * thick)) * smoothstep(1., 1.10, length(p)) * smoothstep(2.65 * uOpen, 1.05, r);
    if (disc < .004) continue;
    float a = 2.6 * log(max(r, .3)) - uTime * .16, ca = cos(a), sa = sin(a);
    vec3 q = vec3(px * ca - py * sa, px * sa + py * ca, h * 2.4);
    vec2 wind = q.xy / max(r, .3);      // gleich entlang einer Windung: daraus werden Fäden, die dem Strudel folgen
    float thread = pow(1. - abs(2. * noise(vec3(wind * 17., r * 2.2 - uTime * .10)) - 1.), 3.) * .6 + pow(1. - abs(2. * noise(vec3(wind * 43., r * 3.1 + 7.)) - 1.), 3.) * .4;
    float n = cloud(q * 2.3 + vec3(0., 0., uTime * .07)), fine = cloud(q * vec3(8., 8., 4.) + 9.), dens = disc * pow(clamp(n * 1.45 + (fine - .5) * 1.1 - .34, 0., 1.), 2.4) * (3.6 + 7.5 * thread);
    vec3 tone = mix(vec3(.55, 1.15, 1.35), vec3(.06, .34, .62), smoothstep(1.02, 1.45, r));
    tone = mix(tone, vec3(.62, .20, .24), smoothstep(1.35, 2.2, r + (fine - .5) * .8) * .85);
    float take = 1. - exp(-dens * pace * 1.5);
    sum += clear * take * tone * (.55 + 1.3 * exp(-(r - 1.) * 3.2));
    clear *= 1. - take * .8;
  }
  color = vec4(sum * uOpen * mix(1., .9, uDay), (1. - clear) * uOpen);
}`;

// --- Kanal ----------------------------------------------------------------------------------------------------------------------------------
// Eine Röhre aus Licht mit weiter Mündung, von außen wie von innen. Mehrere Schalen ineinander geben ihr Tiefe, die Streifen laufen zur Mündung.
export const TUBE = { around: 96, along: 90, shells: 4 };
const TUBE_VERTEX = `${HEAD}
uniform mat4 uView;
uniform vec3 uAt, uAxis;                 // Mündung und Richtung hinaus
uniform vec4 uForm;                      // Halbmesser, Länge, offen (0 bis 1), Schale
out vec3 vWorld, vNormal;
out vec4 vTube;                          // Winkel als Kosinus und Sinus, Weg von der Mündung, Halbmesser
void main() {
  float a = float(gl_VertexID >> 1) * ${((2 * Math.PI) / TUBE.around).toFixed(7)}, s = (float(gl_InstanceID) + float(gl_VertexID & 1)) / ${TUBE.along}.;
  float z = uForm.y * s * s * (1.4 - .4 * s), wide = uForm.x * (1. - .19 * uForm.w) * mix(.03, 1., uForm.z * uForm.z);
  float bell = exp(-z / (uForm.x * .75)), r = wide * (1. + 1.15 * bell * uForm.z) * (1. - .75 * s * s);
  vec3 x = normalize(cross(vec3(.02, 1., .03), uAxis)), y = cross(uAxis, x), n = x * cos(a) + y * sin(a);
  vWorld = uAt + uAxis * z + n * r;
  vNormal = normalize(n + uAxis * 1.15 * bell * uForm.z);
  vTube = vec4(cos(a), sin(a), z, r);
  gl_Position = uView * vec4(vWorld, 1.);
}`;
const TUBE_FRAGMENT = `${HEAD}
in vec3 vWorld, vNormal;
in vec4 vTube;
out vec4 color;
uniform vec3 uEye, uColor;
uniform vec4 uForm;
uniform vec2 uInside;                    // Kamera in der Röhre (0 bis 1), Kennzahl des Kanals
uniform float uTime, uDay;
${NOISE}
${LENS}
float lines(vec2 at, float z, float many, float pace, float soft) {  // feine Streifen längs der Röhre, in der Ferne gehen sie ineinander über
  vec3 q = vec3(at * many, z * 1.3 + uTime * pace);
  float w = max(length(fwidth(at)) * many, fwidth(z) * 1.3) + soft * many, n = noise(q) * .65 + noise(q * vec3(2.1, 2.1, 1.7) + 5.) * .35;
  return mix(pow(smoothstep(.42, .86, n), 1.6), .17, smoothstep(.35, 1.3, w));
}
void main() {
  float shell = uForm.w, z = vTube.z, s = z / uForm.y, in_ = uInside.x, far = length(uEye - vWorld);
  vec3 D = (vWorld - uEye) / far;
  vec2 at = vTube.xy / max(length(vTube.xy), 1e-4);
  float soft = spread(max(far, .02)) / max(vTube.w, .004) * .35, turn = z * (.55 + .22 * shell) + uTime * (.20 + .13 * shell) + shell * 1.7 + uInside.y, c = cos(turn), n = sin(turn);
  vec2 q = vec2(at.x * c - at.y * n, at.x * n + at.y * c) + shell * 3.;
  float pace = 5.5 + 2.8 * shell;
  float broad = noise(vec3(q * 1.7, z * .9 + uTime * pace * .35)), thin = lines(q, z, 9. + 5. * shell, pace, soft), hair = lines(q + 9., z, 30. + 12. * shell, pace * 1.5, soft);
  // einzelne Lichter, die vorauseilen
  float cells = 26., b = (atan(q.y - shell * 3., q.x - shell * 3.) / 6.2831853 + .5) * cells, id = floor(b) + shell * 41., h = hash(vec3(id, 3., uInside.y)), run = fract(h * 7. + uTime * (.16 + .16 * h)), head = (1. - run) * uForm.y * .8;
  float w = max(fwidth(b), .0001) + soft * cells * .16, line = exp(-pow((fract(b) - .5) / (.07 + w), 2.)) * min(1., .07 / (.07 + w) * 2.);
  float ahead = z - head, comet = step(.52, h) * line * smoothstep(-.05, .04, ahead) * exp(-max(ahead, 0.) * (1.6 + 3. * h)) * smoothstep(.5, .1, w);
  float edge = abs(dot(normalize(vNormal), D)), limb = mix(min(.34 / (edge + .10), 1.7) * smoothstep(.02, .42, edge), 1., in_);  // von außen: zum Rand hin dichter, der Umriss selbst weich
  float outer = shell < .5 ? 1. : 0., fade = pow(max(1. - s, 0.), mix(3.2, .25, in_)) * mix(smoothstep(.02, .02 + .10 * shell, z), 1., outer), frayed = mix(smoothstep(0., .25 + 1.1 * thin * thin, z / uForm.x), 1., in_), rim = outer * exp(-z / (uForm.x * .5)) * (1. - in_);
  fade *= smoothstep(0., .25, uForm.z) * smoothstep(.01, .05 + .04 * in_, far);
  float veil = broad * broad, glow = pow(noise(vec3(q * 1.1 + 4., z * .5 + uTime * 1.2)), 2.);
  vec3 tone = mix(uColor, vec3(uColor.z * .55, uColor.x * .8, uColor.z), glow * .8), pale = mix(uColor, vec3(1.1), .6), deep = (uColor * uColor * .20 + uColor * .035) * mix(1., .5, in_);
  vec3 light = deep * (.25 + 1.1 * veil) * mix(.75, 1., in_) + tone * thin * mix(.58, .29, in_) + pale * hair * (.18 + 1.1 * thin) * mix(.95, .42, in_);
  light *= mix(limb, 1. - .12 * shell, in_);
  light += mix(pale, vec3(1.5, .95, .45), step(.86, h)) * comet * 1.5 * mix(smoothstep(.02, .3, edge), 1., in_) + tone * rim * thin * .9;
  light = mix(light, pow(max(light, 0.), vec3(1.75)) * 1.25, in_);  // innen dunkler Grund und helle Streifen
  float deepest = in_ * smoothstep(.8, 7., far);   // innen: in der Ferne wird alles zu Licht
  light += tone * outer * deepest * deepest * .9;
  light = light * fade * frayed * mix(mix(1., .42, smoothstep(.8, 4., far)), 1., in_) + pale * (1. - uForm.z) * .9 * pow(max(1. - s, 0.), 1.7) * outer * step(.002, uForm.z);  // solange er sich öffnet: ein heller Faden
  float strong = max(light.r, max(light.g, light.b)), bright = uDay * (1. - in_), cover = mix(clamp(strong * mix(.55, 2.3, bright), 0., .96), 1., in_ * outer * smoothstep(0., .25, z));
  color = vec4(mix(light, light / max(strong, .001) * cover * mix(vec3(.80), tone, .45), bright), cover);  // vor hellem Himmel deckt er, statt zu leuchten
}`;

export const EFFECT_SHADERS = {
  tube: [TUBE_VERTEX, TUBE_FRAGMENT],
  beam: [BEAM_VERTEX, BEAM_FRAGMENT],
  spark: [SPARK_VERTEX, SPARK_FRAGMENT],
  fan: [FAN_VERTEX, FAN_FRAGMENT],
  sheet: [SHEET_VERTEX, SHEET_FRAGMENT],
  flare: [FLARE_VERTEX, FLARE_FRAGMENT],
  trail: [TRAIL_VERTEX, TRAIL_FRAGMENT],
  gate: [GATE_VERTEX, GATE_FRAGMENT],
  mist: [MIST_VERTEX, MIST_FRAGMENT],
};
