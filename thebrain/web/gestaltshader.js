// Programme für die Grafikkarte: der Körper der Lichtgestalt und die Funken um sie herum (gezeichnet von gestalt.js).
import { NOISE } from './effektshader.js';
import { HEAD } from './shader.js';

const BODY = `${HEAD}
layout(location = 0) in vec3 aAt;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in float aGone;
layout(location = 3) in uvec4 aBone;
layout(location = 4) in vec4 aWeight;
uniform mat4 uView, uModel;
uniform vec4 uBones[60];
uniform float uSize, uTime, uPixel;
uniform vec3 uEye, uForm;                // uForm: wie weit sie schon da ist, eigener Takt, Stärke
out vec3 vRest, vAt, vNormal;
out float vGone;
${NOISE}
vec3 body(out vec3 n) {
  vec3 at = aAt * uSize;
  vec4 p = vec4(at, 1.), r0 = vec4(0.), r1 = vec4(0.), r2 = vec4(0.);
  for (int i = 0; i < 4; i++) {
    int b = int(aBone[i]) * 3; float w = aWeight[i];
    r0 += uBones[b] * w; r1 += uBones[b + 1] * w; r2 += uBones[b + 2] * w;
  }
  n = normalize(vec3(dot(r0.xyz, aNormal), dot(r1.xyz, aNormal), dot(r2.xyz, aNormal)));
  vec3 q = vec3(dot(r0, p), dot(r1, p), dot(r2, p));
  float free = aGone * aGone + .10 * aGone, t = uTime * .55 + uForm.y;   // was sich auflöst, weht
  q += free * vec3(.16 * sin(t + at.y * 2.4 + at.x * 3.) + .05 * sin(t * 2.3 + at.y * 6.), .03 * sin(t * 1.3 + at.x * 5.), .13 * sin(t * .8 + at.y * 2.0) + .04 * sin(t * 1.9 + at.x * 7.));
  q.y += .012 * sin(t * 1.1);                                          // sie schwebt
  return q;
}`;
const BODY_VERTEX = `${BODY}
void main() {
  vec3 n, q = body(n);
  vRest = aAt * uSize; vGone = aGone;
  vAt = (uModel * vec4(q, 1.)).xyz; vNormal = normalize(mat3(uModel) * n);
  gl_Position = uView * vec4(vAt, 1.);
}`;
const BODY_FRAGMENT = `${HEAD}
in vec3 vRest, vAt, vNormal;
in float vGone;
out vec4 color;
uniform vec3 uEye, uLight, uSide, uForm; // uSide: ein zweites Licht von ihrer Seite, damit das Gesicht Form hat
uniform float uTime, uDay, uPass;        // uPass: 0 nur Tiefe, 1 Farbe, 2 Licht aus dem Inneren
${NOISE}
float thread(float x, float wide) { float w = max(fwidth(x), 1e-5), d = abs(fract(x) - .5); return smoothstep(wide + w, wide, d) * clamp(.35 / w, 0., 1.); }
void main() {
  float around = atan(vRest.x, vRest.z + .10 * smoothstep(.9, -.6, vRest.y)), low = smoothstep(1.02, .55, vRest.y);
  // Auflösen in Strähnen, die nach unten (am Haar nach hinten) länger werden. Beim Erscheinen wächst sie von oben nach unten aus dem Licht.
  float strand = .62 * noise(vec3(around * 9., vRest.y * 1.3 + uTime * .10, 3.)) + .38 * noise(vec3(around * 31., vRest.y * 3.1 + uTime * .22, 9.));
  strand = smoothstep(.22, .74, strand);
  if (vRest.y > 1.4) strand = noise(vec3(vRest.x * 70., vRest.y * 70., vRest.z * 7. + uTime * .3));
  float come = uForm.x * 3.2 - .25 - (1.95 - vRest.y) + .5 * (cloud(vRest * 7. + uTime * .2) - .5), left = min(1.02 - vGone - strand * smoothstep(0., .45, vGone) * .80, come);
  if (left < 0. && uPass < 1.5) discard;
  vec3 n = normalize(vNormal), way = normalize(uEye - vAt);
  if (dot(n, way) < 0.) n = -n;
  float facing = max(dot(n, way), 0.), rim = pow(1. - facing, 2.6), brow = pow(1. - facing, 6.);
  float edge = exp(-max(left, 0.) * 16.);
  vec3 gold = mix(vec3(1., .66, .30), vec3(.42, .60, .98), uDay), pale = vec3(1., .90, .74), blue = vec3(.30, .55, 1.);
  if (uPass > 1.5) {                     // alles, was hinter der Oberfläche liegt, schimmert durch
    if (left < 0.) discard;
    float glow = rim * .16 * (1. - .6 * vGone);
    color = vec4(mix(blue, gold, .35) * glow, 0.) * uForm.z * (1. - uDay);
    return;
  }
  float sun = dot(n, normalize(uLight + .9 * uSide)), soft = smoothstep(-.35, 1., sun), shade = .5 + .5 * n.y;
  bool skin = vRest.y > 1.18 && vRest.y < 1.80 && vRest.z > -.09 && abs(vRest.x) < .12 || abs(vRest.x) > .47;
  // Stoff aus Licht: Fäden folgen den Falten, Schimmer läuft an ihnen entlang nach oben
  float flow = noise(vec3(around * 3., vRest.y * 2.2 - uTime * .45, uForm.y)), run = pow(noise(vec3(around * 5., vRest.y * 2.6 - uTime * .8, 5.)), 3.) * 2.4;
  float lines = thread(around * 14. + .35 * sin(vRest.y * 5. + uTime * .2) + flow * .5, .035) * (.25 + run) + .5 * thread(vRest.y * 26. + .4 * sin(around * 6.), .03) * low * run;
  lines *= skin ? 0. : 1.;
  // Nachts ist sie ein Körper aus Licht: in der Mitte durchscheinend und kühl, am Rand hell, und in der Brust brennt eine warme Flamme
  float heart = exp(-length((vRest - vec3(0., 1.27, .02)) * vec3(1.5, 1., 1.)) * 3.4), lit = pow(soft, 2.6) * (.35 + .65 * shade);
  vec3 night = mix(vec3(.012, .030, .085), vec3(.70, .66, .62), lit) + gold * heart * (.34 + .10 * sin(uTime * 1.4)) + blue * .10 * (1. - lit);
  night += mix(blue * 1.2, pale * 1.5, smoothstep(-.4, .6, sun)) * (rim * .75 + brow * .9) + mix(gold, pale, .3) * lines * .55 + mix(blue, pale, .5) * edge * (.10 + .75 * vGone);
  vec3 day = mix(vec3(.035, .075, .19), vec3(.20, .36, .66), soft * (.5 + .5 * shade)) + vec3(.55, .74, 1.) * (rim * .55 + brow * .4) + vec3(1., .80, .46) * lines * .55 + vec3(.55, .72, 1.) * edge * vGone * .5;
  float solid = mix(mix(skin ? .84 : .64, .92, max(lit * .8, uDay * .6)) + .28 * rim, .55 + .45 * rim, vGone) * smoothstep(0., .07, left) * mix(1., .75, skin ? 0. : facing * vGone);
  color = vec4(mix(night, day, uDay), 1.) * solid * min(uForm.z, 1.);
}`;

