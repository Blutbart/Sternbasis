// Programme für die Grafikkarte im Gehirn: schwarzes Glas mit Lichtlinien, Häuser, Werbung, Boden. Alles Licht ist eine scharfe Linie oder
// eine Spiegelung, nirgends liegt Nebel. In der hellen Fassung wird aus dem Glas weiße Keramik.
import { BACK, FLOOR, STEM } from './gehirnform.js';
import { CORE, NOWHERE, REGIONS, SOURCES } from './gehirnstadt.js';

// soft() ist smoothstep, darf aber auch rückwärts laufen: soft(2., 1., x) fällt von 0 bei 2 auf 1 bei 1
const HEAD = `#version 300 es
precision highp float;
precision highp int;
const float MM = 1. / 95., GROUND = ${FLOOR.toFixed(4)};
${['float', 'vec2', 'vec3'].map((t) => `${t} soft(${t} a, ${t} b, ${t} x) { ${t} q = clamp((x - a) / (b - a), 0., 1.); return q * q * (3. - 2. * q); }`).join('\n')}`;

// Farben kommen aus den Bereichen: uRegions = Farbe und Stärke, uSeats = Bereich je Platz.
// code: Nummer des nächsten Platzes, ab ${STEM} ohne Platz. Unter 0 steht direkt der Bereich: -1 - Nummer
const COLOR = `
uniform vec4 uRegions[${REGIONS}];
uniform highp sampler2D uSeats;
vec3 colorOf(float code, float side) {
  int c = int(floor(code + .5)), r;
  if (c < 0) r = -1 - c;
  else if (c >= ${STEM}) r = c == ${STEM} ? ${CORE} : c == ${BACK} ? ${SOURCES} : ${NOWHERE};
  else {
    int s = c * 2 + (side < 0. ? 1 : 0);
    r = int(texelFetch(uSeats, ivec2(s & 63, s >> 6), 0).r * 255. + .5);
  }
  return uRegions[r].rgb * uRegions[r].a;
}`;

// Zustand je Seite: r = Höhe des Hauses (0 = eingefahren), g = Helligkeit / 2 (die des Bereichs ist schon darin), b = Ring (wird gerade geändert), a = gewählt oder unter dem Zeiger
const STATE = `
uniform highp sampler2D uStates;
vec4 stateOf(float number) {
  int n = int(number + .5);
  return texelFetch(uStates, ivec2(n & 63, n >> 6), 0);
}`;

// Gemeinsames Licht: eine gerechnete Spiegelwelt aus Lichtbändern und Lichtkästen, die sich mit dem Blick dreht
const LIGHT = `
uniform mat3 uAround;                    // Raum → Spiegelwelt: x rechts, y in Blickrichtung, z oben
uniform float uDay;                      // 0 = dunkel, 1 = hell
uniform vec4 uWave;                      // Lichtwelle: Ursprung und Alter in Sekunden, 0 = keine
/** Linie bei jeder ganzen Zahl, immer px Bildpunkte breit. Wird es zu eng, blendet sie aus */
float grid(float v, float px) {
  float w = max(fwidth(v), 1e-5);
  return (1. - soft(px - .6, px + .6, abs(fract(v + .5) - .5) / w)) * soft(.34, .12, w);
}
float box(vec3 r, vec3 at, vec3 along, vec2 size, float w) {
  float d = dot(r, at);
  if (d <= .02) return 0.;
  vec2 q = abs(vec2(dot(r, along), dot(r, cross(at, along))) / d) - size;
  return soft(w, -w, q.x) * soft(w, -w, q.y);
}
vec3 around(vec3 r, float rough) {
  r = uAround * r;
  float h = r.z, w = .02 + rough;
  vec3 c = mix(vec3(0.), mix(vec3(.10, .12, .15), vec3(.85, .88, .92), uDay), soft(-.05 - rough, 1., h));
  c += vec3(.55, .68, .9) * (soft(.02 + rough * .5, 0., abs(h - .22) - .012) / (1. + rough * 14.)) * .8;
  c += vec3(.42, .5, .62) * (soft(.03 + rough * .5, 0., abs(h - .5) - .03) / (1. + rough * 9.)) * .8;
  c += vec3(.86, .93, 1.) * box(r, normalize(vec3(-.35, -.25, .9)), normalize(vec3(1., .1, .4)), vec2(1.1, .16), .03 + rough) * 7.;
  c += vec3(.86, .93, 1.) * box(r, normalize(vec3(.5, -.75, .45)), normalize(vec3(.1, .2, 1.)), vec2(.55, .045), .02 + rough) * 5.;
  c += vec3(.35, .75, 1.) * box(r, normalize(vec3(-.85, .35, .35)), normalize(vec3(.1, .1, 1.)), vec2(.9, .13), .03 + rough) * 7.;
  c += vec3(1., .62, .32) * box(r, normalize(vec3(.86, .45, .18)), normalize(vec3(.1, .1, 1.)), vec2(.9, .12), .03 + rough) * 6.;
  return c;
}
/** Licht → Bildschirm */
vec3 screen(vec3 c) {
  c = 1. - exp(-max(c, 0.) * 1.25);
  c = mix(vec3(dot(c, vec3(.2126, .7152, .0722))), c, 1.08);
  return pow(clamp(c, 0., 1.), vec3(1. / 2.2));
}
/** Helles Tageslicht auf weißer Keramik */
float daylight(vec3 n) { return max(dot(uAround * n, normalize(vec3(-.3, -.4, .85))), 0.); }
float noise(vec3 p) {
  p = fract(p * .3183099 + .1) * 17.;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}`;

