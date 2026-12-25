// Programme für die Ansicht „Sternenbasis“ (GLSL). Gerechnet wird mit linearem Licht wie in shader.js.
import { SHADE } from './optik.js';
import { HEAD, OCT } from './shader.js';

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
// dx, dy: wie sich der Ort p von Bildpunkt zu Bildpunkt ändert
Plate plates(vec3 p, vec3 dx, vec3 dy, vec3 n, float scale, float far) {
  vec3 w = abs(n);
  vec2 ux = vec2(p.z, -p.y) * scale + .37, uy = vec2(p.x, p.z) * scale + .11, uz = vec2(p.x, -p.y) * scale;
  vec2 uv, g, h;
  dx *= scale; dy *= scale;
  vec3 T, B;
  float best = max(w.x, max(w.y, w.z)), second = w.x + w.y + w.z - best - min(w.x, min(w.y, w.z)), gap = best - second;
  if (best == w.y) { uv = uy; g = dx.xz; h = dy.xz; T = vec3(1., 0., 0.); B = vec3(0., 0., -1.); }
  else if (best == w.x) { uv = ux; g = vec2(dx.z, -dx.y); h = vec2(dy.z, -dy.y); T = vec3(0., 0., 1.); B = vec3(0., 1., 0.); }
  else { uv = uz; g = vec2(dx.x, -dx.y); h = vec2(dy.x, -dy.y); T = vec3(1., 0., 0.); B = vec3(0., 1., 0.); }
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
export const METAL = `${SHADE}
uniform vec3 uEye, uKey, uKeyColor, uSky, uGround, uSun, uSunColor, uPlanet;
uniform float uDay, uEdge;                // uEdge: Kosinus des Winkels zwischen Planetenmitte und Horizont
float spread(float nh, float a2) { float d = nh * nh * (a2 - 1.) + 1.; return a2 / (3.14159 * d * d); }
uniform vec4 uLamp;                      // ein Lichtblitz in der Nähe: Ort und Stärke
uniform vec3 uLampColor;
vec3 lamp(vec3 p, vec3 n, vec3 base) {
  if (uLamp.w < .001) return vec3(0.);
  vec3 l = uLamp.xyz - p;
  float d = dot(l, l);
  return (base + .03) * uLampColor * uLamp.w * (max(dot(n, l) / sqrt(d), 0.) + .06) / (d + .02);
}
vec3 metal(vec3 base, float rough, vec3 N, vec3 V, float open, float lit, float dim) {
  // Wo sich die Oberfläche innerhalb eines Bildpunkts stark dreht, wird der Glanz breiter statt zu flimmern
  vec3 across = dFdx(N), down = dFdy(N);
  rough = min(1., sqrt(sqrt(pow(rough, 4.) + min(.5 * (dot(across, across) + dot(down, down)), .20))));
  float ndv = clamp(dot(N, V), .02, 1.), k = rough * rough * .5, a2 = max(pow(rough, 4.), .002);
  vec3 light = base * mix(uSky, uGround, smoothstep(-.35, .95, dot(N, uPlanet))) * open;
  vec3 f0 = mix(vec3(.05), base, .30);
  for (int i = 0; i < 2; i++) {
    vec3 L = i == 0 ? uKey : uSun, c = i == 0 ? uKeyColor * lit * dim : uSunColor * smoothstep(.15, .75, open);
    float nl = max(dot(N, L), 0.);
    vec3 H = normalize(L + V);
    vec3 f = f0 + (1. - f0) * pow(1. - clamp(dot(L, H), 0., 1.), 5.);
    float g = .25 / ((nl * (1. - k) + k) * (ndv * (1. - k) + k));
    light += c * nl * (base * .82 + f * min(spread(max(dot(N, H), 0.), a2) * g * 3.14159, 4.5));
  }
  // Spiegelung der Umgebung: dunkler Himmel, heller Planet, dazwischen der leuchtende Saum
  vec3 R = reflect(-V, N);
  float q = dot(R, uPlanet), edge = uEdge, side = max(0., .5 + .5 * dot(normalize(R - uPlanet * q + 1e-4), normalize(uSun - uPlanet * dot(uSun, uPlanet))));
  vec3 around = mix(uSky * .8, uGround * 1.2, smoothstep(edge - .10 - rough * .3, edge + .06 + rough * .2, q))
    + uSunColor * .10 * pow(side, 6.) * exp(-abs(q - edge) * mix(26., 7., rough));
  light += around * (f0 + (1. - f0) * pow(1. - ndv, 5.) * (1. - rough * .6)) * open * open * 1.6;
  return light;
}`;

// --- Räume hinter den Scheiben -------------------------------------------------------------------------------------------
// Hinter jeder Scheibe liegt ein gerechneter Raum mit Decke, Boden, Rückwand und Licht. at: Stelle auf der Scheibe, ray: Blick
// (quer, hoch, hinein), size: Breite, Höhe und Tiefe eines Raums. Ein Teil der Räume ist dunkel, in manchen steht jemand.
const ROOMS = `
float chance(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(.1031, .1030, .0973)); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
vec3 rooms(vec2 at, vec3 ray, vec3 size, float share, vec3 own, float time) {
  vec2 cell = floor(at / size.xy), in_ = at - cell * size.xy, blur = fwidth(at / size.xy);
  float seed = chance(cell + 7.3), kind = chance(cell * 1.7 + 3.1), on = step(seed, share), far = smoothstep(.35, .9, max(blur.x, blur.y));
  vec3 lamp = mix(vec3(1., .74, .46), mix(vec3(.80, .90, 1.), own * 1.3 + .12, step(.86, kind)), step(.62, kind));
  ray.z = max(ray.z, .05);
  ray.xy = mix(ray.xy, vec2(1e-4), lessThan(abs(ray.xy), vec2(1e-4)));
  vec3 t = vec3((step(0., ray.xy) * size.xy - in_) / ray.xy, size.z / ray.z);
  float near = min(t.x, min(t.y, t.z));
  vec3 p = vec3(in_, 0.) + ray * near, q = p / size;       // q: Stelle im Raum, 0 bis 1
  vec3 wall = mix(vec3(.30, .29, .28), lamp * .42, .35);
  float light = mix(.42, 1.05, q.y) * mix(1., .62, q.z);
  vec3 c;
  if (near == t.y) {
    if (ray.y > 0.) c = lamp * (.35 + 2.1 * smoothstep(.10, .06, abs(q.x - .5)) * step(.12, q.z) * step(q.z, .85)); // Decke mit Lichtband
else { // Boden mit Läufer, Tisch und Stühlen, unter der Lampe heller
      c = lamp * mix(.10, .20, smoothstep(.45, .0, abs(q.x - .5))) * mix(1., .5, q.z);
      vec2 f = (vec2(q.x, q.z) - vec2(.5, .48)) * size.xz, half_ = size.xz * vec2(.20, .13);
      float rug = step(abs(q.x - .5), .40) * step(abs(q.z - .48), .34), table = step(abs(f.x), half_.x) * step(abs(f.y), half_.y);
      float seat = step(length(vec2(abs(f.x) - half_.x * .55, abs(f.y) - half_.y * 1.7)), half_.y * .42);
      c = mix(c, c * (own * 1.6 + .25), rug * .8);
      c = mix(c, lamp * (.30 + .12 * kind), table);
      c = mix(c, lamp * .06, seat);
    }
  } else if (near == t.z) {
    c = wall * light * (.85 + .25 * step(.5, fract(q.x * 2. + kind)));
    float desk = step(q.y, .34) * step(.12, q.x) * step(q.x, .88);
    c = mix(c, vec3(.05, .055, .065), desk * step(.35, kind));
    float screen = step(.40, q.y) * step(q.y, .66) * step(.2 + .2 * kind, q.x) * step(q.x, .62 + .2 * seed);
    c = mix(c, mix(own, vec3(.35, .75, 1.), .5) * (1.0 + .25 * sin(time * (1. + kind) + q.x * 30.)) * (.45 + .55 * step(.4, fract(q.y * 22.))), screen * step(kind, .55));
  } else c = wall * light * (.75 + .25 * step(.12, abs(q.z - .55)));
  // jemand im Raum: ein Umriss, der ab und zu ein paar Schritte geht
  float plane = size.z * .38, reach = plane / ray.z;
  if (reach < near && seed > share * .55) {
    vec2 s = in_ + ray.xy * reach;
    float x = size.x * (.5 + .34 * sin(time * (.05 + .10 * kind) + seed * 60.)), tall = size.y * .62;
    vec2 d = vec2(s.x - x, s.y) / tall;
    float body = step(length((d - vec2(0., clamp(d.y, .08, .72))) * vec2(1., 1.)), .105), head = step(length(d - vec2(0., .90)), .078);
    c = mix(c, lamp * .045, max(body, head));
  }
  c = mix(c * 1.25, lamp * .62, far);
  return c * on + (1. - on) * vec3(.006, .008, .012);
}`;

const HULL_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPosition;
layout(location = 1) in vec4 aNormal;    // Normale, Richtung zum freien Himmel
layout(location = 2) in vec2 aStuff;     // Schatten aus der Umgebung, Stoff
layout(location = 3) in uint aRegion;
uniform mat4 uView;
uniform float uScale, uFold;
uniform vec4 uRegions[20];
uniform float uLit[20];
uniform vec3 uKey;
out vec3 vNormal, vWorld, vSurface;       // vSurface: Stoff, Himmel frei, Hauptlicht frei
out vec4 vRegion;
out float vLit;
${OCT}
void main() {
  vec3 p = aPosition * uScale, sky = oct(aNormal.zw);
  float apart = 1. - uFold;               // beim Aufbau fahren die Ringe von außen heran
  p.xz *= 1. + apart * apart * .5 * smoothstep(.3, 1., length(p.xz));
  p.y *= 1. + apart * apart * .35;
  vNormal = oct(aNormal.xy);
  vWorld = p;
  vRegion = uRegions[aRegion];
  vLit = uLit[aRegion];
  float open = aStuff.x, cone = acos(clamp(sqrt(1. - min(open, .999)), 0., 1.)), angle = acos(clamp(dot(sky, uKey), -1., 1.));
  vSurface = vec3(aStuff.y * 255., open, 1. - smoothstep(cone - .34, cone + .30, angle));
  gl_Position = uView * vec4(p, 1.);
}`;

const HULL_FRAGMENT = `${HEAD}
in vec3 vNormal, vWorld, vSurface;
in vec4 vRegion;
in float vLit;
out vec4 color;
uniform vec3 uCrown, uDeep, uLine;
uniform float uGlass, uTime, uSleep, uTint;
uniform bool uBack;
${PLATES}
${METAL}
${ROOMS}
void main() {
  vec3 N = normalize(vNormal), V = uEye - vWorld;
  float far = length(V);
  V /= far;
  if (uBack) N = -N;
  int stuff = int(vSurface.x + .5);
  vec2 surface = clamp(vSurface.yz, 0., 1.);
  float open = mix(pow(surface.x, 1.15), 1., uGlass * .75), night = 1. - uDay;
  float strong = clamp(vRegion.a - 1., 0., 1.), weak = clamp(1. - vRegion.a, 0., 1.), solid = 1. - uGlass;
  vec3 region = vRegion.rgb;
  float ndv = clamp(dot(N, V), 0., 1.);

  // Die Platten folgen den Ringen: gemessen wird um die Hochachse herum, in der Höhe und nach außen
  float r = max(length(vWorld.xz), 1e-3), ring = r < .33 ? .199 : r < .80 ? .597 : 1.127; // ganze Kacheln im Umfang
  vec3 outward = vec3(vWorld.x / r, 0., vWorld.z / r), along = vec3(outward.z, 0., -outward.x), gx = dFdx(vWorld), gy = dFdy(vWorld);
  vec3 q = vec3(atan(vWorld.x, vWorld.z) * ring, vWorld.y, r);
  vec3 qx = vec3(dot(gx, along) * ring / r, gx.y, dot(gx, outward)), qy = vec3(dot(gy, along) * ring / r, gy.y, dot(gy, outward));

  vec3 light = vec3(0.), shine = vec3(0.); // shine: was selbst leuchtet, dort dunkeln Winkel nicht nach
  if (solid > .004 && !uBack) {
    Plate o = plates(q, qx, qy, vec3(dot(N, along), N.y, dot(N, outward)), 2.4, far);
    vec3 bump = normalize(along * o.normal.x + vec3(0., o.normal.y, 0.) + outward * o.normal.z);
    if (far < 1.7) { // aus der Nähe kommt eine zweite, feinere Lage Platten dazu
      Plate m = plates(q * 1.37 + 3.7, qx * 1.37, qy * 1.37, vec3(dot(N, along), N.y, dot(N, outward)), 9.1, far * .27);
      float close = smoothstep(1.7, .7, far) * (1. - smoothstep(.02, .3, o.lamps.r));
      vec3 more = along * m.normal.x + vec3(0., m.normal.y, 0.) + outward * m.normal.z - N;
      bump = normalize(bump + more * .55 * close);
      o.stuff.r = mix(o.stuff.r, o.stuff.r + (m.stuff.r - .5) * .5, close);
      o.shade *= mix(1., m.shade, .7 * close);
    }
    if (stuff != 0) bump = normalize(mix(N, bump, .3));
    vec3 base = uCrown * (.42 + 1.16 * o.stuff.r), glow = vec3(0.);
    float gray = dot(base, vec3(.3, .6, .1)), rough = clamp(o.stuff.g + .05, .12, .9);
    base = mix(base, region * gray * 2.2, uTint * (1. - weak) * (1. + .8 * strong));
    base = mix(base, region * mix(.62, .85, strong), o.stuff.b * .8 * (1. - .7 * weak));
    base *= mix(1., .55, o.rib) * mix(1., .55, weak);
    if (stuff == 4) { base = uDeep * .5 * (.5 + .8 * o.stuff.r); rough = .5; }
    if (stuff == 3) {
      // Fensterband: Räume in voller Tiefe, davor Streben. Auf waagerechten Flächen läuft das Band nach außen
      bool upright = abs(N.y) < .7;
      vec2 at = vec2(q.x, upright ? q.y : q.z), wide = fwidth(at);
      vec3 ray = -V, up = upright ? vec3(0., 1., 0.) : outward;
      ray = vec3(dot(ray, along), dot(ray, up), -dot(ray, N));
      float bar = abs(fract(at.x * 52.5 + .5) - .5) / 52.5, frame = 1. - smoothstep(.0011, .0011 + wide.x * 1.4, bar);
      glow = rooms(at + vec2(9.5, .0100 + 9. * .0205), ray, vec3(2. / 52.5, .0205, .034), vLit + .10, region, uTime) * mix(1.35, .4, uDay) * (1. - frame) * (1. + .5 * strong) * (1. - .5 * weak);
      base = mix(vec3(.012), uCrown * .5, frame);
      rough = mix(.14, .45, frame);
      bump = N;
    }
    if (stuff == 1) { // Leuchtband: Röhren hinter Lamellen, in der Ferne gehen sie ineinander über
      float x = q.x * 105., slat = mix(smoothstep(.10, .24, abs(fract(x) - .5)), .74, smoothstep(.25, .8, fwidth(x)));
      base = vec3(.02, .05, .1); glow = (uLine * (.80 + .16 * sin(uTime * 1.7 + q.y * 30.)) + .10) * (.18 + .82 * slat);
    }
    if (stuff == 7) glow = vec3(1.7, 1.75, 1.9) * (.35 + 1.3 * step(.86, fract(uTime * .55 + r * 3.1)));
    light = metal(base, rough, bump, V, open * o.shade, shadowed(vWorld, N), 1. - .55 * uSleep) + lamp(vWorld, bump, base);
    if (stuff == 0) {
      // Fenster: Räume mit warmem oder kühlem Licht. Je mehr Wissen im Bereich, desto mehr sind besetzt.
      float on = 1. - smoothstep(vLit - .03, vLit + .03, o.lamps.g);
      vec3 room = mix(vec3(1., .70, .38), vec3(.70, .86, 1.), step(.62, fract(o.lamps.g * 7.13))) * (.55 + 1.1 * fract(o.lamps.g * 13.7));
      // Aus der Nähe sieht man, dass dort jemand lebt: Ab und zu geht einer am Fenster vorbei, in manchen Räumen läuft ein Schirm
      float who = fract(o.lamps.g * 41.3), pass = fract(uTime / (9. + 14. * who) + who * 5.), by = smoothstep(0., .02, pass) * (1. - smoothstep(.05, .08, pass));
      room *= 1. - smoothstep(1.7, .9, far) * (.72 * by + step(.86, who) * .22 * (.5 + .5 * sin(uTime * (2. + 5. * who) + sin(uTime * 3.7))));
      shine += room * o.lamps.r * on * mix(1.9, .10, uDay) * mix(1., .45, weak);
      // Leisten am Fuß der Platten tragen die Farbe des Bereichs
      shine += region * o.lamps.b * mix(1.7, .55, uDay) * (1. + 1.4 * strong) * (1. - .85 * weak);
    }
    shine += glow * mix(.55, 1.15, night);
    light += shine;
  }

  // Schnittbild: Decks als feine Linien, dazu der Umriss
  if (uGlass > .004) {
    float rows = vWorld.y * 42., wide = fwidth(rows), line = 1. - smoothstep(.0, 1.3 * wide, abs(fract(rows) - .5) - .012);
    line *= 1. - smoothstep(.25, .6, wide);
    vec3 ink = mix(uLine, region, .55) * (1. - .65 * weak) * (1. + .5 * strong);
    float rim = pow(1. - ndv, 2.4), alpha = clamp(.05 + .55 * rim, 0., 1.);
    vec3 body = ink * (.10 + .55 * rim) * mix(1., .9, uDay) + ink * line * mix(.42, .25, uDay) * (.35 + .65 * rim);
    if (uBack) { alpha = .02 + .16 * pow(1. - ndv, 2.); body = ink * (.03 + .16 * rim + line * .05); }
    alpha = max(alpha, line * mix(.12, .30, uDay) * (uBack ? .4 : 1.));
    if (uDay > .5) body = ink * alpha * .55;
    float whole = mix(1., alpha, uGlass);
    if (uBack) { whole = alpha * uGlass; body *= uGlass; }
    light = uBack ? body : mix(light, body, smoothstep(0., 1., uGlass));
    color = vec4(light, whole);
  } else color = vec4(light, clamp(max(max(shine.r, shine.g), shine.b) * 1.4, 0., 1.));

  // Claude arbeitet: Ein Sensorstrahl wandert von vorn nach hinten durch die Station
  float at = vWorld.z - (1.35 - 2.7 * fract(uTime * .11));
  float scan = exp(-abs(at) * 150.) + .16 * step(0., at) * exp(-at * 9.);
  color.rgb += uLine * scan * uSleep * mix(1.1, .5, uDay) * (uBack ? .3 : 1.);
}`;

// --- Schiffe --------------------------------------------------------------------------------------------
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
uniform vec3 uCrown, uPaint, uSecond;     // Hülle, erster und zweiter Lack
uniform vec3 uRoom;                       // Breite, Höhe und Tiefe eines Raums in m
uniform vec2 uBoxes;                      // von wo bis wo (längs, in m) Frachtbehälter stehen
uniform float uScale, uTime, uBlink, uLit, uDrive, uGloss; // uScale: Kacheln je m, uDrive: Schub, 0 bis 1, uGloss: Klarlack
${PLATES}
${METAL}
${ROOMS}
// Was der Klarlack spiegelt: Hauptlicht als weiche Fläche mit einem langen Streifen daneben, der helle Saum des Planeten, Himmel und Boden.
// soft: wie weit sich die Richtung innerhalb eines Bildpunkts dreht, dann werden die Ränder breiter statt zu flimmern
vec3 mirrored(vec3 R, float soft, float lit) {
  float key = dot(R, uKey), low = dot(R, uPlanet) - uEdge, w = .02 + 1.5 * soft;
  vec3 across = normalize(cross(uKey, vec3(0., 1., 0.))), toSun = normalize(uSun - uPlanet * dot(uSun, uPlanet));
  float strip = (1. - smoothstep(.035, .035 + w, abs(dot(R, normalize(cross(across, uKey))) - .34))) * smoothstep(.15, .75, key);
  vec3 c = mix(uSky * .7, uGround * 1.5, smoothstep(-w, w, low));
  c += uSunColor * (.35 + 2.2 * pow(max(0., .5 + .5 * dot(normalize(R - uPlanet * dot(R, uPlanet) + 1e-4), toSun)), 4.)) * exp(-abs(low) / (.03 + w)) * .03 / (.03 + .6 * w);
  c += uSunColor * smoothstep(.985 - w, .99, dot(R, uSun)) * 9. * .02 / (.02 + w);
  return c + uKeyColor * lit * (smoothstep(.90 - w, .93 + w, key) * 5.5 + strip * 2.6);
}
void main() {
  int stuff = int(vStuff + .5);
  vec3 V = uEye - vWorld;
  float far = length(V);
  V /= far;
  mat3 turn = mat3(normalize(uModel[0].xyz), normalize(uModel[1].xyz), normalize(uModel[2].xyz));
  vec3 own = normalize(vOwnNormal), flat_ = normalize(vNormal);
  Plate o = plates(vOwn, dFdx(vOwn), dFdy(vOwn), own, uScale, far / length(uModel[0].xyz));
  bool lacquer = stuff == 0 || stuff == 9 || stuff == 12;
  bool boxed = (lacquer || stuff == 4 && abs(vOwn.y) > 2.3) && vOwn.z > uBoxes.x && vOwn.z < uBoxes.y;
  if (boxed) { // Behälter: glattes Blech mit senkrechten Sicken statt der Platten einer Schiffshülle
    vec3 along = normalize(cross(vec3(0., 1., 0.), own) + 1e-5);
    float x = dot(vOwn, along) / .36, u = fract(x), seen = (1. - smoothstep(.12, .45, fwidth(x))) * step(abs(own.y), .5);
    float slope = smoothstep(.06, .14, u) - smoothstep(.24, .32, u) - smoothstep(.56, .64, u) + smoothstep(.74, .82, u);
    o.stuff = mix(vec3(.46, .50, 0.), o.stuff, vec3(.30, .30, 1.));
    o.normal = normalize(mix(own, o.normal, .22) + along * slope * .60 * seen);
    o.shade = mix(1., o.shade, .35) * (1. - .30 * seen * smoothstep(.20, .32, u) * (1. - smoothstep(.56, .68, u)));
  }
  o.normal = normalize(mix(flat_, normalize(turn * o.normal), lacquer || boxed ? 1. : .25));
  if (dot(o.normal, V) < 0.) o.normal = normalize(o.normal - 1.02 * V * dot(o.normal, V));
  float open = vOpen * mix(1., o.shade, .8), night = 1. - uDay, face = max(dot(flat_, V), 0.), tone = .74 + .56 * o.stuff.r; // gepflegter Lack: weniger Flecken als auf der Station
  vec3 base = uCrown * tone, glow = vec3(0.);
  float rough = o.stuff.g;
  if (stuff == 9) { base = uPaint * tone; rough = max(.38, rough - .06); }
  else if (stuff == 12) { base = uSecond * tone; rough = max(.38, rough - .06); }
  else if (stuff == 4) { base = vec3(.060, .064, .072) * (.6 + .8 * o.stuff.r); rough = .52; }
  else if (stuff == 10) { base = vec3(.46, .48, .51) * (.7 + .6 * o.stuff.r); rough = .32; }
  else if (stuff == 11) { base = mix(vec3(.045), vec3(.62, .36, .05), step(.5, fract((vOwn.x + vOwn.z + vOwn.y) * uScale * 7.))) * tone; rough = .5; }
  else if (stuff == 1) { glow = mix(vec3(.02, .09, .42), vec3(1.7, 2.2, 3.), pow(1. - vOpen, 3.)) * (.05 + 1.4 * uDrive); base = vec3(.02, .03, .05); }
  else if (stuff == 13) { glow = vec3(.14, .36, .95) * (.02 + .62 * uDrive) * pow(1. - .92 * vOpen, 1.6); base = vec3(.05, .05, .06); rough = .4; }
  else if (stuff == 3) { glow = vec3(1., .62, .34) * mix(.5, 1.25, night); base = vec3(.10); }
  else if (stuff == 5) { // Auge der Drohne: Pupille, Blende, Ringe
    float r = length(vOwn.xy) / .34, a = atan(vOwn.y, vOwn.x), soft = fwidth(r) * 1.5;
    float iris = smoothstep(.30 - soft, .30 + soft, r) * (1. - smoothstep(.72 - soft, .72 + soft, r));
    glow = vec3(.06, .34, 1.) * iris * (.45 + .55 * sin(a * 24. + sin(uTime * .7) * 2.) * sin(a * 24.)) * 1.1 + vec3(.9, 1.4, 2.) * exp(-r * r * 60.) * 1.4
      + vec3(.10, .40, 1.) * (1. - smoothstep(0., .05 + soft, abs(r - .84))) * .8;
    base = vec3(.01, .014, .022); rough = .14;
  }
  else if (stuff == 14) { // dunkles Glas, unten glimmen die Anzeigen
    vec2 grid = vOwn.xy * 9. + vOwn.z * 5., spot = abs(fract(grid) - .5);
    glow = vec3(1., .66, .40) * .035 * smoothstep(.7, .0, own.y) + mix(vec3(.2, .7, 1.), vec3(1., .5, .2), step(.6, chance(floor(grid)))) * step(max(spot.x, spot.y), .22) * step(.80, chance(floor(grid) + 3.)) * .30 * smoothstep(.75, .35, own.y);
    base = vec3(.010, .013, .018); rough = .14;
  }
  else if (stuff == 7) { glow = vec3(1.7, 1.75, 1.9) * uBlink; }
  else if (stuff == 15) { // Auge des Lotsen: Pupille, zwei Strichkränze, ein wandernder Bogen
    float r = length(vOwn.xy) / .143, a = atan(vOwn.y, vOwn.x), soft = fwidth(r) * 1.2, fine = fwidth(a) * 1.5;
    float inner = smoothstep(.34 - soft, .34 + soft, r) * (1. - smoothstep(.56 - soft, .56 + soft, r)), outer = smoothstep(.70 - soft, .70 + soft, r) * (1. - smoothstep(.80 - soft, .80 + soft, r));
    float ticks = smoothstep(.30 - fine * 8., .30 + fine * 8., abs(fract(a * 7.63944) - .5) * 2.), marks = smoothstep(.45, .45 + fine * 6., abs(fract(a * 3.81972 + uTime * .06) - .5) * 2.);
    float arc = smoothstep(.55, .95, cos(a - uTime * .9)) * (1. - smoothstep(0., .02 + soft, abs(r - .64)));
    glow = (vec3(1.5, .66, .17) * (inner * (.30 + .70 * ticks) * (1.1 - .5 * r) + outer * marks * .55 + arc * .9) + vec3(2.3, 1.55, .80) * exp(-r * r * 26.) + vec3(.40, .13, .025) * (1. - smoothstep(.2, 1., r))) * uDrive;
    base = vec3(.012, .010, .009); rough = .14;
  }
  else if (stuff == 16) { glow = vec3(1.55, .72, .24) * uDrive * (.35 + .65 * vOpen); base = vec3(.10, .07, .05); rough = .4; } // Glut
  if (stuff == 8) {
    vec3 up = normalize(vec3(0., 1., 0.) - own * own.y + vec3(0., 0., 1e-4)), across = cross(up, own), sight = V * turn;
    vec3 inside = rooms(vec2(dot(vOwn, across), vOwn.y), vec3(-dot(sight, across), -dot(sight, up), dot(sight, own)), uRoom, uLit, uPaint, uTime);
    glow = inside * mix(1.3, .35, uDay);
    base = vec3(.012); rough = .14;
  }
  float lit = shadowed(vWorld, flat_);
  vec3 light = metal(base, clamp(rough, .14, .9), o.normal, V, open, lit, 1.) + lamp(vWorld, o.normal, base);
  if (lacquer || stuff == 10) { // Klarlack: eine glatte Schicht darüber, in der sich die Umgebung scharf spiegelt
    vec3 coat = normalize(mix(flat_, o.normal, .16));
    float veil = .095 + .905 * pow(1. - clamp(dot(coat, V), 0., 1.), 5.);
    light = light * (1. - .5 * veil) * mix(1., .88, uGloss) + mirrored(reflect(-V, coat), length(fwidth(coat)) + .05 * o.stuff.g, lit) * veil * (.25 + .75 * open) * mix(1., .55, o.stuff.g) * uGloss;
  }
  color = vec4(light + glow, clamp(max(max(glow.r, glow.g), glow.b) * 1.4, 0., 1.));
}`;

// --- Abgasstrahl der Triebwerke ----------------------------------------------------------------------------------------------
// Je Triebwerk ein Streifen längs der Achse, der sich zum Betrachter dreht, und ein Schein quer zum Blick
const JET_VERTEX = `${HEAD}
uniform mat4 uView, uModel;
uniform vec4 uJet;                       // Ort und Radius in m
uniform vec3 uEye, uRight, uUp;
uniform float uDrive;
out vec2 vAt;
out float vHalo;
void main() {
  int k = gl_VertexID % 6;
  vec2 q = vec2(k == 1 || k == 2 || k == 4 ? 1. : 0., k == 2 || k == 4 || k == 5 ? 1. : -1.);
  bool halo = gl_VertexID > 5;
  vHalo = halo ? 1. : 0.;
  float unit = length(uModel[2].xyz), r = uJet.w * unit;
  vec3 at = (uModel * vec4(uJet.xyz, 1.)).xyz, back = -uModel[2].xyz / unit;
  if (halo) {
    vAt = vec2(q.x * 2. - 1., q.y);
    at += back * r * 1.9 + (uRight * vAt.x + uUp * vAt.y) * r * 3.2;
  } else {
    vAt = q;
    vec3 side = cross(back, uEye - at);
    side /= max(length(side), 1e-6);
    at += back * r * (1.3 + q.x * (3. + 10. * uDrive)) + side * q.y * r * 1.15;
  }
  gl_Position = uView * vec4(at, 1.);
}`;
const JET_FRAGMENT = `${HEAD}
in vec2 vAt;
in float vHalo;                          // im ganzen Dreieck gleich
out vec4 color;
uniform float uDrive, uTime, uDay, uAlong;   // uAlong: Blick längs der Achse, dann verschwindet der Streifen
void main() {
  vec3 c;
  if (vHalo > .5) {
    float d = dot(vAt, vAt);
    c = vec3(.10, .32, 1.) * pow(max(0., 1. - d), 3.) * .10;
  } else {
    float s = clamp(vAt.x, 0., 1.), wide = mix(.80, .26, sqrt(s)), t = vAt.y / wide, flick = 1. + .08 * sin(uTime * 47. + s * 9.) + .05 * sin(uTime * 83.);
    float body = exp(-t * t * 2.6) * pow(1. - s, 2.2), core = exp(-t * t * 14.) * pow(1. - s, 4.);
    core *= 1. + .5 * cos(s * 46.) * exp(-s * 5.);
    c = (vec3(.10, .34, 1.) * body * .55 + vec3(.75, 1.05, 1.5) * core * .9) * flick * smoothstep(0., .05, s) * uAlong;
  }
  color = vec4(c * uDrive * mix(1., .55, uDay), 0.);
}`;

// --- Bauteile auf der Hülle ------------------------------------------------------------------------------------------------
// Ort, Größe, Achsen und freier Himmel stehen in einer Textur (bauteile.js), aPart nennt die Nummer und den Bereich
const PART_PLACE = `
layout(location = 0) in vec3 aPosition;
layout(location = 3) in uint aPart;
uniform sampler2D uTable;
uniform mat4 uView;
uniform float uSize, uFold, uAway;        // uAway: Im Schnittbild ziehen sich die Teile in die Hülle zurück
struct Part { vec3 at, x, y, z; float size, open, chance; uint region; };
Part part() {
  int k = int(aPart & 0xffffffu) * 3;
  vec4 a = texelFetch(uTable, ivec2(k % 768, k / 768), 0), b = texelFetch(uTable, ivec2((k + 1) % 768, k / 768), 0), c = texelFetch(uTable, ivec2((k + 2) % 768, k / 768), 0);
  float apart = 1. - uFold;
  a.xz *= 1. + apart * apart * .5 * smoothstep(.3, 1., length(a.xz));
  a.y *= 1. + apart * apart * .35;
  return Part(a.xyz - c.xyz * uAway * .05, b.xyz, c.xyz, cross(b.xyz, c.xyz), a.w * (1. - uAway), b.w, c.w, aPart >> 24);
}`;
const PART_VERTEX = `${HEAD}
${PART_PLACE}
layout(location = 1) in vec2 aNormal;
layout(location = 2) in vec2 aStuff;
uniform vec4 uRegions[20];
uniform float uLit[20];
out vec3 vNormal, vWorld, vOwn;
out vec3 vX, vY;
out vec4 vInfo;                          // Schatten im Teil, Stoff, freier Himmel, Zufallszahl
out vec4 vRegion;
out float vLit;
${OCT}
void main() {
  Part t = part();
  vec3 p = aPosition * uSize * t.size, n = oct(aNormal);
  mat3 turn = mat3(t.x, t.y, t.z);
  vWorld = t.at + turn * p;
  vNormal = turn * n;
  vOwn = p;
  vX = t.x; vY = t.y;
  vInfo = vec4(aStuff.x, aStuff.y * 255., t.open, t.chance);
  vRegion = uRegions[t.region];
  vLit = uLit[t.region];
  gl_Position = uView * vec4(vWorld, 1.);
}`;
const PART_FRAGMENT = `${HEAD}
in vec3 vNormal, vWorld, vOwn;
in vec3 vX, vY;
in vec4 vInfo;
in vec4 vRegion;
in float vLit;
out vec4 color;
uniform vec3 uCrown;
uniform float uTime, uTint, uSleep;
uniform sampler2D uForm, uStuff;
${METAL}
${ROOMS}
void main() {
  int stuff = int(vInfo.y + .5);
  vec3 V = normalize(uEye - vWorld), N = normalize(vNormal), Z = cross(vX, vY);
  float strong = clamp(vRegion.a - 1., 0., 1.), weak = clamp(1. - vRegion.a, 0., 1.), night = 1. - uDay;
  // feine Gebrauchsspuren: die Außenhaut in klein, je nach Fläche von oben oder von der Seite
  vec3 own = vec3(dot(N, vX), dot(N, vY), dot(N, Z)), w = abs(own);
  vec2 uv = (w.y > max(w.x, w.z) ? vOwn.xz : w.x > w.z ? vOwn.zy : vOwn.xy) * 7. + vInfo.w * vec2(3.1, 5.7);
  vec3 worn = texture(uStuff, uv).rgb;
  vec2 dent = (texture(uForm, uv).xy * 2. - 1.) * .35;
  N = normalize(N + vX * dent.x * (1. - w.x) + (w.y > .7 ? Z : vY) * dent.y);
  if (dot(N, V) < .02) N = normalize(N + V * (.02 - dot(N, V)));
  float open = vInfo.x * mix(.35, 1., vInfo.z), rough = clamp(worn.g + .02, .2, .8), tone = .62 + .76 * worn.r;
  vec3 region = vRegion.rgb, base = uCrown * tone * mix(.82, 1.12, vInfo.w), glow = vec3(0.);
  base = mix(base, region * dot(base, vec3(.3, .6, .1)) * 2.2, uTint * (1. - weak));
  if (stuff == 9) { base = region * tone * mix(.52, .80, strong); rough = .42; }
  else if (stuff == 10) { base = vec3(.50, .52, .55) * tone; rough = .30; }
  else if (stuff == 4) { base = vec3(.060, .064, .072) * tone; rough = .55; }
  else if (stuff == 11) { base = mix(vec3(.045), vec3(.62, .36, .05), step(.5, fract((vOwn.x + vOwn.z + vOwn.y) * 190.))) * tone; rough = .5; }
  else if (stuff == 3) { glow = mix(vec3(1., .80, .54), region * 1.4, .25) * 1.5; base = vec3(.1); }
  else if (stuff == 7) { glow = (vInfo.w < .5 ? vec3(1.9, .22, .12) : vec3(1.6, 1.65, 1.8)) * (.12 + 1.5 * step(.88, fract(uTime * .5 + vInfo.w * 7.))); base = vec3(.1); }
  base *= mix(1., .55, weak);
  if (stuff == 8) {
    vec3 ray = vec3(-dot(V, vX), dot(V, Z), dot(V, N));
    vec3 inside = rooms(vec2(vOwn.x + .5, .0075 - vOwn.z), ray, vec3(.0190, .0150, .020), vLit + .12, region, uTime);
    glow = inside * mix(1.25, .35, uDay) * mix(1., .5, weak);
    base = vec3(.012); rough = .16;
  }
  vec3 light = metal(base, rough, N, V, open, shadowed(vWorld, normalize(vNormal)), 1. - .55 * uSleep) + lamp(vWorld, N, base);
  glow *= stuff == 8 ? 1. : mix(.55, 1.15, night);
  color = vec4(light + glow, clamp(max(max(glow.r, glow.g), glow.b) * 1.4, 0., 1.));
}`;

// --- Schattenkarte: nur die Form, gesehen vom Hauptlicht aus --------------------------------------------------------------
const CAST_HULL_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPosition;
uniform mat4 uView;
uniform float uScale, uFold;
void main() {
  vec3 p = aPosition * uScale;
  float apart = 1. - uFold;
  p.xz *= 1. + apart * apart * .5 * smoothstep(.3, 1., length(p.xz));
  p.y *= 1. + apart * apart * .35;
  gl_Position = uView * vec4(p, 1.);
}`;
const CAST_CRAFT_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPosition;
uniform mat4 uView, uModel;
uniform float uSize;
void main() { gl_Position = uView * uModel * vec4(aPosition * uSize, 1.); }`;
const CAST_PART_VERTEX = `${HEAD}
${PART_PLACE}
void main() {
  Part t = part();
  gl_Position = uView * vec4(t.at + mat3(t.x, t.y, t.z) * aPosition * uSize * t.size, 1.);
}`;
const CAST_FRAGMENT = `${HEAD}
void main() {}`;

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
uniform float uHalf, uHigh, uNebulaGain, uPlanetGain, uDay, uTime, uTurn;
uniform vec4 uShade;                     // Abdunklung hinter Text: links und rechts, oben, unten, Breite
${DECODE}
float grainy(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(.1031, .1030, .0973)); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float waves(vec2 p) { vec2 i = floor(p), f = p - i; f *= f * (3. - 2. * f); return mix(mix(grainy(i), grainy(i + vec2(1., 0.)), f.x), mix(grainy(i + vec2(0., 1.)), grainy(i + 1.), f.x), f.y); }

// Polarlicht: Vorhänge in einem Kranz um den Pol der Nachtseite. Der Blick geht durch mehrere Schalen über dem Boden, so stehen sie räumlich da.
// q: Blick in den Achsen des Planeten, seine Kugel hat den Halbmesser 1 und liegt so weit weg, dass sie uHalf groß erscheint
vec3 aurora(vec3 q, vec3 sun, float shake) {
  float away = 1. / sin(uHalf), near = away * q.z, miss = away * away - near * near;
  vec2 dark = -normalize(sun.xy);
  vec3 pole = normalize(vec3(dark * .16 + vec2(-dark.y, dark.x) * .72, -.60)), e = normalize(cross(pole, vec3(0., 0., 1.))), f = cross(pole, e), light = vec3(0.);
  float edge = acos(clamp(dot(q * (near - sqrt(max(1.05 - miss, 0.))) - vec3(0., 0., away), pole), -1., 1.));
  if (edge < .08 || edge > .80) return light;
  for (int i = 0; i < 16; i++) {
    float up = (float(i) + shake) / 16., high = 1.004 + .062 * up, inner = high * high - miss;
    if (inner <= 0.) continue;
    inner = sqrt(inner);
    for (int side = 0; side < (miss < 1. ? 1 : 2); side++) { // neben der Kugel sieht man auch die Vorhänge dahinter
      vec3 p = (q * (near + (side == 0 ? -inner : inner)) - vec3(0., 0., away)) / high;
      float from = acos(clamp(dot(p, pole), -1., 1.)), night = smoothstep(.10, -.22, dot(p, sun));
      if (from < .18 || from > .62 || night <= 0.) continue;
      float turn = atan(dot(p, e), dot(p, f)), slow = uTime * .012;
      vec2 round_ = vec2(cos(turn), sin(turn));
      float bend = .36 + .075 * (waves(round_ * 2.3 + slow) - .5) * 2. + .030 * (waves(round_ * 9. - slow * 2.) - .5) * 2.;
      float main_ = exp(-pow((from - bend) / .0050, 2.)), second = .45 * exp(-pow((from - bend - .035 - .03 * waves(round_ * 5. + 4.)) / .004, 2.));
      float rays = .30 + 1.1 * pow(waves(vec2(turn * 95. + uTime * .10, 3.)), 1.6) * (.5 + waves(vec2(turn * 23. - uTime * .06, 9.)));
      float strong = smoothstep(.22, .60, waves(round_ * 1.9 + 7. + slow * .7));
      vec3 tone = mix(mix(vec3(.16, 1., .46), vec3(.20, .75, .85), smoothstep(.15, .55, up)), vec3(.62, .22, .80), smoothstep(.45, 1., up));
      light += tone * (main_ + second) * rays * strong * night * exp(-up * 2.6) * smoothstep(0., .08, up);
    }
  }
  return light * .62;
}

// Gewitter auf der Nachtseite: Ein paar Wolken leuchten ab und zu von innen auf, erst einmal, dann flackernd
vec3 storms(vec2 at, vec2 dark) {
  float light = 0.;
  for (int i = 0; i < 7; i++) {
    float n = float(i), a = (grainy(vec2(n, 3.)) - .5) * 2.3, beat = uTime / (4. + 5. * grainy(vec2(n, 8.))) + n * .37, now = fract(beat) * 9., turn = floor(beat);
    vec2 way = dark * cos(a) + vec2(-dark.y, dark.x) * sin(a), jump = vec2(grainy(vec2(turn, n)), grainy(vec2(n, turn))) - .5;
    vec2 off = at - way * (.45 + .45 * grainy(vec2(n, 5.))) - jump * .035;
    float flash = step(now, .55) * exp(-now * 5.) * (.45 + .55 * step(.4, grainy(vec2(floor(now * 26.), n))));
    light += flash * exp(-dot(off, off) * 2600.) * (.25 + 1.5 * pow(waves(at * 150. + n), 2.));
  }
  return vec3(.72, .82, 1.) * light;
}

void main() {
  vec3 d = normalize(uRight * (vAt.x - uShift.x) * uTan.x + uUp * (vAt.y - uShift.y) * uTan.y - uBack);
  // ferner Nebel
  vec2 around = vec2(atan(d.z, d.x) / 6.28318, .5 - asin(clamp(d.y, -1., 1.)) / 3.14159);
  vec2 g = dFdx(around), h = dFdy(around);
  g.x -= floor(g.x + .5); h.x -= floor(h.x + .5); // kein Sprung an der Naht
  vec3 light = decode(textureGrad(uNebula, around, g, h).rgb) * uNebulaGain;
  // Sonne: kleine Scheibe, enger Schein
  float s = acos(clamp(dot(d, uSun), -1., 1.));
  light += vec3(1., .93, .82) * (3.4 * (1. - smoothstep(.0085, .0140, s)) * (1. - .35 * min(s / .0125, 1.)) + .55 * exp(-s * 120.) + .16 * exp(-s * 34.) + .035 * exp(-s * 9.));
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
    vec3 sun = vec3(dot(uSun, uPlanetX), dot(uSun, uPlanetY), dot(uSun, uPlanet));
    if (uDay < .5) ground += storms(way * min(angle / uHalf, 1.), -normalize(sun.xy)) * .55 * uPlanetGain;
    light = mix(light * (1. - max(.8 * exp(-up * 7.), uDay)) + air * max(1. - smoothstep(.85, 1., up), uDay), ground, on);
  }
  if (uDay < .5 && angle < uHalf + .07) light += aurora(vec3(way * side, q.z), vec3(dot(uSun, uPlanetX), dot(uSun, uPlanetY), dot(uSun, uPlanet)), fract(52.9829 * fract(dot(gl_FragCoord.xy, vec2(.06711, .00584))) + uTurn)) * uPlanetGain;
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
  float fair = uSize * (.62 + .75 * sqrt(aStar.w)), r = max(fair, .58), reach = r + 1.; // kleiner als das Raster geht nicht, dafür blasser
  vec2 at = (end < 0. ? p : q) + d * end * reach + vec2(-d.y, d.x) * side * reach;
  vAt = vec2(end < 0. ? -reach : l + reach, side * reach) / r;
  vLong = l / r;
  vec3 tone = mix(vec3(1., .72, .50), vec3(1.), smoothstep(0., .5, aTone.x));
  tone = mix(tone, vec3(.62, .77, 1.), smoothstep(.5, 1., aTone.x));
  vColor = tone * aStar.w * (1. + .12 * sin(uTime * (1. + 2. * aTone.y) + aTone.y * 40.)) / (1. + .28 * vLong) * (fair * fair) / (r * r);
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
  jet: [JET_VERTEX, JET_FRAGMENT],
  part: [PART_VERTEX, PART_FRAGMENT],
  castPart: [CAST_PART_VERTEX, CAST_FRAGMENT],
  castHull: [CAST_HULL_VERTEX, CAST_FRAGMENT],
  castCraft: [CAST_CRAFT_VERTEX, CAST_FRAGMENT],
  sky: [SKY_VERTEX, SKY_FRAGMENT],
  star: [STAR_VERTEX, STAR_FRAGMENT],
  body: [BODY_VERTEX, BODY_FRAGMENT],
};