const MOTE_VERTEX = `${BODY}
out float vBright;
void main() {
  float id = float(gl_VertexID), pick = hash(vec3(id, 1., 7.));
  gl_PointSize = 0.;
  gl_Position = vec4(2., 2., 2., 1.);
  vBright = 0.;
  if (pick > .035 + .20 * aGone * aGone) return;
  vec3 n, q = body(n);
  float life = 2.5 + 4. * hash(vec3(id, 3., 1.)), age = fract((uTime + uForm.y) / life + hash(vec3(id, 5., 2.))), free = age * life;
  vec3 drift = vec3(noise(q * 3. + vec3(0., uTime * .2, id)) - .5, .55 + .4 * hash(vec3(id, 9., 4.)), noise(q * 3. + vec3(id, 5., uTime * .2)) - .5);
  q += n * .02 * free + drift * vec3(.09, .055, .09) * free;
  vec4 p = uModel * vec4(q, 1.);
  float far = max(length(uEye - p.xyz), .01), meter = length(uModel[0].xyz), size = meter * (.0012 + .0030 * pow(hash(vec3(id, 2., 2.)), 2.)) / far / uPixel;
  gl_PointSize = clamp(size * 5., 3., 30.);
  vBright = sin(age * 3.1416) * smoothstep(.15, 1., uForm.x) * min(1., size * size) * (.5 + .5 * sin(uTime * 3. + id));
  gl_Position = uView * p;
}`;
const MOTE_FRAGMENT = `${HEAD}
in float vBright;
out vec4 color;
uniform float uDay;
uniform vec3 uForm;
void main() {
  float r = length(gl_PointCoord * 2. - 1.), a = (exp(-r * r * 22.) * 1.8 + exp(-r * r * 4.) * .22) * smoothstep(1., .6, r) * vBright * uForm.z;
  color = vec4(mix(vec3(1., .80, .52), vec3(.25, .42, .85), uDay) * a, clamp(a * mix(.3, 1., uDay), 0., 1.));
}`;
export const FIGURE_SHADERS = { body: [BODY_VERTEX, BODY_FRAGMENT], mote: [MOTE_VERTEX, MOTE_FRAGMENT] };