// Ein Haus rechnet mit seiner Zufallszahl weiter. Auf dem Weg durch die Fläche verliert sie die letzten Stellen, darum wird sie wieder gerundet.
const DICE = 'float diceOf(float v) { return floor(v * 256. + .5) / 256.; }';

// --- Glas: Großhirn, Kleinhirn, Stamm ---------------------------------------------------------------------------------------
const GLASS_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPoint;     // Ort und Platznummer
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec4 aLook;      // Tiefe in der Furche, freie Sicht, Licht der nächsten Leitung
layout(location = 3) in vec4 aGroove;    // Richtung in die Furche, Steilheit
uniform mat4 uView;
uniform vec2 uHalf;                      // Seite (1 rechts, -1 links), Abstand von der Mitte
uniform float uMirror;
out vec3 vPoint, vNormal, vColor;
out vec4 vLook, vGroove;
${COLOR}
void main() {
  vPoint = vec3(uHalf.x * (aPoint.x + uHalf.y), aPoint.yz);
  vNormal = vec3(uHalf.x * aNormal.x, aNormal.yz);
  vLook = aLook;
  vGroove = vec4(uHalf.x * aGroove.x, aGroove.yzw);
  vColor = colorOf(aPoint.w * 32767., uHalf.x);
  vec3 p = vPoint;
  if (uMirror > .5) p.z = 2. * GROUND - p.z;
  gl_Position = uView * vec4(p, 1.);
}`;
const glassFragment = (mirror) => `${HEAD}
in vec3 vPoint, vNormal, vColor;
in vec4 vLook, vGroove;
out vec4 color;
uniform vec3 uEye;
uniform float uPlate;                    // 1 = Großhirn mit abgesetzten Kuppen, 0 = Kleinhirn und Stamm
${LIGHT}
void main() {
  ${mirror ? 'if (vPoint.z < GROUND) discard;' : ''}
  vec3 n = normalize(vNormal), sight = normalize(uEye - vPoint);
  if (!gl_FrontFacing) n = -n;
  float deep = vLook.x * 18. - 2., open = vLook.y, dist = length(uEye - vPoint), slope = max(vGroove.w * 3.02 * 95., 1.);
  vec3 into = vGroove.xyz - n * dot(vGroove.xyz, n), flatN = n;
  float sure = length(into);
  into = sure > .05 ? into / sure : vec3(0.);
  float rim = soft(2.62, 2.45, deep) * soft(2.16, 2.33, deep) * uPlate; // abgesetzter Rand der Kuppe
  n = normalize(n + into * rim * mix(.12, .9, soft(3.2, .5, dist)));
  vec3 r = reflect(-sight, n);
  float nv = clamp(dot(n, sight), 0., 1.), F = .04 + .96 * pow(1. - nv, 5.);
  float sky = soft(-.35, .45, dot(r, normalize(vPoint * vec3(1., .8, 1.) + vec3(0., 0., .1)))) * mix(.25, 1., open);
  vec3 gloss = around(r, .03) * F * 1.15 * sky + around(normalize(mix(r, n, .25)), .42) * mix(.020, .10, F) * sky * open;
  // Die Leitung am Rand der Furche spiegelt sich als Linie im Lack
  vec3 toLine = into * ((3.4 - deep) / slope) + flatN * (.55 * MM), r0 = reflect(-sight, flatN), run = cross(flatN, into), flatR = r0 - run * dot(r0, run);
  float far = length(toLine), hit = dot(normalize(flatR), toLine / far), size = clamp(.34 * MM / far, 0., 1.), edge = sqrt(1. - size * size), fw = min(fwidth(hit), .3);
  float line = soft(edge - .05 * size - .01 - fw, mix(edge, 1., .35) + fw * .5, hit) * soft(7. * MM, 1. * MM, far) * soft(.2, .6, sure) * soft(12., 34., slope) * soft(.20, .27, vLook.z);
  float heart = clamp((hit - edge) / max(1. - edge, 1e-4), 0., 1.);
  vec3 neon = mix(vColor, vec3(1., .97, .92), .45 * heart * heart) * line * (.25 + .95 * heart) * (1. + 4. * F) + vColor * vLook.z * vLook.z * (.10 + .9 * pow(1. - nv, 2.)) * .62;
  gloss *= mix(.35, 1., uPlate) * mix(.55, 1., soft(.35, 1.7, dist)) * .42;
  // Netz aus Schnittlinien: alle 8 mm, aus der Nähe alle 2 mm
  vec3 a = vPoint * 95. + vec3(0., 0., .5), k = 1. - abs(normalize(vNormal));
  float away = soft(.9, 2.2, dist);
  float fine = max(grid(a.y / 2., .55) * soft(.1, .5, k.y), grid(a.z / 2., .55) * soft(.1, .5, k.z)) * (1. - away) * .38;
  float net = max(fine, max(grid(a.y / 8., .6) * soft(.1, .5, k.y), grid(a.z / 8., .6) * soft(.1, .5, k.z)) * mix(1., .55, away));
  neon += vColor * (net * mix(.10, .34, soft(3.3, 2.5, deep)) * mix(.35, 1., open) + pow(1. - nv, 5.) * .30 * open);
  if (uWave.w > 0.) {
    float gap = length(vPoint - uWave.xyz) - uWave.w * .75, w = max(.004, max(fwidth(gap), 1e-5) * 1.1);
    neon += mix(vColor, vec3(1.), .35) * (soft(w, w * .3, abs(gap)) * .95 * min(1., .004 / w + .35) + net * 2. * exp(gap * 7.) * step(gap, 0.)) * mix(.3, 1., open);
  }
  vec3 white = mix(vec3(.62, .64, .67), vec3(.80), open) * (.25 + .75 * daylight(n)) * mix(.35, 1., open);
  vec3 c = mix(gloss + neon, white * 1.1 + gloss * .35, uDay);
  if (uDay > 0.) { // auf Weiß leuchtet nichts, dort färbt das Licht die Keramik ein
    float much = max(neon.r, max(neon.g, neon.b));
    c = mix(c, neon / max(much, 1e-4) * .55, uDay * clamp(much * 1.5, 0., .92));
  }
  color = vec4(screen(c), ${mirror ? 'soft(1.3, 0., vPoint.z - GROUND)' : '1.'});
}`;

// --- Bänder: Leitungen, Wege, Bögen. Sie schauen immer zur Kamera ----------------------------------------------------------------
const BAND_VERTEX = `${HEAD}
layout(location = 0) in vec2 aCorner;
layout(location = 1) in vec3 aBefore;
layout(location = 2) in vec4 aFrom;      // Ort und halbe Breite
layout(location = 3) in vec4 aTo;
layout(location = 4) in vec3 aAfter;
layout(location = 5) in vec4 aFromMore;  // Kraft (unter 0: hier beginnt oder endet ein Zug), Länge bis hier, Zufallszahl, Farbe
layout(location = 6) in vec4 aToMore;
uniform mat4 uView;
uniform vec3 uEye;
uniform vec2 uPixels;                    // halbe Größe des Bildes
uniform float uZoom, uLeast, uMirror, uAhead; // uLeast: so breit ist es mindestens, uAhead: Vorsprung in der Tiefe
uniform vec2 uHalf;                      // Seite (0: beide, der Ort gilt, wie er ist), Abstand von der Mitte
out float vAcross, vAlong, vThin;
out vec3 vColor, vPoint;
out vec2 vMore;                          // Kraft, Zufallszahl
${COLOR}
vec3 place(vec3 p) { return uHalf.x == 0. ? p : vec3(uHalf.x * (p.x + uHalf.y), p.yz); }
vec4 seen(vec3 p) {
  if (uMirror > .5) p.z = 2. * GROUND - p.z;
  return uView * vec4(p, 1.);
}
vec2 onScreen(vec4 c) { return c.xy / max(c.w, 1e-4) * uPixels; }
void main() {
  gl_Position = vec4(2., 2., 2., 1.);
  if (aFromMore.x < 0. || aToMore.x < 0.) return;
  vec3 a = place(aFrom.xyz), b = place(aTo.xyz);
  vPoint = mix(a, b, aCorner.x);
  vec4 c0 = seen(place(aBefore)), ca = seen(a), cb = seen(b), c3 = seen(place(aAfter));
  const float near = 1e-3;
  if (ca.w < near && cb.w < near) return;
  if (ca.w < near) ca = mix(cb, ca, (cb.w - near) / (cb.w - ca.w));
  if (cb.w < near) cb = mix(ca, cb, (ca.w - near) / (ca.w - cb.w));
  if (c0.w < near) c0 = ca;
  if (c3.w < near) c3 = cb;
  vec2 sa = onScreen(ca), sb = onScreen(cb), m = sb - sa, d = aCorner.x < .5 ? sa - onScreen(c0) : onScreen(c3) - sb;
  float lm = length(m), ld = length(d);
  m = lm > 1e-4 ? m / lm : vec2(1., 0.);
  d = (ld > 1e-3 ? d / ld : m) + m;
  d = length(d) > .2 ? normalize(d) : m;
  vec4 c = aCorner.x < .5 ? ca : cb;
  float wide = mix(aFrom.w, aTo.w, aCorner.x), px = wide * uPixels.y * uZoom / max(c.w, 1e-3), high = max(px, uLeast);
  vThin = mix(.30, 1., clamp(px / uLeast, 0., 1.));
  if (uHalf.x == 0.) vThin *= soft(.18, .07, px / uPixels.y); // ein freies Band dicht vor dem Auge würde nur die Sicht nehmen
  gl_Position = vec4(c.xy + vec2(-d.y, d.x) / max(dot(d, m), .5) * aCorner.y * high / uPixels * c.w, c.z - uAhead * c.w, c.w);
  vec3 out3 = uEye - vPoint;
  float far = length(out3);
  if (uMirror < .5 && far > .02) { // etwas näher zur Kamera: so verschwindet das Band nicht halb in der Wölbung
    vec4 t = uView * vec4(vPoint + out3 / far * min(1.8 * wide, far * .5), 1.);
    if (t.w > near) gl_Position.z = t.z / t.w * c.w;
  }
  vAcross = aCorner.y;
  vAlong = mix(aFromMore.y, aToMore.y, aCorner.x);
  vMore = vec2(mix(aFromMore.x, aToMore.x, aCorner.x), aFromMore.z);
  vColor = mix(colorOf(aFromMore.w, uHalf.x), colorOf(aToMore.w, uHalf.x), aCorner.x);
}`;
const BAND_FRAGMENT = `${HEAD}
in float vAcross, vAlong, vThin;
in vec3 vColor, vPoint;
in vec2 vMore;
out vec4 color;
uniform float uTime, uGain, uMirror;
uniform vec4 uBeat;                      // laufende Lichter: Abstand, Anteil, Helligkeit dazwischen, Tempo. Abstand 0: keine
${LIGHT}
${DICE}
void main() {
  if (uMirror > .5 && vPoint.z < GROUND) discard;
  float k = 1. - vAcross * vAcross, strong = uGain * vMore.x, dice = diceOf(vMore.y);
  if (uBeat.x > 0.) {
    float q = (vAlong - uTime * uBeat.w * (.6 + .8 * dice)) / uBeat.x, z = floor(q), f = q - z, w = fwidth(q), on = uBeat.y * 2. * noise(vec3(z, dice * 31., 1.));
    float g = clamp(f / max(on, .05), 0., 1.), head = soft(on - .05 - w, on - .012, f) * soft(on + w, on - .002, f);
    strong *= mix(uBeat.z * .62, 1., step(f, on) * g * g * .95 + head * 1.5);
  }
  vec3 c = mix(vColor, vec3(1., .97, .92), .50 * k * k * clamp(strong - .35, 0., 1.)) * strong * (.55 + .75 * k);
  float alpha = soft(0., .35, k) * clamp(strong * 1.6, 0., 1.) * vThin * min(1., max(vColor.r, max(vColor.g, vColor.b)) * 6.);
  if (uMirror > .5) alpha *= soft(1.3, 0., vPoint.z - GROUND);
  color = vec4(screen(mix(c, vColor * .55, uDay * .85) * 1.7), alpha);
}`;

// --- Lichtwand: hinter jedem Licht auf den Leitungen steht kurz eine niedrige Wand mit scharfer Oberkante ------------------------------
const WALL_VERTEX = `${HEAD}
layout(location = 0) in vec2 aCorner;
layout(location = 1) in vec4 aFrom;      // Ort und Länge bis hier, unter 0: Ende des Zugs
layout(location = 2) in vec4 aTo;
layout(location = 3) in vec4 aFromUp;    // Richtung nach außen, Farbe + Zufallszahl
layout(location = 4) in vec4 aToUp;
uniform mat4 uView;
uniform vec2 uHalf;
uniform float uHigh, uMirror;
out vec3 vColor;
out vec3 vWall;                          // Länge, Höhe, Zufallszahl
${COLOR}
void main() {
  gl_Position = vec4(2., 2., 2., 1.);
  if (aFrom.w < 0. || aTo.w < 0.) return;
  vec4 a = aCorner.x < .5 ? aFrom : aTo, up = aCorner.x < .5 ? aFromUp : aToUp;
  float code = floor(up.w);
  vColor = colorOf(code, uHalf.x);
  vWall = vec3(a.w, aCorner.y, up.w - code);
  vec3 p = vec3(uHalf.x * (a.x + uHalf.y), a.yz) + vec3(uHalf.x * up.x, up.yz) * uHigh * aCorner.y;
  if (uMirror > .5) p.z = 2. * GROUND - p.z;
  gl_Position = uView * vec4(p, 1.);
}`;
const WALL_FRAGMENT = `${HEAD}
in vec3 vColor, vWall;
out vec4 color;
uniform float uTime, uGain, uFixed;      // uFixed: alle Lichter gleich lang, 0: gewürfelt
uniform vec4 uBeat;
${LIGHT}
${DICE}
void main() {
  float dice = diceOf(vWall.z), q = (vWall.x - uTime * uBeat.w * (.6 + .8 * dice)) / uBeat.x, z = floor(q), f = q - z, w = fwidth(q);
  float on = uFixed > 0. ? uFixed : uBeat.y * 2. * noise(vec3(z, dice * 31., 1.)), g = clamp(f / max(on, .05), 0., 1.), s = step(f, on) * g * g;
  if (s < .004) discard;
  float high = vWall.y, soften = max(.10, fwidth(high) * 1.2), edge = soft(1. - soften, 1. - soften * .35, high) * min(1., .10 / soften + .35);
  edge = max(edge, soft(on - .0042 - w * 1.6, on - .0016 - w * .8, f)); // der Kopf vorn ist nur ein schmaler Strich
  float rib = (1. - soft(0., 1., abs(fract(vWall.x * 95. / 3. + .5) - .5) / max(fwidth(vWall.x * 95. / 3.), 1e-4))) * .35;
  vec3 c = mix(vColor, vec3(1.), .35 * edge * (1. - uDay)) * (edge * 1.25 + .16 + .18 * high + rib);
  color = vec4(screen(mix(c, vColor * .6, uDay) * 1.5), clamp(pow(s, .7) * uGain * (edge + .40 + rib) * min(1., max(vColor.r, max(vColor.g, vColor.b)) * 6.), 0., 1.));
}`;

// --- Häuser: viele Quader. Fenster und Lichtkanten entstehen erst hier -----------------------------------------------------------------
const HOUSE_VERTEX = `${HEAD}
layout(location = 0) in vec3 aCorner;
layout(location = 1) in vec3 aFace;
layout(location = 2) in vec3 aPlace;
layout(location = 3) in vec3 aUp;
layout(location = 4) in vec3 aRight;
layout(location = 5) in vec4 aSize;      // Breite, Tiefe, von, bis
layout(location = 6) in vec4 aLook;      // Zufallszahl, Anteil heller Fenster, Lichtkante, Nummer der Seite
layout(location = 7) in vec3 aKind;      // 0 = Haus, 1 = Aufbau auf dem Dach, 2 = Kachel am Boden; Bereich, zweite Farbe
uniform mat4 uView;
uniform float uGrown;                    // 0 = von weitem nur Lichtpunkte, 1 = die Stadt steht
uniform vec3 uNeon[12];
out vec3 vPoint, vNormal, vColor, vSecond, vLocal, vSize;
out vec4 vLook;                          // Zufallszahl, Fenster, Lichtkante, Art
out vec4 vFace;                          // Dach, Nummer der Wand, gewählt, Ring
${COLOR}
${STATE}
void main() {
  vec4 state = stateOf(aLook.w);
  float grown = (aKind.x > 1.5 ? 1. : soft(aLook.x * .35, .65 + aLook.x * .35, uGrown)) * state.r;
  if (grown < .01) {
    gl_Position = vec4(2., 2., 2., 1.);
    return;
  }
  vec3 depth = cross(aUp, aRight);
  vec2 size = aSize.xy * (aSize.z < -2. * MM ? mix(.55, 1., aCorner.z) : 1.); // der Sockel läuft nach unten zu
  float high = mix(aSize.z, aSize.w, aCorner.z);
  high = high > 0. ? high * grown : high;
  vPoint = aPlace + aRight * aCorner.x * size.x + depth * aCorner.y * size.y + aUp * high;
  vNormal = aRight * aFace.x + depth * aFace.y + aUp * aFace.z;
  vLocal = vec3(aCorner.xy * aSize.xy, high);
  vSize = vec3(aSize.xy, aSize.w * grown);
  int region = int(aKind.y + .5);
  float glow = state.g * 2.;
  vColor = uRegions[region].rgb * glow;
  vSecond = uNeon[int(aKind.z + .5)] * glow;
  vLook = vec4(aLook.xyz, aKind.x);
  vFace = vec4(aFace.z, aFace.x + 2. * aFace.y, state.a, state.b);
  gl_Position = uView * vec4(vPoint, 1.);
}`;
const HOUSE_FRAGMENT = `${HEAD}
in vec3 vPoint, vNormal, vColor, vSecond, vLocal, vSize;
in vec4 vLook, vFace;
out vec4 color;
uniform vec3 uEye;
uniform float uTime;
${LIGHT}
${DICE}
/** Öffnung eines Fensters in seiner Zelle, je nach Haus breit, bandförmig oder schmal */
vec2 frame(float style) { return style < .45 ? vec2(.24, .30) : style < .72 ? vec2(.05, .34) : vec2(.26, .10); }
float opening(vec2 q, vec2 w, vec2 l) {
  vec2 f = fract(q), k = soft(l - w * .7, l + w * .7, f) * soft(1. - l + w * .7, 1. - l - w * .7, f);
  return k.x * k.y;
}
/** Fenster in Zellen der Größe s. Aus der Ferne werden mehrere zu einem, sonst flimmert die Stadt */
vec3 windows(vec2 cell, float s, vec2 w, float style, float dice, float wall) {
  vec2 q = cell / s + vec2(.5, 0.), id = floor(q) + s * 17.;
  float a = noise(vec3(id, dice * 91. + wall)), b = noise(vec3(id.y + 3., dice * 37. + wall, id.x)), floorDice = noise(vec3(id.y, dice * 53., 2.));
  float lit = step(b, vLook.y * (floorDice < .16 ? 2.3 : floorDice < .45 ? .35 : 1.)), tone = fract(a * 17.31), bright = max(vColor.r, max(vColor.g, vColor.b));
  vec3 c = tone < .52 ? vColor * 1.1 + .10 * min(1., bright * 2.) : tone < .80 ? vec3(1., .72, .42) * mix(.12, 1., soft(.08, .5, bright)) : vSecond * 1.15 + .05 * min(1., bright * 2.);
  return c * (.10 + 1.25 * a * a) * lit * opening(q, w / s, frame(style));
}
void main() {
  vec3 n = normalize(vNormal), sight = normalize(uEye - vPoint), r = reflect(-sight, n);
  float nv = clamp(dot(n, sight), 0., 1.), F = .045 + .95 * pow(1. - nv, 5.), dice = diceOf(vLook.x), z = vLocal.z / MM, wallNo = floor(vFace.y + .5);
  bool wall = vFace.x < .5, roof = vLook.w > .5 && vLook.w < 1.5;
  vec3 gloss = around(r, .07) * min(F, .30) * soft(-.1, .5, dot(r, normalize(vPoint))) * .8 + around(n, .6) * .010, c = gloss, white = vec3(.72, .74, .77) * (.35 + .65 * daylight(n));
  vec2 e = (vSize.xy * .5 - abs(vLocal.xy)) / MM; // Abstand zum Rand
  float rim = wall ? min(e.x + e.y, 9.) : min(e.x, e.y), top = (vSize.z - vLocal.z) / MM;
  vec3 neon = vec3(0.);
  if (roof) neon = vColor * (wall ? exp(-max(z, 0.) * 4.) * .03 : soft(.07, .03, rim) * .07);
  else {
    c = gloss * .5;
    vec2 px = vec2(length(vec2(dFdx(vLocal.x), dFdy(vLocal.x))) + length(vec2(dFdx(vLocal.y), dFdy(vLocal.y))), length(vec2(dFdx(vLocal.z), dFdy(vLocal.z)))) / MM;
    vec3 bright = mix(vColor, vec3(1., .95, .85), .05);
    float edge = wall ? max(e.x, e.y) : rim, w = max(.045, px.x * .75);
    if (wall && vLook.y > 0.) {
      float style = fract(dice * 7.13);
      vec2 cell = vec2(abs(wallNo) < 1.5 ? vLocal.y : vLocal.x, vLocal.z) / ((style < .45 ? vec2(.15, .21) : style < .72 ? vec2(.46, .20) : vec2(.12, .34)) * MM);
      vec2 fw = max(fwidth(cell), vec2(1e-4));
      float wide = max(fw.x, fw.y), level = clamp(log2(max(wide, 1e-4) / .30), 0., 4.), l0 = floor(level), joint = soft(fw.y * 1.2 + .03, 0., abs(fract(cell.y) - .5) - .46) * (1. - soft(.3, .7, wide));
      vec3 lit = mix(windows(cell, exp2(l0), fw, style, dice, wallNo), windows(cell, exp2(l0 + 1.), fw, style, dice, wallNo), level > 0. ? soft(.3, .9, level - l0) : 0.);
      c *= 1. - .38 * joint * (1. - opening(cell + vec2(.5, 0.), fw, frame(style)));
      neon += lit * .61 * step(.45, z) * step(.10, top);
    }
    neon += bright * soft(w, w * .35, edge) * min(1., .045 / w + .35) * (wall ? 1.05 * step(-.1, z) : .9); // alle Kanten
    if (wall) {
      float fine = max(.05, px.y * .8), thin = max(.05, px.x * .7);
      neon += bright * soft(fine, fine * .4, abs(top - .32)) * min(1., .05 / fine + .3) * .8; // Band unter dem Dach
      bool across = abs(wallNo) < 1.5;
      float middle = (across ? vLocal.y : vLocal.x) / MM - (fract(dice * 5.3) < .5 ? -.25 : .25) * (across ? vSize.y : vSize.x) / MM, run = fract(z * .09 - uTime * .16 + dice * 7.);
      neon += bright * step(.50, fract(dice * 13.7)) * soft(thin, thin * .4, abs(middle)) * min(1., .05 / thin + .3) * (.22 + 1.5 * soft(.80, .99, run)) * step(.1, z) * step(.5, top); // Licht, das die Fassade hinaufläuft
      float rings = max(step(fract(dice * 23.1), .55), step(.5, vFace.w)), ring = fract(uTime * (.07 + .09 * fract(dice * 9.3)) * (1. + 3. * vFace.w) + dice * 5.) * 1.25 * vSize.z / MM;
      neon += mix(vSecond, vec3(1.), .35) * rings * (1. + 2. * vFace.w) * (soft(fine * 1.6, fine * .5, abs(z - ring)) * 1.5 * min(1., .05 / fine + .35) + soft(.9, 0., ring - z) * step(z, ring) * .022); // Ring, der am Haus aufsteigt
      neon += vColor * (soft(.40, .32, z) * soft(.18, .26, z) * 1.5 + soft(.10, .05, top) * (vLook.z > .35 ? 1.35 : .16));
      if (vLook.z > .62 && vLocal.x > 0. && vLocal.y > 0.) neon += mix(vColor, vec3(1.), .25) * soft(.10, .05, max(e.x, e.y)) * 1.7 * step(.3, z);
      neon += vColor * exp(-max(z, 0.) * .75) * .085 * soft(-.7, .15, z) + vColor * vFace.z * (.55 * soft(.09, .05, max(e.x, e.y)) + .10 * exp(-max(e.x, e.y) * 4.));
      float foot = mix(.25, 1., soft(-.5, .1, z));
      c *= foot;
      neon *= foot;
      white *= foot;
    } else {
      float crown = soft(.09, .05, rim);
      neon += vColor * (crown * (vLook.z > .35 ? 1.35 : .16) + .10 * vFace.z);
      vec2 q = vLocal.xy / (.31 * MM), f = abs(fract(q) - .5), fw = fwidth(q); // Platten auf dem Dach
      float plates = (.45 + .55 * noise(vec3(floor(q), dice * 9.))) * (1. - .5 * max(soft(.46 - fw.x, .5, f.x), soft(.46 - fw.y, .5, f.y)));
      c *= plates;
      neon = neon * plates + vColor * crown * (vLook.z > .35 ? .6 : .08);
    }
  }
  vec3 day = white + gloss * .5;
  float much = max(neon.r, max(neon.g, neon.b));
  day = mix(day, neon / max(much, 1e-4) * .5, clamp(much * 1.3, 0., .92));
  color = vec4(screen(mix(c + neon, day, uDay)), 1.);
}`;

// --- Lichtpunkte der Seiten, solange die Häuser noch nicht stehen --------------------------------------------------------------------------
const POINT_VERTEX = `${HEAD}
layout(location = 0) in vec2 aCorner;
layout(location = 1) in vec4 aSpot;      // Ort und halbe Größe
layout(location = 2) in vec3 aWho;       // Zufallszahl, Nummer der Seite, Bereich
uniform mat4 uView;
uniform vec2 uPixels;
uniform float uZoom, uLeast, uGrown, uAhead, uTime, uDay;
out vec2 vAt;
out vec3 vColor;
out vec2 vMore;                          // Deckkraft, Ring
${COLOR}
${STATE}
void main() {
  vec4 c = uView * vec4(aSpot.xyz, 1.), state = stateOf(aWho.y);
  float glow = state.g * 2., px = aSpot.w * (1. + .9 * max(glow - 1., 0.) + state.a) * uPixels.y * uZoom / c.w, high = max(px, uLeast * mix(1., 1.7, clamp(max(glow - 1., state.a), 0., 1.)) * mix(1., 1.8, soft(1.3, 1.65, glow)));
  float ring = state.b * (.5 + .5 * sin(uTime * 4.));
  high *= 1. + 1.6 * state.b;
  vAt = aCorner;
  vColor = mix(uRegions[int(aWho.z + .5)].rgb, vec3(1.), .55 * soft(1.3, 1.65, glow) * (1. - uDay)) * mix(glow, 1., uDay); // Treffer der Suche. Vor hellem Grund verblasst, was nicht dazugehört, statt schwarz zu werden
  vMore = vec2(mix(.45, 1., clamp(px / uLeast, 0., 1.)) * (1. - soft(aWho.x * .3, .5 + aWho.x * .3, uGrown)) * state.r * mix(1., min(1., glow), uDay), state.b > .5 ? 1. + ring : 0.);
  gl_Position = vMore.x < .01 ? vec4(2., 2., 2., 1.) : vec4(c.xy + aCorner * high / uPixels * c.w, c.z - uAhead * c.w, c.w);
}`;
const POINT_FRAGMENT = `${HEAD}
in vec2 vAt, vMore;
in vec3 vColor;
out vec4 color;
${LIGHT}
void main() {
  float r = max(abs(vAt.x), abs(vAt.y)), k = soft(1., .62, r);
  if (vMore.y > .5) k = max(soft(.55, .38, r), soft(.72, .82, r) * soft(1., .92, r) * (vMore.y - .5)); // Kern und Rahmen: Hier ändert die KI gerade etwas
  color = vec4(screen(mix(mix(vColor, vec3(1., .96, .9), .22 * k * min(1., vColor.r + vColor.g + vColor.b)) * 1.5, vColor * .5, uDay)), k * vMore.x);
}`;

// --- Boden: nasser Asphalt mit Raster und Spiegelbild -----------------------------------------------------------------------------------------
const GROUND_VERTEX = `${HEAD}
layout(location = 0) in vec2 aCorner;
uniform mat4 uView;
out vec3 vPoint;
void main() {
  vPoint = vec3(aCorner * 9., GROUND);
  gl_Position = uView * vec4(vPoint, 1.);
}`;
const GROUND_FRAGMENT = `${HEAD}
in vec3 vPoint;
out vec4 color;
uniform sampler2D uImage;                // das gespiegelte Gehirn
uniform vec2 uPixels;
uniform vec3 uEye;
uniform float uCover;
${LIGHT}
float ripple(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3. - 2. * f);
  return mix(mix(noise(vec3(i, 1.)), noise(vec3(i + vec2(1., 0.), 1.)), f.x), mix(noise(vec3(i + vec2(0., 1.), 1.)), noise(vec3(i + 1., 1.)), f.x), f.y);
}
void main() {
  vec2 at = gl_FragCoord.xy / (2. * uPixels);
  float wet = ripple(vPoint.xy * 2.2) * .6 + ripple(vPoint.xy * 5.1) * .3 + ripple(vPoint.xy * 11.) * .1, lod = mix(.3, 2.6, soft(.40, .62, wet)), reach = exp2(lod) * 1.1 / float(textureSize(uImage, 0).y);
  vec4 q = vec4(0.);
  for (int i = -4; i < 5; i++) q += textureLod(uImage, at + vec2(0., float(i) * reach), lod) / 9.;
  q.rgb = pow(q.rgb, vec3(2.2));
  vec3 v = normalize(uEye - vPoint);
  float F = .10 + .9 * pow(1. - v.z, 3.), far = length(vPoint.xy), lines = max(grid(vPoint.x / .24, .55), grid(vPoint.y / .24, .55));
  float gap = length(vPoint - uWave.xyz) - uWave.w * .75, w = max(.006, max(fwidth(gap), 1e-5) * 1.1), wave = step(.001, uWave.w) * soft(6., 2.5, far);
  const vec3 BLUE = vec3(.045, .55, 1.);
  vec3 c = q.rgb * F * 1.3 * mix(1., .7, soft(.4, .62, wet)) + BLUE * lines * .20 * soft(6.5, .6, far) + wave * BLUE * (soft(w, w * .3, abs(gap)) * .7 * min(1., .006 / w + .3) + lines * exp(gap * 4.) * step(gap, 0.));
  vec3 day = mix(vec3(.80, .82, .85), vec3(.93, .94, .95), soft(6., 1., far));
  day = mix(day, pow(q.rgb, vec3(1. / 2.2)), q.a * .18) - vec3(.35, .16, .05) * (lines * .30 * soft(6.5, .6, far) + wave * soft(w, w * .3, abs(gap)) * .5);
  color = vec4(mix(pow(c, vec3(1. / 2.2)), day, uDay), uCover);
}`;

// --- Werbung an den Häusern (gehirnwerbung.js) ------------------------------------------------------------------------------------------------
const AD_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPoint;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec2 aAt;        // Stelle im Bild
layout(location = 3) in vec4 aPart;      // Lage auf der Fläche in mm, halbe Größe der Fläche
layout(location = 4) in float aKind;     // 0 = Gehäuse, 1 = Tafel mit Lampen, 2 = Leuchtschrift, 3 = Säule, 4 = Lichtband
uniform mat4 uView;
uniform vec3 uPlace, uUp;
uniform float uStand;                    // so weit ist das Haus ausgefahren
out vec3 vPoint, vNormal;
out vec2 vAt;
out vec4 vPart;
out float vKind;
void main() {
  vPoint = aPoint + uUp * max(dot(aPoint - uPlace, uUp), 0.) * (uStand - 1.);
  vNormal = aNormal;
  vAt = aAt;
  vPart = aPart;
  vKind = aKind;
  gl_Position = uView * vec4(vPoint, 1.);
}`;
const AD_FRAGMENT = `${HEAD}
in vec3 vPoint, vNormal;
in vec2 vAt;
in vec4 vPart;
in float vKind;
out vec4 color;
uniform vec3 uEye, uFirst, uSecond;      // die beiden Farben des Hauses
uniform vec2 uSheet;                     // Größe des Bildes in Punkten
uniform float uTime, uOn, uGain;         // uTime steht bei wenig Bewegung, uOn: eingeschaltet
uniform sampler2D uImage;
${LIGHT}
void main() {
  vec3 n = normalize(vNormal), v = normalize(uEye - vPoint), r = reflect(-v, n);
  float nv = clamp(dot(n, v), 0., 1.), F = .045 + .95 * pow(1. - nv, 5.), kind = floor(vKind + .5);
  vec2 e = vPart.zw - abs(vPart.xy);
  float px = max(length(vec2(dFdx(vPart.x), dFdy(vPart.x))), length(vec2(dFdx(vPart.y), dFdy(vPart.y)))), rim = min(e.x, e.y);
  vec3 c = around(r, .08) * min(F, .35) * .7 + around(n, .6) * .012;
  if (kind < .5) c += uFirst * soft(max(.012, px), 0., rim) * .30;
  else if (kind < 2.5) {
    bool board = kind < 1.5;
    vec3 image = pow(texture(uImage, vAt).rgb, vec3(2.2));
    vec2 dots = vAt * uSheet * .5;
    if (board) image *= mix(1., soft(.50, .36, length(fract(dots) - .5)) * 1.45 + .06, soft(.34, .12, max(fwidth(dots.x), fwidth(dots.y))) * .8); // aus der Nähe einzelne Leuchtpunkte
    float scan = fract(vPart.y / vPart.w * .5 - uTime * .045 + vPart.z);
    c = c * .6 + image * 1.75 * (board ? 1. + .55 * soft(.985, 1., scan) * soft(1., .997, scan) : 1.);
    vec3 frame = board ? uSecond : uFirst;
    c = mix(c, around(r, .08) * F * .5 + frame * .012, board ? soft(.120 + px * .5, .120 - px * .5, rim) : 0.);
    float w = max(.020, px * 1.1), line = soft(w, w * .45, rim), inner = max(.011, px);
    if (board) line = max(line, soft(inner, inner * .4, abs(rim - .120)));
    c = mix(c, frame * 1.25, line);
    if (board) { // Lampen im Rahmen, die nacheinander aufleuchten
      const float AT = .066, CORNER = .135;
      bool side = e.x < e.y;
      float span = (side ? vPart.w : vPart.z) - CORNER, gap = 2. * span / max(1., floor(2. * span / .17)), s = (side ? vPart.y : vPart.x) + span, id = floor(s / gap), d = length(vec2(fract(s / gap) - .5, (rim - AT) / gap)) * gap;
      if (max(e.x, e.y) < CORNER) {
        d = length(e - AT);
        id = 0.;
      }
      c = mix(c, mix(frame, vec3(1.), .6) * (.5 + 1.4 * (.35 + .65 * soft(.25, 1., sin(id * 1.0472 - uTime * 2.6) * .5 + .5))), soft(.027 + px * .7, .027 - px * .5, d) * soft(.10, .03, px));
    }
  } else if (kind < 3.5) c = pow(texture(uImage, vec2(vAt.x + uTime * .018, vAt.y)).rgb, vec3(2.2)) * 1.35 * (.30 + .70 * nv) + around(r, .05) * F * .9;
  else c += uSecond * 1.5;
  c *= mix(1., uGain, step(.5, kind));
  color = vec4(screen(mix(c * uOn, c * .95 + vec3(.10), uDay * step(kind, .5))), 1.);
}`;

export const SHADERS = {
  glass: [GLASS_VERTEX, glassFragment(false)],
  mirror: [GLASS_VERTEX, glassFragment(true)], // eigenes Programm: „discard“ bremst sonst auch das große Bild
  band: [BAND_VERTEX, BAND_FRAGMENT],
  wall: [WALL_VERTEX, WALL_FRAGMENT],
  house: [HOUSE_VERTEX, HOUSE_FRAGMENT],
  point: [POINT_VERTEX, POINT_FRAGMENT],
  ground: [GROUND_VERTEX, GROUND_FRAGMENT],
  ad: [AD_VERTEX, AD_FRAGMENT],
};
